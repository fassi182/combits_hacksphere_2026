from datetime import timedelta
import json
from pathlib import Path
from typing import Any, Optional

from pymongo.database import Database

from app.database.mongodb import db as default_db, ensure_indexes, to_decimal128, utc_now
from app.models.schemas import CustomerCreate, ProductCreate

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _load_json(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Seed file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError(f"Seed file {path} must contain a JSON array")
    return data


def seed_stores(database: Database, stores_file: Path) -> dict[str, int]:
    """Idempotently seed default stores without overwriting existing records."""
    if not stores_file.exists():
        return {"inserted": 0, "skipped_existing": 0}
    records = _load_json(stores_file)
    inserted = 0
    skipped = 0
    for raw in records:
        now = utc_now()
        sid = raw["store_id"].strip().upper()
        doc = {
            "store_id": sid,
            "name": raw["name"],
            "location": raw["location"],
            "phone": raw["phone"],
            "owner_phone": raw.get("owner_phone") or raw["phone"],
            "owner_user_id": raw.get("owner_user_id"),
            "description": raw.get("description", ""),
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        res = database.stores.update_one(
            {"store_id": sid}, {"$setOnInsert": doc}, upsert=True
        )
        if res.upserted_id is not None:
            inserted += 1
        else:
            skipped += 1
    return {"inserted": inserted, "skipped_existing": skipped}


def seed_products(
    database: Database, products_file: Path
) -> dict[str, int]:
    """Idempotently seed products without overwriting existing modified records."""
    records = _load_json(products_file)
    inserted = 0
    skipped = 0

    for raw in records:
        validated = ProductCreate(**raw)
        now = utc_now()
        doc = {
            "store_id": validated.store_id,
            "sku": validated.sku,
            "name": validated.name,
            "aliases": validated.aliases,
            "category": validated.category,
            "brand": validated.brand,
            "unit": validated.unit,
            "price": to_decimal128(validated.price, places=2),
            "bulk_rules": [
                {
                    "min_quantity": to_decimal128(rule.min_quantity, places=3),
                    "unit_price": to_decimal128(rule.unit_price, places=2),
                    "description": rule.description,
                }
                for rule in validated.bulk_rules
            ],
            "stock_quantity": to_decimal128(validated.stock_quantity, places=3),
            "low_stock_threshold": to_decimal128(validated.low_stock_threshold, places=3),
            "is_active": validated.is_active,
            "created_at": now,
            "updated_at": now,
        }

        result = database.products.update_one(
            {"store_id": validated.store_id, "sku": validated.sku},
            {"$setOnInsert": doc},
            upsert=True,
        )
        if result.upserted_id is not None:
            inserted += 1
            database.inventory_logs.insert_one(
                {
                    "store_id": validated.store_id,
                    "product_sku": validated.sku,
                    "previous_stock": to_decimal128(0, places=3),
                    "quantity_changed": to_decimal128(validated.stock_quantity, places=3),
                    "new_stock": to_decimal128(validated.stock_quantity, places=3),
                    "operation_type": "initial",
                    "order_id": None,
                    "reason": "Initial catalog seed",
                    "created_at": now,
                }
            )
        else:
            skipped += 1

    return {"inserted": inserted, "skipped_existing": skipped}


def seed_customers(
    database: Database, customers_file: Path
) -> dict[str, int]:
    """Idempotently seed customers and their historical orders without overwriting existing records."""
    records = _load_json(customers_file)
    customers_inserted = 0
    customers_skipped = 0
    history_inserted = 0
    history_skipped = 0

    for raw in records:
        previous_orders = raw.get("previous_orders", [])
        now = utc_now()

        # Build compact purchase_history summary for fast customer memory lookup
        history_summaries = []
        history_docs = []
        for prev in previous_orders:
            days_ago = int(prev.get("days_ago", 0))
            purchase_date = now - timedelta(days=days_ago)
            items_normalized = [
                {
                    "sku": item["sku"].strip().upper(),
                    "name": item["name"],
                    "quantity": to_decimal128(item["quantity"], places=3),
                    "unit": item["unit"],
                    "unit_price": to_decimal128(item["unit_price"], places=2),
                    "line_total": to_decimal128(item["line_total"], places=2),
                }
                for item in prev.get("items", [])
            ]
            history_summaries.append(
                {
                    "order_id": prev["order_id"],
                    "purchase_date": purchase_date,
                    "items": items_normalized,
                    "total_amount": to_decimal128(prev["total_amount"], places=2),
                    "preferred_products": prev.get("preferred_products", []),
                }
            )
            history_docs.append(
                {
                    "customer_id": raw["customer_id"],
                    "order_id": prev["order_id"],
                    "items": items_normalized,
                    "total_amount": to_decimal128(prev["total_amount"], places=2),
                    "purchase_date": purchase_date,
                    "preferred_products": prev.get("preferred_products", []),
                }
            )

        customer_input = CustomerCreate(
            customer_id=raw.get("customer_id"),
            name=raw["name"],
            phone=raw["phone"],
            customer_type=raw.get("customer_type", "household"),
            preferred_brands=raw.get("preferred_brands", []),
            credit_limit=raw.get("credit_limit", 0),
            current_credit_balance=raw.get("current_credit_balance", 0),
            purchase_history=history_summaries,
        )

        customer_doc = {
            "customer_id": customer_input.customer_id,
            "name": customer_input.name,
            "phone": customer_input.phone,
            "customer_type": customer_input.customer_type,
            "preferred_brands": customer_input.preferred_brands,
            "credit_limit": to_decimal128(customer_input.credit_limit, places=2),
            "current_credit_balance": to_decimal128(
                customer_input.current_credit_balance, places=2
            ),
            "purchase_history": customer_input.purchase_history,
            "created_at": now,
            "updated_at": now,
        }

        res = database.customers.update_one(
            {"phone": customer_input.phone},
            {"$setOnInsert": customer_doc},
            upsert=True,
        )
        if res.upserted_id is not None:
            customers_inserted += 1
        else:
            customers_skipped += 1

        # Fetch canonical customer_id in case customer already existed
        existing_customer = database.customers.find_one({"phone": customer_input.phone})
        canonical_customer_id = (
            existing_customer["customer_id"]
            if existing_customer
            else customer_input.customer_id
        )

        for hist_doc in history_docs:
            hist_doc["customer_id"] = canonical_customer_id
            h_res = database.order_history.update_one(
                {
                    "customer_id": canonical_customer_id,
                    "order_id": hist_doc["order_id"],
                },
                {"$setOnInsert": hist_doc},
                upsert=True,
            )
            if h_res.upserted_id is not None:
                history_inserted += 1
            else:
                history_skipped += 1

    return {
        "customers_inserted": customers_inserted,
        "customers_skipped_existing": customers_skipped,
        "history_inserted": history_inserted,
        "history_skipped_existing": history_skipped,
    }


def seed_database(
    database: Optional[Database] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Ensure indexes and seed stores, products & customers from external JSON files."""
    target_db = database if database is not None else default_db
    source_dir = data_dir if data_dir is not None else DEFAULT_DATA_DIR

    indexes = ensure_indexes(target_db)
    store_stats = seed_stores(target_db, source_dir / "stores.json")
    product_stats = seed_products(target_db, source_dir / "products.json")
    customer_stats = seed_customers(target_db, source_dir / "customers.json")

    return {
        "database": target_db.name,
        "indexes_ensured": {k: len(v) for k, v in indexes.items()},
        "stores": store_stats,
        "products": product_stats,
        "customers": customer_stats,
    }
