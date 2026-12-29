from __future__ import annotations

import csv
import io
import json
from typing import Any


def _parse_xlsx(data: bytes | str) -> tuple[list[dict[str, Any]], str]:
    if isinstance(data, str):
        raise ValueError("xlsx 文件需要二进制内容")
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError(f"xlsx 文件无法解析: {exc}") from exc
    try:
        sheet = workbook.worksheets[0] if workbook.worksheets else None
        if sheet is None:
            raise ValueError("xlsx 没有工作表")
        headers: list[str] | None = None
        rows: list[dict[str, Any]] = []
        for raw in sheet.iter_rows(values_only=True):
            if headers is None:
                if all(cell is None or str(cell).strip() == "" for cell in raw):
                    continue
                headers = [str(cell).strip() if cell is not None else "" for cell in raw]
                if not any(headers):
                    raise ValueError("xlsx 缺少表头")
                continue
            if all(cell is None for cell in raw):
                continue
            row = {headers[i]: raw[i] if i < len(raw) else None for i in range(len(headers)) if headers[i]}
            if any(value is not None for value in row.values()):
                rows.append(row)
        if not rows:
            raise ValueError("xlsx 没有有效数据行")
        return rows, "xlsx"
    finally:
        workbook.close()


def parse_tabular(data: bytes | str, filename: str = "") -> tuple[list[dict[str, Any]], str]:
    if filename.lower().endswith(".xlsx"):
        return _parse_xlsx(data)
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    if not text.strip():
        raise ValueError("文件内容为空")
    stripped = text.lstrip()
    if filename.lower().endswith(".csv") or (not stripped.startswith(("{", "["))):
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV 缺少表头")
        rows: list[dict[str, Any]] = []
        for raw in reader:
            row = {str(k).strip(): (None if v is None or v == "" else v) for k, v in raw.items() if k is not None}
            if any(v is not None for v in row.values()):
                rows.append(row)
        if not rows:
            raise ValueError("CSV 没有有效数据行")
        return rows, "csv"

    whole: Any = None
    try:
        whole = json.loads(stripped)
    except ValueError:
        rows = []
        for index, line in enumerate(stripped.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"第 {index} 行不是合法 JSON: {exc}")
            if not isinstance(item, dict):
                raise ValueError(f"第 {index} 行必须是 JSON 对象")
            rows.append(item)
        if not rows:
            raise ValueError("没有有效的 JSONL 数据行")
        return rows, "jsonl"

    if isinstance(whole, list):
        rows = whole
    elif isinstance(whole, dict):
        unwrapped = None
        for key in ("results", "rows", "data", "samples"):
            if isinstance(whole.get(key), list):
                unwrapped = whole[key]
                break
        rows = unwrapped if unwrapped is not None else [whole]
    else:
        raise ValueError("JSON 顶层必须是对象或数组")
    if not rows:
        raise ValueError("没有有效的数据行")
    for index, item in enumerate(rows, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index} 条记录必须是 JSON 对象")
    return rows, "jsonl"