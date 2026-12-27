from __future__ import annotations

import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from .conftest import wait_until
from .test_api_flow import (
    create_annotation_job,
    create_project,
    rule_dimension,
    run_agent_annotation,
    upload_mixed_dataset,
    upload_structured_result,
    wait_annotation,
    wait_run,
)


async def wait_asset(client, asset_id, timeout=15.0):
    async def done():
        data = (await client.get(f"/api/assets/{asset_id}")).json()
        return data if data["status"] in ("ready", "failed") else None

    return await wait_until(done, timeout=timeout)


CSV_ASSET = "sample_id,label,channel\na1,退款,web\na2,物流,app\na3,退款,web\n"


async def test_asset_upload_preview_create_and_from_asset(client):
    project = await create_project(client, "classification", "资产引用")
    preview = await client.post("/api/assets/preview", files={"file": ("raw.csv", CSV_ASSET.encode(), "text/csv")})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["fields"] == ["sample_id", "label", "channel"] and body["row_count"] == 3 and body["format"] == "csv"
    assert len(body["sample_rows"]) == 3

    created = await client.post(
        "/api/assets",
        data={"name": "客服原始表", "field_mapping": json.dumps({"metadata_fields": ["channel"]})},
        files={"file": ("raw.csv", CSV_ASSET.encode(), "text/csv")},
    )
    assert created.status_code == 201, created.text
    asset = await wait_asset(client, created.json()["id"])
    assert asset["status"] == "ready" and asset["row_count"] == 3 and asset["source_type"] == "upload"
    assert (await client.get("/api/assets")).json()[0]["id"] == asset["id"]
    rows = (await client.get(f"/api/assets/{asset['id']}/preview")).json()["rows"]
    assert rows[0]["sample_id"] == "a1" and rows[0]["label"] == "退款" and rows[0]["record"]["channel"] == "web"

    referenced = await client.post("/api/datasets/from-asset", json={
        "project_id": project["id"], "asset_id": asset["id"], "name": "引用数据集",
        "reference_policy": "required", "metadata_fields": ["channel"],
    })
    assert referenced.status_code == 201, referenced.text
    dataset = referenced.json()
    assert dataset["asset_id"] == asset["id"] and dataset["row_count"] == 3 and dataset["metadata_available"] == ["channel"]

    result = await upload_structured_result(client, project, dataset, [{"sample_id": sid, "prediction": label} for sid, label in (("a1", "退款"), ("a2", "物流"), ("a3", "退款"))])
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "metric_specs": [{"type": "classification"}], "slice_fields": ["channel"]})
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed" and run["metrics"]["accuracy"] == 1.0


async def test_asset_xlsx_import_and_from_asset(client):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["sample_id", "label", "channel"])
    sheet.append(["x1", "退款", "web"])
    sheet.append(["x2", "物流", "app"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    data = buffer.getvalue()

    project = await create_project(client, "classification", "xlsx 资产")
    preview = await client.post("/api/assets/preview", files={"file": ("raw.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert preview.status_code == 200, preview.text
    assert preview.json()["format"] == "xlsx" and preview.json()["row_count"] == 2
    created = await client.post("/api/assets", data={"name": "xlsx 表"}, files={"file": ("raw.xlsx", data, "application/octet-stream")})
    assert created.status_code == 201, created.text
    asset = await wait_asset(client, created.json()["id"])
    assert asset["status"] == "ready" and asset["format"] == "xlsx"
    referenced = await client.post("/api/datasets/from-asset", json={"project_id": project["id"], "asset_id": asset["id"], "name": "xlsx 引用"})
    assert referenced.status_code == 201, referenced.text
    assert referenced.json()["row_count"] == 2


async def test_asset_http_import_and_from_asset(client):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"results": [{"sample_id": "h1", "label": "退款", "channel": "web"}, {"sample_id": "h2", "label": "物流", "channel": "app"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/rows"
    try:
        project = await create_project(client, "classification", "http 资产")
        preview = await client.post("/api/assets/preview", json={"source_config": {"url": url, "method": "GET"}})
        assert preview.status_code == 200, preview.text
        assert preview.json()["row_count"] == 2
        created = await client.post("/api/assets", json={"name": "http 表", "source_type": "http", "source_config": {"url": url, "method": "GET"}})
        assert created.status_code == 201, created.text
        asset = await wait_asset(client, created.json()["id"])
        assert asset["status"] == "ready" and asset["source_type"] == "http" and asset["row_count"] == 2
        referenced = await client.post("/api/datasets/from-asset", json={"project_id": project["id"], "asset_id": asset["id"], "name": "http 引用"})
        assert referenced.status_code == 201, referenced.text
        assert referenced.json()["asset_id"] == asset["id"]
    finally:
        server.shutdown()
        server.server_close()


async def test_annotation_agent_job_run_rerun_and_provenance(client, monkeypatch):
    from unittest.mock import AsyncMock
    from app.acp.judge import QoderJudge

    score = AsyncMock(return_value={"s1": {"text": '{"score": 8, "reason": "清楚"}'}, "s2": {"error": "模拟失败"}})
    monkeypatch.setattr(QoderJudge, "from_database", lambda: type("Judge", (), {"score": score, "identity": "test-identity", "agent_info": {"name": "Qoder"}})())
    project = await create_project(client, "generation", "标注作业")
    dataset = (await upload_mixed_dataset(client, project, [{"sample_id": "s1", "input": {"question": "q1"}}, {"sample_id": "s2", "input": {"question": "q2"}}])).json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "a1"}, {"sample_id": "s2", "prediction": "a2"}])
    job = await create_annotation_job(client, project, dataset, result["id"], name="Agent 标注")
    assert job["status"] == "pending" and job["revision"] == 0
    assert (await client.post(f"/api/annotations/{job['id']}/run")).status_code == 200
    job = await wait_annotation(client, job["id"])
    assert job["status"] == "ready" and job["revision"] == 1
    first_rs_id = job["revisions"][-1]["result_set_id"]
    rs = (await client.get(f"/api/results/{first_rs_id}")).json()
    assert rs["provider_type"] == "annotation" and rs["annotation_job_id"] == job["id"] and rs["annotation_revision"] == 1
    provenance = rs["provider_config"]["provenance"]
    assert provenance["annotator"] == "agent" and provenance["job_id"] == job["id"] and provenance["judge_identity"] == "test-identity"
    assert len(provenance["rubric_sha256"]) == 64 and provenance["rule_version"] == "v1"
    items = (await client.get(f"/api/results/{first_rs_id}/preview")).json()["items"]
    by_id = {row["sample_id"]: row["value"] for row in items}
    assert by_id["s1"]["score"] == 8 and by_id["s1"]["status"] == "scored"
    assert by_id["s2"]["status"] == "failed" and by_id["s2"]["score"] is None

    assert (await client.post(f"/api/annotations/{job['id']}/run")).status_code == 200
    job = await wait_annotation(client, job["id"])
    assert job["revision"] == 2
    second_rs_id = job["revisions"][-1]["result_set_id"]
    assert second_rs_id != first_rs_id
    assert (await client.get(f"/api/results/{first_rs_id}")).json()["status"] == "ready"
    assert len((await client.get("/api/annotations", params={"project_id": project["id"]})).json()) == 1
    assert (await client.get(f"/api/annotations/{job['id']}")).json()["revision"] == 2


async def test_annotation_human_import_validation_and_guards(client):
    project = await create_project(client, "generation", "人工标注")
    dataset = (await upload_mixed_dataset(client, project, [{"sample_id": "s1"}, {"sample_id": "s2"}])).json()
    job = await create_annotation_job(client, project, dataset, annotator="human", name="人工标注")
    assert (await client.post(f"/api/annotations/{job['id']}/run")).status_code == 400

    async def upload(items, name="scores.json"):
        data = json.dumps(items) if not isinstance(items, str) else items
        return await client.post(f"/api/annotations/{job['id']}/import", files={"file": (name, data, "text/plain")})

    assert (await upload([{"sample_id": "s1", "score": 11}])).status_code == 400
    assert (await upload([{"sample_id": "s1", "score": 8}, {"sample_id": "s1", "score": 7}])).status_code == 400
    assert (await upload([{"sample_id": "s1", "status": "failed"}])).status_code == 400
    assert (await upload([{"sample_id": "unknown", "score": 8}])).status_code == 400
    response = await upload([{"sample_id": "s1", "score": 8, "reviewer": "评审"}, {"sample_id": "s2", "status": "failed", "reason": "无法核实"}])
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["job"]["revision"] == 1 and payload["result_set"]["provider_type"] == "annotation"
    assert payload["result_set"]["provider_config"]["provenance"]["annotator"] == "human"
    items = (await client.get(f"/api/results/{payload['result_set']['id']}/preview")).json()["items"]
    assert {row["sample_id"] for row in items} == {"s1", "s2"}

    agent_job = await create_annotation_job(client, project, dataset, annotator="agent", name="Agent 标注")
    bad = await client.post(f"/api/annotations/{agent_job['id']}/import", files={"file": ("s.json", json.dumps([{"sample_id": "s1", "score": 8}]), "text/plain")})
    assert bad.status_code == 400


async def test_combination_per_source_prediction_and_reference(client):
    project = await create_project(client, "generation", "逐维来源")
    dataset = (await upload_mixed_dataset(client, project, [{"sample_id": "s1", "label": "old"}, {"sample_id": "s2", "label": "old"}])).json()
    main = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "new"}, {"sample_id": "s2", "prediction": "new"}])
    golden = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "new"}, {"sample_id": "s2", "prediction": "new"}])
    alternate = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "old"}, {"sample_id": "s2", "prediction": "old"}])
    dim = {"id": "ref", "name": "参考", "method": "reference", "scope": {"kind": "has_reference"}, "metric": {"type": "generation"}}
    base_payload = {"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": main["id"]}

    async def run_with(extra):
        response = await client.post("/api/runs", json={**base_payload, "combination": {"dimensions": [{**dim, **extra}]}})
        assert response.status_code == 201, response.text
        run = await wait_run(client, response.json()["id"])
        assert run["status"] == "completed", run
        return run["metric_results"][0]["metrics"]["exact_match"]

    assert await run_with({}) == 0.0
    assert await run_with({"reference_source": golden["id"]}) == 1.0
    assert await run_with({"prediction_source": alternate["id"]}) == 1.0


async def test_combination_missing_annotation_and_source_validation(client):
    project = await create_project(client, "generation", "缺失标注")
    dataset = (await upload_mixed_dataset(client, project, [{"sample_id": "s1"}, {"sample_id": "s2"}])).json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "a"}, {"sample_id": "s2", "prediction": "b"}])
    human_job = await create_annotation_job(client, project, dataset, annotator="human", name="部分人工")
    imported = await client.post(f"/api/annotations/{human_job['id']}/import", files={"file": ("s.json", json.dumps([{"sample_id": "s1", "score": 8}]), "text/plain")})
    derived_id = imported.json()["result_set"]["id"]
    payload = {"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"]}

    legacy = {**rule_dimension("judge", "agent", {"kind": "all"})}
    response = await client.post("/api/runs", json={**payload, "combination": {"dimensions": [legacy]}})
    assert response.status_code == 400 and "annotation_source" in response.json()["detail"]

    response = await client.post("/api/runs", json={**payload, "combination": {"dimensions": [{**legacy, "annotation_source": result["id"]}]}})
    assert response.status_code == 400 and "标注作业派生" in response.json()["detail"]

    response = await client.post("/api/runs", json={**payload, "combination": {"dimensions": [{**legacy, "annotation_source": "rs_missing"}]}})
    assert response.status_code == 400 and "不存在" in response.json()["detail"]

    response = await client.post("/api/runs", json={**payload, "combination": {"dimensions": [{**legacy, "annotation_source": derived_id}]}})
    assert response.status_code == 201, response.text
    run = await wait_run(client, response.json()["id"])
    assert run["status"] == "completed"
    cells = {row["sample_id"]: row["dimensions"]["judge"] for row in (await client.get(f"/api/runs/{run['id']}/samples")).json()["items"]}
    assert cells["s1"]["status"] == "scored" and cells["s1"]["score"] == 8
    assert cells["s2"]["status"] == "failed" and cells["s2"]["reason_code"] == "missing_annotation"
    assert cells["s1"]["provenance"]["annotator"] == "human"


async def test_legacy_inline_combination_run_still_readable(client, monkeypatch):
    from app.acp.judge import QoderJudge
    from app.db import SessionLocal
    from app.models import EvalRun

    monkeypatch.setattr(QoderJudge, "from_database", lambda: (_ for _ in ()).throw(AssertionError("不得调用模型")))
    project = await create_project(client, "generation", "历史运行")
    dataset = (await upload_mixed_dataset(client, project, [{"sample_id": "s1", "input": {"question": "q"}}])).json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "a"}])
    payload = {"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"]}
    dimensions = [rule_dimension("review", "human", {"kind": "all"})]
    runs = []
    for _ in range(2):
        response = await client.post("/api/runs", json={**payload, "combination": {"dimensions": dimensions}})
        runs.append(await wait_run(client, response.json()["id"]))
    legacy_run, candidate = runs
    with SessionLocal() as db:
        run = db.get(EvalRun, legacy_run["id"])
        plan = run.summary["combination"]
        plan["dimensions"].append({"id": "judge", "name": "旧版 inline", "method": "agent", "scope": {"kind": "all"},
                                   "rubric": "旧规则", "rule_version": "v0", "min_score": 0, "max_score": 10, "pass_threshold": 7})
        run.summary = {**run.summary, "combination": plan}
        db.commit()
    assert (await client.get(f"/api/runs/{legacy_run['id']}")).status_code == 200
    assert (await client.get(f"/api/runs/{legacy_run['id']}/samples")).status_code == 200
    report = await client.post("/api/reports", json={"project_id": project["id"], "run_id": legacy_run["id"]})
    assert report.status_code == 201, report.text
    comparison = await client.get(f"/api/runs/{candidate['id']}/compare", params={"baseline": legacy_run["id"]})
    assert comparison.status_code == 200, comparison.text
    assert comparison.json()["kind"] == "combination"