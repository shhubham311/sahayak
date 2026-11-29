"""Deterministic language understanding: commands, profiles and parsing."""

from __future__ import annotations

import pytest

from app.content import Content
from app.nlu import (
    detect_area,
    detect_benefit_intent,
    detect_command,
    detect_gender,
    detect_language,
    detect_language_request,
    detect_question_topic,
    looks_like_question,
    match_state,
    match_work,
    normalize_text,
    parse_choice,
    parse_digits_field,
    parse_ifsc,
    parse_name,
    parse_profile_answer,
    parse_text,
    parse_yes_no,
    redact_for_log,
)


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("নতুন প্রকল্প", "bn"),
        ("புதிய திட்டம்", "ta"),
        ("కొత్త పథకం", "te"),
        ("माझे वय किती आहे", "mr"),
        ("मेरी उम्र क्या है", "hi"),
        ("ami kemon ache", "bn"),
        ("what scheme is best for me", "en"),
        ("please explain the form to me", "en"),
        ("mujhe scheme batao", "hi"),
    ],
)
def test_detect_language(text, lang):
    assert detect_language(text, "hi")[0] == lang


def test_detect_language_falls_back_to_current():
    assert detect_language("", "mr") == ("mr", 0.5)
    assert detect_language("plain words", "te")[0] == "te"
    assert detect_language("plain words", "xx")[0] == "en"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("lang:ta", "ta"),
        ("LANG:MR", "mr"),
        ("हिन्दी", "hi"),
        ("मराठी बोलो", "mr"),
        ("बंगाली में बोलो", "bn"),
        ("speak in telugu", "te"),
        ("Tamil Nadu", None),  # a state name, not a switch request
        ("tell me about tamil nadu", None),
        ("more details please", None),
        ("", None),
        (None, None),
    ],
)
def test_detect_language_request(text, expected):
    assert detect_language_request(text) == expected


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("dobara bolo", "repeat"),
        ("पुन्हा सांगा", "repeat"),
        ("malli", "repeat"),
        ("dhire bolo", "slower"),
        ("हळू बोला", "slower"),
        ("matlab", "meaning"),
        ("अर्थ क्या है", "meaning"),
        ("wapas", "back"),
        ("पीछे जाएँ", "back"),
        ("ruko", "stop"),
        ("थांबा", "stop"),
        ("नई योजना", "updates"),
        ("latest scheme", "updates"),
        ("kya naya", "updates"),
        ("अपडेट", "updates"),
        ("form bharo", "apply"),
        ("aur batao", "more"),
        ("केवल सामान्य बात", None),
        ("", None),
    ],
)
def test_detect_command(text, intent):
    assert detect_command(text) == intent


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("haan", True),
        ("जी हाँ", True),
        ("aam", True),
        ("avunu", True),
        ("okay", True),
        ("nahi", False),
        ("नहीं", False),
        ("galat", False),
        ("pata nahi", None),
        ("dont know", None),
        ("", None),
        ("kya hai", None),
    ],
)
def test_parse_yes_no(text, expected):
    assert parse_yes_no(text) is expected


@pytest.mark.parametrize(
    ("field", "text", "expected"),
    [
        ("age", "38", 38),
        ("age", "अड़तीस", 38),
        ("age", "aath saal", 8,),  # invalid age, see error assertion below
        ("state", "maharashtr", "MH"),
        ("state", "west bengal", "WB"),
        ("state", "तमिलनाडु", "TN"),
        ("work_type", "घर का काम", "domestic_help"),
        ("work_type", "kisaan", "farmer"),
        ("work_type", "mazduri", "labourer"),
        ("income", "8 hazaar", 8000),
        ("income", "500 roz", 13000),
        ("income", "8000", 8000),
        ("family_size", "चार", 4),
        ("family_size", "2 बच्चे 4 लोग", 4),
        ("has_aadhaar", "हाँ", True),
        ("has_bank", "nope", False),
        ("has_ration", "avunu", True),
    ],
)
def test_parse_profile_answer(field, text, expected, content: Content):
    result = parse_profile_answer(field, text, "hi", content)
    if field == "age" and text == "aath saal":
        assert result.error == "field_invalid_age"
    else:
        assert result.error is None
        assert result.value == expected


def test_profile_answer_errors_are_actionable(content: Content):
    age = parse_profile_answer("age", "17", "hi", content)
    assert age.error == "field_invalid_age"
    state = parse_profile_answer("state", "nowhere", "hi", content)
    assert state.error == "not_understood"
    assert state.params["example"]
    work = parse_profile_answer("work_type", "qwerty nonsense", "hi", content)
    assert work.error == "not_understood"
    family = parse_profile_answer("family_size", "25", "hi", content)
    assert family.error == "not_understood"
    assert parse_profile_answer("has_bank", "pata nahi", "hi", content).error == "field_invalid_yesno"
    child_family = parse_profile_answer("family_size", "2 बच्चे 4 लोग", "hi", content)
    assert child_family.extras["children"] == 2


def test_fuzzy_work_and_state_matching(content: Content):
    assert match_state("maharashtr", content)[0] == "MH"
    assert match_state("pune", content)[0] == "MH"  # city alias
    assert match_state("बिहार", content)[0] == "BR"
    assert match_state("nonsense", content) is None
    assert match_work("ghar ka kaam", content) == "domestic_help"
    assert match_work("gharkam", content) == "domestic_help"
    assert match_work("kisaan", content) == "farmer"
    assert match_work("domestic_help", content) == "domestic_help"  # button code
    assert match_work("mystery", content) is None


def test_gender_area_intent_and_topics():
    assert detect_gender("महिला हूँ") == "female"
    assert detect_gender("purush") == "male"
    assert detect_gender("transgender") == "other"
    assert detect_gender("something") is None
    assert detect_area("गाँव में रहता हूँ") == "rural"
    assert detect_area("शहर") == "urban"
    assert detect_area("") is None
    assert detect_benefit_intent("सरकारी योजना से क्या मिलेगा?")
    assert not detect_benefit_intent("आज मौसम कैसा है?")
    assert detect_question_topic("कितना पैसा मिलेगा?") == "amount"
    assert detect_question_topic("कौन से कागज़ चाहिए?") == "documents"
    assert detect_question_topic("कहाँ जाना है?") == "where"
    assert detect_question_topic("यह फ्री है?") == "free"
    assert detect_question_topic("बिल्कुल सामान्य वाक्य") == "other"
    assert looks_like_question("कितना मिलेगा?")
    assert not looks_like_question("धन्यवाद")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("SBIN0001234", "SBIN0001234"),
        ("s b i n 0 0 0 1 2 3 4", "SBIN0001234"),
        ("S B I N zero zero zero one two three four", "SBIN0001234"),
        ("sbin 0001234", "SBIN0001234"),
        ("SBIN1234", None),
        (None, None),
    ],
)
def test_parse_ifsc(text, expected):
    assert parse_ifsc(text) == expected


@pytest.mark.parametrize(
    ("text", "kwargs", "expected"),
    [
        ("1234 5678 9012", {"length": 12}, "123456789012"),
        ("१२३४ ५६७८ ९०१२", {"length": 12}, "123456789012"),
        ("nine eight seven six five four three two one zero", {"length": 10}, "9876543210"),
        ("919876543210", {"length": 10, "phone": True}, "9876543210"),
        ("123", {"length": 12}, None),
        ("12345", {"min_length": 6}, None),
    ],
)
def test_parse_digits_field(text, kwargs, expected):
    assert parse_digits_field(text, **kwargs) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("S U N I T A", "Sunita"),
        ("my name is Sunita Devi", "Sunita Devi"),
        ("मेरा नाम सुनीता देवी है", "सुनीता देवी"),
        ("Sunita 123", None),
        ("A", None),
        (None, None),
    ],
)
def test_parse_name(text, expected):
    assert parse_name(text) == expected


def test_parse_text_and_choice(content: Content):
    assert parse_text("  Kothrud   Pune ") == "Kothrud Pune"
    assert parse_text("12") is None
    options = content.field("gender")["options"]
    assert parse_choice("महिला", options, "hi", content) == "female"
    assert parse_choice("purush", options, "hi", content) == "male"
    assert parse_choice("unknown", options, "hi", content) is None


def test_normalize_text_and_redaction():
    assert normalize_text("  Hello,  123!!  ") == "hello 123"
    assert redact_for_log("123456789012") == "[digits]"
    assert redact_for_log("1234 5678 9012") == "[digits]"
    assert redact_for_log("1 2 3 4 5 6 7 8 9 0 1 2") == "[digits]"
    assert "9876543210" not in redact_for_log("mobile 9 8 7 6 5 4 3 2 1 0")
    assert redact_for_log("otp 123") == "otp [redacted]"
    assert redact_for_log("pin 4567") == "pin [redacted]"
    assert redact_for_log("age 38") == "age 38"
