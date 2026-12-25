import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# Only inject dummy credentials in CI (when no local .env file exists)
if not (ROOT / ".env").exists():
    os.environ.setdefault("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
    os.environ.setdefault("GEMINI_API_KEY", "test-dummy-key")