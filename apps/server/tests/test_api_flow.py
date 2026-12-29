from __future__ import annotations

import io
import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from .conftest import wait_until


async def upload_mixed_dataset(client, project, rows, **kwargs):
    return await client.post("/api/datasets", data={"project_id": project["id"], "name": "混合评估集", "reference_policy": "optional", **kwargs},
                             files={"file": ("data.json", json.dumps(rows), "application/json")})


async def wait_annotation(client, job_id, timeout=10.0):
    async def done():
        data = (await client.get(f"/api/annotations/{job_id}")).json()
        return data if data["status"] in ("ready", "failed") else None

    return await wait_until(done, timeout=timeout)


async def create_annotation_job(client, project, dataset, result_set_id=None, *, annotator="agent", name="标注作业", rubric="按清晰度评分"):
    response = await client.post("/api/annotations", json={
        "project_id": project["id"], "dataset_id": dataset["id"], "name": name,
        "annotator_type": annotator, "rubric": rubric, "rule_version": "v1",
        "min_score": 0, "max_score": 10, "pass_threshold": 7, "source_result_set_id": result_set_id,
    })
    assert response.status_code == 201, response.text
    return response.json()


async def run_agent_annotation(client, project, dataset, result_set_id, **kwargs):
    job = await create_annotation_job(client, project, dataset, result_set_id, annotator="agent", **kwargs)
    assert (await client.post(f"/api/annotations/{job['id']}/run")).status_code == 200
    job = await wait_annotation(client, job["id"])
    assert job["status"] == "ready", job
    return job, job["revisions"][-1]["result_set_id"]


async def test_combination_workflow_revision_and_atomic_human_import(client, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from app.acp.judge import QoderJudge

    score = AsyncMock(return_value={"s2": {"text": '{"score": 8, "reason": "清楚"}'}, "s3": {"error": "模拟超时"}})
    monkeypatch.setattr(QoderJudge, "from_database", lambda: type("Judge", (), {"score": score})())
    project = await create_project(client, "generation", "组合评估")
    rows = [{"sample_id": "s1", "label": "ok", "topic": "web"},
            {"sample_id": "s2", "input": {"question": "解释一下"}, "topic": "web", "private": "NO_JUDGE"},
            {"sample_id": "s3", "input": {"question": "另一个"}, "topic": "app"}]
    dataset_response = await upload_mixed_dataset(client, project, rows)
    assert dataset_response.status_code == 201, dataset_response.text
    dataset = dataset_response.json()
    assert dataset["reference_policy"] == "optional"
    result = await upload_structured_result(client, project, dataset, [{"sample_id": key, "prediction": value} for key, value in (("s1", "ok"), ("s2", "yes"), ("s3", "no"))])
    payload = {"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "slice_fields": ["topic"]}
    assert (await client.post("/api/runs", json={**payload, "metric_specs": [{"type": "generation"}], "annotation_jobs": ["ann_missing"]})).status_code == 400
    agent_job, _ = await run_agent_annotation(client, project, dataset, result["id"], name="Judge 标注")
    human_job = await create_annotation_job(client, project, dataset, annotator="human", name="人工复核")
    response = await client.post("/api/runs", json={**payload, "annotation_jobs": [agent_job["id"], human_job["id"]]})
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed", run
    assert "primary_metric" not in run["summary"] and run["metrics"] == {}
    assert run["summary"]["annotation_jobs"] == [agent_job["id"], human_job["id"]]
    agent, human = run["metric_results"]
    assert agent["id"] == agent_job["id"]
    assert agent["metrics"]["mean_score"] == 8 and agent["denominators"]["mean_score"] == 1
    assert agent["counts"]["scored"] == 1 and agent["counts"]["failed"] == 2
    assert human["counts"] == {"total": 3, "applicable": 3, "scored": 0, "pending": 3, "failed": 0, "not_applicable": 0}
    score.assert_awaited_once()
    sent = score.await_args.args[0]
    s2_payload = next(item for item in sent if item["key"] == "s2")
    assert s2_payload == {"key": "s2", "rule_only": True, "input": {"question": "解释一下"}, "prediction": "yes"}
    assert "NO_JUDGE" not in str(sent) and all("references" not in item for item in sent)
    assert (await client.get(f"/api/runs/{run['id']}/compare")).status_code == 400
    old_report = (await client.post("/api/reports", json={"project_id": project["id"], "run_id": run["id"]})).json()
    old_bundle = (await client.get(old_report["download_url"])).content
    assert "待评" in old_report["markdown"] and "修订 **1**" in old_report["markdown"]
    async def upload(items, revision=1, name="human.json"):
        data = json.dumps(items) if not isinstance(items, str) else items
        return await client.post(f"/api/runs/{run['id']}/human-scores", data={"expected_revision": revision}, files={"file": (name, data, "text/plain")})
    good = {"sample_id": "s1", "dimension_id": human_job["id"], "score": 7, "reason": "准确", "reviewer": "评审 A"}
    for bad in ({**good, "sample_id": "nope"}, {**good, "dimension_id": agent_job["id"]}, {**good, "score": True}, {**good, "score": "NaN"}, {**good, "score": 11}, good):
        assert (await upload([good, bad])).status_code == 400
    assert (await client.get(f"/api/runs/{run['id']}")).json()["summary"]["combination"]["revision"] == 1
    failed = {"sample_id": "s3", "dimension_id": human_job["id"], "status": "failed", "reason": "人工无法判断"}
    updated_response = await upload([good, failed])
    assert updated_response.status_code == 200, updated_response.text
    updated = updated_response.json()
    assert updated["summary"]["combination"]["revision"] == 2
    assert updated["metric_results"][0] == run["metric_results"][0]
    human = updated["metric_results"][1]
    assert human["counts"] == {"total": 3, "applicable": 3, "scored": 1, "pending": 1, "failed": 1, "not_applicable": 0}
    assert human["metrics"] == {"mean_score": 7, "pass_rate": 1}
    web = next(value for value in updated["slices"]["topic"]["values"] if value["value"] == "web")
    assert web["dimensions"][1]["denominators"]["mean_score"] == 1
    assert (await upload([good, failed])).json()["summary"]["combination"]["revision"] == 2
    assert (await upload([{**good, "score": 9}], 2)).status_code == 400
    proposals = [{**good, "sample_id": "s2", "score": 5}, {**good, "sample_id": "s3", "score": 9}]
    attempts = await asyncio.gather(*(upload([item], 2) for item in proposals))
    assert sorted(response.status_code for response in attempts) == [200, 409]
    latest_response = next(response for response in attempts if response.status_code == 200)
    latest = latest_response.json()
    assert latest["summary"]["combination"]["revision"] == 3
    assert (await client.get(old_report["download_url"])).content == old_bundle
    new_report = (await client.get(f"/api/reports/{latest['summary']['combination']['report_id']}")).json()
    assert "修订 **3**" in new_report["markdown"]
    archive = zipfile.ZipFile(io.BytesIO((await client.get(new_report["download_url"])).content))
    exported = [json.loads(line) for line in archive.read("candidate_samples.jsonl").splitlines()]
    assert exported[0]["dimensions"][human_job["id"]]["reviewer"] == "评审 A"
    assert json.loads(archive.read("report.json"))["run"]["summary"]["combination"]["revision"] == 3
    score.assert_awaited_once()


async def test_human_only_run_with_no_label_column_and_csv_backfill(client):
    project = await create_project(client, "generation", "全待评")
    response = await upload_mixed_dataset(client, project, [{"sample_id": "s1"}])
    assert response.status_code == 201, response.text
    dataset = response.json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "答案"}])
    job = await create_annotation_job(client, project, dataset, annotator="human", name="清晰度")
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "annotation_jobs": [job["id"]]})
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed" and run["metric_results"][0]["counts"]["pending"] == 1
    exported = await client.post("/api/reports", json={"project_id": project["id"], "run_id": run["id"]})
    assert exported.status_code == 201
    response = await client.post(f"/api/runs/{run['id']}/human-scores", data={"expected_revision": 1}, files={"file": ("review.csv", f"sample_id,dimension_id,score\ns1,{job['id']},0\n", "text/csv")})
    assert response.status_code == 200, response.text
    assert response.json()["metric_results"][0]["metrics"]["mean_score"] == 0


async def test_report_threshold_override_recomputes_pass_rate_only(client):
    project = await create_project(client, "generation", "报告口径")
    rows = [{"sample_id": "s1", "topic": "web"}, {"sample_id": "s2", "topic": "web"}, {"sample_id": "s3", "topic": "app"}]
    dataset = (await upload_mixed_dataset(client, project, rows)).json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": sid, "prediction": f"p{sid}"} for sid in ("s1", "s2", "s3")])
    job = await create_annotation_job(client, project, dataset, annotator="human", name="人工评审")
    no_threshold = await client.post("/api/annotations", json={
        "project_id": project["id"], "dataset_id": dataset["id"], "name": "无阈值列",
        "annotator_type": "human", "rubric": "按清晰度评分", "rule_version": "v1", "min_score": 0, "max_score": 10, "pass_threshold": None,
    })
    assert no_threshold.status_code == 201, no_threshold.text
    no_threshold_id = no_threshold.json()["id"]
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"],
                                                   "annotation_jobs": [job["id"], no_threshold_id], "slice_fields": ["topic"]})
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    items = [{"sample_id": sid, "dimension_id": job["id"], "score": score} for sid, score in (("s1", 8), ("s2", 7), ("s3", 9))]
    items.append({"sample_id": "s1", "dimension_id": no_threshold_id, "score": 5})
    response = await client.post(f"/api/runs/{run['id']}/human-scores", data={"expected_revision": 1},
                                 files={"file": ("s.json", json.dumps(items), "application/json")})
    assert response.status_code == 200, response.text
    run = response.json()
    stored, stored_none = run["metric_results"]
    assert stored["metrics"]["pass_rate"] == 1 and stored["metrics"]["mean_score"] == 8
    assert "pass_rate" not in stored_none["metrics"] and stored_none["metrics"]["mean_score"] == 5

    base = {"project_id": project["id"], "run_id": run["id"]}
    plain = (await client.post("/api/reports", json=base)).json()
    config = {"thresholds": {job["id"]: 8, no_threshold_id: 4}}
    overridden = (await client.post("/api/reports", json={**base, "config": config})).json()
    assert "阈值覆盖" in overridden["markdown"] and "阈值覆盖" not in plain["markdown"]
    assert "0.6667" in overridden["markdown"] and "0.6667" not in plain["markdown"]
    assert "0.5000" in overridden["markdown"] and "0.5000" not in plain["markdown"]
    assert "8.0000" in overridden["markdown"]
    again = (await client.post("/api/reports", json={**base, "config": config})).json()
    assert again["markdown"] == overridden["markdown"]
    unchanged = (await client.get(f"/api/runs/{run['id']}")).json()
    assert unchanged["metric_results"][0]["metrics"]["pass_rate"] == 1
    assert "pass_rate" not in unchanged["metric_results"][1]["metrics"]

    for bad in ({job["id"]: 11}, {job["id"]: True}, {"nope": 8}, "x"):
        response = await client.post("/api/reports", json={**base, "config": {"thresholds": bad}})
        assert response.status_code == 400, bad
    other = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "annotation_jobs": [job["id"]]})
    other_run = await wait_run(client, other.json()["id"])
    response = await client.post("/api/reports", json={"project_id": project["id"], "kind": "comparison", "run_id": run["id"], "baseline_run_id": other_run["id"], "config": config})
    assert response.status_code == 400 and "对比报告" in response.json()["detail"]


def test_existing_sqlite_dataset_migration_is_idempotent(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text
    from app import db
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    monkeypatch.setattr(db, "engine", engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE datasets(id VARCHAR PRIMARY KEY)"))
        connection.execute(text("INSERT INTO datasets VALUES ('keep')"))
        connection.execute(text("CREATE TABLE projects(id VARCHAR PRIMARY KEY)"))
        connection.execute(text("INSERT INTO projects VALUES ('keep-prj')"))
    db.init_db()
    db.init_db()
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id,reference_policy FROM datasets")).one() == ("keep", "required")
        assert connection.execute(text("SELECT id,combination_defaults FROM projects")).one() == ("keep-prj", "[]")
    engine.dispose()



async def create_project(client, task_type="classification", name="测试项目", **extra):
    resp = await client.post(
        "/api/projects",
        json={
            "name": name,
            "task_type": task_type,
            "metric_specs": [],
            "slice_fields": [],
            **extra,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


CSV_DATA = "sample_id,text,label,channel\ns1,hello,a,app\ns2,world,b,app\ns3,foo,a,web\ns4,bar,b,web\n"


async def upload_csv_dataset(client, project_id):
    resp = await client.post(
        "/api/datasets",
        data={
            "project_id": project_id,
            "name": "分类测试集",
            "sample_id_field": "sample_id",
            "label_field": "label",
            "metadata_fields": "channel,text",
        },
        files={"file": ("data.csv", CSV_DATA.encode("utf-8"), "text/csv")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_result_set_rename(client):
    project = await create_project(client)
    dataset = await upload_csv_dataset(client, project["id"])
    rows = [{"sample_id": f"s{i}", "prediction": "a"} for i in range(1, 5)]
    result = await upload_result(client, project["id"], dataset["id"], rows)
    resp = await client.patch(f"/api/results/{result['id']}", json={"name": "  改名后的结果集  "})
    assert resp.status_code == 200, resp.text
    renamed = resp.json()
    assert renamed["name"] == "改名后的结果集"
    assert renamed["row_count"] == result["row_count"]
    assert renamed["summary"] == result["summary"]
    assert (await client.get(f"/api/results/{result['id']}")).json()["name"] == "改名后的结果集"
    assert (await client.patch(f"/api/results/{result['id']}", json={"name": "   "})).status_code == 400
    assert (await client.patch("/api/results/rs_missing", json={"name": "x"})).status_code == 404


async def test_dataset_rename(client):
    project = await create_project(client)
    dataset = await upload_csv_dataset(client, project["id"])
    resp = await client.patch(f"/api/datasets/{dataset['id']}", json={"name": "  改名后的种子  "})
    assert resp.status_code == 200, resp.text
    renamed = resp.json()
    assert renamed["name"] == "改名后的种子"
    assert renamed["checksum"] == dataset["checksum"]
    assert renamed["row_count"] == dataset["row_count"]
    assert (await client.get(f"/api/datasets/{dataset['id']}")).json()["name"] == "改名后的种子"
    assert (await client.patch(f"/api/datasets/{dataset['id']}", json={"name": "   "})).status_code == 400
    assert (await client.patch("/api/datasets/ds_missing", json={"name": "x"})).status_code == 404


async def upload_result(client, project_id, dataset_id, rows, name="预测结果"):
    body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    resp = await client.post(
        "/api/results/upload",
        data={
            "project_id": project_id,
            "dataset_id": dataset_id,
            "name": name,
            "task_type": "classification",
            "sample_id_field": "sample_id",
            "value_field": "prediction",
        },
        files={"file": ("pred.jsonl", body.encode("utf-8"), "application/jsonl")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def wait_run(client, run_id, timeout=10.0):
    async def done():
        r = await client.get(f"/api/runs/{run_id}")
        data = r.json()
        return data if data["status"] in ("completed", "failed") else None

    return await wait_until(done, timeout=timeout)


async def wait_result(client, result_id, timeout=15.0):
    async def done():
        r = await client.get(f"/api/results/{result_id}")
        data = r.json()
        return data if data["status"] in ("ready", "failed") else None

    return await wait_until(done, timeout=timeout)


async def upload_structured_dataset(client, project_id, rows):
    response = await client.post("/api/datasets", data={"project_id": project_id, "name": "结构化测试集", "metadata_fields": "topic"}, files={"file": ("data.jsonl", ("\n".join(json.dumps(row) for row in rows)).encode(), "application/jsonl")})
    assert response.status_code == 201, response.text
    return response.json()


async def upload_structured_result(client, project, dataset, rows):
    response = await client.post("/api/results/upload", data={"project_id": project["id"], "dataset_id": dataset["id"], "task_type": project["task_type"], "name": "离线结果"}, files={"file": ("results.jsonl", ("\n".join(json.dumps(row) for row in rows)).encode(), "application/jsonl")})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("task", ["rag", "agent"])
async def test_structured_evaluation_import_samples_comparison_and_report(client, task, monkeypatch):
    from app.acp.judge import QoderJudge
    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("离线指标不得调用模型")))
    specs = [{"type": "rag_retrieval", "params": {"k_values": [1]}}] if task == "rag" else [{"type": "agent_success"}, {"type": "agent_tools"}]
    project = await create_project(client, task, "结构化闭环", metric_specs=specs)
    label = {"relevant_ids": ["d1"]} if task == "rag" else {"checks": [{"path": "/ok", "op": "eq", "value": True}], "expected_tool_calls": [{"name": "lookup", "arguments": {"id": 1}}]}
    inputs = {"question": "问题"} if task == "rag" else {"goal": "目标"}
    dataset = await upload_structured_dataset(client, project["id"], [{"sample_id": str(index), "input": inputs, "label": label, "topic": "测试"} for index in range(3)])
    success = {"retrieved_contexts": [{"id": "d1", "text": "evidence"}], "answer": "answer"} if task == "rag" else {"status": "completed", "final_state": {"ok": True}, "tool_calls": [{"name": "lookup", "arguments": {"id": 1}, "status": "completed", "result": {"ok": True}}]}
    failure = {"retrieved_contexts": [], "answer": "answer"} if task == "rag" else {"status": "timeout", "tool_calls": []}
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "0", "prediction": success}, {"sample_id": "1", "prediction": failure}])
    preview = (await client.get(f"/api/results/{result['id']}/preview")).json()
    assert preview["items"][0]["prediction"] == success
    runs = []
    for index in range(2):
        response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "metric_specs": specs, "slice_fields": ["topic"]})
        assert response.status_code == 201, response.text
        runs.append(await wait_run(client, response.json()["id"]))
    run = runs[-1]
    assert run["status"] == "completed", run
    metric = "rag_recall@1" if task == "rag" else "agent_success"
    assert run["metrics"][metric] == pytest.approx(1 / 3)
    assert run["summary"]["paired"] == 2 and run["summary"]["evaluated"] == 3 and run["summary"]["missing"] == 1
    assert run["slices"]["topic"]["values"][0]["metrics"][metric] == pytest.approx(1 / 3)
    samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()
    assert samples["total"] == 3 and samples["items"][0]["input"] == inputs
    assert samples["items"][0]["prediction"] == success and samples["items"][0]["details"]
    assert samples["items"][2]["error"] == "缺失预测结果"
    comparison = await client.get(f"/api/runs/{run['id']}/compare", params={"baseline": runs[0]["id"]})
    assert comparison.status_code == 200 and comparison.json()["sample_outcomes"]["total"] == 3
    if task == "agent":
        assert next(metric for metric in comparison.json()["metrics"] if metric["name"] == "tool_error_rate")["direction"] == "lower"
    report = await client.post("/api/reports", json={"project_id": project["id"], "run_id": run["id"], "kind": "run"})
    assert report.status_code == 201 and "结构化评测说明" in report.json()["markdown"]
    bundle = zipfile.ZipFile(io.BytesIO((await client.get(report.json()["download_url"])).content))
    exported = json.loads(bundle.read("candidate_samples.jsonl").decode().splitlines()[0])
    assert exported["prediction"] == success and exported["input"] == inputs and exported["details"]


async def test_agent_all_missing_or_invalid_results_still_produce_zero_success(client):
    project = await create_project(client, "agent", "全失败", metric_specs=[{"type": "agent_success"}])
    dataset = await upload_structured_dataset(client, project["id"], [{"sample_id": "missing", "input": {"goal": "目标"}, "label": {"checks": [{"path": "/ok", "op": "exists"}]}, "topic": "测试"}, {"sample_id": "invalid", "input": {"goal": "目标"}, "label": {"checks": [{"path": "/ok", "op": "exists"}]}, "topic": "测试"}])
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "invalid", "prediction": "I completed everything"}])
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "metric_specs": [{"type": "agent_success"}]})
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed" and run["metrics"]["agent_success"] == 0
    assert run["summary"]["paired"] == 0 and run["summary"]["missing"] == run["summary"]["invalid"] == 1


@pytest.mark.parametrize("provider", ["command", "http"])
async def test_agent_rejects_online_result_sources(client, provider):
    project = await create_project(client, "agent", "离线限制")
    dataset = await upload_structured_dataset(client, project["id"], [{"sample_id": "a", "input": {"goal": "目标"}, "label": {"checks": [{"path": "", "op": "exists"}]}, "topic": "测试"}])
    response = await client.post("/api/results", json={"project_id": project["id"], "dataset_id": dataset["id"], "task_type": "agent", "name": "禁止执行", "provider_type": provider, "provider_config": {"command": "must-not-run", "url": "http://127.0.0.1:9"}})
    assert response.status_code == 400 and "离线" in response.json()["detail"]


async def test_agent_cannot_run_a_forged_online_result(client):
    from app.db import SessionLocal
    from app.models import ResultSet
    project = await create_project(client, "agent", "运行入口限制")
    dataset = await upload_structured_dataset(client, project["id"], [{"sample_id": "a", "input": {"goal": "goal"}, "label": {"checks": [{"path": "/ok", "op": "exists"}]}, "topic": "test"}])
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "a", "prediction": {"status": "completed", "final_state": {"ok": True}, "tool_calls": []}}])
    with SessionLocal() as db:
        db.get(ResultSet, result["id"]).provider_type = "command"
        db.commit()
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "metric_specs": [{"type": "agent_success"}]})
    assert response.status_code == 400 and "离线" in response.json()["detail"]


async def test_structured_dataset_rejects_executable_success_rules(client):
    project = await create_project(client, "agent", "规则校验")
    response = await client.post("/api/datasets", data={"project_id": project["id"], "name": "错误规则"}, files={"file": ("data.jsonl", json.dumps({"sample_id": "a", "input": {"goal": "goal"}, "label": {"checks": [{"path": "/x", "op": "exec", "value": "command"}]}}).encode(), "application/jsonl")})
    assert response.status_code == 400 and "eq / exists" in response.json()["detail"]


async def test_full_eval_flow_and_report(client):
    project = await create_project(client, name="闭环测试项目")
    pid = project["id"]

    dataset = await upload_csv_dataset(client, pid)
    assert dataset["row_count"] == 4
    assert set(dataset["fields"]) == {"sample_id", "text", "label", "channel"}
    assert dataset["metadata_available"] == ["channel", "text"]

    preview = await client.get(f"/api/datasets/{dataset['id']}/preview")
    assert preview.status_code == 200
    assert preview.json()["rows"][0]["sample_id"] == "s1"

    baseline_rs = await upload_result(
        client,
        pid,
        dataset["id"],
        [
            {"sample_id": "s1", "prediction": "a"},
            {"sample_id": "s2", "prediction": "a"},
            {"sample_id": "s3", "prediction": "a"},
            {"sample_id": "s4", "prediction": "b"},
        ],
        name="基线预测",
    )
    assert baseline_rs["status"] == "ready"
    assert baseline_rs["row_count"] == 4
    assert baseline_rs["summary"]["matched"] == 4

    resp = await client.post(
        "/api/runs",
        json={
            "project_id": pid,
            "dataset_id": dataset["id"],
            "result_set_id": baseline_rs["id"],
            "name": "基线运行",
            "metric_specs": [{"type": "classification", "params": {"average": "macro"}}],
            "slice_fields": ["channel"],
        },
    )
    assert resp.status_code == 201, resp.text
    baseline_run = await wait_run(client, resp.json()["id"])
    assert baseline_run["status"] == "completed", baseline_run
    assert baseline_run["metrics"]["accuracy"] == pytest.approx(0.75)
    assert baseline_run["metrics"]["f1"] == pytest.approx((0.8 + 2 / 3) / 2)
    slices = baseline_run["slices"]["channel"]["values"]
    by_value = {row["value"]: row for row in slices}
    assert by_value["app"]["count"] == 2
    assert by_value["app"]["metrics"]["accuracy"] == pytest.approx(0.5)
    assert by_value["web"]["metrics"]["accuracy"] == pytest.approx(1.0)

    samples = await client.get(f"/api/runs/{baseline_run['id']}/samples")
    assert samples.json()["total"] == 4

    # --- command provider: predicts the label from the dataset record, so 100% accuracy
    script = (
        "import json, os\n"
        "rows = [json.loads(line) for line in open(os.environ['EVAL_DATASET_PATH'], encoding='utf-8') if line.strip()]\n"
        "with open(os.environ['EVAL_OUTPUT_PATH'], 'w', encoding='utf-8') as fh:\n"
        "    for row in rows:\n"
        "        fh.write(json.dumps({'sample_id': row['sample_id'], 'prediction': row['record']['label']}, ensure_ascii=False) + '\\n')\n"
    )
    resp = await client.post(
        "/api/results",
        json={
            "project_id": pid,
            "dataset_id": dataset["id"],
            "name": "命令生成预测",
            "task_type": "classification",
            "provider_type": "command",
            "provider_config": {"command": sys.executable, "args": ["-c", script], "timeout_seconds": 30},
        },
    )
    assert resp.status_code == 201, resp.text
    command_rs = await wait_result(client, resp.json()["id"])
    assert command_rs["status"] == "ready", command_rs
    assert command_rs["row_count"] == 4

    resp = await client.post(
        "/api/runs",
        json={
            "project_id": pid,
            "dataset_id": dataset["id"],
            "result_set_id": command_rs["id"],
            "name": "候选运行",
            "metric_specs": [{"type": "classification", "params": {"average": "macro"}}],
            "slice_fields": ["channel"],
        },
    )
    assert resp.status_code == 201, resp.text
    candidate_run = await wait_run(client, resp.json()["id"])
    assert candidate_run["status"] == "completed", candidate_run
    assert candidate_run["metrics"]["accuracy"] == pytest.approx(1.0)

    # --- compare
    cmp_resp = await client.get(
        f"/api/runs/{candidate_run['id']}/compare", params={"baseline": baseline_run["id"]}
    )
    assert cmp_resp.status_code == 200, cmp_resp.text
    comp = cmp_resp.json()
    accuracy = next(m for m in comp["metrics"] if m["name"] == "accuracy")
    assert accuracy["baseline"] == pytest.approx(0.75)
    assert accuracy["candidate"] == pytest.approx(1.0)
    assert accuracy["delta"] == pytest.approx(0.25)
    assert accuracy["verdict"] == "better"
    assert comp["sample_outcomes"]["wins"] == 1
    assert comp["sample_outcomes"]["ties"] == 3
    assert comp["sample_outcomes"]["losses"] == 0
    assert "channel" in comp["slices"]

    # default baseline resolution (latest earlier completed run on the same dataset)
    default_cmp = await client.get(f"/api/runs/{candidate_run['id']}/compare")
    assert default_cmp.status_code == 200
    assert default_cmp.json()["baseline_run"]["id"] == baseline_run["id"]

    # --- run report
    report_resp = await client.post(
        "/api/reports",
        json={"project_id": pid, "kind": "run", "run_id": baseline_run["id"], "title": "基线单测报告"},
    )
    assert report_resp.status_code == 201, report_resp.text
    report = report_resp.json()
    assert "评测报告" in report["markdown"]
    assert "准确率" in report["markdown"]

    # --- comparison report + zip download
    report_resp = await client.post(
        "/api/reports",
        json={
            "project_id": pid,
            "kind": "comparison",
            "run_id": candidate_run["id"],
            "baseline_run_id": baseline_run["id"],
        },
    )
    assert report_resp.status_code == 201, report_resp.text
    report = report_resp.json()
    assert "对比报告" in report["markdown"]
    assert "提升" in report["markdown"]
    assert "样本胜负" in report["markdown"]
    download = await client.get(report["download_url"])
    assert download.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(download.content))
    names = set(zf.namelist())
    assert {"report.md", "report.json", "candidate_samples.jsonl", "baseline_samples.jsonl"} <= names
    bundle = json.loads(zf.read("report.json"))
    assert bundle["comparison"]["sample_outcomes"]["wins"] == 1

    reports = await client.get("/api/reports", params={"run_id": candidate_run["id"]})
    assert len(reports.json()) >= 1

    # invalid comparisons
    wrong_task_project = await create_project(client, task_type="regression", name="回归项目")
    assert wrong_task_project["metric_specs"][0]["type"] == "regression"
    resp = await client.get(f"/api/runs/{candidate_run['id']}/compare", params={"baseline": candidate_run["id"]})
    assert resp.status_code == 400


async def test_http_provider_per_sample(client):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))
            label = payload["record"]["label"]
            body = json.dumps({"prediction": label}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        project = await create_project(client, name="HTTP 结果来源测试")
        pid = project["id"]
        dataset = await upload_csv_dataset(client, pid)
        resp = await client.post(
            "/api/results",
            json={
                "project_id": pid,
                "dataset_id": dataset["id"],
                "name": "HTTP 逐条预测",
                "task_type": "classification",
                "provider_type": "http",
                "provider_config": {
                    "url": f"http://127.0.0.1:{server.server_address[1]}/predict",
                    "mode": "per_sample",
                    "concurrency": 2,
                    "timeout_seconds": 10,
                },
            },
        )
        assert resp.status_code == 201, resp.text
        rs = await wait_result(client, resp.json()["id"])
        assert rs["status"] == "ready", rs
        assert rs["row_count"] == 4
        assert rs["summary"]["matched"] == 4
    finally:
        server.shutdown()
        server.server_close()


async def test_batch_http_and_upload_validation(client):
    project = await create_project(client, name="批量 HTTP 与校验")
    pid = project["id"]
    dataset = await upload_csv_dataset(client, pid)

    # duplicate sample IDs in result upload rejected
    dup_body = '{"sample_id":"s1","prediction":"a"}\n{"sample_id":"s1","prediction":"b"}\n'
    resp = await client.post(
        "/api/results/upload",
        data={
            "project_id": pid,
            "dataset_id": dataset["id"],
            "name": "重复结果",
            "task_type": "classification",
        },
        files={"file": ("dup.jsonl", dup_body.encode(), "application/jsonl")},
    )
    assert resp.status_code == 400
    assert "重复" in resp.json()["detail"]

    # dataset without label column rejected
    resp = await client.post(
        "/api/datasets",
        data={"project_id": pid, "name": "坏数据", "sample_id_field": "sample_id", "label_field": "label"},
        files={"file": ("bad.csv", b"sample_id,text\nx,hi\n", "text/csv")},
    )
    assert resp.status_code == 400

    # batch HTTP provider
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length))
            results = [{"sample_id": s["sample_id"], "prediction": s["label"]} for s in payload["samples"]]
            body = json.dumps({"results": results}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        resp = await client.post(
            "/api/results",
            json={
                "project_id": pid,
                "dataset_id": dataset["id"],
                "name": "HTTP 批量预测",
                "task_type": "classification",
                "provider_type": "http",
                "provider_config": {"url": f"http://127.0.0.1:{server.server_address[1]}/batch", "mode": "batch"},
            },
        )
        rs = await wait_result(client, resp.json()["id"])
        assert rs["status"] == "ready", rs
        assert rs["row_count"] == 4
    finally:
        server.shutdown()
        server.server_close()


async def cleanup_workflow_demo(client):
    projects = (await client.get("/api/projects")).json()
    if any(p["id"] == "demo-workflow" for p in projects):
        confirmation = await deletion_confirmation(client, "demo-workflow")
        response = await client.request("DELETE", "/api/projects/demo-workflow", json=confirmation)
        assert response.status_code == 200, response.text


async def deletion_confirmation(client, project_id):
    response = await client.get(f"/api/projects/{project_id}/deletion-preview")
    assert response.status_code == 200, response.text
    preview = response.json()
    return {
        "confirmed": True,
        "confirm_name": preview["name"],
        "confirmation_token": preview["confirmation_token"],
    }


async def test_project_deletion_requires_confirmation_and_fresh_preview(client):
    project = await create_project(client, name="确认删除校验")
    pid = project["id"]
    confirmation = await deletion_confirmation(client, pid)
    for payload in ({}, {**confirmation, "confirmed": False}, {"confirmed": True, "confirm_name": project["name"]}):
        response = await client.request("DELETE", f"/api/projects/{pid}", json=payload)
        assert response.status_code == 422
        assert (await client.get(f"/api/projects/{pid}")).status_code == 200
    response = await client.request("DELETE", f"/api/projects/{pid}", json={**confirmation, "confirm_name": "不匹配"})
    assert response.status_code == 400
    dataset = await upload_csv_dataset(client, pid)
    response = await client.request("DELETE", f"/api/projects/{pid}", json=confirmation)
    assert response.status_code == 409
    assert "变化" in response.json()["detail"]
    assert (await client.get(f"/api/datasets/{dataset['id']}")).status_code == 200
    confirmation = await deletion_confirmation(client, pid)
    response = await client.request("DELETE", f"/api/projects/{pid}", json=confirmation)
    assert response.status_code == 200, response.text
    assert (await client.get(f"/api/projects/{pid}")).status_code == 404
    assert (await client.request("DELETE", f"/api/projects/{pid}", json=confirmation)).status_code == 404


async def test_deleting_project_removes_associations_files_and_idle_agent_only(client):
    from pathlib import Path
    from sqlalchemy import func, select
    from app import config
    from app.acp.manager import manager
    from app.db import SessionLocal
    from app.events import bus
    from app.models import AgentProfile, Dataset, DemoProject, EvalRun, PermissionRequest, Report, ResultSet, Session, SessionEvent

    demo = (await client.post("/api/demo/workflow")).json()
    pid = demo["project"]["id"]
    response = await client.post("/api/sessions", json={"project_id": pid, "agent_profile_id": "test-agent"})
    assert response.status_code == 201, response.text
    session = response.json()
    sid = session["id"]
    assert session["status"] == "idle"
    with SessionLocal() as db:
        db.add(PermissionRequest(session_id=sid, acp_request_id="test", status="resolved", decision="reject"))
        db.commit()
        paths = [Path(session["workspace_path"])]
        for model, field in ((Dataset, "artifact_path"), (ResultSet, "artifact_path"), (EvalRun, "samples_path"), (Report, "zip_path")):
            paths.extend(Path(getattr(row, field)).parent for row in db.scalars(select(model).where(model.project_id == pid)).all())
        agent_count = db.scalar(select(func.count()).select_from(AgentProfile))
    outside = config.WORKSPACE_DIR / "unrelated-script.py"
    outside.write_text("print('untouched')", encoding="utf-8")
    assert all(path.exists() for path in paths)
    preview = (await client.get(f"/api/projects/{pid}/deletion-preview")).json()
    assert preview["counts"]["datasets"] == 1
    assert preview["counts"]["results"] == 3
    assert preview["counts"]["runs"] == 1
    assert preview["counts"]["reports"] == 1
    assert preview["counts"]["sessions"] == 1
    assert preview["counts"]["permissions"] == 1
    assert preview["counts"]["events"] >= 1
    queue = bus.subscribe(sid)
    response = await client.request("DELETE", f"/api/projects/{pid}", json={
        "confirmed": True, "confirm_name": preview["name"], "confirmation_token": preview["confirmation_token"],
    })
    assert response.status_code == 200, response.text
    assert response.json()["warnings"] == []
    assert all(not path.exists() for path in paths)
    assert outside.exists() and (config.WORKSPACE_DIR / "app.db").exists()
    assert sid not in manager.runtimes
    assert (await queue.get())["type"] == "session.deleted"
    with SessionLocal() as db:
        for model in (Dataset, ResultSet, EvalRun, Report, Session, DemoProject):
            assert db.scalar(select(func.count()).select_from(model).where(model.project_id == pid)) == 0
        for model in (PermissionRequest, SessionEvent):
            assert db.scalar(select(func.count()).select_from(model).where(model.session_id == sid)) == 0
        assert db.scalar(select(func.count()).select_from(AgentProfile)) == agent_count
    assert (await client.get("/api/projects/default")).status_code == 200
    recreated = (await client.post("/api/demo/workflow")).json()
    assert recreated["created"] is True
    assert recreated["run"]["status"] == "completed"
    await cleanup_workflow_demo(client)


@pytest.mark.parametrize("resource,status", [
    ("session", "starting"), ("session", "running"), ("session", "waiting_permission"),
    ("result", "pending"), ("result", "running"), ("run", "queued"), ("run", "running"),
])
async def test_project_with_active_work_cannot_be_deleted(client, resource, status):
    from app.db import SessionLocal
    from app.models import EvalRun, ResultSet, Session

    demo = (await client.post("/api/demo/workflow")).json()
    pid = demo["project"]["id"]
    if resource == "session":
        response = await client.post("/api/sessions", json={"project_id": pid, "agent_profile_id": "test-agent"})
        assert response.status_code == 201
        model, object_id = Session, response.json()["id"]
    elif resource == "result":
        model, object_id = ResultSet, demo["run"]["result_set_id"]
    else:
        model, object_id = EvalRun, demo["run"]["id"]
    with SessionLocal() as db:
        row = db.get(model, object_id)
        old_status = row.status
        row.status = status
        db.commit()
    try:
        preview = (await client.get(f"/api/projects/{pid}/deletion-preview")).json()
        assert preview["can_delete"] is False
        assert preview["blockers"]
        response = await client.request("DELETE", f"/api/projects/{pid}", json={
            "confirmed": True, "confirm_name": preview["name"], "confirmation_token": preview["confirmation_token"],
        })
        assert response.status_code == 409
        assert (await client.get(f"/api/projects/{pid}")).status_code == 200
    finally:
        with SessionLocal() as db:
            db.get(model, object_id).status = old_status
            db.commit()
        await cleanup_workflow_demo(client)


async def test_project_deletion_file_failure_restores_data(client, monkeypatch):
    from pathlib import Path
    from app import config

    demo = (await client.post("/api/demo/workflow")).json()
    pid = demo["project"]["id"]
    confirmation = await deletion_confirmation(client, pid)
    dataset_dir = config.WORKSPACE_DIR / config.DATASETS_DIR / demo["dataset"]["id"]
    results = (await client.get(f"/api/results?project_id={pid}")).json()
    result_dirs = [config.WORKSPACE_DIR / config.RESULTS_DIR / rs["id"] for rs in results]
    original_rename = Path.rename
    moved = 0
    def fail_second_move(path, target):
        nonlocal moved
        if path.parent.name in ("datasets", "results", "runs", "reports", "sessions"):
            moved += 1
            if moved == 2:
                raise PermissionError("test file failure")
        return original_rename(path, target)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail_second_move)
        response = await client.request("DELETE", f"/api/projects/{pid}", json=confirmation)
    assert response.status_code == 500
    assert (await client.get(f"/api/projects/{pid}")).status_code == 200
    assert (await client.get(f"/api/runs/{demo['run']['id']}")).status_code == 200
    assert dataset_dir.exists() and all(path.exists() for path in result_dirs)
    await cleanup_workflow_demo(client)


async def test_project_deletion_commit_failure_restores_files_and_records(client, monkeypatch):
    from pathlib import Path
    from app import config
    from sqlalchemy.orm import Session

    demo = (await client.post("/api/demo/workflow")).json()
    pid = demo["project"]["id"]
    confirmation = await deletion_confirmation(client, pid)
    dataset_dir = config.WORKSPACE_DIR / config.DATASETS_DIR / demo["dataset"]["id"]
    original_commit = Session.commit
    failed = False
    def fail_commit_once(db):
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("test commit failure")
        return original_commit(db)
    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", fail_commit_once)
        response = await client.request("DELETE", f"/api/projects/{pid}", json=confirmation)
    assert response.status_code == 500
    assert dataset_dir.exists() and (dataset_dir / "rows.jsonl").exists()
    assert (await client.get(f"/api/projects/{pid}")).status_code == 200
    assert (await client.get(f"/api/runs/{demo['run']['id']}")).status_code == 200
    reused = (await client.post("/api/demo/workflow")).json()
    assert reused["project"]["id"] == pid and reused["created"] is False
    await cleanup_workflow_demo(client)


async def test_project_deletion_does_not_follow_artifact_symlinks(client):
    from pathlib import Path
    from app import config

    project = await create_project(client, name="符号链接删除测试")
    pid = project["id"]
    dataset = await upload_csv_dataset(client, pid)
    directory = config.WORKSPACE_DIR / config.DATASETS_DIR / dataset["id"]
    saved = directory.with_name(dataset["id"] + "-saved")
    directory.rename(saved)
    directory.symlink_to(saved, target_is_directory=True)
    response = await client.request("DELETE", f"/api/projects/{pid}", json=await deletion_confirmation(client, pid))
    assert response.status_code == 200, response.text
    assert not directory.exists() and not directory.is_symlink()
    assert saved.exists() and (saved / "rows.jsonl").exists()


async def test_report_config_gates_sections_and_filters_metrics(client):
    project = await create_project(client, name="报告配置项目")
    pid = project["id"]
    dataset = await upload_csv_dataset(client, pid)
    rs = await upload_result(
        client, pid, dataset["id"],
        [
            {"sample_id": "s1", "prediction": "a"},
            {"sample_id": "s2", "prediction": "a"},
            {"sample_id": "s3", "prediction": "a"},
            {"sample_id": "s4", "prediction": "b"},
        ],
        name="报告配置预测",
    )
    resp = await client.post("/api/runs", json={
        "project_id": pid, "dataset_id": dataset["id"], "result_set_id": rs["id"],
        "name": "报告配置运行", "metric_specs": [{"type": "classification", "params": {"average": "macro"}}],
        "slice_fields": ["channel"],
    })
    assert resp.status_code == 201, resp.text
    run = await wait_run(client, resp.json()["id"])
    assert run["status"] == "completed", run

    default_report = (await client.post("/api/reports", json={"project_id": pid, "run_id": run["id"]})).json()
    assert "## 基本信息" in default_report["markdown"]
    assert "## 分桶指标" in default_report["markdown"]
    assert "`f1`" in default_report["markdown"]

    cfg = {"sections": {"slices": False, "basic": False}, "metrics": ["accuracy"], "sliceFields": None, "sampleLimit": 5}
    resp = await client.post("/api/reports", json={"project_id": pid, "run_id": run["id"], "config": cfg})
    assert resp.status_code == 201, resp.text
    report = resp.json()
    markdown = report["markdown"]
    assert "## 分桶指标" not in markdown
    assert "## 基本信息" not in markdown
    assert "## 指标总览" in markdown and "`accuracy`" in markdown
    assert "`f1`" not in markdown
    bundle = zipfile.ZipFile(io.BytesIO((await client.get(report["download_url"])).content))
    assert json.loads(bundle.read("report.json"))["meta"]["config"] == cfg
