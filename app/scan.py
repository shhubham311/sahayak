"""Photo quality checks and optional OCR.

Images are processed in memory only: no upload is written to disk.  OCR uses
the local Tesseract binary when available; if it is missing or the text is
unreadable, the app falls back to the reviewed scheme form guide.
"""

from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageFilter, ImageStat, UnidentifiedImageError

from .config import Settings

logger = logging.getLogger(__name__)

ISSUE_BY_KEY = {
    "scan_blur": "blur",
    "scan_glare": "glare",
    "scan_dark": "dark",
    "scan_crop": "crop",
    "scan_too_small": "too_small",
}


@dataclass
class ScanVerdict:
    ok: bool
    issue: str | None = None
    message_key: str | None = None
    ocr_used: bool = False
    ocr_languages: list[str] | None = None
    ocr_lines: int = 0
    detail: dict[str, Any] | None = None
    form: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "issue": self.issue,
            "message_key": self.message_key,
            "ocr_used": self.ocr_used,
            "ocr_languages": self.ocr_languages or [],
            "ocr_lines": self.ocr_lines,
            "detail": self.detail or {},
            "form": self.form,
        }


class ScanService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
        self._tesseract = shutil.which("tesseract") if settings.ocr_enabled else None
        self._languages = self._detect_languages()

    def _detect_languages(self) -> list[str]:
        if not self._tesseract:
            return []
        try:
            result = subprocess.run(
                [self._tesseract, "--list-langs"],
                capture_output=True,
                timeout=3,
                check=False,
            )
            available = {
                line.strip()
                for line in result.stdout.decode("utf-8", errors="ignore").splitlines()[1:]
                if line.strip()
            }
        except (OSError, subprocess.SubprocessError):
            return []
        requested = []
        for part in self.settings.ocr_languages.split("+"):
            part = part.strip()
            if part and part in available and part not in requested:
                requested.append(part)
        if not requested and "eng" in available:
            requested.append("eng")
        return requested

    # ------------------------------------------------------------------ main
    def check(self, data: bytes, *, source: str = "camera") -> ScanVerdict:
        if not data:
            return ScanVerdict(False, "empty", "scan_retry")
        if len(data) > self.settings.max_upload_bytes:
            return ScanVerdict(False, "too_large", "scan_retry")

        try:
            with Image.open(io.BytesIO(data)) as probe:
                probe.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                if image.format not in {"PNG", "JPEG", "WEBP", "BMP", "HEIC", "GIF"}:
                    return ScanVerdict(False, "format", "scan_retry")
                rgb = image.convert("RGB")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            return ScanVerdict(False, "decode", "scan_retry")

        width, height = rgb.size
        if width < 480 or height < 480:
            return ScanVerdict(
                False,
                "too_small",
                "scan_too_small",
                detail={"width": width, "height": height},
            )

        rgb.thumbnail((1100, 1100))
        gray = rgb.convert("L")
        stats = ImageStat.Stat(gray)
        mean = stats.mean[0]
        detail = {
            "width": width,
            "height": height,
            "brightness": round(mean, 1),
        }

        if mean < 62:
            return ScanVerdict(False, "dark", "scan_dark", detail=detail)
        histogram = gray.histogram()
        thumb_width, thumb_height = gray.size
        total = thumb_width * thumb_height
        bright_fraction = sum(histogram[246:]) / max(1, total)
        dark_fraction = sum(histogram[:128]) / max(1, total)
        detail["bright_fraction"] = round(bright_fraction, 3)
        detail["dark_fraction"] = round(dark_fraction, 3)
        # Plain white paper with black printing is not glare.  Flag only a
        # blown-out frame that also has almost no dark text left to read.
        if bright_fraction > 0.6 and mean > 246 and dark_fraction < 0.006:
            return ScanVerdict(False, "glare", "scan_glare", detail=detail)

        blur_score = self._blur_score(gray)
        detail["blur_score"] = round(blur_score, 1)
        if blur_score < 120:
            return ScanVerdict(False, "blur", "scan_blur", detail=detail)

        crop_score = self._crop_score(gray)
        detail["crop_score"] = round(crop_score, 3)
        if crop_score > 0.42 or width / max(1, height) > 3.2 or height / max(1, width) > 3.2:
            return ScanVerdict(False, "crop", "scan_crop", detail=detail)

        ocr_used, ocr_lines = self._ocr(gray)
        return ScanVerdict(
            ok=True,
            ocr_used=ocr_used,
            ocr_languages=self._languages or None,
            ocr_lines=ocr_lines,
            detail=detail,
        )

    # -------------------------------------------------------------- heuristics
    @staticmethod
    def _blur_score(gray: Image.Image) -> float:
        """Variance of a Laplacian response; low variance means blur.

        Ignore the outer frame: the kernel sees a strong, false edge where the
        photo ends, which otherwise masks a badly blurred form.
        """
        kernel = ImageFilter.Kernel(
            (3, 3),
            (0, 1, 0, 1, -4, 1, 0, 1, 0),
            scale=1,
            offset=128,
        )
        width, height = gray.size
        mx = max(4, int(width * 0.06))
        my = max(4, int(height * 0.06))
        inner = gray.crop((mx, my, width - mx, height - my))
        response = inner.filter(kernel)
        return float(ImageStat.Stat(response).var[0])

    @staticmethod
    def _crop_score(gray: Image.Image) -> float:
        """Fraction of strong edges sitting on the outer 4% border."""
        edges = gray.filter(ImageFilter.FIND_EDGES)
        width, height = edges.size
        bw = max(4, int(width * 0.04))
        bh = max(4, int(height * 0.04))
        total_edges = 0
        border_edges = 0
        for y in range(0, height, 2):
            for x in range(0, width, 2):
                value = edges.getpixel((x, y))
                if value > 60:
                    total_edges += 1
                    if x < bw or x >= width - bw or y < bh or y >= height - bh:
                        border_edges += 1
        return border_edges / max(1, total_edges)

    def _ocr(self, gray: Image.Image) -> tuple[bool, int]:
        if not self._tesseract or not self._languages:
            return False, 0
        buffer = io.BytesIO()
        gray.save(buffer, format="PNG")
        try:
            result = subprocess.run(
                [self._tesseract, "stdin", "stdout", "-l", "+".join(self._languages), "--psm", "6"],
                input=buffer.getvalue(),
                capture_output=True,
                timeout=8,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            logger.warning("Tesseract unavailable during scan")
            return False, 0
        if result.returncode != 0:
            return False, 0
        text = result.stdout.decode("utf-8", errors="ignore")
        lines = [line.strip() for line in text.splitlines() if len(line.strip()) >= 3]
        cleaned = re.sub(r"\W+", "", text)
        if len(cleaned) < 12:
            return False, len(lines)
        return True, len(lines)
