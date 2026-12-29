from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .. import config
from ..db import SessionLocal
from ..events import emit
from ..models import Dataset, Project
from ..utils import now_utc, write_jsonl
from .combination import finite_json, missing_reference, reference_error
from .metrics import validate_evaluation_label
from .providers import ProviderError, fetch_http_rows, parse_tabular


def normalize_dataset_rows(
    raw_rows: list[dict[str, Any]],
    *,
    sample_id_field: str = "sample_id",
    label_field: str = "label",
    metadata_fields: list[str] | None = None,
    task_type: str | None = None,
    reference_policy: str = "required",
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Normalize raw tabular rows to {sample_id,label,metadata,record}.

    task_type=None skips task-level label validation (preview stage); labels are
    then optional. Raises ValueError with the same messages as dataset upload.
    Returns (normalized, fields, meta_names).
    """
    fields: list[str] = []
    for row in raw_rows:
        for key in row.keys():
            if key not in fields:
                fields.append(key)
    sample_id_field = sample_id_field.strip() or "sample_id"
    label_field = label_field.strip() or "label"
    if sample_id_field not in fields:
        raise ValueError(f"数据集中缺少样本 ID 字段 '{sample_id_field}'，现有字段: {', '.join(fields)}")
    if task_type is not None and reference_policy == "required" and label_field not in fields:
        raise ValueError(f"数据集中缺少标注字段 '{label_field}'，现有字段: {', '.join(fields)}")

    candidates = [f for f in fields if f not in (sample_id_field, label_field)]
    requested_meta = metadata_fields or []
    if requested_meta:
        missing = [f for f in requested_meta if f not in fields]
        if missing:
            raise ValueError(f"metadata_fields 包含不存在的字段: {', '.join(missing)}")
        meta_names = [f for f in requested_meta if f != sample_id_field]
    else:
        meta_names = candidates

    label_optional = task_type is None or reference_policy == "optional"
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicates: list[str] = []
    for index, row in enumerate(raw_rows, start=1):
        raw_id = row.get(sample_id_field)
        if raw_id is None or str(raw_id).strip() == "":
            raise ValueError(f"第 {index} 行缺少样本 ID 字段 '{sample_id_field}'")
        sample_id = str(raw_id).strip()
        if sample_id in seen:
            duplicates.append(sample_id)
            continue
        seen.add(sample_id)
        label = row.get(label_field)
        if label_optional:
            if not finite_json(row):
                raise ValueError(f"第 {index} 行包含非有限数值")
            if missing_reference(label):
                label = None
            error = None if task_type is None else reference_error(task_type, label, row.get("input"))
        else:
            error = validate_evaluation_label(task_type, label, row.get("input"))
        if error:
            raise ValueError(f"第 {index} 行：{error}")
        normalized.append(
            {
                "sample_id": sample_id,
                "label": label,
                "metadata": {field: row.get(field) for field in meta_names if not label_optional or field in row},
                "record": row,
            }
        )
    if duplicates:
        raise ValueError(f"数据集存在重复样本 ID（{len(set(duplicates))} 个）: {sorted(set(duplicates))[:10]}")
    if not normalized:
        raise ValueError("数据集没有有效样本")
    return normalized, fields, meta_names


def parse_field_mapping(raw: Any) -> dict[str, Any]:
    if raw in (None, ""):
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"field_mapping 不是合法 JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("field_mapping 必须是 JSON 对象")
    mapping: dict[str, Any] = {}
    for key in ("sample_id_field", "label_field"):
        if key in raw:
            value = raw[key]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"field_mapping.{key} 必须是非空文本")
            mapping[key] = value.strip()
    if "metadata_fields" in raw and raw["metadata_fields"] is not None:
        value = raw["metadata_fields"]
        if not isinstance(value, list) or any(not isinstance(f, str) or not f.strip() for f in value):
            raise ValueError("field_mapping.metadata_fields 必须是字段名数组")
        mapping["metadata_fields"] = [f.strip() for f in value if f.strip()]
    return mapping


def finalize_dataset_rows(
    dataset: Dataset,
    normalized: list[dict[str, Any]],
    fields: list[str],
    meta_names: list[str],
    *,
    fmt: str,
    checksum: str,
    work_dir: Path,
) -> None:
    """Shared write path for sync upload and async materialization."""
    artifact = work_dir / "rows.jsonl"
    write_jsonl(artifact, normalized)
    dataset.artifact_path = str(artifact)
    dataset.row_count = len(normalized)
    dataset.fields = fields
    dataset.metadata_fields = meta_names
    dataset.metadata_available = meta_names
    dataset.format = fmt
    dataset.checksum = checksum
    dataset.status = "ready"
    dataset.error = None
    dataset.updated_at = now_utc()


async def materialize_dataset(dataset_id: str) -> None:
    with SessionLocal() as db:
        dataset = db.get(Dataset, dataset_id)
        if dataset is None:
            return
        project = db.get(Project, dataset.project_id)
        if project is None:
            dataset.status = "failed"
            dataset.error = "关联的项目不存在"
            dataset.updated_at = now_utc()
            db.commit()
            await emit(None, "dataset.status", {
                "dataset_id": dataset.id, "project_id": dataset.project_id, "name": dataset.name,
                "status": dataset.status, "row_count": dataset.row_count, "error": dataset.error,
            })
            return
        dataset.status = "running"
        dataset.error = None
        dataset.updated_at = now_utc()
        db.commit()
        task_type = project.task_type
        reference_policy = dataset.reference_policy
        source_type = dataset.source_type
        cfg = dict(dataset.source_config or {})
        mapping = dict(dataset.field_mapping or {})
    work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.DATASETS_DIR / dataset_id)
    sample_id_field = str(mapping.get("sample_id_field") or "sample_id")
    label_field = str(mapping.get("label_field") or "label")

    error: str | None = None
    normalized: list[dict[str, Any]] = []
    fields: list[str] = []
    meta_names: list[str] = []
    fmt = "jsonl"
    checksum = ""
    try:
        if source_type == "upload":
            suffix = str(cfg.get("suffix") or ".jsonl")
            raw_bytes = (work_dir / f"source{suffix}").read_bytes()
            raw_rows, fmt = parse_tabular(raw_bytes, str(cfg.get("filename") or f"source{suffix}"))
            checksum = hashlib.sha256(raw_bytes).hexdigest()
        elif source_type == "http":
            raw_rows = await fetch_http_rows(cfg)
            fmt = "jsonl"
            checksum = hashlib.sha256(json.dumps(raw_rows, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            write_jsonl(work_dir / "source.jsonl", raw_rows)
        else:
            raise ProviderError(f"不支持的数据集来源类型: {source_type}")
        normalized, fields, meta_names = normalize_dataset_rows(
            raw_rows,
            sample_id_field=sample_id_field,
            label_field=label_field,
            metadata_fields=mapping.get("metadata_fields"),
            task_type=task_type,
            reference_policy=reference_policy,
        )
    except Exception as exc:
        error = str(exc) or exc.__class__.__name__

    with SessionLocal() as db:
        dataset = db.get(Dataset, dataset_id)
        if dataset is None:
            return
        if error:
            dataset.status = "failed"
            dataset.error = error
            dataset.updated_at = now_utc()
        else:
            dataset.sample_id_field = sample_id_field.strip() or "sample_id"
            dataset.label_field = label_field.strip() or "label"
            finalize_dataset_rows(dataset, normalized, fields, meta_names, fmt=fmt, checksum=checksum, work_dir=work_dir)
        db.commit()
        await emit(None, "dataset.status", {
            "dataset_id": dataset.id, "project_id": dataset.project_id, "name": dataset.name,
            "status": dataset.status, "row_count": dataset.row_count, "error": dataset.error,
        })