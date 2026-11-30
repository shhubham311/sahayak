"""End-to-end deterministic dialogue, privacy and command coverage."""

from __future__ import annotations

import pytest

from app.content import Content
from app.dialogue import DialogueEngine
from app.scan import ScanVerdict
from app.sessions import Session, SessionStore

from conftest import fill_to_review


def _localized(engine: DialogueEngine, language: str, key: str, **kwargs: str) -> str:
    """Format a template with a ``lang`` placeholder without colliding with Content.t."""
    template = engine.content.strings[language].get(key) or engine.content.strings["hi"][key]
    return template.format(**kwargs)


def test_create_greet_exposes_language_and_demo_choices(engine: DialogueEngine, store: SessionStore):
    result = engine.create()
    assert result.state == "GREET"
    assert result.session_id
    assert store.get(result.session_id) is not None
    assert result.ui["input"]["mode"] == "language"
    actions = [option.get("action", {}) for option in result.ui["options"]]
    assert {"type": "language", "lang": "hi"} in actions
    assert {"type": "demo"} in actions


def test_explicit_and_auto_language_switch_preserve_localized_prefix(engine: DialogueEngine, store: SessionStore):
    result = engine.create()
    session = store.get(result.session_id)
    assert session is not None

    explicit = engine.handle(session, "lang:mr")
    assert explicit.lang == "mr"
    assert explicit.state == "PROFILE"
    assert explicit.say.startswith(_localized(engine, "mr", "language_changed", **{"lang": "मराठी"}))
    assert explicit.ui["progress"] == {"n": 1, "total": 8}

    auto_result = engine.create()
    auto_session = store.get(auto_result.session_id)
    assert auto_session is not None
    auto = engine.handle(auto_session, "আমি কি সুবিধা পাব?")
    assert auto.lang == "bn"
    assert auto.state == "PROFILE"
    assert auto.say.startswith(_localized(engine, "bn", "language_auto", **{"lang": "বাংলা"}))
    assert "{}" not in auto.say

    # A weak Hinglish signal inside a later state must not switch language.
    demo = engine.create(demo=True)
    demo_session = store.get(demo.session_id)
    assert demo_session is not None
    unchanged = engine.handle(demo_session, "mujhe madad chahiye")
    assert unchanged.lang == "hi"
    assert unchanged.state == "MATCH"


def test_demo_session_has_fixed_top_three_matches(demo_session: Session, content: Content):
    assert demo_session.demo
    assert demo_session.state == "MATCH"
    assert [match["scheme_id"] for match in demo_session.matches] == ["ayushman", "eshram", "pmsym"]
    assert demo_session.selected_scheme == "ayushman"


def test_profile_flow_collects_all_eight_answers(engine: DialogueEngine, store: SessionStore, content: Content):
    created = engine.create()
    session = store.get(created.session_id)
    assert session is not None
    started = engine.handle(session, "haan")
    assert started.state == "PROFILE"

    answers = [
        "38",
        "महाराष्ट्र",
        "घर का काम",
        "8 hazaar",
        "2 बच्चे 4 लोग",
        "haan",
        "haan",
        "haan",
    ]
    last = started
    for answer in answers:
        last = engine.handle(session, answer)
    assert last.state == "MATCH"
    assert session.profile["age"] == 38
    assert session.profile["state"] == "MH"
    assert session.profile["work_type"] == "domestic_help"
    assert session.profile["income"] == 8000
    assert session.profile["family_size"] == 4
    assert session.profile["children"] == 2
    assert session.profile["has_aadhaar"] is True
    assert [match["scheme_id"] for match in session.matches] == ["ayushman", "eshram", "pmsym"]
    assert content.t("hi", "profile_done") in last.say


def test_profile_failures_are_recoverable(engine: DialogueEngine, store: SessionStore, content: Content):
    created = engine.create()
    session = store.get(created.session_id)
    assert session is not None
    engine.handle(session, "haan")

    first = engine.handle(session, "17")
    assert session.profile_failures == 1
    assert content.t("hi", "field_invalid_age") in first.say
    second = engine.handle(session, "17")
    assert session.profile_failures == 2
    assert content.t("hi", "two_failures") in second.say

    back = engine.handle(session, "back")
    assert session.profile_failures == 0
    assert session.profile_index == 0
    assert content.t("hi", "back_done") in back.say


def test_repeat_action_resumes_pending_question_without_moving_flow(
    engine: DialogueEngine, demo_session: Session
):
    pending = demo_session.last_say
    state = demo_session.state
    explain_index = demo_session.explain_index
    field_index = demo_session.field_index

    repeat = engine.handle(demo_session, "", action={"type": "repeat"})

    assert repeat.say == pending
    assert repeat.state == state
    assert demo_session.explain_index == explain_index
    assert demo_session.field_index == field_index


def test_repeat_slower_meaning_back_and_stop_commands(engine: DialogueEngine, demo_session: Session):
    repeat = engine.handle(demo_session, "dobara bolo")
    assert repeat.say == demo_session.last_say

    slower = engine.handle(demo_session, "dhire bolo")
    assert slower.rate == pytest.approx(0.72)
    assert slower.say == repeat.say

    meaning = engine.handle(demo_session, "matlab")
    assert "ई-श्रम कार्ड" in meaning.say or "आयुष्मान भारत" in meaning.say

    back = engine.handle(demo_session, "peeche jao")
    assert back.state == "EXPLAIN"
    assert demo_session.explain_index == 0

    stopped = engine.handle(demo_session, "ruko")
    assert stopped.say == engine.content.t("hi", "stop")
    assert stopped.state == "EXPLAIN"


def test_questions_and_more_command_walk_schemes(
    engine: DialogueEngine, demo_session: Session, content: Content
):
    amount = engine.handle(demo_session, "कितना पैसा मिलेगा?")
    assert engine.content.scheme("ayushman")["amount"] in amount.say

    docs = engine.handle(demo_session, "कौन से कागज़ चाहिए?")
    assert engine.content.t("hi", "documents_heading") in docs.say
    assert engine.content.doc_name("aadhaar", "hi") in docs.say

    where = engine.handle(demo_session, "कहाँ जाना है?")
    assert engine.content.t("hi", "where_heading") in where.say

    free = engine.handle(demo_session, "यह फ्री है?")
    assert engine.content.t("hi", "free_warning") in free.say

    second = engine.handle(demo_session, "aur batao")
    assert second.state == "EXPLAIN"
    assert demo_session.explain_index == 1
    assert demo_session.selected_scheme == "eshram"
    assert "ई-श्रम कार्ड" in second.say

    third = engine.handle(demo_session, "more")
    assert demo_session.explain_index == 2
    assert content.loc(content.scheme("pmsym")["name"], "hi") in third.say

    exhausted = engine.handle(demo_session, "more")
    assert engine.content.t("hi", "no_more_schemes") in exhausted.say
    assert engine.content.t("hi", "apply_which") in exhausted.say


def test_apply_checklist_scan_and_fill_review_masks_sensitive_values(
    engine: DialogueEngine,
    demo_session: Session,
    answer_field,
):
    checklist = engine.handle(demo_session, "apply")
    assert checklist.state == "CHECKLIST"
    assert demo_session.selected_scheme == "ayushman"
    assert len(demo_session.checklist["docs"]) <= 4
    assert demo_session.checklist["free"] is True
    assert engine.content.t("hi", "free_warning") in checklist.say

    scan = engine.handle(demo_session, "scan")
    assert scan.state == "SCAN"
    assert scan.ui["input"]["mode"] == "scan"

    filled = engine.scan_result(demo_session, ScanVerdict(ok=True, ocr_used=True, ocr_lines=4))
    assert filled.state == "FILL"
    assert demo_session.scan_used_ocr is True
    turns = fill_to_review(engine, demo_session, answer_field)
    review = turns[-1]

    assert engine.content.t("hi", "review_submit") in review.say
    assert review.ui["form"]["source"] == "scan"
    assert {entry["key"] for entry in review.ui["review"]} == set(demo_session.form_fields)
    sensitive = {entry["key"]: entry["value"] for entry in review.ui["review"] if entry["sensitive"]}
    assert sensitive["aadhaar"] == "XXXX XXXX 9012"
    assert sensitive["mobile"] == "XXXXXX 3210"

    for secret in ("123456789012", "9876543210"):
        assert secret not in review.say
        assert secret not in review.speech
        assert secret not in str(review.ui)


def test_scan_failures_fall_back_to_the_form_guide(engine: DialogueEngine, demo_session: Session):
    engine.handle(demo_session, "apply")
    engine.handle(demo_session, "scan")

    first_bad = engine.scan_result(demo_session, ScanVerdict(False, "blur", "scan_blur"))
    assert first_bad.state == "SCAN"
    assert engine.content.t("hi", "scan_blur") in first_bad.say

    second_bad = engine.scan_result(demo_session, ScanVerdict(False, "dark", "scan_dark"))
    assert second_bad.state == "FILL"
    assert demo_session.scan_source == "guide"
    assert demo_session.scan_used_ocr is False
    assert engine.content.t("hi", "scan_guide_fallback") in second_bad.say


def test_ok_photo_without_ocr_uses_guide_copy(engine: DialogueEngine, demo_session: Session):
    engine.handle(demo_session, "apply")
    engine.handle(demo_session, "scan")
    result = engine.scan_result(demo_session, ScanVerdict(ok=True, ocr_used=False))
    assert result.state == "FILL"
    assert demo_session.scan_source == "scan"
    assert demo_session.scan_used_ocr is False
    assert engine.content.t("hi", "scan_ocr_fallback") in result.say


def test_back_during_fill_revisits_and_clears_the_previous_answer(engine: DialogueEngine, demo_session: Session):
    engine.handle(demo_session, "apply")
    engine.handle(demo_session, "guide")
    assert demo_session.state == "FILL"
    first_key = demo_session.form_fields[0]

    engine.handle(demo_session, "Sunita Devi")
    assert demo_session.answers[first_key] == "Sunita Devi"
    next_key = demo_session.form_fields[demo_session.field_index]
    assert next_key != first_key
    previous_key = demo_session.form_fields[demo_session.field_index - 1]

    back = engine.handle(demo_session, "back")
    assert back.state == "FILL"
    assert demo_session.field_index == demo_session.form_fields.index(previous_key)
    assert previous_key not in demo_session.answers
    assert engine.content.field(previous_key)["question"]["hi"] in back.say


def test_silence_stuck_and_low_confidence_offer_fallbacks(engine: DialogueEngine, demo_session: Session):
    first_silence = engine.handle(demo_session, input_type="silence")
    assert engine.content.t("hi", "silence") in first_silence.say
    second_silence = engine.handle(demo_session, input_type="silence")
    assert engine.content.t("hi", "silence") in second_silence.say
    third_silence = engine.handle(demo_session, input_type="silence")
    assert engine.content.t("hi", "two_failures") in third_silence.say
    assert demo_session.silence_count == 0

    stuck = engine.handle(demo_session, input_type="stuck")
    assert stuck.rate == pytest.approx(0.72)
    assert engine.content.t("hi", "stuck", question=demo_session.last_prompt) in stuck.say

    unclear = engine.handle(demo_session, "कुछ भी", confidence=0.2)
    assert engine.content.t("hi", "no_confidence") in unclear.say
    repeated = engine.handle(demo_session, "कुछ भी", confidence=0.2)
    assert engine.content.t("hi", "two_failures") in repeated.say


def test_updates_command_reports_bundled_date_without_a_feed(
    engine: DialogueEngine, demo_session: Session, content: Content
):
    result = engine.handle(demo_session, "नई योजना")
    assert result.state == "MATCH"
    assert result.say.startswith(content.t("hi", "updates_intro", date=content.catalog["last_verified"]))
    assert content.catalog["source_url"] in result.say
    assert "आज" not in result.say


def test_delete_and_bye_end_the_session(engine: DialogueEngine, store: SessionStore):
    created = engine.create(demo=True)
    session = store.get(created.session_id)
    assert session is not None
    deleted = engine.handle(session, "", action={"type": "delete"})
    assert deleted.deleted and deleted.ended
    assert store.get(session.id) is None

    other = engine.create(demo=True)
    other_session = store.get(other.session_id)
    assert other_session is not None
    bye = engine.handle(other_session, "bye")
    assert bye.deleted and bye.ended
    assert store.get(other_session.id) is None
