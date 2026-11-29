"""Dated catalog updates: bundled fallback, validated feed and rollback."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date

import pytest

from app.config import Settings
from app.content import Content
from app.updates import CatalogUpdates, RefreshOutcome
import app.updates as updates_module


@pytest.fixture
def configured_updates(
    settings: Settings,
    content: Content,
    feed_payload: dict,
) -> CatalogUpdates:
    feed_settings = replace(settings, scheme_feed_url="https://example.test/feed.json")
    service = CatalogUpdates(content, feed_settings)
    service._fetch = lambda: copy.deepcopy(feed_payload)
    return service


def snapshot(content: Content) -> tuple[set[str], list[str], dict]:
    return (
        set(content.schemes),
        list(content.scheme_order),
        copy.deepcopy(content.catalog),
    )


def test_without_feed_reports_bundled_catalog_and_no_new_schemes(content: Content, settings: Settings):
    service = CatalogUpdates(content, settings)
    assert service.feed_configured is False

    outcome = service.refresh(force=True)
    assert outcome == RefreshOutcome(
        ok=True,
        updated=False,
        reason="not_configured",
        version=content.catalog["version"],
        last_verified=content.catalog["last_verified"],
        last_checked=None,
    )

    data = service.latest("hi")
    assert data["refresh"] == {"reason": "not_requested", "ok": True, "updated": False}
    assert data["entries"] == content.latest_changelog("hi")
    assert data["new_schemes"] == []
    assert data["source_url"] == content.catalog["source_url"]


def test_valid_feed_is_applied_and_exposed_as_new(
    configured_updates: CatalogUpdates, content: Content, feed_payload: dict
):
    before = snapshot(content)
    outcome = configured_updates.refresh(force=True)

    assert outcome.ok and outcome.updated
    assert outcome.reason == "updated"
    assert outcome.version == feed_payload["version"]
    assert outcome.last_verified == feed_payload["last_verified"]
    assert outcome.last_checked is not None

    assert "feedtest" in content.schemes
    assert content.scheme_order[-1] == "feedtest"
    assert content.catalog["version"] == feed_payload["version"]
    assert content.catalog["source"]["hi"] == "Test feed"
    assert content.catalog["source_url"] == feed_payload["source_url"]
    assert content.catalog["changelog"][0]["scheme_id"] == "feedtest"
    assert before[1] != content.scheme_order

    data = configured_updates.latest("hi")
    assert data["feed_configured"] is True
    assert data["new_schemes"][0]["id"] == "feedtest"
    assert "(feed)" in data["new_schemes"][0]["name"]
    assert data["entries"][0]["scheme_id"] == "feedtest"
    assert data["source_url"] == feed_payload["source_url"]


def test_second_refresh_within_cadence_does_not_fetch_again(configured_updates: CatalogUpdates):
    first = configured_updates.refresh(force=True)
    calls = 0

    def fetch() -> dict:
        nonlocal calls
        calls += 1
        return {}

    configured_updates._fetch = fetch
    second = configured_updates.refresh()
    assert first.updated
    assert second.reason == "fresh"
    assert second.updated is False
    assert calls == 0


@pytest.mark.parametrize(
    ("mutation", "expected_error"),
    [
        (lambda p: p.pop("version"), "missing_version"),
        (lambda p: p.update(last_verified="yesterday"), "invalid_last_verified"),
        (lambda p: p.update(source={"hi": "Hindi only"}), "invalid_source"),
        (lambda p: p.update(source_url="ftp://example.test"), "invalid_source_url"),
        (lambda p: p["schemes"][0].update(form_id="missing_form"), "invalid_scheme"),
        (lambda p: p["schemes"].append(copy.deepcopy(p["schemes"][0])), "duplicate_scheme"),
        (lambda p: p["changelog"][0].update(scheme_id="not_a_scheme"), "unknown_changelog_scheme"),
        (lambda p: p["changelog"][0].update(type="breaking"), "invalid_changelog_type"),
        (lambda p: p["changelog"][0].update(date="tomorrow"), "invalid_changelog_date"),
        (lambda p: p["changelog"][0].update(detail={"hi": "Short"}), "invalid_changelog_detail"),
    ],
)
def test_invalid_feed_is_rejected_wholesale(
    configured_updates: CatalogUpdates,
    content: Content,
    feed_payload: dict,
    mutation,
    expected_error: str,
):
    before = snapshot(content)
    payload = copy.deepcopy(feed_payload)
    mutation(payload)
    configured_updates._fetch = lambda: payload

    outcome = configured_updates.refresh(force=True)
    assert not outcome.ok
    assert outcome.reason == "failed"
    assert expected_error in outcome.error
    assert configured_updates.status("hi")["last_error"] == outcome.error
    assert snapshot(content) == before


def test_apply_failure_rolls_back_schemes_order_and_catalog(
    configured_updates: CatalogUpdates,
    content: Content,
    feed_payload: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    before = snapshot(content)
    payload = copy.deepcopy(feed_payload)
    second_scheme = copy.deepcopy(payload["schemes"][0])
    second_scheme["id"] = "feedtwo"
    payload["schemes"].append(second_scheme)

    original_apply = content.apply_scheme_payload

    def flaky_apply(scheme: dict) -> None:
        original_apply(scheme)
        if scheme["id"] == "feedtwo":
            raise RuntimeError("simulated apply failure")

    monkeypatch.setattr(content, "apply_scheme_payload", flaky_apply)
    configured_updates._fetch = lambda: payload

    outcome = configured_updates.refresh(force=True)
    assert not outcome.ok
    assert outcome.error == "RuntimeError"
    assert snapshot(content) == before


def test_fetch_rejects_non_http_url_without_network(settings: Settings, content: Content):
    service = CatalogUpdates(content, replace(settings, scheme_feed_url="ftp://example.test/feed.json"))
    with pytest.raises(ValueError, match="invalid_feed_url"):
        service._fetch()


def test_fetch_uses_http_client_without_real_network(
    settings: Settings, content: Content, feed_payload: dict, monkeypatch: pytest.MonkeyPatch
):
    class FakeResponse:
        status_code = 200
        content = b"{}"

        def json(self) -> dict:
            return feed_payload

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def get(self, url: str) -> FakeResponse:
            assert url == "https://example.test/feed.json"
            return FakeResponse()

    monkeypatch.setattr(updates_module.httpx, "Client", FakeClient)
    service = CatalogUpdates(content, replace(settings, scheme_feed_url="https://example.test/feed.json"))
    assert service._fetch() == feed_payload


def test_stale_days_uses_verified_date(content: Content, settings: Settings):
    service = CatalogUpdates(content, settings)
    verified = date(2026, 1, 1)
    content.catalog["last_verified"] = verified.isoformat()
    assert service.stale_days() == max(0, (date.today() - verified).days)
