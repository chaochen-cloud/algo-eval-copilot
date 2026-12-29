from __future__ import annotations

import asyncio
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .. import config
from ..db import SessionLocal
from ..events import emit
from ..models import AgentProfile, PermissionRequest, Session as SessionModel
from ..utils import iso, new_id, now_utc, resolve_placeholders
from .client import AcpClient, RpcError
from .discovery import check_entry, expand_entry_path, find_executable, resolve_environment


class SessionBusyError(Exception):
    pass


@dataclass
class Runtime:
    session_id: str
    client: AcpClient
    acp_session_id: str
    prompt_task: asyncio.Task[Any] | None = None
    pending_permissions: dict[str, asyncio.Future[str | None]] = field(default_factory=dict)
    auto_allow: bool = False
    cancel_requested: bool = False
    current_text_id: str | None = None
    current_thought_id: str | None = None
    exit_code: int | None = None
    closed: bool = False


def _pick_auth_method(methods: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not methods:
        return None
    for method in methods:
        if method.get("id") == "qodercli-login":
            return method
    return methods[0]


def _requires_authentication(exc: RpcError) -> bool:
    # ACP 认证错误和本地进程错误共用 -32000，不能仅凭该代码触发登录。
    message = exc.message.lower()
    if "workspace trust required" in message:
        return False
    return exc.code == 401 or any(
        text in message
        for text in (
            "authentication required", "authentication is required", "not authenticated",
            "login required", "login is required", "please authenticate", "qodercontext not created",
            "未登录", "未认证", "请先登录", "需要登录", "需要认证", "登录已失效", "登录已过期",
        )
    )


def _pick_permission_option(options: list[dict[str, Any]], decision: str) -> str | None:
    def kind(opt: dict[str, Any]) -> str:
        return str(opt.get("kind") or "").lower()

    def name(opt: dict[str, Any]) -> str:
        return str(opt.get("name") or opt.get("optionId") or "").lower()

    if decision in ("allow_once", "allow_always"):
        prefs = ["allow_once", "allow_always"] if decision == "allow_once" else ["allow_always", "allow_once"]
        for wanted in prefs:
            for opt in options:
                if kind(opt) == wanted and opt.get("optionId"):
                    return str(opt["optionId"])
        for opt in options:
            if opt.get("optionId") and (
                kind(opt).startswith("allow") or any(w in name(opt) for w in ("允许", "allow", "yes", "是"))
            ):
                return str(opt["optionId"])
        return None
    for wanted in ("reject_once", "reject_always"):
        for opt in options:
            if kind(opt) == wanted and opt.get("optionId"):
                return str(opt["optionId"])
    for opt in options:
        if opt.get("optionId") and (
            kind(opt).startswith("reject")
            or any(w in name(opt) for w in ("拒绝", "reject", "deny", "no", "否", "取消"))
        ):
            return str(opt["optionId"])
    return None


class SessionManager:
    def __init__(self) -> None:
        self.runtimes: dict[str, Runtime] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, session_id: str) -> asyncio.Lock:
        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        return lock

    # ------------------------------------------------------------------ workspace

    def prepare_workspace(self, row: SessionModel) -> Path:
        workspace = Path(row.workspace_path)
        workspace.mkdir(parents=True, exist_ok=True)
        bin_dir = workspace / ".agent" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        (workspace / "artifacts").mkdir(exist_ok=True)

        evalctl_bin = Path(sys.executable).parent / "evalctl"
        wrapper = bin_dir / "evalctl"
        if evalctl_bin.exists():
            body = f'#!/bin/sh\nexec "{evalctl_bin}" "$@"\n'
        else:
            body = f'#!/bin/sh\nexec "{sys.executable}" -m app.cli "$@"\n'
        wrapper.write_text(body, encoding="utf-8")
        wrapper.chmod(0o755)

        snapshot = row.config_snapshot or {}
        project = snapshot.get("project") or {}
        agent = snapshot.get("agent") or {}
        agents_md = f"""# AlgoEval Copilot 评测工作区

你是算法效果评测平台中的评测助手，当前在会话工作区 `{workspace}` 中工作。

## 当前上下文
- 会话 ID: `{row.id}`（环境变量 `EVAL_SESSION_ID`）
- 项目: {project.get('name', '')}（`{project.get('id', row.project_id)}`，环境变量 `EVAL_PROJECT_ID`）
- 任务类型: {project.get('task_type', '')}
- 默认指标: `{json.dumps(project.get('metric_specs') or [], ensure_ascii=False)}`
- 默认分桶字段: `{json.dumps(project.get('slice_fields') or [], ensure_ascii=False)}`
- Agent: {agent.get('name', '')}

## 可用工具：evalctl
`evalctl` 已加入 PATH；它调用本地评测平台 API，并自动把运行、报告等事件写入当前会话时间线。

常用命令：
- `evalctl projects list` / `evalctl projects show [项目ID]`
- `evalctl datasets list` / `evalctl datasets show <数据集ID>`
- `evalctl results list --dataset <数据集ID>` / `evalctl results show <结果集ID>`
- `evalctl results create --dataset <数据集ID> --name <名称> --provider-type command --config '<JSON>'`
- `evalctl annotations list --project <项目ID>` / `evalctl annotations create ...` / `evalctl annotations run <作业ID>`
- `evalctl runs list --dataset <数据集ID>` / `evalctl runs show <运行ID>`
- 普通评测：`evalctl runs create --dataset <数据集ID> --result-set <结果集ID> --metrics '<JSON指标数组>' [--name <名称>] [--slice-fields a,b]`
- 宽表快照（structured / 允许缺少参考值的数据集必用）：`evalctl runs create --dataset <数据集ID> --result-set <结果集ID> --jobs <评判作业ID,...> [--name <名称>] [--slice-fields a,b]`；每个作业一列评分，列 id = 作业 id。旧 `--combination` 已移除。
- `evalctl runs import-human-scores <运行ID> <评分文件> --expected-revision <修订号>`（人工评分列回填）
- `evalctl compare <候选运行ID> --baseline <基线运行ID>`
- `evalctl reports create --run <运行ID> [--baseline <基线运行ID>] [--title <标题>]`
- 运行默认等待完成，`--no-wait` 立即返回；不确定参数时运行 `evalctl <子命令> --help`。

## 工作规则
1. 指标计算、分桶和对比都由平台完成，**不要自行估算或编造指标数字**，一律以 evalctl 返回结果为准。
2. 先查看当前项目配置；创建运行前确认数据集 ID、结果集 ID 与指标配置。
3. 创建运行后把运行 ID、关键指标和变化结论用简洁中文告诉用户；需要正式产物时生成报告。
4. 缺少数据集、结果来源或必要参数时，先向用户提问，不要猜测。
5. 仅操作当前工作区与平台允许的文件；执行命令要可解释。
"""
        (workspace / "AGENTS.md").write_text(agents_md, encoding="utf-8")
        return workspace

    # ------------------------------------------------------------------ process env

    def _build_process(
        self, row: SessionModel
    ) -> tuple[str, list[str], dict[str, str], Path]:
        snapshot = row.config_snapshot or {}
        agent = snapshot.get("agent") or {}
        workspace = Path(row.workspace_path)
        mapping = {"REPO_ROOT": str(config.REPO_ROOT)}
        command = resolve_placeholders(str(agent.get("command") or "").strip(), mapping)
        args = [resolve_placeholders(str(arg), mapping) for arg in (agent.get("args") or [])]
        env: dict[str, str] = {}
        for key in (
            "HOME",
            "USER",
            "LOGNAME",
            "LANG",
            "LC_ALL",
            "TERM",
            "TMPDIR",
            "SHELL",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "NO_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
            "no_proxy",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_CACHE_HOME",
            "SSL_CERT_FILE",
            "SSL_CERT_DIR",
            "NODE_EXTRA_CA_CERTS",
        ):
            value = os.getenv(key)
            if value:
                env[key] = value
        for key, value in os.environ.items():
            if key.startswith("QODER_") and key not in env:
                env[key] = value
        try:
            env.update(resolve_environment(agent.get("env") or {}))
        except ValueError as exc:
            raise RpcError(-32602, str(exc)) from exc
        env["PATH"] = os.pathsep.join([str(workspace / ".agent" / "bin"), env.get("PATH", os.getenv("PATH", ""))])
        command = expand_entry_path(command, env)
        command = find_executable(command, env) or command
        args = [expand_entry_path(arg, env) for arg in args]
        trust = snapshot.get("workspace_trust")
        if trust:
            if trust.get("provider") != "cursor" or trust.get("workspace_path") != str(workspace.resolve()) or trust.get("command") != command or not check_entry(command, args, env)["supports_workspace_trust"]:
                raise RpcError(-32602, "工作区信任授权与当前目录或 Cursor 入口不匹配，请重新确认")
            if "--trust" not in args:
                args = ["--trust", *args]
        env.update(
            {
                "EVAL_API_URL": config.PUBLIC_BASE_URL,
                "EVAL_SESSION_ID": row.id,
                "EVAL_PROJECT_ID": row.project_id,
                "EVAL_WORKSPACE": str(workspace),
            }
        )
        return command, args, env, workspace

    # ------------------------------------------------------------------ events / status

    async def _set_status(
        self,
        session_id: str,
        status: str,
        *,
        last_error: str | None = None,
        emit_status: bool = True,
    ) -> None:
        with SessionLocal() as db:
            row = db.get(SessionModel, session_id)
            if row is None:
                return
            row.status = status
            row.last_error = last_error
            row.updated_at = now_utc()
            db.commit()
            payload = {
                "status": row.status,
                "last_error": row.last_error,
                "acp_session_id": row.acp_session_id,
                "modes": row.modes,
                "current_mode_id": row.current_mode_id,
            }
        if emit_status:
            await emit(session_id, "session.status", payload)

    async def _start_failure(self, session_id: str, exc: Exception) -> None:
        message = str(exc) or exc.__class__.__name__
        await emit(session_id, "error", {"message": message})
        await self._set_status(session_id, "error", last_error=message)

    # ------------------------------------------------------------------ spawn / connect

    async def _spawn(self, session_id: str, row: SessionModel) -> AcpClient:
        command, args, env, workspace = self._build_process(row)
        if not command:
            raise RpcError(-32602, "Agent 配置缺少启动命令")
        client = AcpClient(
            command=command,
            args=args,
            env=env,
            cwd=str(workspace),
            workspace_root=str(workspace),
            on_update=lambda params: self._on_update(session_id, params),
            on_permission=lambda params: self._on_permission(session_id, params),
            on_exit=lambda code: self._on_exit(session_id, code),
            stderr_path=str(workspace / ".agent" / "agent.stderr.log"),
        )
        try:
            await client.start()
            await client.initialize(timeout=30.0)
            return client
        except Exception:
            await client.close()
            raise

    async def _connect_session(
        self, client: AcpClient, workspace: str, stored_acp_id: str | None = None
    ) -> tuple[dict[str, Any], str | None]:
        loading = bool(stored_acp_id and client.agent_capabilities.get("loadSession"))
        notice = None
        if stored_acp_id and not loading:
            notice = "当前 Agent 不支持恢复旧会话，已开启新的 Agent 上下文；历史记录仍完整保留。"
        authentication_attempted = False
        while True:
            try:
                if loading:
                    result = await client.load_session(stored_acp_id, workspace, timeout=90.0)
                    return {**result, "sessionId": stored_acp_id}, notice
                return await client.new_session(workspace, timeout=90.0), notice
            except RpcError as exc:
                if _requires_authentication(exc):
                    if authentication_attempted:
                        raise RpcError(exc.code, f"Agent 认证后仍要求登录，请检查本机登录状态后重试：{exc}") from exc
                    method = _pick_auth_method(client.auth_methods)
                    if method is None:
                        raise RpcError(exc.code, "Agent 要求认证，但未提供可用的认证方式") from exc
                    authentication_attempted = True
                    try:
                        await client.authenticate(str(method["id"]), timeout=120.0)
                    except Exception as auth_exc:
                        raise RpcError(exc.code, f"Agent 认证失败：{auth_exc}") from auth_exc
                    continue
                if not loading:
                    raise
            except Exception:
                if not loading:
                    raise
            loading = False
            notice = "无法恢复原 Agent 会话，已在当前工作区开启新的 Agent 上下文；历史记录仍完整保留。"

    async def start_new_session(self, session_id: str) -> bool:
        async with self._lock(session_id):
            with SessionLocal() as db:
                row = db.get(SessionModel, session_id)
                if row is None:
                    return False
                self.prepare_workspace(row)
                workspace = str(row.workspace_path)
                agent_name = (row.config_snapshot or {}).get("agent", {}).get("name", "")
            client: AcpClient | None = None
            try:
                client = await self._spawn(session_id, row)
                result, _ = await self._connect_session(client, workspace)
                acp_session_id = str(result["sessionId"])
                modes = result.get("modes") if isinstance(result.get("modes"), dict) else None
                current_mode = modes.get("currentModeId") if modes else None
                with SessionLocal() as db:
                    row = db.get(SessionModel, session_id)
                    assert row is not None
                    row.acp_session_id = acp_session_id
                    row.modes = modes
                    row.current_mode_id = current_mode
                    row.status = "idle"
                    row.last_error = None
                    row.updated_at = now_utc()
                    db.commit()
                    payload = {
                        "status": "idle",
                        "last_error": None,
                        "acp_session_id": acp_session_id,
                        "modes": modes,
                        "current_mode_id": current_mode,
                    }
                runtime = Runtime(
                    session_id=session_id,
                    client=client,
                    acp_session_id=acp_session_id,
                )
                self.runtimes[session_id] = runtime
                await emit(
                    session_id,
                    "system_notice",
                    {"text": f"已连接 {agent_name}（ACP 会话 {acp_session_id[:8]}…）", "level": "info"},
                )
                await emit(session_id, "session.status", payload)
                return True
            except Exception as exc:
                if client is not None:
                    tail = client.stderr_tail(8)
                    await client.close()
                    message = str(exc) or exc.__class__.__name__
                    if tail and not isinstance(exc, RpcError):
                        message = f"{message}\n{tail}"
                else:
                    message = str(exc) or exc.__class__.__name__
                await self._start_failure(session_id, RuntimeError(message))
                return False

    async def _ensure_runtime_locked(self, session_id: str) -> Runtime:
        runtime = self.runtimes.get(session_id)
        if runtime is not None and runtime.client.alive and not runtime.closed:
            return runtime
        if runtime is not None:
            self.runtimes.pop(session_id, None)
            try:
                await runtime.client.close()
            except Exception:
                pass
        with SessionLocal() as db:
            row = db.get(SessionModel, session_id)
            if row is None:
                raise RpcError(-32602, "会话不存在")
            self.prepare_workspace(row)
            workspace = str(row.workspace_path)
            stored_acp_id = row.acp_session_id
        client: AcpClient | None = None
        try:
            client = await self._spawn(session_id, row)
            result, notice = await self._connect_session(client, workspace, stored_acp_id)
            acp_session_id = str(result["sessionId"])
            modes = result.get("modes") if isinstance(result.get("modes"), dict) else None
            current_mode = modes.get("currentModeId") if modes else None
            with SessionLocal() as db:
                row = db.get(SessionModel, session_id)
                assert row is not None
                row.acp_session_id = acp_session_id
                if modes is not None:
                    row.modes = modes
                    row.current_mode_id = current_mode
                row.updated_at = now_utc()
                db.commit()
            runtime = Runtime(session_id=session_id, client=client, acp_session_id=acp_session_id)
            self.runtimes[session_id] = runtime
            if notice:
                await emit(session_id, "system_notice", {"text": notice, "level": "warning"})
            return runtime
        except Exception as exc:
            if client is not None:
                tail = client.stderr_tail(8)
                await client.close()
                message = str(exc) or exc.__class__.__name__
                if tail and not isinstance(exc, RpcError):
                    message = f"{message}\n{tail}"
            else:
                message = str(exc) or exc.__class__.__name__
            await self._start_failure(session_id, RuntimeError(message))
            raise RuntimeError(message)

    async def trust_workspace(self, session_id: str, workspace_path: str) -> bool:
        async with self._lock(session_id):
            existing = self.runtimes.get(session_id)
            with SessionLocal() as db:
                row = db.get(SessionModel, session_id)
                if row is None:
                    raise RpcError(-32602, "会话不存在")
                if row.status in ("starting", "running", "waiting_permission") or (existing is not None and existing.prompt_task is not None and not existing.prompt_task.done()):
                    raise SessionBusyError("当前会话正在执行或等待审批，不能更改工作区信任")
                actual_path = str(Path(row.workspace_path).resolve())
                if str(Path(workspace_path).resolve()) != actual_path:
                    raise ValueError("确认的工作区路径与当前会话不一致")
                snapshot = row.config_snapshot or {}
                agent = snapshot.get("agent") or {}
                health = check_entry(agent.get("command") or "", agent.get("args") or [], agent.get("env") or {})
                if not health["ok"] or not health["supports_workspace_trust"]:
                    raise ValueError("当前会话不支持 Cursor 工作区信任，或配置覆盖了工作目录")
                trust = snapshot.get("workspace_trust") or {}
                already_confirmed = trust.get("provider") == "cursor" and trust.get("workspace_path") == actual_path and trust.get("command") == health["resolved_command"]
                if row.status == "idle" and already_confirmed:
                    if existing is not None and existing.client.alive and not existing.closed:
                        return True
                elif row.status != "error" or "workspace trust required" not in (row.last_error or "").lower():
                    raise ValueError("当前会话没有等待处理的 Cursor 工作区信任错误")
                row.config_snapshot = {
                    **snapshot,
                    "workspace_trust": {
                        "provider": "cursor", "workspace_path": actual_path,
                        "command": health["resolved_command"], "confirmed_at": iso(now_utc()),
                    },
                }
                row.status = "starting"
                row.last_error = None
                row.updated_at = now_utc()
                db.commit()
            if existing is not None:
                self.runtimes.pop(session_id, None)
                await existing.client.close()
            await self._set_status(session_id, "starting")
            await emit(session_id, "system_notice", {"text": "已确认信任本会话工作区，正在重新连接 Cursor；不会自动重发消息。", "level": "info"})
            try:
                await self._ensure_runtime_locked(session_id)
            except (RuntimeError, RpcError):
                return False
            await self._set_status(session_id, "idle")
            await emit(session_id, "system_notice", {"text": "Cursor 已重新连接。请自行决定是否发送或重试消息。", "level": "info"})
            return True

    # ------------------------------------------------------------------ prompt lifecycle

    async def send_message(self, session_id: str, text: str) -> None:
        async with self._lock(session_id):
            existing = self.runtimes.get(session_id)
            if existing is not None and existing.prompt_task is not None and not existing.prompt_task.done():
                raise SessionBusyError("Agent 正在运行，请等待当前回合结束或先取消")
            runtime = await self._ensure_runtime_locked(session_id)
            if runtime.prompt_task is not None and not runtime.prompt_task.done():
                raise SessionBusyError("Agent 正在运行，请等待当前回合结束或先取消")
            await emit(session_id, "user_message", {"text": text})
            await self._set_status(session_id, "running")
            runtime.cancel_requested = False
            runtime.current_text_id = None
            runtime.current_thought_id = None
            runtime.prompt_task = asyncio.create_task(self._run_prompt(session_id, runtime, text))

    async def _run_prompt(self, session_id: str, runtime: Runtime, text: str) -> None:
        try:
            response = await runtime.client.prompt(runtime.acp_session_id, text)
            stop_reason = "end_turn"
            if isinstance(response, dict) and response.get("stopReason"):
                stop_reason = str(response["stopReason"])
            if runtime.cancel_requested:
                stop_reason = "cancelled"
            await emit(session_id, "turn.completed", {"stop_reason": stop_reason})
            await self._set_status(session_id, "idle", last_error=None)
        except asyncio.CancelledError:
            await emit(session_id, "turn.completed", {"stop_reason": "cancelled"})
            await self._set_status(session_id, "idle", last_error=None)
            raise
        except Exception as exc:
            if runtime.cancel_requested:
                await emit(session_id, "turn.completed", {"stop_reason": "cancelled"})
                await self._set_status(session_id, "idle", last_error=None)
            else:
                message = str(exc) or exc.__class__.__name__
                tail = runtime.client.stderr_tail(6)
                if tail and "进程已退出" in message:
                    message = f"{message}\n{tail}"
                await emit(session_id, "error", {"message": message})
                await self._set_status(session_id, "error", last_error=message)
        finally:
            runtime.prompt_task = None
            runtime.current_text_id = None
            runtime.current_thought_id = None
            runtime.cancel_requested = False
            for perm_id, future in list(runtime.pending_permissions.items()):
                if not future.done():
                    future.set_result(None)
            runtime.pending_permissions.clear()

    async def _cancel_pending_permissions(self, session_id: str, runtime: Runtime) -> None:
        for perm_id, future in list(runtime.pending_permissions.items()):
            if not future.done():
                future.set_result(None)
            with SessionLocal() as db:
                perm = db.get(PermissionRequest, perm_id)
                if perm is not None and perm.status == "pending":
                    perm.status = "expired"
                    perm.decision = "cancelled"
                    perm.resolved_at = now_utc()
                    db.commit()
            await emit(
                session_id,
                "permission_resolved",
                {"request_id": perm_id, "decision": "cancelled", "option_id": None, "auto": False},
            )

    async def cancel_session(self, session_id: str) -> None:
        runtime = self.runtimes.get(session_id)
        if runtime is None:
            return
        runtime.cancel_requested = True
        await self._cancel_pending_permissions(session_id, runtime)
        try:
            await runtime.client.cancel(runtime.acp_session_id)
        except Exception:
            pass
        task = runtime.prompt_task
        if task is not None and not task.done():
            asyncio.create_task(self._force_cancel_watchdog(session_id, runtime, task))

    async def _force_cancel_watchdog(self, session_id: str, runtime: Runtime, task: asyncio.Task[Any], delay: float = 6.0) -> None:
        await asyncio.sleep(delay)
        if task.done():
            return
        runtime.closed = True
        try:
            await runtime.client.close()
        except Exception:
            pass
        if self.runtimes.get(session_id) is runtime:
            self.runtimes.pop(session_id, None)
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass

    # ------------------------------------------------------------------ ACP callbacks

    async def _on_update(self, session_id: str, params: dict[str, Any]) -> None:
        runtime = self.runtimes.get(session_id)
        if runtime is None:
            return
        update = params.get("update")
        if not isinstance(update, dict):
            return
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            if not isinstance(content, dict) or content.get("type") != "text":
                return
            text = content.get("text")
            if not isinstance(text, str) or not text:
                return
            if not runtime.current_text_id:
                runtime.current_text_id = new_id("msg")
                runtime.current_thought_id = None
            await emit(
                session_id,
                "agent_message_delta",
                {"message_id": runtime.current_text_id, "text": text},
            )
            return
        if kind == "agent_thought_chunk":
            content = update.get("content") or {}
            if not isinstance(content, dict) or content.get("type") != "text":
                return
            text = content.get("text")
            if not isinstance(text, str) or not text:
                return
            if not runtime.current_thought_id:
                runtime.current_thought_id = new_id("thk")
                runtime.current_text_id = None
            await emit(
                session_id,
                "agent_thought_delta",
                {"message_id": runtime.current_thought_id, "text": text},
            )
            return
        if kind == "tool_call":
            runtime.current_text_id = None
            runtime.current_thought_id = None
            await emit(
                session_id,
                "tool_call",
                {
                    "tool_call_id": update.get("toolCallId") or new_id("tool"),
                    "title": update.get("title") or "工具调用",
                    "kind": update.get("kind"),
                    "status": update.get("status") or "in_progress",
                    "content": update.get("content"),
                    "raw_input": update.get("rawInput"),
                    "raw_output": update.get("rawOutput"),
                    "locations": update.get("locations"),
                },
            )
            return
        if kind == "tool_call_update":
            payload: dict[str, Any] = {"tool_call_id": update.get("toolCallId")}
            for src, dst in (
                ("status", "status"),
                ("title", "title"),
                ("kind", "kind"),
                ("content", "content"),
                ("rawInput", "raw_input"),
                ("rawOutput", "raw_output"),
                ("locations", "locations"),
            ):
                if src in update:
                    payload[dst] = update.get(src)
            await emit(session_id, "tool_call_update", payload)
            return
        if kind == "plan":
            await emit(session_id, "plan", {"entries": update.get("entries") or []})
            return
        if kind == "current_mode_update":
            mode_id = update.get("currentModeId") or update.get("modeId")
            if mode_id:
                with SessionLocal() as db:
                    row = db.get(SessionModel, session_id)
                    if row is not None:
                        row.current_mode_id = str(mode_id)
                        row.updated_at = now_utc()
                        db.commit()
                await emit(session_id, "session.mode", {"mode_id": str(mode_id)})
            return

    async def _on_permission(self, session_id: str, params: dict[str, Any]) -> str | None:
        runtime = self.runtimes.get(session_id)
        if runtime is None:
            return None
        options = [o for o in (params.get("options") or []) if isinstance(o, dict)]
        tool_call = params.get("toolCall") or {}
        if runtime.auto_allow:
            option_id = _pick_permission_option(options, "allow_always") or _pick_permission_option(options, "allow_once")
            if option_id:
                return option_id
        perm_id = new_id("perm")
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str | None] = loop.create_future()
        runtime.pending_permissions[perm_id] = future
        with SessionLocal() as db:
            db.add(
                PermissionRequest(
                    id=perm_id,
                    session_id=session_id,
                    acp_request_id=str(params.get("_requestId", "")),
                    tool_call=tool_call if isinstance(tool_call, dict) else {"raw": tool_call},
                    options=options,
                    status="pending",
                )
            )
            db.commit()
        await emit(
            session_id,
            "permission_request",
            {"request_id": perm_id, "tool_call": tool_call, "options": options},
        )
        await self._set_status(session_id, "waiting_permission")
        try:
            option_id = await asyncio.wait_for(asyncio.shield(future), timeout=900.0)
        except asyncio.TimeoutError:
            option_id = None
            with SessionLocal() as db:
                perm = db.get(PermissionRequest, perm_id)
                if perm is not None and perm.status == "pending":
                    perm.status = "expired"
                    perm.decision = "expired"
                    perm.resolved_at = now_utc()
                    db.commit()
            await emit(
                session_id,
                "permission_resolved",
                {"request_id": perm_id, "decision": "expired", "option_id": None, "auto": False},
            )
        except asyncio.CancelledError:
            option_id = None
            raise
        finally:
            runtime.pending_permissions.pop(perm_id, None)
        return option_id

    async def resolve_permission(self, session_id: str, permission_id: str, decision: str) -> dict[str, Any]:
        with SessionLocal() as db:
            perm = db.get(PermissionRequest, permission_id)
            if perm is None or perm.session_id != session_id:
                raise KeyError("审批请求不存在")
            if perm.status != "pending":
                raise ValueError("该审批请求已处理")
            options = list(perm.options or [])
            runtime = self.runtimes.get(session_id)
            future = runtime.pending_permissions.get(permission_id) if runtime is not None else None
            if runtime is None or future is None:
                raise ValueError("会话未在运行，审批请求已失效")
            option_id = _pick_permission_option(options, decision)
            perm.status = "resolved"
            perm.decision = decision
            perm.option_id = option_id
            perm.resolved_at = now_utc()
            db.commit()
        if decision == "allow_always":
            runtime.auto_allow = True
        if not future.done():
            future.set_result(option_id)
        await emit(
            session_id,
            "permission_resolved",
            {"request_id": permission_id, "decision": decision, "option_id": option_id, "auto": False},
        )
        with SessionLocal() as db:
            row = db.get(SessionModel, session_id)
            active = bool(
                runtime.prompt_task is not None and not runtime.prompt_task.done()
            )
        await self._set_status(session_id, "running" if active else "idle")
        return {"request_id": permission_id, "decision": decision, "option_id": option_id}

    async def set_mode(self, session_id: str, mode_id: str) -> None:
        async with self._lock(session_id):
            runtime = await self._ensure_runtime_locked(session_id)
            await runtime.client.set_mode(runtime.acp_session_id, mode_id, timeout=15.0)
            with SessionLocal() as db:
                row = db.get(SessionModel, session_id)
                if row is not None:
                    row.current_mode_id = mode_id
                    row.updated_at = now_utc()
                    db.commit()
            await emit(session_id, "session.mode", {"mode_id": mode_id})
            await self._set_status(session_id, "idle" if runtime.prompt_task is None else "running", emit_status=False)

    async def _on_exit(self, session_id: str, code: int | None) -> None:
        runtime = self.runtimes.get(session_id)
        if runtime is None:
            return
        runtime.exit_code = code
        for future in list(runtime.pending_permissions.values()):
            if not future.done():
                future.set_result(None)
        active = runtime.prompt_task is not None and not runtime.prompt_task.done()
        if active or runtime.closed:
            return
        if self.runtimes.get(session_id) is runtime:
            self.runtimes.pop(session_id, None)
        if runtime.cancel_requested:
            return
        tail = runtime.client.stderr_tail(6)
        message = f"Agent 进程意外退出（退出码 {code}）"
        if tail:
            message = f"{message}\n{tail}"
        await emit(session_id, "error", {"message": message})
        await self._set_status(session_id, "error", last_error=message)

    async def close_session(self, session_id: str) -> None:
        async with self._lock(session_id):
            runtime = self.runtimes.pop(session_id, None)
            if runtime is not None:
                runtime.closed = True
                for future in runtime.pending_permissions.values():
                    if not future.done():
                        future.set_result(None)
                await runtime.client.close()
        self._locks.pop(session_id, None)

    async def close_all(self) -> None:
        for session_id, runtime in list(self.runtimes.items()):
            runtime.closed = True
            runtime.cancel_requested = True
            for future in list(runtime.pending_permissions.values()):
                if not future.done():
                    future.set_result(None)
            try:
                await runtime.client.close()
            except Exception:
                pass
            task = runtime.prompt_task
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self.runtimes.clear()

    async def is_busy(self, session_id: str) -> bool:
        runtime = self.runtimes.get(session_id)
        return bool(runtime and runtime.prompt_task is not None and not runtime.prompt_task.done())


manager = SessionManager()


async def check_agent_health(profile: AgentProfile) -> dict[str, Any]:
    return check_entry(profile.command, profile.args or [], profile.env or {})
