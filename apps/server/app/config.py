from __future__ import annotations

import os
from pathlib import Path


def _env_path(name: str, default: Path) -> Path:
    value = os.getenv(name)
    return Path(value).expanduser().resolve() if value else default.resolve()


REPO_ROOT: Path = _env_path(
    "AEC_REPO_ROOT", Path(__file__).resolve().parents[3]
)
WORKSPACE_DIR: Path = _env_path("AEC_WORKSPACE_DIR", REPO_ROOT / "workspace")
DATABASE_URL: str = os.getenv(
    "AEC_DATABASE_URL", f"sqlite:///{WORKSPACE_DIR / 'app.db'}"
)
PUBLIC_BASE_URL: str = os.getenv("AEC_PUBLIC_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SERVER_DIR: Path = Path(__file__).resolve().parents[1]

SESSIONS_DIR = "sessions"

EVAL_TABLES_DIR = "eval_tables"
EXECUTIONS_DIR = "executions"
EVAL_REPORTS_DIR = "eval_reports"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_workspace(session_id: str) -> Path:
    return WORKSPACE_DIR / SESSIONS_DIR / session_id
