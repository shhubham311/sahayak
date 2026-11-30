"""Build a narrated demo video from captured app screenshots.

Requires: Pillow, ffmpeg/ffprobe, macOS `say`.
Output: submission/sahayak-demo.mp4
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
SHOTS = ROOT / "demo-shots"
WORK = ROOT / "demo-build"
OUTPUT = ROOT / "sahayak-demo.mp4"
WORK.mkdir(parents=True, exist_ok=True)

WIDTH, HEIGHT = 1280, 820
FONT_BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
FONT_REG = "/System/Library/Fonts/Supplemental/Arial.ttf"

SCENES = [
    ("title", "Sahayak", "A voice-first guide to government schemes\nSix Indian languages · no secret key required"),
    ("01-home", "Home screen", "One big mic, an always-available camera button, and six Indian languages. The app starts with no key."),
    ("02-hindi", "Language follows the user", "The user speaks Hindi; the whole interface shifts to Hindi and stays there."),
    ("03-wake", "Opt-in wake mode", "Hands-free is off by default. Switch it on only when you want the phone to call Sahayak."),
    ("04-listening", "Wake starts the turn", "Sahayak plus a question starts the turn. A bare wake word only repeats the pending question."),
    ("05-agent-reply", "Gemini agent, local rules", "Gemini is the only model provider. Every scheme fact still comes from reviewed local rules."),
    ("06-schemes", "One scheme at a time", "Ask for schemes and the assistant explains one at a time, with a short document checklist."),
    ("07-form-scan", "Gemini Vision, read-only", "A photographed form is read for printed labels only; written Aadhaar or account numbers are never returned."),
    ("08-form-question", "Plain-language form guide", "The photographed form is authoritative. Sahayak explains each line while the user writes on paper."),
    ("09-voice-fill", "Voice fill for authored forms", "Authored forms are guided one field at a time, and the session remembers earlier answers."),
    ("10-wake-resume", "Resume after pause", "Saying Sahayak after a pause repeats only the pending prompt, not the whole previous answer."),
    ("end", "Live and public", "Live: sahayak-pdme.onrender.com · Code: github.com/shhubham311/sahayak · Thank you"),
]


def font(path: str, size: int):
    return ImageFont.truetype(path, size)


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textbbox((0, 0), trial, font=fnt)[2] <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def make_card(title: str, subtitle: str, path: Path, dark: bool = True) -> None:
    bg = (23, 50, 77) if dark else (245, 247, 249)
    fg = (255, 255, 255) if dark else (23, 50, 77)
    accent = (228, 87, 46)
    image = Image.new("RGB", (WIDTH, HEIGHT), bg)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WIDTH, 12), fill=accent)
    draw.text((70, 250), title, font=font(FONT_BOLD, 64), fill=fg)
    draw.rectangle((70, 345, 230, 351), fill=accent)
    y = 385
    for line in subtitle.split("\n"):
        draw.text((70, y), line, font=font(FONT_REG, 28), fill=fg)
        y += 44
    draw.text((70, HEIGHT - 90), "SAHAYAK  /  DEMO", font=font(FONT_BOLD, 18), fill=accent)
    image.save(path)


def annotate(source: Path, caption: str, index: int, path: Path) -> None:
    image = Image.open(source).convert("RGB")
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rectangle((0, 0, WIDTH, 54), fill=(23, 50, 77, 225))
    draw.text((28, 14), f"SAHAYAK  /  {index:02d}", font=font(FONT_BOLD, 20), fill=(255, 255, 255))
    bar_h = 108
    draw.rectangle((0, HEIGHT - bar_h, WIDTH, HEIGHT), fill=(15, 31, 48, 232))
    body = font(FONT_REG, 25)
    lines = wrap(draw, caption, body, WIDTH - 80)
    if len(lines) > 2:
        lines = lines[:2]
        lines[-1] = lines[-1][: max(1, len(lines[-1]) - 3)] + "..."
    y = HEIGHT - bar_h + 22
    for line in lines:
        draw.text((40, y), line, font=body, fill=(255, 255, 255))
        y += 34
    image.save(path)


def duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(path),
    ])
    return float(json.loads(out)["format"]["duration"])


def build() -> None:
    clips: list[Path] = []
    total = 0.0
    for index, (shot, title, narration) in enumerate(SCENES, start=1):
        if shot == "title":
            image_path = WORK / f"image-{index:02d}.png"
            make_card(title, narration, image_path)
        elif shot == "end":
            image_path = WORK / f"image-{index:02d}.png"
            make_card(title, narration, image_path)
        else:
            image_path = WORK / f"image-{index:02d}.png"
            annotate(SHOTS / f"{shot}.png", narration, index, image_path)

        narration_path = WORK / f"voice-{index:02d}.aiff"
        subprocess.run([
            "say", "-v", "Rishi", "-r", "168", "-o", str(narration_path), narration.replace("Sahayak", "Sahayak"),
        ], check=True)

        clip = WORK / f"clip-{index:02d}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-loop", "1", "-framerate", "30", "-i", str(image_path),
            "-i", str(narration_path),
            "-vf", "scale=1280:820:flags=lanczos,format=yuv420p",
            "-c:v", "libx264", "-tune", "stillimage", "-crf", "22",
            "-c:a", "aac", "-b:a", "128k",
            "-shortest", str(clip),
        ], check=True)
        clips.append(clip)
        total += duration(clip)
        print(f"{index:02d} {shot:16s} {duration(clip):5.1f}s", flush=True)

    concat_list = WORK / "concat.txt"
    concat_list.write_text("".join(f"file '{p}'\n" for p in clips), encoding="utf-8")
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
        "-i", str(concat_list), "-c", "copy", str(OUTPUT),
    ], check=True)
    print(f"wrote {OUTPUT} ({duration(OUTPUT):.1f}s)", flush=True)


if __name__ == "__main__":
    build()
