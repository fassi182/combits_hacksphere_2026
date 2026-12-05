import re
from datetime import datetime
from typing import Any, Optional
import uuid

from bson import Decimal128
from pymongo import DESCENDING, ReturnDocument
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.database.mongodb import (
    db as default_db,
    pakistan_day_start_utc,
    run_in_transaction,
    serialize_document,
    to_decimal,
    to_decimal128,
    utc_now,
)
from app.models.schemas import (
    CustomerCreate,
    CustomerCreditUpdateRequest,
    OrderCreate,
    OrderHistoryCreate,
    OwnerApprovalCreate,
    OwnerApprovalResolve,
    ProcessingLogCreate,
    ProductCreate,
    ProductUpdate,
    StockAdjustRequest,
    StoreCreate,
    TransactionCreate,
)
from app.utils.validators import validate_and_normalize_phone


class DatabaseDomainError(Exception):
    """Base domain error for repository operations."""


class NotFoundError(DatabaseDomainError):
    """Raised when a referenced document does not exist."""


class ConflictError(DatabaseDomainError):
    """Raised on duplicate keys or invalid state transitions."""


class ValidationDomainError(DatabaseDomainError):
    """Raised when business/data integrity rules are violated."""


class InsufficientStockError(ValidationDomainError):
    """Raised when attempting to deduct more stock than available."""


class CreditLimitExceededError(ValidationDomainError):
    """Raised when a credit charge would exceed customer credit limit."""


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


class StoreRepository:
    """Database access and atomic business-integrity operations for the store."""

    def __init__(self, database: Optional[Database] = None):
        self.db: Database = database if database is not None else default_db

    def _run_tx(self, fn):
        return run_in_transaction(fn)

    # ------------------------------------------------------------------
    # Stores (Multi-store catalog & operations)
    # ------------------------------------------------------------------

    def create_store(self, payload: StoreCreate) -> dict[str, Any]:
        now = utc_now()
        store_id = payload.store_id.strip().upper() if payload.store_id else _new_id("STORE")
        owner_phone = payload.owner_phone or payload.phone
        store_doc = {
            "store_id": store_id,
            "name": payload.name,
            "location": payload.location,
            "phone": payload.phone,
            "owner_phone": owner_phone,
            "owner_user_id": payload.owner_user_id,
            "description": payload.description,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self.db.stores.insert_one(store_doc)
        except DuplicateKeyError as exc:
            raise ConflictError(f"Store '{store_id}' already exists") from exc

        created_products: list[dict[str, Any]] = []
        for idx, item in enumerate(payload.initial_items, start=1):
            sku = (
                item.sku.strip().upper()
                if item.sku and item.sku.strip()
                else f"{store_id[:8]}-{idx:02d}"
            )
            aliases = list(dict.fromkeys([a.strip().lower() for a in item.aliases if a.strip()] + [item.name.strip().lower()]))
            prod = self.create_product(
                ProductCreate(
                    store_id=store_id,
                    sku=sku,
                    name=item.name,
                    aliases=aliases,
                    category=item.category,
                    brand=item.brand,
                    unit=item.unit,
                    price=item.price,
                    bulk_rules=item.bulk_rules,
                    stock_quantity=item.stock_quantity,
                    low_stock_threshold=item.low_stock_threshold,
                )
            )
            self.db.inventory_logs.insert_one(
                {
                    "store_id": store_id,
                    "product_sku": prod["sku"],
                    "previous_stock": to_decimal128(0, places=3),
                    "quantity_changed": to_decimal128(item.stock_quantity, places=3),
                    "new_stock": to_decimal128(item.stock_quantity, places=3),
                    "operation_type": "initial",
                    "order_id": None,
                    "reason": f"Initial stock for store {payload.name}",
                    "created_at": now,
                }
            )
            created_products.append(prod)

        res = serialize_document(store_doc)
        res["product_count"] = len(created_products)
        res["products"] = created_products
        return res

    def list_stores(self, owner_phone: Optional[str] = None) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"is_active": True}
        if owner_phone:
            query["owner_phone"] = validate_and_normalize_phone(owner_phone)
        stores = list(self.db.stores.find(query).sort("created_at", 1))
        results: list[dict[str, Any]] = []
        for s in stores:
            sd = serialize_document(s)
            sid = sd["store_id"]
            prods = self.list_products(store_id=sid, active_only=True)
            sd["product_count"] = len(prods)
            sd["in_stock_count"] = sum(1 for p in prods if float(p.get("stock_quantity", 0)) > 0)
            results.append(sd)
        return results

    def get_store_by_id(self, store_id: str) -> dict[str, Any]:
        sid = store_id.strip().upper()
        doc = self.db.stores.find_one({"store_id": sid})
        if not doc:
            raise NotFoundError(f"Store '{sid}' not found")
        sd = serialize_document(doc)
        prods = self.list_products(store_id=sid, active_only=True)
        sd["product_count"] = len(prods)
        sd["in_stock_count"] = sum(1 for p in prods if float(p.get("stock_quantity", 0)) > 0)
        return sd

    # ------------------------------------------------------------------
    # Products
    # ------------------------------------------------------------------

    def create_product(self, payload: ProductCreate) -> dict[str, Any]:
        now = utc_now()
        store_id = (payload.store_id or "STORE-001").strip().upper()
        doc = {
            "store_id": store_id,
            "sku": payload.sku,
            "name": payload.name,
            "aliases": payload.aliases,
            "category": payload.category,
            "brand": payload.brand,
            "unit": payload.unit,
            "price": to_decimal128(payload.price, places=2),
            "bulk_rules": [
                {
                    "min_quantity": to_decimal128(rule.min_quantity, places=3),
                    "unit_price": to_decimal128(rule.unit_price, places=2),
                    "description": rule.description,
                }
                for rule in payload.bulk_rules
            ],
            "stock_quantity": to_decimal128(payload.stock_quantity, places=3),
            "low_stock_threshold": to_decimal128(payload.low_stock_threshold, places=3),
            "is_active": payload.is_active,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self.db.products.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ConflictError(
                f"Product with SKU '{payload.sku}' already exists in store '{store_id}'"
            ) from exc
        return serialize_document(doc)

    def get_product_by_sku(
        self, sku: str, store_id: Optional[str] = None
    ) -> dict[str, Any]:
        normalized = sku.strip().upper()
        query: dict[str, Any] = {"sku": normalized}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        doc = self.db.products.find_one(query)
        if not doc:
            raise NotFoundError(f"Product '{normalized}' not found")
        return serialize_document(doc)

    def list_products(
        self,
        search: Optional[str] = None,
        category: Optional[str] = None,
        active_only: bool = True,
        store_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        if search and search.strip():
            return self.search_products(
                search.strip(),
                active_only=active_only,
                category=category,
                store_id=store_id,
            )

        query: dict[str, Any] = {}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        if active_only:
            query["is_active"] = True
        if category:
            query["category"] = {"$regex": f"^{re.escape(category.strip())}$", "$options": "i"}

        cursor = self.db.products.find(query).sort("sku", 1)
        return [serialize_document(doc) for doc in cursor]

    def search_products(
        self,
        query_text: str,
        active_only: bool = True,
        category: Optional[str] = None,
        store_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        cleaned = query_text.strip()
        if not cleaned:
            return self.list_products(
                active_only=active_only, category=category, store_id=store_id
            )

        lowered = cleaned.lower()
        uppered = cleaned.upper()
        escaped = re.escape(cleaned)

        base_filter: dict[str, Any] = {}
        if store_id:
            base_filter["store_id"] = store_id.strip().upper()
        if active_only:
            base_filter["is_active"] = True
        if category:
            base_filter["category"] = {"$regex": f"^{re.escape(category.strip())}$", "$options": "i"}

        match_filter = {
            "$or": [
                {"sku": uppered},
                {"aliases": lowered},
                {"aliases": {"$regex": escaped, "$options": "i"}},
                {"name": {"$regex": escaped, "$options": "i"}},
                {"brand": {"$regex": escaped, "$options": "i"}},
            ]
        }
        full_filter = {"$and": [base_filter, match_filter]} if base_filter else match_filter

        docs = list(self.db.products.find(full_filter))

        # Rank exact SKU -> exact alias -> partial name/alias
        def _rank(d: dict[str, Any]) -> tuple[int, str]:
            if d.get("sku") == uppered:
                return (0, d.get("sku", ""))
            if lowered in [a.lower() for a in d.get("aliases", [])]:
                return (1, d.get("sku", ""))
            return (2, d.get("sku", ""))

        docs.sort(key=_rank)
        return [serialize_document(doc) for doc in docs]

    def update_product(
        self, sku: str, payload: ProductUpdate, store_id: Optional[str] = None
    ) -> dict[str, Any]:
        normalized = sku.strip().upper()
        updates: dict[str, Any] = {}
        raw = payload.model_dump(exclude_unset=True)

        for field in ("name", "aliases", "category", "brand", "unit", "is_active"):
            if field in raw and raw[field] is not None:
                updates[field] = raw[field]

        if "price" in raw and raw["price"] is not None:
            updates["price"] = to_decimal128(raw["price"], places=2)
        if "stock_quantity" in raw and raw["stock_quantity"] is not None:
            updates["stock_quantity"] = to_decimal128(raw["stock_quantity"], places=3)
        if "low_stock_threshold" in raw and raw["low_stock_threshold"] is not None:
            updates["low_stock_threshold"] = to_decimal128(raw["low_stock_threshold"], places=3)
        if "bulk_rules" in raw and raw["bulk_rules"] is not None:
            updates["bulk_rules"] = [
                {
                    "min_quantity": to_decimal128(r["min_quantity"], places=3),
                    "unit_price": to_decimal128(r["unit_price"], places=2),
                    "description": r.get("description"),
                }
                for r in raw["bulk_rules"]
            ]

        if not updates:
            return self.get_product_by_sku(normalized, store_id=store_id)

        updates["updated_at"] = utc_now()
        query: dict[str, Any] = {"sku": normalized}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        doc = self.db.products.find_one_and_update(
            query,
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not doc:
            raise NotFoundError(f"Product '{normalized}' not found")
        return serialize_document(doc)

    def delete_product(self, sku: str, store_id: Optional[str] = None) -> dict[str, Any]:
        normalized = sku.strip().upper()
        query: dict[str, Any] = {"sku": normalized}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        result = self.db.products.delete_one(query)
        if result.deleted_count == 0:
            raise NotFoundError(f"Product '{normalized}' not found")
        return {"deleted": True, "sku": normalized}

    # ------------------------------------------------------------------
    # Inventory & Stock Logs
    # ------------------------------------------------------------------

    def get_available_stock(self, sku: str, store_id: Optional[str] = None) -> float:
        product = self.get_product_by_sku(sku, store_id=store_id)
        return float(product["stock_quantity"])

    def get_inventory_summary(
        self, low_stock_only: bool = False, store_id: Optional[str] = None
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"is_active": True}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        docs = list(self.db.products.find(query).sort("sku", 1))
        items: list[dict[str, Any]] = []
        for doc in docs:
            stock = to_decimal(doc.get("stock_quantity", 0))
            threshold = to_decimal(doc.get("low_stock_threshold", 0))
            is_low = stock <= threshold
            is_out = stock <= 0
            if low_stock_only and not is_low:
                continue
            item = serialize_document(doc)
            item["is_low_stock"] = is_low
            item["is_out_of_stock"] = is_out
            items.append(item)
        return items

    def adjust_stock(
        self, sku: str, payload: StockAdjustRequest, store_id: Optional[str] = None
    ) -> dict[str, Any]:
        normalized = sku.strip().upper()
        delta = to_decimal(payload.quantity_changed, places=3)

        def _op(session):
            now = utc_now()
            query: dict[str, Any] = {"sku": normalized}
            if store_id:
                query["store_id"] = store_id.strip().upper()
            existing = self.db.products.find_one(query, session=session)
            if not existing:
                raise NotFoundError(f"Product '{normalized}' not found")

            target_store = existing.get("store_id", "STORE-001")
            prev_stock = to_decimal(existing.get("stock_quantity", 0), places=3)
            new_stock = prev_stock + delta
            if new_stock < 0:
                raise InsufficientStockError(
                    f"Insufficient stock for '{normalized}': available {prev_stock}, requested change {delta}"
                )

            filter_query: dict[str, Any] = {"sku": normalized, "store_id": target_store}
            if delta < 0:
                filter_query["stock_quantity"] = {"$gte": Decimal128(abs(delta))}

            updated = self.db.products.find_one_and_update(
                filter_query,
                {
                    "$set": {
                        "stock_quantity": Decimal128(new_stock),
                        "updated_at": now,
                    }
                },
                return_document=ReturnDocument.AFTER,
                session=session,
            )
            if not updated:
                raise InsufficientStockError(
                    f"Concurrent stock update prevented negative stock for '{normalized}'"
                )

            log_doc = {
                "store_id": target_store,
                "product_sku": normalized,
                "previous_stock": Decimal128(prev_stock),
                "quantity_changed": Decimal128(delta),
                "new_stock": Decimal128(new_stock),
                "operation_type": payload.operation_type,
                "order_id": payload.order_id,
                "reason": payload.reason,
                "created_at": now,
            }
            self.db.inventory_logs.insert_one(log_doc, session=session)
            return {
                "product": serialize_document(updated),
                "inventory_log": serialize_document(log_doc),
            }

        return self._run_tx(_op)

    def list_inventory_logs(
        self,
        product_sku: Optional[str] = None,
        order_id: Optional[str] = None,
        store_id: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        if product_sku:
            query["product_sku"] = product_sku.strip().upper()
        if order_id:
            query["order_id"] = order_id.strip()
        cursor = self.db.inventory_logs.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    # ------------------------------------------------------------------
    # Customers & Credit
    # ------------------------------------------------------------------

    def create_customer(self, payload: CustomerCreate) -> dict[str, Any]:
        if payload.current_credit_balance > payload.credit_limit and payload.credit_limit > 0:
            raise CreditLimitExceededError(
                "Initial credit balance cannot exceed credit limit"
            )

        now = utc_now()
        customer_id = payload.customer_id.strip() if payload.customer_id else _new_id("CUST")
        doc = {
            "customer_id": customer_id,
            "name": payload.name,
            "phone": payload.phone,
            "customer_type": payload.customer_type,
            "preferred_brands": payload.preferred_brands,
            "credit_limit": to_decimal128(payload.credit_limit, places=2),
            "current_credit_balance": to_decimal128(payload.current_credit_balance, places=2),
            "purchase_history": payload.purchase_history,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self.db.customers.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ConflictError(
                f"Customer with id '{customer_id}' or phone '{payload.phone}' already exists"
            ) from exc
        return serialize_document(doc)

    def get_customer_by_id(self, customer_id: str) -> dict[str, Any]:
        doc = self.db.customers.find_one({"customer_id": customer_id.strip()})
        if not doc:
            raise NotFoundError(f"Customer '{customer_id}' not found")
        return serialize_document(doc)

    def get_customer_by_phone(self, phone: str) -> dict[str, Any]:
        doc = self.db.customers.find_one({"phone": phone.strip()})
        if not doc:
            raise NotFoundError(f"Customer with phone '{phone}' not found")
        return serialize_document(doc)

    def list_customers(
        self, phone: Optional[str] = None, search: Optional[str] = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if phone:
            query["phone"] = phone.strip()
        elif search and search.strip():
            escaped = re.escape(search.strip())
            query["$or"] = [
                {"name": {"$regex": escaped, "$options": "i"}},
                {"phone": {"$regex": escaped, "$options": "i"}},
                {"customer_id": {"$regex": escaped, "$options": "i"}},
            ]
        cursor = self.db.customers.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    def get_customer_history(self, customer_id: str) -> dict[str, Any]:
        customer = self.get_customer_by_id(customer_id)
        history_docs = list(
            self.db.order_history.find({"customer_id": customer["customer_id"]}).sort(
                "purchase_date", DESCENDING
            )
        )
        return {
            "customer": customer,
            "order_history": [serialize_document(doc) for doc in history_docs],
        }

    def update_customer_credit(
        self, customer_id: str, payload: CustomerCreditUpdateRequest
    ) -> dict[str, Any]:
        cid = customer_id.strip()
        amount = to_decimal(payload.amount, places=2)

        def _op(session):
            now = utc_now()
            customer = self.db.customers.find_one({"customer_id": cid}, session=session)
            if not customer:
                raise NotFoundError(f"Customer '{cid}' not found")

            current_balance = to_decimal(customer.get("current_credit_balance", 0), places=2)
            credit_limit = to_decimal(customer.get("credit_limit", 0), places=2)

            if payload.transaction_type == "credit":
                new_balance = current_balance + amount
                if not payload.allow_limit_override and new_balance > credit_limit:
                    raise CreditLimitExceededError(
                        f"Credit limit exceeded for '{cid}': limit {credit_limit}, requested new balance {new_balance}"
                    )
            else:  # payment
                new_balance = current_balance - amount
                if new_balance < 0:
                    raise ValidationDomainError(
                        f"Payment ({amount}) exceeds current credit balance ({current_balance})"
                    )

            updated_customer = self.db.customers.find_one_and_update(
                {"customer_id": cid},
                {
                    "$set": {
                        "current_credit_balance": Decimal128(new_balance),
                        "updated_at": now,
                    }
                },
                return_document=ReturnDocument.AFTER,
                session=session,
            )

            tx_doc = {
                "transaction_id": _new_id("TXN"),
                "customer_id": cid,
                "order_id": payload.order_id,
                "transaction_type": payload.transaction_type,
                "amount": Decimal128(amount),
                "payment_method": payload.payment_method,
                "description": payload.description,
                "created_at": now,
            }
            self.db.transactions.insert_one(tx_doc, session=session)
            return {
                "customer": serialize_document(updated_customer),
                "transaction": serialize_document(tx_doc),
            }

        return self._run_tx(_op)

    # ------------------------------------------------------------------
    # Orders (does NOT auto-deduct stock on creation)
    # ------------------------------------------------------------------

    def create_order(self, payload: OrderCreate) -> dict[str, Any]:
        # Validate customer reference exists
        self.get_customer_by_id(payload.customer_id)

        # Validate every SKU exists in catalog
        skus = [item.sku for item in payload.items]
        found_products = {
            p["sku"]: p for p in self.db.products.find({"sku": {"$in": skus}}, {"sku": 1})
        }
        missing = [s for s in skus if s not in found_products]
        if missing:
            raise NotFoundError(f"Unknown product SKU(s) in order: {', '.join(missing)}")

        now = utc_now()
        store_id = (payload.store_id or "STORE-001").strip().upper()
        # Validate every SKU exists in the target store's catalog
        skus = [item.sku for item in payload.items]
        found_products = {
            p["sku"]: p
            for p in self.db.products.find(
                {"store_id": store_id, "sku": {"$in": skus}}, {"sku": 1}
            )
        }
        missing = [s for s in skus if s not in found_products]
        if missing:
            raise NotFoundError(
                f"Unknown product SKU(s) in store '{store_id}': {', '.join(missing)}"
            )

        order_id = payload.order_id.strip() if payload.order_id else _new_id("ORD")

        serialized_items = []
        for item in payload.items:
            line_total = (
                item.line_total
                if item.line_total is not None
                else float(to_decimal(item.quantity, 3) * to_decimal(item.unit_price, 2))
            )
            serialized_items.append(
                {
                    "sku": item.sku,
                    "name": item.name,
                    "quantity": to_decimal128(item.quantity, places=3),
                    "unit": item.unit,
                    "unit_price": to_decimal128(item.unit_price, places=2),
                    "bulk_applied": item.bulk_applied,
                    "line_total": to_decimal128(line_total, places=2),
                }
            )

        doc = {
            "store_id": store_id,
            "order_id": order_id,
            "customer_id": payload.customer_id.strip(),
            "customer_name": payload.customer_name,
            "customer_phone": payload.customer_phone,
            "items": serialized_items,
            "subtotal": to_decimal128(payload.subtotal, places=2),
            "discount": to_decimal128(payload.discount, places=2),
            "total_amount": to_decimal128(payload.total_amount, places=2),
            "payment_method": payload.payment_method,
            "payment_status": payload.payment_status,
            "order_status": payload.order_status,
            "delivery_date": payload.delivery_date,
            "order_version": payload.order_version,
            "source": payload.source,
            "order_channel": payload.order_channel,
            "risk_flags": payload.risk_flags,
            "inventory_deducted": False,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self.db.orders.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ConflictError(f"Order '{order_id}' already exists") from exc
        return serialize_document(doc)

    def get_order_by_id(self, order_id: str) -> dict[str, Any]:
        doc = self.db.orders.find_one({"order_id": order_id.strip()})
        if not doc:
            raise NotFoundError(f"Order '{order_id}' not found")
        return serialize_document(doc)

    def list_orders(
        self,
        order_status: Optional[str] = None,
        customer_id: Optional[str] = None,
        store_id: Optional[str] = None,
        customer_phone: Optional[str] = None,
        limit: int = 50,
        created_after: Optional[datetime] = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if created_after is not None:
            query["created_at"] = {"$gte": created_after}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        if order_status:
            query["order_status"] = order_status.strip()
        if customer_id:
            query["customer_id"] = customer_id.strip()
        if customer_phone:
            query["customer_phone"] = validate_and_normalize_phone(customer_phone)
        cursor = self.db.orders.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    def confirm_order_and_deduct_stock(self, order_id: str) -> dict[str, Any]:
        """Atomically confirm an order, deduct inventory, log stock movement, and record history."""
        oid = order_id.strip()

        def _op(session):
            now = utc_now()
            order = self.db.orders.find_one({"order_id": oid}, session=session)
            if not order:
                raise NotFoundError(f"Order '{oid}' not found")
            if order.get("inventory_deducted"):
                raise ConflictError(f"Order '{oid}' already had inventory deducted")

            target_store = (order.get("store_id") or "STORE-001").strip().upper()
            for item in order.get("items", []):
                sku = item["sku"]
                qty = to_decimal(item["quantity"], places=3)
                product = self.db.products.find_one(
                    {"store_id": target_store, "sku": sku}, session=session
                )
                if not product:
                    raise NotFoundError(f"Product '{sku}' not found in store '{target_store}'")

                prev_stock = to_decimal(product.get("stock_quantity", 0), places=3)
                new_stock = prev_stock - qty
                if new_stock < 0:
                    raise InsufficientStockError(
                        f"Insufficient stock for '{sku}': available {prev_stock}, needed {qty}"
                    )

                updated_prod = self.db.products.find_one_and_update(
                    {"store_id": target_store, "sku": sku, "stock_quantity": {"$gte": Decimal128(qty)}},
                    {"$set": {"stock_quantity": Decimal128(new_stock), "updated_at": now}},
                    return_document=ReturnDocument.AFTER,
                    session=session,
                )
                if not updated_prod:
                    raise InsufficientStockError(f"Concurrent stock conflict for '{sku}'")

                self.db.inventory_logs.insert_one(
                    {
                        "store_id": target_store,
                        "product_sku": sku,
                        "previous_stock": Decimal128(prev_stock),
                        "quantity_changed": Decimal128(-qty),
                        "new_stock": Decimal128(new_stock),
                        "operation_type": "deduction",
                        "order_id": oid,
                        "reason": f"Order confirmation {oid}",
                        "created_at": now,
                    },
                    session=session,
                )

            updated_order = self.db.orders.find_one_and_update(
                {"order_id": oid, "inventory_deducted": {"$ne": True}},
                {
                    "$set": {
                        "order_status": "confirmed",
                        "inventory_deducted": True,
                        "updated_at": now,
                    }
                },
                return_document=ReturnDocument.AFTER,
                session=session,
            )

            preferred_skus = [item["sku"] for item in order.get("items", [])]
            self.db.order_history.update_one(
                {"customer_id": order["customer_id"], "order_id": oid},
                {
                    "$setOnInsert": {
                        "customer_id": order["customer_id"],
                        "order_id": oid,
                        "items": order.get("items", []),
                        "total_amount": order["total_amount"],
                        "purchase_date": now,
                        "preferred_products": preferred_skus,
                    }
                },
                upsert=True,
                session=session,
            )

            return serialize_document(updated_order)

        return self._run_tx(_op)

    # ------------------------------------------------------------------
    # Transactions, Approvals, Processing Logs, History
    # ------------------------------------------------------------------

    def create_transaction(self, payload: TransactionCreate) -> dict[str, Any]:
        self.get_customer_by_id(payload.customer_id)
        if payload.order_id:
            self.get_order_by_id(payload.order_id)

        now = utc_now()
        doc = {
            "transaction_id": payload.transaction_id or _new_id("TXN"),
            "customer_id": payload.customer_id.strip(),
            "order_id": payload.order_id,
            "transaction_type": payload.transaction_type,
            "amount": to_decimal128(payload.amount, places=2),
            "payment_method": payload.payment_method,
            "description": payload.description,
            "created_at": now,
        }
        try:
            self.db.transactions.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ConflictError(f"Transaction '{doc['transaction_id']}' already exists") from exc
        return serialize_document(doc)

    def list_transactions(
        self,
        customer_id: Optional[str] = None,
        order_id: Optional[str] = None,
        limit: int = 50,
        created_after: Optional[datetime] = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if created_after is not None:
            query["created_at"] = {"$gte": created_after}
        if customer_id:
            query["customer_id"] = customer_id.strip()
        if order_id:
            query["order_id"] = order_id.strip()
        cursor = self.db.transactions.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    def create_owner_approval(self, payload: OwnerApprovalCreate) -> dict[str, Any]:
        if payload.order_id:
            self.get_order_by_id(payload.order_id)
        if payload.customer_id:
            self.get_customer_by_id(payload.customer_id)
        now = utc_now()
        doc = {
            "store_id": (payload.store_id or "STORE-001").strip().upper(),
            "approval_id": payload.approval_id or _new_id("APR"),
            "order_id": payload.order_id.strip() if payload.order_id else None,
            "customer_id": payload.customer_id.strip() if payload.customer_id else None,
            "reason": payload.reason,
            "risk_type": payload.risk_type,
            "requested_amount": to_decimal128(payload.requested_amount, places=2),
            "metadata": payload.metadata,
            "status": "pending",
            "owner_decision": None,
            "created_at": now,
            "resolved_at": None,
        }
        try:
            self.db.owner_approvals.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ConflictError(f"Approval '{doc['approval_id']}' already exists") from exc
        return serialize_document(doc)

    def resolve_owner_approval(
        self, approval_id: str, payload: OwnerApprovalResolve
    ) -> dict[str, Any]:
        aid = approval_id.strip()
        now = utc_now()
        doc = self.db.owner_approvals.find_one_and_update(
            {"approval_id": aid, "status": "pending"},
            {
                "$set": {
                    "status": payload.status,
                    "owner_decision": payload.owner_decision,
                    "resolved_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not doc:
            existing = self.db.owner_approvals.find_one({"approval_id": aid})
            if not existing:
                raise NotFoundError(f"Approval '{aid}' not found")
            raise ConflictError(f"Approval '{aid}' is already resolved ({existing.get('status')})")

        # Persist bot learning if owner supplied a phrase -> SKU correction
        if payload.learned_phrase and payload.corrected_sku:
            self.save_matching_correction(
                phrase=payload.learned_phrase,
                corrected_sku=payload.corrected_sku,
                notes=payload.owner_decision,
            )
        return serialize_document(doc)

    # ------------------------------------------------------------------
    # Bot Learning, Order Status Transitions, Edits & Daily Summary
    # ------------------------------------------------------------------

    def save_matching_correction(
        self, phrase: str, corrected_sku: str, notes: Optional[str] = None
    ) -> dict[str, Any]:
        cleaned_phrase = phrase.strip().lower()
        sku = corrected_sku.strip().upper()
        self.get_product_by_sku(sku)
        now = utc_now()
        doc = self.db.matching_corrections.find_one_and_update(
            {"phrase": cleaned_phrase},
            {
                "$set": {
                    "phrase": cleaned_phrase,
                    "corrected_sku": sku,
                    "notes": notes,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return serialize_document(doc)

    def list_matching_corrections(self) -> list[dict[str, Any]]:
        cursor = self.db.matching_corrections.find({}).sort("updated_at", DESCENDING)
        return [serialize_document(doc) for doc in cursor]

    def get_or_create_customer_by_phone(
        self,
        phone: str,
        name: str = "Walk-in Customer",
        customer_type: str = "household",
    ) -> tuple[dict[str, Any], bool]:
        """Return (customer, is_new_customer) for conversational ordering."""
        try:
            cleaned_phone = validate_and_normalize_phone(phone)
        except ValueError as exc:
            raise ValidationDomainError(str(exc)) from exc
        existing = self.db.customers.find_one({"phone": cleaned_phone})
        if existing:
            return serialize_document(existing), False
        created = self.create_customer(
            CustomerCreate(
                name=name.strip() or "Walk-in Customer",
                phone=cleaned_phone,
                customer_type="wholesale" if customer_type == "wholesale" else "household",
                credit_limit=0,
                current_credit_balance=0,
            )
        )
        return created, True

    def update_order_status(self, order_id: str, new_status: str) -> dict[str, Any]:
        oid = order_id.strip()
        allowed = {
            "new",
            "awaiting_confirmation",
            "needs_clarification",
            "pending_approval",
            "confirmed",
            "packed",
            "delivered",
            "cancelled",
        }
        if new_status not in allowed:
            raise ValidationDomainError(f"Unsupported order status '{new_status}'")

        order = self.get_order_by_id(oid)
        if new_status == "confirmed" and not order.get("inventory_deducted"):
            return self.confirm_order_and_deduct_stock(oid)

        now = utc_now()
        updated = self.db.orders.find_one_and_update(
            {"order_id": oid},
            {"$set": {"order_status": new_status, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return serialize_document(updated)

    def apply_order_edit(
        self,
        order_id: str,
        updated_items: list[dict[str, Any]],
        subtotal: float,
        discount: float,
        total_amount: float,
        line_diffs: list[dict[str, Any]],
        delivery_date: Optional[str] = None,
    ) -> dict[str, Any]:
        """Atomically update affected order lines, increment version (v2), and reconcile stock deltas."""
        oid = order_id.strip()

        def _op(session):
            now = utc_now()
            order = self.db.orders.find_one({"order_id": oid}, session=session)
            if not order:
                raise NotFoundError(f"Order '{oid}' not found")
            if order.get("order_status") in ("packed", "delivered", "cancelled"):
                raise ConflictError(
                    f"Order '{oid}' is already '{order.get('order_status')}' and cannot be silently edited"
                )

            was_deducted = bool(order.get("inventory_deducted"))
            if was_deducted:
                old_qty_by_sku: dict[str, Any] = {}
                for old_item in order.get("items", []):
                    s = old_item["sku"]
                    old_qty_by_sku[s] = old_qty_by_sku.get(s, to_decimal(0, 3)) + to_decimal(
                        old_item["quantity"], 3
                    )

                new_qty_by_sku: dict[str, Any] = {}
                for new_item in updated_items:
                    s = new_item["sku"]
                    new_qty_by_sku[s] = new_qty_by_sku.get(s, to_decimal(0, 3)) + to_decimal(
                        new_item["quantity"], 3
                    )

                all_skus = set(old_qty_by_sku.keys()) | set(new_qty_by_sku.keys())
                for sku in all_skus:
                    old_q = old_qty_by_sku.get(sku, to_decimal(0, 3))
                    new_q = new_qty_by_sku.get(sku, to_decimal(0, 3))
                    diff_q = new_q - old_q  # positive => need more stock; negative => return stock
                    if diff_q == 0:
                        continue

                    product = self.db.products.find_one(
                        {"store_id": (order.get("store_id") or "STORE-001"), "sku": sku},
                        session=session,
                    )
                    if not product:
                        raise NotFoundError(f"Product '{sku}' not found")
                    prev_stock = to_decimal(product.get("stock_quantity", 0), 3)
                    next_stock = prev_stock - diff_q
                    if next_stock < 0:
                        raise InsufficientStockError(
                            f"Insufficient stock for edit on '{sku}': available {prev_stock}, extra needed {diff_q}"
                        )
                    self.db.products.update_one(
                        {"store_id": (order.get("store_id") or "STORE-001"), "sku": sku},
                        {"$set": {"stock_quantity": Decimal128(next_stock), "updated_at": now}},
                        session=session,
                    )
                    self.db.inventory_logs.insert_one(
                        {
                            "store_id": (order.get("store_id") or "STORE-001"),
                            "product_sku": sku,
                            "previous_stock": Decimal128(prev_stock),
                            "quantity_changed": Decimal128(-diff_q),
                            "new_stock": Decimal128(next_stock),
                            "operation_type": "reversal" if diff_q < 0 else "deduction",
                            "order_id": oid,
                            "reason": f"Post-confirmation edit v{int(order.get('order_version', 1)) + 1}",
                            "created_at": now,
                        },
                        session=session,
                    )

            serialized_items = [
                {
                    "sku": item["sku"],
                    "name": item["name"],
                    "quantity": to_decimal128(item["quantity"], places=3),
                    "unit": item["unit"],
                    "unit_price": to_decimal128(item["unit_price"], places=2),
                    "bulk_applied": bool(item.get("bulk_applied", False)),
                    "line_total": to_decimal128(item["line_total"], places=2),
                }
                for item in updated_items
            ]

            next_version = int(order.get("order_version", 1)) + 1
            update_fields: dict[str, Any] = {
                "items": serialized_items,
                "subtotal": to_decimal128(subtotal, places=2),
                "discount": to_decimal128(discount, places=2),
                "total_amount": to_decimal128(total_amount, places=2),
                "order_version": next_version,
                "last_diff": line_diffs,
                "updated_at": now,
            }
            if delivery_date is not None:
                update_fields["delivery_date"] = delivery_date

            updated_order = self.db.orders.find_one_and_update(
                {"order_id": oid},
                {"$set": update_fields},
                return_document=ReturnDocument.AFTER,
                session=session,
            )

            self.db.order_history.update_one(
                {"customer_id": order["customer_id"], "order_id": oid},
                {
                    "$set": {
                        "items": serialized_items,
                        "total_amount": to_decimal128(total_amount, places=2),
                        "preferred_products": [i["sku"] for i in updated_items],
                    }
                },
                session=session,
            )
            return serialize_document(updated_order)

        return self._run_tx(_op)

    def get_daily_summary(self, store_id: Optional[str] = None) -> dict[str, Any]:
        """Compute live owner dashboard metrics from MongoDB (optionally scoped by store)."""
        orders = self.list_orders(
            store_id=store_id, limit=500, created_after=pakistan_day_start_utc()
        )
        status_counts: dict[str, int] = {
            "new": 0,
            "awaiting_confirmation": 0,
            "needs_clarification": 0,
            "pending_approval": 0,
            "confirmed": 0,
            "packed": 0,
            "delivered": 0,
            "cancelled": 0,
        }
        total_revenue = 0.0
        for o in orders:
            st = o.get("order_status", "new")
            status_counts[st] = status_counts.get(st, 0) + 1
            if st in ("confirmed", "packed", "delivered"):
                total_revenue += float(o.get("total_amount", 0))

        inventory = self.get_inventory_summary(store_id=store_id)
        low_stock_items = [i for i in inventory if i.get("is_low_stock")]
        out_of_stock_items = [i for i in inventory if i.get("is_out_of_stock")]
        pending_approvals = self.list_owner_approvals(
            status="pending", store_id=store_id, limit=200
        )
        customers = self.list_customers(limit=500)
        total_outstanding_credit = sum(
            float(c.get("current_credit_balance", 0)) for c in customers
        )

        return {
            "store_id": store_id,
            "total_orders": len(orders),
            "status_counts": status_counts,
            "total_sales_revenue": round(total_revenue, 2),
            "low_stock_count": len(low_stock_items),
            "out_of_stock_count": len(out_of_stock_items),
            "pending_approvals_count": len(pending_approvals),
            "total_outstanding_credit": round(total_outstanding_credit, 2),
        }

    def list_owner_approvals(
        self,
        status: Optional[str] = None,
        store_id: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        if status:
            query["status"] = status.strip()
        cursor = self.db.owner_approvals.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    def list_notifications(
        self,
        phone: Optional[str] = None,
        store_id: Optional[str] = None,
        order_id: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if phone:
            query["recipient_phone"] = validate_and_normalize_phone(phone)
        if store_id:
            query["store_id"] = store_id.strip().upper()
        if order_id:
            query["order_id"] = order_id.strip()
        cursor = self.db.notifications.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    def update_notification_delivery_status(
        self,
        provider_message_id: str,
        delivery_status: str,
        description: Optional[str] = None,
        provider_timestamp: Optional[int] = None,
    ) -> bool:
        notification = self.db.notifications.find_one(
            {
                "provider": "green_api",
                "provider_response.idMessage": provider_message_id,
            }
        )
        if not notification:
            return False

        delivery_progress = {"sent": 1, "delivered": 2, "read": 3}
        current_status = notification.get("provider_delivery_status")
        if (
            current_status in delivery_progress
            and delivery_status in delivery_progress
            and delivery_progress[delivery_status] < delivery_progress[current_status]
        ):
            return True

        update_fields: dict[str, Any] = {
            "provider_delivery_status": delivery_status,
            "provider_delivery_updated_at": utc_now(),
        }
        if description:
            update_fields["provider_delivery_description"] = description
        if provider_timestamp is not None:
            update_fields["provider_delivery_timestamp"] = provider_timestamp

        self.db.notifications.update_one(
            {"_id": notification["_id"]}, {"$set": update_fields}
        )
        inbox_update: dict[str, Any] = {
            "reply_delivery_status": delivery_status,
            "reply_delivery_updated_at": utc_now(),
        }
        if description:
            inbox_update["reply_delivery_description"] = description
        self.db.whatsapp_messages.update_one(
            {"reply_notification_id": notification["notification_id"]},
            {"$set": inbox_update},
        )
        return True

    def record_whatsapp_message(
        self,
        store_id: str,
        from_phone: str,
        sender_name: str,
        input_type: str,
        body: str,
        message_id: Optional[str] = None,
        media_filename: Optional[str] = None,
        store_phone: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now()
        doc = {
            "message_id": message_id or _new_id("WAM"),
            "store_id": store_id.strip().upper(),
            "store_phone": store_phone,
            "from_phone": validate_and_normalize_phone(from_phone),
            "sender_name": sender_name.strip() or "WhatsApp User",
            "input_type": input_type,
            "body": body,
            "media_filename": media_filename,
            "processing_status": "received",
            "order_id": None,
            "bot_reply": None,
            "created_at": now,
            "updated_at": now,
        }
        self.db.whatsapp_messages.insert_one(doc)
        return serialize_document(doc)

    def update_whatsapp_message_status(
        self,
        message_id: str,
        processing_status: str,
        bot_reply: Optional[str] = None,
        order_id: Optional[str] = None,
        reply_delivery_status: Optional[str] = None,
        reply_delivery_provider: Optional[str] = None,
        reply_notification_id: Optional[str] = None,
        reply_delivery_description: Optional[str] = None,
    ) -> None:
        update_fields: dict[str, Any] = {
            "processing_status": processing_status,
            "bot_reply": bot_reply,
            "order_id": order_id,
            "updated_at": utc_now(),
        }
        if reply_delivery_status is not None:
            update_fields["reply_delivery_status"] = reply_delivery_status
        if reply_delivery_provider is not None:
            update_fields["reply_delivery_provider"] = reply_delivery_provider
        if reply_notification_id is not None:
            update_fields["reply_notification_id"] = reply_notification_id
        if reply_delivery_description is not None:
            update_fields["reply_delivery_description"] = reply_delivery_description

        self.db.whatsapp_messages.update_one(
            {"message_id": message_id},
            {"$set": update_fields},
        )

    def list_whatsapp_messages(
        self,
        store_id: Optional[str] = None,
        from_phone: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        if from_phone:
            query["from_phone"] = validate_and_normalize_phone(from_phone)
        cursor = self.db.whatsapp_messages.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    def create_processing_log(self, payload: ProcessingLogCreate) -> dict[str, Any]:
        now = utc_now()
        doc = {
            "store_id": (payload.store_id or "STORE-001").strip().upper(),
            "log_id": payload.log_id or _new_id("LOG"),
            "order_id": payload.order_id,
            "customer_id": payload.customer_id,
            "input_type": payload.input_type,
            "processing_stage": payload.processing_stage,
            "extracted_data": payload.extracted_data,
            "confidence": payload.confidence,
            "risk_flags": payload.risk_flags,
            "token_usage": payload.token_usage,
            "processing_time": payload.processing_time,
            "status": payload.status,
            "error_message": payload.error_message,
            "created_at": now,
        }
        try:
            self.db.processing_logs.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ConflictError(f"Processing log '{doc['log_id']}' already exists") from exc
        return serialize_document(doc)

    def list_processing_logs(
        self,
        order_id: Optional[str] = None,
        customer_id: Optional[str] = None,
        status: Optional[str] = None,
        store_id: Optional[str] = None,
        input_type: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if store_id:
            query["store_id"] = store_id.strip().upper()
        if order_id:
            query["order_id"] = order_id.strip()
        if customer_id:
            query["customer_id"] = customer_id.strip()
        if status:
            query["status"] = status.strip()
        if input_type:
            query["input_type"] = input_type.strip().lower()
        cursor = self.db.processing_logs.find(query).sort("created_at", DESCENDING).limit(limit)
        return [serialize_document(doc) for doc in cursor]

    def get_trace_summary(self, store_id: Optional[str] = None) -> dict[str, Any]:
        """Aggregate real token counts, latency, input types, and risk flags from processing_logs."""
        logs = self.list_processing_logs(store_id=store_id, limit=500)
        total_prompt = 0
        total_completion = 0
        total_tokens = 0
        total_latency_ms = 0.0
        by_input_type: dict[str, int] = {"text": 0, "voice": 0, "image": 0}
        by_status: dict[str, int] = {"success": 0, "warning": 0, "error": 0}
        risk_flag_counts: dict[str, int] = {}

        for lg in logs:
            tu = lg.get("token_usage") or {}
            p_tok = int(tu.get("prompt_tokens", 0) or 0)
            c_tok = int(tu.get("completion_tokens", 0) or 0)
            t_tok = int(tu.get("total_tokens", p_tok + c_tok) or 0)
            total_prompt += p_tok
            total_completion += c_tok
            total_tokens += t_tok
            total_latency_ms += float(lg.get("processing_time", 0) or 0)

            it = lg.get("input_type", "text")
            by_input_type[it] = by_input_type.get(it, 0) + 1
            st = lg.get("status", "success")
            by_status[st] = by_status.get(st, 0) + 1

            for flag in lg.get("risk_flags", []):
                risk_flag_counts[flag] = risk_flag_counts.get(flag, 0) + 1

        total_runs = len(logs)
        return {
            "store_id": store_id,
            "total_runs": total_runs,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_completion,
            "total_tokens": total_tokens,
            "avg_processing_ms": round(total_latency_ms / total_runs, 2) if total_runs else 0.0,
            "by_input_type": by_input_type,
            "by_status": by_status,
            "risk_flag_counts": risk_flag_counts,
        }

    def record_order_history(self, payload: OrderHistoryCreate) -> dict[str, Any]:
        self.get_customer_by_id(payload.customer_id)
        purchase_date = payload.purchase_date or utc_now()
        doc = {
            "customer_id": payload.customer_id.strip(),
            "order_id": payload.order_id.strip(),
            "items": payload.items,
            "total_amount": to_decimal128(payload.total_amount, places=2),
            "purchase_date": purchase_date,
            "preferred_products": payload.preferred_products,
        }
        self.db.order_history.update_one(
            {"customer_id": doc["customer_id"], "order_id": doc["order_id"]},
            {"$setOnInsert": doc},
            upsert=True,
        )
        saved = self.db.order_history.find_one(
            {"customer_id": doc["customer_id"], "order_id": doc["order_id"]}
        )
        return serialize_document(saved)
