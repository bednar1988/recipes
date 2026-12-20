"""Run Recipes locally with an isolated, gitignored SQLite database."""

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DB_PATH", str(ROOT_DIR / "data" / "recipes-dev.db"))
os.environ.setdefault("FRONTEND_DIR", str(ROOT_DIR / "frontend"))

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8712")),
        reload=os.getenv("RELOAD", "false").lower() in {"1", "true", "yes"},
    )
