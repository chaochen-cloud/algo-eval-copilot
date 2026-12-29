from __future__ import annotations

import json
import re
from typing import Any

BASE_FIELDS = ("sample_id", "input", "label", "prediction", "metadata")
OBJECT_FIELDS = ("input", "prediction", "metadata")
XLSX_CELL_LIMIT = 32767
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _leaf(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return _json(value)
    return str(value)


def xlsx_safe(text: str) -> str:
    text = _CONTROL_CHARS.sub("", text)
    if len(text) > XLSX_CELL_LIMIT:
        return text[: XLSX_CELL_LIMIT - 14] + "…[truncated]"
    return text


def selected_dim_ids(plan: dict | None, dimensions: list[str] | None) -> list[str]:
    if not plan:
        return []
    ordered = [dim["id"] for dim in plan.get("dimensions", [])]
    if dimensions is None:
        return ordered
    unknown = [ident for ident in dimensions if ident not in ordered]
    if unknown:
        raise ValueError(f"未知维度: {', '.join(unknown)}")
    return [ident for ident in ordered if ident in dimensions]


def _object_keys(rows: list[dict], field: str) -> list[str]:
    keys: set[str] = set()
    for row in rows:
        value = row.get(field)
        if isinstance(value, dict):
            keys.update(str(k) for k in value)
    return sorted(keys)


def _base_headers(rows: list[dict], mode: str) -> list[str]:
    if mode == "folded":
        return list(BASE_FIELDS)
    headers = ["sample_id", "label"]
    for field in OBJECT_FIELDS:
        keys = _object_keys(rows, field)
        has_scalar = any(not isinstance(row.get(field), (dict, type(None))) for row in rows)
        if keys:
            headers += [f"{field}.{key}" for key in keys]
        if has_scalar or not keys:
            headers.append(field)
    return headers


def _base_cells(row: dict, headers: list[str], mode: str) -> list[str]:
    if mode == "folded":
        return [_leaf(row.get(field)) for field in headers]
    cells = [_leaf(row.get("sample_id")), _leaf(row.get("label"))]
    for field in OBJECT_FIELDS:
        value = row.get(field)
        for header in headers:
            if header == field:
                cells.append(_leaf(value))
            elif header.startswith(f"{field}."):
                key = header[len(field) + 1:]
                cells.append(_leaf(value.get(key)) if isinstance(value, dict) else "")
    return cells


def build_table(
    rows: list[dict], plan: dict | None, mode: str, dimensions: list[str] | None,
) -> tuple[list[str], list[list[str]]]:
    if mode not in ("folded", "expanded"):
        raise ValueError(f"未知宽表形态: {mode}")
    dim_ids = selected_dim_ids(plan, dimensions)
    base_headers = _base_headers(rows, mode)
    headers = list(base_headers)
    if plan:
        for ident in dim_ids:
            if mode == "folded":
                headers.append(ident)
            else:
                headers += [f"{ident}.status", f"{ident}.score", f"{ident}.reason"]
                score_keys: set[str] = set()
                for row in rows:
                    cell = (row.get("dimensions") or {}).get(ident) or {}
                    if isinstance(cell.get("scores"), dict):
                        score_keys.update(str(k) for k in cell["scores"])
                headers += [f"{ident}.scores.{key}" for key in sorted(score_keys)]
    else:
        score_keys = set()
        for row in rows:
            if isinstance(row.get("scores"), dict):
                score_keys.update(str(k) for k in row["scores"])
        if mode == "folded":
            headers.append("scores")
        else:
            headers += [f"scores.{key}" for key in sorted(score_keys)]

    table: list[list[str]] = []
    for row in rows:
        cells = _base_cells(row, base_headers, mode)
        if plan:
            for ident in dim_ids:
                cell = (row.get("dimensions") or {}).get(ident)
                if mode == "folded":
                    cells.append(_json(cell) if cell is not None else "")
                else:
                    cell = cell or {}
                    cells += [_leaf(cell.get("status")), _leaf(cell.get("score")), _leaf(cell.get("reason"))]
                    scores = cell.get("scores") if isinstance(cell.get("scores"), dict) else {}
                    cells += [_leaf(scores.get(header[len(f"{ident}.scores."):])) for header in headers if header.startswith(f"{ident}.scores.")]
        else:
            scores = row.get("scores") if isinstance(row.get("scores"), dict) else {}
            if mode == "folded":
                cells.append(_json(scores))
            else:
                cells += [_leaf(scores.get(header[len("scores."):])) for header in headers if header.startswith("scores.")]
        table.append(cells)
    return headers, table