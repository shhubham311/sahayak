"""Shared, offline fixtures for the Sahayak test suite."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable

import pytest

from app.agent import Agent
from app.config import Settings
from app.content import Content
from app.dialogue import DialogueEngine, TurnResult
from app.scan import ScanService
from app.sessions import Session, SessionStore
from app.updates import CatalogUpdates

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_FORM = ROOT / "web" / "sample-form.png"


@pytest.fixture
def settings() -> Settings:
    return Settings(gemini_api_key="")


@pytest.fixture
def content() -> Content:
    return Content()


@pytest.fixture
def store(settings: Settings) -> SessionStore:
    return SessionStore(settings)


@pytest.fixture
def updates(content: Content, settings: Settings) -> CatalogUpdates:
    return CatalogUpdates(content, settings)


@pytest.fixture
def engine(content: Content, store: SessionStore, updates: CatalogUpdates) -> DialogueEngine:
    return DialogueEngine(content, store, updates)


@pytest.fixture
def demo_session(engine: DialogueEngine, store: SessionStore) -> Session:
    result = engine.create(demo=True)
    session = store.get(result.session_id)
    assert session is not None
    return session


@pytest.fixture
def scanner(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> ScanService:
    service = ScanService(settings)
    # OCR is optional and environment-dependent; tests never run Tesseract.
    monkeypatch.setattr(service, "_ocr", lambda gray: (True, 3))
    return service


@pytest.fixture
def sample_form_bytes() -> bytes:
    return SAMPLE_FORM.read_bytes()


@pytest.fixture
def feed_payload(content: Content) -> dict[str, Any]:
    """A small but fully valid live-feed payload built from bundled content."""
    scheme = copy.deepcopy(content.scheme("pmjdy"))
    scheme["id"] = "feedtest"
    scheme["name"] = {lang: f"{name} (feed)" for lang, name in scheme["name"].items()}
    return {
        "version": "2026.12.01",
        "last_verified": "2026-12-01",
        "source": "Test feed",
        "source_url": "https://example.test/portal",
        "schemes": [scheme],
        "changelog": [
            {
                "date": "2026-12-01",
                "type": "new",
                "scheme_id": "feedtest",
                "detail": "Added by the test feed",
            }
        ],
    }


@pytest.fixture
def answer_field() -> Callable[[Content, str], str]:
    """Return a valid spoken answer for any authored form field."""

    def _answer(content: Content, key: str) -> str:
        field = content.field(key)
        kind = field["type"]
        if kind == "name":
            return "Sunita Devi"
        if kind in {"number", "decimal"}:
            low = field.get("min", 0)
            return str(max(2, int(low)))
        if kind == "choice":
            return next(iter(field["options"]))
        if kind == "yesno":
            return "nahi"
        if kind == "ifsc":
            return "SBIN0001234"
        if kind == "digits":
            if field.get("mask") == "phone":
                return "9876543210"
            return "123456789012"
        if key == "ration":
            return "MH1234567890"
        return "Kothrud Pune"

    return _answer


def fill_to_review(
    engine: DialogueEngine,
    session: Session,
    answer: Callable[[Content, str], str],
) -> list[TurnResult]:
    """Drive a FILL session to REVIEW, answering every remaining field."""
    turns: list[TurnResult] = []
    for _ in range(len(session.form_fields) + 2):
        if session.state == "REVIEW":
            break
        key = session.form_fields[session.field_index]
        turns.append(engine.handle(session, answer(engine.content, key)))
    assert session.state == "REVIEW", "form did not reach review"
    assert set(session.form_fields) == set(session.answers)
    return turns


@pytest.fixture
def api_client(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    content: Content,
    store: SessionStore,
    updates: CatalogUpdates,
    scanner: ScanService,
):
    """A TestClient wired to isolated, offline application dependencies."""
    from fastapi.testclient import TestClient

    import app.main as main

    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "content", content)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "updates", updates)
    monkeypatch.setattr(main, "scanner", scanner)
    engine = DialogueEngine(content, store, updates)
    monkeypatch.setattr(main, "engine", engine)
    # Tests must stay offline: a real agent would try Ollama or Gemini.
    monkeypatch.setattr(
        main,
        "agent",
        Agent(
            Settings(gemini_api_key="", agent_enabled=False),
            content,
            store,
            updates,
            engine,
        ),
    )

    class OfflineSpeech:
        available = False
        engine = "browser"

        async def synthesize(self, text, lang, rate=0.9):
            raise AssertionError("network TTS must not run in tests")

    class OfflineFormReader:
        configured = False

        def analyze(self, *args, **kwargs):
            raise AssertionError("vision must not run in tests")

    monkeypatch.setattr(main, "speech", OfflineSpeech())
    monkeypatch.setattr(main, "form_reader", OfflineFormReader())
    main.limiter._hits.clear()
    with TestClient(main.app) as client:
        yield client
    main.limiter._hits.clear()
