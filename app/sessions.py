"""In-memory session store.

Sessions are intentionally ephemeral: a TTL, an LRU cap, and no disk writes.
Aadhaar and bank numbers live only in the in-memory ``answers`` map until the
session is deleted or expires.  Nothing here is ever logged.
"""

from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from .config import Settings


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Session:
    id: str
    lang: str = "en"
    state: str = "GREET"
    demo: bool = False
    profile: dict[str, Any] = field(default_factory=dict)
    profile_index: int = 0
    profile_failures: int = 0
    matches: list[dict[str, Any]] = field(default_factory=list)
    explain_index: int = 0
    selected_scheme: str | None = None
    checklist: dict[str, Any] | None = None
    form_id: str | None = None
    form_title: str = ""
    form_fields: list[str] = field(default_factory=list)
    photo_fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    field_index: int = 0
    answers: dict[str, str] = field(default_factory=dict)
    field_failures: int = 0
    scan_attempts: int = 0
    scan_checked: bool = False
    scan_used_ocr: bool = False
    scan_source: str | None = None
    form_analysis: dict[str, Any] | None = None
    spell_mode: bool = False
    last_say: str = ""
    last_prompt: str = ""
    last_input_mode: str = "text"
    speech_rate: float = 0.85
    silence_count: int = 0
    failure_count: int = 0
    turn_count: int = 0
    ended: bool = False
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)
    history: list[dict[str, str]] = field(default_factory=list)
    chat_history: list[dict[str, str]] = field(default_factory=list)

    def touch(self) -> None:
        self.updated_at = _now()

    def transition(self, state: str) -> None:
        if state != self.state:
            self.history.append({"state": state, "at": self.updated_at.isoformat()})
            if len(self.history) > 30:
                self.history = self.history[-30:]
        self.state = state

    def reset_flow(self, *, keep_demo: bool = False) -> None:
        """Clear personal data but keep the language choice."""
        self.state = "GREET"
        self.profile = {}
        self.profile_index = 0
        self.profile_failures = 0
        self.matches = []
        self.explain_index = 0
        self.selected_scheme = None
        self.checklist = None
        self.form_id = None
        self.form_title = ""
        self.form_fields = []
        self.photo_fields = {}
        self.field_index = 0
        self.answers = {}
        self.field_failures = 0
        self.scan_attempts = 0
        self.scan_checked = False
        self.scan_used_ocr = False
        self.scan_source = None
        self.form_analysis = None
        self.spell_mode = False
        self.last_say = ""
        self.last_prompt = ""
        self.last_input_mode = "text"
        self.silence_count = 0
        self.failure_count = 0
        self.ended = False
        self.chat_history = []
        self.demo = keep_demo and self.demo
        self.touch()


class SessionStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._sessions: dict[str, Session] = {}
        self._lock = threading.RLock()

    def create(self, lang: str = "en", *, demo: bool = False) -> Session:
        with self._lock:
            self._cleanup_locked()
            if len(self._sessions) >= self.settings.max_sessions:
                oldest = min(self._sessions.values(), key=lambda item: item.updated_at)
                self._sessions.pop(oldest.id, None)
            session = Session(id="ses_" + secrets.token_urlsafe(18), lang=lang, demo=demo)
            self._sessions[session.id] = session
            return session

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if _now() - session.updated_at > timedelta(seconds=self.settings.session_ttl_seconds):
                self._sessions.pop(session_id, None)
                return None
            session.touch()
            return session

    def delete(self, session_id: str) -> bool:
        with self._lock:
            session = self._sessions.pop(session_id, None)
            if session is None:
                return False
            # Drop references to personal data as soon as possible.
            session.answers.clear()
            session.profile.clear()
            session.checklist = None
            return True

    def count(self) -> int:
        with self._lock:
            self._cleanup_locked()
            return len(self._sessions)

    def _cleanup_locked(self) -> None:
        cutoff = _now() - timedelta(seconds=self.settings.session_ttl_seconds)
        expired = [sid for sid, session in self._sessions.items() if session.updated_at < cutoff]
        for sid in expired:
            session = self._sessions.pop(sid, None)
            if session is not None:
                session.answers.clear()
                session.profile.clear()
                session.checklist = None
