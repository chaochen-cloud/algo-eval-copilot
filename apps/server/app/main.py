from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from . import config
from .acp.manager import manager
from .acp.judge import judge_pool
from .db import SessionLocal, init_db
from .eval.metrics import LLMJudgeMetric, default_metric_specs, normalize_metric_specs
from .events import emit
from .models import AgentProfile, EvalRun, PermissionRequest, Project, ResultSet, Session as SessionModel
from .routes import router
from .utils import now_utc


def seed_defaults() -> None:
    with SessionLocal() as db:
        agents = [
            {
                "id": "qoder",
                "name": "Qoder CLI (ACP)",
                "kind": "qoder",
                "description": "通过原生 ACP（qoder --acp）接入本机 Qoder CLI，优先复用本机登录态，仅在 Agent 要求时认证。",
                "command": "qoder",
                "args": ["--acp"],
                "env": {},
                "permission_policy": {
                    "note": "默认使用 Default 模式，工具审批由 Qoder 通过 ACP 发起；可在会话右侧切换模式。",
                    "modes": ["default", "acceptEdits", "auto", "dontAsk", "yolo"],
                },
            },
            {
                "id": "test-agent",
                "name": "内置测试 Agent",
                "kind": "test",
                "description": "不调用模型的 ACP 测试 Agent，用于验证流式消息、工具调用与审批交互。",
                "command": "node",
                "args": ["${REPO_ROOT}/packages/acp-test-agent/index.mjs"],
                "env": {},
                "permission_policy": {
                    "note": "消息中包含“权限”或“审批”时会发起权限请求。",
                },
            },
        ]
        for spec in agents:
            if db.get(AgentProfile, spec["id"]) is None:
                db.add(
                    AgentProfile(
                        id=spec["id"],
                        name=spec["name"],
                        description=spec["description"],
                        kind=spec["kind"],
                        command=spec["command"],
                        args=spec["args"],
                        env=spec["env"],
                        permission_policy=spec["permission_policy"],
                        created_at=now_utc(),
                        updated_at=now_utc(),
                    )
                )
        project_count = int(db.scalar(select(func.count()).select_from(Project)) or 0)
        if project_count == 0:
            db.add(
                Project(
                    id="default",
                    name="我的评测项目",
                    description="通用离线评测项目，可在右侧调整任务类型、默认指标与分桶字段。",
                    task_type="classification",
                    metric_specs=normalize_metric_specs(
                        "classification", default_metric_specs("classification")
                    ),
                    slice_fields=[],
                    created_at=now_utc(),
                    updated_at=now_utc(),
                )
            )
        for project in db.scalars(select(Project)).all():
            specs = [
                {"type": "llm_judge", "params": LLMJudgeMetric.normalize_params(spec.get("params") or {})}
                if spec.get("type") == "llm_judge" else spec
                for spec in project.metric_specs or []
            ]
            if specs != project.metric_specs:
                project.metric_specs = specs
            if project.id == "demo-llm-judge":
                project.description = project.description.replace("实际评分前请配置模型与服务端密钥，并确认费用。", "实际评分通过本机 Qoder ACP 独立裁判会话进行，请先确认 Qoder 登录状态与额度。")
        db.commit()


async def recover_interrupted() -> None:
    now = now_utc()
    recovered_sessions: list[str] = []
    with SessionLocal() as db:
        for rs in db.scalars(select(ResultSet).where(ResultSet.status.in_(["pending", "running"]))).all():
            rs.status = "failed"
            rs.error = "服务重启导致结果集准备中断，请重新创建"
            rs.updated_at = now
        for run in db.scalars(select(EvalRun).where(EvalRun.status.in_(["queued", "running"]))).all():
            run.status = "failed"
            run.error = "服务重启导致评测运行中断，请重新发起"
            run.finished_at = now
            run.progress = 1.0
        for perm in db.scalars(select(PermissionRequest).where(PermissionRequest.status == "pending")).all():
            perm.status = "expired"
            perm.decision = "expired"
            perm.resolved_at = now
        for session in db.scalars(
            select(SessionModel).where(SessionModel.status.in_(["starting", "running", "waiting_permission"]))
        ).all():
            session.status = "idle"
            session.last_error = None
            session.updated_at = now
            recovered_sessions.append(session.id)
        db.commit()
    for session_id in recovered_sessions:
        await emit(
            session_id,
            "system_notice",
            {"text": "服务已重启，当前会话已暂停；发送新消息可继续，历史记录完整保留。", "level": "warning"},
        )
        with SessionLocal() as db:
            row = db.get(SessionModel, session_id)
            if row is not None:
                payload = {
                    "status": row.status,
                    "last_error": row.last_error,
                    "acp_session_id": row.acp_session_id,
                    "modes": row.modes,
                    "current_mode_id": row.current_mode_id,
                }
        await emit(session_id, "session.status", payload)


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_dir(config.WORKSPACE_DIR)
    init_db()
    seed_defaults()
    await recover_interrupted()
    judge_pool.open()
    try:
        yield
    finally:
        await judge_pool.close_all()
        await manager.close_all()


app = FastAPI(title="AlgoEval Copilot", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


@app.get("/")
def root():
    return {"name": "AlgoEval Copilot API", "docs": "/docs", "health": "/api/health"}
