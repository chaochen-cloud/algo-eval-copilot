from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app import config
from app.acp.client import AcpClient, RpcError
from app.acp.manager import manager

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
