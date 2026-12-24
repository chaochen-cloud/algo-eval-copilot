from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from app import config
from app.acp.client import AcpClient, RpcError
from app.acp.manager import manager
from app.acp.discovery import check_entry, find_executable, resolve_environment

from .conftest import wait_until

TEST_AGENT = str(config.REPO_ROOT / "packages" / "acp-test-agent" / "index.mjs")


async def _events(client, session_id: str, after: int = 0) -> list[dict]:
    resp = await client.get(f"/api/sessions/{session_id}/events", params={"after": after})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _wait_event(client, session_id: str, event_type: str, after: int = 0, timeout: float = 10.0) -> dict:
    async def check():
        events = await _events(client, session_id, after)
        for event in events:
            if event["type"] == event_type:
                return event
        return None

    return await wait_until(check, timeout=timeout)


async def _wait_turn(client, session_id: str, after: int, timeout: float = 10.0) -> dict:
    event = await _wait_event(client, session_id, "turn.completed", after, timeout)
    return event


async def create_test_session(client) -> tuple[dict, dict]:
    projects = (await client.get("/api/projects")).json()
    project = projects[0]
    resp = await client.post(
        "/api/sessions",
        json={"project_id": project["id"], "agent_profile_id": "test-agent", "title": "ACP 联调测试"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json(), project


async def test_test_agent_health(client):
    resp = await client.get("/api/agents/test-agent/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True, data


async def test_session_streaming_tool_call_and_permissions(client):
    session, _ = await create_test_session(client)
    sid = session["id"]
    assert session["acp_session_id"], session
    assert session["status"] == "idle", session

    events = await _events(client, sid)
    assert any(e["type"] == "system_notice" for e in events)

    # normal turn
    after = events[-1]["seq"]
    resp = await client.post(f"/api/sessions/{sid}/messages", json={"text": "你好，请介绍一下自己"})
    assert resp.status_code == 200, resp.text
    turn = await _wait_turn(client, sid, after)
    assert turn["payload"]["stop_reason"] == "end_turn"
    events = await _events(client, sid, after)
    types = [e["type"] for e in events]
    assert "user_message" in types
    assert "tool_call" in types
    assert "tool_call_update" in types
    assert "agent_message_delta" in types
    text = "".join(e["payload"]["text"] for e in events if e["type"] == "agent_message_delta")
    assert "内置测试 Agent" in text
    session_now = (await client.get(f"/api/sessions/{sid}")).json()
    assert session_now["status"] == "idle"

    # second message while idle -> allowed
    # permission: allow once
    after = (await _events(client, sid))[-1]["seq"]
    resp = await client.post(f"/api/sessions/{sid}/messages", json={"text": "需要审批：请运行评测"})
    assert resp.status_code == 200
    perm_event = await _wait_event(client, sid, "permission_request", after)
    request_id = perm_event["payload"]["request_id"]
    options = perm_event["payload"]["options"]
    assert {o["kind"] for o in options} == {"allow_once", "allow_always", "reject_once"}
    session_waiting = (await client.get(f"/api/sessions/{sid}")).json()
    assert session_waiting["status"] == "waiting_permission"

    resp = await client.post(
        f"/api/sessions/{sid}/permissions/{request_id}", json={"decision": "allow_once"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["option_id"] == "allow_once"
    await _wait_event(client, sid, "permission_resolved", perm_event["seq"])
    await _wait_turn(client, sid, perm_event["seq"])
    events = await _events(client, sid, after)
    text = "".join(e["payload"]["text"] for e in events if e["type"] == "agent_message_delta")
    assert "已获得授权" in text

    # permission: reject
    after = (await _events(client, sid))[-1]["seq"]
    resp = await client.post(f"/api/sessions/{sid}/messages", json={"text": "请审批这个操作"})
    assert resp.status_code == 200
    perm_event = await _wait_event(client, sid, "permission_request", after)
    request_id = perm_event["payload"]["request_id"]
    resp = await client.post(
        f"/api/sessions/{sid}/permissions/{request_id}", json={"decision": "reject"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["option_id"] == "reject_once"
    await _wait_turn(client, sid, perm_event["seq"])
    events = await _events(client, sid, after)
    text = "".join(e["payload"]["text"] for e in events if e["type"] == "agent_message_delta")
    assert "已拒绝" in text
    # double-resolving returns conflict
    resp = await client.post(
        f"/api/sessions/{sid}/permissions/{request_id}", json={"decision": "allow_once"}
    )
    assert resp.status_code == 409

    # allow_always auto-approves subsequent permission requests
    after = (await _events(client, sid))[-1]["seq"]
    await client.post(f"/api/sessions/{sid}/messages", json={"text": "再来一次权限审批"})
    perm_event = await _wait_event(client, sid, "permission_request", after)
    rid = perm_event["payload"]["request_id"]
    resp = await client.post(f"/api/sessions/{sid}/permissions/{rid}", json={"decision": "allow_always"})
    assert resp.status_code == 200
    await _wait_turn(client, sid, perm_event["seq"])

    after = (await _events(client, sid))[-1]["seq"]
    await client.post(f"/api/sessions/{sid}/messages", json={"text": "再次审批，这次应自动通过"})
    await _wait_turn(client, sid, after)
    events = await _events(client, sid, after)
    assert not any(e["type"] == "permission_request" for e in events)


async def test_cancel_running_turn(client):
    session, _ = await create_test_session(client)
    sid = session["id"]
    after = (await _events(client, sid))[-1]["seq"]
    resp = await client.post(f"/api/sessions/{sid}/messages", json={"text": "慢速输出，测试取消流程"})
    assert resp.status_code == 200
    await _wait_event(client, sid, "agent_message_delta", after)
    # busy while running
    resp = await client.post(f"/api/sessions/{sid}/messages", json={"text": "并发消息"})
    assert resp.status_code == 409
    resp = await client.post(f"/api/sessions/{sid}/cancel")
    assert resp.status_code == 200
    turn = await _wait_turn(client, sid, after, timeout=10.0)
    assert turn["payload"]["stop_reason"] == "cancelled"
    session_now = await wait_until(lambda: _idle_session(client, sid))
    assert session_now["status"] == "idle"
    # can send again afterwards
    after = (await _events(client, sid))[-1]["seq"]
    resp = await client.post(f"/api/sessions/{sid}/messages", json={"text": "取消后继续"})
    assert resp.status_code == 200
    await _wait_turn(client, sid, after)


async def _idle_session(client, sid):
    data = (await client.get(f"/api/sessions/{sid}")).json()
    return data if data["status"] == "idle" else None


@pytest.fixture
def session_agent(monkeypatch):
    agent = AsyncMock(spec=AcpClient)
    agent.auth_methods = [{"id": "other-login"}, {"id": "qodercli-login"}]
    agent.agent_capabilities = {"loadSession": True}
    agent.alive = True
    agent.new_session.return_value = {"sessionId": "fake-session"}
    agent.load_session.return_value = {}
    agent.prompt.return_value = {"stopReason": "end_turn"}
    agent.stderr_tail.return_value = ""
    monkeypatch.setattr("app.acp.manager.AcpClient", lambda **kwargs: agent)
    return agent


async def test_session_reuses_existing_login_and_process(client, session_agent):
    session, _ = await create_test_session(client)
    assert session["status"] == "idle"
    for text in ("第一条消息", "第二条消息"):
        after = (await _events(client, session["id"]))[-1]["seq"]
        response = await client.post(f"/api/sessions/{session['id']}/messages", json={"text": text})
        assert response.status_code == 200, response.text
        await _wait_turn(client, session["id"], after)
    session_agent.authenticate.assert_not_awaited()
    session_agent.start.assert_awaited_once()
    session_agent.new_session.assert_awaited_once()
    assert session_agent.prompt.await_count == 2


async def test_session_restores_existing_login_without_authentication(client, session_agent):
    session, _ = await create_test_session(client)
    await manager.close_session(session["id"])
    after = (await _events(client, session["id"]))[-1]["seq"]
    response = await client.post(f"/api/sessions/{session['id']}/messages", json={"text": "重连后继续"})
    assert response.status_code == 200, response.text
    await _wait_turn(client, session["id"], after)
    session_agent.authenticate.assert_not_awaited()
    session_agent.load_session.assert_awaited_once_with(session["acp_session_id"], session["workspace_path"], timeout=90.0)
    session_agent.new_session.assert_awaited_once()
    restored = (await client.get(f"/api/sessions/{session['id']}")).json()
    assert restored["acp_session_id"] == session["acp_session_id"]
    assert not any(e["type"] == "system_notice" for e in await _events(client, session["id"], after))


@pytest.mark.parametrize("error", [
    RpcError(-32000, "Authentication required"),
    RpcError(401, "Unauthorized"),
    RpcError(-32603, "QoderContext not created. Please authenticate first."),
    RpcError(-32000, "登录已过期，请先登录"),
])
async def test_session_authenticates_only_when_creation_requires_it(client, session_agent, error):
    session_agent.new_session.side_effect = [error, {"sessionId": "authenticated-session"}]
    session, _ = await create_test_session(client)
    assert session["status"] == "idle", session
    assert session["acp_session_id"] == "authenticated-session"
    session_agent.authenticate.assert_awaited_once_with("qodercli-login", timeout=120.0)
    assert [call[0] for call in session_agent.method_calls] == [
        "start", "initialize", "new_session", "authenticate", "new_session",
    ]
    session_agent.prompt.assert_not_awaited()


@pytest.mark.parametrize("error", [
    RpcError(-32000, "Agent 进程已退出"),
    RpcError(-32000, "Agent 响应超时: session/new"),
    RpcError(403, "Permission denied"),
    RpcError(-32602, "Invalid workspace"),
    RuntimeError("connection failed"),
])
async def test_non_authentication_errors_do_not_trigger_login(client, session_agent, error):
    session_agent.new_session.side_effect = error
    session, _ = await create_test_session(client)
    assert session["status"] == "error", session
    assert str(error) in session["last_error"]
    session_agent.authenticate.assert_not_awaited()
    session_agent.new_session.assert_awaited_once()
    session_agent.close.assert_awaited_once()
    session_agent.prompt.assert_not_awaited()


async def test_session_authenticates_and_retries_load_without_losing_context(client, session_agent):
    session, _ = await create_test_session(client)
    await manager.close_session(session["id"])
    session_agent.load_session.side_effect = [RpcError(-32000, "Authentication required"), {}]
    after = (await _events(client, session["id"]))[-1]["seq"]
    response = await client.post(f"/api/sessions/{session['id']}/messages", json={"text": "恢复会话"})
    assert response.status_code == 200, response.text
    await _wait_turn(client, session["id"], after)
    session_agent.authenticate.assert_awaited_once_with("qodercli-login", timeout=120.0)
    assert session_agent.load_session.await_count == 2
    session_agent.new_session.assert_awaited_once()
    session_agent.prompt.assert_awaited_once_with(session["acp_session_id"], "恢复会话")
    restored = (await client.get(f"/api/sessions/{session['id']}")).json()
    assert restored["acp_session_id"] == session["acp_session_id"]


@pytest.mark.parametrize("failure", ["authenticate", "still-required", "no-method"])
@pytest.mark.parametrize("restoring", [False, True])
async def test_authentication_failure_does_not_loop_or_replace_context(client, session_agent, failure, restoring):
    if restoring:
        session, _ = await create_test_session(client)
        await manager.close_session(session["id"])
        operation = session_agent.load_session
    else:
        operation = session_agent.new_session
    operation.side_effect = RpcError(-32000, "Authentication required")
    if failure == "authenticate":
        session_agent.authenticate.side_effect = RpcError(-32603, "login failed")
    elif failure == "no-method":
        session_agent.auth_methods = []
    if restoring:
        response = await client.post(f"/api/sessions/{session['id']}/messages", json={"text": "请继续"})
        assert response.status_code == 502, response.text
        failed = (await client.get(f"/api/sessions/{session['id']}")).json()
        assert failed["acp_session_id"] == session["acp_session_id"]
        session_agent.new_session.assert_awaited_once()
        assert not any(
            e["type"] == "system_notice" and "开启新的" in e["payload"].get("text", "")
            for e in await _events(client, session["id"])
        )
    else:
        failed, _ = await create_test_session(client)
    assert failed["status"] == "error", failed
    message = {"authenticate": "Agent 认证失败", "still-required": "认证后仍要求登录", "no-method": "未提供可用的认证方式"}[failure]
    assert message in failed["last_error"]
    assert session_agent.authenticate.await_count == (0 if failure == "no-method" else 1)
    assert operation.await_count == (2 if failure == "still-required" else 1)
    session_agent.prompt.assert_not_awaited()


@pytest.mark.parametrize("supports_load", [True, False])
async def test_unavailable_old_session_falls_back_without_login(client, session_agent, supports_load):
    session, _ = await create_test_session(client)
    await manager.close_session(session["id"])
    session_agent.agent_capabilities = {"loadSession": supports_load}
    session_agent.load_session.side_effect = RpcError(-32002, "Session not found")
    session_agent.new_session.return_value = {"sessionId": "replacement-session"}
    after = (await _events(client, session["id"]))[-1]["seq"]
    response = await client.post(f"/api/sessions/{session['id']}/messages", json={"text": "继续对话"})
    assert response.status_code == 200, response.text
    await _wait_turn(client, session["id"], after)
    session_agent.authenticate.assert_not_awaited()
    assert session_agent.load_session.await_count == int(supports_load)
    assert session_agent.new_session.await_count == 2
    events = await _events(client, session["id"], after)
    assert any(e["type"] == "system_notice" and "开启新的" in e["payload"]["text"] for e in events)
    restored = (await client.get(f"/api/sessions/{session['id']}")).json()
    assert restored["acp_session_id"] == "replacement-session"


async def test_load_fallback_does_not_authenticate_twice(client, session_agent):
    session, _ = await create_test_session(client)
    await manager.close_session(session["id"])
    session_agent.load_session.side_effect = [
        RpcError(-32000, "Authentication required"), RpcError(-32002, "Session not found"),
    ]
    session_agent.new_session.side_effect = RpcError(-32000, "Authentication required")
    response = await client.post(f"/api/sessions/{session['id']}/messages", json={"text": "继续"})
    assert response.status_code == 502, response.text
    session_agent.authenticate.assert_awaited_once()
    assert session_agent.load_session.await_count == session_agent.new_session.await_count == 2
    session_agent.prompt.assert_not_awaited()


async def test_prompt_authentication_error_is_not_automatically_replayed(client, session_agent):
    session, _ = await create_test_session(client)
    session_agent.prompt.side_effect = RpcError(401, "Authentication required")
    after = (await _events(client, session["id"]))[-1]["seq"]
    response = await client.post(f"/api/sessions/{session['id']}/messages", json={"text": "不要重复执行"})
    assert response.status_code == 200, response.text
    event = await _wait_event(client, session["id"], "error", after)
    assert event["payload"]["message"] == "Authentication required"
    session_agent.authenticate.assert_not_awaited()
    session_agent.prompt.assert_awaited_once()


async def test_acp_client_fs_and_terminal(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    updates: list[dict] = []

    async def on_update(params):
        updates.append(params)

    async def on_permission(params):
        return "allow_once"

    env = {
        "HOME": os.getenv("HOME", ""),
        "PATH": os.getenv("PATH", ""),
        "LANG": os.getenv("LANG", "C.UTF-8"),
    }
    client = AcpClient(
        command="node",
        args=[TEST_AGENT],
        env=env,
        cwd=str(workspace),
        workspace_root=str(workspace),
        on_update=on_update,
        on_permission=on_permission,
    )
    await client.start()
    try:
        init = await client.initialize(timeout=10)
        assert init["protocolVersion"] == 1
        assert init["agentCapabilities"]["loadSession"] is False
        session = await client.new_session(str(workspace), timeout=10)
        acp_sid = session["sessionId"]

        # fs helpers are restricted to the workspace
        await client._fs_write({"path": "notes/a.txt", "content": "line1\nline2\nline3\n"})
        read = await client._fs_read({"path": "notes/a.txt", "line": 2, "limit": 1})
        assert read["content"] == "line2\n"
        with pytest.raises(RpcError):
            await client._fs_read({"path": "/etc/hosts"})
        with pytest.raises(RpcError):
            await client._fs_write({"path": "../escape.txt", "content": "nope"})

        # terminal helpers
        created = await client._terminal_create(
            {"command": sys.executable, "args": ["-c", "print('term-ok')"], "cwd": str(workspace)}
        )
        status = await client._terminal_wait({"terminalId": created["terminalId"]})
        assert status["exitCode"] == 0
        output = client._terminal_output({"terminalId": created["terminalId"]})
        assert "term-ok" in output["output"]
        await client._terminal_release({"terminalId": created["terminalId"]})

        # permission request roundtrip
        result = await client.prompt(acp_sid, "测试权限审批")
        assert result["stopReason"] == "end_turn"
        assert any(u["update"]["sessionUpdate"] == "tool_call" for u in updates)
        text = "".join(
            u["update"]["content"]["text"]
            for u in updates
            if u["update"]["sessionUpdate"] == "agent_message_chunk"
        )
        assert "已获得授权" in text
    finally:
        await client.close()


async def test_discovery_health_and_saving_never_execute_agents(client, tmp_path, monkeypatch):
    directory = tmp_path / "bin"
    directory.mkdir()
    marker = tmp_path / "executed"
    executable = directory / "alpha"
    executable.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 99\n', encoding="utf-8")
    executable.chmod(0o755)
    (directory / "alpha-cli").symlink_to(executable)
    monkeypatch.setenv("PATH", str(directory))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DISCOVERY_TEST_SECRET", "must-not-be-returned")
    monkeypatch.setattr("app.acp.discovery.CANDIDATES", (
        ("alpha", "Alpha", ("alpha", "alpha-cli"), ("--acp",), "acp"),
        ("alias", "Alias", ("alpha-cli",), ("--acp",), "acp"),
        ("missing", "Missing", ("not-installed",), (), "acp"),
    ))
    subprocess = AsyncMock(side_effect=AssertionError("探测不得执行程序"))
    monkeypatch.setattr("asyncio.create_subprocess_exec", subprocess)
    blocked = {}
    for method in ("start", "initialize", "authenticate", "prompt"):
        blocked[method] = AsyncMock(side_effect=AssertionError("探测不得调用 ACP"))
        monkeypatch.setattr(AcpClient, method, blocked[method])
    before = (await client.get("/api/agents")).json()
    first = (await client.get("/api/agents/discovery")).json()
    assert first["candidates"][0]["health"]["ok"] is True
    assert first["candidates"][0]["profile_id"] is None
    assert len(first["candidates"]) == 2
    assert first["candidates"][1]["health"]["ok"] is False
    assert (await client.get("/api/agents")).json() == before
    payload = {"name": "自定义 Alpha", "command": "alpha", "args": ["--acp"], "env": {"TOKEN": "${DISCOVERY_TEST_SECRET}"}}
    response = await client.post("/api/agents", json=payload)
    assert response.status_code == 201, response.text
    profile = response.json()
    assert profile["kind"] == "acp" and profile["env"] == payload["env"]
    duplicate = (await client.post("/api/agents", json=payload)).json()
    assert duplicate["id"] == profile["id"]
    discovered = (await client.get("/api/agents/discovery")).json()
    assert discovered["candidates"][0]["profile_id"] == profile["id"]
    assert discovered["candidates"][0]["command"] == str(executable)
    assert "must-not-be-returned" not in str(discovered)
    health = (await client.get(f"/api/agents/{profile['id']}/health")).json()
    assert health["ok"] and health["acp_verified"] is False and health["version"] is None
    assert "未执行程序" in health["message"]
    after = (await client.get("/api/agents")).json()
    assert len(after) == len(before) + 1 and all(row in after for row in before)
    assert not marker.exists()
    subprocess.assert_not_awaited()
    for method in blocked.values():
        method.assert_not_awaited()


@pytest.mark.parametrize("entry_type", ["missing", "directory", "not-executable", "executable"])
def test_entry_checks_file_and_execute_permission(tmp_path, entry_type):
    path = tmp_path / "entry"
    if entry_type == "directory":
        path.mkdir()
    elif entry_type != "missing":
        path.write_text("must never run", encoding="utf-8")
        path.chmod(0o755 if entry_type == "executable" else 0o644)
    result = check_entry(str(path), [], {})
    assert result["ok"] is (entry_type == "executable")
    assert result["version"] is None and result["acp_verified"] is False


def test_discovery_finds_multiple_known_agents_without_installing(tmp_path, monkeypatch):
    from app.acp.discovery import discover_agents
    for name in ("gemini", "opencode", "cursor-agent"):
        executable = tmp_path / name
        executable.write_text("never execute", encoding="utf-8")
        executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    result = discover_agents([])
    found = {candidate["id"]: candidate for candidate in result["candidates"] if candidate["health"]["ok"]}
    assert set(found) == {"gemini", "opencode", "cursor"}
    assert found["gemini"]["args"] == ["--acp"] and found["opencode"]["args"] == ["acp"]
    assert found["cursor"]["args"] == ["acp"]
    assert all(candidate["health"]["acp_verified"] is False for candidate in result["candidates"])


@pytest.mark.parametrize("entry_type", ["cli", "editor-only", "missing"])
async def test_cursor_discovery_never_executes_and_ignores_desktop_launcher(client, tmp_path, monkeypatch, entry_type):
    directory = tmp_path / ".local" / "bin"
    directory.mkdir(parents=True)
    marker = tmp_path / "cursor-executed"
    executable = directory / ("cursor-agent" if entry_type == "cli" else "cursor")
    if entry_type != "missing":
        executable.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 99\n', encoding="utf-8")
        executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(directory))
    monkeypatch.setenv("HOME", str(tmp_path))
    subprocess = AsyncMock(side_effect=AssertionError("发现 Cursor 不得执行程序"))
    monkeypatch.setattr("asyncio.create_subprocess_exec", subprocess)
    blocked = {}
    for method in ("start", "initialize", "authenticate", "prompt"):
        blocked[method] = AsyncMock(side_effect=AssertionError("发现 Cursor 不得调用 ACP"))
        monkeypatch.setattr(AcpClient, method, blocked[method])
    before = (await client.get("/api/agents")).json()
    response = await client.get("/api/agents/discovery")
    assert response.status_code == 200, response.text
    candidate = next(item for item in response.json()["candidates"] if item["id"] == "cursor")
    assert candidate["args"] == ["acp"]
    assert candidate["health"]["ok"] is (entry_type == "cli")
    assert candidate["health"]["acp_verified"] is False
    assert candidate["health"]["version"] is None
    assert candidate["profile_id"] is None
    assert candidate["command"] == (str(executable) if entry_type == "cli" else "cursor-agent")
    assert (await client.get("/api/agents")).json() == before
    assert not marker.exists()
    subprocess.assert_not_awaited()
    for method in blocked.values():
        method.assert_not_awaited()


def test_entry_checks_home_bins_script_paths_and_environment_overrides(tmp_path, monkeypatch):
    home = tmp_path / "home"
    binary_dir = home / ".local" / "bin"
    binary_dir.mkdir(parents=True)
    executable = binary_dir / "agent"
    executable.write_text("never run", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setenv("ENTRY_HOME", str(home))
    environment = {"PATH": "", "HOME": "${ENTRY_HOME}"}
    assert check_entry("agent", [], environment)["resolved_command"] == str(executable)
    assert check_entry("~/.local/bin/agent", [], environment)["ok"]
    assert not check_entry("agent", ["~/missing.py"], environment)["ok"]
    script = home / "adapter.py"
    script.write_text("never run", encoding="utf-8")
    assert check_entry("agent", ["~/adapter.py"], environment)["ok"]
    assert find_executable("agent", {"PATH": "", "HOME": str(home)}) == str(executable)
    root_script = "${REPO_ROOT}/packages/acp-test-agent/index.mjs"
    assert check_entry(str(executable), [root_script], environment)["ok"]
    custom_bin = tmp_path / "other"
    custom_bin.mkdir()
    other = custom_bin / "agent"
    other.write_text("never run", encoding="utf-8")
    other.chmod(0o755)
    assert check_entry("agent", [], {"PATH": str(custom_bin), "HOME": str(home)})["resolved_command"] == str(other)


@pytest.mark.parametrize("patch", [
    {"name": " "}, {"name": "a" * 121}, {"command": " "}, {"command": "bad\u0000command"},
    {"args": "--acp"}, {"args": [1]}, {"args": ["bad\u0000arg"]}, {"env": []},
    {"env": {"1KEY": "value"}}, {"env": {"KEY": 5}}, {"kind": "test"},
])
async def test_custom_agent_rejects_invalid_entry_configuration(client, patch):
    response = await client.post("/api/agents", json={"name": "Invalid entry", "command": "node", "args": [], "env": {}, **patch})
    assert response.status_code == 422, response.text


async def test_custom_entry_only_starts_when_session_is_created(client, session_agent):
    payload = {"name": "保存但不执行", "command": "node", "args": [TEST_AGENT]}
    response = await client.post("/api/agents", json=payload)
    assert response.status_code == 201
    profile = response.json()
    session_agent.start.assert_not_awaited()
    discovery = (await client.get("/api/agents/discovery")).json()
    assert next(item for item in discovery["profiles"] if item["agent"]["id"] == profile["id"])["health"]["ok"]
    session_agent.start.assert_not_awaited()
    project = (await client.get("/api/projects")).json()[0]
    response = await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": profile["id"]})
    assert response.status_code == 201 and response.json()["status"] == "idle"
    session_agent.start.assert_awaited_once()
    session_agent.initialize.assert_awaited_once()
    session_agent.authenticate.assert_not_awaited()
    session_agent.prompt.assert_not_awaited()
    session = response.json()
    await client.patch(f"/api/agents/{profile['id']}", json={"command": "changed"})
    snapshot = (await client.get(f"/api/sessions/{session['id']}")).json()["config_snapshot"]["agent"]
    assert snapshot["command"] == "node" and snapshot["args"] == [TEST_AGENT]


async def test_custom_test_agent_session_streams_without_real_model(client):
    response = await client.post("/api/agents", json={"name": "自定义内置测试入口", "command": "node", "args": ["${REPO_ROOT}/packages/acp-test-agent/index.mjs"]})
    profile = response.json()
    project = (await client.get("/api/projects")).json()[0]
    response = await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": profile["id"]})
    assert response.status_code == 201 and response.json()["status"] == "idle", response.text
    sid = response.json()["id"]
    after = (await _events(client, sid))[-1]["seq"]
    await client.post(f"/api/sessions/{sid}/messages", json={"text": "自定义入口测试"})
    await _wait_turn(client, sid, after)
    events = await _events(client, sid, after)
    assert "内置测试 Agent" in "".join(e["payload"]["text"] for e in events if e["type"] == "agent_message_delta")


async def test_missing_environment_reference_does_not_start_or_authenticate(client, session_agent, monkeypatch):
    monkeypatch.delenv("MISSING_ENTRY_KEY", raising=False)
    response = await client.post("/api/agents", json={"name": "环境缺失入口", "command": "node", "args": [TEST_AGENT], "env": {"TOKEN": "${MISSING_ENTRY_KEY}"}})
    profile = response.json()
    assert (await client.get(f"/api/agents/{profile['id']}/health")).json()["ok"]
    project = (await client.get("/api/projects")).json()[0]
    response = await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": profile["id"]})
    assert response.json()["status"] == "error" and "MISSING_ENTRY_KEY" in response.json()["last_error"]
    session_agent.start.assert_not_awaited()
    session_agent.authenticate.assert_not_awaited()


def test_environment_references_are_resolved_only_for_processes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv("ENTRY_TEST_KEY", "secret-for-process-only")
    environment = {"GEMINI_API_KEY": "${ENTRY_TEST_KEY}"}
    row = SimpleNamespace(config_snapshot={"agent": {"command": "node", "args": [TEST_AGENT], "env": environment}}, workspace_path=str(tmp_path), id="session", project_id="project")
    command, args, env, cwd = manager._build_process(row)
    assert env["GEMINI_API_KEY"] == "secret-for-process-only"
    assert row.config_snapshot["agent"]["env"] == environment
    assert Path(command).is_absolute() and args == [TEST_AGENT]
    assert env["PATH"].startswith(str(tmp_path / ".agent" / "bin") + os.pathsep)
    monkeypatch.delenv("ENTRY_TEST_MISSING", raising=False)
    with pytest.raises(ValueError, match="ENTRY_TEST_MISSING"):
        resolve_environment({"TOKEN": "${ENTRY_TEST_MISSING}"})


@pytest_asyncio.fixture
async def cursor_profile(client, tmp_path, monkeypatch):
    executable = tmp_path / "cursor-agent"
    executable.write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    response = await client.post("/api/agents", json={"name": "模拟 Cursor", "command": str(executable), "args": ["acp"]})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("confirmed", [False, True])
async def test_cursor_session_trust_is_opt_in_and_local(client, cursor_profile, session_agent, confirmed):
    from types import SimpleNamespace
    project = (await client.get("/api/projects")).json()[0]
    payload = {"project_id": project["id"], "agent_profile_id": cursor_profile["id"]}
    if confirmed:
        payload["trust_workspace"] = True
    response = await client.post("/api/sessions", json=payload)
    assert response.status_code == 201 and response.json()["status"] == "idle", response.text
    session = response.json()
    snapshot = session["config_snapshot"]
    assert bool(snapshot.get("workspace_trust")) is confirmed
    if confirmed:
        trust = snapshot["workspace_trust"]
        assert trust["provider"] == "cursor" and trust["workspace_path"] == session["workspace_path"]
        assert trust["command"] == cursor_profile["command"] and trust["confirmed_at"]
    row = SimpleNamespace(config_snapshot=snapshot, workspace_path=session["workspace_path"], id=session["id"], project_id=project["id"])
    _, args, _, _ = manager._build_process(row)
    assert args == (["--trust", "acp"] if confirmed else ["acp"])
    snapshot["agent"]["args"] = ["--trust", "acp"] if confirmed else ["acp"]
    assert manager._build_process(row)[1].count("--trust") == int(confirmed)
    assert (await client.get("/api/agents")).json()[-1]["args"] == ["acp"]
    second = (await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": cursor_profile["id"]})).json()
    assert "workspace_trust" not in second["config_snapshot"]
    session_agent.authenticate.assert_not_awaited()
    session_agent.prompt.assert_not_awaited()


async def test_non_cursor_cannot_request_session_trust(client, session_agent):
    project = (await client.get("/api/projects")).json()[0]
    response = await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": "test-agent", "trust_workspace": True})
    assert response.status_code == 400
    session_agent.start.assert_not_awaited()


@pytest.mark.parametrize("value", ["true", 1, None])
async def test_session_trust_requires_strict_boolean(client, session_agent, value):
    project = (await client.get("/api/projects")).json()[0]
    response = await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": "test-agent", "trust_workspace": value})
    assert response.status_code == 422
    session_agent.start.assert_not_awaited()


@pytest.mark.parametrize("code", [-32600, 401])
async def test_cursor_trust_reconnect_keeps_history_and_never_prompts(client, cursor_profile, session_agent, monkeypatch, code):
    arguments = []
    def factory(**kwargs):
        arguments.append(kwargs["args"])
        return session_agent
    monkeypatch.setattr("app.acp.manager.AcpClient", factory)
    session_agent.new_session.side_effect = [RpcError(code, "Workspace Trust Required: this directory is not trusted"), {"sessionId": "trusted-context"}]
    project = (await client.get("/api/projects")).json()[0]
    session = (await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": cursor_profile["id"]})).json()
    assert session["status"] == "error" and "workspace_trust" not in session["config_snapshot"]
    events = await _events(client, session["id"])
    endpoint = f"/api/sessions/{session['id']}/trust-workspace"
    payload = {"confirmed": True, "workspace_path": session["workspace_path"]}
    response = await client.post(endpoint, json=payload)
    assert response.status_code == 200 and response.json()["status"] == "idle", response.text
    updated = response.json()
    assert updated["id"] == session["id"] and updated["acp_session_id"] == "trusted-context"
    assert updated["config_snapshot"]["agent"] == session["config_snapshot"]["agent"]
    assert (await _events(client, session["id"]))[:len(events)] == events
    assert arguments == [["acp"], ["--trust", "acp"]]
    assert manager.runtimes[session["id"]].auto_allow is False
    repeated = await client.post(endpoint, json=payload)
    assert repeated.status_code == 200 and session_agent.start.await_count == 2
    await manager.close_session(session["id"])
    restored = await client.post(endpoint, json=payload)
    assert restored.status_code == 200 and restored.json()["acp_session_id"] == "trusted-context"
    session_agent.load_session.assert_awaited_once_with("trusted-context", session["workspace_path"], timeout=90.0)
    assert arguments[-1] == ["--trust", "acp"]
    session_agent.authenticate.assert_not_awaited()
    session_agent.prompt.assert_not_awaited()
    assert (await client.get("/api/agents")).json()[-1]["args"] == ["acp"]


@pytest.mark.parametrize("confirmation", [False, "true", 1, None])
async def test_workspace_trust_requires_explicit_confirmation(client, session_agent, confirmation):
    session, _ = await create_test_session(client)
    response = await client.post(f"/api/sessions/{session['id']}/trust-workspace", json={"confirmed": confirmation, "workspace_path": session["workspace_path"]})
    assert response.status_code == 422
    assert session_agent.start.await_count == 1


@pytest.mark.parametrize("path", ["/other-workspace", "bad\u0000path"])
async def test_cursor_trust_rejects_wrong_directory(client, cursor_profile, session_agent, path):
    session_agent.new_session.side_effect = RpcError(-32600, "Workspace Trust Required")
    project = (await client.get("/api/projects")).json()[0]
    session = (await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": cursor_profile["id"]})).json()
    response = await client.post(f"/api/sessions/{session['id']}/trust-workspace", json={"confirmed": True, "workspace_path": path})
    assert response.status_code == 400
    assert (await client.get(f"/api/sessions/{session['id']}")).json()["config_snapshot"] == session["config_snapshot"]
    session_agent.start.assert_awaited_once()
    session_agent.authenticate.assert_not_awaited()
    session_agent.prompt.assert_not_awaited()


@pytest.mark.parametrize("status", ["starting", "running", "waiting_permission"])
async def test_cursor_trust_rejects_active_sessions(client, cursor_profile, session_agent, status):
    from app.db import SessionLocal
    from app.models import Session as SessionModel
    project = (await client.get("/api/projects")).json()[0]
    session = (await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": cursor_profile["id"]})).json()
    with SessionLocal() as db:
        row = db.get(SessionModel, session["id"])
        row.status = status
        db.commit()
    response = await client.post(f"/api/sessions/{session['id']}/trust-workspace", json={"confirmed": True, "workspace_path": session["workspace_path"]})
    assert response.status_code == 409
    session_agent.start.assert_awaited_once()
    assert "workspace_trust" not in (await client.get(f"/api/sessions/{session['id']}")).json()["config_snapshot"]


async def test_workspace_trust_rejects_non_cursor_and_unrelated_errors(client, session_agent, cursor_profile):
    project = (await client.get("/api/projects")).json()[0]
    for profile_id, error in (("test-agent", "Workspace Trust Required"), (cursor_profile["id"], "Network unavailable")):
        session_agent.new_session.side_effect = RpcError(-32600, error)
        session = (await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": profile_id})).json()
        before = session_agent.start.await_count
        response = await client.post(f"/api/sessions/{session['id']}/trust-workspace", json={"confirmed": True, "workspace_path": session["workspace_path"]})
        assert response.status_code == 400
        assert session_agent.start.await_count == before
        assert "workspace_trust" not in (await client.get(f"/api/sessions/{session['id']}")).json()["config_snapshot"]


@pytest.mark.parametrize("changed", ["workspace_path", "command", "provider"])
async def test_cursor_process_refuses_mismatched_trust_record(client, cursor_profile, tmp_path, changed):
    from types import SimpleNamespace
    trust = {"provider": "cursor", "workspace_path": str(tmp_path), "command": cursor_profile["command"]}
    trust[changed] = "different"
    row = SimpleNamespace(config_snapshot={"agent": cursor_profile, "workspace_trust": trust}, workspace_path=str(tmp_path), id="session", project_id="project")
    with pytest.raises(RpcError, match="信任授权"):
        manager._build_process(row)


@pytest.mark.parametrize("args", [["acp", "--workspace", "/other"], ["acp", "--workspace=/other"]])
async def test_cursor_trust_disallows_workspace_override(client, cursor_profile, args):
    health = check_entry(cursor_profile["command"], args, {})
    assert health["ok"] and not health["supports_workspace_trust"]
    await client.patch(f"/api/agents/{cursor_profile['id']}", json={"args": args})
    project = (await client.get("/api/projects")).json()[0]
    response = await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": cursor_profile["id"], "trust_workspace": True})
    assert response.status_code == 400


async def test_cursor_trust_connection_failure_keeps_authorization_without_prompt(client, cursor_profile, session_agent):
    session_agent.new_session.side_effect = [RpcError(-32600, "Workspace Trust Required"), RpcError(-32600, "Connection failed")]
    project = (await client.get("/api/projects")).json()[0]
    session = (await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": cursor_profile["id"]})).json()
    response = await client.post(f"/api/sessions/{session['id']}/trust-workspace", json={"confirmed": True, "workspace_path": session["workspace_path"]})
    assert response.status_code == 200 and response.json()["status"] == "error"
    assert "Connection failed" in response.json()["last_error"]
    assert response.json()["config_snapshot"]["workspace_trust"]["provider"] == "cursor"
    session_agent.authenticate.assert_not_awaited()
    session_agent.prompt.assert_not_awaited()


async def test_concurrent_cursor_trust_confirmations_start_only_once(client, cursor_profile, session_agent):
    session_agent.new_session.side_effect = [RpcError(-32600, "Workspace Trust Required"), {"sessionId": "trusted"}]
    project = (await client.get("/api/projects")).json()[0]
    session = (await client.post("/api/sessions", json={"project_id": project["id"], "agent_profile_id": cursor_profile["id"]})).json()
    payload = {"confirmed": True, "workspace_path": session["workspace_path"]}
    responses = await asyncio.gather(*(client.post(f"/api/sessions/{session['id']}/trust-workspace", json=payload) for _ in range(2)))
    assert all(response.status_code == 200 and response.json()["status"] == "idle" for response in responses)
    assert session_agent.start.await_count == 2
    session_agent.prompt.assert_not_awaited()
