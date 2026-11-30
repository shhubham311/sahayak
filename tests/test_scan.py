"""Offline photo-quality checks and safe scan verdicts."""

from __future__ import annotations

import io
from dataclasses import replace

from PIL import Image, ImageDraw, ImageFilter

from app.config import Settings
from app.scan import ISSUE_BY_KEY, ScanService, ScanVerdict


def _png(
    size: tuple[int, int] = (900, 1200),
    *,
    lines: bool = True,
    blur: float = 0,
    dark: bool = False,
    white: bool = False,
) -> bytes:
    image = Image.new("RGB", size, "white")
    if lines:
        drawer = ImageDraw.Draw(image)
        width, height = size
        for y in range(30, height - 30, 24):
            drawer.rectangle((60, y, width - 60, y + 6), fill="black")
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    if dark:
        image = Image.blend(image, Image.new("RGB", size, "black"), 0.83)
    if white:
        image = Image.new("RGB", size, "white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_sample_form_is_accepted_without_leaking_ocr_text(scanner: ScanService, sample_form_bytes: bytes):
    verdict = scanner.check(sample_form_bytes, source="sample")
    assert verdict.ok
    assert verdict.issue is None
    assert verdict.ocr_lines == 3  # monkeypatched, never runs Tesseract
    payload = verdict.as_dict()
    assert set(payload) == {"ok", "issue", "message_key", "ocr_used", "ocr_languages", "ocr_lines", "detail", "form"}
    assert payload["form"] is None
    assert "text" not in payload
    assert all("aadhaar" not in str(value).lower() for value in payload.values())


def test_empty_oversized_and_invalid_uploads(scanner: ScanService, settings: Settings):
    empty = scanner.check(b"")
    assert not empty.ok
    assert empty.issue == "empty"
    assert empty.message_key == "scan_retry"

    invalid = scanner.check(b"not an image")
    assert not invalid.ok
    assert invalid.issue == "decode"
    assert invalid.message_key == "scan_retry"

    tiny_limit = replace(settings, max_upload_bytes=32)
    limited = ScanService(tiny_limit)
    too_large = limited.check(b"x" * 33)
    assert too_large.issue == "too_large"


def test_too_small_dark_glare_blur_and_crop(scanner: ScanService):
    small = scanner.check(_png((300, 400)))
    assert not small.ok
    assert small.issue == "too_small"
    assert small.detail == {"width": 300, "height": 400}

    dark = scanner.check(_png(dark=True))
    assert not dark.ok
    assert dark.issue == "dark"
    assert dark.message_key == "scan_dark"
    assert dark.detail["brightness"] < 62

    glare = scanner.check(_png(white=True))
    assert not glare.ok
    assert glare.issue == "glare"
    assert glare.message_key == "scan_glare"

    blurred = scanner.check(_png(blur=8))
    assert not blurred.ok
    assert blurred.issue == "blur"
    assert blurred.message_key == "scan_blur"
    assert blurred.detail["blur_score"] < 120

    cropped = scanner.check(_png((1800, 500)))
    assert not cropped.ok
    assert cropped.issue == "crop"
    assert cropped.message_key == "scan_crop"


def test_sharp_document_passes_with_detail(scanner: ScanService):
    verdict = scanner.check(_png())
    assert verdict.ok
    assert verdict.issue is None
    assert verdict.detail["width"] == 900
    assert verdict.detail["height"] == 1200
    assert verdict.detail["blur_score"] >= 120
    assert verdict.detail["crop_score"] <= 0.42


def test_missing_ocr_falls_back_cleanly(settings: Settings, sample_form_bytes: bytes):
    service = ScanService(settings)
    service._tesseract = None
    service._languages = []
    verdict = service.check(sample_form_bytes)
    assert verdict.ok
    assert verdict.ocr_used is False
    assert verdict.ocr_lines == 0
    assert verdict.as_dict()["ocr_languages"] == []


def test_issue_keys_match_translation_keys():
    assert ISSUE_BY_KEY == {
        "scan_blur": "blur",
        "scan_glare": "glare",
        "scan_dark": "dark",
        "scan_crop": "crop",
        "scan_too_small": "too_small",
    }
    verdict = ScanVerdict(False, "blur", "scan_blur")
    assert verdict.as_dict() == {
        "ok": False,
        "issue": "blur",
        "message_key": "scan_blur",
        "ocr_used": False,
        "ocr_languages": [],
        "ocr_lines": 0,
        "detail": {},
        "form": None,
    }
