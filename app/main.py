"""FastAPI entry point for Sahayak.

The API is deliberately small: create a session, exchange turns, optionally
check a form photo, read dated catalog information, and delete a session.
Nothing a user says is written to disk or sent to a third party by default.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import TOOLS, Agent, AgentLLMError
from .config import settings
from .content import DEFAULT_LANG, LANGS, Content
from .dialogue import DialogueEngine
from .gemini import GeminiError, GeminiService
from .scan import ScanService
from .sessions import SessionStore
from .updates import CatalogUpdates
from .vision import FormReader, FormReaderError
from .voice import SpeechError, SpeechService

logging.basicConfig(level=settings.log_level.upper())
logger = logging.getLogger("sahayak")

content = Content()
store = SessionStore(settings)
updates = CatalogUpdates(content, settings)
scanner = ScanService(settings)
engine = DialogueEngine(content, store, updates)
agent = Agent(settings, content, store, updates, engine)
gemini = GeminiService(settings)
speech = SpeechService(settings)
form_reader = FormReader(settings)
web_dir = settings.base_dir / "web"

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,80}$")


class RateLimiter:
    """Tiny in-memory sliding-window limiter for abuse protection."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check(self, key: str, limit: int, window: float = 60.0) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        async with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= window:
                hits.popleft()
            if len(hits) >= limit:
                raise HTTPException(
                    status_code=429,
                    detail="Bahut tez. Thoda intezaar karke dobara koshish karein / Please slow down.",
                )
            hits.append(now)


limiter = RateLimiter()


def _client_key(request: Request, scope: str) -> str:
    address = ""
    if settings.trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        address = forwarded.split(",", 1)[0].strip()
    if not address and request.client:
        address = request.client.host
    return f"{scope}:{address or 'unknown'}"


def _session_or_404(session_id: str):
    if not SESSION_ID_RE.fullmatch(session_id):
        raise HTTPException(status_code=400, detail="invalid_session_id")
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session_expired_or_deleted")
    return session


def _lang(value: str | None) -> str:
    candidate = (value or "").strip().lower()
    if candidate in LANGS:
        return candidate
    return DEFAULT_LANG


async def _catalog_loop() -> None:
    hours = int(content.catalog.get("refresh_hours", settings.catalog_refresh_hours) or 24)
    interval = max(1, hours) * 3600
    while True:
        await asyncio.to_thread(updates.refresh, False)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task: asyncio.Task[None] | None = None
    if settings.feed_configured:
        task = asyncio.create_task(_catalog_loop())
        logger.info("Catalog feed refresh enabled")
    yield
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="Sahayak",
    description="Voice-first government scheme assistant (offline-first prototype)",
    version=settings.version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        # Turn responses can contain masked personal data; never cache them.
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


class SessionCreate(BaseModel):
    lang: str = DEFAULT_LANG
    demo: bool = False


class TurnRequest(BaseModel):
    text: str = Field(default="", max_length=1000)
    input_type: str = Field(default="text", pattern="^(text|silence|stuck)$")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    action: dict[str, Any] | None = None


class GeminiReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    reply: str = Field(min_length=1, max_length=3000)
    prompt: str = Field(default="", max_length=1000)
    lang: str = Field(default=DEFAULT_LANG, pattern="^[a-z]{2}$")


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    lang: str = Field(default=DEFAULT_LANG, pattern="^[a-z]{2}$")
    rate: float = Field(default=0.9, ge=0.6, le=1.2)


# ------------------------------------------------------------------- health
@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "app": settings.app_name,
        "version": settings.version,
        "schemes": len(content.schemes),
        "sessions": store.count(),
        "catalog": updates.status(DEFAULT_LANG),
        "ocr": bool(scanner._tesseract),
        "natural_voice": speech.available,
        "form_vision": form_reader.configured,
        "agent": {
            "configured": agent.configured,
            "provider": agent.provider_name,
            "model": agent.model,
        },
        "feed_configured": settings.feed_configured,
    }


@app.get("/api/capabilities")
async def capabilities() -> dict[str, Any]:
    def status(configured: bool) -> dict[str, Any]:
        return {
            "configured": configured,
            "status": "ok" if configured else "key_not_set",
        }

    return {
        "version": settings.version,
        "browser_speech": True,
        "llm": status(settings.llm_configured),
        "gemini": status(settings.gemini_configured),
        "natural_voice": {
            "configured": speech.available,
            "engine": speech.engine,
            "status": "ok" if speech.available else "not_configured",
        },
        "form_vision": {
            "configured": form_reader.configured,
            "model": settings.gemini_vision_model if form_reader.configured else "",
            "status": "ok" if form_reader.configured else "key_not_set",
        },
        "agent": {
            "configured": agent.configured,
            "provider": agent.provider_name,
            "model": agent.model,
            "tools": len(TOOLS) if agent.configured else 0,
            "status": "ok" if agent.configured else "not_configured",
        },
        "sarvam_stt": status(settings.stt_configured),
        "sarvam_tts": status(settings.tts_configured),
        "ocr": {
            "enabled": settings.ocr_enabled,
            "engine": "tesseract" if scanner._tesseract else "not_installed",
            "languages": scanner._languages,
            "status": "ok" if scanner._tesseract else "not_installed",
        },
        "catalog_feed": {
            "configured": settings.feed_configured,
            "status": "ok" if settings.feed_configured else "not_configured",
        },
        "logs_utterances": settings.log_utterances,
    }


@app.get("/api/bootstrap")
async def bootstrap(lang: str = DEFAULT_LANG) -> dict[str, Any]:
    selected = _lang(lang)
    return {
        **content.bootstrap(selected),
        "updates_status": updates.status(selected),
        "capabilities": await capabilities(),
    }


@app.get("/api/offline")
async def offline_payload() -> dict[str, Any]:
    return content.offline_payload()


@app.get("/api/catalog")
async def catalog(lang: str = DEFAULT_LANG) -> dict[str, Any]:
    return updates.latest(_lang(lang), refresh=False)


@app.post("/api/catalog/refresh")
async def refresh_catalog(request: Request, lang: str = DEFAULT_LANG) -> dict[str, Any]:
    await limiter.check(_client_key(request, "catalog"), 10)
    return updates.latest(_lang(lang), refresh=True)


# ------------------------------------------------------------------ sessions
@app.post("/api/sessions", status_code=201)
async def create_session(request: Request, payload: SessionCreate) -> dict[str, Any]:
    await limiter.check(_client_key(request, "session"), settings.session_limit_per_minute)
    result = engine.create(_lang(payload.lang), demo=payload.demo).as_dict()
    session_id = result.get("session_id")
    if not session_id:
        raise HTTPException(status_code=500, detail="session_create_failed")
    return {"session_id": session_id, "turn": result}


@app.post("/api/sessions/{session_id}/turn")
async def turn(session_id: str, request: Request, payload: TurnRequest) -> dict[str, Any]:
    await limiter.check(_client_key(request, "turn"), settings.turn_limit_per_minute)
    session = _session_or_404(session_id)
    text = payload.text.strip()
    # UI actions, silence and empty turns stay on the deterministic path.  Real
    # language goes to the agent; if the model is unreachable, the authored
    # dialogue is still a complete fallback.
    if payload.action or not text or not agent.configured:
        result = engine.handle(
            session,
            text,
            input_type=payload.input_type,
            confidence=payload.confidence,
            action=payload.action,
        )
    else:
        try:
            result = await agent.respond(session, text)
        except AgentLLMError as exc:
            logger.info("Agent unavailable; using scripted fallback: %s", exc)
            result = engine.handle(
                session,
                text,
                input_type=payload.input_type,
                confidence=payload.confidence,
            )
        except Exception:
            logger.exception("Agent turn failed; using scripted fallback")
            result = engine.handle(
                session,
                text,
                input_type=payload.input_type,
                confidence=payload.confidence,
            )
    return result.as_dict()


@app.post("/api/sessions/{session_id}/keepalive")
async def keepalive(session_id: str, request: Request) -> dict[str, Any]:
    """Keep an open app's conversation alive without adding a conversation turn."""
    _session_or_404(session_id)
    return {"ok": True}


@app.post("/api/voice/transcribe")
async def transcribe_voice(
    request: Request,
    file: UploadFile = File(...),
    lang: str = Form(DEFAULT_LANG),
) -> dict[str, str]:
    await limiter.check(_client_key(request, "voice"), settings.turn_limit_per_minute)
    if not settings.gemini_configured:
        raise HTTPException(status_code=503, detail="gemini_not_configured")
    mime_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if mime_type not in {
        "audio/webm",
        "audio/mp4",
        "audio/ogg",
        "audio/wav",
        "audio/mpeg",
        "audio/x-m4a",
    }:
        raise HTTPException(status_code=415, detail="unsupported_audio_type")
    audio = await file.read(settings.max_upload_bytes + 1)
    if not audio:
        raise HTTPException(status_code=422, detail="empty_audio")
    if len(audio) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="audio_too_large")
    try:
        transcript = await asyncio.to_thread(gemini.transcribe, audio, mime_type, _lang(lang))
    except GeminiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"text": transcript}


@app.post("/api/gemini/reply")
async def gemini_reply(request: Request, payload: GeminiReplyRequest) -> dict[str, str]:
    await limiter.check(_client_key(request, "gemini"), settings.turn_limit_per_minute)
    if not settings.gemini_configured:
        raise HTTPException(status_code=503, detail="gemini_not_configured")
    try:
        return await asyncio.to_thread(
            gemini.simplify_reply,
            payload.text,
            payload.reply,
            payload.prompt,
            _lang(payload.lang),
        )
    except GeminiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/tts")
async def text_to_speech(request: Request, payload: TTSRequest) -> Response:
    """Return a natural voice clip; the browser voice is the fallback."""
    await limiter.check(_client_key(request, "tts"), settings.tts_limit_per_minute)
    if not speech.available:
        raise HTTPException(status_code=503, detail="tts_not_configured")
    try:
        audio, mime_type = await speech.synthesize(
            payload.text, _lang(payload.lang), payload.rate
        )
    except SpeechError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        content=audio,
        media_type=mime_type,
        headers={"Cache-Control": "no-store", "Content-Length": str(len(audio))},
    )


@app.post("/api/tts/stream")
async def text_to_speech_stream(request: Request, payload: TTSRequest) -> StreamingResponse:
    """Stream MP3 chunks so the device can start speaking before audio is complete.

    The buffered ``/api/tts`` route remains for browsers without Media Source
    support; both routes share the same in-memory cache.
    """
    await limiter.check(_client_key(request, "tts"), settings.tts_limit_per_minute)
    if not speech.available:
        raise HTTPException(status_code=503, detail="tts_not_configured")

    async def generate() -> Any:
        try:
            async for chunk in speech.synthesize_stream(
                payload.text, _lang(payload.lang), payload.rate
            ):
                yield chunk
        except Exception:
            # Headers are already sent; the browser falls back to its own voice
            # if the stream ends without playable audio.
            logger.warning("TTS stream stopped before completion")

    return StreamingResponse(
        generate(),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@app.post("/api/sessions/{session_id}/scan")
async def scan_upload(
    session_id: str,
    request: Request,
    file: UploadFile = File(...),
    source: str = Form("camera"),
) -> dict[str, Any]:
    await limiter.check(_client_key(request, "scan"), settings.scan_limit_per_minute)
    session = _session_or_404(session_id)
    data = await file.read(settings.max_upload_bytes + 1)
    verdict = scanner.check(data, source=source if source in {"camera", "gallery", "sample"} else "camera")
    if verdict.ok and form_reader.configured:
        scheme_name = ""
        expected: list[str] = []
        if session.selected_scheme:
            scheme = content.scheme(session.selected_scheme)
            scheme_name = content.loc(scheme["name"], session.lang)
            form = content.form(scheme["form_id"])
            expected = [
                content.loc(content.field(key)["label"], session.lang)
                for key in form["fields"][:12]
            ]
        mime_type = (file.content_type or "image/jpeg").split(";", 1)[0].strip().lower()
        if not mime_type.startswith("image/"):
            mime_type = "image/jpeg"
        try:
            verdict.form = await asyncio.to_thread(
                form_reader.analyze,
                data,
                mime_type,
                session.lang,
                scheme_name,
                expected,
            )
        except FormReaderError as exc:
            logger.info("Form vision unavailable: %s", exc)

    result = None
    if agent.configured and verdict.form and verdict.form.get("fields"):
        try:
            result = await agent.respond_to_scan(session, verdict.form)
        except AgentLLMError as exc:
            logger.info("Agent scan reply unavailable: %s", exc)
        except Exception:
            logger.exception("Agent scan reply failed")
    if result is None:
        # The deterministic path needs a scheme; infer one from the printed
        # labels so a photo works even without the agent.
        if (
            verdict.ok
            and verdict.form
            and verdict.form.get("fields")
            and not session.selected_scheme
        ):
            guessed = agent.guess_scheme(verdict.form)
            if guessed:
                engine.build_checklist(session, guessed)
        result = engine.scan_result(session, verdict)
    return {"turn": result.as_dict(), "scan": verdict.as_dict()}


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str, request: Request) -> dict[str, Any]:
    await limiter.check(_client_key(request, "session"), settings.session_limit_per_minute)
    if not SESSION_ID_RE.fullmatch(session_id):
        raise HTTPException(status_code=400, detail="invalid_session_id")
    removed = store.delete(session_id)
    return {"ok": True, "deleted": removed}


# --------------------------------------------------------------------- PWA
@app.get("/")
async def index() -> FileResponse:
    return FileResponse(web_dir / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
async def manifest() -> FileResponse:
    return FileResponse(
        web_dir / "manifest.webmanifest",
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/sw.js")
async def service_worker() -> FileResponse:
    return FileResponse(
        web_dir / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


app.mount("/static", StaticFiles(directory=web_dir), name="static")


if __name__ == "__main__":
    import uvicorn

    ssl_certfile = ssl_keyfile = None
    if settings.https_enabled:
        cert = (
            Path(settings.tls_cert_file)
            if settings.tls_cert_file
            else settings.base_dir / "certs" / "localhost-cert.pem"
        )
        key = (
            Path(settings.tls_key_file)
            if settings.tls_key_file
            else settings.base_dir / "certs" / "localhost-key.pem"
        )
        if not cert.exists() or not key.exists():
            from tools.make_cert import generate

            cert, key = generate()
        ssl_certfile, ssl_keyfile = str(cert), str(key)
        logging.getLogger("uvicorn").info(
            "HTTPS enabled — open https://localhost:3000 (accept the local certificate)"
        )

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=3000,
        workers=1,
        log_level=settings.log_level.lower(),
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
    )
