import logging
import os
from typing import Any, Optional
import uuid

import requests
from pymongo.database import Database

from app.database.mongodb import serialize_document, utc_now
from app.utils.validators import validate_and_normalize_phone

logger = logging.getLogger(__name__)


def _phone_digits(normalized_phone: str) -> str:
    """Strip formatting characters to get pure E.164 digits (e.g. 923155237318)."""
    return "".join(ch for ch in normalized_phone if ch.isdigit())


def _is_dummy_token(token: Optional[str]) -> bool:
    if not token:
        return True
    cleaned = token.strip().lower()
    return cleaned in ("dummy", "your_token", "your_green_api_token", "replace_me")


def get_notification_provider() -> str:
    """Detect active messaging provider from environment variables."""
    green_url = os.getenv("GREEN_API_URL", "").strip()
    green_id = os.getenv("GREEN_API_ID_INSTANCE", "").strip()
    green_token = os.getenv("GREEN_API_TOKEN_INSTANCE", "").strip()
    if green_url and green_id and green_token:
        return "green_api_dummy" if _is_dummy_token(green_token) else "green_api"

    if os.getenv("WHATSAPP_ACCESS_TOKEN") and os.getenv("WHATSAPP_PHONE_NUMBER_ID"):
        return "whatsapp_cloud"
    if (
        os.getenv("TWILIO_ACCOUNT_SID")
        and os.getenv("TWILIO_AUTH_TOKEN")
        and os.getenv("TWILIO_FROM_NUMBER")
    ):
        return "twilio"
    return "demo"


def mark_non_whatsapp_number(
    database: Database, raw_phone: str, reason: str = "Not registered on WhatsApp"
) -> None:
    """Record a phone number confirmed as not having WhatsApp."""
    phone = validate_and_normalize_phone(raw_phone)
    now = utc_now()
    database.whatsapp_non_users.update_one(
        {"phone": phone},
        {
            "$set": {"phone": phone, "reason": reason, "updated_at": now},
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
    )


def check_whatsapp_registered(database: Database, raw_phone: str) -> tuple[bool, Optional[str]]:
    """Verify whether a number is registered on WhatsApp (Green-API live check + non-user cache)."""
    phone = validate_and_normalize_phone(raw_phone)

    blocked = database.whatsapp_non_users.find_one({"phone": phone})
    if blocked:
        return False, blocked.get("reason") or "This number is not registered on WhatsApp."

    # Demo convention: 0399-XXXXXXX simulates a valid mobile number without WhatsApp
    if phone.startswith("+92-399-"):
        return (
            False,
            "No active WhatsApp account found on this mobile number (0399 demo non-WhatsApp range).",
        )

    extra_blocked = os.getenv("WA_DEMO_UNREGISTERED_NUMBERS", "")
    if extra_blocked:
        blocked_set = {p.strip() for p in extra_blocked.split(",") if p.strip()}
        if phone in blocked_set:
            return False, "This mobile number is not registered on WhatsApp."

    # Live Green-API checkWhatsapp when real token is configured
    if get_notification_provider() == "green_api":
        base_url = os.getenv("GREEN_API_URL", "").rstrip("/")
        id_instance = os.getenv("GREEN_API_ID_INSTANCE", "").strip()
        token = os.getenv("GREEN_API_TOKEN_INSTANCE", "").strip()
        digits = _phone_digits(phone)
        try:
            resp = requests.post(
                f"{base_url}/waInstance{id_instance}/checkWhatsapp/{token}",
                json={"phoneNumber": int(digits)},
                timeout=8,
            )
            if resp.ok:
                data = resp.json()
                if data.get("existsWhatsapp") is False:
                    reason = "This mobile number is not registered on WhatsApp (verified via Green-API)."
                    mark_non_whatsapp_number(database, phone, reason)
                    return False, reason
        except Exception as exc:
            logger.warning("Green-API checkWhatsapp failed (falling back cleanly): %s", exc)

    return True, None


def send_notification(
    database: Database,
    recipient_phone: str,
    body: str,
    message_type: str,
    order_id: Optional[str] = None,
    store_id: Optional[str] = None,
    channel: str = "whatsapp",
) -> dict[str, Any]:
    """Validate phone, dispatch via Green-API / Meta / Twilio (or dummy), and log in MongoDB."""
    normalized_phone = validate_and_normalize_phone(recipient_phone)
    digits = _phone_digits(normalized_phone)
    provider = get_notification_provider()
    now = utc_now()
    notification_id = f"MSG-{uuid.uuid4().hex[:10].upper()}"
    status = "simulated_sent"
    provider_response: dict[str, Any] = {"mode": provider}

    if provider == "green_api_dummy":
        provider_response = {
            "mode": "green_api_dummy",
            "idInstance": os.getenv("GREEN_API_ID_INSTANCE"),
            "chatId": f"{digits}@c.us",
            "webhookUrl": os.getenv("GREEN_API_WEBHOOK_URL"),
        }

    elif provider == "green_api":
        base_url = os.getenv("GREEN_API_URL", "").rstrip("/")
        id_instance = os.getenv("GREEN_API_ID_INSTANCE", "").strip()
        token = os.getenv("GREEN_API_TOKEN_INSTANCE", "").strip()
        chat_id = f"{digits}@c.us"
        try:
            resp = requests.post(
                f"{base_url}/waInstance{id_instance}/sendMessage/{token}",
                json={"chatId": chat_id, "message": body[:4096]},
                timeout=10,
            )
            if resp.ok:
                status = "sent"
                provider_response = resp.json()
            else:
                status = "provider_error"
                provider_response = {
                    "status_code": resp.status_code,
                    "body": resp.text[:300],
                }
        except Exception as exc:
            status = "provider_error"
            provider_response = {"error": str(exc)}

    elif provider == "whatsapp_cloud":
        token = os.getenv("WHATSAPP_ACCESS_TOKEN")
        phone_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
        otp_template = os.getenv("WHATSAPP_OTP_TEMPLATE")
        if message_type == "otp" and otp_template:
            import re

            m = re.search(r"\b(\d{6})\b", body)
            otp_val = m.group(1) if m else body[:16]
            payload = {
                "messaging_product": "whatsapp",
                "to": digits,
                "type": "template",
                "template": {
                    "name": otp_template,
                    "language": {"code": os.getenv("WHATSAPP_OTP_TEMPLATE_LANG", "en_US")},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [{"type": "text", "text": otp_val}],
                        }
                    ],
                },
            }
        else:
            payload = {
                "messaging_product": "whatsapp",
                "to": digits,
                "type": "text",
                "text": {"body": body[:4096]},
            }

        try:
            resp = requests.post(
                f"https://graph.facebook.com/v21.0/{phone_id}/messages",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=8,
            )
            if resp.ok:
                status = "sent"
                provider_response = resp.json()
            else:
                err_json = {}
                try:
                    err_json = resp.json()
                except Exception:
                    pass
                err_code = (err_json.get("error") or {}).get("code")
                if err_code == 131026:
                    status = "not_on_whatsapp"
                    mark_non_whatsapp_number(
                        database,
                        normalized_phone,
                        "Meta WhatsApp Cloud API returned error 131026 (not a WhatsApp user)",
                    )
                else:
                    status = "provider_error"
                provider_response = {
                    "status_code": resp.status_code,
                    "body": err_json or resp.text[:300],
                }
        except Exception as exc:
            status = "provider_error"
            provider_response = {"error": str(exc)}

    elif provider == "twilio":
        sid = os.getenv("TWILIO_ACCOUNT_SID")
        auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        from_num = os.getenv("TWILIO_FROM_NUMBER")
        to_e164 = f"+{digits}"
        to_val = f"whatsapp:{to_e164}" if channel == "whatsapp" else to_e164
        from_val = (
            from_num
            if (from_num or "").startswith("whatsapp:") or channel != "whatsapp"
            else f"whatsapp:{from_num}"
        )
        try:
            resp = requests.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                auth=(sid, auth_token),
                data={"From": from_val, "To": to_val, "Body": body[:1600]},
                timeout=8,
            )
            if resp.ok:
                status = "sent"
                provider_response = {"sid": resp.json().get("sid")}
            else:
                status = "provider_error"
                provider_response = {
                    "status_code": resp.status_code,
                    "body": resp.text[:300],
                }
        except Exception as exc:
            status = "provider_error"
            provider_response = {"error": str(exc)}

    doc = {
        "notification_id": notification_id,
        "recipient_phone": normalized_phone,
        "channel": channel,
        "provider": provider,
        "message_type": message_type,
        "order_id": order_id,
        "store_id": store_id,
        "body": body,
        "status": status,
        "provider_response": provider_response,
        "created_at": now,
    }
    database.notifications.insert_one(doc)
    return serialize_document(doc)


def configure_green_api_webhook(webhook_url: Optional[str] = None) -> dict[str, Any]:
    """Configure incomingWebhook settings on Green-API instance when real token is set."""
    provider = get_notification_provider()
    target_url = (webhook_url or os.getenv("GREEN_API_WEBHOOK_URL") or "").strip()
    if provider == "green_api_dummy":
        return {
            "status": "simulated",
            "provider": provider,
            "webhook_url": target_url,
            "message": "GREEN_API_TOKEN_INSTANCE is still 'dummy'. Replace it with your real token to push settings to Green-API.",
        }
    if provider != "green_api":
        return {
            "status": "skipped",
            "provider": provider,
            "message": "Green-API env vars are not active.",
        }
    base_url = os.getenv("GREEN_API_URL", "").rstrip("/")
    id_instance = os.getenv("GREEN_API_ID_INSTANCE", "").strip()
    token = os.getenv("GREEN_API_TOKEN_INSTANCE", "").strip()
    resp = requests.post(
        f"{base_url}/waInstance{id_instance}/setSettings/{token}",
        json={
            "webhookUrl": target_url,
            "incomingWebhook": "yes",
            "outgoingWebhook": "no",
            "stateWebhook": "no",
        },
        timeout=10,
    )
    resp.raise_for_status()
    return {"status": "configured", "provider": provider, "webhook_url": target_url, "response": resp.json()}
