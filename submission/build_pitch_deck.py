"""Build a text-first pitch deck PDF from submission/pitch-deck.md."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "submission" / "pitch-deck.md"
OUTPUT = ROOT / "submission" / "pitch-deck.pdf"

INK = colors.HexColor("#17324D")
ACCENT = colors.HexColor("#E4572E")
MUTED = colors.HexColor("#5B6B7B")


def parse_sections(text: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    title = ""
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            if title:
                sections.append((title, lines))
            title = line[3:].strip()
            lines = []
        elif line.startswith("# "):
            title = line[2:].strip()
        elif line and title:
            lines.append(line)
    if title:
        sections.append((title, lines))
    return sections


def styles():
    base = getSampleStyleSheet()
    base.add(ParagraphStyle(
        "DeckTitle",
        parent=base["Title"],
        fontName="Helvetica-Bold",
        fontSize=27,
        leading=32,
        textColor=INK,
        alignment=TA_LEFT,
        spaceAfter=4,
    ))
    base.add(ParagraphStyle(
        "DeckKicker",
        parent=base["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=12,
        textColor=ACCENT,
        spaceAfter=10,
    ))
    base.add(ParagraphStyle(
        "DeckHeading",
        parent=base["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        textColor=INK,
        spaceBefore=2,
        spaceAfter=8,
    ))
    base.add(ParagraphStyle(
        "DeckBody",
        parent=base["BodyText"],
        fontName="Helvetica",
        fontSize=10.2,
        leading=14.4,
        textColor=colors.HexColor("#233746"),
        spaceAfter=5,
    ))
    base.add(ParagraphStyle(
        "DeckFooter",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=MUTED,
    ))
    return base


def build() -> None:
    sections = parse_sections(SOURCE.read_text(encoding="utf-8"))
    style = styles()
    doc = SimpleDocTemplate(
        str(OUTPUT),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=16 * mm,
        title="Sahayak — voice-first guide to government schemes",
        author="Sahayak prototype",
    )
    story = []
    for index, (heading, lines) in enumerate(sections):
        if index:
            story.append(PageBreak())
        number = str(index + 1).zfill(2)
        story.append(Paragraph(f"SAHAYAK  /  HACKATHON PITCH  /  {number}", style["DeckKicker"]))
        story.append(Paragraph(heading, style["DeckTitle"] if index == 0 else style["DeckHeading"]))
        story.append(HRFlowable(width="100%", thickness=1.2, color=ACCENT, spaceBefore=2, spaceAfter=10))
        for line in lines:
            if line.startswith("**") and "**" in line[2:]:
                label, _, rest = line[2:].partition("**")
                text = f"<b>{label.strip()}</b>{rest}"
            else:
                text = line
            story.append(Paragraph(text, style["DeckBody"]))
            if line.startswith("**"):
                story.append(Spacer(1, 2))
        story.append(Spacer(1, 8))
        story.append(Paragraph(
            "Public code: github.com/shhubham311/sahayak  ·  Voice-first prototype  ·  No secrets required to start",
            style["DeckFooter"],
        ))
    doc.build(story)
    print(OUTPUT)


if __name__ == "__main__":
    build()
