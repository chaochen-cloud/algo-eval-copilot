from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select

from .. import config
from ..db import SessionLocal
from ..events import emit
from ..models import Dataset, ResultSet
from ..serializers import result_set_dict
from ..utils import expand_env, now_utc, read_jsonl, resolve_placeholders, truncate, write_json, write_jsonl

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ProviderError(Exception):
    pass


# ---------------------------------------------------------------------------
# Tabular parsing
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Result row normalization
# ---------------------------------------------------------------------------

def validate_value_fields(value_fields: Any) -> dict[str, str] | list[str] | None:
    if value_fields is None or value_fields == "":
        return None
    if isinstance(value_fields, dict):
        if not value_fields or any(not isinstance(key, str) or not key.strip() or not isinstance(source, str) or not source.strip() for key, source in value_fields.items()):
            raise ValueError("value_fields 对象必须是非空的 {预测字段: 来源字段} 文本映射")
        return {key.strip(): source.strip() for key, source in value_fields.items()}
    if isinstance(value_fields, list):
        if not value_fields or any(not isinstance(field, str) or not field.strip() for field in value_fields):
            raise ValueError("value_fields 数组必须是非空的来源字段名列表")
        return [field.strip() for field in value_fields]
    raise ValueError("value_fields 必须是 JSON 对象映射或字段名数组")


def validate_metadata_fields(metadata_fields: Any) -> list[str]:
    if metadata_fields in (None, ""):
        return []
    if not isinstance(metadata_fields, list) or any(not isinstance(field, str) or not field.strip() for field in metadata_fields):
        raise ValueError("metadata_fields 必须是字段名数组")
    return [field.strip() for field in metadata_fields if field.strip()]


def normalize_result_rows(
    rows: list[dict[str, Any]],
    sample_id_field: str = "sample_id",
    value_field: str = "prediction",
    value_fields: dict[str, str] | list[str] | None = None,
    metadata_fields: list[str] | None = None,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    duplicates: list[str] = []
    missing_id: list[int] = []
    for index, row in enumerate(rows, start=1):
        raw_id = row.get(sample_id_field)
        if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
            missing_id.append(index)
            continue
        sample_id = str(raw_id).strip()
        seen[sample_id] = seen.get(sample_id, 0) + 1
        if seen[sample_id] > 1:
            duplicates.append(sample_id)
            continue
        if value_fields is None:
            value = row.get(value_field)
        elif isinstance(value_fields, dict):
            value = {key: row.get(source) for key, source in value_fields.items()}
        else:
            value = {field: row.get(field) for field in value_fields}
        entry: dict[str, Any] = {"sample_id": sample_id, "value": value}
        if metadata_fields:
            entry["metadata"] = {field: row.get(field) for field in metadata_fields if field in row}
        normalized.append(entry)
    if missing_id:
        raise ValueError(f"结果集有 {len(missing_id)} 行缺少样本 ID（字段 {sample_id_field}），行号: {missing_id[:10]}")
    if duplicates:
        raise ValueError(f"结果集存在重复样本 ID（{len(set(duplicates))} 个）: {sorted(set(duplicates))[:10]}")
    if not normalized:
        raise ValueError("结果集没有有效数据行")
    return normalized


def compute_match_summary(dataset_rows: list[dict[str, Any]], result_rows: list[dict[str, Any]]) -> dict[str, Any]:
    dataset_ids = {str(r["sample_id"]) for r in dataset_rows}
    result_ids = {str(r["sample_id"]) for r in result_rows}
    return {
        "matched": len(dataset_ids & result_ids),
        "extra": len(result_ids - dataset_ids),
        "missing": len(dataset_ids - result_ids),
        "dataset_count": len(dataset_ids),
        "result_count": len(result_ids),
    }


def finalize_result_rows(rs: ResultSet, raw_rows: list[dict[str, Any]], dataset_rows: list[dict[str, Any]]) -> None:
    cfg = rs.provider_config or {}
    normalized = normalize_result_rows(
        raw_rows, rs.sample_id_field, rs.value_field,
        validate_value_fields(cfg.get("value_fields")),
        validate_metadata_fields(cfg.get("metadata_fields")),
    )
    work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.RESULTS_DIR / rs.id)
    artifact = work_dir / "rows.jsonl"
    write_jsonl(artifact, normalized)
    rs.artifact_path = str(artifact)
    rs.row_count = len(normalized)
    rs.summary = compute_match_summary(dataset_rows, normalized)
    rs.status = "ready"
    rs.error = None
    rs.updated_at = now_utc()


async def _notify_result(rs: ResultSet) -> None:
    await emit(
        rs.session_id,
        "result_set.status",
        {
            "result_set_id": rs.id,
            "name": rs.name,
            "status": rs.status,
            "row_count": rs.row_count,
            "summary": rs.summary or {},
            "error": rs.error,
        },
    )


# ---------------------------------------------------------------------------
# Providers: local command
# ---------------------------------------------------------------------------

async def run_command_provider(rs: ResultSet, dataset: Dataset, dataset_rows: list[dict[str, Any]], work_dir: Path) -> list[dict[str, Any]]:
    cfg = rs.provider_config or {}
    command = str(cfg.get("command") or "").strip()
    if not command:
        raise ProviderError("command 结果来源缺少 command 配置")
    args_raw = cfg.get("args") or []
    if not isinstance(args_raw, list):
        raise ProviderError("command.args 必须是字符串数组")
    output_file = str(cfg.get("output_file") or "predictions.jsonl").strip() or "predictions.jsonl"
    output_path = (work_dir / output_file).resolve()
    mapping = {
        "dataset_path": dataset.artifact_path,
        "output_path": str(output_path),
        "dataset_id": dataset.id,
        "result_id": rs.id,
        "workspace": str(work_dir),
    }
    cwd_text = str(cfg.get("cwd") or "").strip()
    cwd = Path(resolve_placeholders(cwd_text, mapping)).expanduser() if cwd_text else work_dir
    if not cwd.is_absolute():
        cwd = (work_dir / cwd).resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    args = [resolve_placeholders(str(a), mapping) for a in args_raw]
    argv = [resolve_placeholders(command, mapping), *args]
    timeout = float(cfg.get("timeout_seconds") or 300)

    env = dict(os.environ)
    for key, value in (cfg.get("env") or {}).items():
        env[str(key)] = str(value)
    env.update(
        {
            "EVAL_DATASET_PATH": dataset.artifact_path,
            "EVAL_OUTPUT_PATH": str(output_path),
            "EVAL_DATASET_ID": dataset.id,
            "EVAL_RESULT_ID": rs.id,
            "EVAL_WORKSPACE": str(work_dir),
        }
    )

    stdout_path = work_dir / "command.stdout.log"
    stderr_path = work_dir / "command.stderr.log"
    rs.logs_path = str(stderr_path)
    with stdout_path.open("wb") as out_fh, stderr_path.open("wb") as err_fh:
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(cwd),
                env=env,
                stdout=out_fh,
                stderr=err_fh,
            )
        except OSError as exc:
            raise ProviderError(f"无法启动命令 {argv[0]}: {exc}")
        try:
            return_code = await asyncio.wait_for(proc.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise ProviderError(f"命令执行超时（{timeout:g}s）")
    stdout_text = stdout_path.read_text(encoding="utf-8", errors="replace")
    stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace")
    if return_code != 0:
        raise ProviderError(
            f"命令退出码 {return_code}: {truncate(stderr_text.strip() or stdout_text.strip() or '无输出', 500)}"
        )
    if output_path.exists():
        rows, _ = parse_tabular(output_path.read_bytes(), output_path.name)
        return rows
    if stdout_text.strip():
        rows, _ = parse_tabular(stdout_text, "stdout.txt")
        return rows
    raise ProviderError(f"命令执行成功，但未找到输出文件 {output_path} 且标准输出为空")


# ---------------------------------------------------------------------------
# Providers: HTTP endpoint
# ---------------------------------------------------------------------------

def _resolve_headers(cfg: dict[str, Any]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, value in (cfg.get("headers") or {}).items():
        headers[str(key)] = expand_env(str(value))
    api_key_env = str(cfg.get("api_key_env") or "").strip()
    if api_key_env:
        api_key = os.getenv(api_key_env, "")
        if api_key:
            headers.setdefault("Authorization", f"Bearer {api_key}")
    return headers


async def _http_request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    timeout: float,
    retries: int,
    json_body: Any = None,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = await client.request(method, url, json=json_body, headers=headers, timeout=timeout)
            if response.status_code >= 500:
                last_exc = ProviderError(f"HTTP {response.status_code}: {truncate(response.text, 200)}")
            elif response.status_code >= 400:
                raise ProviderError(f"HTTP {response.status_code}: {truncate(response.text, 300)}")
            else:
                return response
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = ProviderError(f"HTTP 请求失败: {exc}")
        if attempt < retries:
            await asyncio.sleep(min(0.4 * (2 ** attempt), 3.0))
    raise last_exc or ProviderError("HTTP 请求失败")


async def fetch_http_rows(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Pull tabular rows from an HTTP endpoint (dataset import); GET by default."""
    url = str(cfg.get("url") or "").strip()
    if not url:
        raise ProviderError("http 数据来源缺少 url 配置")
    method = str(cfg.get("method") or "GET").upper()
    if method not in ("GET", "POST"):
        raise ProviderError("http.method 仅支持 GET / POST")
    timeout = float(cfg.get("timeout_seconds") or 60)
    retries = max(0, int(cfg.get("retries", 1)))
    headers = _resolve_headers(cfg)
    body = cfg.get("body") if method == "POST" else None
    response_field = str(cfg.get("response_field") or "").strip()
    async with httpx.AsyncClient() as client:
        response = await _http_request_with_retry(client, method, url, headers=headers, timeout=timeout, retries=retries, json_body=body)
    if response_field:
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(f"响应不是合法 JSON: {exc}") from exc
        rows = data.get(response_field) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ProviderError(f"响应字段 {response_field} 必须是数组")
    else:
        try:
            data = response.json()
        except ValueError:
            data = None
        if isinstance(data, dict):
            rows = next((data[key] for key in ("results", "rows", "data", "samples") if isinstance(data.get(key), list)), None)
            if rows is None:
                raise ProviderError("JSON 响应必须是数组或包含 results/rows/data/samples 数组的对象")
        elif isinstance(data, list):
            rows = data
        else:
            rows, _ = parse_tabular(response.text, "response.jsonl")
    if not rows or any(not isinstance(item, dict) for item in rows):
        raise ProviderError("HTTP 数据来源没有有效的对象行")
    return rows


async def run_http_provider(rs: ResultSet, dataset: Dataset, dataset_rows: list[dict[str, Any]], work_dir: Path) -> list[dict[str, Any]]:
    cfg = rs.provider_config or {}
    url = str(cfg.get("url") or "").strip()
    if not url:
        raise ProviderError("http 结果来源缺少 url 配置")
    mode = str(cfg.get("mode") or "batch").lower()
    if mode not in ("batch", "per_sample"):
        raise ProviderError("http.mode 仅支持 batch / per_sample")
    timeout = float(cfg.get("timeout_seconds") or 60)
    retries = max(0, int(cfg.get("retries", 1)))
    concurrency = max(1, min(int(cfg.get("concurrency", 4)), 32))
    response_field = str(cfg.get("response_field") or "prediction")
    batch_field = str(cfg.get("batch_response_field") or "results")
    headers = _resolve_headers(cfg)
    log_lines: list[str] = []

    async def request_with_retry(client: httpx.AsyncClient, payload: dict[str, Any]) -> httpx.Response:
        return await _http_request_with_retry(client, "POST", url, headers=headers, timeout=timeout, retries=retries, json_body=payload)

    def sample_payload(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "sample_id": row["sample_id"],
            "label": row.get("label"),
            "metadata": row.get("metadata") or {},
            "record": row.get("record") or {},
        }

    async with httpx.AsyncClient() as client:
        if mode == "batch":
            payload = {"dataset_id": dataset.id, "samples": [sample_payload(r) for r in dataset_rows]}
            response = await request_with_retry(client, payload)
            log_lines.append(f"POST {url} batch status={response.status_code}")
            try:
                data = response.json()
            except ValueError:
                rows, _ = parse_tabular(response.text, "response.jsonl")
                return rows
            if isinstance(data, dict) and isinstance(data.get(batch_field), list):
                return [r for r in data[batch_field] if isinstance(r, dict)]
            if isinstance(data, list):
                return [r for r in data if isinstance(r, dict)]
            raise ProviderError(f"批量响应必须是数组或包含 {batch_field} 数组的对象")

        semaphore = asyncio.Semaphore(concurrency)

        async def one(row: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                response = await request_with_retry(client, sample_payload(row))
                try:
                    data = response.json()
                except ValueError:
                    data = response.text
            if isinstance(data, dict):
                if response_field in data:
                    value = data[response_field]
                elif "prediction" in data:
                    value = data["prediction"]
                elif "value" in data:
                    value = data["value"]
                else:
                    raise ProviderError(
                        f"样本 {row['sample_id']} 的响应缺少字段 {response_field}/prediction: {truncate(str(data), 160)}"
                    )
            else:
                value = data
            return {"sample_id": row["sample_id"], rs.value_field: value}

        results = await asyncio.gather(*(one(r) for r in dataset_rows))
        log_lines.append(f"POST {url} per_sample count={len(results)}")
        (work_dir / "http.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        return results


# ---------------------------------------------------------------------------
# Orchestration entrypoint
# ---------------------------------------------------------------------------

async def materialize_result_set(result_set_id: str) -> None:
    with SessionLocal() as db:
        rs = db.get(ResultSet, result_set_id)
        if rs is None:
            return
        dataset = db.get(Dataset, rs.dataset_id)
        if dataset is None:
            rs.status = "failed"
            rs.error = "关联的数据集不存在"
            rs.updated_at = now_utc()
            db.commit()
            await _notify_result(rs)
            return
        rs.status = "running"
        rs.error = None
        rs.updated_at = now_utc()
        db.commit()
        await _notify_result(rs)
        dataset_path = dataset.artifact_path
        provider_type = rs.provider_type
        rs_id = rs.id
        dataset_rows = read_jsonl(Path(dataset_path))
        work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.RESULTS_DIR / rs_id)

    error: str | None = None
    raw_rows: list[dict[str, Any]] = []
    try:
        if provider_type == "command":
            raw_rows = await run_command_provider(rs, dataset, dataset_rows, work_dir)
        elif provider_type == "http":
            raw_rows = await run_http_provider(rs, dataset, dataset_rows, work_dir)
        elif provider_type == "annotation":
            raise ProviderError("标注派生结果集由标注作业物化，不走 command / HTTP 入口")
        elif provider_type == "generation":
            raise ProviderError("生成派生结果集由 generate 标注作业物化，不走 command / HTTP 入口")
        else:
            raise ProviderError(f"不支持的结果来源类型: {provider_type}")
    except Exception as exc:
        error = str(exc) or exc.__class__.__name__

    with SessionLocal() as db:
        rs = db.get(ResultSet, result_set_id)
        if rs is None:
            return
        if error:
            rs.status = "failed"
            rs.error = error
            rs.updated_at = now_utc()
        else:
            try:
                finalize_result_rows(rs, raw_rows, dataset_rows)
            except Exception as exc:
                rs.status = "failed"
                rs.error = str(exc) or exc.__class__.__name__
                rs.updated_at = now_utc()
        db.commit()
        await _notify_result(rs)
