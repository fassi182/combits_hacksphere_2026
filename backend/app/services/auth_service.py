from datetime import timedelta
import hashlib
import hmac
import secrets
from typing import Any, Optional
import uuid

from pymongo import DESCENDING
from pymongo.database import Database

from app.database.mongodb import serialize_document, to_decimal128, utc_now
from app.services.notification_service import (
    check_whatsapp_registered,
    get_notification_provider,
    mark_non_whatsapp_number,
    send_notification,
)
from app.utils.validators import validate_and_normalize_phone

OTP_TTL_MINUTES = 5
MAX_OTP_ATTEMPTS = 5
SESSION_TTL_DAYS = 7


def _hash_otp(phone: str, otp: str) -> str:
    return hashlib.sha256(f"{phone}:{otp}".encode("utf-8")).hexdigest()


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def _verify_password(password: str, stored_hash: Optional[str]) -> bool:
    if not stored_hash or "$" not in stored_hash:
        return False
    salt, expected_hex = stored_hash.split("$", 1)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


def _sanitize_user(user_doc: dict[str, Any]) -> dict[str, Any]:
    cleaned = serialize_document(user_doc)
    cleaned.pop("password_hash", None)
    return cleaned


def request_otp(
    database: Database,
    raw_phone: str,
    name: Optional[str] = None,
    customer_type: str = "household",
    simulate_no_whatsapp: bool = False,
) -> dict[str, Any]:
    """Verify WhatsApp eligibility, generate 6-digit OTP, and dispatch ONLY via WhatsApp."""
    phone = validate_and_normalize_phone(raw_phone)
    if simulate_no_whatsapp:
        raise ValueError(
            "This mobile number does not have an active WhatsApp account. Only WhatsApp-enabled numbers can register."
        )

    is_wa, reason = check_whatsapp_registered(database, phone)
    if not is_wa:
        raise ValueError(
            reason or "This mobile number is not registered on WhatsApp."
        )

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    now = utc_now()
    expires_at = now + timedelta(minutes=OTP_TTL_MINUTES)

    database.otp_sessions.update_one(
        {"phone": phone},
        {
            "$set": {
                "phone": phone,
                "otp_hash": _hash_otp(phone, otp_code),
                "name": (name or "").strip() or None,
                "customer_type": "wholesale" if customer_type == "wholesale" else "household",
                "attempts": 0,
                "verified": False,
                "expires_at": expires_at,
                "updated_at": now,
            },
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
    )

    msg = (
        f"Your Kiryana Store WhatsApp verification OTP is {otp_code}. "
        f"Valid for {OTP_TTL_MINUTES} minutes. Do not share this code."
    )
    notif = send_notification(
        database=database,
        recipient_phone=phone,
        body=msg,
        message_type="otp",
        channel="whatsapp",
    )
    if notif.get("status") == "not_on_whatsapp":
        mark_non_whatsapp_number(database, phone, "Number is not registered on WhatsApp")
        raise ValueError(
            "WhatsApp delivery failed: this mobile number is not registered on WhatsApp."
        )

    provider = get_notification_provider()
    is_demo_mode = provider in ("demo", "green_api_dummy")
    return {
        "status": "success",
        "phone": phone,
        "provider_mode": provider,
        "whatsapp_verified_reachable": True,
        "expires_in_seconds": OTP_TTL_MINUTES * 60,
        "demo_otp": otp_code if is_demo_mode else None,
        "notification_id": notif["notification_id"],
        "message": (
            f"Demo WhatsApp OTP sent to {phone} (mode: {provider}; replace 'dummy' token for live WhatsApp delivery)"
            if is_demo_mode
            else f"WhatsApp OTP sent to {phone} via {provider}"
        ),
    }


def verify_otp_and_login(
    database: Database,
    raw_phone: str,
    otp_code: str,
    name: Optional[str] = None,
    customer_type: str = "household",
    password: Optional[str] = None,
) -> dict[str, Any]:
    """Verify OTP, register/update user & password, link customer profile, and issue a session token."""
    phone = validate_and_normalize_phone(raw_phone)
    cleaned_otp = otp_code.strip()
    if not cleaned_otp.isdigit() or len(cleaned_otp) != 6:
        raise ValueError("OTP must be a 6-digit numeric code")

    if password is not None and len(password) < 6:
        raise ValueError("Password must be at least 6 characters long")

    session_doc = database.otp_sessions.find_one({"phone": phone})
    if not session_doc:
        raise ValueError("No OTP requested for this mobile number. Please request a new OTP.")
    if session_doc.get("verified"):
        raise ValueError("This OTP has already been used. Please request a new OTP.")

    now = utc_now()
    expires_at = session_doc.get("expires_at")
    if expires_at and expires_at < now:
        raise ValueError("OTP has expired. Please request a new OTP.")

    attempts = int(session_doc.get("attempts", 0))
    if attempts >= MAX_OTP_ATTEMPTS:
        raise ValueError("Too many incorrect OTP attempts. Please request a new OTP.")

    expected_hash = session_doc.get("otp_hash", "")
    actual_hash = _hash_otp(phone, cleaned_otp)
    if not hmac.compare_digest(expected_hash, actual_hash):
        database.otp_sessions.update_one({"phone": phone}, {"$inc": {"attempts": 1}})
        remaining = MAX_OTP_ATTEMPTS - (attempts + 1)
        raise ValueError(f"Invalid OTP code. {remaining} attempt(s) remaining.")

    existing_user = database.users.find_one({"phone": phone})
    if not existing_user and not password:
        raise ValueError("Please set a password (minimum 6 characters) to complete registration.")

    database.otp_sessions.update_one(
        {"phone": phone},
        {"$set": {"verified": True, "verified_at": now}},
    )

    resolved_name = (
        (name or "").strip()
        or session_doc.get("name")
        or (existing_user.get("name") if existing_user else None)
        or "Store User"
    )
    resolved_type = (
        customer_type
        if customer_type in ("household", "wholesale")
        else session_doc.get("customer_type", "household")
    )

    if existing_user:
        user_id = existing_user["user_id"]
        user_updates: dict[str, Any] = {
            "name": resolved_name,
            "is_verified": True,
            "last_login_at": now,
            "updated_at": now,
        }
        if password:
            user_updates["password_hash"] = _hash_password(password)
        database.users.update_one({"phone": phone}, {"$set": user_updates})
    else:
        user_id = f"USR-{uuid.uuid4().hex[:10].upper()}"
        database.users.insert_one(
            {
                "user_id": user_id,
                "phone": phone,
                "name": resolved_name,
                "password_hash": _hash_password(password or ""),
                "is_verified": True,
                "created_at": now,
                "last_login_at": now,
                "updated_at": now,
            }
        )

    # Ensure linked customer profile exists
    existing_cust = database.customers.find_one({"phone": phone})
    if not existing_cust:
        cust_id = f"CUST-{uuid.uuid4().hex[:8].upper()}"
        database.customers.insert_one(
            {
                "customer_id": cust_id,
                "user_id": user_id,
                "name": resolved_name,
                "phone": phone,
                "customer_type": resolved_type,
                "preferred_brands": [],
                "credit_limit": to_decimal128(0, places=2),
                "current_credit_balance": to_decimal128(0, places=2),
                "purchase_history": [],
                "created_at": now,
                "updated_at": now,
            }
        )
    else:
        cust_id = existing_cust["customer_id"]
        database.customers.update_one(
            {"phone": phone},
            {"$set": {"user_id": user_id, "updated_at": now}},
        )

    token = secrets.token_urlsafe(32)
    database.auth_sessions.insert_one(
        {
            "token": token,
            "user_id": user_id,
            "phone": phone,
            "created_at": now,
            "expires_at": now + timedelta(days=SESSION_TTL_DAYS),
        }
    )

    user_doc = database.users.find_one({"user_id": user_id})
    customer_doc = database.customers.find_one({"customer_id": cust_id})
    owned_stores = list(
        database.stores.find({"owner_phone": phone}).sort("created_at", DESCENDING)
    )

    return {
        "status": "success",
        "token": token,
        "user": _sanitize_user(user_doc),
        "customer": serialize_document(customer_doc),
        "owned_stores": [serialize_document(s) for s in owned_stores],
    }


def login_with_password(
    database: Database,
    raw_phone: str,
    password: str,
) -> dict[str, Any]:
    """Authenticate an existing registered user with mobile number and password."""
    phone = validate_and_normalize_phone(raw_phone)
    user_doc = database.users.find_one({"phone": phone})
    if not user_doc:
        raise ValueError("No account found for this mobile number. Please register first.")
    if not user_doc.get("password_hash"):
        raise ValueError("No password is set for this account yet. Use Register / Reset Password via OTP.")
    if not _verify_password(password, user_doc.get("password_hash")):
        raise ValueError("Incorrect password. Please try again.")

    now = utc_now()
    database.users.update_one(
        {"user_id": user_doc["user_id"]},
        {"$set": {"last_login_at": now, "updated_at": now}},
    )
    token = secrets.token_urlsafe(32)
    database.auth_sessions.insert_one(
        {
            "token": token,
            "user_id": user_doc["user_id"],
            "phone": phone,
            "created_at": now,
            "expires_at": now + timedelta(days=SESSION_TTL_DAYS),
        }
    )

    refreshed_user = database.users.find_one({"user_id": user_doc["user_id"]})
    customer_doc = database.customers.find_one({"phone": phone})
    owned_stores = list(
        database.stores.find({"owner_phone": phone}).sort("created_at", DESCENDING)
    )

    return {
        "status": "success",
        "token": token,
        "user": _sanitize_user(refreshed_user),
        "customer": serialize_document(customer_doc) if customer_doc else None,
        "owned_stores": [serialize_document(s) for s in owned_stores],
    }


def get_session_profile(database: Database, token: str) -> Optional[dict[str, Any]]:
    """Lookup active auth session by Bearer token."""
    if not token:
        return None
    sess = database.auth_sessions.find_one({"token": token})
    if not sess:
        return None
    if sess.get("expires_at") and sess["expires_at"] < utc_now():
        return None
    user_doc = database.users.find_one({"user_id": sess["user_id"]})
    if not user_doc:
        return None
    customer_doc = database.customers.find_one({"phone": user_doc["phone"]})
    owned_stores = list(
        database.stores.find({"owner_phone": user_doc["phone"]}).sort("created_at", DESCENDING)
    )
    return {
        "user": _sanitize_user(user_doc),
        "customer": serialize_document(customer_doc) if customer_doc else None,
        "owned_stores": [serialize_document(s) for s in owned_stores],
    }
