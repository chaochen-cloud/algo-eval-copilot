from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TaskType = Literal["classification", "ranking", "generation", "regression", "rag", "agent"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    task_type: TaskType = "classification"
    metric_specs: list[dict[str, Any]] = Field(default_factory=list)
    slice_fields: list[str] = Field(default_factory=list)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    task_type: TaskType | None = None
    metric_specs: list[dict[str, Any]] | None = None
    slice_fields: list[str] | None = None


class ProjectDelete(BaseModel):
    confirmed: Literal[True]
    confirm_name: str = Field(min_length=1, max_length=200)
    confirmation_token: str = Field(min_length=64, max_length=64)


class AgentProfileUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    command: str | None = None
    args: list[str] | None = None
    env: dict[str, str] | None = None
    permission_policy: dict[str, Any] | None = None


class SessionCreate(BaseModel):
    project_id: str
    agent_profile_id: str
    title: str | None = None


class SessionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)


class MessageCreate(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class PermissionDecision(BaseModel):
    decision: Literal["allow_once", "allow_always", "reject"]


class ModeSet(BaseModel):
    mode_id: str


class ResultCreate(BaseModel):
    project_id: str
    dataset_id: str
    name: str = Field(min_length=1, max_length=200)
    task_type: TaskType
    provider_type: Literal["command", "http"]
    provider_config: dict[str, Any] = Field(default_factory=dict)
    sample_id_field: str = "sample_id"
    value_field: str = "prediction"
    session_id: str | None = None


class RunCreate(BaseModel):
    project_id: str
    dataset_id: str
    result_set_id: str
    name: str | None = None
    metric_specs: list[dict[str, Any]]
    slice_fields: list[str] = Field(default_factory=list)
    session_id: str | None = None


class ReportCreate(BaseModel):
    project_id: str
    kind: Literal["run", "comparison"] = "run"
    run_id: str
    baseline_run_id: str | None = None
    title: str | None = None
    session_id: str | None = None
