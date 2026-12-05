from pathlib import Path
from datetime import timedelta
import sys
import unittest
from unittest.mock import patch
import uuid
import os

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database.mongodb import get_database  # noqa: E402
from app.database.repositories import StoreRepository  # noqa: E402
from app.main import app  # noqa: E402
from app.models.schemas import OrderCreate, ProductCreate  # noqa: E402
from app.routes.deps import get_repository  # noqa: E402
from app.services.export_service import (  # noqa: E402
    export_ledger_csv,
    export_stock_csv,
    format_whatsapp_confirmation,
    generate_invoice_pdf,
)
from app.services.order_engine import (  # noqa: E402
    check_quantity_sanity,
    compute_line_price,
    find_substitute_with_diff,
    match_product_candidates,
    normalize_local_quantity_and_unit,
)
from app.services.seed_service import seed_database  # noqa: E402


class TestAgentEngineAndExports(unittest.TestCase):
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
        cls.test_db_name = f"hackathon_db_agent_test_{uuid.uuid4().hex[:8]}"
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

    def test_01_local_unit_normalization_and_bulk_math(self) -> None:
        dedh = normalize_local_quantity_and_unit(1.5, "dedh", "darjan", catalog_unit="dozen")
        self.assertEqual(dedh["quantity"], 1.5)
        self.assertEqual(dedh["unit"], "dozen")
        self.assertFalse(dedh["unit_conflict"])

        paao = normalize_local_quantity_and_unit(1, "paao", "paao", catalog_unit="kg")
        self.assertEqual(paao["quantity"], 0.25)
        self.assertEqual(paao["unit"], "kg")

        two_paao = normalize_local_quantity_and_unit(2, "2 paao", "paao", catalog_unit="kg")
        self.assertEqual(two_paao["quantity"], 0.5)

        conflict = normalize_local_quantity_and_unit(2, "2", "piece", catalog_unit="dozen")
        self.assertTrue(conflict["unit_conflict"])

        rice = self.repo.get_product_by_sku("RICE-01")
        bulk = compute_line_price(rice, 10)
        self.assertTrue(bulk["bulk_applied"])
        self.assertEqual(bulk["unit_price"], 300.0)
        self.assertEqual(bulk["line_total"], 3000.0)
        self.assertEqual(bulk["discount"], 200.0)

    def test_02_history_ranking_substitute_and_learning(self) -> None:
        products = self.repo.list_products()
        hist_bundle = self.repo.get_customer_history("CUST-0001")

        # Tariq Mahmood bought RICE-01 before -> chawal resolves to RICE-01
        matched = match_product_candidates(
            "chawal",
            None,
            products,
            customer=hist_bundle["customer"],
            order_history=hist_bundle["order_history"],
        )
        self.assertEqual(matched["status"], "matched")
        self.assertEqual(matched["product"]["sku"], "RICE-01")

        # New customer with no history -> chawal is ambiguous (320 vs 270)
        ambiguous = match_product_candidates("chawal", None, products)
        self.assertEqual(ambiguous["status"], "ambiguous")

        # Owner teaches "chawal" -> RICE-02 -> persists into future matching
        learn_resp = self.client_api.post(
            "/api/v1/agent/learn",
            json={"phrase": "special chawal", "corrected_sku": "RICE-02", "notes": "Owner preference"},
        )
        self.assertEqual(learn_resp.status_code, 200)
        learned = match_product_candidates(
            "special chawal",
            None,
            products,
            learned_corrections=self.repo.list_matching_corrections(),
        )
        self.assertEqual(learned["product"]["sku"], "RICE-02")

        # Substitute diff: MILK-01 (290, 0 stock) -> MILK-02 (270, Rs 20 cheaper)
        milk1 = self.repo.get_product_by_sku("MILK-01")
        sub = find_substitute_with_diff(milk1, 1, products)
        self.assertIsNotNone(sub)
        self.assertEqual(sub["substitute"]["sku"], "MILK-02")
        self.assertEqual(sub["price_diff"], 20.0)
        self.assertIn("Rs 20 cheaper", sub["diff_label"])

        # Sanity check: 500 kg sugar for household
        sugar = self.repo.get_product_by_sku("SUG-01")
        sanity = check_quantity_sanity("household", sugar, 500)
        self.assertIsNotNone(sanity)
        self.assertEqual(sanity["suggested_quantity"], 5.0)

    def test_03_end_to_end_voice_substitute_edit_packed_guard_and_pdf(self) -> None:
        # Turn 1: Mixed voice order from Tariq Mahmood
        mock_extract_1 = (
            {
                "transcript_or_ocr_text": "2 kg chawal, dedh dozen anday, aur wohi doodh jo pichli baar liya tha",
                "detected_language": "mixed",
                "intent": "new_order",
                "is_same_as_last_time": False,
                "payment_preference": "cash",
                "items": [
                    {"raw_text": "2 kg chawal", "item": "chawal", "quantity": 2, "quantity_text": "2", "unit": "kg", "brand": None, "is_usual_reference": False, "confidence": 0.96},
                    {"raw_text": "dedh dozen anday", "item": "anday", "quantity": 1.5, "quantity_text": "dedh", "unit": "dozen", "brand": None, "is_usual_reference": False, "confidence": 0.94},
                    {"raw_text": "wohi doodh jo pichli baar liya tha", "item": "doodh", "quantity": 1, "quantity_text": "1", "unit": "pack", "brand": None, "is_usual_reference": True, "confidence": 0.93},
                ],
                "edit_actions": [],
                "confirmation_reply": "none",
            },
            {"prompt_tokens": 110, "completion_tokens": 60, "total_tokens": 170},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=mock_extract_1):
            r1 = self.client_api.post(
                "/api/v1/agent/process",
                data={
                    "customer_phone": "+92-300-5550192",
                    "customer_name": "Tariq Mahmood",
                    "input_type": "voice",
                    "text": "2 kg chawal, dedh dozen anday, aur wohi doodh jo pichli baar liya tha",
                    "session_id": "sess-e2e-tariq",
                },
            )
        self.assertEqual(r1.status_code, 200)
        b1 = r1.json()
        self.assertTrue(b1["needs_clarification"])
        self.assertIn("Rs 20 cheaper", b1["reply"])
        self.assertEqual(b1["token_usage"]["total_tokens"], 170)

        # Turn 2: Accept Tarang substitute -> enters awaiting_confirmation & sends WhatsApp confirm request
        mock_extract_2 = (
            {
                "transcript_or_ocr_text": "Yes, add Tarang",
                "detected_language": "english",
                "intent": "confirm_reply",
                "is_same_as_last_time": False,
                "payment_preference": "cash",
                "items": [],
                "edit_actions": [],
                "confirmation_reply": "substitute_accept",
            },
            {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=mock_extract_2):
            r2 = self.client_api.post(
                "/api/v1/agent/process",
                data={
                    "customer_phone": "+92-300-5550192",
                    "input_type": "text",
                    "text": "Yes, add Tarang",
                    "session_id": "sess-e2e-tariq",
                },
            )
        self.assertEqual(r2.status_code, 200)
        b2 = r2.json()
        self.assertTrue(b2["awaiting_confirmation"])
        self.assertEqual(b2["order"]["order_status"], "awaiting_confirmation")
        self.assertEqual(self.repo.get_available_stock("RICE-01"), 45.0)

        # Turn 2b: Customer replies YES -> confirms order & deducts stock
        mock_extract_2b = (
            {
                "transcript_or_ocr_text": "YES, Confirm Order",
                "detected_language": "english",
                "intent": "confirm_reply",
                "is_same_as_last_time": False,
                "payment_preference": "cash",
                "items": [],
                "edit_actions": [],
                "confirmation_reply": "yes",
            },
            {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=mock_extract_2b):
            r2b = self.client_api.post(
                "/api/v1/agent/process",
                data={
                    "customer_phone": "+92-300-5550192",
                    "input_type": "text",
                    "text": "YES, Confirm Order",
                    "session_id": "sess-e2e-tariq",
                },
            )
        self.assertEqual(r2b.status_code, 200)
        b2b = r2b.json()
        self.assertFalse(b2b["needs_clarification"])
        order = b2b["order"]
        self.assertIsNotNone(order)
        # 2*320 (640) + 1.5*360 (540) + 1*270 (270) = 1450
        self.assertEqual(order["total_amount"], 1450.0)
        self.assertEqual(self.repo.get_available_stock("RICE-01"), 43.0)
        self.assertEqual(self.repo.get_available_stock("MILK-02"), 23.0)

        # Turn 3: Post-confirmation edit ("Make the rice 5 kg and remove the eggs") -> v2 invoice
        mock_extract_3 = (
            {
                "transcript_or_ocr_text": "Make the rice 5 kg and remove the eggs.",
                "detected_language": "english",
                "intent": "edit_order",
                "is_same_as_last_time": False,
                "payment_preference": "unspecified",
                "items": [],
                "edit_actions": [
                    {"action": "update_quantity", "target_item": "rice", "new_quantity": 5, "new_unit": "kg", "new_delivery_date": None},
                    {"action": "remove", "target_item": "eggs", "new_quantity": None, "new_unit": None, "new_delivery_date": None},
                ],
                "confirmation_reply": "none",
            },
            {"prompt_tokens": 65, "completion_tokens": 35, "total_tokens": 100},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=mock_extract_3):
            r3 = self.client_api.post(
                "/api/v1/agent/process",
                data={
                    "customer_phone": "+92-300-5550192",
                    "input_type": "text",
                    "text": "Make the rice 5 kg and remove the eggs.",
                    "session_id": "sess-e2e-tariq",
                },
            )
        self.assertEqual(r3.status_code, 200)
        v2_order = r3.json()["order"]
        self.assertEqual(v2_order["order_version"], 2)
        # 5*320 (1600) + 1*270 (270) = 1870
        self.assertEqual(v2_order["total_amount"], 1870.0)
        self.assertEqual(self.repo.get_available_stock("RICE-01"), 40.0)
        self.assertEqual(self.repo.get_available_stock("EGG-01"), 15.0)

        # Test English & Urdu PDF exports + WhatsApp + Stock/Ledger CSV
        pdf_en = self.client_api.get(f"/api/v1/orders/{v2_order['order_id']}/invoice.pdf", params={"lang": "en"})
        self.assertEqual(pdf_en.status_code, 200)
        self.assertTrue(pdf_en.content.startswith(b"%PDF"))

        pdf_ur = self.client_api.get(f"/api/v1/orders/{v2_order['order_id']}/invoice.pdf", params={"lang": "ur"})
        self.assertEqual(pdf_ur.status_code, 200)
        self.assertTrue(pdf_ur.content.startswith(b"%PDF"))

        stock_csv = self.client_api.get("/api/v1/exports/stock.csv")
        self.assertEqual(stock_csv.status_code, 200)
        self.assertIn("RICE-01", stock_csv.text)

        ledger_csv = self.client_api.get("/api/v1/exports/ledger.csv")
        self.assertEqual(ledger_csv.status_code, 200)
        self.assertIn(v2_order["order_id"], ledger_csv.text)

        # Traceability summary & JSON export checks
        trace_sum = self.client_api.get("/api/v1/logs/summary")
        self.assertEqual(trace_sum.status_code, 200)
        ts_data = trace_sum.json()["trace_summary"]
        self.assertGreaterEqual(ts_data["total_runs"], 3)
        self.assertGreaterEqual(ts_data["total_tokens"], 300)

        trace_json = self.client_api.get("/api/v1/exports/traces.json")
        self.assertEqual(trace_json.status_code, 200)
        tj_body = trace_json.json()
        self.assertTrue(
            any(
                {st.get("step") for st in lg.get("extracted_data", {}).get("pipeline_steps", [])}.issuperset(
                    {"gemini_extraction", "customer_memory_lookup", "unit_normalization_and_matching", "stock_and_pricing_engine", "risk_guardrails"}
                )
                for lg in tj_body["logs"]
            )
        )

        # Turn 4: Owner marks order packed -> next edit must be BLOCKED and alert owner!
        pack_resp = self.client_api.patch(
            f"/api/v1/orders/{v2_order['order_id']}/status",
            json={"order_status": "packed"},
        )
        self.assertEqual(pack_resp.status_code, 200)
        self.assertEqual(pack_resp.json()["order"]["order_status"], "packed")

        mock_extract_4 = (
            {
                "transcript_or_ocr_text": "Deliver tomorrow instead.",
                "detected_language": "english",
                "intent": "edit_order",
                "is_same_as_last_time": False,
                "payment_preference": "unspecified",
                "items": [],
                "edit_actions": [
                    {"action": "change_delivery_date", "target_item": None, "new_quantity": None, "new_unit": None, "new_delivery_date": "tomorrow"}
                ],
                "confirmation_reply": "none",
            },
            {"prompt_tokens": 35, "completion_tokens": 20, "total_tokens": 55},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=mock_extract_4):
            r4 = self.client_api.post(
                "/api/v1/agent/process",
                data={
                    "customer_phone": "+92-300-5550192",
                    "input_type": "text",
                    "text": "Deliver tomorrow instead.",
                    "session_id": "sess-e2e-tariq",
                },
            )
        self.assertEqual(r4.status_code, 200)
        self.assertIn("packed_edit_blocked", r4.json()["risk_flags"])
        self.assertIsNotNone(r4.json().get("owner_approval"))

    def test_04_risky_messages_duplicate_fraud_and_complaint(self) -> None:
        # 1. Duplicate within 2 minutes
        sugar_order = (
            {
                "transcript_or_ocr_text": "2 kg cheeni",
                "detected_language": "roman_urdu",
                "intent": "new_order",
                "is_same_as_last_time": False,
                "payment_preference": "cash",
                "items": [
                    {"raw_text": "2 kg cheeni", "item": "cheeni", "quantity": 2, "quantity_text": "2", "unit": "kg", "brand": None, "is_usual_reference": False, "confidence": 0.95}
                ],
                "edit_actions": [],
                "confirmation_reply": "none",
            },
            {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=sugar_order):
            first = self.client_api.post(
                "/api/v1/agent/process",
                data={"customer_phone": "+92-300-1112223", "customer_name": "Bilal", "text": "2 kg cheeni", "session_id": "dup-1"},
            )
            self.assertEqual(first.status_code, 200)
            self.assertIsNotNone(first.json()["order"])

            dup = self.client_api.post(
                "/api/v1/agent/process",
                data={"customer_phone": "+92-300-1112223", "customer_name": "Bilal", "text": "2 kg cheeni", "session_id": "dup-2"},
            )
            self.assertEqual(dup.status_code, 200)
            self.assertIn("duplicate_order", dup.json()["risk_flags"])
            self.assertTrue(dup.json()["needs_clarification"])

        # 2. Large credit order from new number -> queued for owner approval
        large_credit = (
            {
                "transcript_or_ocr_text": "60 kg basmati rice on credit",
                "detected_language": "english",
                "intent": "new_order",
                "is_same_as_last_time": False,
                "payment_preference": "credit",
                "items": [
                    {"raw_text": "60 kg basmati rice", "item": "basmati", "quantity": 60, "quantity_text": "60", "unit": "kg", "brand": "Super Kernel", "is_usual_reference": False, "confidence": 0.97}
                ],
                "edit_actions": [],
                "confirmation_reply": "none",
            },
            {"prompt_tokens": 45, "completion_tokens": 25, "total_tokens": 70},
        )
        # Wait: stock of RICE-01 is 40kg, so use 30kg * 300 = 9000 (>5000 credit limit on new number) as wholesale!
        large_credit[0]["items"][0]["quantity"] = 30
        large_credit[0]["items"][0]["quantity_text"] = "30"
        with patch("app.services.agent_service.extract_order_input", return_value=large_credit):
            fraud_resp = self.client_api.post(
                "/api/v1/agent/process",
                data={
                    "customer_phone": "+92-311-9998887",
                    "customer_name": "Unknown Buyer",
                    "customer_type": "wholesale",
                    "payment_method": "credit",
                    "text": "30 kg basmati rice on credit",
                    "session_id": "fraud-1",
                },
            )
        self.assertEqual(fraud_resp.status_code, 200)
        fb = fraud_resp.json()
        self.assertIn("high_value_credit_new_number", fb["risk_flags"])
        self.assertEqual(fb["order"]["order_status"], "pending_approval")
        self.assertIsNotNone(fb.get("owner_approval"))

        # 3. Complaint routed to owner
        complaint_extract = (
            {
                "transcript_or_ocr_text": "Kal wale anday kharab niklay thay",
                "detected_language": "roman_urdu",
                "intent": "complaint",
                "is_same_as_last_time": False,
                "payment_preference": "unspecified",
                "items": [],
                "edit_actions": [],
                "confirmation_reply": "none",
                "complaint_or_question_summary": "Eggs from yesterday were spoiled",
            },
            {"prompt_tokens": 30, "completion_tokens": 18, "total_tokens": 48},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=complaint_extract):
            comp_resp = self.client_api.post(
                "/api/v1/agent/process",
                data={"customer_phone": "+92-300-5550192", "text": "Kal wale anday kharab niklay thay", "session_id": "comp-1"},
            )
        self.assertEqual(comp_resp.status_code, 200)
        self.assertIn("out_of_scope_routed", comp_resp.json()["risk_flags"])
        self.assertEqual(comp_resp.json()["owner_approval"]["risk_type"], "customer_complaint")

    def test_05_daily_summary_and_ledger_exclude_previous_day(self) -> None:
        from app.database.mongodb import utc_now

        before = self.repo.get_daily_summary()
        yesterday = utc_now() - timedelta(days=2)
        self.test_db.orders.insert_one(
            {
                "order_id": "ORD-OLD-DAY-TEST",
                "store_id": "STORE-001",
                "customer_id": "CUST-0001",
                "customer_name": "Prior Day Test",
                "order_status": "delivered",
                "payment_method": "cash",
                "total_amount": 99999,
                "items": [],
                "created_at": yesterday,
            }
        )
        self.test_db.transactions.insert_one(
            {
                "transaction_id": "TXN-OLD-DAY-TEST",
                "customer_id": "CUST-0001",
                "transaction_type": "payment",
                "amount": 99999,
                "description": "Prior day test transaction",
                "created_at": yesterday,
            }
        )

        after = self.repo.get_daily_summary()
        self.assertEqual(after["total_orders"], before["total_orders"])
        self.assertEqual(after["total_sales_revenue"], before["total_sales_revenue"])

        ledger = self.client_api.get("/api/v1/exports/ledger.csv")
        self.assertEqual(ledger.status_code, 200)
        self.assertNotIn("ORD-OLD-DAY-TEST", ledger.text)
        self.assertNotIn("TXN-OLD-DAY-TEST", ledger.text)

    def test_06_duplicate_sku_edit_reconciles_total_stock_quantity(self) -> None:
        start_stock = self.repo.get_available_stock("RICE-01")
        order = self.repo.create_order(
            OrderCreate(
                customer_id="CUST-0001",
                customer_name="Tariq Mahmood",
                customer_phone="+92-300-5550192",
                items=[
                    {
                        "sku": "RICE-01",
                        "name": "Basmati Rice",
                        "quantity": 1,
                        "unit": "kg",
                        "unit_price": 320,
                        "line_total": 320,
                    },
                    {
                        "sku": "RICE-01",
                        "name": "Basmati Rice",
                        "quantity": 2,
                        "unit": "kg",
                        "unit_price": 320,
                        "line_total": 640,
                    },
                ],
                subtotal=960,
                total_amount=960,
                order_status="confirmed",
            )
        )
        self.repo.confirm_order_and_deduct_stock(order["order_id"])
        self.assertEqual(self.repo.get_available_stock("RICE-01"), start_stock - 3)

        self.repo.apply_order_edit(
            order_id=order["order_id"],
            updated_items=[
                {
                    "sku": "RICE-01",
                    "name": "Basmati Rice",
                    "quantity": 2,
                    "unit": "kg",
                    "unit_price": 320,
                    "line_total": 640,
                },
                {
                    "sku": "RICE-01",
                    "name": "Basmati Rice",
                    "quantity": 3,
                    "unit": "kg",
                    "unit_price": 320,
                    "line_total": 960,
                },
            ],
            subtotal=1600,
            discount=0,
            total_amount=1600,
            line_diffs=[],
        )
        self.assertEqual(self.repo.get_available_stock("RICE-01"), start_stock - 5)

    def test_07_new_items_append_to_pending_clarification_and_track_reply_status(self) -> None:
        self.repo.create_product(
            ProductCreate(
                store_id="STORE-001",
                sku="SALT-TEST",
                name="Table Salt",
                aliases=["namak"],
                unit="kg",
                price=50,
                stock_quantity=20,
            )
        )
        phone = "+92-300-1112244"
        session_id = f"wa-{phone}-STORE-001"
        self.test_db.conversations.insert_one(
            {
                "session_id": session_id,
                "customer_phone": phone,
                "store_id": "STORE-001",
                "order_channel": "whatsapp",
                "pending_questions": [
                    {
                        "type": "ambiguous_item",
                        "quantity": 3,
                        "question": (
                            "For 'chawal', which option would you like: "
                            "Super Kernel Basmati Rice or Sella Rice?"
                        ),
                        "candidates": [
                            {
                                "sku": "RICE-01",
                                "name": "Super Kernel Basmati Rice",
                                "brand": "Super Kernel",
                            },
                            {"sku": "RICE-02", "name": "Sella Rice", "brand": "Generic"},
                        ],
                    }
                ],
                "draft_items": [
                    {
                        "sku": "SUG-01",
                        "name": "White Refined Sugar",
                        "quantity": 5,
                        "unit": "kg",
                        "unit_price": 155,
                        "base_subtotal": 775,
                        "item_discount": 0,
                        "line_total": 775,
                    }
                ],
                "draft_payment_method": "cash",
                "draft_source": "text",
                "draft_risk_flags": [],
                "active_order_id": None,
            }
        )
        extraction = (
            {
                "transcript_or_ocr_text": "namak one kg",
                "detected_language": "mixed",
                "intent": "new_order",
                "is_order_related": True,
                "is_same_as_last_time": False,
                "payment_preference": "unspecified",
                "items": [
                    {
                        "raw_text": "namak one kg",
                        "item": "namak",
                        "quantity": 1,
                        "quantity_text": "one",
                        "unit": "kg",
                        "brand": None,
                        "is_usual_reference": False,
                        "confidence": 0.95,
                    }
                ],
                "edit_actions": [],
                "confirmation_reply": "none",
                "clarification_value": None,
            },
            {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        )

        failed_delivery = {
            "status": "provider_error",
            "provider": "green_api",
            "notification_id": "MSG-FAILED-TEST",
            "provider_response": {"status_code": 503},
        }
        with (
            patch("app.services.agent_service.extract_order_input", return_value=extraction),
            patch("app.routes.webhooks.send_notification", return_value=failed_delivery),
        ):
            response = self.client_api.post(
                "/api/v1/webhooks/whatsapp/simulate",
                data={
                    "from_phone": phone,
                    "sender_name": "Test Customer",
                    "store_id": "STORE-001",
                    "text": "namak one kg",
                },
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("chawal", body["reply"])
        self.assertIn("Table Salt", body["reply"])
        self.assertEqual(body["notification_receipt"]["status"], "provider_error")
        saved_session = self.test_db.conversations.find_one({"session_id": session_id})
        self.assertEqual(
            {item["sku"] for item in saved_session["draft_items"]},
            {"SUG-01", "SALT-TEST"},
        )
        self.assertEqual(saved_session["pending_questions"][0]["type"], "ambiguous_item")

        inbox_message = self.test_db.whatsapp_messages.find_one(
            {"message_id": body["inbox_message_id"]}
        )
        self.assertEqual(inbox_message["reply_delivery_status"], "provider_error")
        self.assertEqual(inbox_message["reply_delivery_provider"], "green_api")

        rice_choice = (
            {
                "transcript_or_ocr_text": "Sella Rice",
                "detected_language": "english",
                "intent": "new_order",
                "is_order_related": True,
                "is_same_as_last_time": False,
                "payment_preference": "unspecified",
                "items": [
                    {
                        "raw_text": "Sella Rice",
                        "item": "Sella Rice",
                        "quantity": 3,
                        "quantity_text": "3",
                        "unit": "kg",
                        "brand": None,
                        "is_usual_reference": False,
                        "confidence": 0.95,
                    }
                ],
                "edit_actions": [],
                "confirmation_reply": "none",
                "clarification_value": None,
            },
            {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        )
        with patch("app.services.agent_service.extract_order_input", return_value=rice_choice):
            confirmed_prompt = self.client_api.post(
                "/api/v1/webhooks/whatsapp/simulate",
                data={
                    "from_phone": phone,
                    "sender_name": "Test Customer",
                    "store_id": "STORE-001",
                    "text": "Sella Rice",
                },
            )
        self.assertEqual(confirmed_prompt.status_code, 200)
        order = confirmed_prompt.json()["order"]
        self.assertEqual(order["order_status"], "awaiting_confirmation")
        self.assertEqual(
            {item["sku"] for item in order["items"]},
            {"SUG-01", "SALT-TEST", "RICE-02"},
        )
        self.assertEqual(
            confirmed_prompt.json()["notification_receipt"]["status"], "simulated_sent"
        )
        final_inbox = self.test_db.whatsapp_messages.find_one(
            {"message_id": confirmed_prompt.json()["inbox_message_id"]}
        )
        self.assertEqual(final_inbox["reply_delivery_status"], "simulated_sent")


class TestGeminiTransientRetry(unittest.TestCase):
    def test_structured_generation_retries_one_transient_service_error(self) -> None:
        from types import SimpleNamespace

        from google.genai.errors import ServerError

        from app.services import gemini

        response = SimpleNamespace(
            text='{"intent":"new_order"}',
            usage_metadata=None,
        )
        with (
            patch.object(
                gemini.client.models,
                "generate_content",
                side_effect=[
                    ServerError(
                        503,
                        {"error": {"message": "temporarily unavailable", "status": "UNAVAILABLE"}},
                    ),
                    response,
                ],
            ) as generate,
            patch("app.services.gemini.sleep") as sleep,
        ):
            extracted, _ = gemini.generate_structured_json("test prompt")

        self.assertEqual(extracted, {"intent": "new_order"})
        self.assertEqual(generate.call_count, 2)
        sleep.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
