"""Dated catalog updates.

The app must never invent a "latest scheme".  It has two layers:

1. A bundled catalog with a visible ``last_verified`` date and changelog.
2. An optional, validated live feed (``SCHEME_FEED_URL``).  The feed can add
   or update schemes and changelog entries; it is rejected wholesale if any
   part fails validation.  Without a feed, the assistant clearly says the
   information is bundled and points to the official portal.

The feed is fetched in the background every ``CATALOG_REFRESH_HOURS`` and on
demand when the user asks about new schemes.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import Settings
from .content import LANGS, Content, ContentError

logger = logging.getLogger(__name__)

ALLOWED_FEED_SCHEMES = 50


@dataclass
class RefreshOutcome:
    ok: bool
    updated: bool
    reason: str
    version: str
    last_verified: str
    last_checked: str | None
    error: str | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def _localized(value: Any) -> dict[str, str] | None:
    if isinstance(value, str):
        return {lang: value for lang in LANGS}
    if isinstance(value, dict):
        if all(isinstance(value.get(lang), str) and value.get(lang).strip() for lang in LANGS):
            return {lang: value[lang].strip() for lang in LANGS}
    return None


class CatalogUpdates:
    def __init__(self, content: Content, settings: Settings) -> None:
        self.content = content
        self.settings = settings
        self._lock = threading.Lock()
        self._last_checked: datetime | None = None
        self._last_error: str | None = None
        self._new_scheme_ids: list[str] = []
        self._feed_configured = bool(settings.scheme_feed_url)

    # ------------------------------------------------------------------ state
    @property
    def feed_configured(self) -> bool:
        return self._feed_configured

    def _refresh_hours(self) -> int:
        try:
            return max(1, int(self.content.catalog.get("refresh_hours", 24)))
        except (TypeError, ValueError):
            return 24

    def _stale(self) -> bool:
        if self._last_checked is None:
            return True
        age = (_utc_now() - self._last_checked).total_seconds()
        return age >= self._refresh_hours() * 3600

    def stale_days(self) -> int:
        try:
            verified = date.fromisoformat(str(self.content.catalog["last_verified"]))
            return max(0, (date.today() - verified).days)
        except (KeyError, ValueError):
            return 0

    def status(self, lang: str = "hi") -> dict[str, Any]:
        return {
            **self.content.catalog_public(lang),
            "feed_configured": self._feed_configured,
            "last_checked": _iso(self._last_checked) if self._last_checked else None,
            "last_error": self._last_error,
            "stale_days": self.stale_days(),
        }

    # --------------------------------------------------------------- refresh
    def refresh(self, force: bool = False) -> RefreshOutcome:
        if not self._feed_configured:
            return RefreshOutcome(
                ok=True,
                updated=False,
                reason="not_configured",
                version=self.content.catalog["version"],
                last_verified=self.content.catalog["last_verified"],
                last_checked=_iso(self._last_checked) if self._last_checked else None,
            )

        with self._lock:
            if not force and not self._stale():
                return RefreshOutcome(
                    ok=True,
                    updated=False,
                    reason="fresh",
                    version=self.content.catalog["version"],
                    last_verified=self.content.catalog["last_verified"],
                    last_checked=_iso(self._last_checked) if self._last_checked else None,
                )

            try:
                payload = self._fetch()
                self._validate_feed(payload)
                self._apply_feed(payload)
            except Exception as exc:  # noqa: BLE001 - failure must never break the app
                self._last_checked = _utc_now()
                self._last_error = self._safe_error(exc)
                logger.warning("Catalog feed refresh failed: %s", self._last_error)
                return RefreshOutcome(
                    ok=False,
                    updated=False,
                    reason="failed",
                    version=self.content.catalog["version"],
                    last_verified=self.content.catalog["last_verified"],
                    last_checked=_iso(self._last_checked),
                    error=self._last_error,
                )

            self._last_checked = _utc_now()
            self._last_error = None
            return RefreshOutcome(
                ok=True,
                updated=True,
                reason="updated",
                version=self.content.catalog["version"],
                last_verified=self.content.catalog["last_verified"],
                last_checked=_iso(self._last_checked),
            )

    def _fetch(self) -> dict[str, Any]:
        url = self.settings.scheme_feed_url
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("invalid_feed_url")
        with httpx.Client(
            timeout=self.settings.catalog_feed_timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": "Sahayak/0.1 (catalog refresh; offline-first)"},
        ) as client:
            response = client.get(url)
            if response.status_code != 200:
                raise ValueError(f"http_{response.status_code}")
            if len(response.content) > self.settings.catalog_feed_max_bytes:
                raise ValueError("feed_too_large")
            try:
                payload = response.json()
            except ValueError as exc:
                raise ValueError("invalid_json") from exc
        if not isinstance(payload, dict):
            raise ValueError("invalid_payload")
        return payload

    def _validate_feed(self, payload: dict[str, Any]) -> None:
        version = payload.get("version")
        last_verified = payload.get("last_verified")
        if not isinstance(version, str) or not version.strip():
            raise ValueError("missing_version")
        if not isinstance(last_verified, str):
            raise ValueError("missing_last_verified")
        try:
            date.fromisoformat(last_verified)
        except ValueError as exc:
            raise ValueError("invalid_last_verified") from exc

        source = _localized(payload.get("source", ""))
        if source is None:
            raise ValueError("invalid_source")
        source_url = payload.get("source_url")
        if source_url is not None:
            parsed = urlparse(str(source_url))
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("invalid_source_url")

        schemes = payload.get("schemes", [])
        if not isinstance(schemes, list) or len(schemes) > ALLOWED_FEED_SCHEMES:
            raise ValueError("invalid_schemes")
        feed_ids: set[str] = set()
        for scheme in schemes:
            if not isinstance(scheme, dict):
                raise ValueError("invalid_scheme")
            try:
                self.content.validate_scheme_payload(scheme)
            except ContentError as exc:
                raise ValueError(f"invalid_scheme:{exc}") from exc
            if scheme["id"] in feed_ids:
                raise ValueError("duplicate_scheme")
            feed_ids.add(scheme["id"])

        changelog = payload.get("changelog", [])
        if not isinstance(changelog, list) or len(changelog) > 100:
            raise ValueError("invalid_changelog")
        known_ids = set(self.content.schemes) | feed_ids
        for entry in changelog:
            if not isinstance(entry, dict):
                raise ValueError("invalid_changelog_entry")
            if entry.get("type") not in {"verified", "new", "changed", "notice"}:
                raise ValueError("invalid_changelog_type")
            if entry.get("scheme_id") not in known_ids:
                raise ValueError("unknown_changelog_scheme")
            try:
                date.fromisoformat(str(entry.get("date")))
            except ValueError as exc:
                raise ValueError("invalid_changelog_date") from exc
            if _localized(entry.get("detail")) is None:
                raise ValueError("invalid_changelog_detail")

    def _apply_feed(self, payload: dict[str, Any]) -> None:
        schemes = payload.get("schemes", [])
        new_ids = [scheme["id"] for scheme in schemes if scheme["id"] not in self.content.schemes]
        old_schemes = dict(self.content.schemes)
        old_order = list(self.content.scheme_order)
        old_catalog = {
            "version": self.content.catalog["version"],
            "last_verified": self.content.catalog["last_verified"],
            "source": dict(self.content.catalog["source"]),
            "source_url": self.content.catalog["source_url"],
            "changelog": list(self.content.catalog["changelog"]),
        }
        try:
            for scheme in schemes:
                self.content.apply_scheme_payload(scheme)
            self.content.catalog["version"] = str(payload["version"]).strip()
            self.content.catalog["last_verified"] = str(payload["last_verified"])
            self.content.catalog["source"] = _localized(payload.get("source")) or old_catalog["source"]
            if payload.get("source_url"):
                self.content.catalog["source_url"] = str(payload["source_url"])
            feed_changelog = []
            for entry in payload.get("changelog", []):
                feed_changelog.append(
                    {
                        "date": str(entry["date"]),
                        "type": entry["type"],
                        "scheme_id": entry["scheme_id"],
                        "detail": _localized(entry["detail"]),
                    }
                )
            auto_new = [
                {
                    "date": str(payload["last_verified"]),
                    "type": "new",
                    "scheme_id": scheme_id,
                    "detail": dict(self.content.schemes[scheme_id]["name"]),
                }
                for scheme_id in new_ids
            ]
            self.content.catalog["changelog"] = (feed_changelog + auto_new + old_catalog["changelog"])[:60]
        except Exception:
            self.content.schemes = old_schemes
            self.content.scheme_order = old_order
            self.content.catalog.update(old_catalog)
            raise
        self._new_scheme_ids = new_ids

    @staticmethod
    def _safe_error(exc: Exception) -> str:
        text = str(exc)
        if text.startswith(("invalid_", "missing_", "duplicate_", "unknown_", "http_", "feed_", "network")):
            return text[:120]
        return exc.__class__.__name__

    # ---------------------------------------------------------------- latest
    def latest(self, lang: str, refresh: bool = False) -> dict[str, Any]:
        outcome = None
        if refresh or (self._feed_configured and self._stale()):
            # Call refresh even without a feed so the UI can honestly report
            # "not_configured" instead of silently doing nothing.
            outcome = self.refresh(force=refresh)
        status = self.status(lang)
        entries = self.content.latest_changelog(lang)
        new_schemes = [
            self.content.scheme_summary(self.content.schemes[sid], lang)
            for sid in self._new_scheme_ids
            if sid in self.content.schemes
        ]
        return {
            **status,
            "entries": entries,
            "new_schemes": new_schemes,
            "refresh": {
                "reason": outcome.reason if outcome else "not_requested",
                "ok": outcome.ok if outcome else True,
                "updated": outcome.updated if outcome else False,
            },
        }
