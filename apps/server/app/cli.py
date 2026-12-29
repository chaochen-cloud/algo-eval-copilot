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


def _project_id(args: argparse.Namespace) -> str:
    project_id = getattr(args, "project", None) or _env_project()
    if not project_id:
        raise CliError("请提供项目 ID（--project），或设置环境变量 EVAL_PROJECT_ID")
    return project_id


def _wait_execution(execution_id: str, timeout: float = 1800.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last_status = None
    while time.time() < deadline:
        exe = _request("GET", f"/api/executions/{execution_id}")
        if exe["status"] != last_status:
            print(f"执行状态: {exe['status']} ({exe.get('processed', 0)}/{exe.get('total', 0)})", flush=True)
            last_status = exe["status"]
        if exe["status"] in ("succeeded", "failed", "cancelled"):
            return exe
        time.sleep(0.8)
    raise CliError(f"等待执行超时: {execution_id}")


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
                counts = p.get("counts") or {}
                print(f"{p['id']}  {p['name']}  tables={counts.get('datasets', 0)} executions={counts.get('runs', 0)}")
        return 0
    project = _request("GET", f"/api/projects/{_project_id(args)}")
    _print_json(project)
    return 0


def cmd_eval_tables(args: argparse.Namespace) -> int:
    if args.tables_cmd == "list":
        tables = _request("GET", f"/api/projects/{_project_id(args)}/eval-tables")
        if args.json:
            _print_json(tables)
        else:
            for t in tables:
                print(f"{t['id']}  {t['name']}  [{t['status']}]  rows={t.get('row_count', 0)}")
        return 0
    if args.tables_cmd == "upload":
        file_path = Path(args.file).expanduser()
        if not file_path.is_file():
            raise CliError(f"文件不存在: {file_path}")
        table = _multipart_post(
            f"/api/projects/{_project_id(args)}/eval-tables",
            {"name": args.name or file_path.stem, "sample_id_field": args.sample_id_field},
            file_path,
        )
        _print_json(table)
        return 0
    if args.tables_cmd == "rows":
        rows = _request("GET", f"/api/eval-tables/{args.table_id}/rows", params={"offset": args.offset, "limit": args.limit})
        _print_json(rows)
        return 0
    if args.tables_cmd == "delete":
        _print_json(_request("DELETE", f"/api/eval-tables/{args.table_id}"))
        return 0
    table = _request("GET", f"/api/eval-tables/{args.table_id}")
    _print_json(table)
    return 0


def cmd_eval_specs(args: argparse.Namespace) -> int:
    if args.specs_cmd == "list":
        specs = _request("GET", f"/api/projects/{_project_id(args)}/eval-specs")
        if args.json:
            _print_json(specs)
        else:
            for s in specs:
                print(f"{s['id']}  {s['name']}  v{s.get('version', 1)}  columns={','.join(s.get('annotation_columns') or [])}")
        return 0
    if args.specs_cmd == "create":
        body = _load_json_arg(args.config, "规范配置")
        if not isinstance(body, dict):
            raise CliError("规范配置必须是 JSON 对象（name/rules/dimensions/input_columns）")
        _print_json(_request("POST", f"/api/projects/{_project_id(args)}/eval-specs", body))
        return 0
    if args.specs_cmd == "delete":
        _print_json(_request("DELETE", f"/api/eval-specs/{args.spec_id}"))
        return 0
    _print_json(_request("GET", f"/api/eval-specs/{args.spec_id}"))
    return 0


def cmd_executions(args: argparse.Namespace) -> int:
    if args.executions_cmd == "list":
        exes = _request("GET", f"/api/projects/{_project_id(args)}/executions")
        if args.json:
            _print_json(exes)
        else:
            for e in exes:
                print(f"{e['id']}  {e['name']}  [{e['status']}]  {e.get('processed', 0)}/{e.get('total', 0)}")
        return 0
    if args.executions_cmd == "create":
        body: dict[str, Any] = {
            "project_id": _project_id(args),
            "eval_table_id": args.table,
            "eval_spec_id": args.spec,
            "simulated": bool(args.simulated),
            "concurrency": args.concurrency,
        }
        if args.name:
            body["name"] = args.name
        if args.model:
            body["model"] = args.model
        exe = _request("POST", "/api/executions", body)
        print(f"执行 ID: {exe['id']}", flush=True)
        if not args.no_wait:
            exe = _wait_execution(exe["id"])
        _print_json(exe)
        return 0 if exe["status"] in ("succeeded", "queued", "running") else 1
    if args.executions_cmd == "cancel":
        _print_json(_request("POST", f"/api/executions/{args.execution_id}/cancel"))
        return 0
    if args.executions_cmd == "retry-failed":
        exe = _request("POST", f"/api/executions/{args.execution_id}/retry-failed", {})
        print(f"原地重跑执行: {exe['id']}", flush=True)
        if not args.no_wait:
            exe = _wait_execution(exe["id"])
        _print_json(exe)
        return 0 if exe["status"] in ("succeeded", "queued", "running") else 1
    if args.executions_cmd == "delete":
        result = _request("DELETE", f"/api/executions/{args.execution_id}")
        print(f"已删除执行 {args.execution_id}（关联报告 {result.get('reports_deleted', 0)} 个）")
        return 0
    if args.executions_cmd == "wide-rows":
        rows = _request("GET", f"/api/executions/{args.execution_id}/wide-rows", params={"offset": args.offset, "limit": args.limit})
        _print_json(rows)
        return 0
    _print_json(_request("GET", f"/api/executions/{args.execution_id}"))
    return 0


def cmd_reports(args: argparse.Namespace) -> int:
    if args.reports_cmd == "list":
        reports = _request("GET", f"/api/projects/{_project_id(args)}/eval-reports")
        if args.json:
            _print_json(reports)
        else:
            for r in reports:
                print(f"{r['id']}  {r['title']}  execution={r.get('execution_id')}")
        return 0
    if args.reports_cmd == "create":
        body: dict[str, Any] = {}
        if args.title:
            body["title"] = args.title
        if args.config:
            body["metric_config"] = _load_json_arg(args.config, "指标配置")
        _print_json(_request("POST", f"/api/executions/{args.execution}/reports", body))
        return 0
    report = _request("GET", f"/api/eval-reports/{args.report_id}")
    if args.json:
        _print_json(report)
    else:
        print(report.get("markdown") or json.dumps(report.get("metrics") or {}, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evalctl", description="AlgoEval Copilot 评测平台 CLI（四阶段：评测数据 → 配置 → 执行 → 报告）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出完整结果")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("projects", help="查看评测项目")
    psub = p.add_subparsers(dest="projects_cmd", required=True)
    psub.add_parser("list", help="列出项目")
    x = psub.add_parser("show", help="查看项目（默认当前项目）")
    x.add_argument("project", nargs="?", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    p.set_defaults(func=cmd_projects)

    p = sub.add_parser("eval-tables", help="管理评测数据表")
    tsub = p.add_subparsers(dest="tables_cmd", required=True)
    x = tsub.add_parser("list", help="列出评测表")
    x.add_argument("--project", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    x = tsub.add_parser("show", help="查看评测表详情")
    x.add_argument("table_id")
    x = tsub.add_parser("upload", help="上传 JSONL/CSV/XLSX 评测表")
    x.add_argument("file")
    x.add_argument("--name", help="评测表名称（默认取文件名）")
    x.add_argument("--sample-id-field", default="sample_id")
    x.add_argument("--project", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    x = tsub.add_parser("rows", help="预览评测表数据行")
    x.add_argument("table_id")
    x.add_argument("--offset", type=int, default=0)
    x.add_argument("--limit", type=int, default=50)
    x = tsub.add_parser("delete", help="删除评测表（被执行引用则拒绝）")
    x.add_argument("table_id")
    p.set_defaults(func=cmd_eval_tables)

    p = sub.add_parser("eval-specs", help="管理评测规范（标注维度配置）")
    ssub = p.add_subparsers(dest="specs_cmd", required=True)
    x = ssub.add_parser("list", help="列出评测规范")
    x.add_argument("--project", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    x = ssub.add_parser("show", help="查看规范详情")
    x.add_argument("spec_id")
    x = ssub.add_parser("create", help="创建规范（JSON 或 @文件）")
    x.add_argument("--config", required=True, help="规范 JSON（name/rules/dimensions/input_columns），支持 @文件路径")
    x.add_argument("--project", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    x = ssub.add_parser("delete", help="删除规范（被执行引用则拒绝）")
    x.add_argument("spec_id")
    p.set_defaults(func=cmd_eval_specs)

    p = sub.add_parser("executions", help="发起和查看评测执行")
    esub = p.add_subparsers(dest="executions_cmd", required=True)
    x = esub.add_parser("list", help="列出执行")
    x.add_argument("--project", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    x = esub.add_parser("show", help="查看执行详情")
    x.add_argument("execution_id")
    x = esub.add_parser("create", help="发起执行（默认等待完成）")
    x.add_argument("--table", required=True, help="评测表 ID")
    x.add_argument("--spec", required=True, help="评测规范 ID")
    x.add_argument("--name", help="执行名称")
    x.add_argument("--model", help="裁判模型（默认 Qoder 当前模型）")
    x.add_argument("--simulated", action="store_true", help="模拟执行，不调用真实模型")
    x.add_argument("--concurrency", type=int, default=2)
    x.add_argument("--no-wait", action="store_true", help="立即返回，不等待完成")
    x.add_argument("--project", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    x = esub.add_parser("cancel", help="取消执行")
    x.add_argument("execution_id")
    x = esub.add_parser("retry-failed", help="在原执行上就地重跑失败/未完成样本（保留已成功，不新增历史）")
    x.add_argument("execution_id")
    x.add_argument("--no-wait", action="store_true", help="立即返回，不等待完成")
    x = esub.add_parser("delete", help="删除执行（级联删除宽表/过程/关联报告；进行中拒绝）")
    x.add_argument("execution_id")
    x = esub.add_parser("wide-rows", help="查看执行宽表结果")
    x.add_argument("execution_id")
    x.add_argument("--offset", type=int, default=0)
    x.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_executions)

    p = sub.add_parser("reports", help="生成和查看评测报告")
    rsub = p.add_subparsers(dest="reports_cmd", required=True)
    x = rsub.add_parser("list", help="列出报告")
    x.add_argument("--project", help="项目 ID（默认取 EVAL_PROJECT_ID）")
    x = rsub.add_parser("show", help="查看报告 Markdown")
    x.add_argument("report_id")
    x = rsub.add_parser("create", help="为已结束的执行生成报告")
    x.add_argument("--execution", required=True, help="执行 ID")
    x.add_argument("--title", help="报告标题")
    x.add_argument("--config", help="指标配置 JSON（metrics/group_by），支持 @文件路径")
    p.set_defaults(func=cmd_reports)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except CliError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())