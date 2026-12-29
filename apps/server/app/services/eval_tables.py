from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.orm import Session as DbSession

from .. import config
from ..events import emit
from ..models import EvalTable, Project
from ..utils import new_id, now_utc, write_jsonl
from ..eval.tabular import parse_tabular


def _infer_type(values: list[Any]) -> str:
    seen = set()
    for value in values:
        if value is None:
            continue
        if isinstance(value, bool):
            seen.add("boolean")
        elif isinstance(value, int):
            seen.add("integer")
        elif isinstance(value, float):
            seen.add("number")
        elif isinstance(value, str):
            seen.add("string")
        elif isinstance(value, list):
            seen.add("array")
        elif isinstance(value, dict):
            seen.add("object")
    if not seen:
        return "string"
    if seen == {"integer"}:
        return "integer"
    if seen <= {"integer", "number"}:
        return "number"
    if len(seen) == 1:
        return next(iter(seen))
    return "string"


def infer_columns(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    keys: list[str] = []
    for row in rows:
        for key in row:
            if key not in keys:
                keys.append(key)
    return [{"key": key, "type": _infer_type([row.get(key) for row in rows])} for key in keys]


def normalize_eval_rows(rows: list[dict[str, Any]], sample_id_field: str = "sample_id") -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        row = dict(row)
        raw_id = row.get(sample_id_field)
        if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
            sample_id = f"row-{index:04d}"
        else:
            sample_id = str(raw_id).strip()
        if sample_id in seen:
            raise ValueError(f"样本 ID 重复: {sample_id}")
        seen.add(sample_id)
        row["sample_id"] = sample_id
        normalized.append(row)
    if not normalized:
        raise ValueError("没有有效数据行")
    return normalized


def _finalize(table: EvalTable, rows: list[dict[str, Any]], fmt: str) -> None:
    columns = infer_columns(rows)
    directory = config.ensure_dir(config.WORKSPACE_DIR / config.EVAL_TABLES_DIR / table.id)
    artifact = directory / "rows.jsonl"
    write_jsonl(artifact, rows)
    table.columns = columns
    table.row_count = len(rows)
    table.format = fmt
    table.artifact_path = str(artifact)
    table.checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
    table.status = "ready"
    table.error = None
    table.updated_at = now_utc()


def create_eval_table_upload(
    db: DbSession, project: Project, *, name: str, data: bytes, filename: str,
    description: str = "", sample_id_field: str = "sample_id",
) -> EvalTable:
    rows, fmt = parse_tabular(data, filename)
    rows = normalize_eval_rows(rows, sample_id_field)
    table = EvalTable(
        id=new_id("tbl"), project_id=project.id, name=name.strip() or filename,
        description=description, source_type="upload",
        source_config={"filename": filename}, sample_id_field=sample_id_field,
        status="pending", created_at=now_utc(), updated_at=now_utc(),
    )
    _finalize(table, rows, fmt)
    db.add(table)
    db.commit()
    db.refresh(table)
    return table


def create_eval_table_http(
    db: DbSession, project: Project, *, name: str, source_config: dict[str, Any],
    description: str = "", sample_id_field: str = "sample_id",
) -> EvalTable:
    if not source_config.get("url"):
        raise ValueError("HTTP 来源需要 url")
    table = EvalTable(
        id=new_id("tbl"), project_id=project.id, name=name.strip() or "HTTP 评测表",
        description=description, source_type="http", source_config=source_config,
        sample_id_field=sample_id_field, status="pending", created_at=now_utc(), updated_at=now_utc(),
    )
    db.add(table)
    db.commit()
    db.refresh(table)
    return table


async def materialize_eval_table_http(table_id: str) -> None:
    from ..db import SessionLocal

    with SessionLocal() as db:
        table = db.get(EvalTable, table_id)
        if table is None or table.status not in ("pending", "running"):
            return
        table.status = "running"
        db.commit()
        cfg = table.source_config or {}
        sample_id_field = table.sample_id_field
    try:
        method = (cfg.get("method") or "GET").upper()
        headers = cfg.get("headers") or {}
        timeout = float(cfg.get("timeout_seconds") or 30)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.request(method, cfg["url"], headers=headers)
            response.raise_for_status()
            content = response.content
        url_path = cfg["url"].split("?")[0]
        filename = url_path.rsplit("/", 1)[-1] or "data.json"
        rows, fmt = parse_tabular(content, filename)
        rows = normalize_eval_rows(rows, sample_id_field)
        with SessionLocal() as db:
            table = db.get(EvalTable, table_id)
            _finalize(table, rows, fmt)
            db.commit()
            db.refresh(table)
            await emit(None, "eval_table.status", _table_event(table))
    except Exception as exc:
        with SessionLocal() as db:
            table = db.get(EvalTable, table_id)
            if table is not None:
                table.status = "failed"
                table.error = str(exc)[:500]
                table.updated_at = now_utc()
                db.commit()
                db.refresh(table)
                await emit(None, "eval_table.status", _table_event(table))


def _table_event(table: EvalTable) -> dict[str, Any]:
    return {
        "eval_table_id": table.id, "name": table.name, "status": table.status,
        "row_count": table.row_count, "error": table.error,
    }


def read_eval_rows(table: EvalTable, offset: int = 0, limit: int = 50) -> tuple[list[dict], int]:
    from ..utils import read_jsonl

    if not table.artifact_path or not Path(table.artifact_path).exists():
        return [], 0
    rows = read_jsonl(Path(table.artifact_path))
    return rows[offset:offset + limit], len(rows)