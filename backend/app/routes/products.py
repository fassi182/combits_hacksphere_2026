from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from app.database.repositories import StoreRepository
from app.models.schemas import ProductCreate, ProductUpdate, StockAdjustRequest
from app.routes.deps import get_repository, handle_domain_errors

router = APIRouter(prefix="/api/v1", tags=["Products & Inventory"])


@router.get("/products")
@handle_domain_errors
def list_products(
    search: Optional[str] = Query(default=None, description="Search by SKU, alias, name, or brand"),
    category: Optional[str] = Query(default=None),
    active_only: bool = Query(default=True),
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    items = repo.list_products(
        search=search, category=category, active_only=active_only, store_id=store_id
    )
    return {"status": "success", "count": len(items), "products": items}


@router.post("/products", status_code=status.HTTP_201_CREATED)
@handle_domain_errors
def create_product(
    payload: ProductCreate,
    repo: StoreRepository = Depends(get_repository),
):
    product = repo.create_product(payload)
    return {"status": "success", "product": product}


@router.get("/products/{sku}")
@handle_domain_errors
def get_product(
    sku: str,
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    product = repo.get_product_by_sku(sku, store_id=store_id)
    return {"status": "success", "product": product}


@router.patch("/products/{sku}")
@handle_domain_errors
def update_product(
    sku: str,
    payload: ProductUpdate,
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    product = repo.update_product(sku, payload, store_id=store_id)
    return {"status": "success", "product": product}


@router.delete("/products/{sku}")
@handle_domain_errors
def delete_product(
    sku: str,
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    result = repo.delete_product(sku, store_id=store_id)
    return {"status": "success", **result}


@router.get("/inventory")
@handle_domain_errors
def get_inventory(
    low_stock_only: bool = Query(default=False),
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    items = repo.get_inventory_summary(low_stock_only=low_stock_only, store_id=store_id)
    return {"status": "success", "count": len(items), "inventory": items}


@router.get("/inventory/logs")
@handle_domain_errors
def get_inventory_logs(
    sku: Optional[str] = Query(default=None),
    order_id: Optional[str] = Query(default=None),
    store_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    repo: StoreRepository = Depends(get_repository),
):
    logs = repo.list_inventory_logs(
        product_sku=sku, order_id=order_id, store_id=store_id, limit=limit
    )
    return {"status": "success", "count": len(logs), "logs": logs}


@router.post("/inventory/{sku}/adjust")
@handle_domain_errors
def adjust_inventory(
    sku: str,
    payload: StockAdjustRequest,
    store_id: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    result = repo.adjust_stock(sku, payload, store_id=store_id)
    return {"status": "success", **result}
