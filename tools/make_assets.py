"""Generate the small binary assets used by the prototype.

Run with the project virtualenv: .venv/bin/python tools/make_assets.py
No network access and no external design tools are required.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DOCS = ROOT / "docs"
WEB.mkdir(exist_ok=True)
DOCS.mkdir(exist_ok=True)

GREEN = (11, 107, 79)
DARK = (7, 59, 46)
PAPER = (247, 246, 241)
WHITE = (255, 255, 255)
AMBER = (255, 191, 71)
INK = (20, 35, 29)
MUTED = (88, 106, 98)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def draw_centered(draw: ImageDraw.ImageDraw, box, text: str, fill, fnt) -> None:
    x0, y0, x1, y1 = box
    left, top, right, bottom = draw.textbbox((0, 0), text, font=fnt)
    draw.text(
        (x0 + (x1 - x0 - (right - left)) / 2 - left, y0 + (y1 - y0 - (bottom - top)) / 2 - top),
        text,
        font=fnt,
        fill=fill,
    )


def wrap(text: str, fnt, max_width: int, draw: ImageDraw.ImageDraw) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


# --------------------------------------------------------------------- icons
def make_icons() -> None:
    for size in (192, 512):
        image = Image.new("RGB", (size, size), GREEN)
        draw = ImageDraw.Draw(image)
        inset = int(size * 0.12)
        draw.rounded_rectangle(
            (inset, inset, size - inset, size - inset),
            radius=int(size * 0.24),
            fill=DARK,
        )
        text = "स"
        draw_centered(draw, (0, 0, size, size), text, WHITE, font(int(size * 0.46)))
        draw.rounded_rectangle(
            (int(size * 0.62), int(size * 0.62), int(size * 0.88), int(size * 0.88)),
            radius=int(size * 0.08),
            fill=AMBER,
        )
        draw_centered(
            draw,
            (int(size * 0.62), int(size * 0.62), int(size * 0.88), int(size * 0.88)),
            "✓",
            DARK,
            font(int(size * 0.18)),
        )
        image.save(WEB / f"icon-{size}.png")


# ---------------------------------------------------------------- sample form
def make_sample_form() -> None:
    width, height = 1000, 1400
    image = Image.new("RGB", (width, height), (232, 229, 219))
    draw = ImageDraw.Draw(image)
    head = font(46)
    body = font(30)
    small = font(24)

    draw.rectangle((40, 40, width - 40, height - 40), outline=(120, 128, 120), width=3)
    draw_centered(draw, (60, 80, width - 60, 160), "GOVERNMENT FORM - SAMPLE", DARK, head)
    draw_centered(draw, (60, 160, width - 60, 215), "e-Shram / Ayushman card application (demo)", MUTED, small)

    lines = [
        "1. Full name: ______________________________",
        "2. Father / husband name: __________________",
        "3. Age: ______      Gender: ______",
        "4. State: ______    District: ______",
        "5. Mobile number: _________________________",
        "6. Aadhaar number: ____ ____ ____",
        "7. Bank account: __________________________",
        "8. IFSC code: _____________________________",
        "9. Occupation: ____________________________",
        "10. Annual income: ________________________",
    ]
    y = 280
    for line in lines:
        draw.text((90, y), line, font=body, fill=INK)
        y += 88

    draw.line((90, y + 20, width - 90, y + 20), fill=(120, 128, 120), width=2)
    draw.text((90, y + 50), "Signature / thumb impression", font=small, fill=MUTED)
    draw.rectangle((620, y + 45, 900, y + 115), outline=(120, 128, 120), width=2)
    image.save(WEB / "sample-form.png", optimize=True)


# ---------------------------------------------------------------- pitch deck
def slide_base(title: str, subtitle: str = "") -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (1600, 900), PAPER)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1600, 18), fill=GREEN)
    draw.text((90, 70), title, font=font(68), fill=DARK)
    if subtitle:
        draw.text((92, 158), subtitle, font=font(30), fill=MUTED)
    draw.line((90, 210, 1510, 210), fill=(200, 210, 203), width=3)
    draw.text((90, 840), "Sahayak  ·  voice-first, low-bandwidth  ·  prototype", font=font(22), fill=MUTED)
    return image, draw


def bullets(draw, items: list[str], y: int = 270, x: int = 110, size: int = 36) -> None:
    fnt = font(size)
    for item in items:
        draw.ellipse((x, y + 12, x + 16, y + 28), fill=AMBER)
        draw.text((x + 40, y), item, font=fnt, fill=INK)
        y += 92


def flow_box(draw, box, label: str, fill=GREEN) -> None:
    draw.rounded_rectangle(box, radius=22, fill=fill)
    draw_centered(draw, box, label, WHITE, font(30))


def make_deck() -> None:
    slides = []

    image, draw = slide_base("Sahayak", "Talk to find the right government scheme - and fill the form with your voice")
    draw.rounded_rectangle((100, 300, 1500, 690), radius=40, fill=DARK)
    draw_centered(draw, (140, 350, 1460, 470), "Voice first.  Paperless handoff.  No jargon.", WHITE, font(58))
    draw_centered(draw, (140, 500, 1460, 620), "English + 5 languages  |  Works offline  |  Never submits for you", AMBER, font(36))
    slides.append(image)

    image, draw = slide_base("The problem", "A scheme may exist - but knowing it exists is a different job")
    bullets(draw, [
        "Low literacy makes long forms and portals hard to use",
        "Eligibility rules are scattered across 12+ schemes",
        " documents and counters are confusing",
        "Fear of agents, OTPs and hidden fees",
        "Latest updates arrive by word of mouth",
    ])
    draw.rounded_rectangle((1050, 280, 1500, 740), radius=30, fill=(227, 245, 236))
    draw_centered(draw, (1080, 330, 1470, 430), "12", DARK, font(110))
    draw_centered(draw, (1080, 450, 1470, 520), "schemes in the prototype", INK, font(28))
    draw_centered(draw, (1080, 560, 1470, 690), "6 languages\n1 big mic button", INK, font(32))
    slides.append(image)

    image, draw = slide_base("The conversation", "One question at a time.  Eight questions max.  Always in control.")
    labels = ["GREET", "PROFILE", "MATCH", "EXPLAIN", "CHECKLIST", "SCAN", "FILL", "REVIEW"]
    x = 95
    for index, label in enumerate(labels):
        col = index % 4
        row = index // 4
        box = (x + col * 360, 300 + row * 180, x + col * 360 + 300, 370 + row * 180)
        flow_box(draw, box, label)
    draw_centered(
        draw,
        (100, 700, 1500, 780),
        "'dobara bolo'  ·  'dheere'  ·  'matlab kya'  ·  'peeche jao'  ·  'ruko'  -  any time",
        DARK,
        font(34),
    )
    slides.append(image)

    image, draw = slide_base("Trust by construction", "The assistant explains - it never decides eligibility or amounts")
    bullets(draw, [
        "Deterministic rules engine picks the top 3 schemes",
        " amounts and documents come from reviewed JSON only",
        "No invented 'latest' news without a validated feed",
        "Aadhaar / bank / phone masked on screen",
        "No OTP or PIN asked.  In-memory sessions, deleted on exit",
        "The app never submits the form - you do it at the counter",
    ], size=34)
    slides.append(image)

    image, draw = slide_base("How it is built", "Small pieces, no secrets required to start")
    bullets(draw, [
        "FastAPI backend + plain HTML/CSS/JS PWA, no build step",
        "Browser Web Speech for STT/TTS; optional Sarvam keys",
        "PIL photo checks + optional Tesseract OCR; guide fallback",
        "Dated catalog + optional validated feed for new schemes",
        "Docker Compose on port 3000; offline shell via service worker",
    ], size=34)
    draw.rounded_rectangle((1040, 300, 1500, 730), radius=30, fill=DARK)
    draw_centered(draw, (1070, 350, 1470, 430), "docker compose up", WHITE, font(42))
    draw_centered(draw, (1070, 460, 1470, 690), "http://localhost:3000\n\nNo API key needed", AMBER, font(32))
    slides.append(image)

    image, draw = slide_base("Live demo", "Sunita, 38 - domestic helper in Pune - 3 matches in under a minute")
    draw.rounded_rectangle((100, 300, 1500, 790), radius=40, fill=WHITE)
    draw.text((150, 350), "1. Tap the mic and say 'demo'", font=font(40), fill=INK)
    draw.text((150, 450), "2. Hear Ayushman, e-Shram, PM-SYM with reasons", font=font(40), fill=INK)
    draw.text((150, 550), "3. Open checklist, photograph a form, fill by voice", font=font(40), fill=INK)
    draw.text((150, 650), "4. Review masked answers, ask 'new schemes?'", font=font(40), fill=INK)
    draw_centered(draw, (150, 740, 1450, 800), "Then delete the session - nothing is written to disk.", GREEN, font(32))
    slides.append(image)

    image.save(DOCS / "pitch-deck.pdf", save_all=True, append_images=slides[1:], resolution=120.0)
    slides[0].save(DOCS / "pitch-deck-cover.png")


if __name__ == "__main__":
    make_icons()
    make_sample_form()
    make_deck()
    print("Generated icons, sample form and docs/pitch-deck.pdf")
