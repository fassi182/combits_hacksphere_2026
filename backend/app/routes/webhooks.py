import os
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse
import requests

from app.database.repositories import StoreRepository
from app.routes.deps import get_repository, handle_domain_errors
from app.services.agent_service import KiryanaAgentOrchestrator
from app.services.notification_service import (
    configure_green_api_webhook,
    get_notification_provider,
    mark_non_whatsapp_number,
    send_notification,
)
from app.utils.validators import validate_and_normalize_phone

router = APIRouter(prefix="/api/v1", tags=["WhatsApp Webhooks & Inbox"])


def _resolve_store_for_display_phone(
    repo: StoreRepository, raw_display_phone: Optional[str]
) -> str:
    """Match an incoming WhatsApp webhook display_phone_number to its registered store."""
    if raw_display_phone:
        try:
            normalized = validate_and_normalize_phone(f"+{raw_display_phone.lstrip('+')}")
            store = repo.db.stores.find_one({"phone": normalized, "is_active": True})
            if store:
                return store["store_id"]
        except ValueError:
            pass
    return "STORE-001"


def _download_meta_media(media_id: str) -> tuple[Optional[bytes], Optional[str]]:
    """Fetch binary audio/image from Meta WhatsApp Cloud API when WHATSAPP_ACCESS_TOKEN is set."""
    token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    if not token or not media_id:
        return None, None
    try:
        meta_resp = requests.get(
            f"https://graph.facebook.com/v21.0/{media_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=8,
        )
        if not meta_resp.ok:
            return None, None
        info = meta_resp.json()
        media_url = info.get("url")
        mime_type = info.get("mime_type")
        if not media_url:
            return None, None
        bin_resp = requests.get(
            media_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        if bin_resp.ok:
            return bin_resp.content, mime_type
    except Exception:
        return None, None
    return None, None


def _process_incoming_whatsapp_message(
    repo: StoreRepository,
    from_phone: str,
    sender_name: str,
    store_id: str,
    input_type: str,
    text: Optional[str],
    media_bytes: Optional[bytes] = None,
    media_mime_type: Optional[str] = None,
    media_filename: Optional[str] = None,
    payment_method: str = "cash",
    external_msg_id: Optional[str] = None,
) -> dict[str, Any]:
    # Idempotency: ignore duplicate Meta webhook deliveries with same external_msg_id
    if external_msg_id:
        existing_msg = repo.db.whatsapp_messages.find_one({"message_id": external_msg_id})
        if existing_msg:
            return {
                "status": "success",
                "duplicate_ignored": True,
                "inbox_message_id": external_msg_id,
            }

    store = repo.get_store_by_id(store_id)
    inbox_msg = repo.record_whatsapp_message(
        store_id=store["store_id"],
        store_phone=store.get("phone"),
        from_phone=from_phone,
        sender_name=sender_name,
        input_type=input_type,
        body=text or f"[{input_type.upper()} media: {media_filename or 'attachment'}]",
        media_filename=media_filename,
        message_id=external_msg_id,
    )

    orchestrator = KiryanaAgentOrchestrator(repo)
    try:
        result = orchestrator.process_turn(
            customer_phone=from_phone,
            customer_name=sender_name,
            payment_method=payment_method,
            input_type=input_type,
            text=text,
            media_bytes=media_bytes,
            media_mime_type=media_mime_type,
            store_id=store["store_id"],
            order_channel="whatsapp",
        )
    except Exception as exc:
        repo.update_whatsapp_message_status(
            inbox_msg["message_id"],
            processing_status="error",
            bot_reply=str(exc),
        )
        raise

    if result.get("filtered_non_order"):
        repo.update_whatsapp_message_status(
            inbox_msg["message_id"],
            processing_status="filtered_non_order",
            bot_reply="Ignored non-order personal chat (filtered automatically)",
            order_id=None,
        )
        return {
            "status": "success",
            "inbox_message_id": inbox_msg["message_id"],
            **result,
        }

    # Ensure every WhatsApp customer reply is dispatched back to their WhatsApp number
    notif = result.get("notification_receipt")
    if not notif and result.get("reply"):
        notif = send_notification(
            database=repo.db,
            recipient_phone=from_phone,
            body=result["reply"],
            message_type="whatsapp_reply",
            order_id=(result.get("order") or {}).get("order_id"),
            store_id=store["store_id"],
            channel="whatsapp",
        )
        result["notification_receipt"] = notif

    order_id = (result.get("order") or {}).get("order_id")
    proc_status = (
        "awaiting_confirmation"
        if result.get("awaiting_confirmation")
        else ("needs_clarification" if result.get("needs_clarification") else "processed")
    )
    delivery_receipt = notif or {}
    provider_response = delivery_receipt.get("provider_response") or {}
    delivery_description = provider_response.get("error") or provider_response.get("body")
    if isinstance(delivery_description, dict):
        delivery_description = str(delivery_description)[:300]
    repo.update_whatsapp_message_status(
        inbox_msg["message_id"],
        processing_status=proc_status,
        bot_reply=result.get("reply"),
        order_id=order_id,
        reply_delivery_status=delivery_receipt.get("status"),
        reply_delivery_provider=delivery_receipt.get("provider"),
        reply_notification_id=delivery_receipt.get("notification_id"),
        reply_delivery_description=(
            str(delivery_description)[:300] if delivery_description else None
        ),
    )
    return {
        "status": "success",
        "inbox_message_id": inbox_msg["message_id"],
        **result,
    }


@router.get("/webhooks/whatsapp")
def verify_whatsapp_webhook(
    mode: Optional[str] = Query(default=None, alias="hub.mode"),
    token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
):
    """Standard Meta WhatsApp Cloud API webhook verification endpoint."""
    expected = os.getenv("WHATSAPP_VERIFY_TOKEN", "combits_wa_verify_2026")
    if mode == "subscribe" and token == expected and challenge is not None:
        return PlainTextResponse(content=challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Invalid WhatsApp webhook verify token")


@router.post("/webhooks/whatsapp")
async def receive_whatsapp_webhook(
    request: Request,
    repo: StoreRepository = Depends(get_repository),
):
    """Receive real Meta WhatsApp Cloud API webhook events (messages + 131026 status failures)."""
    payload = await request.json()
    processed_count = 0

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = {
                c.get("wa_id"): (c.get("profile") or {}).get("name", "WhatsApp Customer")
                for c in value.get("contacts", [])
            }

            # 1. Handle delivery status failures (e.g. 131026 = not on WhatsApp)
            for st in value.get("statuses", []):
                if st.get("status") == "failed":
                    recipient = st.get("recipient_id")
                    errors = st.get("errors") or []
                    for err in errors:
                        if err.get("code") == 131026 and recipient:
                            mark_non_whatsapp_number(
                                repo.db,
                                f"+{recipient.lstrip('+')}",
                                "Meta webhook status 131026: not a WhatsApp user",
                            )

            display_phone = (value.get("metadata") or {}).get("display_phone_number")
            target_store_id = _resolve_store_for_display_phone(repo, display_phone)

            # 2. Handle incoming customer messages
            for msg in value.get("messages", []):
                raw_from = msg.get("from", "")
                if not raw_from or "@g.us" in raw_from:
                    continue
                from_phone = f"+{raw_from.lstrip('+')}"
                sender_name = contacts.get(raw_from, "WhatsApp Customer")
                msg_type = msg.get("type", "text")
                msg_id = msg.get("id")

                text_body: Optional[str] = None
                media_bytes: Optional[bytes] = None
                media_mime: Optional[str] = None
                input_type = "text"

                if msg_type == "text":
                    text_body = (msg.get("text") or {}).get("body")
                elif msg_type == "audio":
                    input_type = "voice"
                    media_id = (msg.get("audio") or {}).get("id")
                    media_bytes, media_mime = _download_meta_media(media_id)
                elif msg_type == "image":
                    input_type = "image"
                    media_id = (msg.get("image") or {}).get("id")
                    text_body = (msg.get("image") or {}).get("caption")
                    media_bytes, media_mime = _download_meta_media(media_id)

                if text_body or media_bytes:
                    _process_incoming_whatsapp_message(
                        repo=repo,
                        from_phone=from_phone,
                        sender_name=sender_name,
                        store_id=target_store_id,
                        input_type=input_type,
                        text=text_body,
                        media_bytes=media_bytes,
                        media_mime_type=media_mime,
                        external_msg_id=msg_id,
                    )
                    processed_count += 1

    return {"status": "success", "processed": processed_count}


@router.post("/webhooks/whatsapp/simulate")
@handle_domain_errors
def simulate_incoming_whatsapp(
    from_phone: str = Form(...),
    sender_name: str = Form(default="WhatsApp Customer"),
    store_id: str = Form(default="STORE-001"),
    input_type: str = Form(default="text"),
    payment_method: str = Form(default="cash"),
    text: Optional[str] = Form(default=None),
    file: Optional[UploadFile] = File(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    """Simulate a customer sending a text, voice note, or handwritten photo to a store's official WhatsApp."""
    media_bytes: Optional[bytes] = None
    media_mime: Optional[str] = None
    media_filename: Optional[str] = None

    if file is not None:
        media_bytes = file.file.read()
        if not media_bytes:
            raise HTTPException(status_code=400, detail="Uploaded media file is empty")
        media_filename = file.filename
        media_mime = file.content_type or (
            "audio/webm" if input_type == "voice" else "image/jpeg"
        )
        if input_type == "text":
            input_type = "voice" if media_mime.startswith("audio/") else "image"

    if not (text and text.strip()) and media_bytes is None:
        raise HTTPException(status_code=400, detail="Provide text or a voice/image file")

    return _process_incoming_whatsapp_message(
        repo=repo,
        from_phone=from_phone,
        sender_name=sender_name,
        store_id=store_id,
        input_type=input_type,
        text=text,
        media_bytes=media_bytes,
        media_mime_type=media_mime,
        media_filename=media_filename,
        payment_method=payment_method,
    )


@router.get("/whatsapp/inbox")
@handle_domain_errors
def list_whatsapp_inbox(
    store_id: Optional[str] = Query(default=None),
    from_phone: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    repo: StoreRepository = Depends(get_repository),
):
    messages = repo.list_whatsapp_messages(
        store_id=store_id, from_phone=from_phone, limit=limit
    )
    return {"status": "success", "count": len(messages), "messages": messages}


def _download_direct_media(
    download_url: Optional[str], fallback_mime: str
) -> tuple[Optional[bytes], Optional[str]]:
    """Download Green-API voice or image attachment from downloadUrl."""
    if not download_url:
        return None, None
    try:
        resp = requests.get(download_url, timeout=15)
        if resp.ok and resp.content:
            ctype = resp.headers.get("Content-Type") or fallback_mime
            return resp.content, ctype.split(";")[0].strip()
    except Exception:
        return None, None
    return None, None


@router.get("/whatsapp/webhook")
def green_api_webhook_status():
    """Health/info check for Green-API webhook URL."""
    return {
        "status": "ready",
        "provider": get_notification_provider(),
        "idInstance": os.getenv("GREEN_API_ID_INSTANCE"),
    }


@router.post("/whatsapp/webhook")
async def receive_green_api_webhook(
    request: Request,
    repo: StoreRepository = Depends(get_repository),
):
    """Receive Green-API incoming messages and outgoing delivery status updates."""
    payload = await request.json()
    type_webhook = payload.get("typeWebhook")
    if type_webhook == "outgoingMessageStatus":
        instance_data = payload.get("instanceData") or {}
        configured_instance = os.getenv("GREEN_API_ID_INSTANCE", "").strip()
        if not configured_instance or str(instance_data.get("idInstance", "")) != configured_instance:
            return {"status": "ignored", "reason": "instance_mismatch"}
        if payload.get("sendByApi") is not True:
            return {"status": "ignored", "reason": "not_sent_by_api"}

        provider_message_id = payload.get("idMessage")
        delivery_status = payload.get("status")
        valid_statuses = {
            "sent",
            "delivered",
            "read",
            "failed",
            "noAccount",
            "notInGroup",
            "suspended",
        }
        if not provider_message_id or delivery_status not in valid_statuses:
            return {"status": "ignored", "reason": "invalid_delivery_status"}

        updated = repo.update_notification_delivery_status(
            provider_message_id=str(provider_message_id),
            delivery_status=delivery_status,
            description=payload.get("description"),
            provider_timestamp=payload.get("timestamp"),
        )
        if not updated:
            return {"status": "ignored", "reason": "notification_not_found"}
        return {"status": "success", "delivery_status": delivery_status}

    if type_webhook != "incomingMessageReceived":
        return {"status": "ignored", "reason": f"typeWebhook={type_webhook}"}

    sender_data = payload.get("senderData") or {}
    chat_id = sender_data.get("chatId") or ""
    raw_sender = sender_data.get("sender") or chat_id
    if not raw_sender or "@g.us" in chat_id or "status@broadcast" in chat_id:
        return {"status": "ignored", "reason": "group_or_broadcast"}

    sender_digits = raw_sender.split("@")[0].lstrip("+")
    if not sender_digits.isdigit():
        return {"status": "ignored", "reason": "invalid_sender"}
    from_phone = f"+{sender_digits}"
    sender_name = (
        sender_data.get("senderName")
        or sender_data.get("senderContactName")
        or "WhatsApp Customer"
    )

    instance_data = payload.get("instanceData") or {}
    wid_raw = instance_data.get("wid") or ""
    wid_digits = wid_raw.split("@")[0] if wid_raw else None
    target_store_id = _resolve_store_for_display_phone(repo, wid_digits)

    msg_data = payload.get("messageData") or {}
    type_msg = msg_data.get("typeMessage")
    msg_id = payload.get("idMessage")

    text_body: Optional[str] = None
    media_bytes: Optional[bytes] = None
    media_mime: Optional[str] = None
    media_filename: Optional[str] = None
    input_type = "text"

    if type_msg == "textMessage":
        text_body = (msg_data.get("textMessageData") or {}).get("textMessage")
    elif type_msg in ("extendedTextMessage", "quotedMessage"):
        text_body = (msg_data.get("extendedTextMessageData") or {}).get("text")
    elif type_msg == "audioMessage":
        input_type = "voice"
        f_data = msg_data.get("fileMessageData") or {}
        media_filename = f_data.get("fileName") or "voice.ogg"
        media_bytes, media_mime = _download_direct_media(
            f_data.get("downloadUrl"), f_data.get("mimeType") or "audio/ogg"
        )
    elif type_msg == "imageMessage":
        input_type = "image"
        f_data = msg_data.get("fileMessageData") or {}
        text_body = f_data.get("caption")
        media_filename = f_data.get("fileName") or "list.jpg"
        media_bytes, media_mime = _download_direct_media(
            f_data.get("downloadUrl"), f_data.get("mimeType") or "image/jpeg"
        )

    if not text_body and not media_bytes:
        return {"status": "ignored", "reason": f"unsupported_typeMessage={type_msg}"}

    return _process_incoming_whatsapp_message(
        repo=repo,
        from_phone=from_phone,
        sender_name=sender_name,
        store_id=target_store_id,
        input_type=input_type,
        text=text_body,
        media_bytes=media_bytes,
        media_mime_type=media_mime,
        media_filename=media_filename,
        external_msg_id=msg_id,
    )


@router.get("/whatsapp/provider")
def whatsapp_provider_status():
    """Return currently active WhatsApp provider mode (green_api, green_api_dummy, etc.)."""
    return {
        "status": "success",
        "provider": get_notification_provider(),
        "green_api_url": os.getenv("GREEN_API_URL"),
        "green_api_id_instance": os.getenv("GREEN_API_ID_INSTANCE"),
        "green_api_webhook_url": os.getenv("GREEN_API_WEBHOOK_URL"),
    }


@router.post("/whatsapp/green-api/configure-webhook")
def apply_green_api_webhook(webhook_url: Optional[str] = Query(default=None)):
    """Enable incoming messages and outgoing delivery status callbacks in Green-API."""
    try:
        return configure_green_api_webhook(webhook_url=webhook_url)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Green-API config failed: {exc}") from exc
