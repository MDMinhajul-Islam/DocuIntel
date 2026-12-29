import os
from pathlib import Path

ROOT = Path(os.getenv("DOCUINTEL_DATA", "./data")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
FILES = ROOT / "files"
FILES.mkdir(exist_ok=True)
DB = ROOT / "docuintel.sqlite3"
TOKEN = os.getenv("DOCUINTEL_TOKEN", "local-demo-change-me")
MAX_BYTES = int(os.getenv("MAX_FILE_MB", "250")) * 1024 * 1024
MAX_PAGES = int(os.getenv("MAX_PAGES", "2000"))
MAX_ROWS = int(os.getenv("MAX_ROWS", "50000"))
MAX_PIXELS = 30_000_000
MAX_TEXT = 120_000
LEASE_SECONDS = 180
OCR_TIMEOUT = 75
OCR_LANG = os.getenv("OCR_LANG", "eng")
LLM_URL = os.getenv("LLM_URL", "")
LLM_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
EMBED_MODEL = os.getenv("EMBED_MODEL", "") # optional local sentence-transformers path
