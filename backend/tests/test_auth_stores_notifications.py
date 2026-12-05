import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch
import uuid

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database.mongodb import get_database  # noqa: E402
from app.database.repositories import StoreRepository  # noqa: E402
from app.main import app  # noqa: E402
from app.models.schemas import StoreCreate, StoreInitialItem  # noqa: E402
from app.routes.deps import get_repository  # noqa: E402
from app.services.seed_service import seed_database  # noqa: E402
from app.utils.validators import validate_and_normalize_phone  # noqa: E402


class TestAuthStoresAndNotifications(unittest.TestCase):
    test_db_name: str
    test_db = None
    repo: StoreRepository
    client_api: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        cls.notification_env = patch.dict(
            os.environ,
            {
                "GREEN_API_URL": "https://api.green-api.com",
                "GREEN_API_ID_INSTANCE": "test",
                "GREEN_API_TOKEN_INSTANCE": "dummy",
                "WHATSAPP_ACCESS_TOKEN": "",
                "WHATSAPP_PHONE_NUMBER_ID": "",
                "TWILIO_ACCOUNT_SID": "",
                "TWILIO_AUTH_TOKEN": "",
                "TWILIO_FROM_NUMBER": "",
            },
        )
        cls.notification_env.start()
        cls.test_db_name = f"hackathon_db_auth_test_{uuid.uuid4().hex[:8]}"
        cls.test_db = get_database(cls.test_db_name)
        cls.repo = StoreRepository(database=cls.test_db)
        seed_database(database=cls.test_db)
        app.dependency_overrides[get_repository] = lambda: cls.repo
        cls.client_api = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.clear()
        if cls.test_db is not None:
            for col_name in cls.test_db.list_collection_names():
                cls.test_db.drop_collection(col_name)
        cls.notification_env.stop()

    def test_01_phone_number_validation(self) -> None:
        self.assertEqual(validate_and_normalize_phone("03005550192"), "+92-300-5550192")
        self.assertEqual(validate_and_normalize_phone("+923005550192"), "+92-300-5550192")
        self.assertEqual(validate_and_normalize_phone("92 312 1234567"), "+92-312-1234567")

        for bad in ("abc123", "12345", "01001234567", "+921234567890"):
            with self.assertRaises(ValueError):
                validate_and_normalize_phone(bad)

        bad_otp = self.client_api.post(
            "/api/v1/auth/request-otp",
            json={"phone": "01001234567", "name": "Bad User"},
        )
        self.assertEqual(bad_otp.status_code, 422)

        # Reject non-WhatsApp number (0399 range and simulate_no_whatsapp flag)
        no_wa = self.client_api.post(
            "/api/v1/auth/request-otp",
            json={"phone": "03991234567", "name": "No WA"},
        )
        self.assertEqual(no_wa.status_code, 400)

        sim_no_wa = self.client_api.post(
            "/api/v1/auth/request-otp",
            json={"phone": "03001112233", "name": "No WA Sim", "simulate_no_whatsapp": True},
        )
        self.assertEqual(sim_no_wa.status_code, 400)

        # Meta webhook 131026 failure marks number as non-WhatsApp and blocks registration
        meta_fail = self.client_api.post(
            "/api/v1/webhooks/whatsapp",
            json={
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "statuses": [
                                        {
                                            "status": "failed",
                                            "recipient_id": "923331234567",
                                            "errors": [{"code": 131026}],
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ]
            },
        )
        self.assertEqual(meta_fail.status_code, 200)
        blocked_otp = self.client_api.post(
            "/api/v1/auth/request-otp",
            json={"phone": "03331234567", "name": "Blocked 131026"},
        )
        self.assertEqual(blocked_otp.status_code, 400)

    def test_02_otp_registration_and_login_flow(self) -> None:
        req_resp = self.client_api.post(
            "/api/v1/auth/request-otp",
            json={"phone": "03219876543", "name": "Ayesha Khan", "customer_type": "household"},
        )
        self.assertEqual(req_resp.status_code, 200)
        req_data = req_resp.json()
        self.assertEqual(req_data["phone"], "+92-321-9876543")
        otp_code = req_data["demo_otp"]
        self.assertEqual(len(otp_code), 6)

        # Wrong OTP rejected
        wrong_resp = self.client_api.post(
            "/api/v1/auth/verify-otp",
            json={"phone": "+92-321-9876543", "otp": "000000", "password": "secret123"},
        )
        self.assertEqual(wrong_resp.status_code, 400)

        # Registration without password rejected for new user
        no_pw_resp = self.client_api.post(
            "/api/v1/auth/verify-otp",
            json={"phone": "03219876543", "otp": otp_code, "name": "Ayesha Khan"},
        )
        self.assertEqual(no_pw_resp.status_code, 400)

        # Correct OTP + password succeeds and issues Bearer token (never leaking password_hash)
        ver_resp = self.client_api.post(
            "/api/v1/auth/verify-otp",
            json={
                "phone": "03219876543",
                "otp": otp_code,
                "password": "myStrongPassword1",
                "name": "Ayesha Khan",
            },
        )
        self.assertEqual(ver_resp.status_code, 200)
        ver_data = ver_resp.json()
        token = ver_data["token"]
        self.assertTrue(ver_data["user"]["is_verified"])
        self.assertNotIn("password_hash", ver_data["user"])
        self.assertEqual(ver_data["customer"]["phone"], "+92-321-9876543")

        # Wrong password rejected (401)
        bad_login = self.client_api.post(
            "/api/v1/auth/login",
            json={"phone": "03219876543", "password": "wrongPassword"},
        )
        self.assertEqual(bad_login.status_code, 401)

        # Correct phone + password login succeeds (200)
        good_login = self.client_api.post(
            "/api/v1/auth/login",
            json={"phone": "+92-321-9876543", "password": "myStrongPassword1"},
        )
        self.assertEqual(good_login.status_code, 200)
        self.assertNotIn("password_hash", good_login.json()["user"])
        token = good_login.json()["token"]

        me_resp = self.client_api.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(me_resp.status_code, 200)
        self.assertEqual(me_resp.json()["user"]["phone"], "+92-321-9876543")

        # Store token on class for next test
        self.__class__.auth_token = token

    def test_03_add_store_and_place_order_with_notification(self) -> None:
        token = getattr(self.__class__, "auth_token")
        store_resp = self.client_api.post(
            "/api/v1/stores",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": "Attock Fresh Mart",
                "location": "Kamra Road, Attock",
                "phone": "03219876543",
                "description": "Fresh groceries and dairy",
                "initial_items": [
                    {
                        "sku": "ATTA-01",
                        "name": "Chakki Atta (10kg Bag)",
                        "aliases": ["atta", "flour"],
                        "category": "Grains",
                        "brand": "Chakki",
                        "unit": "bag",
                        "price": 1450,
                        "stock_quantity": 25,
                        "low_stock_threshold": 5,
                    }
                ],
            },
        )
        self.assertEqual(store_resp.status_code, 201)
        new_store = store_resp.json()["store"]
        store_id = new_store["store_id"]
        self.assertEqual(new_store["product_count"], 1)

        # Customer views all stores
        stores_list = self.client_api.get("/api/v1/stores")
        self.assertEqual(stores_list.status_code, 200)
        store_ids = {s["store_id"] for s in stores_list.json()["stores"]}
        self.assertIn("STORE-001", store_ids)
        self.assertIn(store_id, store_ids)

        # Place valid order in the new store from App -> sends confirmation request to customer WhatsApp
        mock_extract = (
            {
                "transcript_or_ocr_text": "2 bag atta",
                "detected_language": "roman_urdu",
                "intent": "new_order",
                "is_same_as_last_time": False,
                "payment_preference": "cash",
                "items": [
                    {
                        "raw_text": "2 bag atta",
                        "item": "atta",
                        "quantity": 2,
                        "quantity_text": "2",
                        "unit": "bag",
                        "brand": None,
                        "is_usual_reference": False,
                        "confidence": 0.96,
                    }
                ],
                "edit_actions": [],
                "confirmation_reply": "none",
            },
            {"prompt_tokens": 40, "completion_tokens": 25, "total_tokens": 65},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=mock_extract):
            ord_resp = self.client_api.post(
                "/api/v1/agent/process",
                data={
                    "customer_phone": "03005550192",
                    "customer_name": "Tariq Mahmood",
                    "input_type": "text",
                    "text": "2 bag atta",
                    "store_id": store_id,
                    "order_channel": "app",
                },
            )
        self.assertEqual(ord_resp.status_code, 200)
        body = ord_resp.json()
        self.assertTrue(body["awaiting_confirmation"])
        self.assertEqual(body["order"]["order_status"], "awaiting_confirmation")
        self.assertEqual(body["order"]["order_channel"], "app")
        self.assertIsNotNone(body.get("notification_receipt"))
        self.assertEqual(body["notification_receipt"]["recipient_phone"], "+92-300-5550192")

        # Stock stays 25 until customer confirms on WhatsApp
        self.assertEqual(self.repo.get_product_by_sku("ATTA-01", store_id=store_id)["stock_quantity"], 25.0)

        # Customer replies YES on WhatsApp -> confirms the App order and deducts stock
        mock_yes = (
            {
                "transcript_or_ocr_text": "YES",
                "detected_language": "english",
                "intent": "confirm_reply",
                "is_same_as_last_time": False,
                "payment_preference": "cash",
                "items": [],
                "edit_actions": [],
                "confirmation_reply": "yes",
            },
            {"prompt_tokens": 15, "completion_tokens": 10, "total_tokens": 25},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=mock_yes):
            wa_confirm = self.client_api.post(
                "/api/v1/webhooks/whatsapp/simulate",
                data={
                    "from_phone": "03005550192",
                    "sender_name": "Tariq Mahmood",
                    "store_id": store_id,
                    "text": "YES",
                },
            )
        self.assertEqual(wa_confirm.status_code, 200)
        confirmed = wa_confirm.json()["order"]
        self.assertEqual(confirmed["order_status"], "confirmed")
        self.assertEqual(confirmed["order_channel"], "app")
        self.assertEqual(confirmed["total_amount"], 2900.0)
        self.assertEqual(self.repo.get_product_by_sku("ATTA-01", store_id=store_id)["stock_quantity"], 23.0)

        # Direct WhatsApp order to store's official WhatsApp -> tagged order_channel='whatsapp'
        with patch("app.services.agent_service.extract_order_input", return_value=mock_extract):
            wa_order = self.client_api.post(
                "/api/v1/webhooks/whatsapp/simulate",
                data={
                    "from_phone": "03121234567",
                    "sender_name": "Saad Ali",
                    "store_id": store_id,
                    "text": "2 bag atta",
                },
            )
        self.assertEqual(wa_order.status_code, 200)
        self.assertEqual(wa_order.json()["order"]["order_channel"], "whatsapp")
        self.assertEqual(wa_order.json()["order"]["order_status"], "awaiting_confirmation")

        with patch("app.services.agent_service.extract_order_input", return_value=mock_yes):
            wa_order_confirm = self.client_api.post(
                "/api/v1/webhooks/whatsapp/simulate",
                data={
                    "from_phone": "03121234567",
                    "sender_name": "Saad Ali",
                    "store_id": store_id,
                    "text": "YES",
                },
            )
        self.assertEqual(wa_order_confirm.status_code, 200)
        self.assertEqual(wa_order_confirm.json()["order"]["order_status"], "confirmed")
        self.assertEqual(wa_order_confirm.json()["order"]["order_channel"], "whatsapp")
        self.assertEqual(self.repo.get_product_by_sku("ATTA-01", store_id=store_id)["stock_quantity"], 21.0)

        inbox_resp = self.client_api.get("/api/v1/whatsapp/inbox", params={"store_id": store_id})
        self.assertEqual(inbox_resp.status_code, 200)
        self.assertGreaterEqual(inbox_resp.json()["count"], 3)

        # Non-order casual WhatsApp chat via Meta webhook metadata.display_phone_number -> filtered cleanly!
        casual_extract = (
            {
                "transcript_or_ocr_text": "Salam bhai kya haal hai, kal match dekhna",
                "detected_language": "roman_urdu",
                "intent": "non_order_chat",
                "is_order_related": False,
                "is_same_as_last_time": False,
                "payment_preference": "unspecified",
                "items": [],
                "edit_actions": [],
                "confirmation_reply": "none",
            },
            {"prompt_tokens": 25, "completion_tokens": 15, "total_tokens": 40},
        )
        orders_before = len(self.repo.list_orders(store_id=store_id))
        notifs_before = len(self.repo.list_notifications(phone="+92-315-9991111"))
        with patch("app.services.agent_service.extract_order_input", return_value=casual_extract):
            hook_resp = self.client_api.post(
                "/api/v1/webhooks/whatsapp",
                json={
                    "entry": [
                        {
                            "changes": [
                                {
                                    "value": {
                                        "metadata": {"display_phone_number": "923219876543"},
                                        "contacts": [{"wa_id": "923159991111", "profile": {"name": "Friend"}}],
                                        "messages": [
                                            {
                                                "from": "923159991111",
                                                "id": "wamid.casual.001",
                                                "type": "text",
                                                "text": {"body": "Salam bhai kya haal hai, kal match dekhna"},
                                            }
                                        ],
                                    }
                                }
                            ]
                        }
                    ]
                },
            )
        self.assertEqual(hook_resp.status_code, 200)
        self.assertEqual(len(self.repo.list_orders(store_id=store_id)), orders_before)
        self.assertEqual(len(self.repo.list_notifications(phone="+92-315-9991111")), notifs_before)
        inbox_after = self.client_api.get("/api/v1/whatsapp/inbox", params={"store_id": store_id}).json()["messages"]
        self.assertTrue(any(m["processing_status"] == "filtered_non_order" for m in inbox_after))

        # Verify outbound notifications endpoint
        notif_resp = self.client_api.get(
            "/api/v1/notifications", params={"phone": "+92-300-5550192", "store_id": store_id}
        )
        self.assertEqual(notif_resp.status_code, 200)
        self.assertGreaterEqual(notif_resp.json()["count"], 2)

    def test_04_green_api_webhook_and_provider_modes(self) -> None:
        # Ensure a store exists with owner phone +92-315-5237318 (matches Green-API wid 923155237318@c.us)
        owner_phone = "+92-315-5237318"
        existing = [
            s for s in self.repo.list_stores() if s.get("phone") == owner_phone
        ]
        if existing:
            wa_store_id = existing[0]["store_id"]
        else:
            created_store = self.repo.create_store(
                StoreCreate(
                    name="Fassi Kiryana & Wholesale",
                    location="G-10 Markaz, Islamabad",
                    phone=owner_phone,
                    owner_phone=owner_phone,
                    initial_items=[
                        StoreInitialItem(
                            sku="ATTA-01",
                            name="Chakki Atta (10kg Bag)",
                            aliases=["atta", "flour"],
                            category="Grains",
                            brand="Chakki",
                            unit="bag",
                            price=1450,
                            stock_quantity=25,
                            low_stock_threshold=5,
                        )
                    ],
                )
            )
            wa_store_id = created_store["store_id"]

        dummy_env = {
            "GREEN_API_URL": "https://7107.api.greenapi.com",
            "GREEN_API_ID_INSTANCE": "710722824093",
            "GREEN_API_TOKEN_INSTANCE": "dummy",
            "GREEN_API_WEBHOOK_URL": "https://combits-hacksphere-2026.onrender.com/api/v1/whatsapp/webhook",
        }
        with patch.dict(os.environ, dummy_env, clear=False):
            prov = self.client_api.get("/api/v1/whatsapp/provider")
            self.assertEqual(prov.status_code, 200)
            self.assertEqual(prov.json()["provider"], "green_api_dummy")
            self.assertEqual(prov.json()["green_api_id_instance"], "710722824093")

            ready = self.client_api.get("/api/v1/whatsapp/webhook")
            self.assertEqual(ready.status_code, 200)
            self.assertEqual(ready.json()["status"], "ready")
            self.assertEqual(ready.json()["provider"], "green_api_dummy")

            # Ignore group chat messages
            grp = self.client_api.post(
                "/api/v1/whatsapp/webhook",
                json={
                    "typeWebhook": "incomingMessageReceived",
                    "senderData": {"chatId": "120363000000@g.us", "sender": "923005550192@c.us"},
                    "messageData": {"typeMessage": "textMessage", "textMessageData": {"textMessage": "2 bag atta"}},
                },
            )
            self.assertEqual(grp.status_code, 200)
            self.assertEqual(grp.json()["status"], "ignored")

            mock_extract = (
                {
                    "transcript_or_ocr_text": "3 bag atta",
                    "detected_language": "roman_urdu",
                    "intent": "new_order",
                    "is_order_related": True,
                    "is_same_as_last_time": False,
                    "payment_preference": "cash",
                    "items": [
                        {
                            "raw_text": "3 bag atta",
                            "item": "atta",
                            "quantity": 3,
                            "quantity_text": "3",
                            "unit": "bag",
                            "brand": None,
                            "is_usual_reference": False,
                            "confidence": 0.96,
                        }
                    ],
                    "edit_actions": [],
                    "confirmation_reply": "none",
                },
                {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50},
            )
            green_payload = {
                "typeWebhook": "incomingMessageReceived",
                "instanceData": {"idInstance": 710722824093, "wid": "923155237318@c.us"},
                "idMessage": "GREEN_MSG_001",
                "senderData": {
                    "chatId": "923339998877@c.us",
                    "sender": "923339998877@c.us",
                    "senderName": "Bilal Ahmed",
                },
                "messageData": {
                    "typeMessage": "textMessage",
                    "textMessageData": {"textMessage": "3 bag atta"},
                },
            }
            with patch("app.services.agent_service.extract_order_input", return_value=mock_extract):
                hook = self.client_api.post("/api/v1/whatsapp/webhook", json=green_payload)
            self.assertEqual(hook.status_code, 200)
            hook_data = hook.json()
            self.assertIsNotNone(hook_data.get("order"), f"Unexpected webhook response: {hook_data}")
            self.assertEqual(hook_data["order"]["store_id"], wa_store_id)
            self.assertEqual(hook_data["order"]["order_status"], "awaiting_confirmation")
            self.assertEqual(hook_data["order"]["order_channel"], "whatsapp")
            self.assertEqual(hook_data["notification_receipt"]["provider"], "green_api_dummy")

            # Duplicate Green-API webhook delivery with same idMessage must be deduplicated
            dup = self.client_api.post("/api/v1/whatsapp/webhook", json=green_payload)
            self.assertEqual(dup.status_code, 200)
            self.assertTrue(dup.json().get("duplicate_ignored"))

        # Test live Green-API checkWhatsapp & sendMessage behavior when real token is set
        live_env = {**dummy_env, "GREEN_API_TOKEN_INSTANCE": "real_live_token_123"}
        with patch.dict(os.environ, live_env, clear=False):
            prov_live = self.client_api.get("/api/v1/whatsapp/provider")
            self.assertEqual(prov_live.json()["provider"], "green_api")

            fake_no_wa_resp = MagicMock(ok=True)
            fake_no_wa_resp.json.return_value = {"existsWhatsapp": False}
            with patch("app.services.notification_service.requests.post", return_value=fake_no_wa_resp) as mock_post:
                rejected = self.client_api.post(
                    "/api/v1/auth/request-otp",
                    json={"phone": "03451112233", "name": "No WA Live"},
                )
            self.assertEqual(rejected.status_code, 400)
            self.assertIn("not registered on WhatsApp", rejected.json()["detail"])
            self.assertIn("/waInstance710722824093/checkWhatsapp/real_live_token_123", mock_post.call_args.args[0])

            from app.services.notification_service import send_notification

            fake_send_resp = MagicMock(ok=True)
            fake_send_resp.json.return_value = {"idMessage": "LIVE-GREEN-999"}
            with patch("app.services.notification_service.requests.post", return_value=fake_send_resp) as mock_send:
                receipt = send_notification(
                    database=self.test_db,
                    recipient_phone="+92-300-5550192",
                    body="Test live Green-API order confirmation",
                    message_type="order_confirmation_request",
                    store_id=wa_store_id,
                )
            self.assertEqual(receipt["provider"], "green_api")
            self.assertEqual(receipt["status"], "sent")
            self.assertEqual(receipt["provider_response"]["idMessage"], "LIVE-GREEN-999")
            self.assertIn("/waInstance710722824093/sendMessage/real_live_token_123", mock_send.call_args.args[0])
            self.assertEqual(mock_send.call_args.kwargs["json"]["chatId"], "923005550192@c.us")

    def test_green_api_delivery_status_updates_inbox_and_settings(self) -> None:
        notification_id = f"TEST-{uuid.uuid4().hex}"
        inbox_message = self.repo.record_whatsapp_message(
            store_id="STORE-001",
            from_phone="+92-300-5550192",
            sender_name="Delivery Test",
            input_type="text",
            body="Please confirm",
        )
        self.repo.update_whatsapp_message_status(
            inbox_message["message_id"],
            processing_status="awaiting_confirmation",
            bot_reply="Reply with YES",
            reply_delivery_status="sent",
            reply_delivery_provider="green_api",
            reply_notification_id=notification_id,
        )
        self.test_db.notifications.insert_one(
            {
                "notification_id": notification_id,
                "provider": "green_api",
                "provider_response": {"idMessage": "GREEN-DELIVERY-001"},
                "status": "sent",
            }
        )

        payload = {
            "typeWebhook": "outgoingMessageStatus",
            "instanceData": {"idInstance": "test"},
            "sendByApi": True,
            "idMessage": "GREEN-DELIVERY-001",
            "status": "delivered",
            "timestamp": 1710000000,
        }
        with patch.dict(os.environ, {"GREEN_API_ID_INSTANCE": "test"}):
            mismatch = {**payload, "instanceData": {"idInstance": "other"}}
            ignored = self.client_api.post("/api/v1/whatsapp/webhook", json=mismatch)
            self.assertEqual(ignored.json()["reason"], "instance_mismatch")

            delivered = self.client_api.post("/api/v1/whatsapp/webhook", json=payload)
            self.assertEqual(delivered.json()["delivery_status"], "delivered")

            read = self.client_api.post(
                "/api/v1/whatsapp/webhook",
                json={**payload, "status": "read", "description": "Read"},
            )
            self.assertEqual(read.json()["delivery_status"], "read")

            stale = self.client_api.post(
                "/api/v1/whatsapp/webhook",
                json={**payload, "status": "sent"},
            )
            self.assertEqual(stale.json()["status"], "success")

        updated_notification = self.test_db.notifications.find_one(
            {"notification_id": notification_id}
        )
        updated_inbox = self.test_db.whatsapp_messages.find_one(
            {"message_id": inbox_message["message_id"]}
        )
        self.assertEqual(updated_notification["provider_delivery_status"], "read")
        self.assertEqual(updated_inbox["reply_delivery_status"], "read")
        self.assertEqual(updated_inbox["reply_delivery_description"], "Read")

        with patch.dict(
            os.environ,
            {
                "GREEN_API_URL": "https://api.green-api.com",
                "GREEN_API_ID_INSTANCE": "test-instance",
                "GREEN_API_TOKEN_INSTANCE": "real-token",
            },
        ):
            from app.services.notification_service import configure_green_api_webhook

            response = MagicMock()
            response.json.return_value = {"saveSettings": True}
            with patch(
                "app.services.notification_service.requests.post",
                return_value=response,
            ) as mock_post:
                configured = configure_green_api_webhook("https://example.test/whatsapp")
        self.assertEqual(configured["status"], "configured")
        self.assertEqual(mock_post.call_args.kwargs["json"]["outgoingWebhook"], "yes")


if __name__ == "__main__":
    unittest.main(verbosity=2)
