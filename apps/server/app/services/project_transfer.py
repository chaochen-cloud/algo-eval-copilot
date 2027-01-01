from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from .. import config
from ..models import AgentProfile, EvalReport, EvalSpec, EvalTable, Execution, Project
from ..utils import iso, new_id, now_utc

FORMAT = "aec-project-archive"
FORMAT_VERSION = 1
SCOPE = "eval"

MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_SINGLE_FILE_BYTES = 64 * 1024 * 1024
MAX_FILE_COUNT = 20_000

WORKFLOW_ID_KEYS = ("evalTableId", "specId", "executionId", "reportId")

_BUCKET_BY_KEY = {
    "eval_tables": config.EVAL_TABLES_DIR,
    "executions": config.EXECUTIONS_DIR,
    "eval_reports": config.EVAL_REPORTS_DIR,
}


class ProjectTransferError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    return datetime.fromisoformat(text)


def _workspace_root() -> Path:
    return config.WORKSPACE_DIR.resolve()


def _entity_dir(bucket: str, entity_id: str) -> Path:
    workspace = _workspace_root()
    rel = _BUCKET_BY_KEY.get(bucket, bucket)
    parent = (workspace / rel).resolve()
    expected = (workspace / rel).resolve()
    if parent != expected:
        raise ProjectTransferError(409, "工作区路径异常，拒绝操作")
    path = (parent / entity_id).resolve()
    if path.parent != parent or entity_id in (".", "..") or "/" in entity_id or "\\" in entity_id:
        raise ProjectTransferError(409, "产物路径无效")
    return path


def _eval_records(db: DbSession, project_id: str) -> dict[str, list]:
    return {
        "eval_tables": list(db.scalars(select(EvalTable).where(EvalTable.project_id == project_id).order_by(EvalTable.id)).all()),
        "eval_specs": list(db.scalars(select(EvalSpec).where(EvalSpec.project_id == project_id).order_by(EvalSpec.id)).all()),
        "executions": list(db.scalars(select(Execution).where(Execution.project_id == project_id).order_by(Execution.id)).all()),
        "eval_reports": list(db.scalars(select(EvalReport).where(EvalReport.project_id == project_id).order_by(EvalReport.id)).all()),
    }


def _export_blockers(records: dict[str, list]) -> list[str]:
    blockers: list[str] = []
    for row in records["eval_tables"]:
        if row.status in ("pending", "running"):
            blockers.append(f"评测表 {row.id} 尚未就绪（{row.status}）")
    for row in records["executions"]:
        if row.status in ("queued", "running"):
            blockers.append(f"评测执行 {row.id} 仍在进行（{row.status}）")
    return blockers


def _project_payload(project: Project) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "task_type": project.task_type,
        "metric_specs": project.metric_specs or [],
        "combination_defaults": project.combination_defaults or [],
        "workflow": project.workflow or {},
        "slice_fields": project.slice_fields or [],
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
    }


def _eval_table_payload(row: EvalTable) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "name": row.name,
        "description": row.description,
        "source_type": row.source_type,
        "source_config": row.source_config or {},
        "format": row.format,
        "columns": row.columns or [],
        "row_count": row.row_count,
        "sample_id_field": row.sample_id_field,
        "status": row.status,
        "error": row.error,
        "checksum": row.checksum,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def _eval_spec_payload(row: EvalSpec) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "name": row.name,
        "description": row.description,
        "version": row.version,
        "rules": row.rules,
        "dimensions": row.dimensions or [],
        "input_columns": row.input_columns or [],
        "status": row.status,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def _execution_payload(row: Execution) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "eval_table_id": row.eval_table_id,
        "eval_spec_id": row.eval_spec_id,
        "name": row.name,
        "spec_snapshot": row.spec_snapshot or {},
        "agent_profile_id": row.agent_profile_id,
        "model": row.model,
        "model_args": row.model_args or {},
        "simulated": bool(row.simulated),
        "concurrency": row.concurrency,
        "timeout_seconds": row.timeout_seconds,
        "isolate_errors": bool(row.isolate_errors),
        "status": row.status,
        "total": row.total,
        "processed": row.processed,
        "succeeded": row.succeeded,
        "warnings": row.warnings,
        "failed": row.failed,
        "error": row.error,
        "created_at": iso(row.created_at),
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
    }


def _eval_report_payload(row: EvalReport) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "execution_id": row.execution_id,
        "title": row.title,
        "metric_config": row.metric_config or {},
        "metrics": row.metrics or {},
        "status": row.status,
        "created_at": iso(row.created_at),
    }


def _agent_refs(db: DbSession, executions: list[Execution]) -> list[dict[str, str]]:
    seen: set[str] = set()
    refs: list[dict[str, str]] = []
    for exe in executions:
        agent_id = exe.agent_profile_id or "qoder"
        if agent_id in seen:
            continue
        seen.add(agent_id)
        agent = db.get(AgentProfile, agent_id)
        refs.append({"id": agent_id, "name": agent.name if agent else agent_id})
    return refs


def _collect_files(records: dict[str, list]) -> tuple[list[dict[str, Any]], list[str], int]:
    file_entries: list[dict[str, Any]] = []
    warnings: list[str] = []
    total_size = 0

    def add_tree(key: str, entity_id: str) -> None:
        nonlocal total_size
        dir_path = _entity_dir(key, entity_id)
        if not dir_path.exists():
            warnings.append(f"磁盘目录缺失: {key}/{entity_id}")
            return
        for path in sorted(dir_path.rglob("*")):
            if not path.is_file():
                continue
            if path.is_symlink():
                warnings.append(f"跳过符号链接: {path.relative_to(dir_path)}")
                continue
            size = path.stat().st_size
            if size > MAX_SINGLE_FILE_BYTES:
                raise ProjectTransferError(413, f"单文件超过上限: {path.name}")
            rel = path.relative_to(dir_path).as_posix()
            archive_path = f"files/{key}/{entity_id}/{rel}"
            total_size += size
            if total_size > MAX_ARCHIVE_BYTES:
                raise ProjectTransferError(413, "导出包预计超过体积上限")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            file_entries.append({"archive_path": archive_path, "sha256": digest, "size": size})

    for row in records["eval_tables"]:
        add_tree("eval_tables", row.id)
    for row in records["executions"]:
        add_tree("executions", row.id)
    for row in records["eval_reports"]:
        add_tree("eval_reports", row.id)

    if len(file_entries) > MAX_FILE_COUNT:
        raise ProjectTransferError(413, "导出文件数量超过上限")
    return file_entries, warnings, total_size


def export_preview(db: DbSession, project_id: str) -> dict[str, Any]:
    project = db.get(Project, project_id)
    if project is None:
        raise ProjectTransferError(404, "项目不存在")
    records = _eval_records(db, project_id)
    blockers = _export_blockers(records)
    warnings: list[str] = []
    estimated_size = 0
    file_count = 0
    try:
        files, file_warnings, estimated_size = _collect_files(records)
        file_count = len(files)
        warnings.extend(file_warnings)
    except ProjectTransferError as exc:
        if exc.status_code != 413:
            raise
        warnings.append(str(exc))
        files = []
    counts = {key: len(rows) for key, rows in records.items()}
    return {
        "project_id": project.id,
        "name": project.name,
        "scope": SCOPE,
        "counts": counts,
        "file_count": file_count,
        "estimated_bytes": estimated_size,
        "can_export": not blockers,
        "blockers": blockers,
        "warnings": warnings,
    }


def build_export_zip(db: DbSession, project_id: str) -> tuple[bytes, str]:
    project = db.get(Project, project_id)
    if project is None:
        raise ProjectTransferError(404, "项目不存在")
    records = _eval_records(db, project_id)
    blockers = _export_blockers(records)
    if blockers:
        raise ProjectTransferError(409, blockers[0])

    files, warnings, _ = _collect_files(records)
    manifest = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "scope": SCOPE,
        "exported_at": iso(now_utc()),
        "project": _project_payload(project),
        "eval_tables": [_eval_table_payload(r) for r in records["eval_tables"]],
        "eval_specs": [_eval_spec_payload(r) for r in records["eval_specs"]],
        "executions": [_execution_payload(r) for r in records["executions"]],
        "eval_reports": [_eval_report_payload(r) for r in records["eval_reports"]],
        "agent_profile_refs": _agent_refs(db, records["executions"]),
        "files": files,
        "stats": {key: len(rows) for key, rows in records.items()},
        "warnings": warnings,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for entry in files:
            archive_path = entry["archive_path"]
            parts = archive_path.split("/")
            if len(parts) < 4 or parts[0] != "files":
                continue
            bucket, entity_id = parts[1], parts[2]
            rel = "/".join(parts[3:])
            source = _entity_dir(bucket, entity_id) / rel
            if source.is_file():
                zf.write(source, archive_path)
    filename = f"{project.id}.aecproj.zip"
    return buffer.getvalue(), filename


def _read_manifest_from_zip(data: bytes) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if "manifest.json" not in zf.namelist():
                raise ProjectTransferError(400, "压缩包缺少 manifest.json")
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    except zipfile.BadZipFile as exc:
        raise ProjectTransferError(400, "无效的 ZIP 文件") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProjectTransferError(400, "manifest.json 解析失败") from exc
    return manifest


def _validate_manifest(manifest: dict[str, Any]) -> None:
    if manifest.get("format") != FORMAT:
        raise ProjectTransferError(400, "不支持的归档格式")
    if manifest.get("format_version") != FORMAT_VERSION:
        raise ProjectTransferError(400, "不支持的 format_version")
    if manifest.get("scope") != SCOPE:
        raise ProjectTransferError(400, "仅支持 scope=eval 的评测域归档")
    if not isinstance(manifest.get("project"), dict):
        raise ProjectTransferError(400, "manifest 缺少 project")


def _zip_file_warnings(data: bytes, manifest: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    listed = {e["archive_path"] for e in manifest.get("files") or [] if isinstance(e, dict) and e.get("archive_path")}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = {n for n in zf.namelist() if n != "manifest.json" and not n.endswith("/")}
            missing = listed - names
            extra = names - listed
            for path in sorted(missing)[:20]:
                warnings.append(f"清单中的文件未出现在压缩包: {path}")
            for path in sorted(extra)[:20]:
                if not path.startswith("files/"):
                    warnings.append(f"忽略未授权路径: {path}")
    except zipfile.BadZipFile:
        pass
    return warnings


def import_preview(db: DbSession, data: bytes) -> dict[str, Any]:
    manifest = _read_manifest_from_zip(data)
    _validate_manifest(manifest)
    project = manifest["project"]
    source_name = str(project.get("name") or "未命名项目")
    counts = {
        "eval_tables": len(manifest.get("eval_tables") or []),
        "eval_specs": len(manifest.get("eval_specs") or []),
        "executions": len(manifest.get("executions") or []),
        "eval_reports": len(manifest.get("eval_reports") or []),
    }
    warnings = list(manifest.get("warnings") or []) + _zip_file_warnings(data, manifest)
    agent_refs = manifest.get("agent_profile_refs") or []
    for ref in agent_refs:
        if isinstance(ref, dict) and ref.get("id") and db.get(AgentProfile, ref["id"]) is None:
            warnings.append(f"本地未找到 Agent 配置「{ref.get('name') or ref['id']}」，导入后仅保留引用 ID")
    return {
        "scope": SCOPE,
        "source_project_id": project.get("id"),
        "source_name": source_name,
        "exported_at": manifest.get("exported_at"),
        "counts": counts,
        "file_count": len(manifest.get("files") or []),
        "agent_profile_refs": agent_refs,
        "warnings": warnings,
        "suggested_name": f"{source_name} (导入)",
    }


def _safe_extract_zip(data: bytes, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    count = 0
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if name == "manifest.json":
                continue
            if not name.startswith("files/eval_tables/") and not name.startswith("files/executions/") and not name.startswith("files/eval_reports/"):
                raise ProjectTransferError(400, f"非法归档路径: {name}")
            rel = name[len("files/") :]
            if ".." in Path(rel).parts:
                raise ProjectTransferError(400, f"非法归档路径: {name}")
            if info.file_size > MAX_SINGLE_FILE_BYTES:
                raise ProjectTransferError(413, f"单文件超过上限: {name}")
            total += info.file_size
            if total > MAX_ARCHIVE_BYTES:
                raise ProjectTransferError(413, "导入包超过体积上限")
            count += 1
            if count > MAX_FILE_COUNT:
                raise ProjectTransferError(413, "导入文件数量超过上限")
            root = dest.resolve()
            target = (dest / rel).resolve()
            if root != target and root not in target.parents:
                raise ProjectTransferError(400, "解压路径越界")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)


def _remap_workflow(workflow: dict[str, Any] | None, id_map: dict[str, str]) -> dict[str, Any]:
    if not workflow:
        return {}
    out = dict(workflow)
    for key in WORKFLOW_ID_KEYS:
        old = out.get(key)
        if old and old in id_map:
            out[key] = id_map[old]
    return out


def _copy_entity_tree(bucket_key: str, old_id: str, new_id: str, extracted_root: Path) -> None:
    src = extracted_root / bucket_key / old_id
    if not src.exists():
        return
    dest = _entity_dir(bucket_key, new_id)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)


def apply_import(db: DbSession, data: bytes, *, name: str | None = None) -> dict[str, Any]:
    manifest = _read_manifest_from_zip(data)
    _validate_manifest(manifest)
    src_project = manifest["project"]
    import_name = (name or f"{src_project.get('name') or '项目'} (导入)").strip()
    if not import_name:
        raise ProjectTransferError(400, "项目名称不能为空")

    staging_parent = _workspace_root() / ".imports"
    staging_parent.mkdir(parents=True, exist_ok=True)
    staging = staging_parent / new_id("import")
    extracted = staging / "files"
    warnings = list(manifest.get("warnings") or []) + _zip_file_warnings(data, manifest)

    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))

    new_project_id = new_id("prj")
    id_map: dict[str, str] = {src_project["id"]: new_project_id}
    materialized_dirs: list[Path] = []

    try:
        _safe_extract_zip(data, extracted)

        project = Project(
            id=new_project_id,
            name=import_name[:200],
            description=str(src_project.get("description") or ""),
            task_type=src_project.get("task_type") or "classification",
            metric_specs=src_project.get("metric_specs") or [],
            combination_defaults=src_project.get("combination_defaults") or [],
            workflow={},
            slice_fields=src_project.get("slice_fields") or [],
            created_at=now_utc(),
            updated_at=now_utc(),
        )
        db.add(project)
        db.flush()

        for row in manifest.get("eval_tables") or []:
            new_id_tbl = new_id("tbl")
            id_map[row["id"]] = new_id_tbl
            table = EvalTable(
                id=new_id_tbl,
                project_id=new_project_id,
                name=row["name"],
                description=row.get("description") or "",
                source_type=row.get("source_type") or "upload",
                source_config=row.get("source_config") or {},
                format=row.get("format") or "jsonl",
                columns=row.get("columns") or [],
                row_count=int(row.get("row_count") or 0),
                sample_id_field=row.get("sample_id_field") or "sample_id",
                status=row.get("status") or "ready",
                error=row.get("error"),
                artifact_path="",
                checksum=row.get("checksum") or "",
                created_at=_parse_iso(row.get("created_at")) or now_utc(),
                updated_at=now_utc(),
            )
            db.add(table)
            db.flush()
            artifact = _entity_dir(config.EVAL_TABLES_DIR, new_id_tbl) / "rows.jsonl"
            _copy_entity_tree(config.EVAL_TABLES_DIR, row["id"], new_id_tbl, extracted)
            materialized_dirs.append(_entity_dir(config.EVAL_TABLES_DIR, new_id_tbl))
            if artifact.exists():
                table.artifact_path = str(artifact)
                table.checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
            else:
                warnings.append(f"评测表 {row['id']} 缺少 rows.jsonl")

        for row in manifest.get("eval_specs") or []:
            new_id_spec = new_id("spec")
            id_map[row["id"]] = new_id_spec
            spec = EvalSpec(
                id=new_id_spec,
                project_id=new_project_id,
                name=row["name"],
                description=row.get("description") or "",
                version=int(row.get("version") or 1),
                rules=row.get("rules") or "",
                dimensions=row.get("dimensions") or [],
                input_columns=row.get("input_columns") or [],
                status=row.get("status") or "draft",
                created_at=_parse_iso(row.get("created_at")) or now_utc(),
                updated_at=now_utc(),
            )
            db.add(spec)

        db.flush()

        for row in manifest.get("executions") or []:
            new_id_exe = new_id("exe")
            id_map[row["id"]] = new_id_exe
            work_dir = _entity_dir(config.EXECUTIONS_DIR, new_id_exe)
            _copy_entity_tree(config.EXECUTIONS_DIR, row["id"], new_id_exe, extracted)
            materialized_dirs.append(work_dir)
            wide_path = work_dir / "wide_rows.jsonl"
            process_dir = work_dir / "process"
            exe = Execution(
                id=new_id_exe,
                project_id=new_project_id,
                eval_table_id=id_map[row["eval_table_id"]],
                eval_spec_id=id_map[row["eval_spec_id"]],
                name=row.get("name") or "",
                spec_snapshot=row.get("spec_snapshot") or {},
                agent_profile_id=row.get("agent_profile_id") or "qoder",
                model=row.get("model"),
                model_args=row.get("model_args") or {},
                simulated=1 if row.get("simulated") else 0,
                concurrency=int(row.get("concurrency") or 2),
                timeout_seconds=int(row.get("timeout_seconds") or 120),
                isolate_errors=1 if row.get("isolate_errors", True) else 0,
                status=row.get("status") or "succeeded",
                total=int(row.get("total") or 0),
                processed=int(row.get("processed") or 0),
                succeeded=int(row.get("succeeded") or 0),
                warnings=int(row.get("warnings") or 0),
                failed=int(row.get("failed") or 0),
                session_id=None,
                wide_table_path=str(wide_path) if wide_path.exists() else "",
                process_dir=str(process_dir) if process_dir.exists() else "",
                error=row.get("error"),
                created_at=_parse_iso(row.get("created_at")) or now_utc(),
                started_at=_parse_iso(row.get("started_at")),
                finished_at=_parse_iso(row.get("finished_at")),
            )
            db.add(exe)

        db.flush()

        for row in manifest.get("eval_reports") or []:
            new_id_rpt = new_id("rpt")
            id_map[row["id"]] = new_id_rpt
            report_dir = _entity_dir(config.EVAL_REPORTS_DIR, new_id_rpt)
            _copy_entity_tree(config.EVAL_REPORTS_DIR, row["id"], new_id_rpt, extracted)
            materialized_dirs.append(report_dir)
            md_path = report_dir / "report.md"
            json_path = report_dir / "report.json"
            report = EvalReport(
                id=new_id_rpt,
                project_id=new_project_id,
                execution_id=id_map[row["execution_id"]],
                title=row.get("title") or "",
                metric_config=row.get("metric_config") or {},
                metrics=row.get("metrics") or {},
                markdown_path=str(md_path) if md_path.exists() else "",
                json_path=str(json_path) if json_path.exists() else "",
                status=row.get("status") or "ready",
                created_at=_parse_iso(row.get("created_at")) or now_utc(),
            )
            db.add(report)

        project.workflow = _remap_workflow(src_project.get("workflow") or {}, id_map)
        project.updated_at = now_utc()
        db.commit()
    except Exception:
        db.rollback()
        for path in reversed(materialized_dirs):
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    return {
        "imported": True,
        "project_id": new_project_id,
        "name": import_name,
        "warnings": warnings,
        "counts": {
            "eval_tables": len(manifest.get("eval_tables") or []),
            "eval_specs": len(manifest.get("eval_specs") or []),
            "executions": len(manifest.get("executions") or []),
            "eval_reports": len(manifest.get("eval_reports") or []),
        },
    }