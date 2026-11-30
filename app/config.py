"""Runtime configuration.

The prototype must start with no secret keys.  Every optional integration is
disabled unless its environment variables are present.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding process environment."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[7:].lstrip()
        name, separator, value = stripped.partition("=")
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name.strip()):
            continue
        name = name.strip()
        if name in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        os.environ[name] = value


_load_dotenv(Path(__file__).resolve().parent.parent / ".env")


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

    # Optional Gemini voice transcription, vision OCR and plain-language replies.
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    gemini_timeout_seconds: float = _float("GEMINI_TIMEOUT_SECONDS", 20.0)
    gemini_reply_timeout_seconds: float = _float("GEMINI_REPLY_TIMEOUT_SECONDS", 8.0)
    gemini_vision_model: str = os.getenv("GEMINI_VISION_MODEL", "gemini-3.5-flash-lite")
    gemini_vision_timeout_seconds: float = _float("GEMINI_VISION_TIMEOUT_SECONDS", 30.0)
    gemini_tts_model: str = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
    gemini_tts_voice: str = os.getenv("GEMINI_TTS_VOICE", "Kore")
    vision_enabled: bool = _bool("VISION_ENABLED", True)

    # Conversational agent.  Gemini is the fast default; Ollama runs a local
    # open-source model with exactly the same tools.  The deterministic rules
    # still own eligibility and the form data.
    agent_enabled: bool = _bool("AGENT_ENABLED", True)
    agent_provider: str = os.getenv("AGENT_PROVIDER", "auto").strip().lower()
    agent_model: str = os.getenv("AGENT_MODEL", "").strip()
    agent_timeout_seconds: float = _float("AGENT_TIMEOUT_SECONDS", 30.0)
    agent_max_tool_rounds: int = _int("AGENT_MAX_TOOL_ROUNDS", 4)
    agent_max_history: int = _int("AGENT_MAX_HISTORY", 12)
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct")
    ollama_timeout_seconds: float = _float("OLLAMA_TIMEOUT_SECONDS", 60.0)

    # Natural speech output.  Edge's free neural voices are used first; the
    # browser voice is always the final fallback.  No key is required.
    tts_enabled: bool = _bool("TTS_ENABLED", True)
    tts_timeout_seconds: float = _float("TTS_TIMEOUT_SECONDS", 12.0)
    tts_max_chars: int = _int("TTS_MAX_CHARS", 1200)
    tts_cache_entries: int = _int("TTS_CACHE_ENTRIES", 64)
    tts_limit_per_minute: int = _int("TTS_LIMIT_PER_MINUTE", 60)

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
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def agent_provider_name(self) -> str:
        if not self.agent_enabled:
            return "off"
        if self.agent_provider in {"gemini", "ollama"}:
            return self.agent_provider
        return "gemini" if self.gemini_configured else "ollama"

    @property
    def agent_configured(self) -> bool:
        if not self.agent_enabled:
            return False
        if self.agent_provider_name == "gemini":
            return self.gemini_configured
        return True

    @property
    def agent_model_name(self) -> str:
        if self.agent_model:
            return self.agent_model
        if self.agent_provider_name == "gemini":
            return self.gemini_model
        return self.ollama_model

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
