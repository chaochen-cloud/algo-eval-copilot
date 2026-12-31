from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import config
from ..utils import resolve_placeholders
from .discovery import find_executable

_CURSOR_MODEL_LINE = re.compile(r"^(\S+)\s+-\s+")


@dataclass(frozen=True)
class AgentAdapter:
    """Per-agent differences for the evaluation judge. Adding a new agent is a
    new instance plus one branch in ``adapter_for``."""

    id: str
    label: str
    login_hint: str
    env_prefixes: tuple[str, ...] = ()
    strip_value_flags: frozenset[str] = frozenset()
    strip_flags: frozenset[str] = frozenset()
    hardening_args: tuple[str, ...] = ()
    auto_trust: bool = False
    list_models_args: tuple[str, ...] | None = None
    preferred_session_modes: tuple[str, ...] = ()
    model_flag_position: str = "append"
    supports_reasoning_effort: bool = False

    def apply_model(self, args: list[str], model: str | None, model_args: dict[str, Any] | None) -> list[str]:
        args = list(args)
        if not model:
            return args
        extra = ["--model", model]
        if self.supports_reasoning_effort:
            effort = (model_args or {}).get("reasoning_effort")
            if effort:
                extra += ["--reasoning-effort", str(effort)]
        return extra + args if self.model_flag_position == "prepend" else args + extra

    def harden_args(self, args: list[str]) -> list[str]:
        out: list[str] = []
        index = 0
        while index < len(args):
            arg = args[index]
            name = arg.split("=", 1)[0]
            index += 1
            if name in self.strip_flags:
                continue
            if name in self.strip_value_flags:
                if "=" not in arg:
                    if name == "--tools":
                        while index < len(args) and not args[index].startswith("-"):
                            index += 1
                    else:
                        index += 1
                continue
            out.append(arg)
        out += list(self.hardening_args)
        if self.auto_trust and "--trust" not in out and not any(
            a == "--workspace" or a.startswith("--workspace=") for a in out
        ):
            out = ["--trust", *out]
        return out

    def parse_models(self, stdout: str) -> list[str]:
        lines = [line.strip() for line in stdout.splitlines()]
        if self.id == "cursor":
            return [m.group(1) for line in lines if (m := _CURSOR_MODEL_LINE.match(line))]
        if self.id == "qoder":
            return [line for line in lines if line and line.upper() != "MODEL" and not line.startswith("-")]
        return []

    def pick_mode(self, available_modes: list[dict[str, Any]]) -> str | None:
        ids = {mode.get("id") for mode in available_modes}
        return next((mode for mode in self.preferred_session_modes if mode in ids), None)


QODER_ADAPTER = AgentAdapter(
    id="qoder",
    label="Qoder",
    login_hint="qoder login",
    env_prefixes=("QODER_",),
    strip_value_flags=frozenset({"--tools", "--permission-mode", "--mcp-config", "--allowed-tools", "--allowed-mcp-server-names"}),
    strip_flags=frozenset({"--strict-mcp-config", "--dangerously-skip-permissions", "--yolo", "--allow-plugin-mcp"}),
    hardening_args=("--tools", "", "--permission-mode", "dont_ask", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}'),
    list_models_args=("--list-models",),
    preferred_session_modes=("dontAsk",),
    model_flag_position="append",
    supports_reasoning_effort=True,
)

CURSOR_ADAPTER = AgentAdapter(
    id="cursor",
    label="Cursor",
    login_hint="cursor-agent login",
    env_prefixes=("CURSOR_",),
    strip_value_flags=frozenset({"--sandbox"}),
    strip_flags=frozenset({"--force", "-f", "--yolo", "--approve-mcps"}),
    auto_trust=True,
    list_models_args=("--list-models",),
    preferred_session_modes=("ask",),
    model_flag_position="prepend",
)

GENERIC_ADAPTER = AgentAdapter(
    id="generic",
    label="Agent",
    login_hint="完成该 Agent 的登录",
)


def adapter_for(profile: dict[str, Any]) -> AgentAdapter:
    if profile.get("kind") == "qoder":
        return QODER_ADAPTER
    command = resolve_placeholders(str(profile.get("command") or ""), {"REPO_ROOT": str(config.REPO_ROOT)})
    resolved = find_executable(command, profile.get("env") or {}) or command
    if Path(resolved).name == "cursor-agent":
        return CURSOR_ADAPTER
    return GENERIC_ADAPTER