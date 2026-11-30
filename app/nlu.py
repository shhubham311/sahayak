"""Deterministic language understanding for the voice flow.

This module deliberately favours predictable parsing over cleverness: every
interpretation is confirmed before it is saved, and the assistant can always
fall back to tap buttons or a keypad.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from .content import Content
from .numbers import (
    DIGIT_WORDS,
    extract_digits,
    normalize_digits,
    parse_all_numbers,
    parse_number,
    strip_phone_prefix,
)

# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------
_LANG_NAMES = {
    "en": ["english", "english mein", "in english", "अंग्रेज़ी", "अंग्रेजी", "इंग्रजी", "आंग्ल"],
    "hi": ["hindi", "hindee", "हिंदी", "हिन्दी"],
    "mr": ["marathi", "marāṭhī", "marathi mein", "मराठी"],
    "bn": ["bengali", "bangla", "বাংলা", "बंगाली", "बांग्ला"],
    "ta": ["tamil", "தமிழ்", "तमिल"],
    "te": ["telugu", "తెలుగు", "तेलुगु"],
}

_MR_SCRIPT_MARKERS = re.compile(
    r"(आहे|आहेत|काय|किती|मला|माझ|तुमच|तुम्ही|करता|करते|नाही|होय|कुठे|कसे|कशी|पण|आणि|खूप|बरं|सांगा|ऐका|हळू|पुन्हा|माहीत|नको|राहता|वय|वर्षे|घरकाम|शेती|मजुरी|रेशन|पैसे|अर्ज|कागदपत्रे)"
)
_HI_SCRIPT_MARKERS = re.compile(
    r"(है|हैं|क्या|कितना|कितनी|मुझे|मेरा|मेरी|आप|आपका|करता|करती|नहीं|हाँ|कहाँ|कैसे|लेकिन|और|बहुत|बताइए|सुनिए|फिर|पता|रहता|उम्र|साल|घर|खेती|मज़दूरी|राशि|पैसा|आवेदन|कागज़|भाई|बहन)"
)

_LATIN_MARKERS = {
    "en": {
        "the", "is", "are", "was", "were", "am", "be", "been", "being", "what", "how",
        "where", "when", "why", "who", "my", "your", "our", "their", "this", "that",
        "these", "those", "please", "can", "could", "would", "should", "understand",
        "explain", "explanation", "meaning", "mean", "means", "tell", "show", "need",
        "want", "have", "has", "with", "from", "about", "english", "i", "we", "they",
        "he", "she", "it", "do", "does", "did", "new", "latest", "free", "yes", "no",
    },
    "mr": {"aahe", "ahet", "kay", "kiti", "mala", "majha", "majhi", "tumhi", "tumcha", "karta", "karte", "nahi", "hoy", "kuthe", "kase", "kashi", "pan", "ani", "khup", "sanga", "aika", "halu", "punha", "mahit", "nako", "rahta", "varsha", "gharkam", "sheti", "majuri", "rasan", "paise", "arj", "kagad", "zop", "karto", "bara"},
    "hi": {"hai", "hain", "kya", "kitna", "kitni", "mujhe", "mera", "meri", "aap", "aapka", "karta", "karti", "nahin", "haan", "kahan", "kaise", "lekin", "aur", "bahut", "bataiye", "suniye", "phir", "pata", "rahta", "umar", "saal", "ghar", "kheti", "mazdoori", "paisa", "aavedan", "bhai", "behen", "batao", "karo"},
    "bn": {"ami", "apnar", "apni", "kemon", "ache", "achen", "bolun", "taka", "kaj", "barir", "boyosh", "koto", "jemon", "hyan", "dhonnobad", "ekhon", "kothay", "kivabe", "kichu", "aro", "mase", "hajar", "chollish", "koren", "thaken"},
    "ta": {"naan", "ungal", "ungalukku", "enna", "epdi", "eppadi", "illai", "aam", "vanakkam", "nandri", "veettu", "velai", "vayasu", "maadham", "evvalavu", "ethanai", "sollunga", "kekkiren", "puriyala", "konjam", "meendum", "seigireergal", "vasikkireergal"},
    "te": {"nenu", "mee", "enti", "ela", "ledu", "avunu", "namaskaram", "dhanyavadalu", "inti", "pani", "vayasu", "nela", "entha", "enthamandi", "cheppandi", "vinutunnanu", "artham", "konchem", "malli", "chestaru", "untaru"},
}

_SWITCH_WORDS = re.compile(
    r"(bolo|bol|boliye|bolein|bolun|bolu|mein|me\b|bhasha|bhaasha|speak|talk|change|switch|पेसु|பேசு|மாற்று|మాట్లాడు|మార్చు|বলুন|বল|भाषा|बोल|बोलो|बोलू|बदलो)"
)


def _script(text: str) -> str | None:
    if re.search(r"[\u0980-\u09FF]", text):
        return "bn"
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0C00-\u0C7F]", text):
        return "te"
    if re.search(r"[\u0900-\u097F]", text):
        return "devanagari"
    return None


def detect_language(text: str, current: str = "hi") -> tuple[str, float]:
    text = text or ""
    script = _script(text)
    if script in {"bn", "ta", "te"}:
        return script, 0.95
    if script == "devanagari":
        mr_score = len(_MR_SCRIPT_MARKERS.findall(text))
        hi_score = len(_HI_SCRIPT_MARKERS.findall(text))
        if mr_score > hi_score:
            return "mr", 0.85
        if hi_score > mr_score:
            return "hi", 0.85
        return current if current in {"hi", "mr"} else "hi", 0.6

    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    scores = {lang: len(tokens & markers) for lang, markers in _LATIN_MARKERS.items()}
    en_score = scores.get("en", 0)
    indic_scores = {lang: scores.get(lang, 0) for lang in ("hi", "mr", "bn", "ta", "te")}
    indic_lang, indic_score = max(indic_scores.items(), key=lambda item: item[1])

    # English wins only when its function words clearly dominate.  Hinglish
    # shares many nouns with English, so an Indic marker always breaks ties.
    if en_score >= 3 and en_score > indic_score:
        return "en", 0.85
    if en_score == 2 and en_score > indic_score:
        return "en", 0.75

    best_lang, best_score = indic_lang, indic_score
    if best_score >= 2:
        return best_lang, 0.75
    if best_score == 1 and best_lang != "hi":
        return best_lang, 0.65
    return current if current in _LANG_NAMES else "en", 0.5


def detect_language_request(text: str) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    token = re.match(r"^lang:([a-z]{2})$", text.lower())
    if token and token.group(1) in _LANG_NAMES:
        return token.group(1)
    lowered = text.lower()
    if "nadu" in lowered or "nādu" in lowered or "नाडु" in lowered:
        return None
    for lang, names in _LANG_NAMES.items():
        for name in names:
            if name in lowered:
                # A bare language name, or a phrase containing a switch verb.
                if len(lowered.split()) <= 4 or _SWITCH_WORDS.search(lowered):
                    return lang
    return None


# ---------------------------------------------------------------------------
# Commands and yes/no
# ---------------------------------------------------------------------------
_COMMAND_PHRASES = {
    "repeat": ["dobara", "dobara bolo", "phir bolo", "phir se bolo", "repeat", "again", "punha", "punha sanga", "abar", "tirumba", "malli", "फिर बोलो", "दोबारा", "पुन्हा", "আবার", "மீண்டும்", "మళ్లీ"],
    "slower": ["dheere", "dhire", "dheere bolo", "slow", "slowly", "halu", "aste", "धीरे", "हळू", "ধীরে", "மெதுவாக", "నెమ్మదిగా"],
    "meaning": ["matlab", "matlab kya", "iska matlab", "samajh nahi", "samjha nahi", "meaning", "arth", "अर्थ", "मतलब", "समझ नहीं", "म्हणजे", "মানে", "பொருள்", "అర్థం"],
    "back": ["peeche", "pichhe", "piche", "wapas", "back", "maghe", "पीछे", "वापस", "मागे", "পিছনে", "பின்னால்", "వెనుక"],
    "stop": ["ruko", "ruk", "ruk jao", "bas", "stop", "thamba", "रुको", "बस", "थांबा", "থামুন", "நிறுத்து", "ఆపు"],
    "help": ["madad", "help", "sahayata", "sahay", "मदद", "मदत", "সাহায্য", "உதவி", "సహాయం"],
    "spell": ["spell", "spell karo", "akshar", "aksar", "letter", "अक्षर", "অক্ষর", "எழுத்து", "అక్షరం"],
    "keypad": ["keypad", "number pad", "numbers", "कीपैड", "कीपॅड", "কীপ্যাড", "கீபேடு", "కీప్యాడ్"],
    "more": ["aur batao", "aur bata", "agla", "agla batao", "next", "more", "ajun sanga", "आगे", "अगला", "पुढे", "और बताओ", "अजून सांगा", "আরও", "পরে", "மேலும்", "ఇంకా", "తర్వాత"],
    "apply": ["apply", "apply karo", "aavedan", "aavedan karo", "form bharo", "form bhar", "form", "आवेदन", "अर्ज", "फॉर्म", "আবেদন", "விண்ணப்ப", "దరఖాస్తు"],
    "submit": ["submit", "jama", "jama karo", "जमा", "জমা", "சமர்ப்பி", "సమర్పించు"],
    "scan": ["scan", "photo", "camera", "फोटो", "कैमरा", "স্ক্যান", "புகைப்படம்", "ఫోటో"],
    "guide": ["guide", "form guide", "गाइड", "गाईड", "கையேடு", "గైడ్"],
    "bye": ["bye", "khatam", "bas karo", "nahi chahiye", "no more", "बस करो", "खत्म", "শেষ", "முடி", "ముగించు"],
    "start": ["shuru", "start", "naya shuru", "phir se", "शुरू", "नया", "সুরু", "தொடங்கு", "ప్రారంభ"],
    "privacy": ["privacy", "earphone", "गोपनीयता", "இயர்போன்", "ఈయర్ఫోన్"],
    "otp": ["otp", "pin", "password", "पिन", "ওটিপি", "பின்", "పిన్"],
    "free": ["free", "fees", "paisa", "paise", "फ्री", "पैसा", "पैसे", "ফ্রি", "টাকা", "இலவசம்", "ఉచితం"],
    "language": ["bhasha", "language", "भाषा", "ভাষা", "மொழி", "భాష"],
    "updates": [
        "nayi yojana", "nayi yojna", "naya scheme", "naye scheme", "new scheme", "new schemes",
        "latest scheme", "latest schemes", "latest update", "latest news", "scheme update", "refresh",
        "taaza jankari", "tazi jankari", "naveen yojana", "kya naya", "kuch naya",
        "नई योजना", "नयी योजना", "नया योजना", "नई योजनाएँ", "ताज़ा जानकारी", "ताजा जानकारी",
        "नवीन योजना", "कुछ नया", "अपडेट",
        "নতুন প্রকল্প", "নতুন যোজনা", "সর্বশেষ তথ্য", "আপডেট",
        "புதிய திட்டம்", "புதிய திட்டங்கள்", "சமீபத்திய தகவல்", "புதுப்பிப்பு",
        "కొత్త పథకం", "కొత్త పథకాలు", "తాజా సమాచారం", "అప్‌డేట్",
    ],
}


def normalize_text(text: str) -> str:
    text = normalize_digits(text or "").lower()
    text = re.sub(r"[^\w\s\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def detect_command(text: str) -> str | None:
    normalized = normalize_text(text)
    if not normalized:
        return None
    # Longest phrases first so "form bharo" beats "form".
    for intent, phrases in _COMMAND_PHRASES.items():
        for phrase in sorted(phrases, key=len, reverse=True):
            if re.search(rf"(?<![\w]){re.escape(phrase)}(?![\w])", normalized):
                return intent
    return None


_YES = {
    "yes", "yeah", "yep", "haan", "han", "ha", "haan ji", "han ji", "ji haan", "bilkul", "zaroor",
    "theek hai", "thik hai", "sahi hai", "sahi", "ok", "okay", "correct", "hoy", "hoye", "barobar",
    "hyan", "aam", "aama", "sari", "avunu", "sare", "हाँ", "हां", "जी हाँ", "बिल्कुल", "ठीक", "ठीक है",
    "सही", "सही है", "होय", "बरोबर", "হ্যাঁ", "ঠিক", "ঠিক আছে", "ஆம்", "ஆமாம்", "சரி", "అవును", "సరే",
    "yes madam", "haan madam",
}
_NO = {
    "no", "nope", "nahi", "nahin", "na", "nahi hai", "nahin hai", "galat", "not", "wrong", "incorrect",
    "नहीं", "नही", "गलत", "ना", "नाही", "चूक", "না", "ভুল", "নাহ", "இல்லை", "இல்ல", "தவறு", "కాదు", "తప్పు",
    "ledu", "kaadu",
}
_DONT_KNOW = {"pata nahi", "pata nahin", "malum nahi", "nahi pata", "don't know", "dont know", "माहीत नाही", "जानता नहीं", "জানি না", "தெரியாது", "తెలియదు"}


def parse_yes_no(text: str) -> bool | None:
    normalized = normalize_text(text)
    if not normalized:
        return None
    if any(phrase in normalized for phrase in _DONT_KNOW):
        return None
    if normalized in _NO:
        return False
    if normalized in _YES:
        return True
    tokens = normalized.split()
    if any(token in _NO for token in tokens):
        return False
    if any(token in _YES for token in tokens):
        return True
    return None


# ---------------------------------------------------------------------------
# Profile parsing
# ---------------------------------------------------------------------------
_WORK_KEYWORDS = {
    "domestic_help": ["ghar ka kaam", "ghar kaam", "gharkam", "ghar kam", "bai", "domestic", "maid", "house help", "housemaid", "घर का काम", "घरकाम", "घर काम", "बाई", "বাড়ির কাজ", "বাড়ির কাজ", "வீட்டு வேலை", "ఇంటి పని", "ఇంట్లో పని"],
    "labourer": ["mazdoor", "mazdur", "mazduri", "mazdoori", "majuri", "majdoori", "labour", "labor", "daily wage", "dihari", "दिहाड़ी", "मज़दूर", "मजदूर", "मज़दूरी", "मजुरी", "মজুরি", "শ্রমিক", "கூலி", "கூலி வேலை", "కూలి", "కూలీ", "దినసరి"],
    "farmer": ["kisan", "kisaan", "kheti", "khet", "khetee", "farmer", "farming", "agriculture", "sheti", "shetkari", "किसान", "खेती", "खेत", "शेती", "শেষ", "কৃষি", "কৃষক", "விவசாயம்", "விவசாயி", "వ్యవసాయం", "రైతు"],
    "driver": ["driver", "driving", "gaadi", "gadi", "taxi", "auto", "truck", "ड्राइवर", "ड्राइविंग", "गाड़ी", "ড্রাইভার", "டிரைவர்", "డ్రైవర్"],
    "vendor": ["vendor", "pheriwala", "feriwala", "thela", "street vendor", "hawker", "फेरी", "ठेला", "ফেরিওয়ালা", "தெரு வியாபாரம்", "వీధి వ్యాపారం"],
    "construction": ["construction", "mason", "raj mistri", "mistri", "building", "निर्माण", "मिस्त्री", "बांधकाम", "নির্মাণ", "கட்டுமான", "నిర్మాణం"],
    "sanitation": ["safai", "safai karamchari", "sanitation", "cleaner", "sweeper", "सफाई", "सफाईकर्मी", "পরিষ্কার", "சுத்தம்", "శుభ్రత"],
    "tailor": ["tailor", "darzi", "silai", "stitching", "दर्ज़ी", "सिलाई", "दर्जी", "শিম্পি", "দর্জি", "தையல்", "దర్జీ"],
    "security": ["security", "guard", "chowkidar", "सुरक्षा", "गार्ड", "चौकीदार", "সিকিউরিটি", "காவலர்", "సెక్యూరిటీ"],
    "artisan": ["artisan", "carpenter", "potter", "blacksmith", "handicraft", "haath ka kaam", "हाथ का काम", "कारीगर", "बढ़ई", "কুমার", "கைவேலை", "చేతి పని"],
    "other_informal": ["kaam", "work", "job", "labour work", "काम", "কাজ", "வேலை", "పని"],
}

_STATE_ALIAS_INDEX: list[tuple[str, str, str]] | None = None


def _state_index(content: Content) -> list[tuple[str, str, str]]:
    global _STATE_ALIAS_INDEX
    if _STATE_ALIAS_INDEX is None or len(_STATE_ALIAS_INDEX) < len(content.states):
        index: list[tuple[str, str, str]] = []
        for state in content.states:
            for alias in [state["name"], state["code"], *state.get("aliases", [])]:
                index.append((normalize_text(alias), state["code"], state["name"]))
        for city, code in content.cities.items():
            state = content.state_by_code(code)
            if state:
                index.append((normalize_text(city), code, state["name"]))
        _STATE_ALIAS_INDEX = index
    return _STATE_ALIAS_INDEX


def match_state(text: str, content: Content) -> tuple[str, str] | None:
    normalized = normalize_text(text)
    if not normalized:
        return None
    tokens = set(normalized.split())
    index = _state_index(content)

    # Exact alias or a clearly delimited alias inside a sentence.
    for alias, code, name in index:
        if normalized == alias:
            return code, name
        if len(alias) >= 4 and re.search(rf"(?<![\w]){re.escape(alias)}(?![\w])", normalized):
            return code, name
        if len(alias) == 2 and alias in tokens:
            return code, name

    # Fuzzy match on the whole phrase and on individual tokens.
    candidates = [alias for alias, _, _ in index]
    matches = difflib.get_close_matches(normalized, candidates, n=1, cutoff=0.74)
    if not matches:
        for token in normalized.split():
            if len(token) >= 4:
                matches = difflib.get_close_matches(token, candidates, n=1, cutoff=0.78)
                if matches:
                    break
    if matches:
        alias = matches[0]
        for candidate, code, name in index:
            if candidate == alias:
                return code, name
    return None


def match_work(text: str, content: Content) -> str | None:
    normalized = normalize_text(text)
    if not normalized:
        return None
    # A button may send the stable code rather than a spoken label.
    if normalized in content.lexicon["work"]:
        return normalized
    for code, keywords in _WORK_KEYWORDS.items():
        for keyword in sorted(keywords, key=len, reverse=True):
            keyword_norm = normalize_text(keyword)
            if re.search(rf"(?<![\w]){re.escape(keyword_norm)}(?![\w])", normalized):
                return code
    # Fuzzy against the localized labels.
    labels: list[tuple[str, str]] = []
    for code in content.lexicon["work"]:
        for lang in ("hi", "mr", "bn", "ta", "te"):
            labels.append((normalize_text(content.work_name(code, lang)), code))
    matches = difflib.get_close_matches(normalized, [label for label, _ in labels], n=1, cutoff=0.76)
    if matches:
        for label, code in labels:
            if label == matches[0]:
                return code
    return None


def detect_gender(text: str) -> str | None:
    normalized = normalize_text(text)
    if not normalized:
        return None
    female = ["mahila", "aurat", "woman", "female", "lady", "ladki", "महिला", "औरत", "स्त्री", "মহিলা", "பெண்", "మహిళ", "ఆడది"]
    male = ["purush", "aadmi", "man", "male", "ladka", "पुरुष", "आदमी", "পুরুষ", "ஆண்", "పురుషుడు", "మగవాడు"]
    other = ["transgender", "other", "अन्य", "অন্য", "பிற", "ఇతర"]
    for word in other:
        if re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", normalized):
            return "other"
    for word in female:
        if re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", normalized):
            return "female"
    for word in male:
        if re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", normalized):
            return "male"
    return None


def detect_area(text: str) -> str | None:
    normalized = normalize_text(text)
    if re.search(r"(gaon|gram|village|rural|गाँव|गांव|ग्राम|गाव|গ্রাম|கிராமம்|గ్రామం)", normalized):
        return "rural"
    if re.search(r"(shehar|shahar|city|urban|शहर|মহানগর|நகரம்|నగరం)", normalized):
        return "urban"
    return None


@dataclass
class ParseResult:
    value: Any = None
    error: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)
    display: str = ""
    speech: str = ""


def _yes_no_display(value: bool, lang: str, content: Content) -> str:
    return content.t(lang, "yes" if value else "no")


def parse_profile_answer(field: str, text: str, lang: str, content: Content) -> ParseResult:
    normalized = normalize_text(text)
    if field == "age":
        value = parse_number(normalized)
        if value is None or not (18 <= int(value) <= 100):
            return ParseResult(error="field_invalid_age")
        return ParseResult(value=int(value), display=str(int(value)))

    if field == "state":
        match = match_state(normalized, content)
        if not match:
            return ParseResult(error="not_understood", params={"example": "Maharashtra"})
        code, name = match
        return ParseResult(value=code, display=name)

    if field == "work_type":
        code = match_work(normalized, content)
        if not code:
            return ParseResult(error="not_understood", params={"example": content.work_name("domestic_help", lang)})
        return ParseResult(value=code, display=content.work_name(code, lang))

    if field == "income":
        value = parse_number(normalized)
        if value is None:
            return ParseResult(error="field_invalid_number", params={"example": "8000"})
        value = float(value)
        if re.search(r"(roz|roj|daily|per day|din|दिन|रोज|दिहाड़ी|রোজ|தினம்|రోజు)", normalized):
            value *= 26
        elif re.search(r"(hafte|week|सप्ताह|হপ্তা|வாரம்|వారం)", normalized):
            value *= 4
        elif re.search(r"(saal|year|वर्ष|বছর|ஆண்டு|సంవత్సర)", normalized) and value > 20000:
            value /= 12
        value = int(round(value))
        if not (0 <= value <= 200000):
            return ParseResult(error="field_invalid_number", params={"example": "8000"})
        return ParseResult(value=value, display=str(value))

    if field == "family_size":
        numbers = [int(round(n)) for n in parse_all_numbers(normalized)]
        children = None
        if re.search(r"(bachche|bachcha|bacche|children|child|mule|santan|बच्चे|बच्चा|बच्चों|संतान|সন্তান|குழந்தை|పిల్లలు)", normalized):
            children = numbers[0] if numbers else None
        total = numbers[0] if numbers else None
        if re.search(r"(log|members|manse|jon|per|mandi|लोग|माणसे|জন|பேர்|మంది)", normalized) and len(numbers) > 1:
            total = numbers[-1]
        if children is not None:
            total = max(children + 2, total or 0)
        if total is None or not (1 <= total <= 20):
            return ParseResult(error="not_understood", params={"example": "4"})
        extras: dict[str, Any] = {}
        if children is not None:
            extras["children"] = children
        gender = detect_gender(normalized)
        if gender:
            extras["gender"] = gender
        area = detect_area(normalized)
        if area:
            extras["area"] = area
        return ParseResult(value=int(total), display=str(int(total)), extras=extras)

    if field in {"has_aadhaar", "has_bank", "has_ration"}:
        value = parse_yes_no(normalized)
        if value is None:
            return ParseResult(error="field_invalid_yesno")
        return ParseResult(value=value, display=_yes_no_display(value, lang, content))

    return ParseResult(error="not_understood", params={"example": ""})


# ---------------------------------------------------------------------------
# Form value parsing helpers
# ---------------------------------------------------------------------------
_NAME_PREFIXES = re.compile(
    r"^(mera naam|mera nam|my name is|naam hai|naam|main hoon|main|i am|this is|मेरा नाम|नाम|मैं|माझे नाव|मी|আমার নাম|আমি|என் பெயர்|நான்|నా పేరు|నేను)\s+",
    re.I,
)
_NAME_SUFFIXES = re.compile(
    r"\s+(hai|hoon|hun|bolta hoon|bolti hoon|bol raha hoon|bol rahi hoon|boliye|bolo|आहे|है|हूँ|बोलिए|बोलो|আছি|বলুন|இருக்கிறேன்|சொல்லுங்கள்|ఉన్నాను|చెప్పండి)$",
    re.I,
)


def parse_name(text: str) -> str | None:
    value = normalize_digits(text or "").strip().strip(" .,-'\"").lower()
    value = re.sub(r"\s+", " ", value)
    if not value:
        return None
    tokens = value.split()
    if len(tokens) >= 3 and all(len(token) == 1 and token.isalpha() for token in tokens):
        value = "".join(tokens)
    else:
        value = _NAME_PREFIXES.sub("", value)
        value = _NAME_SUFFIXES.sub("", value)
        value = value.strip(" .,-'\"")

    if not value or len(value) < 2 or len(value) > 60:
        return None
    if any(ch.isdigit() for ch in value):
        return None
    if not re.search(r"[A-Za-z\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F]", value):
        return None
    if re.search(r"[A-Za-z]", value):
        value = " ".join(word.capitalize() for word in value.split())
    return value


def parse_text(text: str, *, min_len: int = 2, max_len: int = 120) -> str | None:
    value = re.sub(r"\s+", " ", normalize_digits(text or "")).strip(" .,-")
    if len(value) < min_len or len(value) > max_len:
        return None
    if not re.search(r"[A-Za-z\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F]", value):
        return None
    return value


def parse_ifsc(text: str) -> str | None:
    raw = normalize_digits(text or "").upper()
    compact = re.sub(r"[^A-Z0-9]", "", raw)
    if re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", compact):
        return compact
    tokens = re.findall(r"[A-Za-z0-9]+", raw)
    rebuilt: list[str] = []
    for token in tokens:
        if token.isdigit():
            rebuilt.append(token)
        elif len(token) == 1:
            rebuilt.append(token.upper())
        elif token.lower() in DIGIT_WORDS:
            rebuilt.append(str(DIGIT_WORDS[token.lower()]))
        else:
            rebuilt.append(token.upper())
    compact = "".join(rebuilt)
    if re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", compact):
        return compact
    return None


def parse_digits_field(text: str, *, length: int | None = None, min_length: int = 4, max_length: int = 18, phone: bool = False) -> str | None:
    digits = extract_digits(text)
    if phone:
        digits = strip_phone_prefix(digits)
    if not digits:
        return None
    if length is not None and len(digits) != length:
        return None
    if not (min_length <= len(digits) <= max_length):
        return None
    return digits


def parse_choice(text: str, options: dict[str, Any], lang: str, content: Content) -> str | None:
    normalized = normalize_text(text)
    if not normalized:
        return None
    synonyms = {
        "female": ["female", "woman", "mahila", "aurat", "महिला", "स्त्री", "মহিলা", "பெண்", "మహిళ"],
        "male": ["male", "man", "purush", "aadmi", "पुरुष", "आदमी", "পুরুষ", "ஆண்", "పురుషుడు"],
        "other": ["other", "transgender", "अन्य", "অন্য", "பிற", "ఇతర"],
        "yes": ["yes", "haan", "han", "हाँ", "हां", "হ্যাঁ", "ஆம்", "అవును"],
        "no": ["no", "nahi", "nahin", "नहीं", "না", "இல்லை", "కాదు"],
        "wife": ["wife", "patni", "पत्नी", "स्त्री", "স্ত্রী", "மனைவி", "భార్య"],
        "husband": ["husband", "pati", "पति", "স্বামী", "கணவர்", "భర్త"],
        "son": ["son", "beta", "बेटा", "মুলগা", "ছেলে", "மகன்", "కొడుకు"],
        "daughter": ["daughter", "beti", "बेटी", "মুলগি", "মেয়ে", "மகள்", "కూతురు"],
        "mother": ["mother", "maa", "माँ", "मां", "आई", "মা", "தாய்", "తల్లి"],
        "father": ["father", "pita", "पिता", "বাবা", "தந்தை", "తండ్రి"],
        "brother": ["brother", "bhai", "भाई", "ভাই", "சகோதரன்", "సోదరుడు"],
        "sister": ["sister", "behen", "बहन", "বোন", "சகோதரி", "సోదరి"],
    }
    for code in options:
        labels = [content.loc(options[code], lang), code, *synonyms.get(code, [])]
        for label in labels:
            label_norm = normalize_text(label)
            if label_norm and re.search(rf"(?<![\w]){re.escape(label_norm)}(?![\w])", normalized):
                return code
    return None


def detect_benefit_intent(text: str) -> bool:
    normalized = normalize_text(text)
    keywords = [
        "yojana", "yojna", "scheme", "sarkar", "sarkari", "benefit", "faayda", "fayda", "labh",
        "pension", "bima", "insurance", "ilaaj", "treatment", "ration", "gas", "kisan", "kheti",
        "paisa", "paise", "rupee", "rupaye", "madad", "help", "apply", "aavedan", "form", "kyc",
        "account", "aadhaar", "kya mil", "kya milega", "सरकार", "योजना", "फायदा", "लाभ", "पेंशन",
        "बीमा", "इलाज", "राशन", "गैस", "किसान", "पैसा", "मदद", "आवेदन", "फॉर्म", "आधार",
        "সরকার", "প্রকল্প", "সুবিধা", "পেনশন", "বিমা", "চিকিৎসা", "রেশন", "গ্যাস", "কৃষক", "টাকা", "সাহায্য",
        "அரசு", "திட்டம்", "பயன்", "ஓய்வூதியம்", "காப்பீடு", "சிகிச்சை", "ரேஷன்", "கேஸ்", "விவசாயி", "பணம்", "உதவி",
        "ప్రభుత్వం", "పథకం", "ప్రయోజనం", "పెన్షన్", "బీమా", "చికిత్స", "రేషన్", "గ్యాస్", "రైతు", "డబ్బు", "సహాయం",
    ]
    return any(keyword in normalized for keyword in keywords)


def detect_question_topic(text: str) -> str:
    normalized = normalize_text(text)
    topics = {
        "amount": ["kitna", "kitni", "amount", "paisa", "paise", "rupaye", "benefit", "fayda", "faayda", "कितना", "कितनी", "पैसा", "फायदा", "কত", "টাকা", "எவ்வளவு", "பணம்", "ఎంత", "డబ్బు"],
        "documents": ["document", "kagaz", "kagad", "papers", "dastavez", "कागज़", "कागज", "दस्तावेज", "নথি", "কাগজ", "ஆவணம்", "పత్రాలు"],
        "where": ["kahan", "kaha", "where", "office", "centre", "center", "कहाँ", "कहां", "कार्यालय", "কোথায়", "எங்கே", "ఎక్కడ"],
        "how": ["kaise", "kese", "how", "apply", "process", "कैसे", "आवेदन", "কিভাবে", "எப்படி", "ఎలా"],
        "free": ["free", "paisa", "fees", "kharch", "फ्री", "पैसा", "खर्च", "ফ্রি", "টাকা", "இலவசம்", "ఉచితం"],
        "time": ["kab", "time", "din", "days", "कब", "समय", "কখন", "எப்போது", "ఎప్పుడు"],
        "status": ["status", "kitna din", "kab tak", "स्थिति", "कब तक", "অবস্থা", "நிலை", "స్థితి"],
    }
    for topic, keywords in topics.items():
        if any(keyword in normalized for keyword in keywords):
            return topic
    return "other"


def looks_like_question(text: str) -> bool:
    normalized = normalize_text(text)
    return "?" in (text or "") or any(
        word in normalized
        for word in ["kya", "kaise", "kahan", "kab", "kitna", "kitni", "kyun", "kaun", "what", "how", "where", "when", "why", "क्या", "कैसे", "कहाँ", "कब", "कितना", "কী", "কেমন", "কোথায়", "என்ன", "எப்படி", "ఏమిటి", "ఎలా"]
    )


_SPACED_DIGITS_RE = re.compile(r"(?<!\d)(?:\d[\s\-]?){4,}(?!\d)")


def redact_for_log(text: str) -> str:
    """Never log full digit strings or OTP-like input."""
    value = _SPACED_DIGITS_RE.sub("[digits]", text or "")
    value = re.sub(r"(otp|pin|password)\s*\S*", r"\1 [redacted]", value, flags=re.I)
    return value[:200]
