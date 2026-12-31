from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .. import config
from ..db import SessionLocal
from ..events import emit
from ..models import EvalTable, Execution, Session
from ..utils import new_id, now_utc, read_jsonl, write_json
from ..acp.judge import JudgeError, Judge, judge_pool
from .structured import parse_annotations
from ..services.specs import field_schema

_cancel_events: dict[str, asyncio.Event] = {}
_running: dict[str, list[asyncio.Task]] = {}

# 获取裁判连接（启动进程+握手）的独立超时，与单样本评判超时分离，
# 避免高并发下「等连接」误用样本超时导致整轮中止。
CONNECT_TIMEOUT_SECONDS = 90


def request_cancel(execution_id: str) -> bool:
    event = _cancel_events.get(execution_id)
    if event is None:
        return False
    event.set()
    for task in _running.get(execution_id, []):
        task.cancel()
    return True


def _simulated_value(field: dict[str, Any], seed: str) -> Any:
    digest = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
    ftype = field["type"]
    if ftype in ("number", "integer"):
        lo, hi = field.get("score_range", [0, 10])
        value = lo + (digest % 1000) / 1000 * (hi - lo)
        return int(round(value)) if ftype == "integer" else round(value, 2)
    if ftype == "enum":
        options = field.get("enum") or ["PASS"]
        return options[digest % len(options)]
    if ftype == "boolean":
        return digest % 2 == 0
    if ftype == "array":
        return []
    return "模拟标注"


def _simulate(row: dict, dimensions: list[dict]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for dim in dimensions:
        for field in dim["fields"]:
            column = f"{dim['id']}.{field['key']}"
            values[column] = _simulated_value(field, f"{row.get('sample_id')}:{column}")
    text = json.dumps(values, ensure_ascii=False)
    return {"text": text, "acp_session_id": f"sim-{new_id('s')}", "prompt": "（模拟执行，未调用真实模型）"}


async def execute_execution(execution_id: str, *, seed_rows: list[dict] | None = None, run_sample_ids: set[str] | None = None, in_place: bool = False) -> None:
    seed_rows = seed_rows or []
    with SessionLocal() as db:
        execution = db.get(Execution, execution_id)
        if execution is None or execution.status not in ("queued", "running"):
            return
        table = db.get(EvalTable, execution.eval_table_id)
        if table is None or not table.artifact_path:
            execution.status = "failed"
            execution.error = "评测表不存在或无数据"
            execution.finished_at = now_utc()
            db.commit()
            return
        spec = execution.spec_snapshot or {}
        dimensions = spec.get("dimensions") or []
        model = execution.model
        model_args = execution.model_args or {}
        agent_profile_id = execution.agent_profile_id
        concurrency = max(1, execution.concurrency)
        timeout = execution.timeout_seconds
        simulated = bool(execution.simulated)
        project_id = execution.project_id
        rows = read_jsonl(Path(table.artifact_path))
        if in_place and execution.session_id:
            session_id = execution.session_id
            existing_session = db.get(Session, session_id)
            if existing_session is not None:
                existing_session.status = "running"
        else:
            session = Session(
                id=new_id("ses"), project_id=project_id, agent_profile_id=execution.agent_profile_id,
                kind="execution",
                title=f"评测执行 · {execution.name or execution.id}", status="running",
                workspace_path=str(config.WORKSPACE_DIR / config.EXECUTIONS_DIR / execution_id),
            )
            db.add(session)
            execution.session_id = session.id
            session_id = session.id
        execution.status = "running"
        execution.total = len(rows)
        execution.processed = len(seed_rows)
        execution.succeeded = len(seed_rows)
        execution.warnings = 0
        execution.failed = 0
        execution.error = None
        execution.started_at = now_utc()
        execution.finished_at = None
        work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.EXECUTIONS_DIR / execution_id)
        process_dir = config.ensure_dir(work_dir / "process")
        wide_path = work_dir / "wide_rows.jsonl"
        execution.wide_table_path = str(wide_path)
        execution.process_dir = str(process_dir)
        db.commit()
        schema = field_schema(dimensions)
        params = {
            "rules": spec.get("rules") or "", "dimensions": dimensions,
            "field_schema": schema, "input_columns": spec.get("input_columns") or [],
            "timeout_seconds": timeout, "concurrency": concurrency, "isolate_errors": True,
        }

    cancel_event = asyncio.Event()
    _cancel_events[execution_id] = cancel_event
    wide_file = open(wide_path, "w", encoding="utf-8")
    for seed in seed_rows:
        wide_file.write(json.dumps(seed, ensure_ascii=False) + "\n")
    wide_file.flush()
    lock = asyncio.Lock()
    counters = {"processed": len(seed_rows), "succeeded": len(seed_rows), "warnings": 0, "failed": 0}
    judge = None if simulated else Judge.from_database(model, model_args, agent_profile_id)
    pending: asyncio.Queue = asyncio.Queue()
    for row in rows:
        if run_sample_ids is None or str(row.get("sample_id")) in run_sample_ids:
            pending.put_nowait(row)

    async def emit_progress() -> None:
        await emit(session_id, "execution.progress", {
            "execution_id": execution_id, "total": len(rows), **counters,
        })

    async def record_row(row, status, result, values, field_errors, error, duration_ms, retried=False) -> None:
        sample_id = str(row.get("sample_id"))
        wide_row = {**row, **values}
        process = {
            "sample_id": sample_id, "status": status, "prompt": result.get("prompt", ""),
            "raw_output": result.get("text", ""), "acp_session_id": result.get("acp_session_id"),
            "parsed": values, "field_errors": field_errors, "error": error, "duration_ms": duration_ms,
            "retried": retried,
        }
        async with lock:
            wide_file.write(json.dumps(wide_row, ensure_ascii=False) + "\n")
            wide_file.flush()
            write_json(process_dir / f"{sample_id}.json", process)
            counters["processed"] += 1
            if status == "failed":
                counters["failed"] += 1
            elif status == "succeeded_with_errors":
                counters["warnings"] += 1
            else:
                counters["succeeded"] += 1
            with SessionLocal() as db:
                exe = db.get(Execution, execution_id)
                exe.processed = counters["processed"]
                exe.succeeded = counters["succeeded"]
                exe.warnings = counters["warnings"]
                exe.failed = counters["failed"]
                db.commit()
            await emit_progress()
            await emit(session_id, "execution.sample", {
                "execution_id": execution_id, "sample_id": sample_id,
                "status": status, "field_errors": field_errors, "error": error,
            })

    async def fail_row(row, error: str) -> None:
        await record_row(row, "failed", {"text": "", "acp_session_id": None, "prompt": ""}, {}, {}, error, 0)

    async def handle_row(connection, row: dict) -> None:
        sample_id = str(row.get("sample_id"))
        started = time.monotonic()

        async def attempt() -> tuple[str, dict, dict, dict, str | None]:
            try:
                if simulated:
                    await asyncio.sleep(0.05)
                    res = _simulate(row, dimensions)
                else:
                    res = await asyncio.wait_for(
                        connection.annotate_one({"key": sample_id, "row": row}, params, work_dir),
                        timeout=timeout,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return "failed", {"text": "", "acp_session_id": None, "prompt": ""}, {}, {}, str(exc)[:300] or "标注失败"
            vals, ferrs, ok = parse_annotations(res.get("text", ""), dimensions)
            if not ok:
                return "failed", res, {}, ferrs, ferrs.get("_json", "输出解析失败")
            if ferrs:
                return "succeeded_with_errors", res, vals, ferrs, None
            return "succeeded", res, vals, ferrs, None

        status, result, values, field_errors, error = await attempt()
        retried = False
        if status == "failed" and not simulated:
            retried = True
            status, result, values, field_errors, error = await attempt()
        await record_row(row, status, result, values, field_errors, error, int((time.monotonic() - started) * 1000), retried)

    async def worker() -> None:
        connection = None
        healthy = False
        try:
            while not cancel_event.is_set():
                try:
                    row = pending.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if simulated:
                    await handle_row(None, row)
                    continue
                if connection is None:
                    try:
                        connection = await asyncio.wait_for(judge_pool.acquire(judge), timeout=CONNECT_TIMEOUT_SECONDS)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        await fail_row(row, f"获取裁判连接失败：{str(exc) or type(exc).__name__}")
                        continue
                healthy = False
                try:
                    await handle_row(connection, row)
                    healthy = True
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    healthy = False
                    release = asyncio.create_task(judge_pool.release(connection, healthy=False))
                    connection = None
                    try:
                        await asyncio.shield(release)
                    except asyncio.CancelledError:
                        await release
                        raise
                    await fail_row(row, f"样本处理异常：{str(exc) or type(exc).__name__}")
        finally:
            if connection is not None:
                release = asyncio.create_task(judge_pool.release(connection, healthy=healthy))
                try:
                    await asyncio.shield(release)
                except asyncio.CancelledError:
                    await release
                    raise

    await emit(session_id, "execution.status", {"execution_id": execution_id, "status": "running", "total": len(rows)})
    tasks = [asyncio.create_task(worker()) for _ in range(min(concurrency, max(1, len(rows))))]
    _running[execution_id] = tasks
    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    except Exception as exc:
        message = str(exc) or f"{type(exc).__name__}（执行异常，无详细信息）"
        with SessionLocal() as db:
            exe = db.get(Execution, execution_id)
            exe.status = "failed"
            exe.error = message[:500]
            exe.finished_at = now_utc()
            ses = db.get(Session, session_id)
            if ses is not None:
                ses.status = "idle"
            db.commit()
        await emit(session_id, "execution.status", {"execution_id": execution_id, "status": "failed", "error": message[:300]})
        wide_file.close()
        _cleanup(execution_id)
        return
    wide_file.close()
    cancelled = cancel_event.is_set()
    final_status = "cancelled" if cancelled else "succeeded"
    with SessionLocal() as db:
        exe = db.get(Execution, execution_id)
        exe.status = final_status
        exe.processed = counters["processed"]
        exe.succeeded = counters["succeeded"]
        exe.warnings = counters["warnings"]
        exe.failed = counters["failed"]
        exe.finished_at = now_utc()
        db.commit()
        ses = db.get(Session, session_id)
        if ses is not None:
            ses.status = "idle"
            db.commit()
    await emit(session_id, "execution.status", {
        "execution_id": execution_id, "status": final_status, **counters, "total": len(rows),
    })
    _cleanup(execution_id)


def _cleanup(execution_id: str) -> None:
    _cancel_events.pop(execution_id, None)
    _running.pop(execution_id, None)


def parent_succeeded_rows(parent: Execution) -> tuple[list[dict], set[str]]:
    succeeded_ids: set[str] = set()
    pd = Path(parent.process_dir) if parent.process_dir else None
    if pd and pd.exists():
        for file in pd.glob("*.json"):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if data.get("status") == "succeeded":
                succeeded_ids.add(str(data.get("sample_id")))
    seed_rows: list[dict] = []
    wp = Path(parent.wide_table_path) if parent.wide_table_path else None
    if wp and wp.exists():
        for row in read_jsonl(wp):
            if str(row.get("sample_id")) in succeeded_ids:
                seed_rows.append(row)
    return seed_rows, succeeded_ids


def prepare_in_place_retry(db, execution_id: str) -> tuple[list[dict], set[str]]:
    execution = db.get(Execution, execution_id)
    if execution is None:
        raise ValueError("执行不存在")
    if execution.status not in ("failed", "cancelled", "succeeded"):
        raise ValueError("执行尚未结束，无法重跑失败样本")
    table = db.get(EvalTable, execution.eval_table_id)
    if table is None or not table.artifact_path:
        raise ValueError("评测表不存在或无数据")
    rows = read_jsonl(Path(table.artifact_path))
    seed_rows, succeeded_ids = parent_succeeded_rows(execution)
    run_ids = {str(row.get("sample_id")) for row in rows} - succeeded_ids
    if not run_ids:
        raise ValueError("没有失败、告警或未完成的样本需要重跑")
    execution.status = "queued"
    db.commit()
    return seed_rows, run_ids