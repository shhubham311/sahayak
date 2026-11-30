"""Optional Gemini integration tests; all requests are mocked."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import replace
from pathlib import Path

import httpx

from app.config import _load_dotenv
from app.gemini import GeminiError, GeminiService


class FakeResponse:
    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"candidates": [{"content": {"parts": [{"text": self.text}]}}]}


def test_transcribe_sends_audio_to_gemini_without_persisting_it(settings, monkeypatch):
    service = GeminiService(replace(
        settings,
        gemini_api_key="test-key",
        gemini_model="gemini-3.5-flash-lite",
    ))
    request: dict = {}

    def fake_post(url, **kwargs):
        request.update(url=url, **kwargs)
        return FakeResponse("नमस्ते")

    monkeypatch.setattr("app.gemini.httpx.post", fake_post)
    assert service.transcribe(b"sample audio", "audio/webm", "hi") == "नमस्ते"
    assert request["url"].endswith("/models/gemini-3.5-flash-lite:generateContent")
    assert "temperature" not in request["json"]["generationConfig"]
    inline_data = request["json"]["contents"][0]["parts"][1]["inline_data"]
    assert inline_data["mime_type"] == "audio/webm"
    assert base64.b64decode(inline_data["data"]) == b"sample audio"
    assert request["params"] == {"key": "test-key"}


def test_silent_audio_is_an_empty_transcript_not_a_service_error(settings, monkeypatch):
    service = GeminiService(replace(settings, gemini_api_key="test-key"))

    class EmptyAudioResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            # Gemini returns a valid candidate with an empty content object
            # when the clip contains no intelligible speech.
            return {"candidates": [{"content": {}, "finishReason": "STOP"}]}

    monkeypatch.setattr("app.gemini.httpx.post", lambda *args, **kwargs: EmptyAudioResponse())
    assert service.transcribe(b"silent audio", "audio/webm", "en") == ""


def test_invalid_structured_reply_is_still_reported(settings, monkeypatch):
    service = GeminiService(replace(settings, gemini_api_key="test-key"))

    class EmptyReplyResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"candidates": [{"content": {}, "finishReason": "STOP"}]}

    monkeypatch.setattr("app.gemini.httpx.post", lambda *args, **kwargs: EmptyReplyResponse())
    try:
        service.simplify_reply("hello", "reply", "", "en")
    except GeminiError as error:
        assert str(error) == "gemini_invalid_response"
    else:
        raise AssertionError("an unusable structured reply must still be an error")


def test_simplify_reply_returns_only_validated_text_fields(settings, monkeypatch):
    service = GeminiService(replace(
        settings,
        gemini_api_key="test-key",
        gemini_model="gemini-3.5-flash-lite",
    ))
    result = {"say": "You may qualify. Should I explain more?", "speech": "You may qualify. Should I explain more?"}
    request: dict = {}

    def fake_post(url, **kwargs):
        request.update(url=url, **kwargs)
        return FakeResponse(json.dumps(result))

    monkeypatch.setattr(
        "app.gemini.httpx.post",
        fake_post,
    )
    assert service.simplify_reply("Tell me more", "You may qualify.", "Should I explain more?", "en") == result
    body = request["json"]
    assert body["systemInstruction"]["parts"][0]["text"]
    assert json.loads(body["contents"][0]["parts"][0]["text"])["user_message"] == "Tell me more"
    assert body["generationConfig"]["responseSchema"]["required"] == ["say", "speech"]
    assert request["timeout"] == settings.gemini_reply_timeout_seconds


def test_slow_gemini_request_is_reported_as_timeout(settings, monkeypatch):
    service = GeminiService(replace(settings, gemini_api_key="test-key"))

    def fake_post(*args, **kwargs):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr("app.gemini.httpx.post", fake_post)
    try:
        service.simplify_reply("help", "reply", "", "en")
    except GeminiError as error:
        assert str(error) == "gemini_timeout"
    else:
        raise AssertionError("slow Gemini response must be reported as a timeout")


def test_gemini_service_requires_server_key(settings):
    service = GeminiService(settings)
    try:
        service.transcribe(b"sample", "audio/webm", "en")
    except RuntimeError as error:
        assert str(error) == "gemini_not_configured"
    else:
        raise AssertionError("Gemini must not be called without a configured key")


def test_dotenv_loads_optional_settings_without_overriding_environment(tmp_path: Path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY='local-key'\n"
        "GEMINI_MODEL=gemini-test # model comment\n"
        "export GEMINI_TIMEOUT_SECONDS=9\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("GEMINI_MODEL", "environment-model")
    _load_dotenv(env_file)
    assert os.environ["GEMINI_API_KEY"] == "local-key"
    assert os.environ["GEMINI_MODEL"] == "environment-model"
    assert os.environ["GEMINI_TIMEOUT_SECONDS"] == "9"
