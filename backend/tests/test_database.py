from pathlib import Path
import sys
import unittest
import uuid

from bson import Decimal128
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database.mongodb import client, get_database, test_connection  # noqa: E402
from app.database.repositories import StoreRepository  # noqa: E402
from app.main import app  # noqa: E402
from app.models.schemas import ProductUpdate  # noqa: E402
from app.routes.deps import get_repository  # noqa: E402
from app.services.seed_service import seed_database  # noqa: E402


class TestDatabaseAndAPI(unittest.TestCase):
    """Isolated integration tests against a dedicated temporary MongoDB database."""

    test_db_name: str
    test_db = None
    repo: StoreRepository
    client_api: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        cls.test_db_name = f"hackathon_db_test_{uuid.uuid4().hex[:8]}"
        cls.test_db = get_database(cls.test_db_name)
        cls.repo = StoreRepository(database=cls.test_db)

        app.dependency_overrides[get_repository] = lambda: cls.repo
        cls.client_api = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.clear()
        if cls.test_db is not None:
            for col_name in cls.test_db.list_collection_names():
                cls.test_db.drop_collection(col_name)

    def test_01_mongodb_connection(self) -> None:
        self.assertTrue(test_connection())

    def test_02_seed_idempotency_and_collections(self) -> None:
        first_run = seed_database(database=self.test_db)
        self.assertEqual(first_run["products"]["inserted"], 6)
        self.assertEqual(first_run["customers"]["customers_inserted"], 1)
        self.assertEqual(first_run["customers"]["history_inserted"], 1)

        # Verify indexes & collections exist
        collections = set(self.test_db.list_collection_names())
        self.assertTrue(
            {"products", "customers", "inventory_logs", "order_history"}.issubset(collections)
        )

        # Modify a seeded product and verify re-seeding neither duplicates nor overwrites it
        self.repo.update_product("SUG-01", ProductUpdate(price=160))
        second_run = seed_database(database=self.test_db)
        self.assertEqual(second_run["products"]["inserted"], 0)
        self.assertEqual(second_run["products"]["skipped_existing"], 6)
        self.assertEqual(second_run["customers"]["customers_inserted"], 0)
        self.assertEqual(second_run["customers"]["customers_skipped_existing"], 1)
        self.assertEqual(self.test_db.products.count_documents({}), 6)
        self.assertEqual(self.test_db.customers.count_documents({}), 1)

        sugar = self.repo.get_product_by_sku("SUG-01")
        self.assertEqual(sugar["price"], 160.0)

        # Restore original price for subsequent tests
        self.repo.update_product("SUG-01", ProductUpdate(price=155))

    def test_03_product_alias_search_and_crud(self) -> None:
        resp = self.client_api.get("/api/v1/products", params={"search": "chawal"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        skus = {p["sku"] for p in data["products"]}
        self.assertEqual(skus, {"RICE-01", "RICE-02"})

        doodh_resp = self.client_api.get("/api/v1/products", params={"search": "doodh"})
        self.assertEqual(doodh_resp.status_code, 200)
        doodh_skus = {p["sku"] for p in doodh_resp.json()["products"]}
        self.assertEqual(doodh_skus, {"MILK-01", "MILK-02"})

        # Create & retrieve a new product
        create_resp = self.client_api.post(
            "/api/v1/products",
            json={
                "sku": "OIL-01",
                "name": "Dalda Cooking Oil (1L)",
                "aliases": ["oil", "tail"],
                "category": "Oils",
                "brand": "Dalda",
                "unit": "pack",
                "price": 540,
                "stock_quantity": 20,
                "low_stock_threshold": 5,
            },
        )
        self.assertEqual(create_resp.status_code, 201)
        get_resp = self.client_api.get("/api/v1/products/OIL-01")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["product"]["price"], 540.0)

    def test_04_customer_history_and_credit_decimal128(self) -> None:
        raw_customer = self.test_db.customers.find_one({"customer_id": "CUST-0001"})
        self.assertIsNotNone(raw_customer)
        self.assertIsInstance(raw_customer["credit_limit"], Decimal128)
        self.assertIsInstance(raw_customer["current_credit_balance"], Decimal128)

        hist_resp = self.client_api.get("/api/v1/customers/CUST-0001/history")
        self.assertEqual(hist_resp.status_code, 200)
        body = hist_resp.json()
        self.assertEqual(body["customer"]["name"], "Tariq Mahmood")
        self.assertEqual(body["customer"]["credit_limit"], 5000.0)
        self.assertEqual(body["customer"]["current_credit_balance"], 1200.0)
        self.assertEqual(len(body["order_history"]), 1)
        self.assertEqual(body["order_history"][0]["order_id"], "ORD-HIST-0001")

        # Valid credit charge within limit (1200 + 800 = 2000 <= 5000)
        credit_resp = self.client_api.patch(
            "/api/v1/customers/CUST-0001/credit",
            json={
                "amount": 800,
                "transaction_type": "credit",
                "payment_method": "credit",
                "description": "Order credit charge",
            },
        )
        self.assertEqual(credit_resp.status_code, 200)
        self.assertEqual(
            credit_resp.json()["customer"]["current_credit_balance"], 2000.0
        )

        # Exceeding credit limit (2000 + 4000 > 5000) must fail
        over_resp = self.client_api.patch(
            "/api/v1/customers/CUST-0001/credit",
            json={
                "amount": 4000,
                "transaction_type": "credit",
                "payment_method": "credit",
                "description": "Over limit attempt",
            },
        )
        self.assertEqual(over_resp.status_code, 400)

        # Verify transaction was recorded
        tx_resp = self.client_api.get(
            "/api/v1/transactions", params={"customer_id": "CUST-0001"}
        )
        self.assertEqual(tx_resp.status_code, 200)
        self.assertGreaterEqual(tx_resp.json()["count"], 1)

    def test_05_orders_do_not_auto_deduct_stock_until_confirmed(self) -> None:
        stock_before = self.repo.get_available_stock("RICE-01")

        order_resp = self.client_api.post(
            "/api/v1/orders",
            json={
                "order_id": "ORD-TEST-001",
                "customer_id": "CUST-0001",
                "customer_name": "Tariq Mahmood",
                "customer_phone": "+92-300-5550192",
                "items": [
                    {
                        "sku": "RICE-01",
                        "name": "Super Kernel Basmati Rice",
                        "quantity": 2,
                        "unit": "kg",
                        "unit_price": 320,
                    }
                ],
                "subtotal": 640,
                "discount": 0,
                "total_amount": 640,
                "payment_method": "cash",
                "payment_status": "unpaid",
                "order_status": "new",
                "source": "voice",
                "risk_flags": [],
            },
        )
        self.assertEqual(order_resp.status_code, 201)
        self.assertEqual(
            self.repo.get_available_stock("RICE-01"),
            stock_before,
            "Stock must NOT be deducted before order confirmation",
        )

        # Confirm order -> deducts stock atomically and writes inventory_log
        confirm_resp = self.client_api.post("/api/v1/orders/ORD-TEST-001/confirm")
        self.assertEqual(confirm_resp.status_code, 200)
        self.assertEqual(confirm_resp.json()["order"]["order_status"], "confirmed")
        self.assertEqual(self.repo.get_available_stock("RICE-01"), stock_before - 2.0)

        orders_resp = self.client_api.get("/api/v1/orders")
        self.assertEqual(orders_resp.status_code, 200)
        self.assertTrue(
            any(o["order_id"] == "ORD-TEST-001" for o in orders_resp.json()["orders"])
        )

    def test_06_inventory_logs_and_non_negative_guard(self) -> None:
        # Attempt to deduct more than MILK-01 stock (0 packs)
        bad_adjust = self.client_api.post(
            "/api/v1/inventory/MILK-01/adjust",
            json={
                "quantity_changed": -2,
                "operation_type": "deduction",
                "reason": "Should fail due to 0 stock",
            },
        )
        self.assertEqual(bad_adjust.status_code, 400)

        # Restock MILK-01 by 10 packs
        good_adjust = self.client_api.post(
            "/api/v1/inventory/MILK-01/adjust",
            json={
                "quantity_changed": 10,
                "operation_type": "restock",
                "reason": "Morning supplier delivery",
            },
        )
        self.assertEqual(good_adjust.status_code, 200)
        self.assertEqual(good_adjust.json()["product"]["stock_quantity"], 10.0)

        inv_resp = self.client_api.get("/api/v1/inventory")
        self.assertEqual(inv_resp.status_code, 200)
        self.assertGreaterEqual(inv_resp.json()["count"], 6)

        logs_resp = self.client_api.get(
            "/api/v1/inventory/logs", params={"sku": "MILK-01"}
        )
        self.assertEqual(logs_resp.status_code, 200)
        self.assertTrue(
            any(l["operation_type"] == "restock" for l in logs_resp.json()["logs"])
        )

    def test_07_owner_approvals_and_processing_logs(self) -> None:
        apr_resp = self.client_api.post(
            "/api/v1/approvals",
            json={
                "approval_id": "APR-TEST-001",
                "order_id": "ORD-TEST-001",
                "customer_id": "CUST-0001",
                "reason": "Large credit order from new number",
                "risk_type": "credit_fraud",
                "requested_amount": 18000,
            },
        )
        self.assertEqual(apr_resp.status_code, 201)

        list_apr = self.client_api.get("/api/v1/approvals", params={"status": "pending"})
        self.assertEqual(list_apr.status_code, 200)
        self.assertTrue(
            any(a["approval_id"] == "APR-TEST-001" for a in list_apr.json()["approvals"])
        )

        resolve_resp = self.client_api.patch(
            "/api/v1/approvals/APR-TEST-001",
            json={"status": "approved", "owner_decision": "Verified customer via call"},
        )
        self.assertEqual(resolve_resp.status_code, 200)
        self.assertEqual(resolve_resp.json()["approval"]["status"], "approved")

        # Double resolution must fail with 409
        re_resolve = self.client_api.patch(
            "/api/v1/approvals/APR-TEST-001",
            json={"status": "rejected", "owner_decision": "Duplicate resolve"},
        )
        self.assertEqual(re_resolve.status_code, 409)

        # Processing logs
        log_resp = self.client_api.post(
            "/api/v1/logs",
            json={
                "log_id": "LOG-TEST-001",
                "order_id": "ORD-TEST-001",
                "customer_id": "CUST-0001",
                "input_type": "voice",
                "processing_stage": "extraction",
                "extracted_data": {"item": "chawal", "quantity": 2, "unit": "kg"},
                "confidence": 0.94,
                "risk_flags": [],
                "token_usage": {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165},
                "processing_time": 0.85,
                "status": "success",
            },
        )
        self.assertEqual(log_resp.status_code, 201)

        get_logs = self.client_api.get("/api/v1/logs", params={"order_id": "ORD-TEST-001"})
        self.assertEqual(get_logs.status_code, 200)
        self.assertEqual(get_logs.json()["count"], 1)
        self.assertEqual(get_logs.json()["logs"][0]["log_id"], "LOG-TEST-001")

    def test_08_invalid_records_rejected(self) -> None:
        # Negative price
        neg_price = self.client_api.post(
            "/api/v1/products",
            json={
                "sku": "BAD-01",
                "name": "Invalid Item",
                "unit": "kg",
                "price": -10,
                "stock_quantity": 5,
            },
        )
        self.assertEqual(neg_price.status_code, 422)

        # Duplicate SKU
        dup_sku = self.client_api.post(
            "/api/v1/products",
            json={
                "sku": "RICE-01",
                "name": "Duplicate Rice",
                "unit": "kg",
                "price": 300,
                "stock_quantity": 5,
            },
        )
        self.assertEqual(dup_sku.status_code, 409)

        # Duplicate customer phone
        dup_phone = self.client_api.post(
            "/api/v1/customers",
            json={
                "name": "Imposter",
                "phone": "+92-300-5550192",
                "customer_type": "household",
            },
        )
        self.assertEqual(dup_phone.status_code, 409)

        # Invalid customer_type
        bad_type = self.client_api.post(
            "/api/v1/customers",
            json={
                "name": "Bad Type",
                "phone": "+92-300-9999999",
                "customer_type": "vip",
            },
        )
        self.assertEqual(bad_type.status_code, 422)

        # Order with unknown customer
        bad_order = self.client_api.post(
            "/api/v1/orders",
            json={
                "customer_id": "CUST-MISSING",
                "customer_name": "Unknown",
                "customer_phone": "+92-300-0000000",
                "items": [
                    {
                        "sku": "RICE-01",
                        "name": "Rice",
                        "quantity": 1,
                        "unit": "kg",
                        "unit_price": 320,
                    }
                ],
                "subtotal": 320,
                "total_amount": 320,
            },
        )
        self.assertEqual(bad_order.status_code, 404)

        # All 8 collections verified in test DB
        all_cols = set(self.test_db.list_collection_names())
        expected_cols = {
            "products",
            "customers",
            "orders",
            "inventory_logs",
            "transactions",
            "owner_approvals",
            "processing_logs",
            "order_history",
        }
        self.assertTrue(expected_cols.issubset(all_cols))


if __name__ == "__main__":
    unittest.main(verbosity=2)
