from __future__ import annotations

import json

from .conftest import wait_until


async def _project(client, name="新评测项目"):
    r = await client.post("/api/projects", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def _upload_table(client, pid):
    content = "sample_id,question,answer,topic\nq1,问题1,回答1,web\nq2,问题2,回答2,app\nq3,问题3,回答3,web\n"
    r = await client.post(
        f"/api/projects/{pid}/eval-tables",
        data={"name": "测试表", "sample_id_field": "sample_id"},
        files={"file": ("t.csv", content.encode(), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _spec_body():
    return {
        "name": "质量规范", "rules": "按回答质量标注",
        "dimensions": [
            {"id": "quality", "name": "质量", "rules": "按完整性 0-10 打分",
             "fields": [{"key": "score", "type": "number", "score_range": [0, 10], "description": "完整性分"}]},
            {"id": "verdict", "name": "判定", "rules": "判定是否可用",
             "fields": [{"key": "label", "type": "enum", "enum": ["PASS", "WARN", "FAIL"]}]},
        ],
        "input_columns": ["question", "answer"],
    }


async def test_eval_table_upload_and_columns(client):
    proj = await _project(client)
    table = await _upload_table(client, proj["id"])
    assert table["status"] == "ready" and table["row_count"] == 3
    assert {c["key"] for c in table["columns"]} >= {"sample_id", "question", "answer", "topic"}
    rows = (await client.get(f"/api/eval-tables/{table['id']}/rows")).json()
    assert rows["total"] == 3 and rows["items"][0]["sample_id"] == "q1"


async def test_eval_spec_validation(client):
    proj = await _project(client)
    r = await client.post(f"/api/projects/{proj['id']}/eval-specs", json=_spec_body())
    assert r.status_code == 201, r.text
    spec = r.json()
    assert spec["annotation_columns"] == ["quality.score", "verdict.label"]
    bad = _spec_body()
    bad["dimensions"][0]["fields"][0]["score_range"] = [10, 0]
    assert (await client.post(f"/api/projects/{proj['id']}/eval-specs", json=bad)).status_code == 400
    dup = _spec_body()
    dup["dimensions"].append(dup["dimensions"][0])
    assert (await client.post(f"/api/projects/{proj['id']}/eval-specs", json=dup)).status_code == 400


async def test_eval_flow_simulated_end_to_end(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()

    preview = (await client.get(f"/api/eval-specs/{spec['id']}/wide-preview", params={"eval_table_id": table["id"]})).json()
    assert preview["annotation_columns"] == ["quality.score", "verdict.label"]
    assert preview["rows"][0]["quality.score"] is None

    r = await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"],
        "simulated": True, "concurrency": 2,
    })
    assert r.status_code == 201, r.text
    exe = r.json()

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    final = await wait_until(done, timeout=20)
    assert final["status"] == "succeeded", final
    assert final["processed"] == 3 and final["succeeded"] == 3 and final["failed"] == 0

    rows = (await client.get(f"/api/executions/{exe['id']}/wide-rows")).json()["items"]
    assert len(rows) == 3
    assert "quality.score" in rows[0] and "verdict.label" in rows[0]
    assert rows[0]["verdict.label"] in ["PASS", "WARN", "FAIL"]
    assert 0 <= rows[0]["quality.score"] <= 10

    process = (await client.get(f"/api/executions/{exe['id']}/samples/q1/process")).json()
    assert process["status"] == "succeeded" and "prompt" in process and "parsed" in process

    events = (await client.get(f"/api/sessions/{final['session_id']}/events")).json()
    types = [e["type"] for e in events]
    assert "execution.progress" in types and "execution.status" in types and "execution.sample" in types

    metric_config = {
        "metrics": [
            {"field": "quality.score", "agg": "mean"},
            {"field": "quality.score", "agg": "pass_rate", "params": {"threshold": 5}},
            {"field": "verdict.label", "agg": "distribution"},
        ],
        "group_by": ["topic"],
    }
    r = await client.post(f"/api/executions/{exe['id']}/reports", json={"title": "测试报告", "metric_config": metric_config})
    assert r.status_code == 201, r.text
    report = r.json()
    assert report["metrics"]["filtered_rows"] == 3
    assert "## 分桶 · topic" in report["markdown"]
    assert len(report["metrics"]["groups"]["values"]) == 2

    csv_resp = await client.get(f"/api/eval-reports/{report['id']}/download", params={"format": "csv"})
    assert csv_resp.status_code == 200 and "quality.score" in csv_resp.text
    json_resp = await client.get(f"/api/eval-reports/{report['id']}/download", params={"format": "json"})
    assert json_resp.status_code == 200 and json_resp.json()["metrics"]["filtered_rows"] == 3


async def test_execution_cancel(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    # many rows so cancellation can land mid-run
    big = "sample_id,question,answer\n" + "\n".join(f"s{i},q{i},a{i}" for i in range(40))
    table = (await client.post(f"/api/projects/{pid}/eval-tables", data={"name": "大表"},
                               files={"file": ("big.csv", big.encode(), "text/csv")})).json()
    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"],
        "simulated": True, "concurrency": 1,
    })).json()
    await client.post(f"/api/executions/{exe['id']}/cancel")

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    final = await wait_until(done, timeout=20)
    assert final["status"] == "cancelled", final
    assert final["processed"] < 40


async def test_demo_eval_seed_idempotent(client):
    r = await client.post("/api/demo/eval")
    assert r.status_code == 201, r.text
    demo = r.json()
    assert demo["created"] is True
    assert demo["execution"]["status"] == "succeeded"
    assert demo["execution"]["total"] == 10
    assert demo["eval_table"]["row_count"] == 10
    assert demo["spec"]["annotation_columns"] == ["completeness.score", "usability.verdict"]
    assert demo["report"]["metrics"]["filtered_rows"] == 10
    again = (await client.post("/api/demo/eval")).json()
    assert again["created"] is False
    assert again["execution"]["id"] == demo["execution"]["id"]


async def test_retry_failed_reruns_only_failed_and_merges(client):
    import json as _json
    from pathlib import Path
    from app.db import SessionLocal
    from app.models import Execution

    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)  # q1,q2,q3
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"], "simulated": True,
    })).json()

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    parent = await wait_until(done, timeout=20)
    assert parent["status"] == "succeeded" and parent["processed"] == 3

    # 模拟父执行中途失败：q3 失败/丢失，仅 q1,q2 成功
    with SessionLocal() as db:
        e = db.get(Execution, exe["id"])
        e.status = "failed"
        e.succeeded = 2
        e.failed = 1
        e.error = "模拟中途失败"
        pd = Path(e.process_dir)
        (pd / "q3.json").unlink(missing_ok=True)
        wp = Path(e.wide_table_path)
        rows = [_json.loads(l) for l in wp.read_text().splitlines() if l.strip()]
        kept = [r for r in rows if r.get("sample_id") != "q3"]
        wp.write_text("\n".join(_json.dumps(r, ensure_ascii=False) for r in kept) + "\n")
        db.commit()

    # 全成功（无失败样本）时拒绝重跑——先用未篡改的另一个执行验证
    r = await client.post(f"/api/executions/{exe['id']}/retry-failed")
    assert r.status_code == 200, r.text
    retry = r.json()
    assert retry["id"] == exe["id"]  # 原地重跑，不产生新执行

    async def retry_done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    final = await wait_until(retry_done, timeout=20)
    assert final["status"] == "succeeded", final
    assert final["id"] == exe["id"]
    assert final["total"] == 3 and final["processed"] == 3 and final["succeeded"] == 3
    rows = (await client.get(f"/api/executions/{exe['id']}/wide-rows")).json()["items"]
    assert len(rows) == 3
    assert {r["sample_id"] for r in rows} == {"q1", "q2", "q3"}
    assert all("quality.score" in r and "verdict.label" in r for r in rows)
    # 执行历史不新增
    exes = (await client.get(f"/api/projects/{pid}/executions")).json()
    assert len(exes) == 1


async def test_retry_failed_rejects_when_nothing_to_retry(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"], "simulated": True,
    })).json()

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    await wait_until(done, timeout=20)
    r = await client.post(f"/api/executions/{exe['id']}/retry-failed")
    assert r.status_code == 400 and "没有失败" in r.json()["detail"]


def test_parse_annotations_recovers_malformed_json():
    from app.eval.structured import parse_annotations

    dims = [
        {"id": "d1", "name": "D1", "fields": [{"key": "score", "type": "number", "score_range": [0, 10]}, {"key": "reason", "type": "string"}]},
        {"id": "d2", "name": "D2", "fields": [{"key": "score", "type": "number", "score_range": [0, 10]}]},
    ]
    # 模型输出在 d1 后多了一个 }，严格 JSON 只能解析出 d1；兜底按字段名提取 d2
    text = '{"d1.score": 8, "d1.reason": "ok"}, "d2.score": 7}'
    values, errors, ok = parse_annotations(text, dims)
    assert ok and not errors
    assert values["d1.score"] == 8 and values["d1.reason"] == "ok" and values["d2.score"] == 7

    values, errors, ok = parse_annotations("完全不是 JSON", dims)
    assert not ok and "_json" in errors


async def test_delete_execution_cascades_reports(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"], "simulated": True,
    })).json()

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    await wait_until(done, timeout=20)
    report = (await client.post(f"/api/executions/{exe['id']}/reports", json={"metric_config": {"metrics": [{"field": "quality.score", "agg": "mean"}]}})).json()

    r = await client.delete(f"/api/executions/{exe['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] and r.json()["reports_deleted"] == 1
    assert (await client.get(f"/api/executions/{exe['id']}")).status_code == 404
    assert (await client.get(f"/api/eval-reports/{report['id']}")).status_code == 404
    assert (await client.get(f"/api/projects/{pid}/executions")).json() == []


async def test_delete_active_execution_rejected(client, monkeypatch):
    async def _noop(*a, **k):
        return None

    monkeypatch.setattr("app.routes_eval.execute_execution", _noop)
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"], "simulated": True,
    })).json()
    r = await client.delete(f"/api/executions/{exe['id']}")
    assert r.status_code == 409


def test_parse_annotations_recovers_missing_dimension_prefix():
    from app.eval.structured import parse_annotations

    dims = [
        {"id": "d1", "name": "D1", "fields": [{"key": "score", "type": "number", "score_range": [0, 10]}, {"key": "reason", "type": "string"}]},
        {"id": "d2", "name": "D2", "fields": [{"key": "score_title", "type": "number", "score_range": [0, 10]}, {"key": "reason", "type": "string"}]},
    ]
    # 模型把 d2.reason 误写成裸键 reason（d1.reason 已正确返回）→ 唯一匹配兜底补回
    text = '{"d1.score": 4, "d1.reason": "r1", "d2.score_title": 7, "reason": "r2"}'
    values, errors, ok = parse_annotations(text, dims)
    assert ok and not errors
    assert values["d2.reason"] == "r2" and values["d1.reason"] == "r1" and values["d2.score_title"] == 7


async def _simulated_execution(client, pid, table_id, spec_id):
    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table_id, "eval_spec_id": spec_id, "simulated": True,
    })).json()

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    final = await wait_until(done, timeout=20)
    assert final["status"] == "succeeded", final
    return final


async def test_inspection_flow_scores_and_report(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)  # q1,q2,q3
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = await _simulated_execution(client, pid, table["id"], spec["id"])
    eid = exe["id"]

    # 抽样全部 3 条
    r = await client.post(f"/api/executions/{eid}/inspection", json={"ratio": 1.0, "name": "全量抽检", "seed": 42})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["meta"]["sample_size"] == 3 and body["meta"]["status"] == "in_progress"
    assert body["counters"]["pending"] == 3 and body["counters"]["reviewed"] == 0

    items = (await client.get(f"/api/executions/{eid}/inspection/items")).json()
    assert items["total"] == 3
    ids = [it["sample_id"] for it in items["items"]]
    assert all(it["inspection.verdict"] == "pending" for it in items["items"])

    # 逐条打分：正确 / 部份正确 / 错误
    for sid, verdict in zip(ids, ["correct", "partial", "wrong"]):
        r = await client.patch(f"/api/executions/{eid}/inspection/items/{sid}", json={"verdict": verdict, "note": f"备注{sid}"})
        assert r.status_code == 200, r.text
    final = r.json()
    assert final["meta"]["status"] == "completed"
    assert final["counters"] == {"sample_size": 3, "reviewed": 3, "correct": 1, "partial": 1, "wrong": 1, "pending": 0}
    summary = final["summary"]
    assert abs(summary["correct_rate"] - 1 / 3) < 1e-9
    assert abs(summary["weighted_rate"] - 0.5) < 1e-9

    # 宽表已写入 inspection.* 列
    rows = (await client.get(f"/api/executions/{eid}/wide-rows")).json()["items"]
    assert all("inspection.verdict" in row and "inspection.score" in row for row in rows)

    # 报告含人工抽检段与 JSON inspection
    report = (await client.post(f"/api/executions/{eid}/reports", json={"metric_config": {"metrics": [{"field": "quality.score", "agg": "mean"}]}})).json()
    assert "## 人工抽检" in report["markdown"]
    assert "严格正确率" in report["markdown"] and "加权正确率" in report["markdown"]
    json_resp = await client.get(f"/api/eval-reports/{report['id']}/download", params={"format": "json"})
    assert json_resp.json()["inspection"]["reviewed"] == 3


async def test_inspection_sampling_recreate_and_delete(client):
    proj = await _project(client)
    pid = proj["id"]
    big = "sample_id,question,answer\n" + "\n".join(f"s{i},q{i},a{i}" for i in range(10))
    table = (await client.post(f"/api/projects/{pid}/eval-tables", data={"name": "大表"},
                               files={"file": ("big.csv", big.encode(), "text/csv")})).json()
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = await _simulated_execution(client, pid, table["id"], spec["id"])
    eid = exe["id"]

    r = await client.post(f"/api/executions/{eid}/inspection", json={"ratio": 0.3, "seed": 7})
    assert r.status_code == 201, r.text
    assert r.json()["meta"]["sample_size"] == 3  # round(10*0.3)
    # 已有抽检 → 拒绝重建
    assert (await client.post(f"/api/executions/{eid}/inspection", json={"ratio": 0.5})).status_code == 409
    # 复现性：相同种子抽样一致
    sampled = sorted(r.json()["meta"]["sampled_ids"])

    # 删除 → 宽表清列、sidecar 移除
    assert (await client.delete(f"/api/executions/{eid}/inspection")).json()["deleted"]
    assert (await client.get(f"/api/executions/{eid}/inspection")).json()["exists"] is False
    rows = (await client.get(f"/api/executions/{eid}/wide-rows")).json()["items"]
    assert all("inspection.verdict" not in row for row in rows)

    # 重建相同种子 → 抽样集合一致
    again = (await client.post(f"/api/executions/{eid}/inspection", json={"ratio": 0.3, "seed": 7})).json()
    assert sorted(again["meta"]["sampled_ids"]) == sampled


async def test_inspection_score_validation(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = await _simulated_execution(client, pid, table["id"], spec["id"])
    eid = exe["id"]
    # 未创建抽检时打分 → 404
    assert (await client.patch(f"/api/executions/{eid}/inspection/items/q1", json={"verdict": "correct"})).status_code == 404
    await client.post(f"/api/executions/{eid}/inspection", json={"ratio": 1.0, "seed": 1})
    # 非法判定 → 400
    assert (await client.patch(f"/api/executions/{eid}/inspection/items/q1", json={"verdict": "bad"})).status_code == 400
    # 未抽中样本（此处全抽中，改用不存在 id）→ 400
    assert (await client.patch(f"/api/executions/{eid}/inspection/items/nope", json={"verdict": "correct"})).status_code == 400


async def _create_cursor_agent(client):
    r = await client.post("/api/agents", json={"name": "Cursor", "kind": "acp", "command": "cursor-agent", "args": ["acp"]})
    assert r.status_code in (200, 201), r.text
    return r.json()


class FakeAnnotateClient:
    clients: list = []

    def __init__(self, **kwargs):
        self.options = kwargs
        self.alive = False
        self.proc = None
        self.auth_methods = []
        self.sessions = []
        type(self).clients.append(self)

    async def start(self):
        self.alive = True

    async def initialize(self):
        return {"agentInfo": {"name": "fake"}, "authMethods": []}

    async def new_session(self, cwd):
        session_id = f"fake-ann-{id(self)}-{len(self.sessions)}"
        self.sessions.append(session_id)
        return {"sessionId": session_id, "modes": {"availableModes": []}}

    async def set_mode(self, *args):
        pass

    async def prompt(self, session_id, prompt):
        await self.options["on_update"]({"sessionId": session_id, "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": '{"quality.score": 7, "verdict.label": "PASS"}'}}})
        return {"stopReason": "end_turn"}

    async def cancel(self, session_id):
        pass

    async def close(self):
        self.alive = False


async def test_high_concurrency_exceeding_old_pool_limit_completes(client, monkeypatch):
    from app.acp.judge import judge_pool

    await judge_pool.close_all()
    judge_pool.open()
    FakeAnnotateClient.clients = []
    monkeypatch.setattr("app.acp.judge.AcpClient", FakeAnnotateClient)
    proj = await _project(client)
    pid = proj["id"]
    csv = "sample_id,question,answer\n" + "\n".join(f"s{i},q{i},a{i}" for i in range(8))
    table = (await client.post(f"/api/projects/{pid}/eval-tables", data={"name": "并发表"},
                               files={"file": ("c.csv", csv.encode(), "text/csv")})).json()
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"],
        "simulated": False, "concurrency": 8,
    })).json()

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    final = await wait_until(done, timeout=30)
    await judge_pool.close_all()
    judge_pool.open()
    assert final["status"] == "succeeded", final
    assert final["processed"] == 8 and final["succeeded"] == 8 and final["failed"] == 0


async def test_agent_dedup_normalizes_cursor_version_paths(client):
    from app.acp.discovery import canonical_command

    assert canonical_command("/opt/cursor-agent/versions/v1/cursor-agent", {}) == "cursor-agent"
    assert canonical_command("/opt/cursor-agent/versions/v2/cursor-agent", {}) == "cursor-agent"
    assert canonical_command("qoder", {}) == "qoder"

    v1 = (await client.post("/api/agents", json={"name": "CursorVer", "kind": "acp", "command": "/opt/cursor-agent/versions/v1/cursor-agent", "args": ["acp"]})).json()
    v2 = (await client.post("/api/agents", json={"name": "CursorVer", "kind": "acp", "command": "/opt/cursor-agent/versions/v2/cursor-agent", "args": ["acp"]})).json()
    assert v1["id"] == v2["id"]  # 版本路径不同仍复用同一配置
    assert v2["command"] == "/opt/cursor-agent/versions/v2/cursor-agent"  # 刷新到当前路径
    # 非 cursor 命令仍按精确路径去重
    a1 = (await client.post("/api/agents", json={"name": "Other", "kind": "acp", "command": "/opt/other-v1", "args": ["acp"]})).json()
    a2 = (await client.post("/api/agents", json={"name": "Other", "kind": "acp", "command": "/opt/other-v2", "args": ["acp"]})).json()
    assert a1["id"] != a2["id"]


async def test_execution_agent_profile_id_selection(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    cursor = await _create_cursor_agent(client)

    exe = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"],
        "simulated": True, "agent_profile_id": cursor["id"],
    })).json()
    assert exe["agent_profile_id"] == cursor["id"]

    # 缺省 → qoder
    exe2 = (await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"], "simulated": True,
    })).json()
    assert exe2["agent_profile_id"] == "qoder"

    # 未知 agent → 404
    r = await client.post("/api/executions", json={
        "project_id": pid, "eval_table_id": table["id"], "eval_spec_id": spec["id"],
        "simulated": True, "agent_profile_id": "agt_nonexistent",
    })
    assert r.status_code == 404


async def test_agent_models_endpoint_per_agent(client, monkeypatch):
    cursor = await _create_cursor_agent(client)

    class FakeProc:
        def __init__(self, stdout):
            self._stdout = stdout

        async def communicate(self):
            return self._stdout, b""

    calls = []

    async def fake_exec(command, *args, **kwargs):
        calls.append((command, args))
        if "cursor-agent" in str(command):
            return FakeProc(b"Available models\n\nauto - Auto (default)\ncomposer-2.5 - Composer 2.5\nTip: use --model\n")
        return FakeProc(b"MODEL\nAuto\n\xe6\x97\x97\xe8\x88\xb0\xef\xbc\x88Ultra\xef\xbc\x89\n")

    monkeypatch.setattr("asyncio.create_subprocess_exec", fake_exec)

    cur = (await client.get(f"/api/agents/{cursor['id']}/models")).json()
    assert cur["models"] == ["auto", "composer-2.5"]
    qod = (await client.get("/api/agents/qoder/models")).json()
    assert qod["models"] == ["Auto", "旗舰（Ultra）"]
    # 缓存命中：再次请求不新增 subprocess 调用
    n = len(calls)
    await client.get(f"/api/agents/{cursor['id']}/models")
    assert len(calls) == n


async def test_spec_and_report_pass_agent_profile_id(client, monkeypatch):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    cursor = await _create_cursor_agent(client)
    exe = await _simulated_execution(client, pid, table["id"], spec["id"])

    seen = {}

    async def fake_generate_spec(description, columns, model=None, agent_profile_id=None):
        seen["spec"] = agent_profile_id
        return {"name": "草稿", "rules": "", "dimensions": _spec_body()["dimensions"], "input_columns": []}

    async def fake_generate_ai_report(rows, spec, counters, **kwargs):
        seen["report"] = kwargs.get("agent_profile_id")
        return {"metric_config": {"metrics": []}, "metrics": {"total_rows": len(rows), "filtered_rows": len(rows), "overall": [], "groups": {}}, "markdown": "# 报告", "template": "comprehensive"}

    monkeypatch.setattr("app.routes_eval.spec_service.generate_spec_draft", fake_generate_spec)
    monkeypatch.setattr("app.routes_eval.generate_ai_report", fake_generate_ai_report)

    r = await client.post("/api/eval-specs/generate", json={"project_id": pid, "description": "评质量", "agent_profile_id": cursor["id"]})
    assert r.status_code == 200, r.text
    assert seen["spec"] == cursor["id"]

    # 报告缺省沿用执行的 agent（此处执行为 qoder）
    r = await client.post(f"/api/executions/{exe['id']}/ai-report", json={"template": "comprehensive"})
    assert r.status_code == 201, r.text
    assert seen["report"] == "qoder"
    # 显式指定 cursor
    r = await client.post(f"/api/executions/{exe['id']}/ai-report", json={"template": "comprehensive", "agent_profile_id": cursor["id"]})
    assert r.status_code == 201, r.text
    assert seen["report"] == cursor["id"]