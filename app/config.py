"""Runtime configuration.

The prototype must start with no secret keys.  Every optional integration is
disabled unless its environment variables are present.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    app_name: str = "Sahayak"
    version: str = "0.1.0"
    base_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent)

    # Sessions are memory-only.  Scaling beyond one process needs a shared
    # store; the Docker image intentionally runs a single uvicorn worker.
    session_ttl_seconds: int = _int("SESSION_TTL_SECONDS", 1800)
    max_sessions: int = _int("MAX_SESSIONS", 3000)
    max_upload_bytes: int = _int("MAX_UPLOAD_BYTES", 6 * 1024 * 1024)
    max_image_pixels: int = _int("MAX_IMAGE_PIXELS", 24_000_000)

    # Abuse protection (per client IP, in memory).
    turn_limit_per_minute: int = _int("TURN_LIMIT_PER_MINUTE", 90)
    scan_limit_per_minute: int = _int("SCAN_LIMIT_PER_MINUTE", 12)
    session_limit_per_minute: int = _int("SESSION_LIMIT_PER_MINUTE", 30)
    trust_proxy: bool = _bool("TRUST_PROXY", False)

    # Logs never contain user utterances by default.
    log_utterances: bool = _bool("LOG_UTTERANCES", False)
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

    # Optional LLM: only rephrases, never decides eligibility.
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
    llm_model: str = os.getenv("LLM_MODEL", "gpt-4o-mini")
    llm_timeout_seconds: float = _float("LLM_TIMEOUT_SECONDS", 3.0)
    disable_llm: bool = _bool("DISABLE_LLM", False)

    # Optional server-side voice (Sarvam AI). Browser speech is the default.
    sarvam_api_key: str = os.getenv("SARVAM_API_KEY", "")
    sarvam_base_url: str = os.getenv("SARVAM_BASE_URL", "https://api.sarvam.ai")
    sarvam_tts_speaker: str = os.getenv("SARVAM_TTS_SPEAKER", "anushka")
    sarvam_stt_model: str = os.getenv("SARVAM_STT_MODEL", "saarika:v2.5")
    sarvam_timeout_seconds: float = _float("SARVAM_TIMEOUT_SECONDS", 12.0)

    # OCR is optional.  Tesseract is used when installed; otherwise the app
    # falls back to the reviewed scheme field guide.
    ocr_languages: str = os.getenv("OCR_LANGUAGES", "eng+hin")
    ocr_enabled: bool = _bool("OCR_ENABLED", True)

    # Optional live catalog feed.  When unset, the bundled, dated catalog is
    # used and the assistant says so instead of inventing "latest" news.
    scheme_feed_url: str = os.getenv("SCHEME_FEED_URL", "")
    catalog_refresh_hours: int = _int("CATALOG_REFRESH_HOURS", 24)
    catalog_feed_timeout_seconds: float = _float("CATALOG_FEED_TIMEOUT_SECONDS", 5.0)
    catalog_feed_max_bytes: int = _int("CATALOG_FEED_MAX_BYTES", 512 * 1024)

    # Browser microphone / Web Speech needs a secure context.  Plain HTTP on
    # localhost usually works, but HTTPS is the reliable option when Chrome
    # blocks speech recognition or the app is reached on a LAN address.
    https_enabled: bool = _bool("HTTPS_ENABLED", False)
    tls_cert_file: str = os.getenv("TLS_CERT_FILE", "")
    tls_key_file: str = os.getenv("TLS_KEY_FILE", "")

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key) and not self.disable_llm

    @property
    def tts_configured(self) -> bool:
        return bool(self.sarvam_api_key)

    @property
    def stt_configured(self) -> bool:
        return bool(self.sarvam_api_key)

    @property
    def feed_configured(self) -> bool:
        return bool(self.scheme_feed_url)


settings = Settings()
