"""Deterministic eligibility rules.

The LLM is never allowed to decide eligibility.  This module is the single
source of truth: it evaluates the authored JSON rules against the profile and
returns an ordered shortlist with human-readable reasons.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .content import Content

STATUS_ELIGIBLE = "eligible"
STATUS_MAYBE = "maybe"
STATUS_BLOCKED = "blocked"

# A scheme's ``requires`` list names documents.  Each maps to the screening
# answer that tells us whether the person already has it.
DOC_PROFILE_FIELD = {
    "aadhaar": "has_aadhaar",
    "bank": "has_bank",
    "ration": "has_ration",
}
DOC_NEED_KEY = {
    "aadhaar": "need_aadhaar",
    "bank": "need_bank",
    "ration": "need_ration",
}


@dataclass
class Match:
    scheme_id: str
    status: str
    score: int
    reasons: list[dict[str, Any]] = field(default_factory=list)
    missing_docs: list[str] = field(default_factory=list)

    def as_dict(self, content: Content, lang: str) -> dict[str, Any]:
        scheme = content.scheme(self.scheme_id)
        summary = content.scheme_summary(scheme, lang)
        summary.update(
            {
                "status": self.status,
                "status_label": content.t(lang, f"scheme_status_{self.status}"),
                "score": self.score,
                "reasons": [
                    content.t(
                        lang,
                        reason["key"],
                        **{
                            key: (
                                content.work_name(value, lang)
                                if key == "work"
                                else value
                            )
                            for key, value in reason.get("params", {}).items()
                        },
                    )
                    for reason in self.reasons
                ],
                "missing_docs": [
                    content.doc_name(doc, lang) for doc in self.missing_docs
                ],
                "where": content.where_name(scheme["where_key"], lang),
                "docs": [content.doc_name(doc, lang) for doc in scheme["docs"]],
            }
        )
        return summary


def _condition_result(profile: dict[str, Any], condition: dict[str, Any]) -> bool | None:
    """Return True, False, or None when the profile does not know the answer."""
    field_name = condition["field"]
    if field_name not in profile or profile[field_name] is None:
        return None
    actual = profile[field_name]
    op = condition["op"]
    expected = condition.get("value")

    try:
        if op == "between":
            low, high = expected
            return low <= actual <= high
        if op == "gte":
            return actual >= expected
        if op == "lte":
            return actual <= expected
        if op == "eq":
            return actual == expected
        if op == "neq":
            return actual != expected
        if op == "in":
            return actual in expected
        if op == "not_in":
            return actual not in expected
        if op == "truthy":
            return bool(actual)
        if op == "falsy":
            return not bool(actual)
    except (TypeError, ValueError):
        return None
    return None


def _reason_for(condition: dict[str, Any], profile: dict[str, Any], content: Content) -> dict[str, Any]:
    key = f"reason_{condition.get('reason', 'default')}"
    params: dict[str, Any] = {}
    if condition.get("reason") == "informal_work":
        params["work"] = str(profile.get("work_type", ""))
    return {"key": key, "params": params}


def evaluate(profile: dict[str, Any], scheme: dict[str, Any], content: Content) -> Match | None:
    """Evaluate one scheme.

    Returns ``None`` when a non-prerequisite rule fails, meaning the person is
    clearly outside this scheme.  Missing documents do not hide a scheme: the
    person is told what to obtain first (``blocked``).
    """
    missing_docs = [
        doc
        for doc in scheme.get("requires", [])
        if DOC_PROFILE_FIELD.get(doc) in profile
        and profile[DOC_PROFILE_FIELD[doc]] is False
    ]

    reasons: list[dict[str, Any]] = []
    unknown = False
    for condition in scheme.get("eligibility", []):
        result = _condition_result(profile, condition)
        if result is False:
            # If the only thing failing is a document prerequisite, keep the
            # scheme as blocked rather than discarding it.
            if condition["field"] in DOC_PROFILE_FIELD.values() and missing_docs:
                continue
            return None
        if result is None:
            unknown = True
        else:
            reasons.append(_reason_for(condition, profile, content))

    score = int(scheme.get("priority", 0))
    for bonus in scheme.get("bonus", []):
        if _condition_result(profile, bonus.get("if", {})) is True:
            score += int(bonus.get("points", 0))

    if missing_docs:
        status = STATUS_BLOCKED
        reasons = [
            {"key": DOC_NEED_KEY[doc], "params": {}} for doc in missing_docs
        ] + reasons[:1]
    elif unknown:
        status = STATUS_MAYBE
    else:
        status = STATUS_ELIGIBLE

    if not reasons:
        reasons.append({"key": "reason_default", "params": {}})
    return Match(scheme_id=scheme["id"], status=status, score=score, reasons=reasons, missing_docs=missing_docs)


def match_schemes(
    profile: dict[str, Any],
    content: Content,
    limit: int = 3,
) -> list[Match]:
    """Return the best shortlist: eligible first, then maybe, then blocked."""
    matches: list[Match] = []
    for scheme_id in content.scheme_order:
        match = evaluate(profile, content.scheme(scheme_id), content)
        if match is not None:
            matches.append(match)

    rank = {STATUS_ELIGIBLE: 0, STATUS_MAYBE: 1, STATUS_BLOCKED: 2}
    matches.sort(key=lambda item: (rank[item.status], -item.score, item.scheme_id))
    return matches[:limit]


def all_matches(profile: dict[str, Any], content: Content) -> list[Match]:
    matches: list[Match] = []
    for scheme_id in content.scheme_order:
        match = evaluate(profile, content.scheme(scheme_id), content)
        if match is not None:
            matches.append(match)
    rank = {STATUS_ELIGIBLE: 0, STATUS_MAYBE: 1, STATUS_BLOCKED: 2}
    matches.sort(key=lambda item: (rank[item.status], -item.score, item.scheme_id))
    return matches


def demo_profile() -> dict[str, Any]:
    """Sunita's seeded profile, used by the clearly labelled demo mode."""
    return {
        "age": 38,
        "state": "MH",
        "work_type": "domestic_help",
        "income": 8000,
        "family_size": 4,
        "children": 2,
        "gender": "female",
        "area": "urban",
        "has_aadhaar": True,
        "has_bank": True,
        "has_ration": True,
    }
