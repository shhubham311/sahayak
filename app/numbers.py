"""Number handling for speech-first Indian language input.

Speech recognisers return a mix of digits ("38"), Devanagari digits, Hindi
number words ("adtees"), and English words ("thirty eight").  Everything in
this module is deterministic and unit tested.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

# ---------------------------------------------------------------------------
# Unicode digits
# ---------------------------------------------------------------------------
# Speech recognisers emit digits from many scripts (Arabic-Indic, Gurmukhi,
# Gujarati, Kannada, ...), not just the four scripts in the bundled strings.
_DIGIT_TRANSLATION = str.maketrans(
    {
        codepoint: ord(str(unicodedata.decimal(chr(codepoint))))
        for codepoint in range(0x110000)
        if unicodedata.category(chr(codepoint)) == "Nd"
    }
)

_ASCII_DIGIT_RE = re.compile(r"\d+(?:[.,]\d+)?")
_SEPARATED_DIGIT_RE = re.compile(r"(?<!\d)(?:\d[\s\-]?){4,}(?!\d)")


def normalize_digits(text: str) -> str:
    return (text or "").translate(_DIGIT_TRANSLATION)


# ---------------------------------------------------------------------------
# Number vocabulary
# ---------------------------------------------------------------------------
_HINDI = [
    (1, "ek", "एक"), (2, "do", "दो"), (3, "teen", "तीन"), (4, "chaar", "चार"),
    (5, "paanch", "पाँच"), (6, "chhah", "छह"), (7, "saat", "सात"), (8, "aath", "आठ"),
    (9, "nau", "नौ"), (10, "das", "दस"), (11, "gyarah", "ग्यारह"), (12, "barah", "बारह"),
    (13, "terah", "तेरह"), (14, "chaudah", "चौदह"), (15, "pandrah", "पंद्रह"),
    (16, "solah", "सोलह"), (17, "satrah", "सत्रह"), (18, "atharah", "अठारह"),
    (19, "unnis", "उन्नीस"), (20, "bees", "बीस"), (21, "ikkis", "इक्कीस"),
    (22, "baais", "बाईस"), (23, "teis", "तेईस"), (24, "chauvis", "चौबीस"),
    (25, "pacchees", "पच्चीस"), (26, "chhabbis", "छब्बीस"), (27, "sattais", "सत्ताईस"),
    (28, "atthais", "अट्ठाईस"), (29, "unnatis", "उनतीस"), (30, "tees", "तीस"),
    (31, "ikattis", "इकतीस"), (32, "battis", "बत्तीस"), (33, "taintis", "तैंतीस"),
    (34, "chauntis", "चौंतीस"), (35, "paintis", "पैंतीस"), (36, "chhattis", "छत्तीस"),
    (37, "saintis", "सैंतीस"), (38, "adtis", "अड़तीस"), (39, "unntalis", "उनतालीस"),
    (40, "chalis", "चालीस"), (41, "iktalis", "इकतालीस"), (42, "bayalis", "बयालीस"),
    (43, "taintalis", "तैंतालीस"), (44, "chavalis", "चवालीस"), (45, "paintalis", "पैंतालीस"),
    (46, "chhiyalis", "छियालीस"), (47, "saintalis", "सैंतालीस"), (48, "adtalis", "अड़तालीस"),
    (49, "unchas", "उनचास"), (50, "pachas", "पचास"), (51, "ikyavan", "इक्यावन"),
    (52, "bavan", "बावन"), (53, "tirpan", "तिरपन"), (54, "chauvan", "चौवन"),
    (55, "pachpan", "पचपन"), (56, "chhappan", "छप्पन"), (57, "sattavan", "सत्तावन"),
    (58, "atthavan", "अट्ठावन"), (59, "unsath", "उनसठ"), (60, "saath", "साठ"),
    (61, "iksath", "इकसठ"), (62, "basath", "बासठ"), (63, "tirsath", "तिरसठ"),
    (64, "chausath", "चौंसठ"), (65, "paisath", "पैंसठ"), (66, "chhiyasath", "छियासठ"),
    (67, "sarsath", "सड़सठ"), (68, "adsath", "अड़सठ"), (69, "unhattar", "उनहत्तर"),
    (70, "sattar", "सत्तर"), (71, "ikhattar", "इकहत्तर"), (72, "bahattar", "बहत्तर"),
    (73, "tihattar", "तिहत्तर"), (74, "chauhattar", "चौहत्तर"), (75, "pachhattar", "पचहत्तर"),
    (76, "chhihattar", "छिहत्तर"), (77, "satahattar", "सतहत्तर"), (78, "athhattar", "अठहत्तर"),
    (79, "unyasi", "उन्नासी"), (80, "assi", "अस्सी"), (81, "ikyasi", "इक्यासी"),
    (82, "bayasi", "बयासी"), (83, "tirasi", "तिरासी"), (84, "chaurasi", "चौरासी"),
    (85, "pachasi", "पचासी"), (86, "chhiyasi", "छियासी"), (87, "satasi", "सत्तासी"),
    (88, "athasi", "अट्ठासी"), (89, "navasi", "नवासी"), (90, "nabbe", "नब्बे"),
    (91, "ikyanve", "इक्यानवे"), (92, "banve", "बानवे"), (93, "tiranve", "तिरानवे"),
    (94, "chauranve", "चौरानवे"), (95, "pachanve", "पचानवे"), (96, "chhiyanve", "छियानवे"),
    (97, "sattanve", "सत्तानवे"), (98, "atthanve", "अट्ठानवे"), (99, "ninyanve", "निन्यानवे"),
    (100, "sau", "सौ"),
]

_MARATHI = [
    (1, "ek", "एक"), (2, "don", "दोन"), (3, "teen", "तीन"), (4, "char", "चार"),
    (5, "paach", "पाच"), (6, "saha", "सहा"), (7, "saat", "सात"), (8, "aath", "आठ"),
    (9, "nau", "नऊ"), (10, "daha", "दहा"), (11, "akra", "अकरा"), (12, "bara", "बारा"),
    (13, "tera", "तेरा"), (14, "chauda", "चौदा"), (15, "pandhra", "पंधरा"),
    (16, "sola", "सोळा"), (17, "satra", "सतरा"), (18, "athra", "अठरा"),
    (19, "ekonis", "एकोणीस"), (20, "vees", "वीस"), (21, "ekvis", "एकवीस"),
    (22, "bavis", "बावीस"), (23, "tevis", "तेवीस"), (24, "chovis", "चोवीस"),
    (25, "pachvis", "पंचवीस"), (26, "savvis", "सव्वीस"), (27, "sattavis", "सत्तावीस"),
    (28, "atthavis", "अठ्ठावीस"), (29, "ekonatis", "एकोणतीस"), (30, "tis", "तीस"),
    (35, "pastis", "पस्तीस"), (36, "chhattis", "छत्तीस"), (38, "adtis", "अडतीस"),
    (40, "chalis", "चाळीस"), (45, "panchechalis", "पंचेचाळीस"), (50, "pannas", "पन्नास"),
    (55, "panchavann", "पंचावन्न"), (60, "saath", "साठ"), (65, "pasasht", "पासष्ट"),
    (70, "sattar", "सत्तर"), (75, "panchyahattar", "पंच्याहत्तर"), (80, "ainshi", "ऐंशी"),
    (90, "navvad", "नव्वद"), (100, "shambhar", "शंभर"),
]

_BENGALI = [
    (1, "ek", "এক"), (2, "dui", "দুই"), (3, "tin", "তিন"), (4, "char", "চার"),
    (5, "panch", "পাঁচ"), (6, "choy", "ছয়"), (7, "saat", "সাত"), (8, "aat", "আট"),
    (9, "noy", "নয়"), (10, "dosh", "দশ"), (11, "egaro", "এগারো"), (12, "baro", "বারো"),
    (13, "tero", "তেরো"), (14, "chouddo", "চৌদ্দ"), (15, "ponero", "পনেরো"),
    (16, "sholo", "ষোল"), (17, "shotero", "সতেরো"), (18, "atharo", "আঠারো"),
    (19, "unish", "উনিশ"), (20, "bish", "বিশ"), (21, "ekush", "একুশ"),
    (22, "bais", "বাইশ"), (23, "teish", "তেইশ"), (24, "chobbish", "চব্বিশ"),
    (25, "ponchish", "পঁচিশ"), (26, "chhabbish", "ছাব্বিশ"), (27, "shatash", "সাতাশ"),
    (28, "atash", "আটাশ"), (29, "untrish", "ঊনত্রিশ"), (30, "trish", "ত্রিশ"),
    (35, "paintirish", "পঁয়ত্রিশ"), (40, "chollish", "চল্লিশ"), (45, "paintallish", "পঁয়তাল্লিশ"),
    (50, "ponchash", "পঞ্চাশ"), (55, "ponchanno", "পঞ্চান্ন"), (60, "shat", "ষাট"),
    (65, "poyshottti", "পঁয়ষট্টি"), (70, "sottor", "সত্তর"), (75, "ponchattor", "পঁচাত্তর"),
    (80, "ashi", "আশি"), (90, "nobboi", "নব্বই"), (100, "eksho", "একশ"),
]

_TAMIL = [
    (1, "onru", "ஒன்று"), (2, "irandu", "இரண்டு"), (3, "moonru", "மூன்று"),
    (4, "naangu", "நான்கு"), (5, "aindhu", "ஐந்து"), (6, "aaru", "ஆறு"),
    (7, "ezhu", "ஏழு"), (8, "ettu", "எட்டு"), (9, "onbadhu", "ஒன்பது"),
    (10, "pathu", "பத்து"), (11, "pathinonru", "பதினொன்று"), (12, "pannirandu", "பன்னிரண்டு"),
    (13, "pathimoonru", "பதிமூன்று"), (14, "pathinaangu", "பதினான்கு"),
    (15, "pathinaindhu", "பதினைந்து"), (16, "pathinaaru", "பதினாறு"),
    (17, "pathinezhu", "பதினேழு"), (18, "pathinettu", "பதினெட்டு"),
    (19, "pathonbadhu", "பத்தொன்பது"), (20, "irubadhu", "இருபது"),
    (25, "irubathaindhu", "இருபத்தைந்து"), (30, "muppadhu", "முப்பது"),
    (35, "muppathaindhu", "முப்பத்தைந்து"), (40, "naarpadhu", "நாற்பது"),
    (45, "naarpathaindhu", "நாற்பத்தைந்து"), (50, "aimbadhu", "ஐம்பது"),
    (55, "aimbathaindhu", "ஐம்பத்தைந்து"), (60, "arupadhu", "அறுபது"),
    (65, "arupathaindhu", "அறுபத்தைந்து"), (70, "ezhubadhu", "எழுபது"),
    (75, "ezhubathaindhu", "எழுபத்தைந்து"), (80, "enbadhu", "எண்பது"),
    (90, "thonnooRu", "தொண்ணூறு"), (100, "nooRu", "நூறு"),
]

_TELUGU = [
    (1, "okati", "ఒకటి"), (2, "rendu", "రెండు"), (3, "moodu", "మూడు"),
    (4, "naalugu", "నాలుగు"), (5, "aidu", "ఐదు"), (6, "aaru", "ఆరు"),
    (7, "edu", "ఏడు"), (8, "enimidi", "ఎనిమిది"), (9, "tommidi", "తొమ్మిది"),
    (10, "padi", "పది"), (11, "padakondi", "పదకొండు"), (12, "pannendu", "పన్నెండు"),
    (13, "padamoodu", "పదమూడు"), (14, "padnaalugu", "పద్నాలుగు"),
    (15, "padihenu", "పదిహేను"), (16, "padahaaru", "పదహారు"),
    (17, "padihedu", "పదిహేడు"), (18, "paddenimidi", "పద్దెనిమిది"),
    (19, "pantommidi", "పంతొమ్మిది"), (20, "iravai", "ఇరవై"),
    (30, "muppai", "ముప్పై"), (40, "nalabhai", "నలభై"), (50, "yaabhai", "యాభై"),
    (60, "aravai", "అరవై"), (70, "debbai", "డెబ్బై"), (80, "enabhai", "ఎనభై"),
    (90, "tombhai", "తొంభై"), (100, "vanda", "వంద"),
]

_ENGLISH = [
    (0, "zero", "oh"), (1, "one", "first"), (2, "two", "second"), (3, "three", "third"),
    (4, "four", "fourth"), (5, "five", "fifth"), (6, "six", "sixth"), (7, "seven", "seventh"),
    (8, "eight", "eighth"), (9, "nine", "ninth"), (10, "ten", "tenth"),
    (11, "eleven", "eleventh"), (12, "twelve", "twelfth"), (13, "thirteen", "thirteenth"),
    (14, "fourteen", "fourteenth"), (15, "fifteen", "fifteenth"), (16, "sixteen", "sixteenth"),
    (17, "seventeen", "seventeenth"), (18, "eighteen", "eighteenth"), (19, "nineteen", "nineteenth"),
    (20, "twenty", "twentieth"), (30, "thirty", "thirtieth"), (40, "forty", "fortieth"),
    (50, "fifty", "fiftieth"), (60, "sixty", "sixtieth"), (70, "seventy", "seventieth"),
    (80, "eighty", "eightieth"), (90, "ninety", "ninetieth"), (100, "hundred", "hundredth"),
]

NUMBER_WORDS: dict[str, int | float] = {}
for _group in (_HINDI, _MARATHI, _BENGALI, _TAMIL, _TELUGU, _ENGLISH):
    for _value, _latin, _native in _group:
        NUMBER_WORDS.setdefault(_latin, _value)
        NUMBER_WORDS.setdefault(_native, _value)

# Frequent alternate spellings seen from speech recognition.
NUMBER_WORDS.update(
    {
        "hazaar": 1000, "hazar": 1000, "hajar": 1000, "hajaar": 1000,
        "thousand": 1000, "k": 1000, "lakh": 100000, "lac": 100000,
        "सौ": 100, "शत": 100, "हज़ार": 1000, "हजार": 1000, "लाख": 100000,
        "adtees": 38, "aadtees": 38,
        "sau": 100, "hundred": 100, "sho": 100, "shambhar": 100,
        "dhed": 1.5, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5,
        "sava": 1.25, "sawa": 1.25, "aadha": 0.5, "adha": 0.5,
        "pav": 0.25, "paav": 0.25, "paune": -0.25,
    }
)

_MULTIPLIERS = {"hazaar", "hazar", "hajar", "hajaar", "thousand", "k", "lakh", "lac", "sau", "hundred", "sho", "shambhar", "सौ", "शत", "हज़ार", "हजार", "लाख"}
_MULTIPLIER_VALUES = {
    "hazaar": 1000, "hazar": 1000, "hajar": 1000, "hajaar": 1000,
    "thousand": 1000, "k": 1000, "lakh": 100000, "lac": 100000,
    "सौ": 100, "शत": 100, "हज़ार": 1000, "हजार": 1000, "लाख": 100000,
    "sau": 100, "hundred": 100, "sho": 100, "shambhar": 100,
}
_MULTIPLIER_TAIL_RE = re.compile(r"\s*(k|thousand|hazaar|hazar|hajar|hajaar|lakh|lac|sau|hundred|sho|shambhar|सौ|शत|हज़ार|हजार|लाख)(?![A-Za-z0-9])")
_FRACTIONS = {"dhed": 1.5, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5, "sava": 1.25, "sawa": 1.25, "aadha": 0.5, "adha": 0.5, "pav": 0.25, "paav": 0.25}

DIGIT_WORDS: dict[str, int] = {
    # Hindi / Hinglish
    "shunya": 0, "zero": 0, "ek": 1, "do": 2, "teen": 3, "chaar": 4, "char": 4,
    "paanch": 5, "panch": 5, "chhah": 6, "chhe": 6, "chhah": 6, "saat": 7, "sat": 7,
    "aath": 8, "aat": 8, "nau": 9, "noy": 9,
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "oh": 0,
    # Marathi
    "don": 2, "paach": 5, "saha": 6,
    # Bengali
    "dui": 2, "tin": 3, "choy": 6,
    # Tamil
    "onru": 1, "irandu": 2, "moonru": 3, "naangu": 4, "aindhu": 5, "aaru": 6,
    "ezhu": 7, "ettu": 8, "onbadhu": 9,
    # Telugu
    "okati": 1, "rendu": 2, "moodu": 3, "naalugu": 4, "aidu": 5, "edu": 7,
    "enimidi": 8, "tommidi": 9,
    # Devanagari
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "छह": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "दोन": 2, "पाच": 5, "सहा": 6, "नऊ": 9,
    # Bengali script
    "শূন্য": 0, "এক": 1, "দুই": 2, "তিন": 3, "চার": 4, "পাঁচ": 5, "ছয়": 6,
    "সাত": 7, "আট": 8, "নয়": 9,
    # Tamil script
    "பூஜ்யம்": 0, "ஒன்று": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5,
    "ஆறு": 6, "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9,
    # Telugu script
    "సున్నా": 0, "ఒకటి": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5,
    "ఆరు": 6, "ఏడు": 7, "ఎనిమిది": 8, "తొమ్మిది": 9,
}

_WORD_RE = re.compile(r"[A-Za-z\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F]+")


def _tokens(text: str) -> list[str]:
    return _WORD_RE.findall(normalize_digits(text).lower())


def parse_number(text: str, *, allow_float: bool = False) -> int | float | None:
    """Parse the first plausible number, including Indian multipliers."""
    if not text:
        return None
    raw = normalize_digits(text).lower().replace(",", "")
    match = _ASCII_DIGIT_RE.search(raw)
    if match:
        number_text = match.group(0).replace(",", "")
        try:
            value = float(number_text) if "." in number_text else int(number_text)
        except ValueError:
            value = None
        if value is not None:
            tail = raw[match.end(): match.end() + 14]
            multiplier_match = _MULTIPLIER_TAIL_RE.match(tail)
            if multiplier_match:
                value *= _MULTIPLIER_VALUES[multiplier_match.group(1)]
            return float(value) if allow_float else int(round(value))

    tokens = _tokens(raw)
    if not tokens:
        return None

    total: float = 0.0
    current: float | None = None
    found = False

    for token in tokens:
        if token in _FRACTIONS:
            if current is None:
                current = _FRACTIONS[token]
            else:
                current += _FRACTIONS[token]
            found = True
            continue
        if token in _MULTIPLIERS:
            if current is None:
                current = 1.0
            current *= _MULTIPLIER_VALUES[token]
            total += current
            current = None
            found = True
            continue
        if token in NUMBER_WORDS:
            value = float(NUMBER_WORDS[token])
            if current is None:
                current = value
            elif current >= 20 and current % 10 == 0 and 1 <= value < 10:
                current += value
            elif value >= 10 and current < 10:
                current = current * 100 + value
            else:
                total += current
                current = value
            found = True
            continue
        # A non-number word ends the current number phrase.  Return what we
        # have rather than accidentally combining unrelated numbers.
        if found:
            break

    total += current or 0
    if not found:
        return None
    if total <= 0:
        return 0
    return total if allow_float else int(round(total))


_NUMBER_PHRASE_RE = re.compile(
    r"\d+(?:[.,]\d+)?(?:\s*(?:k|thousand|hazaar|hazar|hajaar|lakh|lac|sau|hundred|sho|shambhar|सौ|शत|हज़ार|हजार|लाख))?"
    r"|[A-Za-z\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F]+(?:\s+[A-Za-z\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F]+)*"
)


def parse_all_numbers(text: str) -> list[int | float]:
    """Return each number phrase in order.  Used for family questions."""
    values: list[int | float] = []
    for match in _NUMBER_PHRASE_RE.finditer(normalize_digits(text)):
        value = parse_number(match.group(0), allow_float=True)
        if value is not None:
            values.append(value)
    return values


def extract_digits(text: str) -> str:
    """Extract a digit string from spoken groups or digit words."""
    raw = normalize_digits(text or "")
    # Prefer groups of at least four digits (Aadhaar, phone, account).  This
    # avoids treating an age spoken in the same sentence as an account digit.
    groups = _SEPARATED_DIGIT_RE.findall(raw)
    if groups:
        joined = "".join(re.sub(r"\D", "", group) for group in groups)
        if len(joined) >= 4:
            return joined
    digits = re.sub(r"\D", "", raw)
    if len(digits) >= 4:
        return digits

    spelled: list[str] = []
    for token in _tokens(raw):
        if token in DIGIT_WORDS:
            spelled.append(str(DIGIT_WORDS[token]))
    return "".join(spelled)


def group_digits(value: str, size: int = 4) -> str:
    digits = re.sub(r"\D", "", value or "")
    return " ".join(digits[i : i + size] for i in range(0, len(digits), size))


def speak_digits(value: str, size: int = 4) -> str:
    """Read digits individually, pausing every four digits for TTS."""
    digits = re.sub(r"\D", "", value or "")
    groups = [digits[i : i + size] for i in range(0, len(digits), size)]
    return ", ".join(" ".join(group) for group in groups if group)


def mask_number(value: str, kind: str = "account") -> str:
    digits = re.sub(r"\D", "", value or "")
    if not digits:
        return ""
    if kind == "aadhaar":
        return f"XXXX XXXX {digits[-4:]}"
    if kind == "phone":
        return f"XXXXXX {digits[-4:]}"
    masked_count = max(0, len(digits) - 4)
    first_group = masked_count % 4
    groups: list[str] = []
    if first_group:
        groups.append("X" * first_group)
    groups.extend(["XXXX"] * (masked_count // 4))
    groups.append(digits[-4:])
    return " ".join(groups)


def digits_valid(value: str, *, length: int | None = None, min_length: int = 4, max_length: int = 18) -> bool:
    digits = re.sub(r"\D", "", value or "")
    if length is not None:
        return len(digits) == length
    return min_length <= len(digits) <= max_length


def strip_phone_prefix(digits: str) -> str:
    digits = re.sub(r"\D", "", digits or "")
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


def parse_float(text: str) -> float | None:
    value = parse_number(text, allow_float=True)
    if value is None:
        return None
    return float(value)


def format_percent(value: float) -> str:
    return f"{round(value * 100)}%"


# ---------------------------------------------------------------------------
# Spoken output
# ---------------------------------------------------------------------------
# TTS voices need one script per utterance.  Mixing Devanagari prose with
# romanised number words ("do lakh rupaye") makes Hindi voices read gibberish,
# so amounts are expanded into words in the language's own script instead.
_NATIVE_WORDS: dict[str, dict[int, str]] = {
    "hi": {value: native for value, _latin, native in _HINDI},
    "mr": {value: native for value, _latin, native in _MARATHI},
    "bn": {value: native for value, _latin, native in _BENGALI},
    "ta": {value: native for value, _latin, native in _TAMIL},
    "te": {value: native for value, _latin, native in _TELUGU},
    "en": {value: latin for value, latin, _native in _ENGLISH},
}

_UNITS: dict[str, dict[str, str]] = {
    "en": {"hundred": "hundred", "thousand": "thousand", "lakh": "lakh", "crore": "crore", "rupee": "rupees"},
    "hi": {"hundred": "सौ", "thousand": "हज़ार", "lakh": "लाख", "crore": "करोड़", "rupee": "रुपये"},
    "mr": {"hundred": "शंभर", "thousand": "हजार", "lakh": "लाख", "crore": "कोटी", "rupee": "रुपये"},
    "bn": {"hundred": "শত", "thousand": "হাজার", "lakh": "লাখ", "crore": "কোটি", "rupee": "টাকা"},
    "ta": {"hundred": "நூறு", "thousand": "ஆயிரம்", "lakh": "லட்சம்", "crore": "கோடி", "rupee": "ரூபாய்"},
    "te": {"hundred": "వంద", "thousand": "వేయి", "lakh": "లక్ష", "crore": "కోటి", "rupee": "రూపాయలు"},
}

_AMOUNT_RE = re.compile(r"₹\s*([\d,]+(?:\.\d+)?)")


def _under_hundred(value: int, lang: str) -> str:
    words = _NATIVE_WORDS.get(lang, _NATIVE_WORDS["en"])
    if value in words:
        return words[value]
    tens, ones = (value // 10) * 10, value % 10
    if tens in words and ones in words:
        return f"{words[tens]} {words[ones]}"
    return str(value)


def number_to_words(value: int | float, lang: str = "hi") -> str:
    """Render a number as words in the language's own script (Indian scale)."""
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return str(value)
    lang = lang if lang in _NATIVE_WORDS else "en"
    units = _UNITS[lang]
    if number < 100:
        return _under_hundred(number, lang)
    for size, unit in ((10_000_000, "crore"), (100_000, "lakh"), (1_000, "thousand")):
        if number >= size:
            count, rest = divmod(number, size)
            head = f"{_under_hundred(count, lang)} {units[unit]}"
            return f"{head} {number_to_words(rest, lang)}".strip() if rest else head
    count, rest = divmod(number, 100)
    head = f"{_under_hundred(count, lang)} {units['hundred']}"
    return f"{head} {number_to_words(rest, lang)}".strip() if rest else head


def amount_to_speech(text: str, lang: str = "hi") -> str:
    """Expand ₹ amounts in localized text so TTS gets a single, clean script."""
    lang = lang if lang in _UNITS else "hi"
    currency = _UNITS[lang]["rupee"]

    def replace(match: re.Match[str]) -> str:
        raw = match.group(1).replace(",", "")
        number = float(raw) if "." in raw else int(raw)
        if number == int(number):
            number = int(number)
        return f"{number_to_words(number, lang)} {currency}"

    return _AMOUNT_RE.sub(replace, text or "")


def is_affirmative_words(words: Iterable[str]) -> bool:
    return any(word in {"yes", "haan", "han", "ha", "ho", "hoy", "aam", "avunu"} for word in words)
