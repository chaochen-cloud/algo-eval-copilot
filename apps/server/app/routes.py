from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import re
import shutil
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as DbSession

from . import config
from .acp.client import RpcError
from .acp.discovery import check_entry, discover_agents
from .acp.manager import SessionBusyError, check_agent_health, manager
from .acp.judge import judge_pool
from .db import SessionLocal, get_db
from .eval.annotation import (
    execute_annotation_job,
    import_annotation_scores,
    materialize_annotation_result,
    record_annotation_revision,
    validate_annotation_params,
    validate_generation_params,
)
from .eval.datasets import finalize_dataset_rows, materialize_dataset, normalize_dataset_rows, parse_field_mapping
from .eval.combination import import_human_scores, plan_from_jobs, refresh_human_summaries
from .eval.compare import build_comparison
from .eval.metrics import MetricError, normalize_metric_specs, default_metric_specs
from .eval.providers import (
    ProviderError,
    fetch_http_rows,
    finalize_result_rows,
    materialize_result_set,
    parse_tabular,
    validate_metadata_fields,
    validate_value_fields,
)
from .eval.report import create_report_record, emit_report_created, stage_report_record
from .eval.runner import execute_run
from .eval.wide_table import build_table, xlsx_safe
from .events import bus, emit
from .models import (
    AgentProfile,
    AnnotationJob,
    Dataset,
    EvalRun,
    PermissionRequest,
    Project,
    Report,
    ResultSet,
    Session as SessionModel,
    SessionEvent,
)
from .schemas import (
    AgentProfileCreate,
    AgentProfileUpdate,
    AnnotationJobCreate,
    AnnotationJobUpdate,
    DatasetCreateHttp,
    DatasetUpdate,
    MessageCreate,
    ModeSet,
    PermissionDecision,
    ProjectCreate,
    ProjectDelete,
    ProjectUpdate,
    PromotionDecision,
    ReportCreate,
    ResultCreate,
    ResultUpdate,
    RunCreate,
    SessionCreate,
    SessionUpdate,
    WorkspaceTrustConfirm,
)
from .serializers import (
    agent_dict,
    annotation_job_dict,
    dataset_dict,
    project_dict,
    report_dict,
    result_set_dict,
    run_dict,
    session_dict,
)
from .services.demo import demo_lock
from .services.projects import ProjectDeletionError, delete_project as delete_project_record, deletion_preview
from .utils import iso, new_id, now_utc, read_jsonl, truncate, write_jsonl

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


def _parse_field_list(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return []
    text = raw.strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return _clean_names([str(x) for x in parsed])
        except ValueError:
            pass
    return _clean_names(re.split(r"[,，\s]+", text))


def _parse_value_fields(raw: str | None) -> dict[str, str] | list[str] | None:
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    if text.startswith(("{", "[")):
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"value_fields 不是合法 JSON: {exc}")
    else:
        parsed = _parse_field_list(text)
    try:
        return validate_value_fields(parsed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _get_or_404(db: DbSession, model: type, object_id: str, label: str):
    obj = db.get(model, object_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{label}不存在: {object_id}")
    return obj


def _project_counts(db: DbSession, project_id: str) -> dict[str, int]:
    def count(model: type) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(model.project_id == project_id)) or 0)

    return {"sessions": count(SessionModel), "datasets": count(Dataset), "runs": count(EvalRun)}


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
    return discover_agents(profiles)


@router.post("/agents", status_code=201)
def create_agent(payload: AgentProfileCreate, db: DbSession = Depends(get_db)):
    profiles = db.scalars(select(AgentProfile).where(AgentProfile.name == payload.name)).all()
    for profile in profiles:
        if (profile.command, profile.args or [], profile.env or {}, profile.kind) == (payload.command, payload.args, payload.env, payload.kind):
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
    if agent.id == "qoder" and connection_config != (agent.command, agent.args or [], agent.env or {}):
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
    try:
        specs = normalize_metric_specs(payload.task_type, payload.metric_specs or default_metric_specs(payload.task_type))
    except MetricError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    project = Project(
        id=new_id("prj"),
        name=payload.name.strip(),
        description=payload.description,
        task_type=payload.task_type,
        metric_specs=specs,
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
    async with demo_lock:
        try:
            result = delete_project_record(db, project_id, payload)
        except ProjectDeletionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc))
        for session_id in result.pop("session_ids"):
            await manager.close_session(session_id)
            bus.close_session(session_id)
        return result


@router.patch("/projects/{project_id}")
def update_project(project_id: str, payload: ProjectUpdate, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, project_id, "项目")
    data = payload.model_dump(exclude_unset=True)
    old_task = project.task_type
    new_task = data.get("task_type") or project.task_type
    if "name" in data and data["name"] is not None:
        if not str(data["name"]).strip():
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        project.name = str(data["name"]).strip()
    if "description" in data and data["description"] is not None:
        project.description = str(data["description"])
    if "slice_fields" in data and data["slice_fields"] is not None:
        project.slice_fields = _clean_names(data["slice_fields"])
    if "task_type" in data and data["task_type"] is not None:
        project.task_type = new_task
    if "metric_specs" in data and data["metric_specs"] is not None:
        raw_specs = data["metric_specs"]
    elif new_task != old_task or not project.metric_specs:
        raw_specs = default_metric_specs(new_task)
    else:
        raw_specs = project.metric_specs
    try:
        project.metric_specs = normalize_metric_specs(new_task, raw_specs)
    except MetricError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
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
    stmt = select(SessionModel).order_by(SessionModel.updated_at.desc()).limit(limit)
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
        title=(payload.title or "").strip() or "新会话",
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
    _get_or_404(db, SessionModel, session_id, "会话")
    try:
        await manager.send_message(session_id, payload.text)
    except SessionBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (RuntimeError, RpcError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))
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


# ---------------------------------------------------------------------------
# Datasets
# ---------------------------------------------------------------------------

@router.post("/datasets", status_code=201)
async def upload_dataset(
    project_id: str = Form(...),
    name: str = Form(...),
    description: str = Form(""),
    sample_id_field: str = Form("sample_id"),
    label_field: str = Form("label"),
    reference_policy: Literal["required", "optional"] = Form("required"),
    metadata_fields: str = Form(""),
    field_mapping: str = Form(""),
    file: UploadFile = File(...),
    db: DbSession = Depends(get_db),
):
    project = _get_or_404(db, Project, project_id, "项目")
    try:
        mapping = parse_field_mapping(field_mapping)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    sample_id_field = str(mapping.get("sample_id_field", sample_id_field)).strip() or "sample_id"
    label_field = str(mapping.get("label_field", label_field)).strip() or "label"
    requested_meta = mapping.get("metadata_fields") or _parse_field_list(metadata_fields)
    raw_bytes = await file.read()
    filename = file.filename or "dataset.jsonl"
    try:
        raw_rows, fmt = parse_tabular(raw_bytes, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"数据集解析失败: {exc}")

    try:
        normalized, fields, meta_names = normalize_dataset_rows(
            raw_rows,
            sample_id_field=sample_id_field,
            label_field=label_field,
            metadata_fields=requested_meta,
            task_type=project.task_type,
            reference_policy=reference_policy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    dataset_id = new_id("ds")
    work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.DATASETS_DIR / dataset_id)
    suffix = Path(filename).suffix.lower() or (".csv" if fmt == "csv" else ".jsonl")
    (work_dir / f"source{suffix}").write_bytes(raw_bytes)
    checksum = hashlib.sha256(raw_bytes).hexdigest()
    effective_mapping: dict[str, Any] = {"sample_id_field": sample_id_field, "label_field": label_field}
    if requested_meta:
        effective_mapping["metadata_fields"] = requested_meta
    dataset = Dataset(
        id=dataset_id,
        project_id=project.id,
        name=name.strip(),
        description=description,
        filename=filename,
        source_type="upload",
        source_config={"filename": filename, "suffix": suffix},
        field_mapping=effective_mapping,
        sample_id_field=sample_id_field,
        label_field=label_field,
        reference_policy=reference_policy,
        created_at=now_utc(),
    )
    finalize_dataset_rows(dataset, normalized, fields, meta_names, fmt=fmt, checksum=checksum, work_dir=work_dir)
    db.add(dataset)
    db.commit()
    return dataset_dict(dataset)


@router.post("/datasets/http", status_code=201)
async def create_dataset_http(payload: DatasetCreateHttp, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, payload.project_id, "项目")
    cfg = payload.source_config or {}
    if not str(cfg.get("url") or "").strip():
        raise HTTPException(status_code=400, detail="http 数据集必须配置 source_config.url")
    try:
        mapping = parse_field_mapping(payload.field_mapping)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if payload.metadata_fields:
        mapping["metadata_fields"] = payload.metadata_fields
    dataset = Dataset(
        id=new_id("ds"), project_id=project.id, name=payload.name.strip(), description=payload.description,
        source_type="http", source_config=cfg, field_mapping=mapping,
        reference_policy=payload.reference_policy, status="pending",
        created_at=now_utc(), updated_at=now_utc(),
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    snapshot = dataset_dict(dataset)
    asyncio.create_task(materialize_dataset(dataset.id))
    return snapshot


@router.post("/datasets/preview")
async def preview_dataset_source(request: Request):
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="预览需要上传文件或 http JSON 配置")
        raw = await upload.read()
        filename = getattr(upload, "filename", "") or "dataset.jsonl"
        try:
            rows, fmt = parse_tabular(raw, filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"数据集解析失败: {exc}")
    else:
        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="预览需要 multipart 文件或 JSON http 配置")
        cfg = (payload or {}).get("source_config") or payload or {}
        try:
            rows = await fetch_http_rows(cfg)
        except (ProviderError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        fmt = "jsonl"
    fields = list(dict.fromkeys(key for row in rows for key in row))
    return {"fields": fields, "sample_rows": rows[:20], "row_count": len(rows), "format": fmt}


@router.get("/datasets")
def list_datasets(project_id: str | None = None, db: DbSession = Depends(get_db)):
    stmt = select(Dataset).order_by(Dataset.created_at.desc())
    if project_id:
        stmt = stmt.where(Dataset.project_id == project_id)
    return [dataset_dict(d) for d in db.scalars(stmt).all()]


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: str, db: DbSession = Depends(get_db)):
    return dataset_dict(_get_or_404(db, Dataset, dataset_id, "数据集"))


@router.patch("/datasets/{dataset_id}")
def update_dataset(dataset_id: str, payload: DatasetUpdate, db: DbSession = Depends(get_db)):
    dataset = _get_or_404(db, Dataset, dataset_id, "数据集")
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        if not str(data["name"]).strip():
            raise HTTPException(status_code=400, detail="数据集名称不能为空")
        dataset.name = str(data["name"]).strip()
    db.commit()
    return dataset_dict(dataset)


@router.get("/datasets/{dataset_id}/preview")
def preview_dataset(
    dataset_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: DbSession = Depends(get_db),
):
    dataset = _get_or_404(db, Dataset, dataset_id, "数据集")
    if dataset.status != "ready":
        raise HTTPException(status_code=409, detail="数据集尚未就绪，无法预览")
    root = config.WORKSPACE_DIR.resolve() / config.DATASETS_DIR
    directory = config.WORKSPACE_DIR / config.DATASETS_DIR / dataset.id
    if directory.resolve() != root / dataset.id or directory.parent.resolve() != root:
        raise HTTPException(status_code=409, detail="数据集文件不在所属工作区内，拒绝读取")
    try:
        rows = read_jsonl(Path(dataset.artifact_path))
    except OSError:
        raise HTTPException(status_code=404, detail="数据集文件不存在")
    return {"dataset": dataset_dict(dataset), "rows": rows[offset:offset + limit], "total": len(rows), "offset": offset, "limit": limit}


# ---------------------------------------------------------------------------
# Result sets
# ---------------------------------------------------------------------------

@router.post("/results", status_code=201)
async def create_result(payload: ResultCreate, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, payload.project_id, "项目")
    dataset = _get_or_404(db, Dataset, payload.dataset_id, "数据集")
    if dataset.project_id != project.id:
        raise HTTPException(status_code=400, detail="数据集不属于当前项目")
    if payload.task_type != project.task_type:
        raise HTTPException(status_code=400, detail=f"结果集任务类型必须与项目配置一致（{project.task_type}）")
    if project.task_type == "agent":
        raise HTTPException(status_code=400, detail="Agent 第一阶段仅支持离线结果文件导入，不支持 command / HTTP 执行来源")
    if payload.provider_type == "command" and not str(payload.provider_config.get("command") or "").strip():
        raise HTTPException(status_code=400, detail="command 结果来源必须配置 command")
    if payload.provider_type == "http" and not str(payload.provider_config.get("url") or "").strip():
        raise HTTPException(status_code=400, detail="http 结果来源必须配置 url")
    try:
        mapped = validate_value_fields(payload.provider_config.get("value_fields"))
        meta = validate_metadata_fields(payload.provider_config.get("metadata_fields"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if mapped is not None:
        payload.provider_config["value_fields"] = mapped
    if meta:
        payload.provider_config["metadata_fields"] = meta
    if payload.session_id:
        _get_or_404(db, SessionModel, payload.session_id, "会话")
    result_set = ResultSet(
        id=new_id("rs"),
        project_id=project.id,
        dataset_id=dataset.id,
        name=payload.name.strip(),
        task_type=payload.task_type,
        provider_type=payload.provider_type,
        provider_config=payload.provider_config,
        sample_id_field=(payload.sample_id_field or "sample_id").strip(),
        value_field=(payload.value_field or "prediction").strip(),
        status="pending",
        session_id=payload.session_id,
        created_at=now_utc(),
        updated_at=now_utc(),
    )
    db.add(result_set)
    db.commit()
    db.refresh(result_set)
    result_set_dict_snapshot = result_set_dict(result_set)
    asyncio.create_task(materialize_result_set(result_set.id))
    return result_set_dict_snapshot


@router.post("/results/upload", status_code=201)
async def upload_result(
    project_id: str = Form(...),
    dataset_id: str = Form(...),
    name: str = Form(...),
    task_type: str = Form(...),
    sample_id_field: str = Form("sample_id"),
    value_field: str = Form("prediction"),
    value_fields: str = Form(""),
    metadata_fields: str = Form(""),
    session_id: str = Form(""),
    file: UploadFile = File(...),
    db: DbSession = Depends(get_db),
):
    project = _get_or_404(db, Project, project_id, "项目")
    dataset = _get_or_404(db, Dataset, dataset_id, "数据集")
    if dataset.project_id != project.id:
        raise HTTPException(status_code=400, detail="数据集不属于当前项目")
    if task_type != project.task_type:
        raise HTTPException(status_code=400, detail=f"结果集任务类型必须与项目配置一致（{project.task_type}）")
    if session_id:
        _get_or_404(db, SessionModel, session_id, "会话")
    mapped_fields = _parse_value_fields(value_fields)
    result_meta_fields = _parse_field_list(metadata_fields)
    raw_bytes = await file.read()
    filename = file.filename or "predictions.jsonl"
    try:
        raw_rows, _ = parse_tabular(raw_bytes, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"结果文件解析失败: {exc}")
    sample_id_field = sample_id_field.strip() or "sample_id"
    value_field = value_field.strip() or "prediction"
    dataset_rows = read_jsonl(Path(dataset.artifact_path))

    provider_config: dict[str, Any] = {"filename": filename}
    if mapped_fields is not None:
        provider_config["value_fields"] = mapped_fields
    if result_meta_fields:
        provider_config["metadata_fields"] = result_meta_fields
    result_set = ResultSet(
        id=new_id("rs"),
        project_id=project.id,
        dataset_id=dataset.id,
        name=name.strip(),
        task_type=task_type,
        provider_type="upload",
        provider_config=provider_config,
        sample_id_field=sample_id_field,
        value_field=value_field,
        status="pending",
        session_id=session_id or None,
        created_at=now_utc(),
        updated_at=now_utc(),
    )
    try:
        finalize_result_rows(result_set, raw_rows, dataset_rows)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.RESULTS_DIR / result_set.id)
    suffix = Path(filename).suffix.lower() or ".jsonl"
    (work_dir / f"source{suffix}").write_bytes(raw_bytes)
    db.add(result_set)
    db.commit()
    await emit(
        result_set.session_id,
        "result_set.status",
        {
            "result_set_id": result_set.id,
            "name": result_set.name,
            "status": result_set.status,
            "row_count": result_set.row_count,
            "summary": result_set.summary or {},
            "error": None,
        },
    )
    return result_set_dict(result_set)


@router.get("/results")
def list_results(project_id: str | None = None, dataset_id: str | None = None, db: DbSession = Depends(get_db)):
    stmt = select(ResultSet).order_by(ResultSet.created_at.desc())
    if project_id:
        stmt = stmt.where(ResultSet.project_id == project_id)
    if dataset_id:
        stmt = stmt.where(ResultSet.dataset_id == dataset_id)
    return [result_set_dict(r) for r in db.scalars(stmt).all()]


@router.get("/results/{result_id}")
def get_result(result_id: str, db: DbSession = Depends(get_db)):
    return result_set_dict(_get_or_404(db, ResultSet, result_id, "结果集"))


@router.patch("/results/{result_id}")
def update_result(result_id: str, payload: ResultUpdate, db: DbSession = Depends(get_db)):
    result = _get_or_404(db, ResultSet, result_id, "结果集")
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        if not str(data["name"]).strip():
            raise HTTPException(status_code=400, detail="结果集名称不能为空")
        result.name = str(data["name"]).strip()
    db.commit()
    return result_set_dict(result)


@router.get("/results/{result_id}/preview")
def preview_result(
    result_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: DbSession = Depends(get_db),
):
    result = _get_or_404(db, ResultSet, result_id, "结果集")
    if result.status != "ready":
        raise HTTPException(status_code=409, detail="结果集尚未就绪，无法预览")
    root = config.WORKSPACE_DIR.resolve() / config.RESULTS_DIR
    directory = config.WORKSPACE_DIR / config.RESULTS_DIR / result.id
    if directory.resolve() != root / result.id or directory.parent.resolve() != root:
        raise HTTPException(status_code=409, detail="结果集文件不在所属工作区内，拒绝读取")
    filename = str((result.provider_config or {}).get("filename") or "")
    suffix = Path(filename).suffix.lower() or ".jsonl"
    source = directory / f"source{suffix}"
    original = result.provider_type == "upload" and source.is_file()
    path = source if original else directory / "rows.jsonl"
    if not path.resolve().is_relative_to(directory.resolve()):
        raise HTTPException(status_code=409, detail="结果集文件指向工作区外，拒绝读取")
    try:
        if original:
            rows, _ = parse_tabular(path.read_bytes(), path.name)
        else:
            rows = read_jsonl(path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="结果集文件不存在")
    except ValueError:
        raise HTTPException(status_code=409, detail="结果集文件无法解析，请检查保存的文件")
    fields = list(dict.fromkeys(field for row in rows for field in row))
    dataset = db.get(Dataset, result.dataset_id)
    return {
        "result_set": result_set_dict(result),
        "dataset_name": dataset.name if dataset is not None else None,
        "view": "original" if original else "normalized",
        "fields": fields,
        "items": rows[offset:offset + limit],
        "total": len(rows), "offset": offset, "limit": limit,
    }


# ---------------------------------------------------------------------------
# Annotation jobs (agent / human derived result sets)
# ---------------------------------------------------------------------------

@router.post("/annotations", status_code=201)
def create_annotation_job(payload: AnnotationJobCreate, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, payload.project_id, "项目")
    dataset = _get_or_404(db, Dataset, payload.dataset_id, "数据集")
    if dataset.project_id != project.id:
        raise HTTPException(status_code=400, detail="数据集不属于当前项目")
    if payload.mode == "generate":
        try:
            schema = validate_generation_params(payload.output_schema)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        params = {"rubric": payload.rubric.strip(), "rule_version": payload.rule_version.strip() or "v1", "min_score": 0, "max_score": 10, "pass_threshold": None}
        source_result_set_id = None
    else:
        try:
            params = validate_annotation_params(payload.rubric, payload.rule_version, payload.min_score, payload.max_score, payload.pass_threshold)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        schema = payload.output_schema
        source_result_set_id = payload.source_result_set_id
        if source_result_set_id:
            src = _get_or_404(db, ResultSet, source_result_set_id, "标注上下文结果集")
            if src.project_id != project.id or src.dataset_id != dataset.id:
                raise HTTPException(status_code=400, detail="标注上下文结果集必须属于当前项目且使用同一数据集")
            if src.status != "ready":
                raise HTTPException(status_code=400, detail="标注上下文结果集尚未就绪")
    if payload.session_id:
        _get_or_404(db, SessionModel, payload.session_id, "会话")
    job = AnnotationJob(
        id=new_id("ann"), project_id=project.id, dataset_id=dataset.id, name=payload.name.strip(),
        annotator_type=payload.annotator_type, mode=payload.mode, rubric=params["rubric"], rule_version=params["rule_version"],
        min_score=params["min_score"], max_score=params["max_score"], pass_threshold=params["pass_threshold"],
        output_schema=schema, source_result_set_id=source_result_set_id,
        agent_profile_id="qoder", status="pending", revision=0, revisions=[],
        session_id=payload.session_id, created_at=now_utc(), updated_at=now_utc(),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return annotation_job_dict(job)


@router.get("/annotations")
def list_annotation_jobs(project_id: str | None = None, dataset_id: str | None = None, include_archived: bool = False, db: DbSession = Depends(get_db)):
    stmt = select(AnnotationJob).order_by(AnnotationJob.created_at.desc())
    if project_id:
        stmt = stmt.where(AnnotationJob.project_id == project_id)
    if dataset_id:
        stmt = stmt.where(AnnotationJob.dataset_id == dataset_id)
    if not include_archived:
        stmt = stmt.where(AnnotationJob.archived_at.is_(None))
    return [annotation_job_dict(j) for j in db.scalars(stmt).all()]


@router.get("/annotations/{job_id}")
def get_annotation_job(job_id: str, db: DbSession = Depends(get_db)):
    return annotation_job_dict(_get_or_404(db, AnnotationJob, job_id, "标注作业"))


@router.post("/annotations/{job_id}/run")
async def run_annotation_job(job_id: str, db: DbSession = Depends(get_db)):
    job = _get_or_404(db, AnnotationJob, job_id, "标注作业")
    if job.archived_at is not None:
        raise HTTPException(status_code=409, detail="已归档作业不可运行")
    if job.annotator_type != "agent":
        raise HTTPException(status_code=400, detail="人工标注作业请使用导入入口")
    if job.status == "running":
        raise HTTPException(status_code=409, detail="标注作业正在运行")
    snapshot = annotation_job_dict(job)
    asyncio.create_task(execute_annotation_job(job.id))
    return snapshot


@router.post("/annotations/{job_id}/import", status_code=201)
async def import_annotation_job_scores(job_id: str, file: UploadFile = File(...), db: DbSession = Depends(get_db)):
    job = _get_or_404(db, AnnotationJob, job_id, "标注作业")
    if job.archived_at is not None:
        raise HTTPException(status_code=409, detail="已归档作业不可导入评分")
    if job.mode == "generate":
        raise HTTPException(status_code=400, detail="generate 模式作业产出预测结果集，不支持人工评分导入")
    if job.annotator_type != "human":
        raise HTTPException(status_code=400, detail="Agent 标注作业请使用运行入口")
    if job.status == "running":
        raise HTTPException(status_code=409, detail="标注作业正在运行")
    max_upload = 5 * 1024 * 1024
    data = await file.read(max_upload + 1)
    if len(data) > max_upload:
        raise HTTPException(status_code=413, detail="标注文件不能超过 5 MiB")
    try:
        submitted, _ = parse_tabular(data, file.filename or "annotations.jsonl")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"标注文件无效：{exc}") from exc
    project = _get_or_404(db, Project, job.project_id, "项目")
    dataset = _get_or_404(db, Dataset, job.dataset_id, "数据集")
    dataset_rows = read_jsonl(Path(dataset.artifact_path))
    try:
        raw_rows = import_annotation_scores(job, dataset_rows, submitted)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rs, revision, provenance = materialize_annotation_result(job, project, dataset_rows, raw_rows, annotator="human")
    db.add(rs)
    record_annotation_revision(job, rs, revision, provenance)
    db.commit()
    db.refresh(rs)
    await emit(job.session_id, "result_set.status", {
        "result_set_id": rs.id, "name": rs.name, "status": rs.status,
        "row_count": rs.row_count, "summary": rs.summary or {}, "error": None,
    })
    response = annotation_job_dict(job)
    await emit(job.session_id, "annotation_job.status", response)
    return {"job": response, "result_set": result_set_dict(rs)}


def _annotation_job_references(db, job: AnnotationJob):
    derived = db.scalars(select(ResultSet).where(ResultSet.annotation_job_id == job.id)).all()
    rs_ids = {rs.id for rs in derived}
    active: list[EvalRun] = []
    historical: list[EvalRun] = []
    for run in db.scalars(select(EvalRun).where(EvalRun.project_id == job.project_id)).all():
        summary = run.summary or {}
        dims = (summary.get("combination") or {}).get("dimensions") or []
        referenced = (
            job.id in (summary.get("annotation_jobs") or [])
            or any(d.get("id") == job.id or d.get("annotation_source") in rs_ids for d in dims)
        )
        if not referenced:
            continue
        (active if run.status in ("queued", "running") else historical).append(run)
    return active, historical, derived, rs_ids


@router.patch("/annotations/{job_id}")
async def update_annotation_job(job_id: str, payload: AnnotationJobUpdate, db: DbSession = Depends(get_db)):
    job = _get_or_404(db, AnnotationJob, job_id, "标注作业")
    if job.archived_at is not None:
        raise HTTPException(status_code=409, detail="已归档作业不可编辑")
    if job.status == "running":
        raise HTTPException(status_code=409, detail="标注作业正在运行，无法编辑")
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="没有要修改的字段")
    name = data.get("name", job.name)
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise HTTPException(status_code=400, detail="作业名称必须是 1–200 字符")
    rubric = data.get("rubric", job.rubric)
    rule_version = data.get("rule_version", job.rule_version)
    try:
        if job.mode == "generate":
            if not isinstance(rubric, str) or len(rubric) > 8000:
                raise ValueError("generate 模式任务/规则文本不能超过 8000 字符")
            job.name = name.strip()
            job.rubric = rubric.strip()
            job.rule_version = rule_version.strip() if isinstance(rule_version, str) and rule_version.strip() else "v1"
            if "output_schema" in data:
                job.output_schema = validate_generation_params(data["output_schema"])
        else:
            params = validate_annotation_params(
                rubric, rule_version,
                data.get("min_score", job.min_score),
                data.get("max_score", job.max_score),
                data.get("pass_threshold", job.pass_threshold),
            )
            job.name = name.strip()
            job.rubric = params["rubric"]
            job.rule_version = params["rule_version"]
            job.min_score = params["min_score"]
            job.max_score = params["max_score"]
            job.pass_threshold = params["pass_threshold"]
            if "output_schema" in data and isinstance(data["output_schema"], dict):
                job.output_schema = data["output_schema"]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    job.updated_at = now_utc()
    db.commit()
    db.refresh(job)
    response = annotation_job_dict(job)
    await emit(job.session_id, "annotation_job.status", response)
    return response


@router.delete("/annotations/{job_id}")
async def delete_annotation_job(job_id: str, db: DbSession = Depends(get_db)):
    job = _get_or_404(db, AnnotationJob, job_id, "标注作业")
    if job.status == "running":
        raise HTTPException(status_code=409, detail="标注作业正在运行，无法删除")
    active, historical, derived, rs_ids = _annotation_job_references(db, job)
    if active:
        raise HTTPException(status_code=409, detail="有正在执行的运行引用此作业，请等待结束后再删除")
    dependent_jobs = db.scalars(
        select(AnnotationJob).where(AnnotationJob.source_result_set_id.in_(rs_ids), AnnotationJob.id != job.id)
    ).all() if rs_ids else []
    session_id = job.session_id
    if historical or dependent_jobs:
        # 被历史快照或其他作业引用：归档而非物理删除，保留证据链与引用完整性。
        job.archived_at = now_utc()
        job.updated_at = now_utc()
        db.commit()
        db.refresh(job)
        response = annotation_job_dict(job)
        await emit(session_id, "annotation_job.status", response)
        return {"deleted": False, "archived": True, "job": response}
    root = (config.WORKSPACE_DIR / config.RESULTS_DIR).resolve()
    dirs = []
    for rs in derived:
        directory = config.WORKSPACE_DIR / config.RESULTS_DIR / rs.id
        if directory.resolve().parent == root and (directory.exists() or directory.is_symlink()):
            dirs.append(directory)
    staging = config.WORKSPACE_DIR / ".deletions" / new_id("delete")
    moved: list[tuple[Path, Path]] = []
    try:
        if dirs:
            staging.mkdir(parents=True)
        for index, path in enumerate(dirs):
            destination = staging / str(index)
            path.rename(destination)
            moved.append((path, destination))
        for rs in derived:
            db.delete(rs)
        db.delete(job)
        db.commit()
    except Exception as exc:
        db.rollback()
        for source, destination in reversed(moved):
            destination.rename(source)
        if staging.exists():
            staging.rmdir()
        raise HTTPException(status_code=500, detail="删除未完成，数据已回滚，请检查本地文件权限后重试") from exc
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    await emit(session_id, "annotation_job.deleted", {"job_id": job_id})
    return {"deleted": True, "archived": False}


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

@router.post("/runs", status_code=201)
async def create_run(payload: RunCreate, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, payload.project_id, "项目")
    dataset = _get_or_404(db, Dataset, payload.dataset_id, "数据集")
    result_set = _get_or_404(db, ResultSet, payload.result_set_id, "结果集")
    if dataset.project_id != project.id:
        raise HTTPException(status_code=400, detail="数据集不属于当前项目")
    if result_set.dataset_id != dataset.id:
        raise HTTPException(status_code=400, detail="结果集与数据集不匹配")
    if result_set.status != "ready":
        raise HTTPException(status_code=409, detail=f"结果集尚未就绪（状态: {result_set.status}）")
    if result_set.task_type != project.task_type:
        raise HTTPException(status_code=400, detail="结果集任务类型与项目配置不一致")
    if project.task_type == "agent" and result_set.provider_type != "upload":
        raise HTTPException(status_code=400, detail="Agent 第一阶段仅支持上传的离线轨迹结果")
    job_ids: list[str] = []
    try:
        plan = None
        if payload.combination is not None:
            raise MetricError("评测模式（combination）已移除，请改用 annotation_jobs（评判作业 ID 列表）生成宽表快照")
        if payload.annotation_jobs is not None:
            if payload.metric_specs:
                raise MetricError("评判作业快照和普通指标配置不能同时提交")
            job_ids = list(dict.fromkeys(payload.annotation_jobs))
            if not 1 <= len(job_ids) <= 20:
                raise MetricError("宽表快照需要 1–20 个评判作业")
            jobs = []
            for job_id in job_ids:
                job = db.get(AnnotationJob, job_id)
                if job is None:
                    raise MetricError(f"评判作业不存在: {job_id}")
                if job.archived_at is not None:
                    raise MetricError(f"评判作业 {job_id} 已归档，不能参与执行")
                if job.project_id != project.id or job.dataset_id != dataset.id:
                    raise MetricError(f"评判作业 {job_id} 必须属于当前项目且使用同一数据集")
                if job.mode != "judge":
                    raise MetricError(f"评判作业 {job_id} 不是 judge 模式，不能生成评分列")
                if job.annotator_type == "agent":
                    revisions = job.revisions or []
                    src = db.get(ResultSet, revisions[-1]["result_set_id"]) if revisions else None
                    if src is None or src.status != "ready" or src.project_id != project.id or src.dataset_id != dataset.id or src.provider_type != "annotation":
                        raise MetricError(f"评判作业 {job_id} 尚无就绪的标注派生结果集，请先运行作业")
                jobs.append(job)
            plan = plan_from_jobs(jobs)
            specs = []
        elif project.task_type == "structured":
            raise MetricError("结构化任务必须使用评判作业生成宽表快照（annotation_jobs）")
        elif dataset.reference_policy == "optional":
            raise MetricError("允许缺少参考值的数据集需要使用评判作业生成宽表快照（annotation_jobs）")
        else:
            specs = normalize_metric_specs(project.task_type, payload.metric_specs)
    except MetricError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    session_id = payload.session_id or None
    if session_id:
        _get_or_404(db, SessionModel, session_id, "会话")
    run = EvalRun(
        id=new_id("run"),
        project_id=project.id,
        dataset_id=dataset.id,
        dataset_name=dataset.name,
        result_set_id=result_set.id,
        result_name=result_set.name,
        name=(payload.name or "").strip() or f"{result_set.name} · 评测",
        task_type=project.task_type,
        metric_specs=specs,
        slice_fields=_clean_names(payload.slice_fields),
        status="queued",
        progress=0.0,
        metrics={},
        metric_results=[],
        slices={},
        summary={"combination": plan, "annotation_jobs": job_ids} if plan is not None else {},
        session_id=session_id,
        created_at=now_utc(),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    snapshot = run_dict(run)
    asyncio.create_task(execute_run(run.id))
    return snapshot


@router.get("/runs")
def list_runs(
    project_id: str | None = None,
    dataset_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: DbSession = Depends(get_db),
):
    stmt = select(EvalRun).order_by(EvalRun.created_at.desc()).limit(limit)
    if project_id:
        stmt = stmt.where(EvalRun.project_id == project_id)
    if dataset_id:
        stmt = stmt.where(EvalRun.dataset_id == dataset_id)
    return [run_dict(r) for r in db.scalars(stmt).all()]


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: DbSession = Depends(get_db)):
    return run_dict(_get_or_404(db, EvalRun, run_id, "评测运行"))


@router.get("/runs/{run_id}/samples")
def get_run_samples(
    run_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: DbSession = Depends(get_db),
):
    run = _get_or_404(db, EvalRun, run_id, "评测运行")
    if run.status != "completed" or not run.samples_path:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}
    try:
        rows = read_jsonl(Path(run.samples_path))
    except OSError:
        rows = []
    return {"items": rows[offset : offset + limit], "total": len(rows), "limit": limit, "offset": offset}


@router.get("/runs/{run_id}/wide-table/export")
def export_wide_table(
    run_id: str,
    format: str = Query(default="csv", pattern="^(csv|xlsx)$"),
    mode: str = Query(default="folded", pattern="^(folded|expanded)$"),
    dimensions: str | None = None,
    db: DbSession = Depends(get_db),
):
    run = _get_or_404(db, EvalRun, run_id, "评测运行")
    if run.status != "completed" or not run.samples_path or not Path(run.samples_path).exists():
        raise HTTPException(status_code=409, detail="运行未完成或样本文件不存在，无法导出宽表")
    rows = read_jsonl(Path(run.samples_path))
    plan = (run.summary or {}).get("combination")
    dims = [d.strip() for d in dimensions.split(",") if d.strip()] if dimensions else None
    try:
        headers, table = build_table(rows, plan, mode, dims)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    filename = f"wide-table-{run_id}-{mode}.{format}"
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerows(table)
        content = buf.getvalue().encode("utf-8-sig")
        media = "text/csv; charset=utf-8"
    else:
        from openpyxl import Workbook

        wb = Workbook(write_only=True)
        ws = wb.create_sheet("wide_table")
        ws.append(headers)
        for row in table:
            ws.append([xlsx_safe(cell) for cell in row])
        out = io.BytesIO()
        wb.save(out)
        content = out.getvalue()
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content=content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/runs/{run_id}/human-scores")
async def backfill_human_scores(
    run_id: str, file: UploadFile = File(...), expected_revision: int = Form(..., ge=1), db: DbSession = Depends(get_db),
):
    max_upload = 5 * 1024 * 1024
    data = await file.read(max_upload + 1)
    if len(data) > max_upload:
        raise HTTPException(status_code=413, detail="人工评分文件不能超过 5 MiB")
    try:
        submitted, _ = parse_tabular(data.decode("utf-8-sig"), file.filename or "scores.jsonl")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"人工评分文件无效：{exc}") from exc
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    run = _get_or_404(db, EvalRun, run_id, "评测运行")
    plan = (run.summary or {}).get("combination")
    if run.status != "completed" or not plan:
        raise HTTPException(status_code=409, detail="只能为已完成的宽表快照导入人工评分")
    rows = read_jsonl(Path(run.samples_path))
    try:
        changed = import_human_scores(plan, rows, submitted)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if expected_revision > plan["revision"] or changed and expected_revision != plan["revision"]:
        raise HTTPException(status_code=409, detail="评测已更新，请刷新后重新导入人工评分")
    if not changed:
        return run_dict(run)
    project = _get_or_404(db, Project, run.project_id, "项目")
    report_id = new_id("rep")
    plan = {**plan, "revision": plan["revision"] + 1, "report_id": report_id}
    work_dir = Path(run.samples_path).parent
    next_path = work_dir / f"samples-r{plan['revision']}-{report_id}.jsonl"
    write_jsonl(next_path, rows)
    run.metric_results, run.slices = refresh_human_summaries(plan, rows, run.metric_results, run.slices)
    run.summary = {**run.summary, "combination": plan}
    run.samples_path = str(next_path)
    report = stage_report_record(db, project=project, candidate=run, kind="run", report_id=report_id,
                                 title=f"宽表快照报告 · {run.name} · 修订 {plan['revision']}")
    response = run_dict(run)
    db.commit()
    await emit_report_created(report)
    await emit(run.session_id, "eval.run", response)
    return response


@router.get("/runs/{run_id}/compare")
def compare_run(run_id: str, baseline: str | None = None, db: DbSession = Depends(get_db)):
    candidate = _get_or_404(db, EvalRun, run_id, "评测运行")
    if candidate.status != "completed":
        raise HTTPException(status_code=400, detail="评测尚未完成，无法对比")
    is_combination = bool((candidate.summary or {}).get("combination"))
    if baseline:
        baseline_run = _get_or_404(db, EvalRun, baseline, "基线运行")
    else:
        combination_filter = (
            EvalRun.summary["combination"].as_string().is_not(None)
            if is_combination
            else EvalRun.summary["combination"].as_string().is_(None)
        )
        baseline_run = db.scalar(
            select(EvalRun)
            .where(
                EvalRun.id != candidate.id,
                EvalRun.dataset_id == candidate.dataset_id,
                EvalRun.task_type == candidate.task_type,
                EvalRun.status == "completed",
                combination_filter,
                EvalRun.created_at <= candidate.created_at,
            )
            .order_by(EvalRun.created_at.desc())
            .limit(1)
        )
        if baseline_run is None:
            raise HTTPException(status_code=400, detail="未找到可用的基线运行，请先选择或运行一个基线版本")
    try:
        return build_comparison(db, candidate, baseline_run)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/runs/{run_id}/promotion")
async def set_promotion_approval(run_id: str, payload: PromotionDecision, db: DbSession = Depends(get_db)):
    run = _get_or_404(db, EvalRun, run_id, "评测运行")
    plan = (run.summary or {}).get("combination")
    if run.status != "completed" or not plan:
        raise HTTPException(status_code=409, detail="只能为已完成的宽表快照记录晋升批准")
    promotion = {
        "approved": payload.approved,
        "reviewer": payload.reviewer,
        "note": (payload.note or "").strip(),
        "revision": plan["revision"],
        "approved_at": iso(now_utc()),
    }
    run.summary = {**run.summary, "promotion": promotion}
    db.commit()
    response = run_dict(run)
    await emit(run.session_id, "eval.run", response)
    return response


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

@router.post("/reports", status_code=201)
async def create_report(payload: ReportCreate, db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, payload.project_id, "项目")
    candidate = _get_or_404(db, EvalRun, payload.run_id, "评测运行")
    if candidate.project_id != project.id:
        raise HTTPException(status_code=400, detail="评测运行不属于当前项目")
    if candidate.status != "completed":
        raise HTTPException(status_code=400, detail="只有已完成的评测运行才能生成报告")
    baseline_run: EvalRun | None = None
    comparison: dict[str, Any] | None = None
    if payload.kind == "comparison":
        if not payload.baseline_run_id:
            raise HTTPException(status_code=400, detail="生成对比报告必须指定 baseline_run_id")
        baseline_run = _get_or_404(db, EvalRun, payload.baseline_run_id, "基线运行")
        try:
            comparison = build_comparison(db, candidate, baseline_run)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    if payload.session_id:
        _get_or_404(db, SessionModel, payload.session_id, "会话")
    try:
        report = await create_report_record(
            db,
            project=project,
            candidate=candidate,
            kind=payload.kind,
            baseline=baseline_run,
            comparison=comparison,
            title=payload.title,
            session_id=payload.session_id,
            config=payload.config,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    markdown = Path(report.markdown_path).read_text(encoding="utf-8") if report.markdown_path else ""
    return report_dict(report, markdown=markdown)


@router.get("/reports")
def list_reports(project_id: str | None = None, run_id: str | None = None, db: DbSession = Depends(get_db)):
    stmt = select(Report).order_by(Report.created_at.desc())
    if project_id:
        stmt = stmt.where(Report.project_id == project_id)
    if run_id:
        stmt = stmt.where((Report.run_id == run_id) | (Report.baseline_run_id == run_id))
    return [report_dict(r) for r in db.scalars(stmt).all()]


@router.get("/reports/{report_id}")
def get_report(report_id: str, db: DbSession = Depends(get_db)):
    report = _get_or_404(db, Report, report_id, "报告")
    markdown = ""
    try:
        markdown = Path(report.markdown_path).read_text(encoding="utf-8")
    except OSError:
        pass
    return report_dict(report, markdown=markdown)


@router.get("/reports/{report_id}/download")
def download_report(report_id: str, db: DbSession = Depends(get_db)):
    report = _get_or_404(db, Report, report_id, "报告")
    path = Path(report.zip_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="报告文件不存在")
    return FileResponse(path, media_type="application/zip", filename=f"report-{report.id}.zip")


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------

@router.post("/demo/workflow", status_code=201)
async def prepare_workflow_demo():
    from .services.demo import seed_workflow_demo

    return await seed_workflow_demo()
