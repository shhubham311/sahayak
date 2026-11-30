"""Read a photographed government form with Gemini Vision.

The model is only allowed to describe visible lines and say whether a field is
filled.  It never returns the written values (Aadhaar, account numbers, phone
numbers) to the app.  The result is used to explain the form line by line while
the user writes the answers on the paper themselves.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

import httpx

from .config import Settings
from .voice import LANGUAGE_NAMES

logger = logging.getLogger(__name__)


class FormReaderError(RuntimeError):
    """Raised when the photo cannot be turned into a usable form summary."""


def _clean(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit].strip()


class FormReader:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def configured(self) -> bool:
        return bool(self.settings.gemini_api_key) and self.settings.vision_enabled

    def analyze(
        self,
        image: bytes,
        mime_type: str,
        lang: str,
    ) -> dict[str, Any]:
        if not self.configured:
            raise FormReaderError("vision_not_configured")
        if not image:
            raise FormReaderError("empty_image")

        language = LANGUAGE_NAMES.get(lang, "Hindi")
        prompt = (
            "You read photos of printed Indian forms for a voice assistant. "
            "The user has limited schooling and will write the form by hand. "
            "Read only what is visible; never guess. Do not map the photo to a "
            "known government scheme, and do not use any conversation context. "
            "The photograph is the only source.\n\n"
            "Return JSON only, matching the schema.\n"
            "- title: copy the printed form title exactly, or an empty string if no title is visible.\n"
            "- form_type: the printed kind of form, such as application, registration or rating. "
            "Empty if not printed.\n"
            "- service: the printed department, service or scheme name. Empty if not printed.\n"
            "- language: the main printed language.\n"
            f"- summary: one short sentence in {language} saying what this form is for. "
            "Use only visible words. If unsure, say the user should check at the counter.\n"
            "- fields: up to 15 printed blanks, questions or instruction lines in reading order. "
            "Include already-filled lines so they can be explained too. For each item:\n"
            "  - label: the printed label exactly as seen.\n"
            f"  - plain: a very simple meaning in {language}, at most 12 words, of what that "
            "line is asking. Do not add facts that are not on the form.\n"
            f"  - expected: what kind of answer belongs in that space, in {language}, at most "
            "12 words. Describe the kind of answer only. Never invent a person's name, "
            "number or address. If unclear, say to write what the form asks for.\n"
            "  - filled: true only if an answer is visibly written in the answer space.\n"
            "  - required: true only if the form marks the field as required.\n"
            "- notes: any visible fee, warning, or counter instruction; otherwise empty.\n\n"
            "Never transcribe Aadhaar, bank account, phone numbers, or any written answer. "
            "Only report whether a field is filled. If the image is not a form or is "
            "unreadable, return an empty fields list and say so in summary."
        )
        body: dict[str, Any] = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {
                            "inline_data": {
                                "mime_type": mime_type or "image/jpeg",
                                "data": base64.b64encode(image).decode("ascii"),
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 1800,
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "title": {"type": "STRING"},
                        "form_type": {"type": "STRING"},
                        "service": {"type": "STRING"},
                        "language": {"type": "STRING"},
                        "summary": {"type": "STRING"},
                        "fields": {
                            "type": "ARRAY",
                            "items": {
                                "type": "OBJECT",
                                "properties": {
                                    "label": {"type": "STRING"},
                                    "plain": {"type": "STRING"},
                                    "expected": {"type": "STRING"},
                                    "filled": {"type": "BOOLEAN"},
                                    "required": {"type": "BOOLEAN"},
                                },
                                "required": [
                                    "label", "plain", "expected", "filled", "required"
                                ],
                                "propertyOrdering": [
                                    "label",
                                    "plain",
                                    "expected",
                                    "filled",
                                    "required",
                                ],
                            },
                        },
                        "notes": {"type": "STRING"},
                    },
                    "required": [
                        "title", "form_type", "service", "language", "summary", "fields", "notes"
                    ],
                    "propertyOrdering": [
                        "title",
                        "form_type",
                        "service",
                        "language",
                        "summary",
                        "fields",
                        "notes",
                    ],
                },
            },
        }
        try:
            response = httpx.post(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{self.settings.gemini_vision_model}:generateContent",
                params={"key": self.settings.gemini_api_key},
                json=body,
                timeout=self.settings.gemini_vision_timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as exc:
            raise FormReaderError("vision_timeout") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise FormReaderError("vision_request_failed") from exc

        try:
            parts = payload["candidates"][0]["content"]["parts"]
            text = "".join(
                part.get("text", "")
                for part in parts
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
        except (KeyError, IndexError, TypeError) as exc:
            raise FormReaderError("vision_invalid_response") from exc
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise FormReaderError("vision_invalid_json") from exc
        if not isinstance(data, dict):
            raise FormReaderError("vision_invalid_json")
        return self._validate(data)

    @staticmethod
    def _validate(data: dict[str, Any]) -> dict[str, Any]:
        fields: list[dict[str, Any]] = []
        raw_fields = data.get("fields")
        if isinstance(raw_fields, list):
            for item in raw_fields[:20]:
                if not isinstance(item, dict):
                    continue
                label = _clean(item.get("label"), 160)
                if not label:
                    continue
                plain = _clean(item.get("plain"), 200) or label
                expected = _clean(item.get("expected"), 200)
                fields.append(
                    {
                        "label": label,
                        "plain": plain,
                        "expected": expected,
                        "filled": item.get("filled") is True,
                        "required": item.get("required") is True,
                    }
                )
        return {
            "title": _clean(data.get("title"), 160),
            "form_type": _clean(data.get("form_type"), 80),
            "service": _clean(data.get("service"), 120),
            "language": _clean(data.get("language"), 40),
            "summary": _clean(data.get("summary"), 300),
            "fields": fields[:15],
            "notes": _clean(data.get("notes"), 300),
        }
