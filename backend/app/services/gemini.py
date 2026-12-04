
import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

if not API_KEY:
    raise ValueError("GEMINI_API_KEY is missing from .env")

client = genai.Client(api_key=API_KEY)


def generate_ai_response(message: str) -> str:
    response = client.models.generate_content(
        model=MODEL,
        contents=message
    )

    if not response.text:
        raise ValueError("Gemini returned an empty response")

    return response.text
