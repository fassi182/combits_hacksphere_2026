from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException

from app.database.repositories import StoreRepository
from app.models.schemas import OTPRequest, OTPVerifyRequest, PasswordLoginRequest
from app.routes.deps import get_repository
from app.services.auth_service import (
    get_session_profile,
    login_with_password,
    request_otp,
    verify_otp_and_login,
)

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


@router.post("/request-otp")
def send_login_otp(
    payload: OTPRequest,
    repo: StoreRepository = Depends(get_repository),
):
    try:
        return request_otp(
            database=repo.db,
            raw_phone=payload.phone,
            name=payload.name,
            customer_type=payload.customer_type,
            simulate_no_whatsapp=payload.simulate_no_whatsapp,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/verify-otp")
def verify_login_otp(
    payload: OTPVerifyRequest,
    repo: StoreRepository = Depends(get_repository),
):
    try:
        return verify_otp_and_login(
            database=repo.db,
            raw_phone=payload.phone,
            otp_code=payload.otp,
            name=payload.name,
            customer_type=payload.customer_type,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/login")
def login_password(
    payload: PasswordLoginRequest,
    repo: StoreRepository = Depends(get_repository),
):
    try:
        return login_with_password(
            database=repo.db,
            raw_phone=payload.phone,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@router.get("/me")
def get_current_user(
    authorization: Optional[str] = Header(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    profile = get_session_profile(repo.db, token)
    if not profile:
        raise HTTPException(status_code=401, detail="Invalid or expired session token")
    return {"status": "success", **profile}
