from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from app.database.repositories import StoreRepository
from app.models.schemas import CustomerCreate, CustomerCreditUpdateRequest
from app.routes.deps import get_repository, handle_domain_errors

router = APIRouter(prefix="/api/v1", tags=["Customers & Credit"])


@router.get("/customers")
@handle_domain_errors
def list_customers(
    phone: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    repo: StoreRepository = Depends(get_repository),
):
    customers = repo.list_customers(phone=phone, search=search, limit=limit)
    return {"status": "success", "count": len(customers), "customers": customers}


@router.post("/customers", status_code=status.HTTP_201_CREATED)
@handle_domain_errors
def create_customer(
    payload: CustomerCreate,
    repo: StoreRepository = Depends(get_repository),
):
    customer = repo.create_customer(payload)
    return {"status": "success", "customer": customer}


@router.get("/customers/{customer_id}")
@handle_domain_errors
def get_customer(
    customer_id: str,
    repo: StoreRepository = Depends(get_repository),
):
    customer = repo.get_customer_by_id(customer_id)
    return {"status": "success", "customer": customer}


@router.get("/customers/{customer_id}/history")
@handle_domain_errors
def get_customer_history(
    customer_id: str,
    repo: StoreRepository = Depends(get_repository),
):
    history = repo.get_customer_history(customer_id)
    return {"status": "success", **history}


@router.patch("/customers/{customer_id}/credit")
@handle_domain_errors
def update_customer_credit(
    customer_id: str,
    payload: CustomerCreditUpdateRequest,
    repo: StoreRepository = Depends(get_repository),
):
    result = repo.update_customer_credit(customer_id, payload)
    return {"status": "success", **result}
