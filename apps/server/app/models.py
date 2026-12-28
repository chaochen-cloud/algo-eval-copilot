from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .utils import new_id, now_utc


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("prj"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    task_type: Mapped[str] = mapped_column(String(32), default="classification")
    metric_specs: Mapped[list] = mapped_column(JSON, default=list)
    combination_defaults: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    workflow: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    slice_fields: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class DemoProject(Base):
    __tablename__ = "demo_projects"

    task_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), unique=True)
    baseline_run_id: Mapped[str] = mapped_column(ForeignKey("eval_runs.id"))
    candidate_run_id: Mapped[str] = mapped_column(ForeignKey("eval_runs.id"))
    report_id: Mapped[str] = mapped_column(ForeignKey("reports.id"))


class AgentProfile(Base):
    __tablename__ = "agent_profiles"

    id: Mapped[str] = mapped_column(String(60), primary_key=True, default=lambda: new_id("agt"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(32), default="acp")
    command: Mapped[str] = mapped_column(String(200), default="")
    args: Mapped[list] = mapped_column(JSON, default=list)
    env: Mapped[dict] = mapped_column(JSON, default=dict)
    permission_policy: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ses"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    agent_profile_id: Mapped[str] = mapped_column(ForeignKey("agent_profiles.id"))
    title: Mapped[str] = mapped_column(String(240), default="新会话")
    status: Mapped[str] = mapped_column(String(32), default="idle")
    acp_session_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    workspace_path: Mapped[str] = mapped_column(String(500), default="")
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    modes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    current_mode_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class SessionEvent(Base):
    __tablename__ = "session_events"
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uq_session_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class PermissionRequest(Base):
    __tablename__ = "permission_requests"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("perm"))
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    acp_request_id: Mapped[str] = mapped_column(String(80))
    tool_call: Mapped[dict] = mapped_column(JSON, default=dict)
    options: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    option_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DataAsset(Base):
    __tablename__ = "data_assets"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ast"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    source_type: Mapped[str] = mapped_column(String(16), default="upload")
    source_config: Mapped[dict] = mapped_column(JSON, default=dict)
    field_mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    fields: Mapped[list] = mapped_column(JSON, default=list)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    format: Mapped[str] = mapped_column(String(16), default="jsonl")
    checksum: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(24), default="pending")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_path: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class AnnotationJob(Base):
    __tablename__ = "annotation_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ann"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    annotator_type: Mapped[str] = mapped_column(String(16), default="agent")
    mode: Mapped[str] = mapped_column(String(16), default="judge", server_default="judge")
    rubric: Mapped[str] = mapped_column(Text, default="")
    rule_version: Mapped[str] = mapped_column(String(80), default="v1")
    min_score: Mapped[float] = mapped_column(Float, default=0.0)
    max_score: Mapped[float] = mapped_column(Float, default=10.0)
    pass_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_schema: Mapped[dict] = mapped_column(JSON, default=dict)
    source_result_set_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    agent_profile_id: Mapped[str] = mapped_column(String(60), default="qoder")
    status: Mapped[str] = mapped_column(String(24), default="pending")
    revision: Mapped[int] = mapped_column(Integer, default=0)
    revisions: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ds"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    asset_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    filename: Mapped[str] = mapped_column(String(260), default="")
    format: Mapped[str] = mapped_column(String(16), default="jsonl")
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    sample_id_field: Mapped[str] = mapped_column(String(80), default="sample_id")
    label_field: Mapped[str] = mapped_column(String(80), default="label")
    reference_policy: Mapped[str] = mapped_column(String(16), default="required", server_default="required")
    metadata_fields: Mapped[list] = mapped_column(JSON, default=list)
    fields: Mapped[list] = mapped_column(JSON, default=list)
    metadata_available: Mapped[list] = mapped_column(JSON, default=list)
    checksum: Mapped[str] = mapped_column(String(64), default="")
    artifact_path: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class ResultSet(Base):
    __tablename__ = "result_sets"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rs"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    task_type: Mapped[str] = mapped_column(String(32))
    provider_type: Mapped[str] = mapped_column(String(32), default="upload")
    provider_config: Mapped[dict] = mapped_column(JSON, default=dict)
    sample_id_field: Mapped[str] = mapped_column(String(80), default="sample_id")
    value_field: Mapped[str] = mapped_column(String(80), default="prediction")
    annotation_job_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    annotation_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    artifact_path: Mapped[str] = mapped_column(String(500), default="")
    logs_path: Mapped[str] = mapped_column(String(500), default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("run"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    dataset_name: Mapped[str] = mapped_column(String(200), default="")
    result_set_id: Mapped[str] = mapped_column(ForeignKey("result_sets.id"))
    result_name: Mapped[str] = mapped_column(String(200), default="")
    name: Mapped[str] = mapped_column(String(240), default="")
    task_type: Mapped[str] = mapped_column(String(32))
    metric_specs: Mapped[list] = mapped_column(JSON, default=list)
    slice_fields: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(24), default="queued")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    metric_results: Mapped[list] = mapped_column(JSON, default=list)
    slices: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    samples_path: Mapped[str] = mapped_column(String(500), default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("rep"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24), default="run")
    run_id: Mapped[str] = mapped_column(ForeignKey("eval_runs.id"), index=True)
    baseline_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    title: Mapped[str] = mapped_column(String(260), default="")
    markdown_path: Mapped[str] = mapped_column(String(500), default="")
    json_path: Mapped[str] = mapped_column(String(500), default="")
    zip_path: Mapped[str] = mapped_column(String(500), default="")
    session_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
