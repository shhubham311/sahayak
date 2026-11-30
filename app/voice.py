"""Natural speech output for the voice agent.

The browser's built-in speech synthesis is the reliable fallback.  When the
server can reach Edge's neural voices (free, no key) it uses those instead;
Gemini TTS is a second fallback when an API key is configured.  Audio is kept
in a small in-memory cache so repeated prompts such as "say that again" are
instant.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import wave
from collections import OrderedDict
from typing import Any

import httpx

from .config import Settings

logger = logging.getLogger(__name__)

LANGUAGE_NAMES = {
    "en": "Indian English",
    "hi": "Hindi",
    "mr": "Marathi",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
}

# Edge neural voices.  These are free, fast and much warmer than the default
# device voice.  Override with TTS_VOICE_<LANG> if a voice is unavailable.
EDGE_VOICES = {
    "en": "en-IN-NeerjaNeural",
    "hi": "hi-IN-SwaraNeural",
    "mr": "mr-IN-AarohiNeural",
    "bn": "bn-IN-TanishaaNeural",
    "ta": "ta-IN-PallaviNeural",
    "te": "te-IN-ShrutiNeural",
}


class SpeechError(RuntimeError):
    """Raised when no server-side voice can produce audio."""


class SpeechService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._edge: Any = None
        if settings.tts_enabled:
            try:
                import edge_tts  # type: ignore

                self._edge = edge_tts
            except ImportError:  # pragma: no cover - optional dependency
                logger.info("edge-tts is not installed; using Gemini or device voice")
        self._cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._lock = asyncio.Lock()
        self._inflight: dict[str, asyncio.Future[tuple[bytes, str]]] = {}

    @property
    def available(self) -> bool:
        if not self.settings.tts_enabled:
            return False
        return self._edge is not None or self.settings.gemini_configured

    @property
    def engine(self) -> str:
        if self._edge is not None:
            return "edge"
        if self.settings.gemini_configured:
            return "gemini"
        return "browser"

    def _prepare(self, text: str, lang: str, rate: float) -> tuple[str, str, float, str]:
        text = " ".join((text or "").split())
        if not text:
            raise SpeechError("empty_text")
        if len(text) > self.settings.tts_max_chars:
            text = text[: self.settings.tts_max_chars].rsplit(" ", 1)[0]
        lang = lang if lang in EDGE_VOICES else "en"
        rate = max(0.6, min(1.2, float(rate or 0.9)))
        key = hashlib.sha256(f"{lang}|{rate:.2f}|{text}".encode("utf-8")).hexdigest()
        return text, lang, rate, key

    async def synthesize(self, text: str, lang: str, rate: float = 0.9) -> tuple[bytes, str]:
        text, lang, rate, key = self._prepare(text, lang, rate)
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached

        audio: tuple[bytes, str] | None = None
        if self._edge is not None:
            try:
                audio = await asyncio.wait_for(
                    self._edge_synthesize(text, lang, rate),
                    timeout=self.settings.tts_timeout_seconds,
                )
            except Exception as exc:  # network, voice, timeout
                logger.warning("Edge TTS failed: %s", type(exc).__name__)
        if audio is None and self.settings.gemini_configured:
            try:
                audio = await asyncio.to_thread(
                    self._gemini_synthesize, text, lang, rate
                )
            except Exception as exc:
                logger.warning("Gemini TTS failed: %s", type(exc).__name__)
        if audio is None or not audio[0]:
            raise SpeechError("tts_unavailable")

        async with self._lock:
            self._cache[key] = audio
            while len(self._cache) > max(4, self.settings.tts_cache_entries):
                self._cache.popitem(last=False)
        return audio

    async def synthesize_stream(
        self, text: str, lang: str, rate: float = 0.9
    ) -> Any:
        """Yield MP3 chunks as they arrive so speech can start sooner.

        The buffered ``synthesize`` path stays unchanged for clients that do
        not support streaming.  Concurrent requests for the same utterance
        share one generation instead of opening two voice connections.
        """
        text, lang, rate, key = self._prepare(text, lang, rate)
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                yield cached[0]
                return
            inflight = self._inflight.get(key)
            producer = inflight is None
            if producer:
                inflight = asyncio.get_running_loop().create_future()
                self._inflight[key] = inflight

        if not producer:
            # Another request is already producing this clip.  Wait for it
            # rather than opening a second Edge connection.
            audio, _mime = await inflight
            if audio:
                yield audio
            return

        chunks: list[bytes] = []
        result: tuple[bytes, str] | None = None
        try:
            if self._edge is not None:
                try:
                    async with asyncio.timeout(self.settings.tts_timeout_seconds):
                        async for chunk in self._edge_chunks(text, lang, rate):
                            chunks.append(chunk)
                            yield chunk
                except Exception as exc:  # partial streams are not reusable
                    logger.warning("Edge TTS stream failed: %s", type(exc).__name__)
            if chunks:
                # Keep one audio format per stream.  A partial MP3 is better
                # than mixing it with a WAV produced by another provider.
                result = (b"".join(chunks), "audio/mpeg")
            else:
                result = await self.synthesize(text, lang, rate)
                yield result[0]
            async with self._lock:
                self._cache[key] = result
                while len(self._cache) > max(4, self.settings.tts_cache_entries):
                    self._cache.popitem(last=False)
            if not inflight.done():
                inflight.set_result(result)
        except Exception as exc:
            if not inflight.done():
                # Waiters need a value too; an exception with no waiter would
                # otherwise produce an unhandled-future warning.
                inflight.set_result((b"", "audio/mpeg"))
            raise
        finally:
            async with self._lock:
                self._inflight.pop(key, None)

    async def _edge_chunks(self, text: str, lang: str, rate: float) -> Any:
        voice = EDGE_VOICES.get(lang, EDGE_VOICES["en"])
        # Edge rate is a percentage relative to normal speed.
        percent = max(-35, min(35, round((rate - 1.0) * 100)))
        communicate = self._edge.Communicate(text, voice, rate=f"{percent:+d}%")
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                yield chunk["data"]

    async def _edge_synthesize(self, text: str, lang: str, rate: float) -> tuple[bytes, str]:
        chunks = [chunk async for chunk in self._edge_chunks(text, lang, rate)]
        if not chunks:
            raise SpeechError("tts_empty")
        return b"".join(chunks), "audio/mpeg"

    def _gemini_synthesize(self, text: str, lang: str, rate: float) -> tuple[bytes, str]:
        language = LANGUAGE_NAMES.get(lang, "Hindi")
        prompt = (
            f"Read this message aloud in {language} exactly as written. "
            "Speak slowly and warmly to a person with limited schooling. "
            "Do not add, translate, or omit any words.\n\n"
            f"{text}"
        )
        body: dict[str, Any] = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": self.settings.gemini_tts_voice
                        }
                    }
                },
            },
        }
        response = httpx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.gemini_tts_model}:generateContent",
            params={"key": self.settings.gemini_api_key},
            json=body,
            timeout=self.settings.tts_timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        try:
            part = payload["candidates"][0]["content"]["parts"][0]
            inline = part.get("inlineData") or part.get("inline_data") or {}
            raw = base64.b64decode(inline["data"])
            mime = str(inline.get("mimeType") or inline.get("mime_type") or "audio/wav")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise SpeechError("tts_invalid_response") from exc
        if not raw:
            raise SpeechError("tts_empty")
        if "wav" in mime.lower():
            return raw, "audio/wav"
        # Gemini commonly returns raw 16-bit little-endian PCM at 24 kHz.
        rate_hz = 24000
        for piece in mime.lower().replace(";", ",").split(","):
            piece = piece.strip()
            if piece.startswith("rate="):
                try:
                    rate_hz = int(piece.split("=", 1)[1])
                except ValueError:
                    pass
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate_hz)
            wav.writeframes(raw)
        return buffer.getvalue(), "audio/wav"
