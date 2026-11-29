"""Number handling: Unicode digits, Hindi words, grouping and masking."""

from __future__ import annotations

import pytest

from app.numbers import (
    DIGIT_WORDS,
    amount_to_speech,
    digits_valid,
    extract_digits,
    format_percent,
    group_digits,
    is_affirmative_words,
    mask_number,
    normalize_digits,
    number_to_words,
    parse_all_numbers,
    parse_float,
    parse_number,
    speak_digits,
    strip_phone_prefix,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("०१२३४५६७८९", "0123456789"),
        ("০১২৩৪৫৬৭৮৯", "0123456789"),
        ("௦௧௨௩௪௫௬௭௮௯", "0123456789"),
        ("౦౧౨౩౪౫౬౭౮౯", "0123456789"),
        ("١٢٣٤٥٦٧٨٩٠", "1234567890"),
        ("૧૨૩૪", "1234"),
        ("೧೨೩೪", "1234"),
        ("൧൨൩൪", "1234"),
        ("੧੨੩੪", "1234"),
        ("Aadhaar १२३४ and ১২৩৪", "Aadhaar 1234 and 1234"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_digits_across_scripts(text, expected):
    assert normalize_digits(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("bees", 20),
        ("चालीस", 40),
        ("adtees", 38),  # ASR spelling called out in the module docstring
        ("अड़तीस", 38),
        ("paanch sau", 500),
        ("आठ सौ", 800),
        ("aath hazaar", 8000),
        ("दो लाख", 200000),
        ("do lakh", 200000),
        ("sau", 100),
        ("unknown number", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_number_hindi_words(text, expected):
    assert parse_number(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("38", 38),
        ("४५", 45),
        ("1,23,456", 123456),
        ("8 k", 8000),
        ("8 sau", 800),
        ("8 hundred", 800),
        ("८ सौ", 800),
        ("2 lakh", 200000),
        ("12.6", 13),
    ],
)
def test_parse_number_digits_and_multipliers(text, expected):
    assert parse_number(text) == expected


def test_parse_number_validation_and_fractions():
    assert parse_number("18") == 18
    assert parse_number("0") == 0
    assert parse_number("3.5", allow_float=True) == 3.5
    assert parse_float("2.5") == 2.5
    assert parse_number("12.5", allow_float=True) == 12.5
    assert parse_float("not a number") is None
    assert parse_number("sau baat") == 100  # stops at an unrelated word


def test_parse_all_numbers_in_order():
    assert parse_all_numbers("2 बच्चे और 4 लोग") == [2, 4]
    assert parse_all_numbers("3, 5 and 7") == [3, 5, 7]
    assert parse_all_numbers("no numbers here") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1234 5678 9012", "123456789012"),
        ("१२३४ ५६७८ ९०१२", "123456789012"),
        ("9823-4567-8901", "982345678901"),
        ("my age is 38 and phone is 98765 43210", "9876543210"),
        ("nine eight seven six five four three two one zero", "9876543210"),
        ("chhah", "6"),
        ("", ""),
    ],
)
def test_extract_digits(text, expected):
    assert extract_digits(text) == expected


def test_group_and_speak_digits():
    assert group_digits("123456789012") == "1234 5678 9012"
    assert group_digits("12-34 5678") == "1234 5678"
    assert group_digits("", 3) == ""
    assert speak_digits("123456789012") == "1 2 3 4, 5 6 7 8, 9 0 1 2"
    assert speak_digits("1234567", 3) == "1 2 3, 4 5 6, 7"
    assert speak_digits("") == ""


def test_mask_number_keeps_last_four_only():
    assert mask_number("123456789012", "aadhaar") == "XXXX XXXX 9012"
    assert mask_number("9876543210", "phone") == "XXXXXX 3210"
    # Account masks must keep the hidden placeholder groups, not drop them.
    assert mask_number("123456789012") == "XXXX XXXX 9012"
    assert mask_number("123456") == "XX 3456"
    assert mask_number("12") == "12"
    assert mask_number("") == ""


def test_digit_validation_and_phone_prefix():
    assert digits_valid("1234", length=4)
    assert not digits_valid("123", length=4)
    assert digits_valid("123456789012")
    assert not digits_valid("123")
    assert not digits_valid("1" * 19)
    assert strip_phone_prefix("919876543210") == "9876543210"
    assert strip_phone_prefix("09876543210") == "9876543210"
    assert strip_phone_prefix("9876543210") == "9876543210"


def test_small_number_helpers():
    assert format_percent(0.126) == "13%"
    assert is_affirmative_words(["haan"])
    assert not is_affirmative_words(["nahi"])
    assert DIGIT_WORDS["nau"] == 9


@pytest.mark.parametrize(
    ("value", "lang", "expected"),
    [
        (38, "hi", "अड़तीस"),
        (436, "hi", "चार सौ छत्तीस"),
        (200000, "hi", "दो लाख"),
        (3000, "hi", "तीन हज़ार"),
        (15000, "hi", "पंद्रह हज़ार"),
        (500000, "en", "five lakh"),
    ],
)
def test_number_to_words_uses_native_script(value, lang, expected):
    assert number_to_words(value, lang) == expected


def test_amount_to_speech_stays_in_one_script():
    spoken = amount_to_speech("₹2,00,000 तक दुर्घटना बीमा", "hi")
    assert spoken == "दो लाख रुपये तक दुर्घटना बीमा"
    assert "lakh" not in spoken and "rupaye" not in spoken
    assert amount_to_speech("₹5,00,000 every year", "en") == "five lakh rupees every year"
