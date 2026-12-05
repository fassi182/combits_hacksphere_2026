from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database.mongodb import get_database  # noqa: E402
from app.database.repositories import StoreRepository  # noqa: E402
from app.main import app  # noqa: E402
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
            json={"phone": "+92-321-9876543", "otp": "000000"},
        )
        self.assertEqual(wrong_resp.status_code, 400)

        # Correct OTP succeeds and issues Bearer token
        ver_resp = self.client_api.post(
            "/api/v1/auth/verify-otp",
            json={"phone": "03219876543", "otp": otp_code, "name": "Ayesha Khan"},
        )
        self.assertEqual(ver_resp.status_code, 200)
        ver_data = ver_resp.json()
        token = ver_data["token"]
        self.assertTrue(ver_data["user"]["is_verified"])
        self.assertEqual(ver_data["customer"]["phone"], "+92-321-9876543")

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
