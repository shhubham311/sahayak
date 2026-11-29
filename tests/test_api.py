"""FastAPI contract: health, content, sessions, scan uploads and safety."""

from __future__ import annotations

from dataclasses import replace

import pytest

import app.main as main
from app.content import Content


def test_health_capabilities_and_security_headers(api_client):
    response = api_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["schemes"] > 0
    assert body["catalog"]["last_verified"]
    assert body["feed_configured"] is False
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["X-Frame-Options"] == "DENY"

    capabilities_response = api_client.get("/api/capabilities")
    assert capabilities_response.headers["Cache-Control"] == "no-store"
    capabilities = capabilities_response.json()
    assert capabilities["browser_speech"] is True
    assert capabilities["llm"]["status"] == "key_not_set"
    assert capabilities["sarvam_stt"]["status"] == "key_not_set"
    assert capabilities["sarvam_tts"]["status"] == "key_not_set"
    assert capabilities["catalog_feed"]["status"] == "not_configured"
    assert capabilities["logs_utterances"] is False

    index = api_client.get("/")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert index.headers["Cache-Control"] == "no-cache"
    assert index.headers["X-Frame-Options"] == "DENY"


def test_bootstrap_is_localized_and_validation_falls_back_to_english(api_client, content: Content):
    en = api_client.get("/api/bootstrap").json()
    assert en["lang"] == "en"
    assert en["strings"]["greeting"] == content.strings["en"]["greeting"]
    assert len(en["languages"]) == 6

    hi = api_client.get("/api/bootstrap?lang=hi").json()
    assert hi["lang"] == "hi"
    assert hi["strings"]["greeting"] == content.strings["hi"]["greeting"]
    assert len(hi["schemes"]) == len(content.scheme_order)
    assert hi["profile_fields"] == content.profile["order"]
    assert hi["updates_status"]["last_verified"] == content.catalog["last_verified"]

    mr = api_client.get("/api/bootstrap?lang=mr").json()
    assert mr["strings"]["greeting"] == content.strings["mr"]["greeting"]
    assert api_client.get("/api/bootstrap?lang=xx").json()["lang"] == "en"


def test_offline_payload_is_public_and_catalog_is_dated(api_client, content: Content):
    offline = api_client.get("/api/offline").json()
    assert offline["version"] == "1"
    assert len(offline["schemes"]) == len(content.scheme_order)
    assert offline["forms"] == content.forms
    assert "answers" not in offline
    assert "profile" not in offline

    catalog = api_client.get("/api/catalog?lang=ta").json()
    assert catalog["last_verified"] == content.catalog["last_verified"]
    assert catalog["source"] == content.loc(content.catalog["source"], "ta")
    assert catalog["refresh"]["updated"] is False

    refreshed = api_client.post("/api/catalog/refresh").json()
    assert refreshed["refresh"]["reason"] == "not_configured"
    assert refreshed["new_schemes"] == []


def test_session_lifecycle_and_lookup_errors(api_client):
    created = api_client.post("/api/sessions", json={"lang": "hi", "demo": True})
    assert created.status_code == 201
    session_id = created.json()["session_id"]
    assert session_id.startswith("ses_")
    assert created.json()["turn"]["state"] == "MATCH"

    turn = api_client.post(
        f"/api/sessions/{session_id}/turn",
        json={"text": "aur batao"},
    )
    assert turn.status_code == 200
    assert turn.json()["state"] == "EXPLAIN"
    assert turn.headers["Cache-Control"] == "no-store"

    assert api_client.post("/api/sessions/bad!/turn", json={"text": "hi"}).status_code == 400
    missing = api_client.post("/api/sessions/ses_does_not_exist/turn", json={"text": "hi"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "session_expired_or_deleted"

    deleted = api_client.delete(f"/api/sessions/{session_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "deleted": True}
    assert api_client.post(f"/api/sessions/{session_id}/turn", json={}).status_code == 404
    assert api_client.delete(f"/api/sessions/{session_id}").json()["deleted"] is False


def test_turn_payload_is_validated(api_client):
    created = api_client.post("/api/sessions", json={}).json()
    session_id = created["session_id"]
    assert api_client.post(
        f"/api/sessions/{session_id}/turn", json={"input_type": "voice"}
    ).status_code == 422
    assert api_client.post(
        f"/api/sessions/{session_id}/turn", json={"confidence": 1.5}
    ).status_code == 422
    assert api_client.post(
        f"/api/sessions/{session_id}/turn", json={"text": "x" * 1001}
    ).status_code == 422


def test_scan_upload_returns_verdict_without_raw_text(api_client, sample_form_bytes: bytes):
    session_id = api_client.post("/api/sessions", json={"demo": True}).json()["session_id"]
    api_client.post(f"/api/sessions/{session_id}/turn", json={"text": "apply"})

    response = api_client.post(
        f"/api/sessions/{session_id}/scan",
        files={"file": ("form.png", sample_form_bytes, "image/png")},
        data={"source": "sample"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["scan"]["ok"] is True
    assert payload["scan"]["ocr_lines"] == 3
    assert payload["turn"]["state"] == "FILL"
    assert payload["turn"]["ui"]["form"]["source"] == "scan"
    assert "ocr_text" not in payload["scan"]
    assert response.headers["Cache-Control"] == "no-store"


def test_turn_rate_limit(api_client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "settings", replace(main.settings, turn_limit_per_minute=1))
    main.limiter._hits.clear()
    session_id = api_client.post("/api/sessions", json={"demo": True}).json()["session_id"]

    assert api_client.post(f"/api/sessions/{session_id}/turn", json={"text": "more"}).status_code == 200
    limited = api_client.post(f"/api/sessions/{session_id}/turn", json={"text": "more"})
    assert limited.status_code == 429
    assert "Bahut tez" in limited.json()["detail"]
    main.limiter._hits.clear()
