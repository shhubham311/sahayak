"""Natural voice service tests; no network calls are made."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from app.config import Settings
from app.voice import SpeechError, SpeechService


class FakeCommunicate:
    calls: list[dict] = []

    def __init__(self, text: str, voice: str, rate: str):
        self.text = text
        self.voice = voice
        self.rate = rate
        FakeCommunicate.calls.append({"text": text, "voice": voice, "rate": rate})

    async def stream(self):
        yield {"type": "audio", "data": b"first-"}
        yield {"type": "WordBoundary", "offset": 0}
        yield {"type": "audio", "data": b"second"}


class FakeEdge:
    Communicate = FakeCommunicate


class BrokenEdge:
    class Communicate:
        def __init__(self, *args, **kwargs):
            pass

        async def stream(self):
            raise OSError("offline")
            yield  # pragma: no cover


def _run(coro):
    return asyncio.run(coro)


def test_edge_voice_is_used_cached_and_rate_is_clamped(settings):
    FakeCommunicate.calls.clear()
    service = SpeechService(replace(settings, tts_enabled=True, gemini_api_key=""))
    service._edge = FakeEdge()

    audio, mime = _run(service.synthesize("नमस्ते, मैं सहायक हूँ।", "hi", 0.85))
    assert audio == b"first-second"
    assert mime == "audio/mpeg"
    assert FakeCommunicate.calls[0]["voice"] == "hi-IN-SwaraNeural"
    assert FakeCommunicate.calls[0]["rate"] == "-15%"

    again, _ = _run(service.synthesize("नमस्ते, मैं सहायक हूँ।", "hi", 0.85))
    assert again == audio
    assert len(FakeCommunicate.calls) == 1, "repeated prompt should come from cache"


def test_streaming_yields_audio_chunks_then_uses_cache(settings):
    FakeCommunicate.calls.clear()
    service = SpeechService(replace(settings, tts_enabled=True, gemini_api_key=""))
    service._edge = FakeEdge()

    async def collect():
        return [chunk async for chunk in service.synthesize_stream(" hello ", "en", 0.9)]

    assert _run(collect()) == [b"first-", b"second"]
    assert _run(collect()) == [b"first-second"]
    assert len(FakeCommunicate.calls) == 1


def test_streaming_falls_back_to_buffered_synthesis(settings, monkeypatch):
    service = SpeechService(replace(settings, tts_enabled=True, gemini_api_key="test-key"))
    service._edge = BrokenEdge()
    monkeypatch.setattr(
        service,
        "_gemini_synthesize",
        lambda text, lang, rate: (b"wav-bytes", "audio/wav"),
    )

    async def collect():
        return [chunk async for chunk in service.synthesize_stream("hello", "en", 0.9)]

    assert _run(collect()) == [b"wav-bytes"]
    assert list(service._cache.values())[0][1] == "audio/wav"


def test_edge_failure_falls_back_to_gemini(settings, monkeypatch):
    service = SpeechService(replace(settings, tts_enabled=True, gemini_api_key="test-key"))
    service._edge = BrokenEdge()
    monkeypatch.setattr(
        service,
        "_gemini_synthesize",
        lambda text, lang, rate: (b"wav-bytes", "audio/wav"),
    )
    audio, mime = _run(service.synthesize("hello", "en", 0.9))
    assert audio == b"wav-bytes"
    assert mime == "audio/wav"


def test_no_engine_reports_unavailable(settings):
    service = SpeechService(replace(settings, tts_enabled=False, gemini_api_key=""))
    assert service.available is False
    assert service.engine == "browser"
    with pytest.raises(SpeechError):
        _run(service.synthesize("hello", "en", 0.9))


def test_empty_text_is_rejected(settings):
    service = SpeechService(replace(settings, tts_enabled=True))
    service._edge = FakeEdge()
    with pytest.raises(SpeechError):
        _run(service.synthesize("   ", "hi", 0.9))


def test_long_text_is_bounded_before_synthesis(settings):
    FakeCommunicate.calls.clear()
    service = SpeechService(replace(settings, tts_enabled=True, tts_max_chars=20))
    service._edge = FakeEdge()
    _run(service.synthesize("one two three four five six seven", "en", 0.9))
    assert len(FakeCommunicate.calls[0]["text"]) <= 20
