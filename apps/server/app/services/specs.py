from __future__ import annotations

import re
from typing import Any

FIELD_TYPES = {"number", "integer", "boolean", "string", "enum", "array"}
_ID_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}")


def _clean_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError(f"{label} 必须唯一且仅含字母/数字/下划线/连字符，长度 1–40，以字母或数字开头")
    return value


def validate_dimensions(dimensions: Any) -> list[dict[str, Any]]:
    if not isinstance(dimensions, list) or not 1 <= len(dimensions) <= 20:
        raise ValueError("规范需要 1–20 个标注维度")
    normalized: list[dict[str, Any]] = []
    dim_ids: set[str] = set()
    for dim in dimensions:
        if not isinstance(dim, dict):
            raise ValueError("维度必须是 JSON 对象")
        ident = _clean_id(dim.get("id"), "维度 ID")
        if ident in dim_ids:
            raise ValueError(f"维度 ID 重复: {ident}")
        dim_ids.add(ident)
        name = dim.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValueError(f"维度 {ident} 名称须为 1–120 字符")
        rules = dim.get("rules") or ""
        if not isinstance(rules, str) or len(rules) > 20000:
            raise ValueError(f"维度 {ident} 规则须为不超过 20000 字符的文本")
        fields = dim.get("fields")
        if not isinstance(fields, list) or not 1 <= len(fields) <= 32:
            raise ValueError(f"维度 {ident} 需要 1–32 个标注字段")
        norm_fields: list[dict[str, Any]] = []
        keys: set[str] = set()
        for field in fields:
            if not isinstance(field, dict):
                raise ValueError(f"维度 {ident} 字段必须是 JSON 对象")
            key = _clean_id(field.get("key"), f"维度 {ident} 字段 key")
            if key in keys:
                raise ValueError(f"维度 {ident} 字段 key 重复: {key}")
            keys.add(key)
            ftype = field.get("type")
            if ftype not in FIELD_TYPES:
                raise ValueError(f"维度 {ident} 字段 {key} 类型无效（{sorted(FIELD_TYPES)}）")
            norm: dict[str, Any] = {"key": key, "type": ftype, "description": str(field.get("description") or "")[:500]}
            if ftype in ("number", "integer"):
                rng = field.get("score_range")
                if rng is not None:
                    if not isinstance(rng, list) or len(rng) != 2 or any(type(x) not in (int, float) for x in rng) or rng[0] >= rng[1]:
                        raise ValueError(f"维度 {ident} 字段 {key} score_range 须为 [min, max] 且 min < max")
                    norm["score_range"] = [rng[0], rng[1]]
            if ftype == "enum":
                enum = field.get("enum")
                if not isinstance(enum, list) or not enum or any(not isinstance(x, str) or not x for x in enum):
                    raise ValueError(f"维度 {ident} 字段 {key} enum 须为非空字符串数组")
                norm["enum"] = enum
            norm_fields.append(norm)
        normalized.append({"id": ident, "name": name.strip(), "rules": rules, "fields": norm_fields})
    return normalized


def annotation_columns(dimensions: list[dict[str, Any]]) -> list[str]:
    return [f"{dim['id']}.{field['key']}" for dim in dimensions for field in dim["fields"]]


def field_schema(dimensions: list[dict[str, Any]]) -> dict[str, Any]:
    schema: dict[str, Any] = {}
    for dim in dimensions:
        for field in dim["fields"]:
            entry: dict[str, Any] = {"type": field["type"]}
            if field.get("description"):
                entry["description"] = field["description"]
            if "score_range" in field:
                entry["score_range"] = field["score_range"]
            if "enum" in field:
                entry["enum"] = field["enum"]
            schema[f"{dim['id']}.{field['key']}"] = entry
    return schema


def validate_input_columns(input_columns: Any, table_columns: list[dict] | None) -> list[str]:
    if input_columns in (None, [], ""):
        return []
    if not isinstance(input_columns, list) or any(not isinstance(c, str) for c in input_columns):
        raise ValueError("input_columns 须为列名数组")
    if table_columns is not None:
        available = {c["key"] for c in table_columns}
        missing = [c for c in input_columns if c not in available]
        if missing:
            raise ValueError(f"input_columns 含评测表不存在的列: {missing}")
    return input_columns


def wide_preview(dimensions: list[dict[str, Any]], raw_columns: list[dict], rows: list[dict], limit: int = 5) -> dict[str, Any]:
    ann_cols = annotation_columns(dimensions)
    skeleton = []
    for row in rows[:limit]:
        merged = {c["key"]: row.get(c["key"]) for c in raw_columns}
        for col in ann_cols:
            merged[col] = None
        skeleton.append(merged)
    return {"raw_columns": raw_columns, "annotation_columns": ann_cols, "rows": skeleton}