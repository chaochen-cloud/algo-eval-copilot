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

PROJECTS_DIR = "projects"
DATASETS_DIR = "datasets"
ASSETS_DIR = "assets"
ANNOTATIONS_DIR = "annotations"
RESULTS_DIR = "results"
RUNS_DIR = "runs"
REPORTS_DIR = "reports"
SESSIONS_DIR = "sessions"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_workspace(session_id: str) -> Path:
    return WORKSPACE_DIR / SESSIONS_DIR / session_id


def dataset_path(parts: list[str] | tuple[str, ...]) -> Path:
    return WORKSPACE_DIR.joinpath(*parts)
