from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from . import config
from .acp.client import RpcError
from .acp.discovery import canonical_command, check_entry, discover_agents
from .acp.manager import SessionBusyError, check_agent_health, manager
from .acp.judge import judge_pool
from .db import SessionLocal, get_db
from .events import bus
from .models import (
    AgentProfile,
    EvalTable,
    Execution,
    Project,
    Session as SessionModel,
    SessionEvent,
)
from .schemas import (
    AgentProfileCreate,
    AgentProfileUpdate,
    MessageCreate,
    ModeSet,
    PermissionDecision,
    ProjectCreate,
    ProjectDelete,
    ProjectImportConfirm,
    ProjectUpdate,
    SessionCreate,
    SessionUpdate,
    WorkspaceTrustConfirm,
)
from .serializers import agent_dict, project_dict, session_dict
from .services.project_transfer import ProjectTransferError, apply_import, build_export_zip, export_preview, import_preview
from .services.projects import ProjectDeletionError, delete_project as delete_project_record, deletion_preview
from .utils import iso, new_id, now_utc, truncate

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _clean_names(values: list[str] | None) -> list[str]:
    result: list[str] = []
    for value in values or []:
        text = str(value).strip()
        if text and text not in result:
            result.append(text)
    return result


def _get_or_404(db: DbSession, model: type, object_id: str, label: str):
    obj = db.get(model, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{label}不存在: {object_id}")
    return obj


def _project_counts(db: DbSession, project_id: str) -> dict[str, int]:
    def count(model: type) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(model.project_id == project_id)) or 0)

    # 兼容旧字段名：datasets 现指评测表，runs 现指执行。
    return {"sessions": count(SessionModel), "datasets": count(EvalTable), "runs": count(Execution)}


def _parse_sse_after(after: int, last_event_id: str | None) -> int:
    if after == 0 and last_event_id:
        try:
            return max(0, int(last_event_id))
        except ValueError:
            return after
    return max(0, after)


# ---------------------------------------------------------------------------
# Health + agents
# ---------------------------------------------------------------------------

@router.get("/health")
def health():
    return {"status": "ok", "name": "AlgoEval Copilot", "version": "0.1.0"}


@router.get("/agents")
def list_agents(db: DbSession = Depends(get_db)):
    agents = db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.asc())).all()
    return [agent_dict(a) for a in agents]


@router.get("/agents/discovery")
def agent_discovery(db: DbSession = Depends(get_db)):
    profiles = list(db.scalars(select(AgentProfile).order_by(AgentProfile.created_at.asc())).all())
    result = discover_agents(profiles)
    # cursor 等按版本目录安装的 Agent 更新后绝对路径变化：按归一化命令把候选链接到已存配置，
    # 并顺带把已存配置的过期路径刷新到当前解析路径，避免冒出「新发现」重复项。
    changed = False
    for cand in result["candidates"]:
        if cand.get("profile_id"):
            continue
        cand_key = canonical_command(cand["command"], cand.get("env") or {})
        for profile in profiles:
            if canonical_command(profile.command, profile.env or {}) == cand_key:
                if profile.command != cand["command"]:
                    profile.command = cand["command"]
                    profile.updated_at = now_utc()
                    changed = True
                cand["profile_id"] = profile.id
                break
    if changed:
        db.commit()
    return result


@router.post("/agents", status_code=201)
async def create_agent(payload: AgentProfileCreate, db: DbSession = Depends(get_db)):
    profiles = db.scalars(select(AgentProfile).where(AgentProfile.name == payload.name)).all()
    payload_key = (canonical_command(payload.command, payload.env), payload.args, payload.env, payload.kind)
    for profile in profiles:
        profile_key = (canonical_command(profile.command, profile.env or {}), profile.args or [], profile.env or {}, profile.kind)
        if profile_key == payload_key:
            # 同一 Agent 的版本路径更新：复用配置并刷新到当前路径，避免重复保存
            if profile.command != payload.command:
                profile.command = payload.command
                profile.updated_at = now_utc()
                db.commit()
                db.refresh(profile)
                await judge_pool.invalidate()
            return agent_dict(profile)
    profile = AgentProfile(
        id=new_id("agt"), name=payload.name, description=payload.description,
        kind=payload.kind, command=payload.command, args=payload.args, env=payload.env,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return agent_dict(profile)


@router.patch("/agents/{agent_id}")
async def update_agent(agent_id: str, payload: AgentProfileUpdate, db: DbSession = Depends(get_db)):
    agent = _get_or_404(db, AgentProfile, agent_id, "Agent 配置")
    connection_config = (agent.command, agent.args or [], agent.env or {})
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        if not str(data["name"]).strip():
            raise HTTPException(status_code=400, detail="名称不能为空")
        agent.name = str(data["name"]).strip()
    if "description" in data and data["description"] is not None:
        agent.description = str(data["description"])
    if "command" in data and data["command"] is not None:
        agent.command = str(data["command"]).strip()
    if "args" in data and data["args"] is not None:
        agent.args = [str(a) for a in data["args"]]
    if "env" in data and data["env"] is not None:
        agent.env = {str(k): str(v) for k, v in data["env"].items()}
    if "permission_policy" in data and data["permission_policy"] is not None:
        agent.permission_policy = data["permission_policy"]
    agent.updated_at = now_utc()
    db.commit()
    if connection_config != (agent.command, agent.args or [], agent.env or {}):
        await judge_pool.invalidate()
    return agent_dict(agent)


@router.get("/agents/{agent_id}/health")
async def agent_health(agent_id: str, db: DbSession = Depends(get_db)):
    agent = _get_or_404(db, AgentProfile, agent_id, "Agent 配置")
    return await check_agent_health(agent)


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

@router.get("/projects")
def list_projects(db: DbSession = Depends(get_db)):
    projects = db.scalars(select(Project).order_by(Project.created_at.desc())).all()
    return [project_dict(p, _project_counts(db, p.id)) for p in projects]


@router.post("/projects", status_code=201)
def create_project(payload: ProjectCreate, db: DbSession = Depends(get_db)):
    project = Project(
        id=new_id("prj"),
        name=payload.name.strip(),
        description=payload.description,
        task_type=payload.task_type,
        metric_specs=payload.metric_specs or [],
        slice_fields=_clean_names(payload.slice_fields),
        created_at=now_utc(),
        updated_at=now_utc(),
    )
    db.add(project)
    db.commit()
    return project_dict(project, {"sessions": 0, "datasets": 0, "runs": 0})


@router.get("/projects/{project_id}")
def get_project(project_id: str, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, project_id, "项目")
    return project_dict(project, _project_counts(db, project.id))


@router.get("/projects/{project_id}/deletion-preview")
def preview_project_deletion(project_id: str, db: DbSession = Depends(get_db)):
    try:
        return deletion_preview(db, project_id)
    except ProjectDeletionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str, payload: ProjectDelete, db: DbSession = Depends(get_db)):
    from .routes_eval import _demo_lock

    async with _demo_lock:
        try:
            result = delete_project_record(db, project_id, payload)
        except ProjectDeletionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc))
        for session_id in result.pop("session_ids"):
            await manager.close_session(session_id)
            bus.close_session(session_id)
        return result


@router.get("/projects/{project_id}/export-preview")
def preview_project_export(project_id: str, db: DbSession = Depends(get_db)):
    try:
        return export_preview(db, project_id)
    except ProjectTransferError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.post("/projects/{project_id}/export")
def export_project_archive(project_id: str, db: DbSession = Depends(get_db)):
    try:
        body, filename = build_export_zip(db, project_id)
    except ProjectTransferError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return Response(content=body, media_type="application/zip", headers=headers)


@router.post("/projects/import/preview")
async def preview_project_import(file: UploadFile = File(...), db: DbSession = Depends(get_db)):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    try:
        return import_preview(db, data)
    except ProjectTransferError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


@router.post("/projects/import", status_code=201)
async def import_project_archive(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    db: DbSession = Depends(get_db),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    confirm = ProjectImportConfirm(name=name.strip() if name and name.strip() else None)
    try:
        result = apply_import(db, data, name=confirm.name)
    except ProjectTransferError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    project = _get_or_404(db, Project, result["project_id"], "项目")
    return {**result, "project": project_dict(project, _project_counts(db, project.id))}


@router.patch("/projects/{project_id}")
def update_project(project_id: str, payload: ProjectUpdate, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, project_id, "项目")
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        if not str(data["name"]).strip():
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        project.name = str(data["name"]).strip()
    if "description" in data and data["description"] is not None:
        project.description = str(data["description"])
    if "slice_fields" in data and data["slice_fields"] is not None:
        project.slice_fields = _clean_names(data["slice_fields"])
    if "task_type" in data and data["task_type"] is not None:
        project.task_type = data["task_type"]
    if "metric_specs" in data and data["metric_specs"] is not None:
        project.metric_specs = data["metric_specs"]
    if "workflow" in data and data["workflow"] is not None:
        if not isinstance(data["workflow"], dict):
            raise HTTPException(status_code=400, detail="workflow 必须是 JSON 对象")
        merged = {**(project.workflow or {}), **data["workflow"]}
        if len(json.dumps(merged, ensure_ascii=False)) > 16 * 1024:
            raise HTTPException(status_code=400, detail="workflow 超过 16KB 上限")
        project.workflow = merged
    project.updated_at = now_utc()
    db.commit()
    return project_dict(project, _project_counts(db, project.id))


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

@router.get("/sessions")
def list_sessions(project_id: str | None = None, limit: int = Query(default=100, ge=1, le=300), db: DbSession = Depends(get_db)):
    stmt = select(SessionModel).where(SessionModel.kind != "execution").order_by(SessionModel.updated_at.desc()).limit(limit)
    if project_id:
        stmt = stmt.where(SessionModel.project_id == project_id)
    sessions = db.scalars(stmt).all()
    projects = {p.id: p.name for p in db.scalars(select(Project)).all()}
    agents = {a.id: a.name for a in db.scalars(select(AgentProfile)).all()}
    result = []
    for s in sessions:
        last = db.scalar(
            select(SessionEvent)
            .where(SessionEvent.session_id == s.id, SessionEvent.type == "user_message")
            .order_by(SessionEvent.seq.desc())
            .limit(1)
        )
        preview = None
        if last is not None:
            preview = truncate(str((last.payload or {}).get("text", "")), 80)
        result.append(
            session_dict(
                s,
                project_name=projects.get(s.project_id),
                agent_name=agents.get(s.agent_profile_id),
                last_message=preview,
            )
        )
    return result


@router.post("/sessions", status_code=201)
async def create_session(payload: SessionCreate, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, payload.project_id, "项目")
    agent = _get_or_404(db, AgentProfile, payload.agent_profile_id, "Agent 配置")
    session_id = new_id("ses")
    workspace = config.session_workspace(session_id)
    snapshot = {
        "project": project_dict(project),
        "agent": agent_dict(agent),
        "snapshot_at": iso(now_utc()),
    }
    if payload.trust_workspace:
        health = check_entry(agent.command, agent.args or [], agent.env or {})
        if not health["ok"] or not health["supports_workspace_trust"]:
            raise HTTPException(status_code=400, detail="仅支持为已找到的 Cursor 入口确认当前工作区信任，且不能覆盖工作目录")
        snapshot["workspace_trust"] = {
            "provider": "cursor", "workspace_path": str(workspace.resolve()),
            "command": health["resolved_command"], "confirmed_at": iso(now_utc()),
        }
    row = SessionModel(
        id=session_id,
        project_id=project.id,
        agent_profile_id=agent.id,
        title=(payload.title or "").strip() or f"新会话 · {now_utc().astimezone().strftime('%m/%d %H:%M')}",
        status="starting",
        acp_session_id=None,
        workspace_path=str(workspace),
        config_snapshot=snapshot,
        created_at=now_utc(),
        updated_at=now_utc(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    await manager.start_new_session(session_id)
    db.expire_all()
    row = _get_or_404(db, SessionModel, session_id, "会话")
    return session_dict(row, project_name=project.name, agent_name=agent.name)


@router.get("/sessions/{session_id}")
def get_session(session_id: str, db: DbSession = Depends(get_db)):
    row = _get_or_404(db, SessionModel, session_id, "会话")
    project = db.get(Project, row.project_id)
    agent = db.get(AgentProfile, row.agent_profile_id)
    return session_dict(row, project_name=project.name if project else None, agent_name=agent.name if agent else None)


@router.post("/sessions/{session_id}/trust-workspace")
async def trust_session_workspace(session_id: str, payload: WorkspaceTrustConfirm, db: DbSession = Depends(get_db)):
    _get_or_404(db, SessionModel, session_id, "会话")
    try:
        await manager.trust_workspace(session_id, payload.workspace_path)
    except SessionBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RpcError as exc:
        raise HTTPException(status_code=502, detail=exc.message)
    db.expire_all()
    row = _get_or_404(db, SessionModel, session_id, "会话")
    project = db.get(Project, row.project_id)
    agent = db.get(AgentProfile, row.agent_profile_id)
    return session_dict(row, project_name=project.name if project else None, agent_name=agent.name if agent else None)


@router.patch("/sessions/{session_id}")
def update_session(session_id: str, payload: SessionUpdate, db: DbSession = Depends(get_db)):
    row = _get_or_404(db, SessionModel, session_id, "会话")
    if payload.title is not None:
        row.title = payload.title.strip()
    row.updated_at = now_utc()
    db.commit()
    project = db.get(Project, row.project_id)
    agent = db.get(AgentProfile, row.agent_profile_id)
    return session_dict(row, project_name=project.name if project else None, agent_name=agent.name if agent else None)


@router.get("/sessions/{session_id}/events")
def get_session_events(
    session_id: str,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=2000, ge=1, le=5000),
    db: DbSession = Depends(get_db),
):
    _get_or_404(db, SessionModel, session_id, "会话")
    events = db.scalars(
        select(SessionEvent)
        .where(SessionEvent.session_id == session_id, SessionEvent.seq > after)
        .order_by(SessionEvent.seq.asc())
        .limit(limit)
    ).all()
    return [
        {"seq": e.seq, "type": e.type, "payload": e.payload or {}, "created_at": iso(e.created_at)}
        for e in events
    ]


@router.get("/sessions/{session_id}/stream")
async def stream_session_events(
    session_id: str,
    request: Request,
    after: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
):
    with SessionLocal() as db:
        if db.get(SessionModel, session_id) is None:
            raise HTTPException(status_code=404, detail="会话不存在")
    start_after = _parse_sse_after(after, last_event_id)
    queue = bus.subscribe(session_id)

    async def generator():
        last_sent = start_after
        try:
            yield "retry: 1500\n\n"
            with SessionLocal() as db:
                replay = db.scalars(
                    select(SessionEvent)
                    .where(SessionEvent.session_id == session_id, SessionEvent.seq > start_after)
                    .order_by(SessionEvent.seq.asc())
                    .limit(5000)
                ).all()
                for e in replay:
                    data = {"seq": e.seq, "type": e.type, "payload": e.payload or {}, "created_at": iso(e.created_at)}
                    yield "data: " + json.dumps(data, ensure_ascii=False) + "\n\n"
                    last_sent = e.seq
                yield "data: " + json.dumps({"type": "__replay_done__", "seq": last_sent, "payload": {}}, ensure_ascii=False) + "\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if event["type"] == "session.deleted":
                    yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                    break
                if event["seq"] <= last_sent:
                    continue
                last_sent = event["seq"]
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        except asyncio.CancelledError:
            raise
        finally:
            bus.unsubscribe(session_id, queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/sessions/{session_id}/messages")
async def post_message(session_id: str, payload: MessageCreate, db: DbSession = Depends(get_db)):
    row = _get_or_404(db, SessionModel, session_id, "会话")
    try:
        await manager.send_message(session_id, payload.text)
    except SessionBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (RuntimeError, RpcError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    # 首条消息后用摘要自动命名，避免历史会话都叫「新会话」
    if row.title.startswith("新会话"):
        snippet = " ".join(payload.text.split())
        if snippet:
            row.title = snippet[:24] + ("…" if len(snippet) > 24 else "")
            row.updated_at = now_utc()
            db.commit()
    return {"ok": True}


@router.post("/sessions/{session_id}/cancel")
async def cancel_session(session_id: str, db: DbSession = Depends(get_db)):
    _get_or_404(db, SessionModel, session_id, "会话")
    await manager.cancel_session(session_id)
    return {"ok": True}


@router.post("/sessions/{session_id}/permissions/{permission_id}")
async def resolve_permission(
    session_id: str,
    permission_id: str,
    payload: PermissionDecision,
    db: DbSession = Depends(get_db),
):
    _get_or_404(db, SessionModel, session_id, "会话")
    try:
        return await manager.resolve_permission(session_id, permission_id, payload.decision)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'"))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except RpcError as exc:
        raise HTTPException(status_code=502, detail=exc.message)


@router.post("/sessions/{session_id}/mode")
async def set_session_mode(session_id: str, payload: ModeSet, db: DbSession = Depends(get_db)):
    row = _get_or_404(db, SessionModel, session_id, "会话")
    modes = (row.modes or {}).get("availableModes") or []
    if modes and payload.mode_id not in {m.get("id") for m in modes}:
        raise HTTPException(status_code=400, detail="所选模式不在当前 Agent 支持的模式列表中")
    try:
        await manager.set_mode(session_id, payload.mode_id)
    except (RuntimeError, RpcError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"ok": True, "mode_id": payload.mode_id}

