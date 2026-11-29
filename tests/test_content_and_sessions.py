"""Authored content views and the in-memory session store."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

import app.sessions as sessions_module
from app.config import Settings
from app.content import LANGS, Content
from app.sessions import SessionStore


def test_content_loads_all_authored_bundles(content: Content):
    assert len(content.schemes) == 12
    assert len(content.fields) == 19
    assert set(content.strings) == set(LANGS)
    for scheme in content.schemes.values():
        assert len(scheme["docs"]) <= 4
        for lang in LANGS:
            assert scheme["name"][lang]
            assert scheme["benefit"][lang]


def test_content_views_are_localized_and_dated(content: Content):
    summary = content.scheme_summary(content.scheme("eshram"), "mr")
    assert summary["name"] == content.scheme("eshram")["name"]["mr"]
    assert summary["where"] == content.where_name(content.scheme("eshram")["where_key"], "mr")
    assert summary["docs"] == [
        content.doc_name(doc, "mr") for doc in content.scheme("eshram")["docs"]
    ]
    assert summary["last_verified"] == content.catalog["last_verified"]

    latest = content.latest_changelog("hi")
    assert [entry["date"] for entry in latest] == sorted(
        (entry["date"] for entry in latest), reverse=True
    )
    assert all(entry["name"] and entry["detail"] for entry in latest)

    public = content.catalog_public("te")
    assert public["source"] == content.loc(content.catalog["source"], "te")
    assert public["source_url"].startswith("https://")


def test_offline_payload_has_no_personal_data(content: Content):
    payload = content.offline_payload()
    assert payload["version"] == "1"
    assert len(payload["schemes"]) == len(content.scheme_order)
    assert set(payload) == {"version", "schemes", "docs", "where", "forms"}
    assert "answers" not in str(payload)
    assert "profile" not in str(payload)


def test_session_store_creates_gets_and_deletes(settings: Settings):
    store = SessionStore(settings)
    session = store.create("mr", demo=True)
    assert session.lang == "mr"
    assert session.demo
    assert store.get(session.id) is session
    assert store.count() == 1

    session.answers["aadhaar"] = "123456789012"
    assert store.delete(session.id) is True
    assert session.answers == {}
    assert store.get(session.id) is None
    assert store.delete(session.id) is False


def test_reset_flow_keeps_language_but_clears_personal_data(settings: Settings):
    store = SessionStore(settings)
    session = store.create("bn")
    session.answers["mobile"] = "9876543210"
    session.profile["age"] = 38
    session.selected_scheme = "ayushman"
    session.transition("REVIEW")

    session.reset_flow()
    assert session.lang == "bn"
    assert session.state == "GREET"
    assert session.answers == {}
    assert session.profile == {}
    assert session.selected_scheme is None
    assert session.demo is False


def test_session_ttl_expiry(settings: Settings, monkeypatch: pytest.MonkeyPatch):
    clock = [datetime.now(timezone.utc)]
    monkeypatch.setattr(sessions_module, "_now", lambda: clock[0])
    store = SessionStore(replace(settings, session_ttl_seconds=10))
    session = store.create()

    clock[0] += timedelta(seconds=5)
    assert store.get(session.id) is session
    clock[0] += timedelta(seconds=11)
    assert store.get(session.id) is None
    assert store.count() == 0


def test_session_store_evicts_least_recently_used(settings: Settings, monkeypatch: pytest.MonkeyPatch):
    clock = [datetime.now(timezone.utc)]
    monkeypatch.setattr(sessions_module, "_now", lambda: clock[0])
    store = SessionStore(replace(settings, max_sessions=2, session_ttl_seconds=3600))

    first = store.create()
    clock[0] += timedelta(seconds=1)
    second = store.create()
    clock[0] += timedelta(seconds=1)
    store.get(first.id)  # touch the older session
    clock[0] += timedelta(seconds=1)
    third = store.create()

    assert store.get(first.id) is first
    assert store.get(second.id) is None
    assert store.get(third.id) is third
