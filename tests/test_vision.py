"""Gemini Vision form-reader tests; all requests are mocked."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

import app.main as main
from app.vision import FormReader, FormReaderError


class FakeResponse:
    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}


def _analysis_payload() -> str:
    return json.dumps(
        {
            "title": "  GOVERNMENT FORM - SAMPLE  ",
            "form_type": "  rating  ",
            "service": "  Bank service  ",
            "language": "English",
            "summary": "This is an e-Shram form. Check it at the counter.",
            "fields": [
                {
                    "label": "1. Full name:",
                    "plain": "The applicant's name",
                    "expected": "Your full name",
                    "filled": False,
                    "required": True,
                },
                {
                    "label": "2. Aadhaar:",
                    "plain": "Aadhaar number",
                    "expected": "Your 12-digit Aadhaar number",
                    "filled": True,
                    "required": False,
                },
                {"label": "", "plain": "ignored", "filled": False, "required": False},
                {
                    "label": "3. " + "x" * 200,
                    "plain": "y" * 300,
                    "expected": "z" * 300,
                    "filled": "yes",
                    "required": "yes",
                },
            ],
            "notes": "No fee.",
        },
        ensure_ascii=False,
    )


def test_form_reader_returns_only_labels_and_filled_flags(settings, monkeypatch):
    service = FormReader(replace(settings, gemini_api_key="test-key"))
    request: dict = {}

    def fake_post(url, **kwargs):
        request.update(url=url, **kwargs)
        return FakeResponse(_analysis_payload())

    monkeypatch.setattr("app.vision.httpx.post", fake_post)
    result = service.analyze(b"image-bytes", "image/png", "hi")
    assert result["title"] == "GOVERNMENT FORM - SAMPLE"
    assert result["form_type"] == "rating"
    assert result["service"] == "Bank service"
    assert len(result["fields"]) == 3
    assert result["fields"][0] == {
        "label": "1. Full name:",
        "plain": "The applicant's name",
        "expected": "Your full name",
        "filled": False,
        "required": True,
    }
    assert len(result["fields"][2]["expected"]) <= 200
    assert result["fields"][1]["filled"] is True
    assert result["fields"][2]["filled"] is False  # non-boolean is not trusted
    assert len(result["fields"][2]["label"]) <= 160
    assert "1234" not in json.dumps(result)

    body = request["json"]
    assert body["contents"][0]["parts"][1]["inline_data"]["mime_type"] == "image/png"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    prompt = body["contents"][0]["parts"][0]["text"]
    assert "e-Shram" not in prompt
    assert "photograph is the only source" in prompt
    assert "what kind of answer belongs in that space" in prompt
    assert "Never transcribe Aadhaar" in prompt


def test_form_reader_requires_a_key(settings):
    service = FormReader(settings)
    assert service.configured is False
    with pytest.raises(FormReaderError):
        service.analyze(b"image", "image/png", "hi")


def test_form_reader_rejects_invalid_json(settings, monkeypatch):
    service = FormReader(replace(settings, gemini_api_key="test-key"))
    monkeypatch.setattr("app.vision.httpx.post", lambda *a, **k: FakeResponse("not json"))
    with pytest.raises(FormReaderError):
        service.analyze(b"image", "image/png", "hi")


def test_scan_route_uses_vision_analysis(api_client, sample_form_bytes: bytes, monkeypatch):
    class FakeReader:
        configured = True

        def analyze(self, image, mime, lang):
            assert image
            assert mime == "image/png"
            return {
                "title": "SAMPLE FORM",
                "form_type": "application",
                "service": "Bank service",
                "language": "English",
                "summary": "This form is for e-Shram.",
                "fields": [
                    {
                        "label": "Full name",
                        "plain": "Your name",
                        "expected": "Your full name",
                        "filled": False,
                        "required": True,
                    },
                    {
                        "label": "Age",
                        "plain": "Your age in years",
                        "expected": "Your age as a number",
                        "filled": True,
                        "required": False,
                    },
                ],
                "notes": "",
            }

    monkeypatch.setattr(main, "form_reader", FakeReader())
    session_id = api_client.post("/api/sessions", json={"demo": True}).json()["session_id"]
    api_client.post(f"/api/sessions/{session_id}/turn", json={"text": "apply"})

    response = api_client.post(
        f"/api/sessions/{session_id}/scan",
        files={"file": ("form.png", sample_form_bytes, "image/png")},
        data={"source": "sample"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["scan"]["form"]["fields"][0]["label"] == "Full name"
    assert payload["turn"]["state"] == "FILL"
    assert payload["turn"]["ui"]["form"]["ocr"]["fields"][0]["label"] == "Your name"
    assert payload["turn"]["ui"]["form"]["ocr"]["fields"][0]["expected"] == "Your full name"
    assert payload["turn"]["ui"]["form"]["read_only"] is True
    assert "I read your form" in payload["turn"]["say"]
    assert "Full name" in payload["turn"]["say"]
    assert payload["turn"]["ui"]["form"]["title"] == "SAMPLE FORM"
    assert payload["turn"]["ui"]["form"]["ocr"]["service"] == "Bank service"


def test_tts_route_returns_audio(api_client, monkeypatch):
    class FakeSpeech:
        available = True
        engine = "edge"

        async def synthesize(self, text, lang, rate=0.9):
            assert text == "नमस्ते"
            assert lang == "hi"
            return b"mp3-bytes", "audio/mpeg"

    monkeypatch.setattr(main, "speech", FakeSpeech())
    response = api_client.post(
        "/api/tts",
        json={"text": "नमस्ते", "lang": "hi", "rate": 0.85},
    )
    assert response.status_code == 200
    assert response.content == b"mp3-bytes"
    assert response.headers["content-type"].startswith("audio/mpeg")
    assert response.headers["Cache-Control"] == "no-store"


def test_tts_route_validates_and_reports_offline(api_client):
    empty = api_client.post("/api/tts", json={"text": "", "lang": "hi"})
    assert empty.status_code == 422
    unavailable = api_client.post("/api/tts", json={"text": "hello", "lang": "en"})
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"] == "tts_not_configured"
