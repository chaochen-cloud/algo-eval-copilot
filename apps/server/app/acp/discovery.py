from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from .. import config
from ..models import AgentProfile
from ..serializers import agent_dict
from ..utils import expand_env, resolve_placeholders

CANDIDATES = (
    ("qoder", "Qoder CLI", ("qoder", "qodercli"), ("--acp",), "qoder"),
    ("gemini", "Gemini CLI", ("gemini",), ("--acp",), "acp"),
    ("opencode", "OpenCode", ("opencode",), ("acp",), "acp"),
    ("cursor", "Cursor", ("cursor-agent",), ("acp",), "acp"),
    ("claude-acp", "Claude ACP 适配器", ("claude-agent-acp",), (), "acp"),
    ("codex-acp", "Codex ACP 适配器", ("codex-acp",), (), "acp"),
)


def resolve_environment(values: dict[str, str]) -> dict[str, str]:
    missing = sorted({name for value in values.values() for name in re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", str(value)) if name not in os.environ})
    if missing:
        raise ValueError("Agent 环境引用缺失：" + ", ".join(missing))
    return {str(key): expand_env(str(value)) for key, value in values.items()}


def expand_entry_path(value: str, env: dict[str, str]) -> str:
    value = resolve_placeholders(value, {"REPO_ROOT": str(config.REPO_ROOT)})
    if value == "~" or value.startswith("~/"):
        home = env.get("HOME", os.getenv("HOME", str(Path.home())))
        value = str(Path(home) / value[2:]) if value != "~" else home
    return value


def find_executable(command: str, env: dict[str, str]) -> str | None:
    command = expand_entry_path(command.strip(), env)
    home = Path(env.get("HOME", os.getenv("HOME", str(Path.home()))))
    paths = [env.get("PATH", os.getenv("PATH", "")), str(home / ".local" / "bin"), str(home / "bin")]
    found = shutil.which(command, path=os.pathsep.join(paths))
    if found is None:
        return None
    path = Path(found).resolve()
    return str(path) if path.is_file() and os.access(path, os.X_OK) else None


def canonical_command(command: str, env: dict[str, str]) -> str:
    """去重用的命令归一化键。cursor-agent 按版本目录安装，绝对路径随更新变化，
    归一化为可执行名，避免同一 Agent 因版本更新被重复保存。其余命令保持原样。"""
    resolved = find_executable(command, env) or command
    if Path(resolved).name == "cursor-agent":
        return "cursor-agent"
    return command


def check_entry(command: str, args: list[str], env: dict[str, str]) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "level": "error", "version": None, "acp_verified": False, "supports_workspace_trust": False, "command": command, "resolved_command": None}
    if not command.strip():
        return {**result, "message": "未配置启动命令"}
    try:
        path_env = resolve_environment({key: value for key, value in env.items() if key in ("HOME", "PATH")})
        resolved = find_executable(command, path_env)
        result["resolved_command"] = resolved
        if resolved is None:
            return {**result, "message": f"找不到可执行文件: {command}"}
        result["supports_workspace_trust"] = Path(resolved).name == "cursor-agent" and not any(arg == "--workspace" or arg.startswith("--workspace=") for arg in args)
        for arg in args:
            path = Path(expand_entry_path(str(arg), path_env))
            if path.is_absolute() and path.suffix in (".mjs", ".js", ".py", ".sh") and (not path.is_file() or not os.access(path, os.R_OK)):
                return {**result, "message": f"找不到可读取的脚本文件: {path}"}
    except (OSError, RuntimeError, ValueError) as exc:
        return {**result, "message": f"入口检查失败：{exc}"}
    return {**result, "ok": True, "level": "ok", "message": "已找到启动入口；未执行程序，ACP 兼容性和登录状态尚未验证"}


def discover_agents(profiles: list[AgentProfile]) -> dict[str, Any]:
    saved = [{"agent": agent_dict(profile), "health": check_entry(profile.command, profile.args or [], profile.env or {})} for profile in profiles]
    existing = {item["health"]["resolved_command"]: item["agent"]["id"] for item in saved if item["health"]["resolved_command"]}
    candidates = []
    seen = set()
    for candidate_id, name, commands, args, kind in CANDIDATES:
        health = check_entry(commands[0], list(args), {})
        for command in commands:
            health = check_entry(command, list(args), {})
            if health["ok"]:
                break
        resolved = health["resolved_command"]
        if resolved and resolved in seen:
            continue
        if resolved:
            seen.add(resolved)
        candidates.append({
            "id": candidate_id, "name": name, "description": "内置 ACP 启动方式；旧版参数可能不同，连接时验证协议。",
            "kind": kind, "command": resolved or commands[0], "args": list(args), "env": {},
            "profile_id": existing.get(resolved), "health": health,
        })
    return {"profiles": saved, "candidates": candidates, "message": "只检查后端所在机器的 PATH、用户 bin 目录和配置路径；不启动进程、不登录、不调用模型。"}
