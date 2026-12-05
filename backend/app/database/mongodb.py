
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from bson import Decimal128, ObjectId
from dotenv import load_dotenv
from pymongo import ASCENDING, DESCENDING, MongoClient, TEXT
from pymongo.database import Database
from pymongo.errors import OperationFailure, PyMongoError

_BACKEND_ENV = Path(__file__).resolve().parents[2] / ".env"
load_dotenv()
if not os.getenv("MONGODB_URI") and _BACKEND_ENV.exists():
    load_dotenv(dotenv_path=_BACKEND_ENV)

MONGODB_URI = os.getenv("MONGODB_URI")
MONGODB_DATABASE = os.getenv("MONGODB_DATABASE", "hackathon_db")

if not MONGODB_URI:
    raise ValueError("MONGODB_URI is missing from the .env file")

client = MongoClient(
    MONGODB_URI,
    serverSelectionTimeoutMS=5000,
    tz_aware=True,
)

db = client[MONGODB_DATABASE]

T = TypeVar("T")
_TX_SUPPORTED: Optional[bool] = None


def get_database(db_name: Optional[str] = None) -> Database:
    """Return the configured MongoDB database or an isolated named database."""
    if db_name:
        return client[db_name]
    return db


def test_connection() -> bool:
    """Ping MongoDB Atlas to verify database connectivity."""
    client.admin.command("ping")
    return True


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def pakistan_day_start_utc() -> datetime:
    """Return midnight at the start of the current Pakistan business day in UTC."""
    pakistan_timezone = timezone(timedelta(hours=5))
    local_now = utc_now().astimezone(pakistan_timezone)
    return local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def to_decimal(value: Any, places: Optional[int] = None) -> Decimal:
    """Convert numeric or Decimal128 input safely to Decimal."""
    if isinstance(value, Decimal128):
        dec = value.to_decimal()
    elif isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float, str)):
        try:
            dec = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError(f"Invalid numeric value: {value}") from exc
    else:
        raise ValueError(f"Unsupported numeric type: {type(value).__name__}")

    if places is not None:
        quant = Decimal("1" if places == 0 else f"1.{'0' * places}")
        dec = dec.quantize(quant, rounding=ROUND_HALF_UP)
    return dec


def to_decimal128(value: Any, places: Optional[int] = 2) -> Decimal128:
    """Convert numeric input to MongoDB Decimal128 for safe decimal storage."""
    return Decimal128(to_decimal(value, places=places))


def from_decimal128(value: Any) -> float:
    """Convert Decimal128 or Decimal into float for JSON API responses."""
    if isinstance(value, Decimal128):
        return float(value.to_decimal())
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def serialize_document(value: Any) -> Any:
    """Recursively convert MongoDB types (ObjectId, Decimal128, datetime) to JSON-safe values."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, Decimal128):
        return float(value.to_decimal())
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    if isinstance(value, dict):
        return {k: serialize_document(v) for k, v in value.items()}
    if isinstance(value, list):
        return [serialize_document(item) for item in value]
    return value


def supports_transactions() -> bool:
    """Detect whether the connected MongoDB deployment supports multi-document transactions."""
    global _TX_SUPPORTED
    if _TX_SUPPORTED is not None:
        return _TX_SUPPORTED
    try:
        info = client.admin.command("hello")
        _TX_SUPPORTED = bool(info.get("setName") or info.get("msg") == "isdbgrid")
    except PyMongoError:
        _TX_SUPPORTED = False
    return _TX_SUPPORTED


def run_in_transaction(fn: Callable[[Any], T]) -> T:
    """Execute a database operation inside a MongoDB transaction when supported."""
    if not supports_transactions():
        return fn(None)

    with client.start_session() as session:
        try:
            with session.start_transaction():
                return fn(session)
        except OperationFailure as exc:
            # Fallback if connected to a deployment/tier where transactions are disallowed
            if exc.code in (20, 263):
                return fn(None)
            raise


def ensure_indexes(target_db: Optional[Database] = None) -> dict[str, list[str]]:
    """Create all required unique and query indexes idempotently across collections."""
    database = target_db if target_db is not None else db
    created: dict[str, list[str]] = {}

    # Backfill default store_id on legacy docs so compound unique index is safe
    database.products.update_many(
        {"store_id": {"$exists": False}}, {"$set": {"store_id": "STORE-001"}}
    )
    database.orders.update_many(
        {"store_id": {"$exists": False}}, {"$set": {"store_id": "STORE-001"}}
    )

    existing_prod_indexes = database.products.index_information()
    if "idx_products_sku_unique" in existing_prod_indexes:
        database.products.drop_index("idx_products_sku_unique")

    # A. products (store-scoped SKU uniqueness)
    created["products"] = [
        database.products.create_index(
            [("store_id", ASCENDING), ("sku", ASCENDING)],
            unique=True,
            name="idx_products_store_sku_unique",
        ),
        database.products.create_index([("aliases", ASCENDING)], name="idx_products_aliases"),
        database.products.create_index([("category", ASCENDING), ("is_active", ASCENDING)], name="idx_products_category_active"),
        database.products.create_index(
            [("name", TEXT), ("aliases", TEXT), ("brand", TEXT), ("category", TEXT)],
            name="idx_products_search_text",
        ),
    ]

    # B. customers
    created["customers"] = [
        database.customers.create_index([("customer_id", ASCENDING)], unique=True, name="idx_customers_id_unique"),
        database.customers.create_index([("phone", ASCENDING)], unique=True, name="idx_customers_phone_unique"),
        database.customers.create_index([("customer_type", ASCENDING)], name="idx_customers_type"),
    ]

    # C. orders
    created["orders"] = [
        database.orders.create_index([("order_id", ASCENDING)], unique=True, name="idx_orders_id_unique"),
        database.orders.create_index([("store_id", ASCENDING), ("order_status", ASCENDING), ("created_at", DESCENDING)], name="idx_orders_store_status_date"),
        database.orders.create_index([("customer_id", ASCENDING), ("created_at", DESCENDING)], name="idx_orders_customer_date"),
        database.orders.create_index([("customer_phone", ASCENDING)], name="idx_orders_phone"),
        database.orders.create_index([("order_status", ASCENDING), ("created_at", DESCENDING)], name="idx_orders_status_date"),
        database.orders.create_index([("created_at", DESCENDING)], name="idx_orders_created_desc"),
    ]

    # D. inventory_logs
    created["inventory_logs"] = [
        database.inventory_logs.create_index([("product_sku", ASCENDING), ("created_at", DESCENDING)], name="idx_inv_logs_sku_date"),
        database.inventory_logs.create_index([("store_id", ASCENDING), ("created_at", DESCENDING)], name="idx_inv_logs_store_date"),
        database.inventory_logs.create_index([("order_id", ASCENDING)], name="idx_inv_logs_order"),
        database.inventory_logs.create_index([("created_at", DESCENDING)], name="idx_inv_logs_created_desc"),
    ]

    # E. transactions
    created["transactions"] = [
        database.transactions.create_index([("transaction_id", ASCENDING)], unique=True, name="idx_transactions_id_unique"),
        database.transactions.create_index([("customer_id", ASCENDING), ("created_at", DESCENDING)], name="idx_transactions_customer_date"),
        database.transactions.create_index([("order_id", ASCENDING)], name="idx_transactions_order"),
        database.transactions.create_index([("transaction_type", ASCENDING)], name="idx_transactions_type"),
    ]

    # F. owner_approvals
    created["owner_approvals"] = [
        database.owner_approvals.create_index([("approval_id", ASCENDING)], unique=True, name="idx_approvals_id_unique"),
        database.owner_approvals.create_index([("store_id", ASCENDING), ("status", ASCENDING), ("created_at", DESCENDING)], name="idx_approvals_store_status_date"),
        database.owner_approvals.create_index([("status", ASCENDING), ("created_at", DESCENDING)], name="idx_approvals_status_date"),
        database.owner_approvals.create_index([("order_id", ASCENDING)], name="idx_approvals_order"),
        database.owner_approvals.create_index([("customer_id", ASCENDING)], name="idx_approvals_customer"),
    ]

    # G. processing_logs
    created["processing_logs"] = [
        database.processing_logs.create_index([("log_id", ASCENDING)], unique=True, name="idx_proc_logs_id_unique"),
        database.processing_logs.create_index([("order_id", ASCENDING), ("created_at", DESCENDING)], name="idx_proc_logs_order_date"),
        database.processing_logs.create_index([("customer_id", ASCENDING), ("created_at", DESCENDING)], name="idx_proc_logs_customer_date"),
        database.processing_logs.create_index([("status", ASCENDING), ("created_at", DESCENDING)], name="idx_proc_logs_status_date"),
        database.processing_logs.create_index([("created_at", DESCENDING)], name="idx_proc_logs_created_desc"),
    ]

    # H. order_history
    created["order_history"] = [
        database.order_history.create_index([("customer_id", ASCENDING), ("purchase_date", DESCENDING)], name="idx_history_customer_date"),
        database.order_history.create_index([("customer_id", ASCENDING), ("order_id", ASCENDING)], unique=True, name="idx_history_customer_order_unique"),
    ]

    # I. stores, users, otp_sessions, auth_sessions, notifications
    created["stores"] = [
        database.stores.create_index([("store_id", ASCENDING)], unique=True, name="idx_stores_id_unique"),
        database.stores.create_index([("owner_phone", ASCENDING)], name="idx_stores_owner_phone"),
    ]
    created["users"] = [
        database.users.create_index([("user_id", ASCENDING)], unique=True, name="idx_users_id_unique"),
        database.users.create_index([("phone", ASCENDING)], unique=True, name="idx_users_phone_unique"),
    ]
    created["otp_sessions"] = [
        database.otp_sessions.create_index([("phone", ASCENDING)], unique=True, name="idx_otp_phone_unique"),
    ]
    created["auth_sessions"] = [
        database.auth_sessions.create_index([("token", ASCENDING)], unique=True, name="idx_auth_token_unique"),
    ]
    created["notifications"] = [
        database.notifications.create_index([("notification_id", ASCENDING)], unique=True, name="idx_notif_id_unique"),
        database.notifications.create_index([("recipient_phone", ASCENDING), ("created_at", DESCENDING)], name="idx_notif_phone_date"),
        database.notifications.create_index([("store_id", ASCENDING), ("created_at", DESCENDING)], name="idx_notif_store_date"),
    ]
    created["whatsapp_messages"] = [
        database.whatsapp_messages.create_index([("message_id", ASCENDING)], unique=True, name="idx_wa_msg_id_unique"),
        database.whatsapp_messages.create_index([("store_id", ASCENDING), ("created_at", DESCENDING)], name="idx_wa_msg_store_date"),
        database.whatsapp_messages.create_index([("from_phone", ASCENDING), ("created_at", DESCENDING)], name="idx_wa_msg_from_date"),
    ]
    created["whatsapp_non_users"] = [
        database.whatsapp_non_users.create_index([("phone", ASCENDING)], unique=True, name="idx_wa_non_user_phone_unique"),
    ]

    return created

