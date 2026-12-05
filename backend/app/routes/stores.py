from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, status

from app.database.repositories import StoreRepository
from app.models.schemas import StoreCreate
from app.routes.deps import get_repository, handle_domain_errors
from app.services.auth_service import get_session_profile

router = APIRouter(prefix="/api/v1", tags=["Stores & Notifications"])


@router.get("/stores")
@handle_domain_errors
def list_stores(
    owner_phone: Optional[str] = Query(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    stores = repo.list_stores(owner_phone=owner_phone)
    return {"status": "success", "count": len(stores), "stores": stores}


@router.post("/stores", status_code=status.HTTP_201_CREATED)
@handle_domain_errors
def create_store(
    payload: StoreCreate,
    authorization: Optional[str] = Header(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        profile = get_session_profile(repo.db, token)
        if profile and profile.get("user"):
            payload.owner_user_id = payload.owner_user_id or profile["user"]["user_id"]
            payload.owner_phone = payload.owner_phone or profile["user"]["phone"]

    store = repo.create_store(payload)
    return {"status": "success", "store": store}


@router.get("/stores/{store_id}")
@handle_domain_errors
def get_store(
    store_id: str,
    repo: StoreRepository = Depends(get_repository),
):
    store = repo.get_store_by_id(store_id)
    products = repo.list_products(store_id=store["store_id"], active_only=True)
    return {"status": "success", "store": store, "products": products}


@router.get("/notifications")
@handle_domain_errors
def list_notifications(
    phone: Optional[str] = Query(default=None),
    store_id: Optional[str] = Query(default=None),
    order_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    repo: StoreRepository = Depends(get_repository),
):
    items = repo.list_notifications(
        phone=phone, store_id=store_id, order_id=order_id, limit=limit
    )
    return {"status": "success", "count": len(items), "notifications": items}
