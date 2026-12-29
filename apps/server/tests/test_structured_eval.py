from __future__ import annotations

import io
import json
import zipfile

import pytest

from .test_api_flow import (
    create_annotation_job,
    create_project,
    run_agent_annotation,
    upload_mixed_dataset,
    upload_structured_result,
    wait_run,
)


RFQ_VALUE_FIELDS = {"title": "title", "description": "description", "quantity": "quantity", "quantityUnit": "quantityUnit"}


def rfq_raw_rows(prefix: str = "v1"):
    return [
        {"sample_id": "q1", "title": f"询价单 {prefix}-1", "description": "采购 3 件轴承", "quantity": 3, "quantityUnit": "件", "elapsed": 1.2, "http_code": 200, "retries": 0},
        {"sample_id": "q2", "title": f"询价单 {prefix}-2", "description": "采购 10 箱螺栓", "quantity": 10, "quantityUnit": "箱", "elapsed": 2.5, "http_code": 200, "retries": 1},
        {"sample_id": "q3", "title": f"询价单 {prefix}-3", "description": "采购 1 台电机", "quantity": 1, "quantityUnit": "台", "elapsed": 9.9, "http_code": 500, "retries": 2},
    ]


async def upload_rfq_dataset(client, project):
    rows = [
        {"sample_id": "q1", "input": {"text": "帮我买 3 件轴承"}, "label": {"expected_category": "询价"}, "channel": "web"},
        {"sample_id": "q2", "input": {"text": "来 10 箱螺栓"}, "channel": "web"},
        {"sample_id": "q3", "input": {"text": "要一台电机"}, "label": None, "channel": "app"},
    ]
    return await upload_mixed_dataset(client, project, rows, metadata_fields="channel")


async def upload_rfq_results(client, project, dataset, rows, name="rfq raw-results", value_fields=RFQ_VALUE_FIELDS, metadata_fields="elapsed,http_code,retries"):
    body = json.dumps(rows, ensure_ascii=False)
    response = await client.post(
        "/api/results/upload",
        data={
            "project_id": project["id"], "dataset_id": dataset["id"], "name": name,
            "task_type": project["task_type"], "sample_id_field": "sample_id",
            "value_fields": json.dumps(value_fields, ensure_ascii=False) if value_fields is not None else "",
            "metadata_fields": metadata_fields,
        },
        files={"file": ("raw-results.json", body.encode(), "application/json")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_structured_sample_pair_validation():
    from app.eval.metrics import default_metric_specs, normalize_metric_specs, validate_sample_pair, MetricError

    assert validate_sample_pair("structured", None, {"title": "t", "quantity": 3}) is None
    assert validate_sample_pair("structured", {"expected_category": "询价"}, {"title": "t"}) is None
    for bad in ("文本", 3, [], {}, {"title": None}):
        assert validate_sample_pair("structured", None, bad)
    assert default_metric_specs("structured") == []
    assert normalize_metric_specs("structured", []) == []
    with pytest.raises(MetricError):
        normalize_metric_specs("structured", [{"type": "generation"}])


async def test_structured_project_creation_and_update(client):
    project = await create_project(client, "structured", "结构化项目")
    assert project["metric_specs"] == []
    response = await client.post("/api/projects", json={"name": "带指标的结构化", "task_type": "structured", "metric_specs": [{"type": "generation"}]})
    assert response.status_code == 400 and "评判作业" in response.json()["detail"]
    other = await create_project(client, "generation", "切换类型")
    response = await client.patch(f"/api/projects/{other['id']}", json={"task_type": "structured"})
    assert response.status_code == 200 and response.json()["metric_specs"] == []


async def test_structured_rfq_object_import_combination_run(client, monkeypatch):
    from unittest.mock import AsyncMock
    from app.acp.judge import QoderJudge

    score = AsyncMock(return_value={
        "q1": {"text": '{"score": 9, "reason": "字段完整"}'},
        "q2": {"text": '{"score": 6, "reason": "数量单位齐全"}'},
        "q3": {"error": "模拟超时"},
    })
    monkeypatch.setattr(QoderJudge, "from_database", lambda: type("Judge", (), {"score": score})())
    project = await create_project(client, "structured", "RFQ 结构化")
    dataset = (await upload_rfq_dataset(client, project)).json()
    result = await upload_rfq_results(client, project, dataset, rfq_raw_rows())
    assert result["status"] == "ready" and result["row_count"] == 3
    assert result["provider_config"]["value_fields"] == RFQ_VALUE_FIELDS
    assert result["provider_config"]["metadata_fields"] == ["elapsed", "http_code", "retries"]

    # 普通评测被拒绝；旧 combination 载荷被拒绝
    payload = {"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"]}
    response = await client.post("/api/runs", json=payload)
    assert response.status_code == 400 and "评判作业" in response.json()["detail"]
    reference_dim = {"id": "ref", "name": "参考", "method": "reference", "scope": {"kind": "all"}, "metric": {"type": "generation"}}
    response = await client.post("/api/runs", json={**payload, "combination": {"dimensions": [reference_dim]}})
    assert response.status_code == 400 and "已移除" in response.json()["detail"]

    agent_job, _ = await run_agent_annotation(client, project, dataset, result["id"], name="质量标注", rubric="按字段完整性评分")
    human_job = await create_annotation_job(client, project, dataset, annotator="human", name="人工复核")
    response = await client.post("/api/runs", json={**payload, "annotation_jobs": [agent_job["id"], human_job["id"]], "slice_fields": ["channel", "http_code"]})
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed", run
    quality, review = run["metric_results"]
    assert quality["id"] == agent_job["id"] and review["id"] == human_job["id"]
    assert quality["counts"]["scored"] == 2 and quality["counts"]["failed"] == 1
    assert quality["metrics"]["mean_score"] == pytest.approx(7.5)
    assert review["counts"]["pending"] == 3 and review["counts"]["not_applicable"] == 0
    samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()["items"]
    first = samples[0]
    assert first["prediction"] == {"title": "询价单 v1-1", "description": "采购 3 件轴承", "quantity": 3, "quantityUnit": "件"}
    assert first["metadata"]["elapsed"] == 1.2 and first["metadata"]["http_code"] == 200 and first["metadata"]["retries"] == 0
    assert first["metadata"]["channel"] == "web"
    assert {value["value"] for value in run["slices"]["http_code"]["values"]} == {"200", "500"}
    sent = score.await_args.args[0]
    assert sent[0]["prediction"] == first["prediction"]


async def test_structured_nested_prediction_single_field_upload(client, monkeypatch):
    from app.acp.judge import QoderJudge

    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("人工维度不得调用模型")))
    project = await create_project(client, "structured", "嵌套对象上传")
    dataset = (await upload_rfq_dataset(client, project)).json()
    predictions = [{"sample_id": row["sample_id"], "prediction": {key: row[key] for key in RFQ_VALUE_FIELDS}} for row in rfq_raw_rows()]
    result = await upload_structured_result(client, project, dataset, predictions)
    assert result["status"] == "ready"
    job = await create_annotation_job(client, project, dataset, annotator="human", name="人工复核")
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "annotation_jobs": [job["id"]]})
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed"
    assert run["metric_results"][0]["counts"]["pending"] == 3
    samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()["items"]
    assert samples[0]["prediction"]["title"] == "询价单 v1-1"


async def test_value_fields_validation_errors(client):
    project = await create_project(client, "structured", "映射校验")
    dataset = (await upload_rfq_dataset(client, project)).json()
    body = json.dumps(rfq_raw_rows()).encode()
    for bad in ("{not json", "{}", "[]", '{"title": 3}'):
        response = await client.post(
            "/api/results/upload",
            data={"project_id": project["id"], "dataset_id": dataset["id"], "name": "坏映射", "task_type": "structured", "value_fields": bad},
            files={"file": ("raw-results.json", body, "application/json")},
        )
        assert response.status_code == 400, bad
    # 数组形式等价于同名映射
    response = await client.post(
        "/api/results/upload",
        data={"project_id": project["id"], "dataset_id": dataset["id"], "name": "数组映射", "task_type": "structured", "value_fields": json.dumps(list(RFQ_VALUE_FIELDS))},
        files={"file": ("raw-results.json", body, "application/json")},
    )
    assert response.status_code == 201, response.text
    assert response.json()["provider_config"]["value_fields"] == list(RFQ_VALUE_FIELDS)


def test_normalize_result_rows_object_and_metadata():
    from app.eval.providers import normalize_result_rows

    rows = rfq_raw_rows()
    normalized = normalize_result_rows(rows, value_fields=RFQ_VALUE_FIELDS, metadata_fields=["elapsed", "http_code", "retries"])
    assert normalized[0]["value"] == {"title": "询价单 v1-1", "description": "采购 3 件轴承", "quantity": 3, "quantityUnit": "件"}
    assert normalized[0]["metadata"] == {"elapsed": 1.2, "http_code": 200, "retries": 0}
    legacy = normalize_result_rows([{"sample_id": "s1", "prediction": "a"}])
    assert legacy == [{"sample_id": "s1", "value": "a"}]
    listed = normalize_result_rows(rows, value_fields=["title", "quantity"])
    assert listed[1]["value"] == {"title": "询价单 v1-2", "quantity": 10}


async def _combination_run(client, project, dataset, result, job_ids, name):
    response = await client.post("/api/runs", json={
        "project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"],
        "name": name, "annotation_jobs": job_ids,
    })
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed", run
    return run


async def _import_scores(client, run_id, items, revision=1):
    response = await client.post(
        f"/api/runs/{run_id}/human-scores",
        data={"expected_revision": revision},
        files={"file": ("scores.json", json.dumps(items).encode(), "application/json")},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_combination_regression_gate_approval_and_report(client, monkeypatch):
    from app.acp.judge import QoderJudge

    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("人工维度不得调用模型")))
    project = await create_project(client, "generation", "组合回归门禁")
    rows = [{"sample_id": sid, "input": {"question": f"问题 {sid}"}} for sid in ("s1", "s2", "s3", "s4")]
    dataset = (await upload_mixed_dataset(client, project, rows)).json()
    base_preds = [{"sample_id": sid, "prediction": f"基线回答 {sid}"} for sid in ("s1", "s2", "s3", "s4")]
    cand_preds = [{"sample_id": sid, "prediction": f"基线回答 {sid}" if sid != "s4" else "候选改写回答 s4"} for sid in ("s1", "s2", "s3", "s4")]
    base_result = await upload_structured_result(client, project, dataset, base_preds)
    cand_result = await upload_structured_result(client, project, dataset, cand_preds)
    review_id = (await create_annotation_job(client, project, dataset, annotator="human", name="人工复核"))["id"]
    extra_id = (await create_annotation_job(client, project, dataset, annotator="human", name="补充评审"))["id"]
    baseline = await _combination_run(client, project, dataset, base_result, [review_id], "基线组合")
    candidate = await _combination_run(client, project, dataset, cand_result, [review_id, extra_id], "候选组合")
    baseline = await _import_scores(client, baseline["id"], [
        {"sample_id": "s1", "dimension_id": review_id, "score": 8},
        {"sample_id": "s2", "dimension_id": review_id, "score": 8},
        {"sample_id": "s3", "dimension_id": review_id, "status": "failed", "reason": "无法核实"},
        {"sample_id": "s4", "dimension_id": review_id, "score": 6},
    ])
    candidate = await _import_scores(client, candidate["id"], [
        {"sample_id": "s1", "dimension_id": review_id, "score": 8},
        {"sample_id": "s2", "dimension_id": review_id, "score": 5},
        {"sample_id": "s3", "dimension_id": review_id, "score": 7},
        {"sample_id": "s4", "dimension_id": review_id, "score": 6},
    ])

    response = await client.get(f"/api/runs/{candidate['id']}/compare", params={"baseline": baseline["id"]})
    assert response.status_code == 200, response.text
    comp = response.json()
    assert comp["kind"] == "combination"
    assert comp["counts"]["regression"] == 1 and comp["counts"]["fix"] == 1
    assert comp["counts"]["changed_output"] == 1 and comp["counts"]["new"] == 4
    regression = comp["changes"]["regression"][0]
    assert regression["sample_id"] == "s2" and regression["dimension_id"] == review_id
    assert regression["baseline_scores"] == {"score": 8.0} and regression["candidate_scores"] == {"score": 5.0}
    fix = comp["changes"]["fix"][0]
    assert fix["sample_id"] == "s3" and fix["baseline_status"] == "failed" and fix["candidate_status"] == "scored"
    assert comp["changes"]["changed_output"][0]["sample_id"] == "s4"
    assert all(item["dimension_id"] == extra_id for item in comp["changes"]["new"])
    gate = comp["gate"]
    assert gate["passed"] is False and gate["regressions"] == 1 and gate["approved"] is False
    assert any("回归" in reason for reason in gate["reasons"])

    # 有回归时即使批准也不通过
    response = await client.post(f"/api/runs/{candidate['id']}/promotion", json={"approved": True, "reviewer": "评审 A", "note": "带回归批准"})
    assert response.status_code == 200, response.text
    comp = (await client.get(f"/api/runs/{candidate['id']}/compare", params={"baseline": baseline["id"]})).json()
    assert comp["gate"]["passed"] is False and comp["gate"]["approved"] is True

    # 自动基线选择组合运行
    auto = await client.get(f"/api/runs/{candidate['id']}/compare")
    assert auto.status_code == 200 and auto.json()["baseline_run"]["id"] == baseline["id"]

    # 零回归候选：分数不低于基线，输出相同
    good_result = await upload_structured_result(client, project, dataset, base_preds)
    good = await _combination_run(client, project, dataset, good_result, [review_id], "零回归候选")
    good = await _import_scores(client, good["id"], [
        {"sample_id": "s1", "dimension_id": review_id, "score": 8},
        {"sample_id": "s2", "dimension_id": review_id, "score": 9},
        {"sample_id": "s3", "dimension_id": review_id, "score": 7},
        {"sample_id": "s4", "dimension_id": review_id, "score": 6},
    ])
    comp = (await client.get(f"/api/runs/{good['id']}/compare", params={"baseline": baseline["id"]})).json()
    assert comp["counts"]["regression"] == 0 and comp["counts"]["fix"] == 2
    assert comp["gate"]["passed"] is False and any("批准" in reason for reason in comp["gate"]["reasons"])
    response = await client.post(f"/api/runs/{good['id']}/promotion", json={"approved": True, "reviewer": "评审 B"})
    assert response.status_code == 200
    comp = (await client.get(f"/api/runs/{good['id']}/compare", params={"baseline": baseline["id"]})).json()
    assert comp["gate"]["passed"] is True and comp["gate"]["reasons"] == []
    assert comp["gate"]["promotion"]["reviewer"] == "评审 B"

    # 回填产生新修订后批准失效（candidate 已批准，extra 列仍待评）
    candidate = await _import_scores(client, candidate["id"], [{"sample_id": "s1", "dimension_id": extra_id, "score": 9}], revision=2)
    assert candidate["summary"]["combination"]["revision"] == 3
    comp = (await client.get(f"/api/runs/{candidate['id']}/compare", params={"baseline": baseline["id"]})).json()
    assert comp["gate"]["passed"] is False and any("重新批准" in reason for reason in comp["gate"]["reasons"])

    # 撤销批准
    response = await client.post(f"/api/runs/{good['id']}/promotion", json={"approved": False, "reviewer": "评审 B"})
    assert response.status_code == 200
    comp = (await client.get(f"/api/runs/{good['id']}/compare", params={"baseline": baseline["id"]})).json()
    assert comp["gate"]["approved"] is False

    # 对比报告包含门禁与清单
    response = await client.post("/api/reports", json={"project_id": project["id"], "kind": "comparison", "run_id": candidate["id"], "baseline_run_id": baseline["id"]})
    assert response.status_code == 201, response.text
    report = response.json()
    assert "晋升门禁" in report["markdown"] and "回归清单" in report["markdown"] and "未通过" in report["markdown"]
    bundle = zipfile.ZipFile(io.BytesIO((await client.get(report["download_url"])).content))
    data = json.loads(bundle.read("report.json"))
    assert data["comparison"]["kind"] == "combination" and data["comparison"]["gate"]["passed"] is False


async def test_combination_and_legacy_runs_cannot_mix(client, monkeypatch):
    from app.acp.judge import QoderJudge

    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("不得调用模型")))
    project = await create_project(client, "generation", "混合对比拒绝", metric_specs=[{"type": "generation"}])
    labeled = [{"sample_id": "s1", "label": "参考答案"}]
    mixed = (await upload_mixed_dataset(client, project, labeled)).json()
    required = await client.post(
        "/api/datasets",
        data={"project_id": project["id"], "name": "带参考集"},
        files={"file": ("data.json", json.dumps(labeled).encode(), "application/json")},
    )
    assert required.status_code == 201
    required = required.json()
    preds = [{"sample_id": "s1", "prediction": "参考答案"}]
    mixed_result = await upload_structured_result(client, project, mixed, preds)
    required_result = await upload_structured_result(client, project, required, preds)
    combo_job = await create_annotation_job(client, project, mixed, annotator="human", name="人工复核")
    combo = await _combination_run(client, project, mixed, mixed_result, [combo_job["id"]], "组合运行")
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": required["id"], "result_set_id": required_result["id"], "metric_specs": [{"type": "generation"}]})
    legacy = await wait_run(client, response.json()["id"])
    assert legacy["status"] == "completed"
    response = await client.get(f"/api/runs/{combo['id']}/compare", params={"baseline": legacy["id"]})
    assert response.status_code == 400 and "只能与" in response.json()["detail"]
    response = await client.get(f"/api/runs/{legacy['id']}/compare", params={"baseline": combo["id"]})
    assert response.status_code == 400