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


def rule_dimension(ident, method, scope):
    return {"id": ident, "name": ident, "method": method, "scope": scope, "rubric": "按清晰度评分", "rule_version": "v1", "min_score": 0, "max_score": 10, "pass_threshold": 7}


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

    score = AsyncMock(return_value={"unlabeled": {"text": '{"score": 8, "reason": "清楚"}'}, "other": {"error": "模拟超时"}})
    monkeypatch.setattr(QoderJudge, "from_database", lambda: type("Judge", (), {"score": score})())
    project = await create_project(client, "generation", "组合评估")
    rows = [{"sample_id": "labeled", "label": "ok", "topic": "web"},
            {"sample_id": "unlabeled", "input": {"question": "解释一下"}, "topic": "web", "private": "NO_JUDGE"},
            {"sample_id": "other", "input": {"question": "另一个"}, "topic": "web"},
            {"sample_id": "missing", "label": "missing", "topic": "app"},
            {"sample_id": "outside", "label": "skip", "topic": "app"}]
    dataset_response = await upload_mixed_dataset(client, project, rows)
    assert dataset_response.status_code == 201, dataset_response.text
    dataset = dataset_response.json()
    assert dataset["reference_policy"] == "optional"
    result = await upload_structured_result(client, project, dataset, [{"sample_id": key, "prediction": value} for key, value in (("labeled", "ok"), ("unlabeled", "yes"), ("other", "no"), ("outside", "skip"))])
    payload = {"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "slice_fields": ["topic"]}
    assert (await client.post("/api/runs", json={**payload, "metric_specs": [{"type": "generation"}]})).status_code == 400
    _, annotation_source = await run_agent_annotation(client, project, dataset, result["id"], name="Judge 标注")
    dimensions = [
        {"id": "reference", "name": "参考值", "method": "reference", "scope": {"kind": "all"}, "metric": {"type": "generation"}},
        {**rule_dimension("judge", "agent", {"kind": "no_reference"}), "annotation_source": annotation_source},
        rule_dimension("review", "human", {"kind": "metadata", "field": "topic", "value": "web"}),
    ]
    response = await client.post("/api/runs", json={**payload, "combination": {"dimensions": dimensions}})
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed", run
    assert "primary_metric" not in run["summary"] and run["metrics"] == {}
    reference, agent, human = run["metric_results"]
    assert reference["counts"] == {"total": 5, "applicable": 3, "scored": 2, "pending": 0, "failed": 1, "not_applicable": 2}
    assert reference["metrics"]["exact_match"] == 1 and reference["denominators"]["exact_match"] == 2
    assert agent["metrics"]["mean_score"] == 8 and agent["denominators"]["mean_score"] == 1
    assert agent["counts"]["failed"] == 1 and human["counts"]["pending"] == 3
    score.assert_awaited_once()
    sent = score.await_args.args[0]
    unlabeled_payload = next(item for item in sent if item["key"] == "unlabeled")
    assert unlabeled_payload == {"key": "unlabeled", "rule_only": True, "input": {"question": "解释一下"}, "prediction": "yes"}
    assert "NO_JUDGE" not in str(sent) and all("references" not in item for item in sent)
    assert (await client.get(f"/api/runs/{run['id']}/compare")).status_code == 400
    old_report = (await client.post("/api/reports", json={"project_id": project["id"], "run_id": run["id"]})).json()
    old_bundle = (await client.get(old_report["download_url"])).content
    assert "待评" in old_report["markdown"] and "修订 **1**" in old_report["markdown"]
    async def upload(items, revision=1, name="human.json"):
        data = json.dumps(items) if not isinstance(items, str) else items
        return await client.post(f"/api/runs/{run['id']}/human-scores", data={"expected_revision": revision}, files={"file": (name, data, "text/plain")})
    good = {"sample_id": "labeled", "dimension_id": "review", "score": 7, "reason": "准确", "reviewer": "评审 A"}
    for bad in ({**good, "sample_id": "outside"}, {**good, "dimension_id": "judge"}, {**good, "score": True}, {**good, "score": "NaN"}, {**good, "score": 11}, good):
        assert (await upload([good, bad])).status_code == 400
    assert (await client.get(f"/api/runs/{run['id']}")).json()["summary"]["combination"]["revision"] == 1
    failed = {"sample_id": "other", "dimension_id": "review", "status": "failed", "reason": "人工无法判断"}
    updated_response = await upload([good, failed])
    assert updated_response.status_code == 200, updated_response.text
    updated = updated_response.json()
    assert updated["summary"]["combination"]["revision"] == 2
    assert updated["metric_results"][:2] == run["metric_results"][:2]
    human = updated["metric_results"][2]
    assert human["counts"] == {"total": 5, "applicable": 3, "scored": 1, "pending": 1, "failed": 1, "not_applicable": 2}
    assert human["metrics"] == {"mean_score": 7, "pass_rate": 1}
    web = next(value for value in updated["slices"]["topic"]["values"] if value["value"] == "web")
    assert web["dimensions"][2]["denominators"]["mean_score"] == 1
    assert (await upload([good, failed])).json()["summary"]["combination"]["revision"] == 2
    assert (await upload([{**good, "score": 9}], 2)).status_code == 400
    proposals = [{**good, "sample_id": "unlabeled", "score": 5}, {**good, "sample_id": "other", "score": 9}]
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
    assert exported[0]["dimensions"]["review"]["reviewer"] == "评审 A"
    assert json.loads(archive.read("report.json"))["run"]["summary"]["combination"]["revision"] == 3
    score.assert_awaited_once()


@pytest.mark.parametrize("task,label,prediction,metric,inputs", [
    ("classification", False, False, "classification", None),
    ("ranking", [], [], "ranking", None),
    ("regression", 0, 0, "regression", None),
    ("rag", {"relevant_ids": ["d"]}, {"answer": "回答", "retrieved_contexts": [{"id": "d"}]}, "rag_retrieval", {"question": "问题"}),
    ("agent", {"checks": [{"path": "/ok", "op": "exists"}]}, {"status": "timeout", "tool_calls": []}, "agent_success", {"goal": "目标"}),
])
async def test_combination_preserves_native_task_metrics(client, task, label, prediction, metric, inputs):
    project = await create_project(client, task, "参考值兼容")
    dataset_response = await upload_mixed_dataset(client, project, [{"sample_id": "labeled", "label": label, "input": inputs}, {"sample_id": "none", "input": inputs}])
    assert dataset_response.status_code == 201, dataset_response.text
    dataset = dataset_response.json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "labeled", "prediction": prediction}, {"sample_id": "none", "prediction": prediction}])
    dim = {"id": "reference", "name": "参考比对", "method": "reference", "scope": {"kind": "has_reference"}, "metric": {"type": metric}}
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "combination": {"dimensions": [dim]}})
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed", run
    block = run["metric_results"][0]
    assert block["counts"]["scored"] == block["counts"]["not_applicable"] == 1
    if task == "agent":
        assert block["metrics"]["agent_success"] == 0
    if task == "regression":
        assert block["metrics"]["r2"] is None and block["unavailable_reasons"]["r2"]


async def test_human_only_run_with_no_label_column_and_csv_backfill(client):
    project = await create_project(client, "generation", "全待评")
    response = await upload_mixed_dataset(client, project, [{"sample_id": "s1"}])
    assert response.status_code == 201, response.text
    dataset = response.json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "答案"}])
    dim = rule_dimension("clarity", "human", {"kind": "all"})
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "combination": {"dimensions": [dim]}})
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed" and run["metric_results"][0]["counts"]["pending"] == 1
    exported = await client.post("/api/reports", json={"project_id": project["id"], "run_id": run["id"]})
    assert exported.status_code == 201
    response = await client.post(f"/api/runs/{run['id']}/human-scores", data={"expected_revision": 1}, files={"file": ("review.csv", "sample_id,dimension_id,score\ns1,clarity,0\n", "text/csv")})
    assert response.status_code == 200, response.text
    assert response.json()["metric_results"][0]["metrics"]["mean_score"] == 0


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


async def test_demo_projects_have_real_metrics_comparisons_and_reports(client, monkeypatch):
    from app.acp.judge import QoderJudge
    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("载入示例不得启动模型裁判")))
    response = await client.post("/api/demo/seed")
    assert response.status_code == 201, response.text
    demos = response.json()["projects"]
    assert len(demos) == 6
    by_task = {demo["project"]["task_type"]: demo for demo in demos}
    assert set(by_task) == {"classification", "ranking", "generation", "regression", "rag", "agent"}

    primary_metrics = {
        "classification": "accuracy",
        "ranking": "ndcg@5",
        "generation": "token_f1",
        "regression": "mae",
        "rag": "rag_recall@5",
        "agent": "agent_success",
    }
    expected_counts = {"classification": 30, "ranking": 8, "generation": 8, "regression": 8, "rag": 8, "agent": 6}
    for task_type, demo in by_task.items():
        project_id = demo["project_id"]
        assert demo["project"]["id"] == project_id
        project = (await client.get(f"/api/projects/{project_id}")).json()
        assert project["counts"] == {"datasets": 1, "runs": 2, "sessions": 0}
        datasets = (await client.get("/api/datasets", params={"project_id": project_id})).json()
        assert len(datasets) == 1
        dataset = datasets[0]
        assert dataset["row_count"] == expected_counts[task_type]
        assert set(project["slice_fields"]).issubset(dataset["metadata_available"])
        preview = (await client.get(f"/api/datasets/{dataset['id']}/preview")).json()
        assert len(preview["rows"]) == min(20, expected_counts[task_type])
        assert all("prediction" not in row["record"] for row in preview["rows"])

        baseline, candidate = demo["baseline_run"], demo["candidate_run"]
        for run in (baseline, candidate):
            assert run["status"] == "completed", run
            assert run["task_type"] == task_type
            assert run["dataset_id"] == dataset["id"]
            assert run["project_id"] == project_id
            assert run["summary"]["paired"] == expected_counts[task_type]
            assert run["summary"]["missing"] == run["summary"]["invalid"] == run["summary"]["extra"] == 0
            assert run["summary"]["warnings"] == []
            assert set(run["slices"]) == set(project["slice_fields"])
            assert all(result["error"] is None for result in run["metric_results"])
            result = (await client.get(f"/api/results/{run['result_set_id']}")).json()
            assert result["status"] == "ready"
            assert result["row_count"] == expected_counts[task_type]
            samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()
            assert samples["total"] == expected_counts[task_type]
            assert all(sample["scores"] for sample in samples["items"])

        comparison_response = await client.get(
            f"/api/runs/{candidate['id']}/compare", params={"baseline": baseline["id"]}
        )
        assert comparison_response.status_code == 200, comparison_response.text
        comparison = comparison_response.json()
        primary = primary_metrics[task_type]
        primary_row = next(row for row in comparison["metrics"] if row["name"] == primary)
        assert primary_row["verdict"] == "better"
        assert primary_row["delta"] == pytest.approx(candidate["metrics"][primary] - baseline["metrics"][primary])
        outcomes = comparison["sample_outcomes"]
        assert outcomes["primary_metric"] == primary
        assert outcomes["total"] == expected_counts[task_type]
        assert outcomes["wins"] > 0
        assert outcomes["wins"] + outcomes["losses"] + outcomes["ties"] == expected_counts[task_type]
        if task_type != "classification":
            assert outcomes["losses"] > 0

        reports = (await client.get("/api/reports", params={"project_id": project_id})).json()
        assert len(reports) == 1
        assert reports[0]["id"] == demo["report_id"]
        report = (await client.get(f"/api/reports/{demo['report_id']}")).json()
        assert report["kind"] == "comparison"
        assert report["run_id"] == candidate["id"]
        assert report["baseline_run_id"] == baseline["id"]
        assert "样本胜负" in report["markdown"]
        download = await client.get(report["download_url"])
        assert download.status_code == 200
        with zipfile.ZipFile(io.BytesIO(download.content)) as bundle:
            assert set(bundle.namelist()) == {
                "report.md", "report.json", "candidate_samples.jsonl", "baseline_samples.jsonl"
            }
            data = json.loads(bundle.read("report.json"))
            assert data["comparison"]["candidate_run"]["id"] == candidate["id"]

    classification = by_task["classification"]
    assert classification["baseline_run"]["metrics"]["accuracy"] == pytest.approx(19 / 30)
    assert classification["candidate_run"]["metrics"]["accuracy"] == pytest.approx(26 / 30)
    ranking = by_task["ranking"]
    assert ranking["project"]["metric_specs"][0]["params"]["k_values"] == [1, 3, 5]
    generation = by_task["generation"]
    assert generation["baseline_run"]["metrics"]["exact_match"] == pytest.approx(2 / 8)
    assert generation["candidate_run"]["metrics"]["exact_match"] == pytest.approx(6 / 8)
    assert [spec["type"] for spec in generation["project"]["metric_specs"]] == ["generation"]
    assert generation["project"]["metric_specs"][0]["params"]["token_mode"] == "char"
    regression = by_task["regression"]
    assert regression["baseline_run"]["metrics"]["mae"] == pytest.approx(195 / 8)
    assert regression["candidate_run"]["metrics"]["mae"] == pytest.approx(23 / 8)
    assert regression["candidate_run"]["metrics"]["rmse"] < regression["baseline_run"]["metrics"]["rmse"]
    assert regression["candidate_run"]["metrics"]["r2"] > regression["baseline_run"]["metrics"]["r2"]
    rag = by_task["rag"]
    assert [spec["type"] for spec in rag["project"]["metric_specs"]] == ["rag_retrieval"]
    assert rag["baseline_run"]["metrics"]["rag_recall@5"] == 0.5
    assert rag["candidate_run"]["metrics"]["rag_recall@5"] == 0.875
    assert not any(name in rag["candidate_run"]["metrics"] for name in ("rag_correctness", "rag_faithfulness"))
    agent = by_task["agent"]
    assert agent["baseline_run"]["metrics"]["agent_success"] == pytest.approx(2 / 6)
    assert agent["candidate_run"]["metrics"]["agent_success"] == pytest.approx(5 / 6)
    assert agent["candidate_run"]["metrics"]["tool_error_rate"] < agent["baseline_run"]["metrics"]["tool_error_rate"]
    for demo in (rag, agent):
        samples = (await client.get(f"/api/runs/{demo['candidate_run']['id']}/samples")).json()["items"]
        assert all(sample["input"] and sample["details"] and isinstance(sample["prediction"], dict) for sample in samples)


async def test_loading_demos_again_reuses_project_records(client):
    first = (await client.post("/api/demo/seed")).json()["projects"]
    before = (await client.get("/api/projects")).json()
    second = (await client.post("/api/demo/seed")).json()["projects"]
    after = (await client.get("/api/projects")).json()
    assert len(before) == len(after)
    assert {demo["project_id"] for demo in first} == {demo["project_id"] for demo in second}
    assert all(demo["created"] is False for demo in second)
    for old, new in zip(first, second, strict=True):
        assert old["candidate_run"] == new["candidate_run"]
        assert old["baseline_run"] == new["baseline_run"]
        assert old["report_id"] == new["report_id"]


async def test_rag_demo_reuse_preserves_user_judge_settings_without_scoring(client, monkeypatch):
    from app.acp.judge import QoderJudge
    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("示例复用不得启动模型")))
    rag = next(demo for demo in (await client.post("/api/demo/seed")).json()["projects"] if demo["project"]["task_type"] == "rag")
    response = await client.patch(f"/api/projects/{rag['project_id']}", json={"metric_specs": [{"type": "rag_retrieval"}, {"type": "rag_correctness", "params": {"rubric": "自定义标准"}}, {"type": "rag_faithfulness"}]})
    assert response.status_code == 200
    reused = next(demo for demo in (await client.post("/api/demo/seed")).json()["projects"] if demo["project"]["task_type"] == "rag")
    assert reused["created"] is False and reused["project_id"] == rag["project_id"]
    assert reused["baseline_run"] == rag["baseline_run"] and reused["candidate_run"] == rag["candidate_run"]
    assert reused["project"]["metric_specs"][1]["params"]["rubric"] == "自定义标准"


async def test_demo_reuse_survives_rename_and_concurrent_loading(client):
    import asyncio

    demos = (await client.post("/api/demo/seed")).json()["projects"]
    target = demos[1]
    await client.patch(f"/api/projects/{target['project_id']}", json={"name": "重命名排序示例"})
    first, second = await asyncio.gather(client.post("/api/demo/seed"), client.post("/api/demo/seed"))
    assert first.status_code == second.status_code == 201
    for response in (first, second):
        reused = next(d for d in response.json()["projects"] if d["project"]["task_type"] == "ranking")
        assert reused["project_id"] == target["project_id"]
        assert reused["project"]["name"] == "重命名排序示例"
        assert reused["created"] is False


async def test_demo_adopts_complete_legacy_project_and_preserves_duplicates(client):
    from sqlalchemy import delete
    from app.db import SessionLocal
    from app.models import DemoProject
    from app.services.demo import _demo_definitions, _seed_project

    await client.post("/api/demo/seed")
    legacy = await _seed_project(_demo_definitions()[0])
    with SessionLocal() as db:
        db.execute(delete(DemoProject).where(DemoProject.task_type == "classification"))
        db.commit()
    user_project = await create_project(client, name="示例项目 · 客服意图分类")
    before = (await client.get("/api/projects")).json()
    response = await client.post("/api/demo/seed")
    assert response.status_code == 201, response.text
    adopted = response.json()["projects"][0]
    assert adopted["project_id"] == legacy["project_id"]
    assert adopted["candidate_run"]["id"] == legacy["candidate_run"]["id"]
    assert adopted["created"] is False
    assert len((await client.get("/api/projects")).json()) == len(before)
    assert (await client.get(f"/api/projects/{user_project['id']}")).status_code == 200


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

    demos = (await client.post("/api/demo/seed")).json()["projects"]
    target = demos[2]
    pid = target["project_id"]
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
    assert preview["counts"] == {"datasets": 1, "results": 2, "runs": 2, "reports": 1, "sessions": 1, "events": 2, "permissions": 1}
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
    for other in demos:
        if other["project_id"] != pid:
            assert (await client.get(f"/api/projects/{other['project_id']}")).status_code == 200
            assert (await client.get(f"/api/runs/{other['candidate_run']['id']}")).json()["status"] == "completed"
    recreated = (await client.post("/api/demo/seed")).json()["projects"]
    new_generation = next(d for d in recreated if d["project"]["task_type"] == "generation")
    assert new_generation["created"] is True and new_generation["project_id"] != pid
    assert sum(d["created"] for d in recreated) == 1


@pytest.mark.parametrize("resource,status", [
    ("session", "starting"), ("session", "running"), ("session", "waiting_permission"),
    ("result", "pending"), ("result", "running"), ("run", "queued"), ("run", "running"),
])
async def test_project_with_active_work_cannot_be_deleted(client, resource, status):
    from app.db import SessionLocal
    from app.models import EvalRun, ResultSet, Session

    demo = (await client.post("/api/demo/seed")).json()["projects"][3]
    pid = demo["project_id"]
    if resource == "session":
        response = await client.post("/api/sessions", json={"project_id": pid, "agent_profile_id": "test-agent"})
        assert response.status_code == 201
        model, object_id = Session, response.json()["id"]
    elif resource == "result":
        model, object_id = ResultSet, demo["baseline_run"]["result_set_id"]
    else:
        model, object_id = EvalRun, demo["baseline_run"]["id"]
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


async def test_project_deletion_file_failure_restores_data(client, monkeypatch):
    from pathlib import Path
    from app import config

    demo = (await client.post("/api/demo/seed")).json()["projects"][0]
    pid = demo["project_id"]
    confirmation = await deletion_confirmation(client, pid)
    dataset_id = demo["candidate_run"]["dataset_id"]
    dataset_dir = config.WORKSPACE_DIR / config.DATASETS_DIR / dataset_id
    result_dirs = [config.WORKSPACE_DIR / config.RESULTS_DIR / demo[key]["result_set_id"] for key in ("baseline_run", "candidate_run")]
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
    assert (await client.get(f"/api/runs/{demo['candidate_run']['id']}")).status_code == 200
    assert dataset_dir.exists() and all(path.exists() for path in result_dirs)


async def test_project_deletion_commit_failure_restores_files_and_records(client, monkeypatch):
    from pathlib import Path
    from app import config
    from sqlalchemy.orm import Session

    demo = (await client.post("/api/demo/seed")).json()["projects"][0]
    pid = demo["project_id"]
    confirmation = await deletion_confirmation(client, pid)
    dataset_dir = config.WORKSPACE_DIR / config.DATASETS_DIR / demo["candidate_run"]["dataset_id"]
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
    assert (await client.get(f"/api/runs/{demo['candidate_run']['id']}")).status_code == 200
    reused = (await client.post("/api/demo/seed")).json()["projects"][0]
    assert reused["project_id"] == pid and reused["created"] is False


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


async def test_llm_judge_demo_prepares_inputs_without_running_models(client, monkeypatch):
    from pathlib import Path
    from unittest.mock import AsyncMock, Mock
    from app.services.demo import LLM_JUDGE_RUBRIC

    runner = AsyncMock(side_effect=AssertionError("demo preparation must not run evaluation"))
    judge = AsyncMock(side_effect=AssertionError("demo preparation must not call a model"))
    resolve_agent = Mock(side_effect=AssertionError("demo preparation must not start a Qoder judge"))
    monkeypatch.setattr("app.services.demo.execute_run", runner)
    monkeypatch.setattr("app.eval.metrics.LLMJudgeMetric.compute", judge)
    monkeypatch.setattr("app.acp.judge.QoderJudge.from_database", resolve_agent)
    before = (await client.get("/api/projects")).json()
    response = await client.post("/api/demo/llm-judge")
    assert response.status_code == 201, response.text
    demo = response.json()
    assert demo["created"] is True
    project = demo["project"]
    pid = project["id"]
    assert project["name"] == "示例项目 · LLM Judge 客服问答"
    assert project["task_type"] == "generation"
    assert project["slice_fields"] == ["topic"]
    assert len((await client.get("/api/projects")).json()) == len(before) + 1
    assert (await client.get(f"/api/projects/{pid}")).json()["counts"] == {"sessions": 0, "datasets": 1, "runs": 0}
    specs = {spec["type"]: spec["params"] for spec in project["metric_specs"]}
    assert set(specs) == {"generation", "llm_judge"}
    assert specs["generation"]["token_mode"] == "char"
    assert specs["llm_judge"]["rubric"] == LLM_JUDGE_RUBRIC
    assert specs["llm_judge"]["pass_threshold"] == 8
    assert specs["llm_judge"]["min_score"] == 0
    assert specs["llm_judge"]["max_score"] == 10
    assert specs["llm_judge"]["transport"] == "acp"
    assert specs["llm_judge"]["agent_profile_id"] == "qoder"
    assert not {"model", "base_url", "api_key_env"}.intersection(specs["llm_judge"])
    assert "最高 4 分" in LLM_JUDGE_RUBRIC
    assert demo["dataset"]["row_count"] == 8
    preview = (await client.get(f"/api/datasets/{demo['dataset']['id']}/preview")).json()
    assert preview["rows"][0]["label"] == "退款将在3个工作日内到账"
    assert isinstance(preview["rows"][1]["label"], list)
    assert all("prediction" not in row["record"] for row in preview["rows"])
    assert len(demo["results"]) == 2
    assert {result["name"] for result in demo["results"]} == {"基线回答 v1.0", "候选回答 v2.0"}
    for result in demo["results"]:
        assert result["project_id"] == pid and result["dataset_id"] == demo["dataset"]["id"]
        assert result["status"] == "ready" and result["row_count"] == 8
        assert result["summary"]["matched"] == 8
    assert (await client.get("/api/runs", params={"project_id": pid})).json() == []
    assert (await client.get("/api/reports", params={"project_id": pid})).json() == []
    runner.assert_not_called()
    judge.assert_not_called()
    resolve_agent.assert_not_called()


async def test_llm_judge_demo_reuses_inputs_and_preserves_edited_rules(client):
    first = (await client.post("/api/demo/llm-judge")).json()
    pid = first["project"]["id"]
    specs = first["project"]["metric_specs"]
    judge = next(spec for spec in specs if spec["type"] == "llm_judge")
    judge["params"]["rubric"] = "仅评估事实正确性，按0–10分评分。"
    response = await client.patch(f"/api/projects/{pid}", json={"name": "保留自定义 Judge 示例", "metric_specs": specs})
    assert response.status_code == 200, response.text
    before = (await client.get("/api/projects")).json()
    second = (await client.post("/api/demo/llm-judge")).json()
    assert second["created"] is False
    assert second["project"]["id"] == pid
    assert second["project"]["name"] == "保留自定义 Judge 示例"
    assert next(spec for spec in second["project"]["metric_specs"] if spec["type"] == "llm_judge")["params"]["rubric"] == judge["params"]["rubric"]
    assert second["dataset"] == first["dataset"]
    assert second["results"] == first["results"]
    assert (await client.get("/api/projects")).json() == before
    assert (await client.get("/api/runs", params={"project_id": pid})).json() == []


async def test_startup_updates_legacy_judge_settings_without_scoring(client, monkeypatch):
    from unittest.mock import Mock
    from app.db import SessionLocal
    from app.main import seed_defaults
    from app.models import Project

    demo = (await client.post("/api/demo/llm-judge")).json()
    pid = demo["project"]["id"]
    old_specs = demo["project"]["metric_specs"]
    spec = next(item for item in old_specs if item["type"] == "llm_judge")
    spec["params"].update({"model": "old-model", "base_url": "old-endpoint", "api_key_env": "OLD_KEY"})
    with SessionLocal() as db:
        db.get(Project, pid).metric_specs = old_specs
        db.commit()
    factory = Mock(side_effect=AssertionError("settings refresh must not invoke Qoder"))
    monkeypatch.setattr("app.acp.judge.QoderJudge.from_database", factory)
    seed_defaults()
    project = (await client.get(f"/api/projects/{pid}")).json()
    params = next(item for item in project["metric_specs"] if item["type"] == "llm_judge")["params"]
    assert not {"model", "base_url", "api_key_env"}.intersection(params)
    assert params["transport"] == "acp" and params["agent_profile_id"] == "qoder"
    assert params["rubric"] == spec["params"]["rubric"]
    assert (await client.get("/api/runs", params={"project_id": pid})).json() == []
    factory.assert_not_called()


async def test_llm_judge_demo_can_be_recreated_and_concurrent_loads_do_not_duplicate(client):
    import asyncio

    existing = (await client.post("/api/demo/llm-judge")).json()
    pid = existing["project"]["id"]
    response = await client.request("DELETE", f"/api/projects/{pid}", json=await deletion_confirmation(client, pid))
    assert response.status_code == 200, response.text
    first, second = await asyncio.gather(client.post("/api/demo/llm-judge"), client.post("/api/demo/llm-judge"))
    assert first.status_code == second.status_code == 201
    demos = [first.json(), second.json()]
    assert sum(demo["created"] for demo in demos) == 1
    assert demos[0]["project"]["id"] == demos[1]["project"]["id"] == pid
    assert demos[0]["dataset"]["id"] == demos[1]["dataset"]["id"]
    assert demos[0]["results"] == demos[1]["results"]
    assert (await client.get("/api/runs", params={"project_id": pid})).json() == []
    assert (await client.get("/api/reports", params={"project_id": pid})).json() == []


async def test_combination_demo_seed_is_idempotent_and_model_free(client, monkeypatch):
    import asyncio
    from app.acp.judge import QoderJudge

    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("组合示例载入不得调用模型")))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", lambda *a, **k: (_ for _ in ()).throw(AssertionError("组合示例载入不得启动进程")))
    first = await client.post("/api/demo/combination")
    assert first.status_code == 201, first.text
    demo = first.json()
    assert demo["created"] is True
    assert demo["dataset"]["reference_policy"] == "optional"
    specs = demo["project"]["metric_specs"]
    judge_spec = next(s for s in specs if s["type"] == "llm_judge")
    assert judge_spec["params"]["rubric"] and judge_spec["params"]["pass_threshold"] == 7
    defaults = demo["project"]["combination_defaults"]
    assert [d["id"] for d in defaults] == ["reference", "judge", "review"]
    judge = next(d for d in defaults if d["id"] == "judge")
    assert judge["method"] == "agent" and judge["scope"] == {"kind": "no_reference"}
    assert judge["rubric"] and judge["pass_threshold"] == 7
    run = demo["run"]
    assert run["status"] == "completed"
    reference, judge, review = run["metric_results"]
    assert reference["counts"]["scored"] == 4 and reference["counts"]["not_applicable"] == 4
    assert judge["id"] == "judge" and judge["method"] == "agent"
    assert judge["counts"]["scored"] == 4 and judge["counts"]["not_applicable"] == 4
    assert judge["metrics"]["mean_score"] == pytest.approx(7.0)
    judge_samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()["items"]
    assert all("模拟裁判" in s["dimensions"]["judge"]["reason"] for s in judge_samples if s["dimensions"]["judge"]["status"] == "scored")
    assert review["counts"] == {"total": 8, "applicable": 8, "scored": 2, "pending": 5, "failed": 1, "not_applicable": 0}
    assert review["metrics"]["mean_score"] == pytest.approx(8.5)
    assert run["summary"]["combination"]["revision"] == 2
    assert demo["report_id"]
    report = (await client.get(f"/api/reports/{demo['report_id']}")).json()
    assert "修订 **2**" in report["markdown"] and "待评" in report["markdown"]
    samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()
    assert samples["total"] == 8
    assert next(s for s in samples["items"] if s["sample_id"] == "combo-007")["dimensions"]["review"]["status"] == "failed"
    second = await client.post("/api/demo/combination")
    assert second.status_code == 201
    reused = second.json()
    assert reused["created"] is False
    assert reused["project"]["id"] == demo["project"]["id"]
    assert reused["run"]["id"] == run["id"]
    assert reused["report_id"] == demo["report_id"]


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
