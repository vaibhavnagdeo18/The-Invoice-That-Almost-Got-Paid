import base64
import json
import os
from typing import Any

import httpx

DEFAULT_MODEL = "gemini-2.5-flash"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

EXTRACTION_PROMPT = """You are an invoice document reader for a city council accounts team.
Read the attached invoice (PDF or image) and extract the fields into the JSON schema.

Rules:
1. Only read what is visibly on the document. Never guess, invent, or calculate missing numbers.
2. Use null for any missing or unreadable field.
3. Dates must be formatted as YYYY-MM-DD. If a numeric date is ambiguous (for example 03/04/2025 where DD/MM vs MM/DD cannot be determined from the document), return null and mention the ambiguous date in notes.
4. Copy the subtotal, tax, and total exactly as printed, even if the math on the page looks wrong.
5. Give a confidence score between 0.0 and 1.0 for each key field. If a field is clearly not present on the invoice (like due_date on a receipt), set its value to null and confidence to 1.0. If a field is blurry, cropped, or hard to read, lower its confidence below 0.85.
6. Use the notes field to flag anything unusual: illegible text, handwritten annotations, cropped edges, watermarks, or if the document appears to be a credit note / refund rather than an invoice. Leave notes as null if there are no issues."""

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "vendor": {"type": "STRING", "nullable": True},
        "invoice_number": {"type": "STRING", "nullable": True},
        "invoice_date": {"type": "STRING", "nullable": True},
        "due_date": {"type": "STRING", "nullable": True},
        "currency": {"type": "STRING", "nullable": True},
        "line_items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "description": {"type": "STRING", "nullable": True},
                    "qty": {"type": "NUMBER", "nullable": True},
                    "unit_price": {"type": "NUMBER", "nullable": True},
                    "amount": {"type": "NUMBER", "nullable": True},
                },
                "required": ["description", "qty", "unit_price", "amount"],
            },
        },
        "subtotal": {"type": "NUMBER", "nullable": True},
        "tax": {"type": "NUMBER", "nullable": True},
        "total": {"type": "NUMBER", "nullable": True},
        "confidence": {
            "type": "OBJECT",
            "properties": {
                "vendor": {"type": "NUMBER"},
                "invoice_number": {"type": "NUMBER"},
                "invoice_date": {"type": "NUMBER"},
                "due_date": {"type": "NUMBER"},
                "currency": {"type": "NUMBER"},
                "line_items": {"type": "NUMBER"},
                "subtotal": {"type": "NUMBER"},
                "tax": {"type": "NUMBER"},
                "total": {"type": "NUMBER"},
            },
            "required": [
                "vendor",
                "invoice_number",
                "invoice_date",
                "due_date",
                "currency",
                "line_items",
                "subtotal",
                "tax",
                "total",
            ],
        },
        "notes": {"type": "STRING", "nullable": True},
    },
    "required": [
        "vendor",
        "invoice_number",
        "invoice_date",
        "due_date",
        "currency",
        "line_items",
        "subtotal",
        "tax",
        "total",
        "confidence",
        "notes",
    ],
}


class GeminiError(Exception):
    """Raised when the Gemini API cannot process the document."""


async def extract_invoice(file_bytes: bytes, mime_type: str) -> dict[str, Any]:
    """Send an invoice file to Gemini and return structured JSON extraction."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiError(
            "GEMINI_API_KEY is not configured on the server. Set it in your environment or .env file and restart."
        )

    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    url = f"{GEMINI_API_BASE}/{model}:generateContent"

    encoded = base64.b64encode(file_bytes).decode("ascii")
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": EXTRACTION_PROMPT},
                    {"inline_data": {"mime_type": mime_type, "data": encoded}},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                url,
                params={"key": api_key},
                json=payload,
            )
    except httpx.TimeoutException as exc:
        raise GeminiError(
            "The AI reader timed out. Please try again in a few seconds."
        ) from exc
    except httpx.RequestError as exc:
        raise GeminiError(
            f"Could not reach the Gemini API ({exc.__class__.__name__}). Check your internet connection and try again."
        ) from exc

    if response.status_code != 200:
        detail = response.text[:300]
        raise GeminiError(
            f"Gemini API returned HTTP {response.status_code}. Check GEMINI_API_KEY and GEMINI_MODEL. Detail: {detail}"
        )

    try:
        body = response.json()
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise GeminiError(
            "The AI reader returned an unexpected response format. Please retry the upload."
        ) from exc
