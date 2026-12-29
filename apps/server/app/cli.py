from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .eval.metrics import TASK_LABELS, metric_label


class CliError(Exception):
    pass


def _base_url() -> str:
    return os.getenv("EVAL_API_URL", "http://127.0.0.1:8000").rstrip("/")


def _request(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 600.0,
) -> Any:
    url = _base_url() + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    headers: dict[str, str] = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        detail = raw
        try:
            parsed = json.loads(raw)
            detail = parsed.get("detail", raw) if isinstance(parsed, dict) else raw
        except ValueError:
            pass
        raise CliError(f"API 错误 ({exc.code}): {detail}")
    except urllib.error.URLError as exc:
        raise CliError(f"无法连接评测平台 API ({_base_url()}): {exc.reason}")


def _multipart_post(path: str, fields: dict[str, str], file_path: Path) -> Any:
    boundary = "----AEC" + uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in fields.items():
        if value is None or value == "":
            continue
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    file_bytes = file_path.read_bytes()
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file_path.name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request(
        _base_url() + path,
        data=body,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        detail = raw
        try:
            parsed = json.loads(raw)
            detail = parsed.get("detail", raw) if isinstance(parsed, dict) else raw
        except ValueError:
            pass
        raise CliError(f"API 错误 ({exc.code}): {detail}")
    except urllib.error.URLError as exc:
        raise CliError(f"无法连接评测平台 API ({_base_url()}): {exc.reason}")


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    try:
        return f"{float(value):.4f}"
    except (TypeError, ValueError):
        return str(value)


def _load_json_arg(text: str, label: str) -> Any:
    raw = text.strip()
    if raw.startswith("@"):
        path = Path(raw[1:]).expanduser()
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise CliError(f"无法读取 {label} 文件 {path}: {exc}")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise CliError(f"{label} 不是合法 JSON: {exc}")


def _env_project() -> str | None:
    return os.getenv("EVAL_PROJECT_ID") or None


def _env_session() -> str | None:
    return os.getenv("EVAL_SESSION_ID") or None


def _print_metrics(metrics: dict[str, Any]) -> None:
    if not metrics:
        print("  （无可用指标）")
        return
    for name, value in metrics.items():
        print(f"  - {metric_label(name)} ({name}): {_fmt(value)}")


def _print_run(run: dict[str, Any], as_json: bool = False) -> None:
    if as_json:
        _print_json(run)
        return
    print(f"运行 ID: {run['id']}")
    print(f"名称: {run['name']}")
    print(f"状态: {run['status']}")
    print(f"任务类型: {TASK_LABELS.get(run['task_type'], run['task_type'])}")
    print(f"数据集: {run.get('dataset_name')} ({run.get('dataset_id')})")
    print(f"结果集: {run.get('result_name')} ({run.get('result_set_id')})")
    if run.get("error"):
        print(f"错误: {run['error']}")
    summary = run.get("summary") or {}
    combination = summary.get("combination")
    if combination is not None:
        print(f"宽表快照（修订 {combination.get('revision', '—')}）:")
        if report_id := combination.get("report_id"):
            print(f"  当前报告 ID: {report_id}")
        results = {result["id"]: result for result in run.get("metric_results") or []}
        for dimension in combination.get("dimensions") or []:
            dimension_id = dimension["id"]
            print(f"  - {dimension['name']} ({dimension_id}, {dimension['method']})")
            sources = [f"{key}={dimension[key]}" for key in ("annotation_source",) if dimension.get(key)]
            if sources:
                print("    来源: " + ", ".join(sources))
            result = results.get(dimension_id) or {}
            if counts := result.get("counts"):
                print(
                    f"    总样本 {counts['total']}，适用 {counts['applicable']}，已评分 {counts['scored']}，"
                    f"待评 {counts['pending']}，失败 {counts['failed']}，不适用 {counts['not_applicable']}"
                )
            denominators = result.get("denominators") or {}
            unavailable = result.get("unavailable_reasons") or {}
            for name, value in (result.get("metrics") or {}).items():
                count = f" (n={denominators[name]})" if name in denominators else ""
                reason = f"：{unavailable[name]}" if value is None and name in unavailable else ""
                print(f"    {name}: {_fmt(value)}{count}{reason}")
        print("  完整运行结果（含分桶）请使用 runs show <运行 ID> --json")
    else:
        print("指标:")
        _print_metrics(run.get("metrics") or {})
    if summary and (combination is None or "total_samples" in summary):
        print(
            f"数据质量: 总样本 {summary.get('total_samples', 0)}，有效配对 {summary.get('paired', 0)}，"
            f"缺失 {summary.get('missing', 0)}，无效 {summary.get('invalid', 0)}，多余 {summary.get('extra', 0)}"
        )
    slices = (run.get("slices") or {}) if combination is None else {}
    for field, block in slices.items():
        values = block.get("values") or []
        if not values:
            continue
        print(f"分桶 {field}:")
        metric_names = list((values[0].get("metrics") or {}).keys())
        for row in values[:10]:
            parts = [f"{name}={_fmt((row.get('metrics') or {}).get(name))}" for name in metric_names]
            print(f"  - {row['value']} (n={row['count']}): " + ", ".join(parts))
        if len(values) > 10:
            print(f"  ... 共 {len(values)} 个取值，完整数据请使用 --json")
    warnings = summary.get("warnings") or []
    if warnings:
        print("告警:")
        for warning in warnings:
            print(f"  - {warning}")


def _print_comparison(comp: dict[str, Any], as_json: bool = False) -> None:
    if as_json:
        _print_json(comp)
        return
    base = comp["baseline_run"]
    cand = comp["candidate_run"]
    print(f"基线: {base['name']} ({base['id']})")
    print(f"候选: {cand['name']} ({cand['id']})")
    verdict_cn = {"better": "提升", "worse": "下降", "same": "持平", "unknown": "—"}
    if comp.get("kind") == "combination":
        gate = comp.get("gate") or {}
        counts = comp.get("counts") or {}
        print(f"晋升门禁: {'通过' if gate.get('passed') else '未通过'}（回归 {gate.get('regressions') if gate.get('regressions') is not None else '未知'}，人工批准 {'有' if gate.get('approved') else '无'}）")
        for reason in gate.get("reasons") or []:
            print(f"  - {reason}")
        print(
            f"变化统计: 回归 {counts.get('regression', 0)}，修复/提升 {counts.get('fix', 0)}，"
            f"输出变化 {counts.get('changed_output', 0)}，新增单元/样本 {counts.get('new', 0)}，移除单元/样本 {counts.get('removed', 0)}"
        )
        for dim in comp.get("dimensions") or []:
            print(f"评分列 {dim['name']} ({dim['id']}):")
            for entry in dim.get("metrics") or []:
                delta = entry.get("delta")
                delta_text = "—" if delta is None else f"{'+' if delta >= 0 else ''}{_fmt(delta)}"
                print(
                    f"  - {metric_label(entry['name'])} ({entry['name']}): "
                    f"{_fmt(entry['baseline'])} → {_fmt(entry['candidate'])}，变化 {delta_text}，"
                    f"结论: {verdict_cn.get(entry['verdict'], '—')}"
                )
        for kind, label in (("regression", "回归"), ("fix", "修复/提升")):
            items = (comp.get("changes") or {}).get(kind) or []
            if items:
                print(f"{label}清单（前 10 条）:")
                for item in items[:10]:
                    print(f"  - {item['sample_id']} × {item['dimension_id']}: {item['baseline_status']} → {item['candidate_status']} {item.get('reason') or ''}")
        for warning in comp.get("warnings") or []:
            print(f"告警: {warning}")
        return
    print("指标对比:")
    for entry in comp.get("metrics", []):
        delta = entry.get("delta")
        delta_text = "—" if delta is None else f"{'+' if delta >= 0 else ''}{_fmt(delta)}"
        pct = entry.get("pct_delta")
        if pct is not None:
            delta_text += f" ({'+' if pct >= 0 else ''}{pct * 100:.2f}%)"
        print(
            f"  - {metric_label(entry['name'])} ({entry['name']}): "
            f"{_fmt(entry['baseline'])} → {_fmt(entry['candidate'])}，变化 {delta_text}，"
            f"结论: {verdict_cn.get(entry['verdict'], '—')}"
        )
    outcomes = comp.get("sample_outcomes") or {}
    if outcomes.get("total"):
        print(
            f"样本胜负（主指标 {outcomes.get('primary_metric')}）: 可比较 {outcomes.get('total')}，"
            f"候选更优 {outcomes.get('wins')}，基线更优 {outcomes.get('losses')}，持平 {outcomes.get('ties')}"
        )
    for field, rows in (comp.get("slices") or {}).items():
        print(f"分桶对比 {field}:")
        for row in rows[:10]:
            parts = []
            for m in row.get("metrics", []):
                delta = m.get("delta")
                parts.append(
                    f"{m['name']}: {_fmt(m.get('baseline'))} → {_fmt(m.get('candidate'))}"
                    + (f" ({'+' if delta >= 0 else ''}{_fmt(delta)})" if delta is not None else "")
                )
            print(f"  - {row['value']} (n={row['count']}): " + "; ".join(parts))
    for warning in comp.get("warnings") or []:
        print(f"告警: {warning}")


def _wait_result(result_id: str, timeout: float = 900.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last_status = None
    while time.time() < deadline:
        rs = _request("GET", f"/api/results/{result_id}")
        if rs["status"] != last_status:
            print(f"结果集状态: {rs['status']}", flush=True)
            last_status = rs["status"]
        if rs["status"] in ("ready", "failed"):
            return rs
        time.sleep(0.6)
    raise CliError(f"等待结果集超时: {result_id}")


def _wait_run(run_id: str, timeout: float = 1800.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last_status = None
    while time.time() < deadline:
        run = _request("GET", f"/api/runs/{run_id}")
        if run["status"] != last_status:
            print(f"评测状态: {run['status']}", flush=True)
            last_status = run["status"]
        if run["status"] in ("completed", "failed"):
            return run
        time.sleep(0.8)
    raise CliError(f"等待评测运行超时: {run_id}")


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------

def cmd_projects(args: argparse.Namespace) -> int:
    if args.projects_cmd == "list":
        projects = _request("GET", "/api/projects")
        if args.json:
            _print_json(projects)
        else:
            for p in projects:
                print(f"{p['id']}  {p['name']}  [{p['task_type']}]  runs={p.get('counts', {}).get('runs', 0)}")
        return 0
    project_id = args.project_id or _env_project()
    if not project_id:
        raise CliError("请提供项目 ID，或设置环境变量 EVAL_PROJECT_ID")
    project = _request("GET", f"/api/projects/{project_id}")
    if args.json:
        _print_json(project)
    else:
        print(f"项目: {project['name']} ({project['id']})")
        print(f"描述: {project.get('description') or '—'}")
        print(f"任务类型: {TASK_LABELS.get(project['task_type'], project['task_type'])} ({project['task_type']})")
        print(f"默认指标: {json.dumps(project.get('metric_specs') or [], ensure_ascii=False)}")
        print(f"默认分桶字段: {json.dumps(project.get('slice_fields') or [], ensure_ascii=False)}")
        counts = project.get("counts") or {}
        print(f"资源: datasets={counts.get('datasets', 0)} runs={counts.get('runs', 0)} sessions={counts.get('sessions', 0)}")
    return 0


def _wait_dataset(dataset_id: str, timeout: float = 300.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        dataset = _request("GET", f"/api/datasets/{dataset_id}")
        if dataset["status"] in ("ready", "failed"):
            return dataset
        time.sleep(0.5)
    raise CliError(f"数据集准备超时: {dataset_id}")


def cmd_annotations(args: argparse.Namespace) -> int:
    if args.annotations_cmd == "list":
        jobs = _request("GET", "/api/annotations", params={"project_id": args.project or _env_project(), "dataset_id": args.dataset})
        if args.json:
            _print_json(jobs)
        else:
            for j in jobs:
                print(f"{j['id']}  {j['name']}  type={j['annotator_type']}  status={j['status']}  revision={j['revision']}  dataset={j['dataset_id']}")
        return 0
    if args.annotations_cmd == "show":
        _print_json(_request("GET", f"/api/annotations/{args.job_id}"))
        return 0
    if args.annotations_cmd == "create":
        dataset = _request("GET", f"/api/datasets/{args.dataset}")
        project_id = args.project or _env_project() or dataset["project_id"]
        payload = {
            "project_id": project_id, "dataset_id": args.dataset, "name": args.name,
            "annotator_type": args.annotator_type, "mode": args.mode, "rubric": args.rubric, "rule_version": args.rule_version,
            "min_score": args.min_score, "max_score": args.max_score,
            "pass_threshold": args.pass_threshold, "source_result_set_id": args.source_result_set,
            "session_id": _env_session(),
        }
        if args.mode == "generate":
            if not args.output_schema:
                raise CliError("generate 模式需要 --output-schema")
            payload["output_schema"] = _load_json_arg(args.output_schema, "annotations create --output-schema")
            payload["source_result_set_id"] = None
        job = _request("POST", "/api/annotations", payload=payload)
        print(f"已创建标注作业: {job['id']}  {job['name']}  type={job['annotator_type']}  mode={job['mode']}  status={job['status']}")
        if args.json:
            _print_json(job)
        return 0
    if args.annotations_cmd == "run":
        job = _request("POST", f"/api/annotations/{args.job_id}/run")
        print(f"标注作业已发起: {job['id']}  status={job['status']}")
        if args.no_wait:
            return 0
        import time

        deadline = time.time() + 900
        while time.time() < deadline:
            job = _request("GET", f"/api/annotations/{job['id']}")
            if job["status"] in ("ready", "failed"):
                break
            time.sleep(0.5)
        if job["status"] != "ready":
            raise CliError(f"标注作业失败: {job.get('error')}")
        print(f"标注作业就绪: revision={job['revision']}  派生结果集={job['revisions'][-1]['result_set_id']}")
        if args.json:
            _print_json(job)
        return 0
    if args.annotations_cmd == "update":
        payload: dict = {}
        if args.name is not None:
            payload["name"] = args.name
        if args.rubric is not None:
            payload["rubric"] = args.rubric
        if args.rule_version is not None:
            payload["rule_version"] = args.rule_version
        if args.min_score is not None:
            payload["min_score"] = args.min_score
        if args.max_score is not None:
            payload["max_score"] = args.max_score
        if args.pass_threshold is not None:
            payload["pass_threshold"] = args.pass_threshold
        if args.output_schema is not None:
            payload["output_schema"] = _load_json_arg(args.output_schema, "annotations update --output-schema")
        if not payload:
            raise CliError("没有要修改的字段")
        job = _request("PATCH", f"/api/annotations/{args.job_id}", payload=payload)
        print(f"已更新标注作业: {job['id']}  {job['name']}  revision={job['revision']}  config_stale={job['config_stale']}（历史修订不变，重跑后新规则生效）")
        if args.json:
            _print_json(job)
        return 0
    if args.annotations_cmd == "delete":
        result = _request("DELETE", f"/api/annotations/{args.job_id}")
        print("已归档（被历史快照或其他作业引用，保留记录）" if result.get("archived") else "已删除作业及其派生结果集")
        if args.json:
            _print_json(result)
        return 0
    # import
    file_path = Path(args.file).expanduser()
    if not file_path.is_file():
        raise CliError(f"文件不存在: {file_path}")
    result = _multipart_post(f"/api/annotations/{args.job_id}/import", {}, file_path)
    print(f"人工标注已导入: revision={result['job']['revision']}  派生结果集={result['result_set']['id']}")
    if args.json:
        _print_json(result)
    return 0


def cmd_datasets(args: argparse.Namespace) -> int:
    if args.datasets_cmd == "list":
        datasets = _request("GET", "/api/datasets", params={"project_id": args.project or _env_project()})
        if args.json:
            _print_json(datasets)
        else:
            for d in datasets:
                print(f"{d['id']}  {d['name']}  rows={d['row_count']}  fields={','.join(d['fields'])}")
        return 0
    if args.datasets_cmd == "show":
        dataset = _request("GET", f"/api/datasets/{args.dataset_id}")
        if args.preview and args.preview > 0:
            preview = _request("GET", f"/api/datasets/{args.dataset_id}/preview", params={"limit": args.preview})
            dataset = {**dataset, "preview_rows": preview.get("rows", [])}
        if args.json or not args.preview:
            _print_json(dataset)
        else:
            print(f"数据集: {dataset['name']} ({dataset['id']})  rows={dataset['row_count']}")
            print(f"字段: {', '.join(dataset['fields'])}")
            print(f"标注字段: {dataset['label_field']}，可分桶字段: {', '.join(dataset.get('metadata_available') or [])}")
            if dataset.get("reference_policy") == "optional":
                print("允许缺少参考值（需使用组合评估）")
            print("预览:")
            for row in dataset.get("preview_rows", []):
                print(json.dumps(row.get("record", row), ensure_ascii=False))
        return 0
    if args.datasets_cmd == "preview":
        if args.file:
            file_path = Path(args.file).expanduser()
            if not file_path.is_file():
                raise CliError(f"文件不存在: {file_path}")
            preview = _multipart_post("/api/datasets/preview", {}, file_path)
        else:
            config = _load_json_arg(args.config, "datasets preview --config")
            preview = _request("POST", "/api/datasets/preview", payload={"source_config": config})
        _print_json(preview)
        return 0
    if args.datasets_cmd == "import-http":
        project = args.project or _env_project()
        if not project:
            raise CliError("HTTP 导入数据集需要 --project 或环境变量 EVAL_PROJECT_ID")
        config = _load_json_arg(args.config, "datasets import-http --config")
        payload = {
            "project_id": project, "name": args.name, "description": args.description or "",
            "source_config": config, "reference_policy": args.reference_policy,
        }
        if args.field_mapping:
            payload["field_mapping"] = _load_json_arg(args.field_mapping, "datasets --field-mapping")
        if args.metadata_fields:
            payload["metadata_fields"] = [f.strip() for f in args.metadata_fields.split(",") if f.strip()]
        dataset = _request("POST", "/api/datasets/http", payload=payload)
        print(f"已创建数据集: {dataset['id']}  {dataset['name']}  status={dataset['status']}")
        if args.no_wait:
            return 0
        dataset = _wait_dataset(dataset["id"])
        if dataset["status"] != "ready":
            raise CliError(f"数据集准备失败: {dataset.get('error')}")
        print(f"数据集就绪: {dataset['id']}  rows={dataset['row_count']}  fields={', '.join(dataset['fields'])}")
        if args.json:
            _print_json(dataset)
        return 0
    # upload
    file_path = Path(args.file).expanduser()
    if not file_path.is_file():
        raise CliError(f"文件不存在: {file_path}")
    project = args.project or _env_project()
    if not project:
        raise CliError("上传数据集需要 --project 或环境变量 EVAL_PROJECT_ID")
    fields = {
        "project_id": project,
        "name": args.name,
        "description": args.description or "",
        "sample_id_field": args.sample_id_field,
        "label_field": args.label_field,
        "reference_policy": args.reference_policy,
        "metadata_fields": args.metadata_fields or "",
    }
    if args.field_mapping:
        fields["field_mapping"] = json.dumps(_load_json_arg(args.field_mapping, "datasets --field-mapping"), ensure_ascii=False)
    dataset = _multipart_post("/api/datasets", fields, file_path)
    print(f"已创建数据集: {dataset['id']}  {dataset['name']}  rows={dataset['row_count']}")
    return 0


def cmd_results(args: argparse.Namespace) -> int:
    if args.results_cmd == "list":
        results = _request(
            "GET",
            "/api/results",
            params={"project_id": args.project or _env_project(), "dataset_id": args.dataset},
        )
        if args.json:
            _print_json(results)
        else:
            for r in results:
                print(
                    f"{r['id']}  {r['name']}  status={r['status']}  provider={r['provider_type']}  "
                    f"rows={r['row_count']}  dataset={r['dataset_id']}"
                )
        return 0
    if args.results_cmd == "show":
        rs = _request("GET", f"/api/results/{args.result_id}")
        _print_json(rs)
        return 0
    if args.results_cmd == "upload":
        file_path = Path(args.file).expanduser()
        if not file_path.is_file():
            raise CliError(f"文件不存在: {file_path}")
        dataset = _request("GET", f"/api/datasets/{args.dataset}")
        project_id = args.project or _env_project() or dataset["project_id"]
        project = _request("GET", f"/api/projects/{project_id}")
        value_fields = ""
        if args.value_fields:
            parsed = _load_json_arg(args.value_fields, "results upload --value-fields") if args.value_fields.lstrip().startswith(("{", "[", "@")) else [f.strip() for f in args.value_fields.split(",") if f.strip()]
            value_fields = json.dumps(parsed, ensure_ascii=False)
        rs = _multipart_post(
            "/api/results/upload",
            {
                "project_id": project_id,
                "dataset_id": args.dataset,
                "name": args.name,
                "task_type": project["task_type"],
                "sample_id_field": args.sample_id_field,
                "value_field": args.value_field,
                "value_fields": value_fields,
                "metadata_fields": args.metadata_fields or "",
                "session_id": _env_session() or "",
            },
            file_path,
        )
        print(f"已创建结果集: {rs['id']}  {rs['name']}  rows={rs['row_count']}  status={rs['status']}")
        return 0
    # create command/http provider
    config = _load_json_arg(args.config, "provider --config")
    if not isinstance(config, dict):
        raise CliError("provider --config 必须是 JSON 对象")
    dataset = _request("GET", f"/api/datasets/{args.dataset}")
    project_id = args.project or _env_project() or dataset["project_id"]
    project = _request("GET", f"/api/projects/{project_id}")
    rs = _request(
        "POST",
        "/api/results",
        payload={
            "project_id": project_id,
            "dataset_id": args.dataset,
            "name": args.name,
            "task_type": project["task_type"],
            "provider_type": args.provider_type,
            "provider_config": config,
            "sample_id_field": args.sample_id_field,
            "value_field": args.value_field,
            "session_id": _env_session(),
        },
    )
    print(f"结果集已创建: {rs['id']}，状态: {rs['status']}")
    if args.no_wait:
        return 0
    rs = _wait_result(rs["id"])
    if rs["status"] != "ready":
        raise CliError(f"结果集准备失败: {rs.get('error')}")
    print(f"结果集就绪: {rs['id']}  rows={rs['row_count']}  summary={json.dumps(rs.get('summary') or {}, ensure_ascii=False)}")
    return 0


def cmd_runs(args: argparse.Namespace) -> int:
    if args.runs_cmd == "list":
        runs = _request(
            "GET",
            "/api/runs",
            params={
                "project_id": args.project or _env_project(),
                "dataset_id": args.dataset,
                "limit": args.limit,
            },
        )
        if args.json:
            _print_json(runs)
        else:
            for r in runs:
                summary = r.get("summary") or {}
                combination = summary.get("combination")
                if combination is not None:
                    metric_text = f"宽表快照 revision={combination.get('revision', '—')}"
                else:
                    primary = summary.get("primary_metric")
                    metric_text = f"{primary}={_fmt((r.get('metrics') or {}).get(primary))}" if primary else ""
                print(f"{r['id']}  {r['name']}  status={r['status']}  {metric_text}  dataset={r['dataset_id']}")
        return 0
    if args.runs_cmd == "show":
        run = _request("GET", f"/api/runs/{args.run_id}")
        _print_run(run, as_json=args.json)
        return 0
    if args.runs_cmd == "import-human-scores":
        file_path = Path(args.file).expanduser()
        if not file_path.is_file():
            raise CliError(f"文件不存在: {file_path}")
        run = _multipart_post(
            f"/api/runs/{urllib.parse.quote(args.run_id, safe='')}/human-scores",
            {"expected_revision": str(args.expected_revision)},
            file_path,
        )
        _print_run(run, as_json=args.json)
        return 0
    # create
    if args.combination is not None:
        raise CliError("评测模式（--combination）已移除，请改用 --jobs <评判作业ID,...> 生成宽表快照")
    job_ids = None
    if args.jobs is not None:
        job_ids = [s.strip() for s in args.jobs.replace("，", ",").split(",") if s.strip()]
        if not job_ids:
            raise CliError("--jobs 不能为空")
    dataset = _request("GET", f"/api/datasets/{args.dataset}")
    project_id = args.project or _env_project() or dataset["project_id"]
    project = _request("GET", f"/api/projects/{project_id}")
    if job_ids is not None:
        scoring = {"annotation_jobs": job_ids}
    else:
        metric_specs = _load_json_arg(args.metrics, "指标 --metrics") if args.metrics else project.get("metric_specs")
        if not isinstance(metric_specs, list):
            raise CliError("--metrics 必须是 JSON 数组，例如 '[{\"type\":\"classification\",\"params\":{}}]'")
        scoring = {"metric_specs": metric_specs}
    if args.slice_fields is not None:
        slice_fields = [s.strip() for s in args.slice_fields.replace("，", ",").split(",") if s.strip()]
    else:
        slice_fields = project.get("slice_fields") or []
    payload = {
        "project_id": project_id,
        "dataset_id": args.dataset,
        "result_set_id": args.result_set,
        "name": args.name,
        "slice_fields": slice_fields,
        "session_id": args.session or _env_session(),
        **scoring,
    }
    run = _request("POST", "/api/runs", payload=payload)
    print(f"评测运行已创建: {run['id']}，状态: {run['status']}")
    if args.no_wait:
        return 0
    run = _wait_run(run["id"])
    _print_run(run)
    if run["status"] != "completed":
        raise CliError(f"评测运行失败: {run.get('error')}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    comp = _request("GET", f"/api/runs/{args.run_id}/compare", params={"baseline": args.baseline})
    _print_comparison(comp, as_json=args.json)
    return 0


def cmd_reports(args: argparse.Namespace) -> int:
    if args.reports_cmd == "list":
        reports = _request(
            "GET", "/api/reports", params={"project_id": args.project or _env_project(), "run_id": args.run}
        )
        if args.json:
            _print_json(reports)
        else:
            for rep in reports:
                print(f"{rep['id']}  [{rep['kind']}]  {rep['title']}  run={rep['run_id']}")
        return 0
    if args.reports_cmd == "show":
        rep = _request("GET", f"/api/reports/{args.report_id}")
        if args.json:
            _print_json(rep)
        else:
            print(rep.get("markdown") or "")
        return 0
    # create
    run = _request("GET", f"/api/runs/{args.run}")
    project_id = args.project or run["project_id"]
    kind = "comparison" if args.baseline else "run"
    payload = {
        "project_id": project_id,
        "kind": kind,
        "run_id": args.run,
        "baseline_run_id": args.baseline,
        "title": args.title,
        "session_id": args.session or _env_session(),
    }
    rep = _request("POST", "/api/reports", payload=payload)
    print(f"报告已生成: {rep['id']}  [{rep['kind']}]  {rep['title']}")
    print(f"下载: {_base_url()}{rep['download_url']}")
    if args.json:
        _print_json(rep)
    else:
        print()
        print(rep.get("markdown") or "")
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evalctl",
        description="AlgoEval Copilot 评测 CLI：管理数据集、结果集、评测运行、对比与报告。默认自动关联 EVAL_PROJECT_ID 与 EVAL_SESSION_ID。",
    )
    sub = parser.add_subparsers(dest="group", required=True)

    # projects
    p = sub.add_parser("projects", help="查看评测项目")
    psub = p.add_subparsers(dest="projects_cmd", required=True)
    x = psub.add_parser("list", help="列出项目")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_projects)
    x = psub.add_parser("show", help="查看项目配置（默认当前项目）")
    x.add_argument("project_id", nargs="?")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_projects)

    # datasets
    p = sub.add_parser("datasets", help="查看、预览或导入项目数据集")
    dsub = p.add_subparsers(dest="datasets_cmd", required=True)
    x = dsub.add_parser("list", help="列出数据集")
    x.add_argument("--project")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_datasets)
    x = dsub.add_parser("show", help="查看数据集详情")
    x.add_argument("dataset_id")
    x.add_argument("--preview", type=int, default=0, help="附带展示前 N 条样本")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_datasets)
    x = dsub.add_parser("preview", help="预览文件字段（不落库）")
    x.add_argument("--file", help="本地表格文件（csv/xlsx/json/jsonl）")
    x.add_argument("--config", help="http 拉取配置 JSON 或 @文件（与 --file 二选一）")
    x.set_defaults(func=cmd_datasets)
    x = dsub.add_parser("upload", help="上传 JSONL/CSV/XLSX 数据集（同步导入，按项目任务类型校验标注）")
    x.add_argument("file")
    x.add_argument("--name", required=True)
    x.add_argument("--description", default="")
    x.add_argument("--project")
    x.add_argument("--sample-id-field", default="sample_id")
    x.add_argument("--label-field", default="label")
    x.add_argument(
        "--reference-policy",
        choices=["required", "optional"],
        default="required",
        help="参考值策略：required（默认）或 optional（允许缺少参考值，需使用组合评估）",
    )
    x.add_argument("--metadata-fields", default="", help="逗号分隔，留空则使用除 ID/标注外的全部字段")
    x.add_argument("--field-mapping", help='字段映射 JSON 或 @文件，如 {"sample_id_field":"id","label_field":"label","metadata_fields":["channel"]}；映射键覆盖同名扁平参数')
    x.set_defaults(func=cmd_datasets)
    x = dsub.add_parser("import-http", help="从 HTTP 接口拉取创建项目数据集（异步，默认等待就绪）")
    x.add_argument("--name", required=True)
    x.add_argument("--description", default="")
    x.add_argument("--project")
    x.add_argument("--config", required=True, help='http 配置 JSON 或 @文件，如 {"url":"http://…","method":"GET","response_field":"results"}')
    x.add_argument("--field-mapping", help="字段映射 JSON 或 @文件")
    x.add_argument("--reference-policy", choices=["required", "optional"], default="required")
    x.add_argument("--metadata-fields", default="", help="逗号分隔，留空则使用除 ID/标注外的全部字段")
    x.add_argument("--no-wait", action="store_true")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_datasets)

    # annotations
    p = sub.add_parser("annotations", help="管理标注作业（agent / human 派生结果集）")
    nsub = p.add_subparsers(dest="annotations_cmd", required=True)
    x = nsub.add_parser("list", help="列出标注作业")
    x.add_argument("--project")
    x.add_argument("--dataset")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_annotations)
    x = nsub.add_parser("show", help="查看标注作业详情")
    x.add_argument("job_id")
    x.set_defaults(func=cmd_annotations)
    x = nsub.add_parser("create", help="创建标注作业")
    x.add_argument("--dataset", required=True)
    x.add_argument("--name", required=True)
    x.add_argument("--annotator-type", choices=["agent", "human"], default="agent")
    x.add_argument("--mode", choices=["judge", "generate"], default="judge", help="judge 评判标注（默认）或 generate 生产输出")
    x.add_argument("--rubric", default="", help="judge 模式必填评分规则；generate 模式留空")
    x.add_argument("--output-schema", help='generate 模式必填：字段类型 JSON 或 @文件，如 {"title":"string","quantity":"integer"}')
    x.add_argument("--rule-version", default="v1")
    x.add_argument("--min-score", type=float, default=0)
    x.add_argument("--max-score", type=float, default=10)
    x.add_argument("--pass-threshold", type=float)
    x.add_argument("--source-result-set", help="judge agent 标注的预测上下文结果集 ID（generate 模式不接受）")
    x.add_argument("--project")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_annotations)
    x = nsub.add_parser("run", help="运行 agent 标注作业（产生新修订派生集）")
    x.add_argument("job_id")
    x.add_argument("--no-wait", action="store_true")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_annotations)
    x = nsub.add_parser("update", help="编辑标注作业配置（只影响未来快照，历史修订不变）")
    x.add_argument("job_id")
    x.add_argument("--name")
    x.add_argument("--rubric")
    x.add_argument("--rule-version")
    x.add_argument("--min-score", type=float)
    x.add_argument("--max-score", type=float)
    x.add_argument("--pass-threshold", type=float)
    x.add_argument("--output-schema", help="generate 模式字段类型 JSON 或 @文件")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_annotations)
    x = nsub.add_parser("delete", help="删除标注作业（被历史快照或其他作业引用则归档）")
    x.add_argument("job_id")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_annotations)
    x = nsub.add_parser("import", help="为 human 标注作业导入评分文件")
    x.add_argument("job_id")
    x.add_argument("file", help="csv/xlsx/json/jsonl 评分文件")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_annotations)

    # results
    p = sub.add_parser("results", help="管理评估结果集（预测输出）")
    rsub = p.add_subparsers(dest="results_cmd", required=True)
    x = rsub.add_parser("list", help="列出结果集")
    x.add_argument("--project")
    x.add_argument("--dataset")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_results)
    x = rsub.add_parser("show", help="查看结果集详情")
    x.add_argument("result_id")
    x.set_defaults(func=cmd_results)
    x = rsub.add_parser("create", help="用本机命令或 HTTP 接口生成结果集")
    x.add_argument("--dataset", required=True)
    x.add_argument("--name", required=True)
    x.add_argument("--provider-type", required=True, choices=["command", "http"])
    x.add_argument("--config", required=True, help="JSON 字符串或 @文件；如 '{\"command\":\"python3\",\"args\":[\"pred.py\"]}'")
    x.add_argument("--sample-id-field", default="sample_id")
    x.add_argument("--value-field", default="prediction")
    x.add_argument("--project")
    x.add_argument("--no-wait", action="store_true")
    x.set_defaults(func=cmd_results)
    x = rsub.add_parser("upload", help="上传 JSONL/CSV 结果文件")
    x.add_argument("file")
    x.add_argument("--dataset", required=True)
    x.add_argument("--name", required=True)
    x.add_argument("--sample-id-field", default="sample_id")
    x.add_argument("--value-field", default="prediction")
    x.add_argument("--value-fields", help='对象预测映射：JSON 对象 {"title":"title",...}、字段名数组 / 逗号分隔列表，或 @文件；设置后覆盖 --value-field')
    x.add_argument("--metadata-fields", default="", help="逗号分隔；把这些结果列并入样本 metadata（如 elapsed,http_code,retries）")
    x.add_argument("--project")
    x.set_defaults(func=cmd_results)

    # runs
    p = sub.add_parser("runs", help="创建和查看评测运行")
    nsub = p.add_subparsers(dest="runs_cmd", required=True)
    x = nsub.add_parser("list", help="列出评测运行")
    x.add_argument("--project")
    x.add_argument("--dataset")
    x.add_argument("--limit", type=int, default=20)
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_runs)
    x = nsub.add_parser("show", help="查看评测运行结果")
    x.add_argument("run_id")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_runs)
    x = nsub.add_parser("create", help="发起一次评测运行（默认等待完成）")
    x.add_argument("--dataset", required=True)
    x.add_argument("--result-set", required=True)
    mode = x.add_mutually_exclusive_group()
    mode.add_argument("--metrics", help="普通评测指标数组 JSON 或 @文件；缺省使用项目默认指标")
    mode.add_argument("--jobs", help="评判作业 ID 列表（逗号分隔），生成宽表快照；每个作业一列评分")
    mode.add_argument("--combination", help="已移除：请改用 --jobs")
    x.add_argument("--name")
    x.add_argument("--slice-fields", help="逗号分隔；缺省使用项目默认分桶字段")
    x.add_argument("--project")
    x.add_argument("--session")
    x.add_argument("--no-wait", action="store_true")
    x.set_defaults(func=cmd_runs)
    x = nsub.add_parser("import-human-scores", help="为已完成的宽表快照导入人工评分")
    x.add_argument("run_id")
    x.add_argument("file", help="JSON、JSONL 或 CSV 评分文件")
    x.add_argument("--expected-revision", type=int, required=True, help="从 runs show --json 读取当前组合评估修订号")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_runs)

    # compare
    p = sub.add_parser("compare", help="对比候选运行与基线运行")
    p.add_argument("run_id", help="候选运行 ID")
    p.add_argument("--baseline", required=True, help="基线运行 ID")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_compare)

    # reports
    p = sub.add_parser("reports", help="生成和查看评测报告")
    psub = p.add_subparsers(dest="reports_cmd", required=True)
    x = psub.add_parser("list", help="列出报告")
    x.add_argument("--run")
    x.add_argument("--project")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_reports)
    x = psub.add_parser("show", help="查看报告 Markdown")
    x.add_argument("report_id")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_reports)
    x = psub.add_parser("create", help="生成运行报告；提供 --baseline 时生成对比报告")
    x.add_argument("--run", required=True)
    x.add_argument("--baseline")
    x.add_argument("--title")
    x.add_argument("--project")
    x.add_argument("--session")
    x.add_argument("--json", action="store_true")
    x.set_defaults(func=cmd_reports)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except CliError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
