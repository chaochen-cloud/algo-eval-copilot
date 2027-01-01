from __future__ import annotations

import json

from .conftest import wait_until
from .test_eval_flow import _project, _spec_body

CSV = "sample_id,question,answer\nq1,问题1,回答1\nq2,问题2,回答2\nq3,问题3,回答3\n"


async def _fake_report(rows, spec, counters, **kwargs):
    return {
        "metric_config": {"metrics": []},
        "metrics": {"total_rows": len(rows), "filtered_rows": len(rows), "overall": [], "groups": {}},
        "markdown": "# 流水线报告",
        "template": "comprehensive",
    }


async def _setup(client, monkeypatch, inspection_cfg=None):
    monkeypatch.setattr("app.services.pipeline.generate_ai_report", _fake_report)
    proj = await _project(client)
    pid = proj["id"]
    spec = (await client.post(f"/api/projects/{pid}/eval-specs", json=_spec_body())).json()
    wf = {
        "specId": spec["id"],
        "executionConfig": {"simulated": True, "concurrency": 2},
        "reportConfig": {"template": "comprehensive"},
        "stage": 2,
    }
    if inspection_cfg:
        wf["inspectionConfig"] = inspection_cfg
    await client.patch(f"/api/projects/{pid}", json={"workflow": wf})
    return pid


async def _post_run(client, pid, **form):
    data = {"simulated": "true", **{k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in form.items()}}
    return await client.post(
        f"/api/projects/{pid}/pipeline-runs",
        data=data, files={"file": ("t.csv", CSV.encode(), "text/csv")},
    )


async def _wait_run(client, run_id, statuses=("succeeded", "failed", "cancelled", "awaiting_inspection")):
    async def done():
        r = (await client.get(f"/api/pipeline-runs/{run_id}")).json()
        return r if r["status"] in statuses else None

    return await wait_until(done, timeout=30)


async def test_pipeline_happy_path_skip_inspection(client, monkeypatch):
    pid = await _setup(client, monkeypatch)
    r = await _post_run(client, pid)
    assert r.status_code == 201, r.text
    run = await _wait_run(client, r.json()["id"])
    assert run["status"] == "succeeded", run
    assert run["report_id"] and run["execution_id"] and run["eval_table_id"]
    report = (await client.get(f"/api/eval-reports/{run['report_id']}")).json()
    assert report["metrics"]["filtered_rows"] == 3
    proj = (await client.get(f"/api/projects/{pid}")).json()
    assert proj["workflow"]["stage"] == 5 and proj["workflow"]["reportId"] == run["report_id"]


async def test_pipeline_inspection_pause_and_continue(client, monkeypatch):
    pid = await _setup(client, monkeypatch, inspection_cfg={"ratio": 1.0})
    r = await _post_run(client, pid, inspection=True)
    assert r.status_code == 201, r.text
    run = await _wait_run(client, r.json()["id"])
    assert run["status"] == "awaiting_inspection", run
    # 未评完继续 → 409
    assert (await client.post(f"/api/pipeline-runs/{run['id']}/continue")).status_code == 409
    items = (await client.get(f"/api/executions/{run['execution_id']}/inspection/items")).json()["items"]
    for it in items:
        assert (await client.patch(f"/api/executions/{run['execution_id']}/inspection/items/{it['sample_id']}", json={"verdict": "correct"})).status_code == 200
    cont = await client.post(f"/api/pipeline-runs/{run['id']}/continue")
    assert cont.status_code == 200, cont.text
    done = await _wait_run(client, run["id"], statuses=("succeeded", "failed"))
    assert done["status"] == "succeeded", done
    # 幂等：再次 continue 直接返回
    again = await client.post(f"/api/pipeline-runs/{run['id']}/continue")
    assert again.status_code == 200 and again.json()["report_id"] == done["report_id"]


async def test_pipeline_missing_config_400(client, monkeypatch):
    proj = await _project(client)
    r = await _post_run(client, proj["id"])
    assert r.status_code == 400
    assert "请先配置" in r.json()["detail"]


async def test_pipeline_concurrent_run_rejected(client, monkeypatch):
    pid = await _setup(client, monkeypatch, inspection_cfg={"ratio": 1.0})
    r = await _post_run(client, pid, inspection=True)
    run = await _wait_run(client, r.json()["id"])
    assert run["status"] == "awaiting_inspection"
    second = await _post_run(client, pid)
    assert second.status_code == 409


async def test_pipeline_cancel(client, monkeypatch):
    pid = await _setup(client, monkeypatch, inspection_cfg={"ratio": 1.0})
    r = await _post_run(client, pid, inspection=True)
    run = await _wait_run(client, r.json()["id"])
    assert run["status"] == "awaiting_inspection"
    c = await client.post(f"/api/pipeline-runs/{run['id']}/cancel")
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    assert (await client.post(f"/api/pipeline-runs/{run['id']}/cancel")).status_code == 409


async def test_pipeline_failed_execution_marks_run_failed(client, monkeypatch):
    pid = await _setup(client, monkeypatch)

    async def fail_execution(execution_id, **kwargs):
        from app.db import SessionLocal
        from app.models import Execution
        from app.utils import now_utc

        with SessionLocal() as db:
            exe = db.get(Execution, execution_id)
            exe.status = "failed"
            exe.error = "模拟执行失败"
            exe.finished_at = now_utc()
            db.commit()

    monkeypatch.setattr("app.services.pipeline.execute_execution", fail_execution)
    r = await _post_run(client, pid)
    run = await _wait_run(client, r.json()["id"])
    assert run["status"] == "failed" and "模拟执行失败" in (run["error"] or "")

async def test_pipeline_report_overrides_passed_to_ai_report(client, monkeypatch):
    seen = {}

    async def capture(rows, spec, counters, **kwargs):
        seen.update(kwargs)
        return await _fake_report(rows, spec, counters, **kwargs)

    pid = await _setup(client, monkeypatch)
    monkeypatch.setattr("app.services.pipeline.generate_ai_report", capture)
    r = await _post_run(client, pid, report_template="diagnosis", report_model="auto")
    assert r.status_code == 201, r.text
    run = await _wait_run(client, r.json()["id"])
    assert run["status"] == "succeeded", run
    assert seen["template"] == "diagnosis" and seen["model"] == "auto"


async def test_pipeline_report_preset_by_name_or_id(client, monkeypatch):
    seen = {}

    async def capture(rows, spec, counters, **kwargs):
        seen.update(kwargs)
        return await _fake_report(rows, spec, counters, **kwargs)

    pid = await _setup(client, monkeypatch)
    proj = (await client.get(f"/api/projects/{pid}")).json()
    wf = dict(proj["workflow"])
    wf["reportPresets"] = [{"id": "rp_test1", "name": "测试预设", "template": "diagnosis", "model": "auto", "created_at": "2027-01-01T00:00:00Z"}]
    await client.patch(f"/api/projects/{pid}", json={"workflow": wf})
    monkeypatch.setattr("app.services.pipeline.generate_ai_report", capture)
    r = await _post_run(client, pid, report_preset="测试预设")
    assert r.status_code == 201, r.text
    run = await _wait_run(client, r.json()["id"])
    assert run["status"] == "succeeded", run
    assert seen["template"] == "diagnosis" and seen["model"] == "auto"
    bad = await _post_run(client, pid, report_preset="不存在的预设")
    assert bad.status_code == 400
