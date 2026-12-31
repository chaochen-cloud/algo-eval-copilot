from __future__ import annotations

from app.acp.adapters import (
    CURSOR_ADAPTER,
    GENERIC_ADAPTER,
    QODER_ADAPTER,
    adapter_for,
)


def test_adapter_for_resolution():
    assert adapter_for({"kind": "qoder", "command": "qoder"}) is QODER_ADAPTER
    assert adapter_for({"kind": "acp", "command": "cursor-agent"}) is CURSOR_ADAPTER
    assert adapter_for({"kind": "acp", "command": "/opt/tools/cursor-agent"}) is CURSOR_ADAPTER
    assert adapter_for({"kind": "acp", "command": "some-unknown-agent-xyz"}) is GENERIC_ADAPTER


def test_qoder_harden_args_reproduces_controlled_flags():
    args = [
        "--acp", "--model", "auto",
        "--tools", "Bash", "Read",
        "--permission-mode=yolo",
        "--mcp-config", "old-config",
        "--dangerously-skip-permissions", "--allow-plugin-mcp",
    ]
    out = QODER_ADAPTER.harden_args(args)
    assert out == [
        "--acp", "--model", "auto",
        "--tools", "", "--permission-mode", "dont_ask",
        "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
    ]


def test_qoder_apply_model_appends():
    assert QODER_ADAPTER.apply_model(["--acp"], "Auto", {"reasoning_effort": "high"}) == [
        "--acp", "--model", "Auto", "--reasoning-effort", "high",
    ]
    assert QODER_ADAPTER.apply_model(["--acp"], None, None) == ["--acp"]


def test_cursor_apply_model_prepends_before_acp():
    assert CURSOR_ADAPTER.apply_model(["acp"], "auto", None) == ["--model", "auto", "acp"]


def test_cursor_harden_args_injects_trust():
    assert CURSOR_ADAPTER.harden_args(["--model", "auto", "acp"]) == ["--trust", "--model", "auto", "acp"]
    # 已有 --trust 不重复；有 --workspace 不自动信任
    assert CURSOR_ADAPTER.harden_args(["--trust", "acp"]) == ["--trust", "acp"]
    assert CURSOR_ADAPTER.harden_args(["--workspace", "/x", "acp"]) == ["--workspace", "/x", "acp"]


def test_cursor_harden_args_strips_force_flags():
    assert CURSOR_ADAPTER.harden_args(["--force", "--yolo", "--sandbox", "enabled", "acp"]) == ["--trust", "acp"]


def test_parse_models_qoder_format():
    stdout = "MODEL\nAuto\n旗舰（Ultra）\n高级（Pro）\n"
    assert QODER_ADAPTER.parse_models(stdout) == ["Auto", "旗舰（Ultra）", "高级（Pro）"]


def test_parse_models_cursor_format():
    stdout = (
        "Available models\n\n"
        "auto - Auto (default)\n"
        "composer-2.5 - Composer 2.5\n"
        "cursor-grok-4.6-high - Grok 4.6\n\n"
        "Tip: use --model <id> to switch.\n"
    )
    assert CURSOR_ADAPTER.parse_models(stdout) == ["auto", "composer-2.5", "cursor-grok-4.6-high"]


def test_parse_models_generic_empty():
    assert GENERIC_ADAPTER.parse_models("anything\n") == []
    assert GENERIC_ADAPTER.list_models_args is None


def test_pick_mode():
    assert QODER_ADAPTER.pick_mode([{"id": "dontAsk"}, {"id": "agent"}]) == "dontAsk"
    assert CURSOR_ADAPTER.pick_mode([{"id": "agent"}, {"id": "plan"}, {"id": "ask"}]) == "ask"
    assert CURSOR_ADAPTER.pick_mode([{"id": "agent"}]) is None