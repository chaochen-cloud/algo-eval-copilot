from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator

TaskType = Literal["classification", "ranking", "generation", "regression", "rag", "agent", "structured"]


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
    workflow: dict[str, Any] | None = None


class ProjectDelete(BaseModel):
    confirmed: Literal[True]
    confirm_name: str = Field(min_length=1, max_length=200)
    confirmation_token: str = Field(min_length=64, max_length=64)


class AgentProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    kind: Literal["acp", "qoder"] = "acp"
    command: str = Field(min_length=1, max_length=200)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)

    @field_validator("name", "command")
    @classmethod
    def nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称和启动命令不能为空")
        return value

    @model_validator(mode="after")
    def valid_entry(self):
        if any("\0" in value for value in [self.name, self.description, self.command, *self.args, *self.env.keys(), *self.env.values()]):
            raise ValueError("入口配置不能包含 NUL 字符")
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) for key in self.env):
            raise ValueError("环境变量名格式无效")
        return self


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
    trust_workspace: StrictBool = False


class WorkspaceTrustConfirm(BaseModel):
    confirmed: StrictBool
    workspace_path: str = Field(min_length=1, max_length=500)

    @field_validator("confirmed")
    @classmethod
    def explicitly_confirmed(cls, value: bool) -> bool:
        if not value:
            raise ValueError("必须明确确认信任当前工作区")
        return value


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


class ResultUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)


class RunCreate(BaseModel):
    project_id: str
    dataset_id: str
    result_set_id: str
    name: str | None = None
    metric_specs: list[dict[str, Any]] = Field(default_factory=list)
    combination: dict[str, Any] | None = None
    annotation_jobs: list[str] | None = None
    slice_fields: list[str] = Field(default_factory=list)
    session_id: str | None = None


class ReportCreate(BaseModel):
    project_id: str
    kind: Literal["run", "comparison"] = "run"
    run_id: str
    baseline_run_id: str | None = None
    title: str | None = None
    session_id: str | None = None
    config: dict[str, Any] | None = None


class PromotionDecision(BaseModel):
    approved: StrictBool
    reviewer: str = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("reviewer")
    @classmethod
    def reviewer_nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("批准人不能为空")
        return value


class DatasetCreateHttp(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    source_config: dict[str, Any] = Field(default_factory=dict)
    field_mapping: dict[str, Any] = Field(default_factory=dict)
    reference_policy: Literal["required", "optional"] = "required"
    metadata_fields: list[str] | None = None


class DatasetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)


class AnnotationJobCreate(BaseModel):
    project_id: str
    dataset_id: str
    name: str = Field(min_length=1, max_length=200)
    annotator_type: Literal["agent", "human"] = "agent"
    mode: Literal["judge", "generate"] = "judge"
    rubric: str = ""
    rule_version: str = "v1"
    min_score: float = 0
    max_score: float = 10
    pass_threshold: float | None = None
    output_schema: dict[str, Any] = Field(default_factory=dict)
    source_result_set_id: str | None = None
    session_id: str | None = None

    @model_validator(mode="after")
    def mode_constraints(self):
        if self.mode == "generate":
            if self.annotator_type != "agent":
                raise ValueError("generate 模式仅支持 agent 标注者")
            if not self.output_schema:
                raise ValueError("generate 模式必须提供 output_schema")
            if self.source_result_set_id:
                raise ValueError("generate 模式不接受 source_result_set_id")
            if len(self.rubric) > 8000:
                raise ValueError("generate 模式任务/规则文本不能超过 8000 字符")
        return self


class AnnotationJobUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    rubric: str | None = None
    rule_version: str | None = None
    min_score: float | None = None
    max_score: float | None = None
    pass_threshold: float | None = None
    output_schema: dict[str, Any] | None = None
