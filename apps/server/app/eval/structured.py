from __future__ import annotations

import json
import re
from typing import Any


def extract_json(text: str) -> dict[str, Any]:
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    if fence:
        stripped = fence.group(1)
    start = stripped.find("{")
    if start < 0:
        raise ValueError("模型输出中没有 JSON 对象")
    depth = 0
    in_str = False
    escape = False
    for index in range(start, len(stripped)):
        char = stripped[index]
        if in_str:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_str = False
            continue
        if char == '"':
            in_str = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                candidate = stripped[start:index + 1]
                try:
                    obj = json.loads(candidate)
                except ValueError as exc:
                    raise ValueError(f"JSON 解析失败: {exc}") from exc
                if not isinstance(obj, dict):
                    raise ValueError("模型输出 JSON 不是对象")
                return obj
    raise ValueError("模型输出 JSON 对象不完整")


def _coerce(field: dict[str, Any], raw: Any) -> Any:
    ftype = field["type"]
    if ftype in ("number", "integer"):
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise ValueError("须为数字")
        try:
            number = float(raw)
        except (TypeError, ValueError):
            raise ValueError("须为数字") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError("须为有限数字")
        rng = field.get("score_range")
        if rng and not rng[0] <= number <= rng[1]:
            raise ValueError(f"超出范围 [{rng[0]}, {rng[1]}]")
        return int(number) if ftype == "integer" else number
    if ftype == "boolean":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str) and raw.lower() in ("true", "false"):
            return raw.lower() == "true"
        raise ValueError("须为布尔值")
    if ftype == "enum":
        if not isinstance(raw, str) or raw not in field.get("enum", []):
            raise ValueError(f"须为枚举值之一: {field.get('enum')}")
        return raw
    if ftype == "array":
        if not isinstance(raw, list):
            raise ValueError("须为数组")
        return raw
    if raw is None:
        raise ValueError("须为字符串")
    return str(raw)


_MISSING = object()


def _recover_field(text: str, column: str, field: dict[str, Any]) -> Any:
    key = re.escape(column)
    ftype = field["type"]
    if ftype in ("number", "integer"):
        match = re.search(r'"' + key + r'"\s*:\s*(-?\d+(?:\.\d+)?)', text)
        if match:
            return float(match.group(1)) if ftype == "number" else int(match.group(1))
    elif ftype == "boolean":
        match = re.search(r'"' + key + r'"\s*:\s*(true|false)', text)
        if match:
            return match.group(1) == "true"
    elif ftype in ("string", "enum"):
        match = re.search(r'"' + key + r'"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
        if match:
            try:
                return json.loads('"' + match.group(1) + '"')
            except ValueError:
                return match.group(1)
    return _MISSING


def parse_annotations(text: str, dimensions: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str], bool]:
    try:
        obj = extract_json(text)
        json_ok = True
    except ValueError:
        obj = {}
        json_ok = False
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for dim in dimensions:
        for field in dim["fields"]:
            column = f"{dim['id']}.{field['key']}"
            raw = obj.get(column, _MISSING)
            if raw is _MISSING:
                raw = _recover_field(text, column, field)
            if raw is _MISSING:
                values[column] = None
                errors[column] = "模型未返回该字段"
                continue
            try:
                values[column] = _coerce(field, raw)
            except ValueError as exc:
                values[column] = None
                errors[column] = str(exc)
    # 兜底：模型偶尔漏写维度前缀（如把 dim_2.reason 写成 reason）。
    # 仅当某字段 key 恰好只有一个缺失列、且输出里存在未被占用的同名裸键时补回，避免歧义。
    all_columns = {f"{dim['id']}.{field['key']}" for dim in dimensions for field in dim["fields"]}
    missing_by_key: dict[str, list[tuple[str, dict]]] = {}
    for dim in dimensions:
        for field in dim["fields"]:
            column = f"{dim['id']}.{field['key']}"
            if errors.get(column) == "模型未返回该字段":
                missing_by_key.setdefault(field["key"], []).append((column, field))
    used_bare: set[str] = set()
    for key, candidates in missing_by_key.items():
        if len(candidates) != 1 or key in used_bare or key in all_columns or key not in obj:
            continue
        column, field = candidates[0]
        try:
            values[column] = _coerce(field, obj[key])
            errors.pop(column, None)
            used_bare.add(key)
        except ValueError:
            pass
    if not json_ok and not any(value is not None for value in values.values()):
        return {}, {"_json": "模型输出不是合法 JSON"}, False
    return values, errors, True