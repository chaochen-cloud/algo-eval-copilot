from __future__ import annotations

import asyncio
import json
import os
import signal
from pathlib import Path
from typing import Any, Awaitable, Callable

# JSON-RPC / ACP error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
PROCESS_EXITED = -32000


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


UpdateHandler = Callable[[dict[str, Any]], Awaitable[None]]
PermissionHandler = Callable[[dict[str, Any]], Awaitable[str | None]]
ExitHandler = Callable[[int | None], Awaitable[None]]


class AcpClient:
    """Minimal ACP (Agent Client Protocol) client over newline-delimited JSON-RPC on stdio."""

    def __init__(
        self,
        *,
        command: str,
        args: list[str],
        env: dict[str, str],
        cwd: str,
        workspace_root: str,
        on_update: UpdateHandler,
        on_permission: PermissionHandler,
        on_exit: ExitHandler | None = None,
        stderr_path: str | None = None,
        client_name: str = "algo-eval-copilot",
        client_version: str = "0.1.0",
        client_capabilities: dict[str, Any] | None = None,
    ) -> None:
        self.command = command
        self.args = list(args)
        self.env = dict(env)
        self.cwd = cwd
        self.workspace_root = Path(workspace_root).resolve()
        self.on_update = on_update
        self.on_permission = on_permission
        self.on_exit = on_exit
        self.stderr_path = Path(stderr_path) if stderr_path else None
        self.client_name = client_name
        self.client_version = client_version
        self.client_capabilities = client_capabilities if client_capabilities is not None else {
            "fs": {"readTextFile": True, "writeTextFile": True}, "terminal": True,
        }

        self.proc: asyncio.subprocess.Process | None = None
        self.alive = False
        self._next_id = 0
        self._pending: dict[Any, asyncio.Future[Any]] = {}
        self._write_lock = asyncio.Lock()
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._background: set[asyncio.Task[Any]] = set()
        self._terminals: dict[str, dict[str, Any]] = {}
        self._stderr_file = None
        self._stderr_tail: list[str] = []
        self._closing = False
        self._exit_notified = False
        self.agent_info: dict[str, Any] = {}
        self.agent_capabilities: dict[str, Any] = {}
        self.auth_methods: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        if self.stderr_path:
            self.stderr_path.parent.mkdir(parents=True, exist_ok=True)
            self._stderr_file = self.stderr_path.open("a", encoding="utf-8")
        try:
            self.proc = await asyncio.create_subprocess_exec(
                self.command,
                *self.args,
                cwd=self.cwd,
                env=self.env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=8 * 1024 * 1024,
            )
        except OSError as exc:
            self._stderr_file and self._stderr_file.close()
            raise RpcError(PROCESS_EXITED, f"无法启动 Agent 进程 {self.command}: {exc}")
        self.alive = True
        self._reader_task = asyncio.create_task(self._reader_loop())
        self._stderr_task = asyncio.create_task(self._stderr_loop())

    async def close(self) -> None:
        self._closing = True
        for terminal in list(self._terminals.values()):
            proc: asyncio.subprocess.Process = terminal["proc"]
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
        self._terminals.clear()
        proc = self.proc
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except (asyncio.TimeoutError, ProcessLookupError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                try:
                    await proc.wait()
                except Exception:
                    pass
        for task in (self._reader_task, self._stderr_task):
            if task is not None and not task.done():
                task.cancel()
        for task in list(self._background):
            if not task.done():
                task.cancel()
        self._fail_pending(RpcError(PROCESS_EXITED, "会话已关闭"))
        self.alive = False
        if self._stderr_file:
            try:
                self._stderr_file.close()
            except OSError:
                pass
            self._stderr_file = None

    def stderr_tail(self, lines: int = 20) -> str:
        return "\n".join(self._stderr_tail[-lines:])

    # ------------------------------------------------------------------ transport

    async def _write(self, message: dict[str, Any]) -> None:
        proc = self.proc
        if proc is None or proc.stdin is None or proc.returncode is not None:
            raise RpcError(PROCESS_EXITED, "Agent 进程未运行")
        raw = (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        async with self._write_lock:
            try:
                proc.stdin.write(raw)
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as exc:
                raise RpcError(PROCESS_EXITED, f"写入 Agent 失败: {exc}")

    async def request(self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = 30.0) -> Any:
        self._next_id += 1
        request_id = self._next_id
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        self._pending[request_id] = future
        try:
            await self._write(
                {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}
            )
            if timeout is None:
                return await future
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            raise RpcError(PROCESS_EXITED, f"Agent 响应超时: {method}")
        finally:
            self._pending.pop(request_id, None)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._write({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def _respond(self, request_id: Any, result: Any = None, error: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id}
        if error is not None:
            payload["error"] = error
        else:
            payload["result"] = result if result is not None else {}
        try:
            await self._write(payload)
        except RpcError:
            pass

    def _fail_pending(self, error: RpcError) -> None:
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(error)
        self._pending.clear()

    def _on_process_end(self) -> None:
        if self.alive:
            self.alive = False
        self._fail_pending(RpcError(PROCESS_EXITED, "Agent 进程已退出"))
        if self._exit_notified or self._closing:
            return
        self._exit_notified = True
        if self.on_exit is not None:
            task = asyncio.create_task(self._run_exit_handler())
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    async def _run_exit_handler(self) -> None:
        if self.on_exit is None:
            return
        code = self.proc.returncode if self.proc else None
        try:
            await self.on_exit(code)
        except Exception:
            pass

    async def _reader_loop(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stdout is not None
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    message = json.loads(text)
                except ValueError:
                    self._note_stderr(f"[acp] non-json stdout: {text[:300]}")
                    continue
                if not isinstance(message, dict):
                    continue
                if "method" in message:
                    if "id" in message:
                        task = asyncio.create_task(self._handle_incoming_request(message))
                        self._background.add(task)
                        task.add_done_callback(self._background.discard)
                    else:
                        await self._handle_notification(message)
                elif "id" in message:
                    future = self._pending.pop(message["id"], None)
                    if future is None or future.done():
                        continue
                    if "error" in message and message["error"] is not None:
                        err = message["error"]
                        code = int(err.get("code", INTERNAL_ERROR)) if isinstance(err, dict) else INTERNAL_ERROR
                        msg = str(err.get("message", "Agent 返回错误")) if isinstance(err, dict) else str(err)
                        data = err.get("data") if isinstance(err, dict) else None
                        future.set_exception(RpcError(code, msg, data))
                    else:
                        future.set_result(message.get("result"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._note_stderr(f"[acp] reader error: {exc}")
        finally:
            await proc.wait()
            self._on_process_end()

    async def _stderr_loop(self) -> None:
        proc = self.proc
        assert proc is not None and proc.stderr is not None
        try:
            while True:
                raw = await proc.stderr.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip()
                self._note_stderr(line)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    def _note_stderr(self, line: str) -> None:
        self._stderr_tail.append(line)
        if len(self._stderr_tail) > 200:
            self._stderr_tail = self._stderr_tail[-200:]
        if self._stderr_file is not None:
            try:
                self._stderr_file.write(line + "\n")
                self._stderr_file.flush()
            except OSError:
                pass

    async def _handle_notification(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        params = message.get("params") or {}
        if method == "session/update":
            try:
                await self.on_update(params)
            except Exception as exc:
                self._note_stderr(f"[acp] update handler error: {exc}")

    async def _handle_incoming_request(self, message: dict[str, Any]) -> None:
        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}
        try:
            fs_capabilities = self.client_capabilities.get("fs") or {}
            if method == "fs/read_text_file" and not fs_capabilities.get("readTextFile"):
                raise RpcError(METHOD_NOT_FOUND, "当前客户端不允许读取文件")
            if method == "fs/write_text_file" and not fs_capabilities.get("writeTextFile"):
                raise RpcError(METHOD_NOT_FOUND, "当前客户端不允许写入文件")
            if str(method).startswith("terminal/") and not self.client_capabilities.get("terminal"):
                raise RpcError(METHOD_NOT_FOUND, "当前客户端不允许终端操作")
            if method == "session/request_permission":
                option_id = await self.on_permission({**params, "_requestId": request_id})
                if option_id is None:
                    result: Any = {"outcome": {"outcome": "cancelled"}}
                else:
                    result = {"outcome": {"outcome": "selected", "optionId": option_id}}
                await self._respond(request_id, result=result)
                return
            if method == "fs/read_text_file":
                await self._respond(request_id, result=await self._fs_read(params))
                return
            if method == "fs/write_text_file":
                await self._respond(request_id, result=await self._fs_write(params))
                return
            if method == "terminal/create":
                await self._respond(request_id, result=await self._terminal_create(params))
                return
            if method == "terminal/output":
                await self._respond(request_id, result=self._terminal_output(params))
                return
            if method == "terminal/wait_for_exit":
                await self._respond(request_id, result=await self._terminal_wait(params))
                return
            if method == "terminal/kill":
                await self._respond(request_id, result=await self._terminal_kill(params))
                return
            if method == "terminal/release":
                await self._respond(request_id, result=await self._terminal_release(params))
                return
            raise RpcError(METHOD_NOT_FOUND, f"Method not found: {method}")
        except RpcError as exc:
            await self._respond(
                request_id, error={"code": exc.code, "message": exc.message, "data": exc.data}
            )
        except Exception as exc:
            await self._respond(
                request_id, error={"code": INTERNAL_ERROR, "message": str(exc) or exc.__class__.__name__}
            )

    # ------------------------------------------------------------------ ACP methods

    async def initialize(self, *, timeout: float = 30.0) -> dict[str, Any]:
        result = await self.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": self.client_capabilities,
                "clientInfo": {"name": self.client_name, "version": self.client_version},
            },
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise RpcError(INTERNAL_ERROR, "initialize 返回格式无效")
        self.agent_info = result.get("agentInfo") or {}
        self.agent_capabilities = result.get("agentCapabilities") or {}
        self.auth_methods = result.get("authMethods") or []
        return result

    async def authenticate(self, method_id: str, *, timeout: float = 90.0) -> Any:
        return await self.request("authenticate", {"methodId": method_id}, timeout=timeout)

    async def new_session(self, cwd: str, *, timeout: float = 90.0) -> dict[str, Any]:
        result = await self.request(
            "session/new", {"cwd": cwd, "mcpServers": []}, timeout=timeout
        )
        if not isinstance(result, dict) or not result.get("sessionId"):
            raise RpcError(INTERNAL_ERROR, "session/new 未返回 sessionId")
        return result

    async def load_session(self, session_id: str, cwd: str, *, timeout: float = 90.0) -> dict[str, Any]:
        result = await self.request(
            "session/load",
            {"sessionId": session_id, "cwd": cwd, "mcpServers": []},
            timeout=timeout,
        )
        return result if isinstance(result, dict) else {}

    async def prompt(self, session_id: str, text: str) -> Any:
        return await self.request(
            "session/prompt",
            {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": text}],
            },
            timeout=None,
        )

    async def cancel(self, session_id: str) -> None:
        await self.notify("session/cancel", {"sessionId": session_id})

    async def set_mode(self, session_id: str, mode_id: str, *, timeout: float = 15.0) -> Any:
        return await self.request(
            "session/set_mode", {"sessionId": session_id, "modeId": mode_id}, timeout=timeout
        )

    # ------------------------------------------------------------------ fs methods

    def _safe_path(self, raw_path: Any) -> Path:
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise RpcError(INVALID_PARAMS, "path 不能为空")
        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = self.workspace_root / candidate
        resolved = candidate.resolve()
        try:
            resolved.relative_to(self.workspace_root)
        except ValueError:
            raise RpcError(INVALID_PARAMS, f"路径超出会话工作区范围: {raw_path}")
        return resolved

    async def _fs_read(self, params: dict[str, Any]) -> dict[str, Any]:
        path = self._safe_path(params.get("path"))
        if not path.is_file():
            raise RpcError(INVALID_PARAMS, f"文件不存在: {path}")
        content = path.read_text(encoding="utf-8", errors="replace")
        line = params.get("line")
        limit = params.get("limit")
        if line is not None:
            lines = content.splitlines(keepends=True)
            start = max(int(line) - 1, 0)
            end = start + int(limit) if limit is not None else None
            content = "".join(lines[start:end])
        elif limit is not None:
            content = "".join(content.splitlines(keepends=True)[: int(limit)])
        return {"content": content}

    async def _fs_write(self, params: dict[str, Any]) -> dict[str, Any]:
        path = self._safe_path(params.get("path"))
        content = params.get("content")
        if not isinstance(content, str):
            raise RpcError(INVALID_PARAMS, "content 必须是字符串")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {}

    # ------------------------------------------------------------------ terminal methods

    async def _terminal_create(self, params: dict[str, Any]) -> dict[str, Any]:
        command = params.get("command")
        if not isinstance(command, str) or not command.strip():
            raise RpcError(INVALID_PARAMS, "command 不能为空")
        args = params.get("args") or []
        if not isinstance(args, list):
            raise RpcError(INVALID_PARAMS, "args 必须是数组")
        cwd_raw = params.get("cwd") or str(self.workspace_root)
        cwd = self._safe_path(cwd_raw)
        if not cwd.is_dir():
            raise RpcError(INVALID_PARAMS, f"工作目录不存在: {cwd}")
        env = dict(self.env)
        raw_env = params.get("env")
        if isinstance(raw_env, list):
            for item in raw_env:
                if isinstance(item, dict) and item.get("name"):
                    env[str(item["name"])] = str(item.get("value", ""))
        elif isinstance(raw_env, dict):
            env.update({str(k): str(v) for k, v in raw_env.items()})
        output_limit = int(params.get("outputByteLimit") or 1_000_000)
        try:
            proc = await asyncio.create_subprocess_exec(
                command,
                *[str(a) for a in args],
                cwd=str(cwd),
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            raise RpcError(INVALID_PARAMS, f"无法启动终端命令: {exc}")
        terminal_id = f"term_{os.urandom(5).hex()}"
        done = asyncio.Event()
        state: dict[str, Any] = {
            "proc": proc,
            "output": bytearray(),
            "truncated": False,
            "limit": output_limit,
            "done": done,
            "exit_status": None,
        }
        self._terminals[terminal_id] = state

        async def pump() -> None:
            assert proc.stdout is not None
            try:
                while True:
                    chunk = await proc.stdout.read(8192)
                    if not chunk:
                        break
                    buf: bytearray = state["output"]
                    if len(buf) < output_limit:
                        remaining = output_limit - len(buf)
                        buf.extend(chunk[:remaining])
                        if len(chunk) > remaining:
                            state["truncated"] = True
                    else:
                        state["truncated"] = True
            except Exception:
                pass
            return_code = await proc.wait()
            if return_code is None or return_code >= 0:
                state["exit_status"] = {"exitCode": return_code, "signal": None}
            else:
                try:
                    sig_name = signal.Signals(-return_code).name
                except ValueError:
                    sig_name = str(-return_code)
                state["exit_status"] = {"exitCode": None, "signal": sig_name}
            done.set()

        task = asyncio.create_task(pump())
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        state["task"] = task
        return {"terminalId": terminal_id}

    def _get_terminal(self, params: dict[str, Any]) -> dict[str, Any]:
        terminal_id = params.get("terminalId")
        state = self._terminals.get(str(terminal_id))
        if state is None:
            raise RpcError(INVALID_PARAMS, f"未知终端: {terminal_id}")
        return state

    def _terminal_output(self, params: dict[str, Any]) -> dict[str, Any]:
        state = self._get_terminal(params)
        result: dict[str, Any] = {
            "output": bytes(state["output"]).decode("utf-8", errors="replace"),
            "truncated": bool(state["truncated"]),
        }
        if state["exit_status"] is not None:
            result["exitStatus"] = state["exit_status"]
        return result

    async def _terminal_wait(self, params: dict[str, Any]) -> dict[str, Any]:
        state = self._get_terminal(params)
        await state["done"].wait()
        return state["exit_status"] or {"exitCode": None, "signal": None}

    async def _terminal_kill(self, params: dict[str, Any]) -> dict[str, Any]:
        state = self._get_terminal(params)
        proc: asyncio.subprocess.Process = state["proc"]
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
        return {}

    async def _terminal_release(self, params: dict[str, Any]) -> dict[str, Any]:
        terminal_id = str(params.get("terminalId"))
        state = self._terminals.pop(terminal_id, None)
        if state is None:
            return {}
        proc: asyncio.subprocess.Process = state["proc"]
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(state["done"].wait(), timeout=2.0)
        except asyncio.TimeoutError:
            pass
        return {}
