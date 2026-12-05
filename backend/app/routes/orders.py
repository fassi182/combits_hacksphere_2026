from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel

from app.database.repositories import StoreRepository
from app.models.schemas import OrderCreate
from app.routes.deps import get_repository, handle_domain_errors

router = APIRouter(prefix="/api/v1", tags=["Orders"])


class OrderStatusUpdate(BaseModel):
    order_status: Literal[
        "new",
        "needs_clarification",
        "pending_approval",
        "confirmed",
        "packed",
        "delivered",
        "cancelled",
    ]


@router.get("/orders")
@handle_domain_errors
def list_orders(
    order_status: Optional[str] = Query(default=None),
    customer_id: Optional[str] = Query(default=None),
    customer_phone: Optional[str] = Query(default=None),
    store_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    repo: StoreRepository = Depends(get_repository),
):
    orders = repo.list_orders(
        order_status=order_status,
        customer_id=customer_id,
        customer_phone=customer_phone,
        store_id=store_id,
        limit=limit,
    )
    return {"status": "success", "count": len(orders), "orders": orders}


@router.post("/orders", status_code=status.HTTP_201_CREATED)
@handle_domain_errors
def create_order(
    payload: OrderCreate,
    repo: StoreRepository = Depends(get_repository),
):
    order = repo.create_order(payload)
    return {"status": "success", "order": order}


@router.get("/orders/{order_id}")
@handle_domain_errors
def get_order(
    order_id: str,
    repo: StoreRepository = Depends(get_repository),
):
    order = repo.get_order_by_id(order_id)
    return {"status": "success", "order": order}


@router.post("/orders/{order_id}/confirm")
@handle_domain_errors
def confirm_order(
    order_id: str,
    repo: StoreRepository = Depends(get_repository),
):
    order = repo.confirm_order_and_deduct_stock(order_id)
    return {"status": "success", "order": order}


@router.patch("/orders/{order_id}/status")
@handle_domain_errors
def update_order_status(
    order_id: str,
    payload: OrderStatusUpdate,
    repo: StoreRepository = Depends(get_repository),
):
    order = repo.update_order_status(order_id, payload.order_status)
    return {"status": "success", "order": order}
