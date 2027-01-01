from __future__ import annotations

from typing import Any

from .models import EvalReport, EvalSpec, EvalTable, Execution
from .utils import iso


def eval_table_dict(table: EvalTable) -> dict[str, Any]:
    return {
        "id": table.id, "project_id": table.project_id, "name": table.name,
        "description": table.description, "source_type": table.source_type,
        "source_config": table.source_config or {}, "format": table.format,
        "columns": table.columns or [], "row_count": table.row_count,
        "sample_id_field": table.sample_id_field, "status": table.status,
        "error": table.error, "checksum": table.checksum,
        "created_at": iso(table.created_at), "updated_at": iso(table.updated_at),
    }


def eval_spec_dict(spec: EvalSpec) -> dict[str, Any]:
    from .services.specs import annotation_columns

    dimensions = spec.dimensions or []
    return {
        "id": spec.id, "project_id": spec.project_id, "name": spec.name,
        "description": spec.description, "version": spec.version, "rules": spec.rules,
        "dimensions": dimensions, "input_columns": spec.input_columns or [],
        "annotation_columns": annotation_columns(dimensions), "status": spec.status,
        "created_at": iso(spec.created_at), "updated_at": iso(spec.updated_at),
    }


def execution_dict(exe: Execution) -> dict[str, Any]:
    return {
        "id": exe.id, "project_id": exe.project_id, "eval_table_id": exe.eval_table_id,
        "eval_spec_id": exe.eval_spec_id, "name": exe.name,
        "spec_snapshot": exe.spec_snapshot or {}, "agent_profile_id": exe.agent_profile_id,
        "model": exe.model, "model_args": exe.model_args or {}, "simulated": bool(exe.simulated),
        "concurrency": exe.concurrency, "timeout_seconds": exe.timeout_seconds,
        "status": exe.status, "total": exe.total, "processed": exe.processed,
        "succeeded": exe.succeeded, "warnings": exe.warnings, "failed": exe.failed, "session_id": exe.session_id,
        "error": exe.error, "created_at": iso(exe.created_at),
        "started_at": iso(exe.started_at), "finished_at": iso(exe.finished_at),
    }


def eval_report_dict(report: EvalReport, markdown: str | None = None) -> dict[str, Any]:
    data = {
        "id": report.id, "project_id": report.project_id, "execution_id": report.execution_id,
        "title": report.title, "metric_config": report.metric_config or {},
        "metrics": report.metrics or {}, "status": report.status,
        "created_at": iso(report.created_at),
        "download_url": f"/api/eval-reports/{report.id}/download",
    }
    if markdown is not None:
        data["markdown"] = markdown
    return data

def pipeline_run_dict(run) -> dict[str, Any]:
    return {
        "id": run.id, "project_id": run.project_id, "status": run.status, "stage": run.stage,
        "eval_table_id": run.eval_table_id, "execution_id": run.execution_id, "report_id": run.report_id,
        "inspection_enabled": bool(run.inspection_enabled), "options": run.options or {},
        "error": run.error,
        "created_at": iso(run.created_at), "updated_at": iso(run.updated_at), "finished_at": iso(run.finished_at),
    }
