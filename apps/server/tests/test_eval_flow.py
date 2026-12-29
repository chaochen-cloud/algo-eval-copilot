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