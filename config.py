"""Central settings. Everything secret or machine-specific comes from environment variables."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

APP_NAME = "BI Agent — AI Dashboard Builder"
APP_VERSION = "1.0.0"

DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data")).expanduser().resolve()
EXPORTS_DIR = DATA_DIR / "exports"
PROJECTS_DIR = DATA_DIR / "projects"
SAMPLES_DIR = BASE_DIR / "data" / "samples"

SUPPORTED_EXTENSIONS = (".xlsx", ".xls", ".csv")
MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "100"))

# Prepared data up to this many (compressed, base64) characters is stored inside the Power BI
# model, so the project opens on any PC. Larger data is linked to the prepared CSV file instead.
EMBED_LIMIT_CHARS = int(os.getenv("EMBED_LIMIT_CHARS", "4000000"))

# Text that means "no value". Kept short on purpose: "None" or "0" can be real answers.
MISSING_TOKENS = {"", "na", "n/a", "#n/a", "nan", "null", "-", "--"}


def openai_api_key() -> str | None:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    return key or None


def openai_model() -> str:
    return os.getenv("OPENAI_MODEL", "gpt-6-luna").strip()


def ai_enabled() -> bool:
    return bool(openai_api_key()) and os.getenv("AI_MODE", "auto").lower() != "offline"


def ensure_dirs() -> None:
    for d in (EXPORTS_DIR, PROJECTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
