from __future__ import annotations

import asyncio
import csv
import io
import json
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from . import config
from .db import get_db
from .models import AgentProfile, EvalReport, EvalSpec, EvalTable, Execution, PipelineRun, Project
from .serializers_eval import eval_report_dict, eval_spec_dict, eval_table_dict, execution_dict
from .services import eval_tables as table_service
from .services import specs as spec_service
from .eval.execution import execute_execution, request_cancel, prepare_in_place_retry
from .eval import inspection as insp
from .acp.adapters import adapter_for
from .acp.discovery import find_executable, expand_entry_path
from .eval.report_metrics import compute_metrics, render_markdown, generate_ai_report, report_meta, REPORT_TEMPLATES
from .utils import new_id, now_utc, read_jsonl, write_json

router = APIRouter(prefix="/api")


def _get_or_404(db: DbSession, model, ident: str, label: str):
    obj = db.get(model, ident)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{label}不存在: {ident}")
    return obj


# ---------------------------------------------------------------------------
# Stage 1 · 评测数据
# ---------------------------------------------------------------------------

@router.post("/projects/{project_id}/eval-tables", status_code=201)
async def create_eval_table(
    project_id: str,
    name: str = Form(""),
    description: str = Form(""),
    sample_id_field: str = Form("sample_id"),
    source_type: str = Form("upload"),
    source_config: str = Form(""),
    file: UploadFile | None = File(None),
    db: DbSession = Depends(get_db),
):
    project = _get_or_404(db, Project, project_id, "项目")
    try:
        if source_type == "http":
            cfg = json.loads(source_config) if source_config else {}
            table = table_service.create_eval_table_http(
                db, project, name=name, source_config=cfg, description=description, sample_id_field=sample_id_field,
            )
            asyncio.create_task(table_service.materialize_eval_table_http(table.id))
            return eval_table_dict(table)
        if file is None:
            raise HTTPException(status_code=400, detail="上传来源需要文件")
        data = await file.read()
        table = table_service.create_eval_table_upload(
            db, project, name=name, data=data, filename=file.filename or "data.jsonl",
            description=description, sample_id_field=sample_id_field,
        )
        return eval_table_dict(table)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/projects/{project_id}/eval-tables")
def list_eval_tables(project_id: str, db: DbSession = Depends(get_db)):
    tables = db.scalars(select(EvalTable).where(EvalTable.project_id == project_id).order_by(EvalTable.created_at.desc())).all()
    return [eval_table_dict(t) for t in tables]


@router.get("/eval-tables/{table_id}")
def get_eval_table(table_id: str, db: DbSession = Depends(get_db)):
    return eval_table_dict(_get_or_404(db, EvalTable, table_id, "评测表"))


@router.get("/eval-tables/{table_id}/rows")
def get_eval_table_rows(table_id: str, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: DbSession = Depends(get_db)):
    table = _get_or_404(db, EvalTable, table_id, "评测表")
    if table.status != "ready":
        raise HTTPException(status_code=409, detail=f"评测表尚未就绪（{table.status}）")
    rows, total = table_service.read_eval_rows(table, offset, limit)
    return {"items": rows, "total": total, "offset": offset, "limit": limit, "columns": table.columns}


@router.delete("/eval-tables/{table_id}")
def delete_eval_table(table_id: str, db: DbSession = Depends(get_db)):
    table = _get_or_404(db, EvalTable, table_id, "评测表")
    refs = db.scalars(select(Execution).where(Execution.eval_table_id == table_id)).all()
    if refs:
        raise HTTPException(status_code=409, detail="评测表已被执行引用，无法删除")
    db.delete(table)
    db.commit()
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Stage 2 · 评测配置
# ---------------------------------------------------------------------------

def _spec_payload(db: DbSession, project_id: str, body: dict) -> dict:
    dimensions = spec_service.validate_dimensions(body.get("dimensions"))
    input_columns = spec_service.validate_input_columns(body.get("input_columns"), None)
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("规范名称必填")
    return {
        "name": name.strip(), "description": str(body.get("description") or ""),
        "rules": str(body.get("rules") or ""), "dimensions": dimensions, "input_columns": input_columns,
    }


@router.post("/projects/{project_id}/eval-specs", status_code=201)
def create_eval_spec(project_id: str, body: dict = Body(...), db: DbSession = Depends(get_db)):
    _get_or_404(db, Project, project_id, "项目")
    try:
        payload = _spec_payload(db, project_id, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    spec = EvalSpec(id=new_id("spec"), project_id=project_id, status="ready", created_at=now_utc(), updated_at=now_utc(), **payload)
    db.add(spec)
    db.commit()
    db.refresh(spec)
    return eval_spec_dict(spec)


@router.get("/projects/{project_id}/eval-specs")
def list_eval_specs(project_id: str, db: DbSession = Depends(get_db)):
    specs = db.scalars(select(EvalSpec).where(EvalSpec.project_id == project_id).order_by(EvalSpec.created_at.desc())).all()
    return [eval_spec_dict(s) for s in specs]


@router.get("/eval-specs/{spec_id}")
def get_eval_spec(spec_id: str, db: DbSession = Depends(get_db)):
    return eval_spec_dict(_get_or_404(db, EvalSpec, spec_id, "评测规范"))


@router.patch("/eval-specs/{spec_id}")
def update_eval_spec(spec_id: str, body: dict = Body(...), db: DbSession = Depends(get_db)):
    spec = _get_or_404(db, EvalSpec, spec_id, "评测规范")
    merged = {
        "name": body.get("name", spec.name), "description": body.get("description", spec.description),
        "rules": body.get("rules", spec.rules), "dimensions": body.get("dimensions", spec.dimensions),
        "input_columns": body.get("input_columns", spec.input_columns),
    }
    try:
        payload = _spec_payload(db, spec.project_id, merged)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    for key, value in payload.items():
        setattr(spec, key, value)
    spec.version += 1
    spec.updated_at = now_utc()
    db.commit()
    db.refresh(spec)
    return eval_spec_dict(spec)


@router.delete("/eval-specs/{spec_id}")
def delete_eval_spec(spec_id: str, db: DbSession = Depends(get_db)):
    spec = _get_or_404(db, EvalSpec, spec_id, "评测规范")
    refs = db.scalars(select(Execution).where(Execution.eval_spec_id == spec_id)).all()
    if refs:
        raise HTTPException(status_code=409, detail="规范已被执行引用，无法删除")
    db.delete(spec)
    db.commit()
    return {"deleted": True}


@router.get("/eval-specs/{spec_id}/wide-preview")
def spec_wide_preview(spec_id: str, eval_table_id: str, db: DbSession = Depends(get_db)):
    spec = _get_or_404(db, EvalSpec, spec_id, "评测规范")
    table = _get_or_404(db, EvalTable, eval_table_id, "评测表")
    rows, _ = table_service.read_eval_rows(table, 0, 5)
    return spec_service.wide_preview(spec.dimensions or [], table.columns or [], rows)


@router.post("/eval-specs/generate")
async def generate_eval_spec(body: dict = Body(...), db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, body.get("project_id"), "项目")
    columns = None
    if body.get("eval_table_id"):
        table = _get_or_404(db, EvalTable, body["eval_table_id"], "评测表")
        if table.project_id != project.id:
            raise HTTPException(status_code=400, detail="评测表不属于当前项目")
        columns = table.columns or []
    if body.get("agent_profile_id"):
        _get_or_404(db, AgentProfile, str(body["agent_profile_id"]), "Agent 配置")
    try:
        draft = await spec_service.generate_spec_draft(body.get("description"), columns, body.get("model"), agent_profile_id=body.get("agent_profile_id"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI 生成规范失败：{str(exc)[:300]}")
    return draft


# ---------------------------------------------------------------------------
# Stage 3 · 评测执行
# ---------------------------------------------------------------------------

@router.post("/executions", status_code=201)
async def create_execution(body: dict = Body(...), db: DbSession = Depends(get_db)):
    project = _get_or_404(db, Project, body.get("project_id"), "项目")
    table = _get_or_404(db, EvalTable, body.get("eval_table_id"), "评测表")
    spec = _get_or_404(db, EvalSpec, body.get("eval_spec_id"), "评测规范")
    if table.project_id != project.id or spec.project_id != project.id:
        raise HTTPException(status_code=400, detail="评测表与规范须属于当前项目")
    if table.status != "ready":
        raise HTTPException(status_code=409, detail="评测表尚未就绪")
    if not spec.dimensions:
        raise HTTPException(status_code=400, detail="规范缺少标注维度")
    snapshot = {"rules": spec.rules, "dimensions": spec.dimensions, "input_columns": spec.input_columns or []}
    agent_id = str(body.get("agent_profile_id") or "qoder")
    _get_or_404(db, AgentProfile, agent_id, "Agent 配置")
    custom_name = str(body.get("name") or "").strip()
    default_name = f"{table.name} · {spec.name} · {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    exe = Execution(
        id=new_id("exe"), project_id=project.id, eval_table_id=table.id, eval_spec_id=spec.id,
        name=custom_name or default_name, agent_profile_id=agent_id,
        spec_snapshot=snapshot, model=body.get("model") or None, model_args=body.get("model_args") or {},
        simulated=bool(body.get("simulated")), concurrency=max(1, min(16, int(body.get("concurrency") or 2))),
        timeout_seconds=int(body.get("timeout_seconds") or 120), status="queued", created_at=now_utc(),
    )
    db.add(exe)
    db.commit()
    db.refresh(exe)
    asyncio.create_task(execute_execution(exe.id))
    return execution_dict(exe)


@router.get("/projects/{project_id}/executions")
def list_executions(project_id: str, db: DbSession = Depends(get_db)):
    exes = db.scalars(select(Execution).where(Execution.project_id == project_id).order_by(Execution.created_at.desc())).all()
    return [execution_dict(e) for e in exes]


@router.get("/executions/{execution_id}")
def get_execution(execution_id: str, db: DbSession = Depends(get_db)):
    return execution_dict(_get_or_404(db, Execution, execution_id, "执行"))


@router.post("/executions/{execution_id}/cancel")
def cancel_execution(execution_id: str, db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if exe.status not in ("queued", "running"):
        raise HTTPException(status_code=409, detail="执行已结束，无法取消")
    request_cancel(execution_id)
    return execution_dict(exe)


@router.post("/executions/{execution_id}/retry-failed")
async def retry_failed_execution(execution_id: str, db: DbSession = Depends(get_db)):
    _get_or_404(db, Execution, execution_id, "执行")
    try:
        seed_rows, run_ids = prepare_in_place_retry(db, execution_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    asyncio.create_task(execute_execution(execution_id, seed_rows=seed_rows, run_sample_ids=run_ids, in_place=True))
    return execution_dict(db.get(Execution, execution_id))


@router.delete("/executions/{execution_id}")
def delete_execution(execution_id: str, db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if exe.status in ("queued", "running"):
        raise HTTPException(status_code=409, detail="执行进行中，无法删除；请先取消或等待结束")
    reports = db.scalars(select(EvalReport).where(EvalReport.execution_id == execution_id)).all()
    report_dirs = [config.WORKSPACE_DIR / config.EVAL_REPORTS_DIR / r.id for r in reports]
    deleted_report_ids = {r.id for r in reports}
    for report in reports:
        db.delete(report)
    db.delete(exe)
    project = db.get(Project, exe.project_id)
    wf = dict(project.workflow or {})
    if wf.get("executionId") == execution_id:
        wf["executionId"] = None
    if wf.get("reportId") in deleted_report_ids:
        wf["reportId"] = None
    project.workflow = wf
    for run in db.scalars(select(PipelineRun).where(PipelineRun.report_id.in_(deleted_report_ids))).all():
        run.report_id = None
    db.commit()
    exe_dir = config.WORKSPACE_DIR / config.EXECUTIONS_DIR / execution_id
    if exe_dir.exists():
        shutil.rmtree(exe_dir, ignore_errors=True)
    for directory in report_dirs:
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)
    return {"deleted": True, "reports_deleted": len(reports)}


@router.get("/executions/{execution_id}/wide-rows")
def get_execution_wide_rows(execution_id: str, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if not exe.wide_table_path or not Path(exe.wide_table_path).exists():
        return {"items": [], "total": 0, "offset": offset, "limit": limit}
    rows = read_jsonl(Path(exe.wide_table_path))
    return {"items": rows[offset:offset + limit], "total": len(rows), "offset": offset, "limit": limit}


@router.get("/executions/{execution_id}/samples/{sample_id}/process")
def get_sample_process(execution_id: str, sample_id: str, db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if not exe.process_dir:
        raise HTTPException(status_code=404, detail="无过程记录")
    path = Path(exe.process_dir) / f"{sample_id}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="该样本暂无过程记录")
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/executions/{execution_id}/samples")
def list_execution_samples(
    execution_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    status: str = Query(""),
    db: DbSession = Depends(get_db),
):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    counts = {"succeeded": 0, "succeeded_with_errors": 0, "failed": 0, "pending": 0}
    if not exe.process_dir or not Path(exe.process_dir).exists():
        return {"items": [], "total": 0, "offset": offset, "limit": limit, "counts": counts}
    entries = []
    for file in sorted(Path(exe.process_dir).glob("*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except ValueError:
            continue
        sample_status = data.get("status", "pending")
        counts[sample_status] = counts.get(sample_status, 0) + 1
        entries.append({
            "sample_id": data.get("sample_id"), "status": sample_status,
            "field_errors": data.get("field_errors") or {}, "error": data.get("error"),
            "retried": data.get("retried", False), "duration_ms": data.get("duration_ms"),
        })
    if status:
        entries = [e for e in entries if e["status"] == status]
    total = len(entries)
    return {"items": entries[offset:offset + limit], "total": total, "offset": offset, "limit": limit, "counts": counts}


# ---------------------------------------------------------------------------
# Stage 4 · 评测抽检（人工打标，结果写入宽表 inspection.* 列，无独立表）
# ---------------------------------------------------------------------------

def _inspection_exe(db: DbSession, execution_id: str) -> Execution:
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if exe.status not in ("succeeded", "cancelled", "failed"):
        raise HTTPException(status_code=409, detail="执行尚未结束，无法抽检")
    if not exe.wide_table_path or not Path(exe.wide_table_path).exists():
        raise HTTPException(status_code=409, detail="执行无宽表结果")
    return exe


@router.post("/executions/{execution_id}/inspection", status_code=201)
def create_inspection(execution_id: str, body: dict = Body(...), db: DbSession = Depends(get_db)):
    exe = _inspection_exe(db, execution_id)
    if insp.load_meta(exe) is not None:
        raise HTTPException(status_code=409, detail="该执行已有抽检；如需重新抽样请先删除现有抽检")
    try:
        ratio = float(body.get("ratio", 0.1))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="抽样比例必须为数字")
    seed = body.get("seed")
    try:
        meta = insp.create_inspection(exe, ratio=ratio, name=str(body.get("name") or "").strip(), seed=int(seed) if seed is not None else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    rows = read_jsonl(Path(exe.wide_table_path))
    return {"meta": meta, "counters": insp.counters(rows), "summary": insp.summary_from_rows(rows)}


@router.get("/executions/{execution_id}/inspection")
def get_inspection(execution_id: str, db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    meta = insp.load_meta(exe)
    if meta is None:
        return {"exists": False}
    rows = read_jsonl(Path(exe.wide_table_path)) if exe.wide_table_path and Path(exe.wide_table_path).exists() else []
    return {"exists": True, "meta": meta, "counters": insp.counters(rows), "summary": insp.summary_from_rows(rows)}


@router.get("/executions/{execution_id}/inspection/items")
def list_inspection_items(
    execution_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=200),
    verdict: str = Query(""),
    db: DbSession = Depends(get_db),
):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if insp.load_meta(exe) is None:
        return {"items": [], "total": 0, "offset": offset, "limit": limit, "counts": {}}
    rows = read_jsonl(Path(exe.wide_table_path))
    sampled = [r for r in rows if r.get(insp.COL_VERDICT)]
    counts = insp.counters(rows)
    if verdict == "pending":
        sampled = [r for r in sampled if r.get(insp.COL_VERDICT) == "pending"]
    elif verdict:
        sampled = [r for r in sampled if r.get(insp.COL_VERDICT) == verdict]
    total = len(sampled)
    return {"items": sampled[offset:offset + limit], "total": total, "offset": offset, "limit": limit, "counts": counts}


@router.patch("/executions/{execution_id}/inspection/items/{sample_id}")
def score_inspection_item(execution_id: str, sample_id: str, body: dict = Body(...), db: DbSession = Depends(get_db)):
    exe = _inspection_exe(db, execution_id)
    if insp.load_meta(exe) is None:
        raise HTTPException(status_code=404, detail="该执行尚无抽检")
    try:
        meta = insp.set_verdict(exe, sample_id, str(body.get("verdict") or ""), body.get("note"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    rows = read_jsonl(Path(exe.wide_table_path))
    return {"meta": meta, "counters": insp.counters(rows), "summary": insp.summary_from_rows(rows)}


@router.delete("/executions/{execution_id}/inspection")
def delete_inspection(execution_id: str, db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if insp.load_meta(exe) is None:
        raise HTTPException(status_code=404, detail="该执行尚无抽检")
    insp.delete_inspection(exe)
    return {"deleted": True}


@router.get("/executions/{execution_id}/inspection/stats")
def inspection_stats(execution_id: str, db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if insp.load_meta(exe) is None:
        return {"exists": False}
    rows = read_jsonl(Path(exe.wide_table_path)) if exe.wide_table_path and Path(exe.wide_table_path).exists() else []
    return {"exists": True, "summary": insp.summary_from_rows(rows)}


_models_cache: dict[str, dict[str, Any]] = {}


@router.get("/agents/{agent_id}/models")
async def list_agent_models(agent_id: str, db: DbSession = Depends(get_db)):
    agent = _get_or_404(db, AgentProfile, agent_id, "Agent 配置")
    adapter = adapter_for({"kind": agent.kind, "command": agent.command, "env": agent.env or {}})
    if adapter.list_models_args is None:
        return {"models": [], "error": "该 Agent 不支持列出模型"}
    config_key = json.dumps([agent.command, agent.args or [], agent.env or {}], sort_keys=True, ensure_ascii=False)
    now = time.monotonic()
    cached = _models_cache.get(agent_id)
    if cached and cached["config_key"] == config_key and now - cached["at"] < 300 and cached["models"]:
        return {"models": cached["models"]}
    try:
        env = agent.env or {}
        command = find_executable(expand_entry_path(agent.command, env), env) or agent.command
        proc = await asyncio.create_subprocess_exec(
            command, *adapter.list_models_args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        models = adapter.parse_models(stdout.decode("utf-8", errors="replace"))
        _models_cache[agent_id] = {"at": now, "models": models, "config_key": config_key}
        return {"models": models}
    except Exception as exc:
        return {"models": [], "error": str(exc)[:200]}


# ---------------------------------------------------------------------------
# Stage 4 · 评测报告
# ---------------------------------------------------------------------------

@router.post("/executions/{execution_id}/reports", status_code=201)
def create_report(execution_id: str, body: dict = Body(...), db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if exe.status not in ("succeeded", "cancelled", "failed"):
        raise HTTPException(status_code=409, detail="执行尚未结束，无法生成报告")
    if not exe.wide_table_path or not Path(exe.wide_table_path).exists():
        raise HTTPException(status_code=409, detail="执行无宽表结果")
    metric_config = body.get("metric_config") or {}
    rows = read_jsonl(Path(exe.wide_table_path))
    result = compute_metrics(rows, metric_config)
    title = str(body.get("title") or "").strip() or f"评测报告 · {exe.name}"
    meta = report_meta(exe, db)
    inspection = insp.summary_from_rows(rows) if insp.load_meta(exe) else None
    markdown = render_markdown(title, exe.name, result, metric_config, meta=meta)
    if inspection:
        markdown += "\n" + insp.render_inspection(inspection)
    report = EvalReport(
        id=new_id("rpt"), project_id=exe.project_id, execution_id=exe.id, title=title,
        metric_config=metric_config, metrics=result, status="ready", created_at=now_utc(),
    )
    directory = config.ensure_dir(config.WORKSPACE_DIR / config.EVAL_REPORTS_DIR / report.id)
    report.markdown_path = str(directory / "report.md")
    report.json_path = str(directory / "report.json")
    Path(report.markdown_path).write_text(markdown, encoding="utf-8")
    write_json(Path(report.json_path), {"title": title, "execution_id": exe.id, "meta": meta, "inspection": inspection, "metric_config": metric_config, "metrics": result})
    db.add(report)
    db.commit()
    db.refresh(report)
    return eval_report_dict(report, markdown=markdown)


@router.get("/report-templates")
def list_report_templates():
    return {"templates": REPORT_TEMPLATES}


@router.post("/executions/{execution_id}/ai-report", status_code=201)
async def create_ai_report(execution_id: str, body: dict = Body(...), db: DbSession = Depends(get_db)):
    exe = _get_or_404(db, Execution, execution_id, "执行")
    if exe.status not in ("succeeded", "cancelled", "failed"):
        raise HTTPException(status_code=409, detail="执行尚未结束，无法生成报告")
    if not exe.wide_table_path or not Path(exe.wide_table_path).exists():
        raise HTTPException(status_code=409, detail="执行无宽表结果")
    rows = read_jsonl(Path(exe.wide_table_path))
    counters = {"total": exe.total, "processed": exe.processed, "succeeded": exe.succeeded, "warnings": exe.warnings, "failed": exe.failed}
    meta = report_meta(exe, db)
    inspection = insp.summary_from_rows(rows) if insp.load_meta(exe) else None
    agent_id = str(body.get("agent_profile_id") or exe.agent_profile_id or "qoder")
    _get_or_404(db, AgentProfile, agent_id, "Agent 配置")
    try:
        draft = await generate_ai_report(
            rows, exe.spec_snapshot or {}, counters,
            template=body.get("template") or "comprehensive",
            custom_prompt=body.get("custom_prompt"), model=body.get("model"), execution_name=exe.name,
            meta=meta, inspection=inspection, agent_profile_id=agent_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI 生成报告失败：{str(exc)[:300]}")
    title = str(body.get("title") or "").strip() or f"AI 评测报告 · {exe.name}"
    metric_config = {**draft["metric_config"], "_ai_template": draft["template"]}
    report = EvalReport(
        id=new_id("rpt"), project_id=exe.project_id, execution_id=exe.id, title=title,
        metric_config=metric_config, metrics=draft["metrics"], status="ready", created_at=now_utc(),
    )
    directory = config.ensure_dir(config.WORKSPACE_DIR / config.EVAL_REPORTS_DIR / report.id)
    report.markdown_path = str(directory / "report.md")
    report.json_path = str(directory / "report.json")
    Path(report.markdown_path).write_text(draft["markdown"], encoding="utf-8")
    write_json(Path(report.json_path), {"title": title, "execution_id": exe.id, "meta": meta, "inspection": inspection, "metric_config": metric_config, "metrics": draft["metrics"], "ai_generated": True})
    db.add(report)
    db.commit()
    db.refresh(report)
    return eval_report_dict(report, markdown=draft["markdown"])


@router.get("/projects/{project_id}/eval-reports")
def list_reports(project_id: str, db: DbSession = Depends(get_db)):
    reports = db.scalars(select(EvalReport).where(EvalReport.project_id == project_id).order_by(EvalReport.created_at.desc())).all()
    return [eval_report_dict(r) for r in reports]


@router.get("/eval-reports/{report_id}")
def get_report(report_id: str, db: DbSession = Depends(get_db)):
    report = _get_or_404(db, EvalReport, report_id, "报告")
    markdown = Path(report.markdown_path).read_text(encoding="utf-8") if report.markdown_path and Path(report.markdown_path).exists() else ""
    return eval_report_dict(report, markdown=markdown)


@router.get("/eval-reports/{report_id}/download")
def download_report(report_id: str, format: str = Query("md"), db: DbSession = Depends(get_db)):
    report = _get_or_404(db, EvalReport, report_id, "报告")
    exe = db.get(Execution, report.execution_id)
    if format == "json":
        path = Path(report.json_path)
        return Response(path.read_bytes(), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{report.id}.json"'})
    if format == "csv":
        if exe is None or not exe.wide_table_path or not Path(exe.wide_table_path).exists():
            raise HTTPException(status_code=409, detail="无宽表结果")
        rows = read_jsonl(Path(exe.wide_table_path))
        headers: list[str] = []
        for row in rows:
            for key in row:
                if key not in headers:
                    headers.append(key)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([json.dumps(row.get(h), ensure_ascii=False) if isinstance(row.get(h), (dict, list)) else row.get(h) for h in headers])
        return Response("\ufeff" + buffer.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{report.id}.csv"'})
    markdown = Path(report.markdown_path).read_text(encoding="utf-8") if report.markdown_path else ""
    return Response(markdown, media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="{report.id}.md"'})


@router.delete("/eval-reports/{report_id}")
def delete_report(report_id: str, db: DbSession = Depends(get_db)):
    report = _get_or_404(db, EvalReport, report_id, "报告")
    project = db.get(Project, report.project_id)
    wf = dict(project.workflow or {})
    if wf.get("reportId") == report_id:
        wf["reportId"] = None
        project.workflow = wf
    for run in db.scalars(select(PipelineRun).where(PipelineRun.report_id == report_id)).all():
        run.report_id = None
    db.delete(report)
    db.commit()
    directory = config.WORKSPACE_DIR / config.EVAL_REPORTS_DIR / report_id
    if directory.exists():
        shutil.rmtree(directory, ignore_errors=True)
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Demo（新四阶段流程，模拟执行）
# ---------------------------------------------------------------------------

_demo_lock = asyncio.Lock()


@router.post("/demo/eval", status_code=201)
async def seed_demo_eval():
    from .services.demo_eval import seed_eval_demo

    async with _demo_lock:
        return await seed_eval_demo()

# ---------------------------------------------------------------------------
# 配置驱动的一键流水线（上传数据 → 按已存配置自动推进到报告）
# ---------------------------------------------------------------------------

@router.post("/projects/{project_id}/pipeline-runs", status_code=201)
async def create_pipeline_run(
    project_id: str,
    file: UploadFile = File(...),
    name: str = Form(""),
    spec_id: str = Form(""),
    inspection: bool = Form(False),
    simulated: str = Form(""),
    report_template: str = Form(""),
    report_prompt: str = Form(""),
    report_agent: str = Form(""),
    report_model: str = Form(""),
    report_preset: str = Form(""),
    db: DbSession = Depends(get_db),
):
    from .services import pipeline as pipeline_service
    from .serializers_eval import pipeline_run_dict

    project = _get_or_404(db, Project, project_id, "项目")
    if pipeline_service.active_run_for(db, project_id) is not None:
        raise HTTPException(status_code=409, detail="该项目已有进行中的流水线运行，请等待完成或取消")
    overrides = {}
    if report_template:
        overrides["template"] = report_template
    if report_prompt:
        overrides["custom_prompt"] = report_prompt
    if report_agent:
        overrides["agent_profile_id"] = report_agent
    if report_model:
        overrides["model"] = report_model
    sim = None if simulated == "" else simulated.lower() in ("1", "true", "yes")
    try:
        resolved = pipeline_service.resolve_pipeline_config(
            project, spec_id=spec_id or None, inspection=inspection, simulated=sim, report_overrides=overrides,
            report_preset=report_preset or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    data = await file.read()
    run = PipelineRun(
        id=new_id("prun"), project_id=project_id, status="queued", stage="table",
        inspection_enabled=inspection, options={**resolved, "name": name, "filename": file.filename or "upload.csv"},
        created_at=now_utc(),
    )
    directory = config.ensure_dir(config.WORKSPACE_DIR / ".pipeline" / run.id)
    upload_path = directory / "upload.bin"
    upload_path.write_bytes(data)
    run.options = {**run.options, "upload_path": str(upload_path)}
    db.add(run)
    db.commit()
    db.refresh(run)
    asyncio.create_task(pipeline_service.run_pipeline(run.id))
    return pipeline_run_dict(run)


@router.get("/pipeline-runs/{run_id}")
def get_pipeline_run(run_id: str, db: DbSession = Depends(get_db)):
    from .serializers_eval import pipeline_run_dict

    return pipeline_run_dict(_get_or_404(db, PipelineRun, run_id, "流水线运行"))


@router.get("/projects/{project_id}/pipeline-runs")
def list_pipeline_runs(project_id: str, db: DbSession = Depends(get_db)):
    from .serializers_eval import pipeline_run_dict

    runs = db.scalars(select(PipelineRun).where(PipelineRun.project_id == project_id).order_by(PipelineRun.created_at.desc())).all()
    return [pipeline_run_dict(r) for r in runs]


@router.post("/pipeline-runs/{run_id}/continue")
async def continue_pipeline_run(run_id: str, db: DbSession = Depends(get_db)):
    from .services import pipeline as pipeline_service
    from .serializers_eval import pipeline_run_dict

    run = _get_or_404(db, PipelineRun, run_id, "流水线运行")
    if run.report_id:
        return pipeline_run_dict(run)
    if run.status != "awaiting_inspection":
        raise HTTPException(status_code=409, detail="仅等待人工抽检的运行可继续")
    exe = db.get(Execution, run.execution_id)
    meta = insp.load_meta(exe) if exe else None
    if not meta or meta.get("status") != "completed":
        raise HTTPException(status_code=409, detail="抽检未评完，请先在界面完成人工判定")
    run.status = "running"
    db.commit()
    db.refresh(run)
    asyncio.create_task(pipeline_service.finish_pipeline_report(run.id))
    return pipeline_run_dict(run)


@router.post("/pipeline-runs/{run_id}/cancel")
def cancel_pipeline_run(run_id: str, db: DbSession = Depends(get_db)):
    from .serializers_eval import pipeline_run_dict

    run = _get_or_404(db, PipelineRun, run_id, "流水线运行")
    if run.status in ("succeeded", "failed", "cancelled"):
        raise HTTPException(status_code=409, detail="运行已结束，无法取消")
    if run.execution_id:
        request_cancel(run.execution_id)
    run.status = "cancelled"
    run.finished_at = now_utc()
    db.commit()
    db.refresh(run)
    return pipeline_run_dict(run)


@router.delete("/pipeline-runs/{run_id}")
def delete_pipeline_run(run_id: str, db: DbSession = Depends(get_db)):
    run = _get_or_404(db, PipelineRun, run_id, "流水线运行")
    if run.execution_id:
        exe = db.get(Execution, run.execution_id)
        if exe is not None:
            if exe.status in ("queued", "running"):
                raise HTTPException(status_code=409, detail="执行进行中，无法删除；请先取消或等待结束")
            delete_execution(run.execution_id, db)
    db.delete(run)
    db.commit()
    return {"deleted": True}
