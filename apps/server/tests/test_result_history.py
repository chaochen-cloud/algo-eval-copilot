from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.db import SessionLocal
from app.models import ResultSet
from .test_api_flow import create_project, upload_csv_dataset


async def upload_predictions(client, project_id, dataset_id, content, filename="products.jsonl", **fields):
    response = await client.post(
        "/api/results/upload",
        data={"project_id": project_id, "dataset_id": dataset_id, "name": "产品输出历史", "task_type": "classification", **fields},
        files={"file": (filename, content.encode("utf-8"), "application/octet-stream")},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_history_preserves_csv_fields_and_supports_paged_preview(client):
    project = await create_project(client, name="历史 CSV 预览")
    dataset = await upload_csv_dataset(client, project["id"])
    result = await upload_predictions(
        client, project["id"], dataset["id"],
        'id,output,confidence,explanation\ns1,a,0.95,"第一行\n第二行"\ns2,b,,分类正确\n',
        filename="product-results.csv", sample_id_field="id", value_field="output",
    )
    history = (await client.get("/api/results", params={"project_id": project["id"]})).json()
    assert [row["id"] for row in history] == [result["id"]]
    assert history[0]["provider_config"]["filename"] == "product-results.csv"
    response = await client.get(f"/api/results/{result['id']}/preview", params={"limit": 1})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["view"] == "original"
    assert preview["fields"] == ["id", "output", "confidence", "explanation"]
    assert preview["dataset_name"] == dataset["name"]
    assert preview["result_set"]["value_field"] == "output"
    assert preview["items"] == [{"id": "s1", "output": "a", "confidence": "0.95", "explanation": "第一行\n第二行"}]
    assert preview["total"] == 2 and preview["offset"] == 0 and preview["limit"] == 1
    second = (await client.get(f"/api/results/{result['id']}/preview", params={"limit": 1, "offset": 1})).json()
    assert second["items"] == [{"id": "s2", "output": "b", "confidence": None, "explanation": "分类正确"}]
    empty = (await client.get(f"/api/results/{result['id']}/preview", params={"offset": 10})).json()
    assert empty["items"] == [] and empty["total"] == 2
    assert (await client.get("/api/runs", params={"project_id": project["id"]})).json() == []


@pytest.mark.parametrize("format", ["jsonl", "array", "wrapped"])
async def test_history_previews_structured_product_outputs(client, format):
    project = await create_project(client, name=f"结构化历史 {format}")
    dataset = await upload_csv_dataset(client, project["id"])
    rows = [
        {"sample_id": "s1", "prediction": {"answer": "退款", "citations": ["doc1"]}, "confidence": 0.9},
        {"sample_id": "s2", "prediction": ["a", "b"], "extra": {"ok": True}},
        {"sample_id": "s3", "prediction": None, "extra": "<b>产品原始文本</b>"},
    ]
    content = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) if format == "jsonl" else json.dumps(rows if format == "array" else {"results": rows}, ensure_ascii=False)
    filename = "product.jsonl" if format != "wrapped" else "product.json"
    result = await upload_predictions(client, project["id"], dataset["id"], content, filename)
    response = await client.get(f"/api/results/{result['id']}/preview")
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["items"] == rows and preview["total"] == 3
    assert preview["fields"] == ["sample_id", "prediction", "confidence", "extra"]
    assert preview["view"] == "original"


async def test_history_shows_normalized_records_without_original_file(client):
    project = await create_project(client, name="历史规范化记录")
    dataset = await upload_csv_dataset(client, project["id"])
    result = await upload_predictions(client, project["id"], dataset["id"], '{"sample_id":"s1","prediction":"a"}')
    with SessionLocal() as db:
        directory = Path(db.get(ResultSet, result["id"]).artifact_path).parent
    (directory / "source.jsonl").unlink()
    response = await client.get(f"/api/results/{result['id']}/preview")
    assert response.status_code == 200, response.text
    assert response.json()["view"] == "normalized"
    assert response.json()["items"] == [{"sample_id": "s1", "value": "a"}]
    assert response.json()["fields"] == ["sample_id", "value"]
    (directory / "rows.jsonl").unlink()
    assert (await client.get(f"/api/results/{result['id']}/preview")).status_code == 404


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
async def test_history_rejects_invalid_pagination(client, params):
    assert (await client.get("/api/results/nonexistent/preview", params=params)).status_code == 422


@pytest.mark.parametrize("status", ["pending", "running", "failed"])
async def test_history_does_not_preview_unready_results(client, status):
    project = await create_project(client, name=f"历史状态 {status}")
    dataset = await upload_csv_dataset(client, project["id"])
    result = await upload_predictions(client, project["id"], dataset["id"], '{"sample_id":"s1","prediction":"a"}')
    with SessionLocal() as db:
        db.get(ResultSet, result["id"]).status = status
        db.commit()
    response = await client.get(f"/api/results/{result['id']}/preview")
    assert response.status_code == 409 and "尚未就绪" in response.json()["detail"]


async def test_history_filters_project_dataset_and_keeps_latest_upload_first(client):
    first_project = await create_project(client, name="历史项目一")
    second_project = await create_project(client, name="历史项目二")
    first_dataset = await upload_csv_dataset(client, first_project["id"])
    second_dataset = await upload_csv_dataset(client, second_project["id"])
    older = await upload_predictions(client, first_project["id"], first_dataset["id"], '{"sample_id":"s1","prediction":"a"}')
    newest = await upload_predictions(client, first_project["id"], first_dataset["id"], '{"sample_id":"s1","prediction":"b"}')
    other = await upload_predictions(client, second_project["id"], second_dataset["id"], '{"sample_id":"s1","prediction":"c"}')
    history = (await client.get("/api/results", params={"project_id": first_project["id"], "dataset_id": first_dataset["id"]})).json()
    assert [row["id"] for row in history] == [newest["id"], older["id"]]
    assert other["id"] not in {row["id"] for row in history}
    assert (await client.get("/api/results", params={"project_id": first_project["id"], "dataset_id": second_dataset["id"]})).json() == []
    assert (await client.get("/api/results/unknown/preview")).status_code == 404


async def test_history_preview_refuses_outside_source_symlinks(client, tmp_path):
    project = await create_project(client, name="历史路径安全")
    dataset = await upload_csv_dataset(client, project["id"])
    result = await upload_predictions(client, project["id"], dataset["id"], '{"sample_id":"s1","prediction":"a"}')
    with SessionLocal() as db:
        source = Path(db.get(ResultSet, result["id"]).artifact_path).parent / "source.jsonl"
    outside = tmp_path / "outside.jsonl"
    outside.write_text('{"sample_id":"outside","prediction":"不应读取"}', encoding="utf-8")
    source.unlink()
    source.symlink_to(outside)
    response = await client.get(f"/api/results/{result['id']}/preview")
    assert response.status_code == 409
    assert "不应读取" not in response.text
