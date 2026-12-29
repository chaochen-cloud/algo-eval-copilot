from __future__ import annotations

import csv
import io
import json

import pytest
from openpyxl import load_workbook

from app.eval.wide_table import build_table, xlsx_safe


@pytest.fixture(autouse=True)
async def _cleanup_demo(client):
    yield
    prev = await client.get("/api/projects/demo-workflow/deletion-preview")
    if prev.status_code == 200:
        data = prev.json()
        if data.get("can_delete"):
            await client.request("DELETE", "/api/projects/demo-workflow", json={
                "confirmed": True, "confirm_name": data["name"], "confirmation_token": data["confirmation_token"],
            })


def _rows():
    return [
        {"sample_id": "s1", "input": {"title": "t1", "question": "q1"}, "label": {"a": 1}, "prediction": {"title": "p1"},
         "metadata": {"topic": "web"}, "scores": {}, "dimensions": {
             "ref": {"status": "scored", "source": "reference", "score": 1.0, "reason": "ok", "scores": {"exact_match": 1.0}},
             "jud": {"status": "pending", "source": "agent", "reason": "待评"},
         }},
        {"sample_id": "s2", "input": {"title": "t2"}, "label": None, "prediction": "scalar",
         "metadata": {"topic": "app"}, "scores": {}, "dimensions": {
             "ref": {"status": "not_applicable", "source": "reference", "reason": "缺参考"},
             "jud": {"status": "scored", "source": "agent", "score": 8.0, "reason": "good"},
         }},
    ]


PLAN = {"dimensions": [{"id": "ref", "name": "参考"}, {"id": "jud", "name": "评审"}]}


def test_build_table_folded_and_expanded():
    headers, table = build_table(_rows(), PLAN, "folded", None)
    assert headers == ["sample_id", "input", "label", "prediction", "metadata", "ref", "jud"]
    assert json.loads(table[0][headers.index("ref")])["score"] == 1.0
    assert json.loads(table[0][headers.index("input")])["title"] == "t1"

    headers, table = build_table(_rows(), PLAN, "expanded", None)
    for expected in ("sample_id", "label", "input.title", "input.question", "prediction.title", "prediction",
                     "metadata.topic", "ref.status", "ref.score", "ref.reason", "ref.scores.exact_match",
                     "jud.status", "jud.score", "jud.reason"):
        assert expected in headers, headers
    row = dict(zip(headers, table[1]))
    assert row["prediction"] == "scalar"
    assert row["jud.score"] == "8.0"
    assert row["ref.scores.exact_match"] == ""


def test_build_table_dimension_filter_and_fallback():
    headers, _ = build_table(_rows(), PLAN, "folded", ["jud"])
    assert "jud" in headers and "ref" not in headers
    with pytest.raises(ValueError):
        build_table(_rows(), PLAN, "folded", ["nope"])
    rows = [{"sample_id": "s1", "scores": {"accuracy": 0.5}, "dimensions": {}}]
    headers, table = build_table(rows, None, "expanded", ["ignored"])
    assert headers == ["sample_id", "label", "input", "prediction", "metadata", "scores.accuracy"]
    headers, table = build_table(rows, None, "folded", None)
    assert headers[-1] == "scores"
    assert json.loads(table[0][-1]) == {"accuracy": 0.5}


def test_xlsx_safe_truncation():
    assert len(xlsx_safe("x" * 40000)) <= 32767
    assert xlsx_safe("x" * 40000).endswith("…[truncated]")
    assert xlsx_safe("a\x00b") == "ab"


async def _demo(client):
    response = await client.post("/api/demo/workflow")
    assert response.status_code == 201
    demo = response.json()
    return demo, demo["project"]["workflow"]["stage3"]["runId"]


async def test_export_csv_folded_and_expanded(client):
    demo, run_id = await _demo(client)
    judge_id, completeness_id = demo["jobs"][1]["id"], demo["jobs"][2]["id"]
    resp = await client.get(f"/api/runs/{run_id}/wide-table/export?format=csv&mode=folded")
    assert resp.status_code == 200, resp.text
    assert resp.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert len(rows) == 10
    assert {"sample_id", "input", "label", "prediction", "metadata", judge_id, completeness_id} <= set(rows[0])
    assert json.loads(rows[0][judge_id])["status"] == "scored"

    resp = await client.get(f"/api/runs/{run_id}/wide-table/export?format=csv&mode=expanded")
    assert resp.status_code == 200
    headers = next(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert "input.title" in headers and f"{judge_id}.status" in headers and f"{judge_id}.score" in headers and f"{judge_id}.reason" in headers
    assert f"{completeness_id}.status" in headers


async def test_export_dimension_filter_and_errors(client):
    demo, run_id = await _demo(client)
    judge_id, completeness_id = demo["jobs"][1]["id"], demo["jobs"][2]["id"]
    resp = await client.get(f"/api/runs/{run_id}/wide-table/export?dimensions={judge_id}")
    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert judge_id in rows[0] and completeness_id not in rows[0]
    assert (await client.get(f"/api/runs/{run_id}/wide-table/export?dimensions=nope")).status_code == 400
    assert (await client.get(f"/api/runs/{run_id}/wide-table/export?format=pdf")).status_code == 422
    assert (await client.get(f"/api/runs/{run_id}/wide-table/export?mode=wide")).status_code == 422
    assert (await client.get("/api/runs/run_missing/wide-table/export")).status_code == 404


async def test_export_xlsx(client):
    demo, run_id = await _demo(client)
    judge_id = demo["jobs"][1]["id"]
    resp = await client.get(f"/api/runs/{run_id}/wide-table/export?format=xlsx&mode=expanded")
    assert resp.status_code == 200
    assert "spreadsheetml" in resp.headers["content-type"]
    wb = load_workbook(io.BytesIO(resp.content))
    ws = wb.active
    headers = [cell.value for cell in next(ws.iter_rows(min_row=1, max_row=1))]
    assert f"{judge_id}.score" in headers
    assert ws.max_row == 11


async def test_export_non_combination_and_not_completed(client, monkeypatch):
    from .test_api_flow import create_project, upload_csv_dataset, upload_result, wait_run

    project = await create_project(client)
    dataset = await upload_csv_dataset(client, project["id"])
    result = await upload_result(client, project["id"], dataset["id"], [{"sample_id": f"s{i}", "prediction": "a"} for i in range(1, 5)])
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "name": "普通", "metric_specs": [{"type": "classification", "params": {"average": "macro"}}]})
    assert response.status_code == 201
    run_id = response.json()["id"]
    run = await wait_run(client, run_id)
    resp = await client.get(f"/api/runs/{run_id}/wide-table/export?mode=expanded")
    headers = next(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert any(h.startswith("scores.") for h in headers)

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.routes.execute_run", _noop)
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"], "result_set_id": result["id"], "name": "未完成", "metric_specs": [{"type": "classification", "params": {"average": "macro"}}]})
    pending_id = response.json()["id"]
    assert (await client.get(f"/api/runs/{pending_id}/wide-table/export")).status_code == 409


async def test_export_reflects_human_backfill(client):
    from .test_api_flow import create_annotation_job, create_project, upload_mixed_dataset, upload_structured_result, wait_run

    project = await create_project(client, "generation", "旧人评链路")
    dataset = (await upload_mixed_dataset(client, project, [{"sample_id": "s1", "label": "a"}, {"sample_id": "s2", "label": "b"}])).json()
    result = await upload_structured_result(client, project, dataset, [{"sample_id": "s1", "prediction": "a"}, {"sample_id": "s2", "prediction": "b"}])
    job = await create_annotation_job(client, project, dataset, annotator="human", name="人工复核")
    dim_id = job["id"]
    response = await client.post("/api/runs", json={"project_id": project["id"], "dataset_id": dataset["id"],
                                                   "result_set_id": result["id"], "annotation_jobs": [dim_id]})
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    await wait_run(client, run_id)
    samples = (await client.get(f"/api/runs/{run_id}/samples?limit=50")).json()["items"]
    pending = [r["sample_id"] for r in samples if (r["dimensions"].get(dim_id) or {}).get("status") == "pending"]
    assert pending
    run = (await client.get(f"/api/runs/{run_id}")).json()
    revision = run["summary"]["combination"]["revision"]
    payload = [{"sample_id": sid, "dimension_id": dim_id, "score": 9, "reason": "补评"} for sid in pending]
    resp = await client.post(f"/api/runs/{run_id}/human-scores", data={"expected_revision": str(revision)},
                             files={"file": ("s.json", json.dumps(payload), "application/json")})
    assert resp.status_code == 200, resp.text
    resp = await client.get(f"/api/runs/{run_id}/wide-table/export?mode=folded")
    rows = {r["sample_id"]: r for r in csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")))}
    assert json.loads(rows[pending[0]][dim_id])["status"] == "scored"


async def test_report_dimensions_filter(client):
    demo, run_id = await _demo(client)
    judge_id = demo["jobs"][1]["id"]
    response = await client.post("/api/reports", json={"project_id": demo["project"]["id"], "kind": "run", "run_id": run_id, "config": {"dimensions": [judge_id]}})
    assert response.status_code == 201, response.text
    report = response.json()
    markdown = (await client.get(f"/api/reports/{report['id']}")).json()["markdown"]
    assert "多字段评审" in markdown
    assert "报价要素完整性" not in markdown
    import zipfile
    download = await client.get(f"/api/reports/{report['id']}/download")
    assert download.status_code == 200
    bundle = zipfile.ZipFile(io.BytesIO(download.content))
    names = bundle.namelist()
    assert any(n.endswith("candidate_samples.jsonl") for n in names)