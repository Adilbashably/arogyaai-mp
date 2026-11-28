import os
import sys
from pathlib import Path
from dotenv import load_dotenv


def get_resource_dir() -> Path:
    """Return directory containing bundled templates/static assets (works in PyInstaller & source)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def get_runtime_dir() -> Path:
    """Return writable directory for local SQLite DB, uploads, and .env (next to exe or project root)."""
    if os.getenv("VERCEL") == "1":
        return Path("/tmp")
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


RESOURCE_DIR = get_resource_dir()
RUNTIME_DIR = get_runtime_dir()

# Vercel injects environment variables; never bundle or read a local .env there.
if os.getenv("VERCEL") != "1":
    for env_candidate in (RUNTIME_DIR / ".env", RESOURCE_DIR / ".env"):
        if env_candidate.exists():
            load_dotenv(env_candidate)
            break

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()
DATABASE_BACKEND = os.getenv("DATABASE_BACKEND", "auto").strip().lower()
if DATABASE_BACKEND not in ("auto", "sqlite"):
    raise ValueError("DATABASE_BACKEND must be 'auto' or 'sqlite'.")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts").strip()
SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "").strip()
if os.getenv("VERCEL") == "1" and not SECRET_KEY:
    raise RuntimeError("Set FLASK_SECRET_KEY in the Vercel project environment variables.")
SECRET_KEY = SECRET_KEY or "arogya-ai-elderly-care-secret-2026"
PORT = int(os.getenv("PORT", "5000"))
LOCAL_DB_PATH = RUNTIME_DIR / "arogya_local.db"
UPLOAD_DIR = RUNTIME_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
