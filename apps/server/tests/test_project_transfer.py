from __future__ import annotations

import io
import json
import zipfile

from .conftest import wait_until
from .test_eval_flow import _project, _spec_body, _upload_table


async def _simulated_run_with_report(client, pid):
    table = await _upload_table(client, pid)
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    exe = (
        await client.post(
            "/api/executions",
            json={
                "project_id": pid,
                "eval_table_id": table["id"],
                "eval_spec_id": spec["id"],
                "simulated": True,
                "concurrency": 2,
            },
        )
    ).json()

    async def done():
        e = (await client.get(f"/api/executions/{exe['id']}")).json()
        return e if e["status"] in ("succeeded", "failed", "cancelled") else None

    final = await wait_until(done, timeout=20)
    assert final["status"] == "succeeded"
    metric_config = {"metrics": [{"field": "quality.score", "agg": "mean"}]}
    r = await client.post(f"/api/executions/{exe['id']}/reports", json={"metric_config": metric_config})
    assert r.status_code == 201, r.text
    report = r.json()
    await client.patch(
        f"/api/projects/{pid}",
        json={
            "workflow": {
                "evalTableId": table["id"],
                "specId": spec["id"],
                "executionId": exe["id"],
                "reportId": report["id"],
            }
        },
    )
    return table, spec, final, report


async def test_eval_export_import_round_trip(client):
    proj = await _project(client, "导出源项目")
    pid = proj["id"]
    table, spec, exe, report = await _simulated_run_with_report(client, pid)

    preview = (await client.get(f"/api/projects/{pid}/export-preview")).json()
    assert preview["can_export"] is True
    assert preview["counts"]["eval_tables"] == 1

    exp = await client.post(f"/api/projects/{pid}/export")
    assert exp.status_code == 200
    assert exp.headers["content-type"] == "application/zip"
    blob = exp.content
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["scope"] == "eval"
    assert len(manifest["eval_tables"]) == 1

    prev = await client.post("/api/projects/import/preview", files={"file": ("x.aecproj.zip", blob, "application/zip")})
    assert prev.status_code == 200
    assert prev.json()["counts"]["executions"] == 1

    imported = await client.post(
        "/api/projects/import",
        files={"file": ("x.aecproj.zip", blob, "application/zip")},
        data={"name": "导入后的项目"},
    )
    assert imported.status_code == 201, imported.text
    body = imported.json()
    new_pid = body["project_id"]
    assert body["name"] == "导入后的项目"
    assert new_pid != pid

    new_proj = (await client.get(f"/api/projects/{new_pid}")).json()
    wf = new_proj["workflow"]
    assert wf.get("evalTableId") and wf["evalTableId"] != table["id"]
    assert wf.get("reportId") and wf["reportId"] != report["id"]

    rows = (await client.get(f"/api/eval-tables/{wf['evalTableId']}/rows")).json()
    assert rows["total"] == 3

    wide = (await client.get(f"/api/executions/{wf['executionId']}/wide-rows")).json()["items"]
    assert len(wide) == 3 and "quality.score" in wide[0]

    rpt = (await client.get(f"/api/eval-reports/{wf['reportId']}")).json()
    assert rpt["metrics"]

    source_wide = (await client.get(f"/api/executions/{exe['id']}/wide-rows")).json()["items"]
    assert source_wide[0]["quality.score"] == wide[0]["quality.score"]


async def test_export_blocked_when_table_running(client):
    proj = await _project(client)
    pid = proj["id"]
    table = await _upload_table(client, pid)

    from app.db import SessionLocal
    from app.models import EvalTable

    with SessionLocal() as db:
        row = db.get(EvalTable, table["id"])
        row.status = "running"
        db.commit()

    preview = (await client.get(f"/api/projects/{pid}/export-preview")).json()
    assert preview["can_export"] is False
    exp = await client.post(f"/api/projects/{pid}/export")
    assert exp.status_code == 409