import os
from typing import Any, Optional

from app.services.gemini import MODEL, generate_structured_json

EXTRACTION_SYSTEM_PROMPT = """
You are the NLU, Speech-to-Text, and Handwritten OCR extractor for a Pakistani kiryana & wholesale grocery store.
The user input may be:
- Plain text (Urdu, English, Roman Urdu, or mixed)
- An audio voice note (transcribe accurately first, preserving Roman Urdu / Urdu terms like dedh, paao, darjan, chawal, doodh, anday, cheeni, wohi)
- A handwritten shopping list photo (perform careful OCR first, reading every line item)

Return ONLY a single valid JSON object with this exact schema:
{
  "transcript_or_ocr_text": "exact text / transcription / OCR reading of the input",
  "detected_language": "urdu | english | roman_urdu | mixed",
  "intent": "new_order | edit_order | confirm_reply | complaint | question | greeting | non_order_chat",
  "is_order_related": true,
  "is_same_as_last_time": false,
  "payment_preference": "cash | credit | unspecified",
  "items": [
    {
      "raw_text": "original phrase for this item",
      "item": "product name or alias (e.g. chawal, anday, doodh, cheeni, sugar, eggs)",
      "quantity": 1.5,
      "quantity_text": "original quantity wording (e.g. 'dedh', '2', 'paao', '500')",
      "unit": "kg | g | paao | dozen | darjan | pack | piece | unknown",
      "brand": "brand name if explicitly stated, else null",
      "is_usual_reference": false,
      "confidence": 0.95
    }
  ],
  "edit_actions": [
    {
      "action": "remove | update_quantity | add | change_delivery_date | substitute",
      "target_item": "item name or sku mentioned (e.g. rice, eggs, milk, tarang)",
      "new_quantity": 5,
      "new_unit": "kg | dozen | pack | null",
      "new_delivery_date": "e.g. tomorrow or YYYY-MM-DD, else null"
    }
  ],
  "confirmation_reply": "yes | no | substitute_accept | clarification_answer | none",
  "clarification_value": "if user is answering a clarifying question (e.g. '5 kg', 'Basmati', 'Tarang'), put it here, else null",
  "complaint_or_question_summary": "short summary if intent is complaint or question, else null"
}

Rules:
1. Do NOT calculate prices, totals, or stock. Only extract language, intent, items, and edits.
2. Preserve local Urdu/Roman Urdu unit words in quantity_text (dedh, dhai, paao, darjan, aadha, sawa) and convert dedh=1.5, dhai=2.5, aadha=0.5, sawa=1.25 when obvious.
3. If the customer says "wohi doodh jo pichli baar liya tha" or "same milk as last time", set "is_usual_reference": true on that item (with quantity=1 if not specified).
4. If the entire message is "same as last time" or "the usual", set "is_same_as_last_time": true.
5. If the user is modifying an existing order ("Remove the eggs", "make the rice 5 kg", "deliver tomorrow instead"), set intent="edit_order" and populate edit_actions.
6. If the user is reporting bad quality, a complaint, or asking an out-of-scope question ("Kal wale anday kharab niklay thay"), set intent="complaint" or "question".
7. If a customer sends "2 anday" without saying dozen/darjan, keep unit="piece" and quantity=2 so downstream guardrails can catch unit conflicts.
8. Keep confidence between 0.0 and 1.0 reflecting transcription/OCR clarity.
9. ORDER-ONLY FILTER: If the message is casual personal chat, chit-chat, status reaction, forward, joke, or completely unrelated to buying groceries, editing/confirming an order, or store complaints/inquiries (e.g. "Kya haal hai bhai", "kal match dekhna", "happy birthday"), set "intent": "non_order_chat" and "is_order_related": false with empty items=[]. Otherwise set "is_order_related": true.
"""


def _optional_langsmith_trace(payload: dict[str, Any]) -> None:
    """Best-effort optional LangSmith run logging when LANGSMITH_API_KEY is configured."""
    if os.getenv("LANGSMITH_TRACING", "false").lower() != "true":
        return
    api_key = os.getenv("LANGSMITH_API_KEY")
    if not api_key:
        return
    try:
        import requests

        requests.post(
            "https://api.smith.langchain.com/runs",
            headers={"x-api-key": api_key, "Content-Type": "application/json"},
            json={
                "name": "kiryana_multimodal_extraction",
                "run_type": "llm",
                "project_name": os.getenv("LANGSMITH_PROJECT", "kiryana-agent-dev"),
                **payload,
            },
            timeout=2,
        )
    except Exception:
        pass


def extract_order_input(
    input_type: str,
    text: Optional[str] = None,
    media_bytes: Optional[bytes] = None,
    media_mime_type: Optional[str] = None,
    catalog_hints: Optional[list[dict[str, Any]]] = None,
    conversation_context: Optional[str] = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Run Gemini multimodal extraction and return structured JSON + real token usage."""
    hint_lines = []
    if catalog_hints:
        for prod in catalog_hints:
            aliases = ", ".join(prod.get("aliases", []))
            hint_lines.append(
                f"- {prod['sku']}: {prod['name']} (unit: {prod['unit']}, aliases: [{aliases}])"
            )

    context_block = f"\nRecent conversation context:\n{conversation_context}\n" if conversation_context else ""
    catalog_block = (
        "\nStore catalog vocabulary (for spelling/alias recognition only):\n"
        + "\n".join(hint_lines)
        if hint_lines
        else ""
    )

    user_instruction = (
        f"Input type: {input_type}\n"
        f"{catalog_block}"
        f"{context_block}\n"
    )
    if text:
        user_instruction += f"Customer message text:\n\"\"\"{text}\"\"\"\n"
    else:
        user_instruction += (
            "Process the attached audio voice note or handwritten shopping list photo.\n"
        )

    full_prompt = f"{EXTRACTION_SYSTEM_PROMPT}\n{user_instruction}"

    extracted, token_usage = generate_structured_json(
        prompt=full_prompt,
        media_bytes=media_bytes,
        media_mime_type=media_mime_type,
        temperature=0.1,
    )

    # Guarantee required top-level keys exist cleanly
    extracted.setdefault("transcript_or_ocr_text", text or "")
    extracted.setdefault("detected_language", "mixed")
    extracted.setdefault("intent", "new_order")
    extracted.setdefault("is_order_related", extracted.get("intent") != "non_order_chat")
    extracted.setdefault("is_same_as_last_time", False)
    extracted.setdefault("payment_preference", "unspecified")
    extracted.setdefault("items", [])
    extracted.setdefault("edit_actions", [])
    extracted.setdefault("confirmation_reply", "none")
    extracted.setdefault("clarification_value", None)
    extracted.setdefault("complaint_or_question_summary", None)
    extracted["_model"] = MODEL

    _optional_langsmith_trace(
        {
            "inputs": {"input_type": input_type, "text": text or "[media]"},
            "outputs": extracted,
            "extra": {"token_usage": token_usage},
        }
    )
    return extracted, token_usage
