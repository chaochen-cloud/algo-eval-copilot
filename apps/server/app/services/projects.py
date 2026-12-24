from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select, text

from .. import config
from ..acp.manager import manager
from ..models import Dataset, DemoProject, EvalRun, PermissionRequest, Project, Report, ResultSet, Session, SessionEvent
from ..schemas import ProjectDelete
from ..utils import iso, new_id


class ProjectDeletionError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def _records(db, project_id: str) -> dict[str, list]:
    return {
        key: list(db.scalars(select(model).where(model.project_id == project_id).order_by(model.id)).all())
        for key, model in (
            ("datasets", Dataset), ("results", ResultSet), ("runs", EvalRun),
            ("reports", Report), ("sessions", Session),
        )
    }


def _preview(db, project: Project, records: dict[str, list]) -> dict[str, Any]:
    session_ids = [session.id for session in records["sessions"]]
    counts = {key: len(rows) for key, rows in records.items()}
    counts["events"] = int(db.scalar(
        select(func.count()).select_from(SessionEvent).where(SessionEvent.session_id.in_(session_ids))
    ) or 0)
    counts["permissions"] = int(db.scalar(
        select(func.count()).select_from(PermissionRequest).where(PermissionRequest.session_id.in_(session_ids))
    ) or 0)
    blockers = []
    for key, active_statuses, label in (
        ("sessions", {"starting", "running", "waiting_permission"}, "会话"),
        ("results", {"pending", "running"}, "结果来源"),
        ("runs", {"queued", "running"}, "评测运行"),
    ):
        for row in records[key]:
            runtime = manager.runtimes.get(row.id) if key == "sessions" else None
            active_runtime = runtime is not None and runtime.prompt_task is not None and not runtime.prompt_task.done()
            if row.status in active_statuses or active_runtime:
                blockers.append(f"{label} {row.id} 尚未结束")
    fingerprint = {
        "id": project.id, "name": project.name, "updated_at": iso(project.updated_at),
        "counts": counts,
        "records": {
            key: [(row.id, getattr(row, "status", None)) for row in rows]
            for key, rows in records.items()
        },
    }
    token = hashlib.sha256(json.dumps(fingerprint, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {
        "project_id": project.id, "name": project.name, "counts": counts,
        "can_delete": not blockers, "blockers": blockers, "confirmation_token": token,
    }


def deletion_preview(db, project_id: str) -> dict[str, Any]:
    project = db.get(Project, project_id)
    if project is None:
        raise ProjectDeletionError(404, "项目不存在")
    return _preview(db, project, _records(db, project_id))


def _artifact_directories(records: dict[str, list]) -> list[Path]:
    workspace = config.WORKSPACE_DIR.resolve()
    paths = []
    for key, bucket in (
        ("datasets", config.DATASETS_DIR), ("results", config.RESULTS_DIR),
        ("runs", config.RUNS_DIR), ("reports", config.REPORTS_DIR),
        ("sessions", config.SESSIONS_DIR),
    ):
        parent = config.WORKSPACE_DIR / bucket
        if parent.resolve() != workspace / bucket:
            raise ProjectDeletionError(409, "产物目录存在路径重定向，请检查工作区后再删除")
        for row in records[key]:
            path = parent / row.id
            if path.parent != parent or path.name != row.id or row.id in (".", ".."):
                raise ProjectDeletionError(409, "产物路径不在项目工作区内，拒绝删除")
            if path.exists() or path.is_symlink():
                paths.append(path)
    return paths


def delete_project(db, project_id: str, confirmation: ProjectDelete) -> dict[str, Any]:
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    project = db.get(Project, project_id)
    if project is None:
        raise ProjectDeletionError(404, "项目不存在")
    records = _records(db, project_id)
    preview = _preview(db, project, records)
    if confirmation.confirm_name != project.name:
        raise ProjectDeletionError(400, "项目名称不匹配，请重新确认要删除的项目")
    if not preview["can_delete"]:
        raise ProjectDeletionError(409, "项目仍有运行中的任务，请等待任务结束或先停止 Agent 回合")
    if confirmation.confirmation_token != preview["confirmation_token"]:
        raise ProjectDeletionError(409, "项目或关联数据已变化，请刷新删除预览并重新确认")

    paths = _artifact_directories(records)
    staging_parent = config.WORKSPACE_DIR / ".deletions"
    if staging_parent.resolve() != config.WORKSPACE_DIR.resolve() / ".deletions":
        raise ProjectDeletionError(409, "删除暂存目录存在路径重定向，拒绝删除")
    staging = staging_parent / new_id("delete")
    moved: list[tuple[Path, Path]] = []
    try:
        if paths:
            staging.mkdir(parents=True)
        for index, path in enumerate(paths):
            destination = staging / str(index)
            path.rename(destination)
            moved.append((path, destination))

        session_ids = [session.id for session in records["sessions"]]
        db.execute(delete(DemoProject).where(DemoProject.project_id == project_id))
        db.execute(delete(PermissionRequest).where(PermissionRequest.session_id.in_(session_ids)))
        db.execute(delete(SessionEvent).where(SessionEvent.session_id.in_(session_ids)))
        for model in (Report, EvalRun, ResultSet, Dataset, Session):
            db.execute(delete(model).where(model.project_id == project_id))
        db.execute(delete(Project).where(Project.id == project_id))
        db.commit()
    except Exception as exc:
        db.rollback()
        for source, destination in reversed(moved):
            destination.rename(source)
        if staging.exists():
            staging.rmdir()
        raise ProjectDeletionError(500, "删除未完成，项目数据已回滚，请检查本地文件权限后重试") from exc

    warnings = []
    if staging.exists():
        try:
            shutil.rmtree(staging)
        except OSError:
            warnings.append(f"项目记录已删除，但暂存产物清理失败，请手动检查 {staging}")
    return {"deleted": True, "project_id": project_id, "counts": preview["counts"], "warnings": warnings, "session_ids": session_ids}
