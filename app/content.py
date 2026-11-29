"""Loads and validates all human-authored content.

Everything the assistant can say about a scheme lives in JSON files.  The
rules engine may select a scheme, but it can never invent one, an amount or a
document.  Keeping content separate also makes the five language packs easy to
audit.  English is the default; the other five packs are switched on request
or inferred from what the speaker says.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

LANGS = ("en", "hi", "mr", "bn", "ta", "te")
DEFAULT_LANG = "en"
VALID_OPS = {"between", "gte", "lte", "eq", "neq", "in", "not_in", "truthy", "falsy"}
PROFILE_FIELDS = {
    "age",
    "state",
    "work_type",
    "income",
    "family_size",
    "children",
    "gender",
    "area",
    "has_aadhaar",
    "has_bank",
    "has_ration",
}


class ContentError(RuntimeError):
    """Raised at startup when authored content is missing or inconsistent."""


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContentError(f"Missing content file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ContentError(f"Invalid JSON in {path}: {exc}") from exc


def _need(obj: dict, keys: tuple[str, ...], where: str) -> None:
    missing = [key for key in keys if key not in obj]
    if missing:
        raise ContentError(f"{where} is missing {missing}")


class Content:
    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else Path(__file__).parent / "data"
        self.schemes: dict[str, dict] = {}
        self.scheme_order: list[str] = []
        self.fields: dict[str, dict] = {}
        self.forms: dict[str, dict] = {}
        self.strings: dict[str, dict[str, str]] = {}
        self.lexicon: dict[str, Any] = {}
        self.states: list[dict] = []
        self.cities: dict[str, str] = {}
        self.profile: dict[str, Any] = {}
        self._load()
        self._validate()

    # ------------------------------------------------------------------ load
    def _load(self) -> None:
        for path in sorted((self.data_dir / "schemes").glob("*.json")):
            scheme = _read_json(path)
            scheme_id = scheme.get("id")
            if not scheme_id:
                raise ContentError(f"Scheme file {path.name} has no id")
            if scheme_id in self.schemes:
                raise ContentError(f"Duplicate scheme id: {scheme_id}")
            scheme["_file"] = path.name
            self.schemes[scheme_id] = scheme
            self.scheme_order.append(scheme_id)

        for path in sorted(self.data_dir.glob("fields_*.json")):
            for key, value in _read_json(path).items():
                if key in self.fields:
                    raise ContentError(f"Duplicate field definition: {key}")
                self.fields[key] = value

        forms_doc = _read_json(self.data_dir / "forms.json")
        self.forms = forms_doc["forms"]

        for lang in LANGS:
            self.strings[lang] = _read_json(self.data_dir / "strings" / f"{lang}.json")

        # Update-related copy lives in a separate pack so the main packs
        # stay focused on the conversation.  Merge it into every language.
        updates_strings = _read_json(self.data_dir / "updates_strings.json")
        for lang in LANGS:
            self.strings[lang].update(updates_strings.get(lang, {}))

        self.lexicon = _read_json(self.data_dir / "lexicon.json")
        states_doc = _read_json(self.data_dir / "states.json")
        self.states = states_doc["states"]
        self.cities = states_doc.get("cities", {})
        self.profile = _read_json(self.data_dir / "profile.json")
        self.catalog = _read_json(self.data_dir / "catalog.json")

    # -------------------------------------------------------------- validate
    def _validate(self) -> None:
        if not self.schemes:
            raise ContentError("No schemes loaded")
        if not self.fields:
            raise ContentError("No form fields loaded")
        if not self.forms:
            raise ContentError("No forms loaded")

        base_keys = set(self.strings[DEFAULT_LANG])
        for lang in LANGS:
            if not self.strings.get(lang):
                raise ContentError(f"Missing string pack: {lang}")
            missing = base_keys - set(self.strings[lang])
            if missing:
                raise ContentError(f"String pack {lang} is missing {sorted(missing)[:8]}")

        where_keys = set(self.lexicon.get("where", {}))
        doc_keys = set(self.lexicon.get("docs", {}))
        for sid, scheme in self.schemes.items():
            self._validate_scheme(scheme, where_keys, doc_keys)

        self._validate_catalog()

        for form_id, form in self.forms.items():
            if not form.get("fields"):
                raise ContentError(f"Form {form_id} has no fields")
            for field in form["fields"]:
                if field not in self.fields:
                    raise ContentError(f"Form {form_id} uses unknown field {field}")

        for field_key, field in self.fields.items():
            _need(field, ("type", "label", "question", "explain"), f"field {field_key}")
            for lang in LANGS:
                if not field["label"].get(lang):
                    raise ContentError(f"field {field_key} label missing {lang}")
                if not field["question"].get(lang):
                    raise ContentError(f"field {field_key} question missing {lang}")

        if self.profile.get("order") != [
            "age",
            "state",
            "work_type",
            "income",
            "family_size",
            "has_aadhaar",
            "has_bank",
            "has_ration",
        ]:
            raise ContentError("profile.order must contain the eight screening questions")
        for field_key, item in self.profile["fields"].items():
            for lang in LANGS:
                if not item["question"].get(lang):
                    raise ContentError(f"profile {field_key} missing {lang}")
                if not item["hint"].get(lang):
                    raise ContentError(f"profile {field_key} hint missing {lang}")

        codes = [state["code"] for state in self.states]
        if len(codes) != len(set(codes)):
            raise ContentError("Duplicate state codes")
        for city_code in self.cities.values():
            if city_code not in set(codes):
                raise ContentError(f"City maps to unknown state code {city_code}")

    @staticmethod
    def _validate_condition(condition: dict, where: str) -> None:
        _need(condition, ("field", "op"), where + " condition")
        if condition["op"] not in VALID_OPS:
            raise ContentError(f"{where} has unsupported op {condition['op']}")
        if condition["field"] not in PROFILE_FIELDS:
            raise ContentError(f"{where} checks unknown profile field {condition['field']}")

    def _validate_scheme(
        self,
        scheme: dict,
        where_keys: set[str] | None = None,
        doc_keys: set[str] | None = None,
        where: str | None = None,
    ) -> None:
        where_keys = where_keys if where_keys is not None else set(self.lexicon.get("where", {}))
        doc_keys = doc_keys if doc_keys is not None else set(self.lexicon.get("docs", {}))
        scheme_id = scheme.get("id", "?")
        where = where or f"scheme {scheme_id}"
        if not isinstance(scheme_id, str) or not re.fullmatch(r"[a-z0-9_]{2,40}", scheme_id):
            raise ContentError(f"{where} has an invalid id")
        _need(
            scheme,
            (
                "name",
                "benefit",
                "benefit_speech",
                "amount",
                "icon",
                "form_id",
                "where_key",
                "docs",
                "requires",
                "eligibility",
            ),
            where,
        )
        for lang in LANGS:
            for key in ("name", "benefit", "benefit_speech"):
                if not isinstance(scheme[key], dict) or not scheme[key].get(lang):
                    raise ContentError(f"{where} {key} missing {lang}")
        if scheme["form_id"] not in self.forms:
            raise ContentError(f"{where} uses unknown form {scheme['form_id']}")
        official_url = scheme.get("official_url")
        if official_url:
            parsed = urlparse(str(official_url))
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ContentError(f"{where} has an invalid official_url")
        if scheme["where_key"] not in where_keys:
            raise ContentError(f"{where} uses unknown where key {scheme['where_key']}")
        for doc in scheme["docs"]:
            if doc not in doc_keys:
                raise ContentError(f"{where} uses unknown document {doc}")
        for doc in scheme.get("requires", []):
            if doc not in {"aadhaar", "bank", "ration"}:
                raise ContentError(f"{where} requires unknown document {doc}")
        if len(scheme["docs"]) > 4:
            raise ContentError(f"{where} has more than four documents")
        if len(scheme["eligibility"]) > 4:
            raise ContentError(f"{where} has more than four eligibility rules")
        for condition in scheme["eligibility"]:
            self._validate_condition(condition, where)
            reason_key = f"reason_{condition.get('reason', 'default')}"
            if reason_key not in self.strings[DEFAULT_LANG]:
                raise ContentError(f"{where} uses unknown reason {reason_key}")
        for bonus in scheme.get("bonus", []):
            self._validate_condition(bonus.get("if", {}), where + " bonus")
            if not isinstance(bonus.get("points"), int):
                raise ContentError(f"{where} bonus points must be an integer")
        if not isinstance(scheme.get("priority", 0), int):
            raise ContentError(f"{where} priority must be an integer")

    def _validate_catalog(self) -> None:
        _need(self.catalog, ("version", "last_verified", "source", "source_url", "changelog"), "catalog")
        for lang in LANGS:
            if not self.catalog["source"].get(lang):
                raise ContentError(f"catalog source missing {lang}")
        if not isinstance(self.catalog["changelog"], list):
            raise ContentError("catalog changelog must be a list")
        for entry in self.catalog["changelog"]:
            _need(entry, ("date", "type", "scheme_id", "detail"), "catalog changelog entry")
            if entry["scheme_id"] not in self.schemes:
                raise ContentError(f"catalog changelog references unknown scheme {entry['scheme_id']}")
            if entry["type"] not in {"verified", "new", "changed", "notice"}:
                raise ContentError(f"catalog changelog has unknown type {entry['type']}")
            for lang in LANGS:
                if not entry["detail"].get(lang):
                    raise ContentError(f"catalog changelog {entry['scheme_id']} detail missing {lang}")

    def validate_scheme_payload(self, scheme: dict) -> None:
        """Validate one scheme from an optional live feed before it is used."""
        self._validate_scheme(scheme)

    def apply_scheme_payload(self, scheme: dict) -> None:
        """Apply an already validated feed scheme to the in-memory catalog."""
        self._validate_scheme(scheme)
        payload = dict(scheme)
        scheme_id = payload["id"]
        if scheme_id not in self.schemes:
            self.scheme_order.append(scheme_id)
        payload.setdefault("_file", "feed")
        self.schemes[scheme_id] = payload

    # ---------------------------------------------------------------- lookup
    def t(self, lang: str, key: str, **kwargs: Any) -> str:
        lang = lang if lang in self.strings else DEFAULT_LANG
        template = self.strings[lang].get(key) or self.strings[DEFAULT_LANG].get(key)
        if template is None:
            logger.warning("Missing translation key: %s", key)
            return key
        try:
            return template.format(**kwargs)
        except (KeyError, IndexError):
            logger.warning("Bad placeholder in string %s", key)
            return template

    def loc(self, value: Any, lang: str) -> str:
        if isinstance(value, dict):
            return str(value.get(lang) or value.get(DEFAULT_LANG) or "")
        return str(value)

    def scheme(self, scheme_id: str) -> dict:
        return self.schemes[scheme_id]

    def language_name(self, lang: str) -> str:
        return self.lexicon["languages"].get(lang, {}).get("name", lang)

    def doc_name(self, doc: str, lang: str) -> str:
        return self.loc(self.lexicon["docs"][doc], lang)

    def where_name(self, where: str, lang: str) -> str:
        return self.loc(self.lexicon["where"][where], lang)

    def work_name(self, work: str, lang: str) -> str:
        return self.loc(self.lexicon["work"].get(work, work), lang)

    def profile_question(self, field: str, lang: str) -> str:
        return self.loc(self.profile["fields"][field]["question"], lang)

    def profile_hint(self, field: str, lang: str) -> str:
        return self.loc(self.profile["fields"][field]["hint"], lang)

    def field(self, key: str) -> dict:
        return self.fields[key]

    def form(self, form_id: str) -> dict:
        return self.forms.get(form_id) or self.forms["generic"]

    def state_by_code(self, code: str) -> dict | None:
        return next((state for state in self.states if state["code"] == code), None)

    # ------------------------------------------------------------- API views
    def languages(self) -> list[dict]:
        return [
            {"code": code, **meta}
            for code, meta in self.lexicon["languages"].items()
            if code in LANGS
        ]

    def scheme_summary(self, scheme: dict, lang: str) -> dict:
        return {
            "id": scheme["id"],
            "name": self.loc(scheme["name"], lang),
            "benefit": self.loc(scheme["benefit"], lang),
            "amount": scheme["amount"],
            "icon": scheme["icon"],
            "category": scheme.get("category", ""),
            "where": self.where_name(scheme["where_key"], lang),
            "docs": [self.doc_name(doc, lang) for doc in scheme["docs"]],
            "official_url": scheme.get("official_url", ""),
            "last_verified": self.catalog["last_verified"],
        }

    def catalog_public(self, lang: str) -> dict:
        return {
            "version": self.catalog["version"],
            "last_verified": self.catalog["last_verified"],
            "source": self.loc(self.catalog["source"], lang),
            "source_url": self.catalog["source_url"],
            "refresh_hours": int(self.catalog.get("refresh_hours", 24)),
        }

    def latest_changelog(self, lang: str, limit: int = 5) -> list[dict]:
        entries = sorted(
            self.catalog.get("changelog", []),
            key=lambda entry: entry["date"],
            reverse=True,
        )[:limit]
        return [
            {
                "date": entry["date"],
                "type": entry["type"],
                "scheme_id": entry["scheme_id"],
                "name": self.loc(self.schemes[entry["scheme_id"]]["name"], lang),
                "detail": self.loc(entry["detail"], lang),
            }
            for entry in entries
        ]

    def bootstrap(self, lang: str) -> dict:
        return {
            "lang": lang,
            "languages": self.languages(),
            "strings": self.strings[lang],
            "schemes": [self.scheme_summary(self.schemes[sid], lang) for sid in self.scheme_order],
            "profile_fields": self.profile["order"],
            "catalog": self.catalog_public(lang),
            "updates": self.latest_changelog(lang),
        }

    def offline_payload(self) -> dict:
        """Public, non-personal content for the service worker."""
        schemes = []
        for sid in self.scheme_order:
            scheme = self.schemes[sid]
            schemes.append(
                {
                    "id": sid,
                    "amount": scheme["amount"],
                    "icon": scheme["icon"],
                    "name": scheme["name"],
                    "benefit": scheme["benefit"],
                    "where_key": scheme["where_key"],
                    "docs": scheme["docs"],
                }
            )
        return {
            "version": "1",
            "schemes": schemes,
            "docs": self.lexicon["docs"],
            "where": self.lexicon["where"],
            "forms": self.forms,
        }
