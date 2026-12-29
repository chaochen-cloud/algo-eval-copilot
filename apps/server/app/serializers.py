from __future__ import annotations

from typing import Any

from .models import AgentProfile, Project, Session
from .utils import iso


def project_dict(p: Project, counts: dict[str, int] | None = None) -> dict[str, Any]:
    data = {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "task_type": p.task_type,
        "metric_specs": p.metric_specs or [],
        "combination_defaults": p.combination_defaults or [],
        "workflow": p.workflow or {},
        "slice_fields": p.slice_fields or [],
        "created_at": iso(p.created_at),
        "updated_at": iso(p.updated_at),
    }
    if counts is not None:
        data["counts"] = counts
    return data


def agent_dict(a: AgentProfile) -> dict[str, Any]:
    return {
        "id": a.id,
        "name": a.name,
        "description": a.description,
        "kind": a.kind,
        "command": a.command,
        "args": a.args or [],
        "env": a.env or {},
        "permission_policy": a.permission_policy or {},
        "created_at": iso(a.created_at),
        "updated_at": iso(a.updated_at),
    }


def session_dict(
    s: Session,
    *,
    project_name: str | None = None,
    agent_name: str | None = None,
    last_message: str | None = None,
) -> dict[str, Any]:
    return {
        "id": s.id,
        "project_id": s.project_id,
        "project_name": project_name,
        "agent_profile_id": s.agent_profile_id,
        "agent_name": agent_name,
        "title": s.title,
        "status": s.status,
        "acp_session_id": s.acp_session_id,
        "workspace_path": s.workspace_path,
        "config_snapshot": s.config_snapshot or {},
        "modes": s.modes,
        "current_mode_id": s.current_mode_id,
        "last_error": s.last_error,
        "last_message": last_message,
        "created_at": iso(s.created_at),
        "updated_at": iso(s.updated_at),
    }
