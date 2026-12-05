import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.database.mongodb import (
    ensure_indexes,
    pakistan_day_start_utc,
    to_decimal128,
    utc_now,
)
from app.database.repositories import StoreRepository
from app.models.schemas import CustomerCreate, ProductCreate
from app.routes.deps import get_repository, handle_domain_errors
from app.services.export_service import (
    export_ledger_csv,
    export_stock_csv,
    format_whatsapp_confirmation,
    generate_invoice_pdf,
)
from app.services.seed_service import seed_database

router = APIRouter(prefix="/api/v1", tags=["Dashboard & Exports"])


class CatalogImportRequest(BaseModel):
    products: list[dict[str, Any]] = Field(default_factory=list)
    customers: list[dict[str, Any]] = Field(default_factory=list)
    overwrite_existing: bool = True


@router.get("/dashboard/summary")
@handle_domain_errors
def get_dashboard_summary(
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    summary = repo.get_daily_summary(store_id=store_id)
    low_stock = repo.get_inventory_summary(low_stock_only=True, store_id=store_id)
    pending_approvals = repo.list_owner_approvals(
        status="pending", store_id=store_id, limit=50
    )
    return {
        "status": "success",
        "summary": summary,
        "low_stock_items": low_stock,
        "pending_approvals": pending_approvals,
    }


@router.get("/orders/{order_id}/whatsapp")
@handle_domain_errors
def get_order_whatsapp_confirmation(
    order_id: str,
    repo: StoreRepository = Depends(get_repository),
):
    order = repo.get_order_by_id(order_id)
    return {
        "status": "success",
        "order_id": order["order_id"],
        "order_version": order.get("order_version", 1),
        "whatsapp_message": format_whatsapp_confirmation(order),
    }


@router.get("/orders/{order_id}/invoice.pdf")
@handle_domain_errors
def download_order_invoice_pdf(
    order_id: str,
    lang: str = Query(default="en", description="Invoice language: 'en' or 'ur'"),
    repo: StoreRepository = Depends(get_repository),
):
    order = repo.get_order_by_id(order_id)
    pdf_bytes = generate_invoice_pdf(order, language=lang)
    suffix = "ur" if lang.lower().startswith("ur") else "en"
    filename = f"invoice_{order['order_id']}_v{order.get('order_version', 1)}_{suffix}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/exports/stock.csv")
@handle_domain_errors
def export_stock_sheet(
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    inventory = repo.get_inventory_summary(store_id=store_id)
    csv_text = export_stock_csv(inventory)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="live_stock_sheet.csv"'},
    )


@router.get("/exports/ledger.csv")
@handle_domain_errors
def export_sales_and_credit_ledger(
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    day_start = pakistan_day_start_utc()
    orders = repo.list_orders(
        store_id=store_id, limit=500, created_after=day_start
    )
    transactions = repo.list_transactions(limit=500, created_after=day_start)
    customers = repo.list_customers(limit=500)
    csv_text = export_ledger_csv(orders, transactions, customers)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="daily_sales_credit_ledger.csv"'},
    )


@router.get("/exports/traces.json")
@handle_domain_errors
def export_traces_json(
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    summary = repo.get_trace_summary(store_id=store_id)
    logs = repo.list_processing_logs(store_id=store_id, limit=500)
    payload = json.dumps({"trace_summary": summary, "logs": logs}, indent=2)
    return Response(
        content=payload,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="ai_pipeline_traces.json"'},
    )


@router.post("/seed")
@handle_domain_errors
def run_seed(repo: StoreRepository = Depends(get_repository)):
    summary = seed_database(database=repo.db)
    return {"status": "success", **summary}


@router.post("/catalog/import")
@handle_domain_errors
def import_unseen_data(
    payload: CatalogImportRequest,
    repo: StoreRepository = Depends(get_repository),
):
    """Dynamically import judge/owner catalog & customer JSON without hardcoding."""
    ensure_indexes(repo.db)
    prod_count = 0
    cust_count = 0
    now = utc_now()

    for raw_p in payload.products:
        p = ProductCreate(**raw_p)
        doc = {
            "sku": p.sku,
            "name": p.name,
            "aliases": p.aliases,
            "category": p.category,
            "brand": p.brand,
            "unit": p.unit,
            "price": to_decimal128(p.price, places=2),
            "bulk_rules": [
                {
                    "min_quantity": to_decimal128(r.min_quantity, places=3),
                    "unit_price": to_decimal128(r.unit_price, places=2),
                    "description": r.description,
                }
                for r in p.bulk_rules
            ],
            "stock_quantity": to_decimal128(p.stock_quantity, places=3),
            "low_stock_threshold": to_decimal128(p.low_stock_threshold, places=3),
            "is_active": p.is_active,
            "updated_at": now,
        }
        if payload.overwrite_existing:
            repo.db.products.update_one(
                {"sku": p.sku},
                {"$set": doc, "$setOnInsert": {"created_at": now}},
                upsert=True,
            )
        else:
            repo.db.products.update_one(
                {"sku": p.sku},
                {"$setOnInsert": {**doc, "created_at": now}},
                upsert=True,
            )
        prod_count += 1

    for raw_c in payload.customers:
        c = CustomerCreate(**raw_c)
        cid = c.customer_id or f"CUST-{c.phone[-4:]}"
        doc = {
            "customer_id": cid,
            "name": c.name,
            "phone": c.phone,
            "customer_type": c.customer_type,
            "preferred_brands": c.preferred_brands,
            "credit_limit": to_decimal128(c.credit_limit, places=2),
            "current_credit_balance": to_decimal128(c.current_credit_balance, places=2),
            "purchase_history": c.purchase_history,
            "updated_at": now,
        }
        if payload.overwrite_existing:
            repo.db.customers.update_one(
                {"phone": c.phone},
                {"$set": doc, "$setOnInsert": {"created_at": now}},
                upsert=True,
            )
        else:
            repo.db.customers.update_one(
                {"phone": c.phone},
                {"$setOnInsert": {**doc, "created_at": now}},
                upsert=True,
            )
        cust_count += 1

    return {
        "status": "success",
        "products_imported": prod_count,
        "customers_imported": cust_count,
    }
