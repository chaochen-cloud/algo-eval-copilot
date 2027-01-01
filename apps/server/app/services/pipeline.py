from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .. import config
from ..db import SessionLocal
from ..eval import inspection as insp
from ..eval.execution import execute_execution
from ..eval.report_metrics import generate_ai_report, report_meta
from ..models import AgentProfile, EvalReport, EvalSpec, Execution, PipelineRun, Project
from ..utils import new_id, now_utc, read_jsonl, write_json
from . import eval_tables as table_service

ACTIVE_STATUSES = ("queued", "running", "awaiting_inspection")


def active_run_for(db, project_id: str) -> PipelineRun | None:
    return db.scalars(
        select(PipelineRun).where(PipelineRun.project_id == project_id, PipelineRun.status.in_(ACTIVE_STATUSES))
    ).first()


def sweep_orphan_runs() -> None:
    """后台 asyncio 任务不跨服务重启：启动时把残留的进行中 run 置失败。"""
    with SessionLocal() as db:
        for run in db.scalars(select(PipelineRun).where(PipelineRun.status.in_(("queued", "running")))).all():
            run.status = "failed"
            run.error = "服务重启中断"
            run.finished_at = now_utc()
        db.commit()


def resolve_pipeline_config(
    project: Project, *, spec_id: str | None = None, inspection: bool = False,
    simulated: bool | None = None, report_overrides: dict | None = None,
    report_preset: str | None = None,
) -> dict[str, Any]:
    wf = project.workflow or {}
    missing = []
    sid = spec_id or wf.get("specId")
    if not sid:
        missing.append("评测规范（workflow.specId）")
    exec_cfg = wf.get("executionConfig") or {}
    if not exec_cfg:
        missing.append("执行配置（workflow.executionConfig）")
    preset = None
    if report_preset:
        preset = next((x for x in (wf.get("reportPresets") or [])
                       if x.get("id") == report_preset or x.get("name") == report_preset), None)
        if preset is None:
            raise ValueError(f"报告配置预设不存在：{report_preset}")
    base_report = preset if preset is not None else (wf.get("reportConfig") or {})
    report_cfg = {**base_report, **(report_overrides or {})}
    if preset is not None:
        report_cfg["preset_id"] = preset.get("id")
    if not report_cfg:
        missing.append("报告配置（workflow.reportConfig）")
    if missing:
        raise ValueError("请先配置：" + "、".join(missing))
    with SessionLocal() as db:
        spec = db.get(EvalSpec, sid)
        if spec is None or not spec.dimensions:
            raise ValueError("评测规范不存在或缺少标注维度")
        agent_id = exec_cfg.get("agent_profile_id") or "qoder"
        if db.get(AgentProfile, agent_id) is None:
            raise ValueError(f"Agent 配置不存在：{agent_id}")
    return {
        "spec_id": sid, "executionConfig": exec_cfg, "reportConfig": report_cfg,
        "inspection_enabled": bool(inspection), "simulated": simulated,
    }


def _merge_workflow(db, project_id: str, **keys) -> None:
    project = db.get(Project, project_id)
    project.workflow = {**(project.workflow or {}), **keys, "updatedAt": now_utc().isoformat()}


async def run_pipeline(run_id: str) -> None:
    try:
        with SessionLocal() as db:
            run = db.get(PipelineRun, run_id)
            opts = run.options or {}
            run.status = "running"
            run.stage = "table"
            db.commit()
            upload = Path(opts["upload_path"])
            table = table_service.create_eval_table_upload(
                db, db.get(Project, run.project_id),
                name=opts.get("name") or opts.get("filename") or "流水线数据",
                data=upload.read_bytes(), filename=opts.get("filename") or upload.name,
            )
            run.eval_table_id = table.id
            _merge_workflow(db, run.project_id, evalTableId=table.id, specId=opts["spec_id"],
                            stage=max((db.get(Project, run.project_id).workflow or {}).get("stage") or 1, 2))
            db.commit()
            table_id, spec_id = table.id, opts["spec_id"]
        upload.unlink(missing_ok=True)

        with SessionLocal() as db:
            run = db.get(PipelineRun, run_id)
            if run.status == "cancelled":
                return
            run.stage = "execution"
            db.commit()
            spec = db.get(EvalSpec, spec_id)
            ecfg = opts["executionConfig"]
            simulated = opts["simulated"] if opts.get("simulated") is not None else bool(ecfg.get("simulated"))
            exe = Execution(
                id=new_id("exe"), project_id=run.project_id, eval_table_id=table_id, eval_spec_id=spec_id,
                name=f"流水线 · {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                agent_profile_id=ecfg.get("agent_profile_id") or "qoder",
                spec_snapshot={"rules": spec.rules, "dimensions": spec.dimensions, "input_columns": spec.input_columns or []},
                model=ecfg.get("model") or None, model_args=ecfg.get("model_args") or {},
                simulated=bool(simulated), concurrency=max(1, min(16, int(ecfg.get("concurrency") or 2))),
                timeout_seconds=int(ecfg.get("timeout_seconds") or 120), status="queued", created_at=now_utc(),
            )
            db.add(exe)
            db.commit()
            run.execution_id = exe.id
            _merge_workflow(db, run.project_id, executionId=exe.id, stage=3)
            db.commit()
            exe_id = exe.id
        await execute_execution(exe_id)

        with SessionLocal() as db:
            run = db.get(PipelineRun, run_id)
            if run.status == "cancelled":
                return
            exe = db.get(Execution, exe_id)
            if exe.status == "cancelled":
                run.status = "cancelled"
                run.finished_at = now_utc()
                db.commit()
                return
            if exe.status != "succeeded":
                run.status = "failed"
                run.error = exe.error or "执行未成功"
                run.finished_at = now_utc()
                db.commit()
                return
            if run.inspection_enabled:
                wf = db.get(Project, run.project_id).workflow or {}
                ratio = (wf.get("inspectionConfig") or {}).get("ratio") or 0.1
                insp.create_inspection(exe, ratio=float(ratio), name="流水线抽检")
                run.stage = "inspection"
                run.status = "awaiting_inspection"
                db.commit()
                return
        await finish_pipeline_report(run_id)
    except Exception as exc:
        with SessionLocal() as db:
            run = db.get(PipelineRun, run_id)
            if run is not None and run.status not in ("succeeded", "cancelled"):
                run.status = "failed"
                run.error = str(exc)[:500] or type(exc).__name__
                run.finished_at = now_utc()
                db.commit()


async def finish_pipeline_report(run_id: str) -> None:
    with SessionLocal() as db:
        run = db.get(PipelineRun, run_id)
        if run.report_id:
            return
        run.status = "running"
        run.stage = "report"
        db.commit()
        exe = db.get(Execution, run.execution_id)
        rows = read_jsonl(Path(exe.wide_table_path))
        counters = {"total": exe.total, "processed": exe.processed, "succeeded": exe.succeeded,
                    "warnings": exe.warnings, "failed": exe.failed}
        meta = report_meta(exe, db)
        inspection = insp.summary_from_rows(rows) if insp.load_meta(exe) else None
        rcfg = (run.options or {}).get("reportConfig") or {}
        spec_snapshot = exe.spec_snapshot or {}
        exe_name = exe.name
        project_id = run.project_id
    draft = await generate_ai_report(
        rows, spec_snapshot, counters,
        template=rcfg.get("template") or "comprehensive", custom_prompt=rcfg.get("custom_prompt"),
        model=rcfg.get("model"), execution_name=exe_name, meta=meta, inspection=inspection,
        agent_profile_id=rcfg.get("agent_profile_id"),
    )
    with SessionLocal() as db:
        run = db.get(PipelineRun, run_id)
        if run.report_id:
            return
        title = f"AI 评测报告 · {exe_name}"
        metric_config = {**draft["metric_config"], "_ai_template": draft["template"]}
        report = EvalReport(
            id=new_id("rpt"), project_id=project_id, execution_id=run.execution_id, title=title,
            metric_config=metric_config, metrics=draft["metrics"], status="ready", created_at=now_utc(),
        )
        directory = config.ensure_dir(config.WORKSPACE_DIR / config.EVAL_REPORTS_DIR / report.id)
        report.markdown_path = str(directory / "report.md")
        report.json_path = str(directory / "report.json")
        Path(report.markdown_path).write_text(draft["markdown"], encoding="utf-8")
        write_json(Path(report.json_path), {"title": title, "execution_id": run.execution_id, "meta": meta,
                                           "inspection": inspection, "metric_config": metric_config,
                                           "metrics": draft["metrics"], "ai_generated": True})
        db.add(report)
        run.report_id = report.id
        run.status = "succeeded"
        run.finished_at = now_utc()
        _merge_workflow(db, project_id, reportId=report.id, stage=5)
        db.commit()