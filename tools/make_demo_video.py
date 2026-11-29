"""Create a short silent demo explainer MP4 from scripted screens.

This is a scripted stand-in for a screen recording, useful when a hackathon
submission needs a <=3 minute video artifact.  It uses only PIL and ffmpeg.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo-video.mp4"

SLIDES: list[tuple[str, list[str], int]] = [
    ("Sahayak", ["बोलिए, मदद मिलेगी", "One big mic. No jargon.", "Hindi + 4 languages"], 12),
    ("Demo profile", ["Sunita, 38 · domestic helper", "Pune · ₹8,000/month", "8 questions → top 3 schemes"], 15),
    ("Top 3 matches", ["Ayushman Bharat — ₹5 lakh cover", "e-Shram — accident insurance", "PM-SYM — pension scheme"], 15),
    ("Commands anytime", ["dobara bolo", "dheere", "matlab kya", "peeche jao · ruko"], 18),
    ("Checklist", ["Max 4 documents", "Where to go: CSC centre", "This is free. Pay nobody."], 20),
    ("Scan → fill", ["Blur / glare / crop checks", "OCR when available", "Guide fallback → voice answers"], 22),
    ("Review", ["Aadhaar / bank / phone masked", "No OTP or PIN requested", "App never submits the form"], 18),
    ("Fresh info & privacy", ["Verified date + source shown", "Ask: 'नई योजना बताओ'", "Delete session on exit"], 15),
]

W, H = 1280, 720
GREEN = (7, 59, 46)
GREEN2 = (11, 107, 79)
AMBER = (255, 191, 71)
PAPER = (247, 246, 241)
INK = (20, 35, 29)
MUTED = (88, 106, 98)


def font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def draw_centered(draw: ImageDraw.ImageDraw, y: int, text: str, fnt, fill) -> None:
    width = draw.textlength(text, font=fnt)
    draw.text(((W - width) / 2, y), text, font=fnt, fill=fill)


def render_slide(index: int, title: str, lines: list[str]) -> Image.Image:
    image = Image.new("RGB", (W, H), PAPER)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, W, 16), fill=GREEN2)
    draw.rectangle((0, H - 16, W, H), fill=GREEN2)
    draw.rounded_rectangle((70, 70, W - 70, H - 90), radius=36, fill=GREEN)
    draw.text((120, 130), f"{index + 1:02d}", font=font(44), fill=AMBER)
    draw.text((210, 122), title, font=font(64), fill=(255, 255, 255))
    draw.line((120, 225, W - 120, 225), fill=GREEN2, width=4)

    y = 285
    for line in lines:
        draw.text((150, y), "•", font=font(34), fill=AMBER)
        draw.text((185, y), line, font=font(38), fill=(255, 255, 255))
        y += 74

    draw_centered(draw, H - 105, "Sahayak · voice-first, low-bandwidth prototype", font(24), AMBER)
    progress = int((W - 240) * (index + 1) / len(SLIDES))
    draw.rounded_rectangle((120, H - 52, W - 120, H - 40), radius=6, fill=GREEN2)
    draw.rounded_rectangle((120, H - 52, 120 + progress, H - 40), radius=6, fill=AMBER)
    return image


def main() -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is required to build the demo video")
    with tempfile.TemporaryDirectory(prefix="sahayak-video-") as tmp:
        folder = Path(tmp)
        concat = folder / "concat.txt"
        entries: list[str] = []
        for index, (title, lines, duration) in enumerate(SLIDES):
            path = folder / f"slide-{index:02d}.png"
            render_slide(index, title, lines).save(path)
            entries.append(f"file '{path}'")
            entries.append(f"duration {duration}")
        # The concat demuxer needs a final short entry so the last still image
        # does not inherit a default 3s duration.
        entries.append(f"file '{folder / f'slide-{len(SLIDES) - 1:02d}.png'}'")
        entries.append("duration 0.04")
        concat.write_text("\n".join(entries) + "\n", encoding="utf-8")
        command = [
            ffmpeg, "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-vf", "fps=24,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
            "-c:a", "aac", "-shortest",
            str(OUT),
        ]
        subprocess.run(command, check=True)
    print(f"Wrote {OUT} (about 2.5 minutes)")


if __name__ == "__main__":
    main()
