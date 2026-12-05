
import json
import logging
import os
from pathlib import Path
from time import sleep
from typing import Any, Optional

from dotenv import load_dotenv
from google import genai
from google.genai.errors import APIError
from google.genai import types

_BACKEND_ENV = Path(__file__).resolve().parents[2] / ".env"
load_dotenv()
if not os.getenv("GEMINI_API_KEY") and _BACKEND_ENV.exists():
    load_dotenv(dotenv_path=_BACKEND_ENV)

API_KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

if not API_KEY:
    raise ValueError("GEMINI_API_KEY is missing from .env")

client = genai.Client(api_key=API_KEY)
logger = logging.getLogger(__name__)


def _generate_content_with_retry(**kwargs: Any) -> Any:
    for attempt in range(2):
        try:
            return client.models.generate_content(**kwargs)
        except APIError as exc:
            if attempt == 1 or exc.code not in (429, 500, 502, 503, 504):
                raise
            logger.warning(
                "Gemini request returned transient status %s; retrying once",
                exc.code,
            )
            sleep(1)
    raise RuntimeError("Gemini retry loop ended unexpectedly")


def extract_usage_metadata(response: Any) -> dict[str, int]:
    """Read real token counts returned by the Gemini API response."""
    usage = getattr(response, "usage_metadata", None)
    if not usage:
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
    completion_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
    total_tokens = int(
        getattr(usage, "total_token_count", 0) or (prompt_tokens + completion_tokens)
    )
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }


def generate_ai_response(message: str) -> str:
    """Simple single-turn text generation (preserved for /api/v1/message compatibility)."""
    response = _generate_content_with_retry(
        model=MODEL,
        contents=message,
    )

    if not response.text:
        raise ValueError("Gemini returned an empty response")

    return response.text


def generate_structured_json(
    prompt: str,
    media_bytes: Optional[bytes] = None,
    media_mime_type: Optional[str] = None,
    temperature: float = 0.1,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Run multimodal Gemini inference (text, audio, or image) and return parsed JSON + token usage."""
    parts: list[Any] = [prompt]
    if media_bytes is not None and media_mime_type:
        parts.append(
            types.Part.from_bytes(
                data=media_bytes,
                mime_type=media_mime_type,
            )
        )

    config = types.GenerateContentConfig(
        temperature=temperature,
        response_mime_type="application/json",
    )

    response = _generate_content_with_retry(
        model=MODEL,
        contents=parts,
        config=config,
    )

    if not response.text:
        raise ValueError("Gemini returned an empty structured response")

    raw_text = response.text.strip()
    if raw_text.startswith("```"):
        raw_text = raw_text.strip("`")
        if raw_text.lower().startswith("json"):
            raw_text = raw_text[4:].strip()

    parsed = json.loads(raw_text)
    usage = extract_usage_metadata(response)
    return parsed, usage

