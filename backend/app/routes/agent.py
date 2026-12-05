from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.database.repositories import StoreRepository
from app.routes.deps import get_repository, handle_domain_errors
from app.services.agent_service import KiryanaAgentOrchestrator

router = APIRouter(prefix="/api/v1/agent", tags=["Conversational Agent"])


class LearnCorrectionRequest(BaseModel):
    phrase: str = Field(..., min_length=1, max_length=150)
    corrected_sku: str = Field(..., min_length=1, max_length=64)
    notes: Optional[str] = None


class ResetSessionRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=120)


@router.post("/process")
@handle_domain_errors
def process_customer_message(
    customer_phone: str = Form(...),
    customer_name: Optional[str] = Form(default="Walk-in Customer"),
    customer_type: str = Form(default="household"),
    payment_method: str = Form(default="cash"),
    input_type: str = Form(default="text"),
    text: Optional[str] = Form(default=None),
    session_id: Optional[str] = Form(default=None),
    store_id: str = Form(default="STORE-001"),
    order_channel: str = Form(default="app"),
    file: Optional[UploadFile] = File(default=None),
    repo: StoreRepository = Depends(get_repository),
):
    media_bytes: Optional[bytes] = None
    media_mime_type: Optional[str] = None

    if file is not None:
        media_bytes = file.file.read()
        if not media_bytes:
            raise HTTPException(status_code=400, detail="Uploaded media file is empty")
        media_mime_type = file.content_type
        if not media_mime_type:
            fname = (file.filename or "").lower()
            if fname.endswith((".mp3", ".mpeg")):
                media_mime_type = "audio/mp3"
            elif fname.endswith(".wav"):
                media_mime_type = "audio/wav"
            elif fname.endswith(".ogg"):
                media_mime_type = "audio/ogg"
            elif fname.endswith(".m4a"):
                media_mime_type = "audio/mp4"
            elif fname.endswith(".webm"):
                media_mime_type = "audio/webm"
            elif fname.endswith(".png"):
                media_mime_type = "image/png"
            elif fname.endswith(".webp"):
                media_mime_type = "image/webp"
            else:
                media_mime_type = "image/jpeg"

        if input_type == "text":
            input_type = "voice" if media_mime_type.startswith("audio/") else "image"

    if not (text and text.strip()) and media_bytes is None:
        raise HTTPException(
            status_code=400,
            detail="Provide either a text message or an audio/image file",
        )

    orchestrator = KiryanaAgentOrchestrator(repo)
    return orchestrator.process_turn(
        customer_phone=customer_phone,
        customer_name=customer_name,
        customer_type=customer_type,
        payment_method=payment_method,
        input_type=input_type,
        text=text,
        media_bytes=media_bytes,
        media_mime_type=media_mime_type,
        session_id=session_id,
        store_id=store_id,
        order_channel=order_channel,
    )


@router.post("/reset")
def reset_session(
    payload: ResetSessionRequest,
    repo: StoreRepository = Depends(get_repository),
):
    orchestrator = KiryanaAgentOrchestrator(repo)
    orchestrator.reset_session(payload.session_id)
    return {"status": "success", "session_id": payload.session_id}


@router.get("/learn")
@handle_domain_errors
def list_learned_corrections(repo: StoreRepository = Depends(get_repository)):
    corrections = repo.list_matching_corrections()
    return {"status": "success", "count": len(corrections), "corrections": corrections}


@router.post("/learn")
@handle_domain_errors
def save_learned_correction(
    payload: LearnCorrectionRequest,
    repo: StoreRepository = Depends(get_repository),
):
    saved = repo.save_matching_correction(
        phrase=payload.phrase,
        corrected_sku=payload.corrected_sku,
        notes=payload.notes,
    )
    return {"status": "success", "correction": saved}
