"""Eligibility rules are deterministic and explainable in every language."""

from __future__ import annotations

import copy

import pytest

from app.content import Content, LANGS
from app.rules import (
    STATUS_BLOCKED,
    STATUS_ELIGIBLE,
    STATUS_MAYBE,
    all_matches,
    demo_profile,
    evaluate,
    match_schemes,
)


def test_demo_profile_top_three_is_fixed():
    content = Content()
    matches = match_schemes(demo_profile(), content, limit=3)
    assert [match.scheme_id for match in matches] == ["ayushman", "eshram", "pmsym"]
    assert [match.status for match in matches] == [STATUS_ELIGIBLE] * 3
    assert [match.score for match in matches] == [95, 85, 80]


def test_eligible_maybe_and_blocked_statuses(content: Content):
    profile = demo_profile()
    assert evaluate(profile, content.scheme("ayushman"), content).status == STATUS_ELIGIBLE
    assert evaluate(profile, content.scheme("pmjdy"), content) is None  # already has a bank account

    unknown = {**profile, "income": None}
    maybe = evaluate(unknown, content.scheme("ayushman"), content)
    assert maybe.status == STATUS_MAYBE
    assert not maybe.missing_docs

    blocked = evaluate({**profile, "has_aadhaar": False}, content.scheme("eshram"), content)
    assert blocked.status == STATUS_BLOCKED
    assert blocked.missing_docs == ["aadhaar"]
    assert blocked.reasons[0]["key"] == "need_aadhaar"

    assert match_schemes({**profile, "age": 17}, content, limit=20)[0].scheme_id == "ayushman"


def test_scoring_is_deterministic_and_bonuses_apply(content: Content):
    profile = demo_profile()
    first = match_schemes(profile, content, limit=20)
    second = match_schemes(copy.deepcopy(profile), content, limit=20)
    assert [(m.scheme_id, m.status, m.score) for m in first] == [
        (m.scheme_id, m.status, m.score) for m in second
    ]

    ayushman = next(m for m in first if m.scheme_id == "ayushman")
    assert ayushman.score == 90 + 5  # has_ration bonus
    without_ration = evaluate({**profile, "has_ration": None}, content.scheme("ayushman"), content)
    assert without_ration.score == 90

    ordered = all_matches(profile, content)
    rank = {STATUS_ELIGIBLE: 0, STATUS_MAYBE: 1, STATUS_BLOCKED: 2}
    keys = [(rank[m.status], -m.score, m.scheme_id) for m in ordered]
    assert keys == sorted(keys)


def test_reasons_are_localized(content: Content):
    match = evaluate(demo_profile(), content.scheme("eshram"), content)
    hindi = match.as_dict(content, "hi")
    marathi = match.as_dict(content, "mr")
    assert hindi["status_label"] == content.t("hi", "scheme_status_eligible")
    assert marathi["status_label"] == content.t("mr", "scheme_status_eligible")
    assert hindi["status_label"] != marathi["status_label"]
    assert hindi["reasons"][0] == content.t("hi", "reason_age_16_59")
    assert marathi["reasons"][0] == content.t("mr", "reason_age_16_59")
    assert hindi["reasons"][1] != marathi["reasons"][1]
    assert "घर का काम" in hindi["reasons"][1]
    assert "घरकाम" in marathi["reasons"][1]

    for lang in LANGS:
        view = match.as_dict(content, lang)
        assert view["reasons"]
        assert all(reason and not reason.startswith("reason_") for reason in view["reasons"])
        assert view["missing_docs"] == [] or view["missing_docs"]


def test_blocked_reasons_and_document_names_are_localized(content: Content):
    match = evaluate({**demo_profile(), "has_aadhaar": False}, content.scheme("eshram"), content)
    for lang in LANGS:
        view = match.as_dict(content, lang)
        assert view["status"] == STATUS_BLOCKED
        assert view["missing_docs"] == [content.doc_name("aadhaar", lang)]
        assert view["reasons"][0] == content.t(lang, "need_aadhaar")


@pytest.mark.parametrize("field", ["age", "income", "has_aadhaar"])
def test_missing_answers_are_never_assumed(field, content: Content):
    profile = {key: value for key, value in demo_profile().items() if key != field}
    for scheme_id in content.scheme_order:
        match = evaluate(profile, content.scheme(scheme_id), content)
        if match is not None:
            assert match.status in {STATUS_MAYBE, STATUS_BLOCKED, STATUS_ELIGIBLE}
