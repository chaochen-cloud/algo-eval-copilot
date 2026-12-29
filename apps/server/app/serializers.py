from __future__ import annotations

import hashlib
from typing import Any

from .models import AgentProfile, AnnotationJob, Dataset, EvalRun, Project, Report, ResultSet, Session
from .utils import iso


def annotation_job_dict(j: AnnotationJob) -> dict[str, Any]:
    revisions = j.revisions or []
    config_stale = False
    if revisions:
        provenance = revisions[-1].get("provenance") or {}
        rubric_sha = hashlib.sha256((j.rubric or "").encode("utf-8")).hexdigest()
        config_stale = provenance.get("rubric_sha256") != rubric_sha or provenance.get("rule_version") != j.rule_version
    return {
        "id": j.id,
        "project_id": j.project_id,
        "dataset_id": j.dataset_id,
        "name": j.name,
        "annotator_type": j.annotator_type,
        "mode": j.mode,
        "rubric": j.rubric,
        "rule_version": j.rule_version,
        "min_score": j.min_score,
        "max_score": j.max_score,
        "pass_threshold": j.pass_threshold,
        "output_schema": j.output_schema or {},
        "source_result_set_id": j.source_result_set_id,
        "agent_profile_id": j.agent_profile_id,
        "status": j.status,
        "revision": j.revision,
        "revisions": revisions,
        "error": j.error,
        "session_id": j.session_id,
        "archived_at": iso(j.archived_at),
        "config_stale": config_stale,
        "created_at": iso(j.created_at),
        "updated_at": iso(j.updated_at),
    }


def project_dict(p: Project, counts: dict[str, int] | None = None) -> dict[str, Any]:
    data = {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "task_type": p.task_type,
        "metric_specs": p.metric_specs or [],
        "combination_defaults": p.combination_defaults or [],
        "workflow": p.workflow or {},
        "slice_fields": p.slice_fields or [],
        "created_at": iso(p.created_at),
        "updated_at": iso(p.updated_at),
    }
    if counts is not None:
        data["counts"] = counts
    return data


def agent_dict(a: AgentProfile) -> dict[str, Any]:
    return {
        "id": a.id,
        "name": a.name,
        "description": a.description,
        "kind": a.kind,
        "command": a.command,
        "args": a.args or [],
        "env": a.env or {},
        "permission_policy": a.permission_policy or {},
        "created_at": iso(a.created_at),
        "updated_at": iso(a.updated_at),
    }


def session_dict(
    s: Session,
    *,
    project_name: str | None = None,
    agent_name: str | None = None,
    last_message: str | None = None,
) -> dict[str, Any]:
    return {
        "id": s.id,
        "project_id": s.project_id,
        "project_name": project_name,
        "agent_profile_id": s.agent_profile_id,
        "agent_name": agent_name,
        "title": s.title,
        "status": s.status,
        "acp_session_id": s.acp_session_id,
        "workspace_path": s.workspace_path,
        "config_snapshot": s.config_snapshot or {},
        "modes": s.modes,
        "current_mode_id": s.current_mode_id,
        "last_error": s.last_error,
        "last_message": last_message,
        "created_at": iso(s.created_at),
        "updated_at": iso(s.updated_at),
    }


def dataset_dict(d: Dataset) -> dict[str, Any]:
    return {
        "id": d.id,
        "project_id": d.project_id,
        "name": d.name,
        "description": d.description,
        "filename": d.filename,
        "source_type": d.source_type,
        "source_config": d.source_config or {},
        "field_mapping": d.field_mapping or {},
        "format": d.format,
        "row_count": d.row_count,
        "sample_id_field": d.sample_id_field,
        "label_field": d.label_field,
        "reference_policy": d.reference_policy,
        "metadata_fields": d.metadata_fields or [],
        "fields": d.fields or [],
        "metadata_available": d.metadata_available or [],
        "checksum": d.checksum,
        "status": d.status,
        "error": d.error,
        "created_at": iso(d.created_at),
        "updated_at": iso(d.updated_at),
    }


def result_set_dict(r: ResultSet) -> dict[str, Any]:
    return {
        "id": r.id,
        "project_id": r.project_id,
        "dataset_id": r.dataset_id,
        "name": r.name,
        "task_type": r.task_type,
        "provider_type": r.provider_type,
        "provider_config": r.provider_config or {},
        "sample_id_field": r.sample_id_field,
        "value_field": r.value_field,
        "annotation_job_id": r.annotation_job_id,
        "annotation_revision": r.annotation_revision,
        "status": r.status,
        "row_count": r.row_count,
        "summary": r.summary or {},
        "error": r.error,
        "session_id": r.session_id,
        "created_at": iso(r.created_at),
        "updated_at": iso(r.updated_at),
    }


def run_dict(r: EvalRun) -> dict[str, Any]:
    return {
        "id": r.id,
        "project_id": r.project_id,
        "dataset_id": r.dataset_id,
        "dataset_name": r.dataset_name,
        "result_set_id": r.result_set_id,
        "result_name": r.result_name,
        "name": r.name,
        "task_type": r.task_type,
        "metric_specs": r.metric_specs or [],
        "slice_fields": r.slice_fields or [],
        "status": r.status,
        "progress": r.progress,
        "metrics": r.metrics or {},
        "metric_results": r.metric_results or [],
        "slices": r.slices or {},
        "summary": r.summary or {},
        "error": r.error,
        "session_id": r.session_id,
        "created_at": iso(r.created_at),
        "started_at": iso(r.started_at),
        "finished_at": iso(r.finished_at),
    }


def run_brief(r: EvalRun) -> dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "task_type": r.task_type,
        "dataset_id": r.dataset_id,
        "dataset_name": r.dataset_name,
        "status": r.status,
        "metrics": r.metrics or {},
        "created_at": iso(r.created_at),
        "finished_at": iso(r.finished_at),
    }


def report_dict(r: Report, *, markdown: str | None = None) -> dict[str, Any]:
    data = {
        "id": r.id,
        "project_id": r.project_id,
        "kind": r.kind,
        "run_id": r.run_id,
        "baseline_run_id": r.baseline_run_id,
        "title": r.title,
        "session_id": r.session_id,
        "download_url": f"/api/reports/{r.id}/download",
        "created_at": iso(r.created_at),
    }
    if markdown is not None:
        data["markdown"] = markdown
    return data
