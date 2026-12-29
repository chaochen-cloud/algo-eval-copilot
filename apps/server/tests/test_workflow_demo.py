from __future__ import annotations

import asyncio
import subprocess

import pytest


@pytest.fixture
def forbid_model(monkeypatch):
    from app.acp.judge import QoderJudge

    def _raise(*args, **kwargs):
        raise AssertionError("全流程示例不得启动模型裁判或子进程")

    monkeypatch.setattr(QoderJudge, "from_database", _raise)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", _raise)
    monkeypatch.setattr(subprocess, "Popen", _raise)


async def test_workflow_demo_seed_completes_all_four_stages_without_stale(client, forbid_model):
    response = await client.post("/api/demo/workflow")
    assert response.status_code == 201
    demo = response.json()
    assert demo["created"] is True

    project = demo["project"]
    assert project["task_type"] == "structured"
    assert project["metric_specs"] == []
    wf = project["workflow"]
    assert wf["version"] == 1 and wf["stage"] == 4

    # Stage 1: ready upload dataset carrying its own import provenance.
    dataset = demo["dataset"]
    assert "asset" not in demo
    assert dataset["source_type"] == "upload" and dataset["status"] == "ready"
    assert dataset["row_count"] == 10
    assert dataset["source_config"] == {"filename": "demo_workflow_rfq.jsonl", "suffix": ".jsonl"}
    assert dataset["reference_policy"] == "optional"
    assert wf["datasetId"] == dataset["id"]
    assert "assetId" not in wf
    assert wf["datasetChecksum"] == dataset["checksum"]

    # Stage 2: model-free generate + judge jobs with simulated derived sets.
    gen_job, judge_job = demo["jobs"]
    assert gen_job["mode"] == "generate" and gen_job["status"] == "ready"
    assert judge_job["mode"] == "judge" and judge_job["status"] == "ready"
    assert gen_job["output_schema"] == {"title": "string", "description": "string", "quantity": "string", "quantityUnit": "string"}
    assert set(judge_job["output_schema"]) == {
        "clarity_score", "completeness_score", "accuracy_score", "actionability_score",
        "overall_verdict", "risk_flags", "reason",
    }
    results = (await client.get(f"/api/results?project_id={project['id']}")).json()
    by_provider = {rs["provider_type"]: rs for rs in results}
    gen_rs, judge_rs = by_provider["generation"], by_provider["annotation"]
    assert gen_rs["status"] == "ready" and judge_rs["status"] == "ready"
    assert gen_rs["provider_config"]["provenance"]["simulated"] is True
    assert judge_rs["provider_config"]["provenance"]["simulated"] is True
    assert judge_job["source_result_set_id"] == gen_rs["id"]
    assert gen_job["revision"] == judge_job["revision"] == 1

    stage2 = wf["stage2"]
    assert stage2["kind"] == "generate"
    assert stage2["resultSetId"] == gen_rs["id"] and stage2["jobId"] == gen_job["id"]
    assert stage2["annotationRevision"] == gen_job["revision"]
    assert stage2["config"]["simulated"] is True
    assert "judgeJobId" not in stage2 and "judgeResultSetId" not in stage2
    assert stage2["configFingerprint"] == stage2["appliedFingerprint"] is not None
    assert gen_rs["dataset_id"] == wf["datasetId"]

    # Stage 3: completed combination run with three dimensions and human revision 2.
    run = demo["run"]
    assert run["status"] == "completed" and run["task_type"] == "structured"
    plan = run["summary"]["combination"]
    assert plan["revision"] == 2
    dims = {d["id"]: d for d in plan["dimensions"]}
    assert dims["reference"]["method"] == "human" and dims["reference"]["scope"]["kind"] == "has_reference"
    assert dims["reference"]["prediction_source"] == gen_rs["id"]
    assert dims["judge"]["method"] == "agent" and dims["judge"]["annotation_source"] == judge_rs["id"]
    assert dims["review"]["method"] == "human" and dims["review"]["scope"]["kind"] == "all"
    assert dims["review"]["prediction_source"] == gen_rs["id"]
    summaries = {s["id"]: s for s in run["metric_results"]}
    assert summaries["reference"]["counts"] == {
        "total": 10, "applicable": 5, "scored": 2, "pending": 2, "failed": 1, "not_applicable": 5,
    }
    assert summaries["judge"]["counts"]["scored"] == 10
    assert summaries["review"]["counts"] == {
        "total": 10, "applicable": 10, "scored": 2, "pending": 7, "failed": 1, "not_applicable": 0,
    }
    stage3 = wf["stage3"]
    assert stage3["runId"] == run["id"]
    assert stage3["combination"]["dimensions"] == plan["dimensions"]
    assert stage3["sliceFields"] == ["topic"]
    assert stage3["judgeJobs"] == [{"jobId": judge_job["id"], "resultSetId": judge_rs["id"]}]
    assert stage3["revisionSnapshot"] == {judge_job["id"]: judge_job["revision"]}
    assert stage3["configFingerprint"] == stage3["appliedFingerprint"] is not None
    assert run["dataset_id"] == wf["datasetId"]

    # Stage 4: report exists and is readable; reportConfig null means all sections.
    assert wf["stage4"]["reportId"] == demo["report_id"]
    assert wf["stage4"]["reportConfig"] is None
    assert wf["stage4"]["configFingerprint"] == wf["stage4"]["appliedFingerprint"] is not None
    report = (await client.get(f"/api/reports/{demo['report_id']}")).json()
    assert report["run_id"] == run["id"]
    assert report["markdown"].strip()

    # Sample-level human states match the prefill.
    samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()["items"]
    by_id = {row["sample_id"]: row for row in samples}
    assert by_id["wf-001"]["dimensions"]["reference"]["status"] == "scored"
    assert by_id["wf-003"]["dimensions"]["reference"]["status"] == "failed"
    assert by_id["wf-005"]["dimensions"]["reference"]["status"] == "pending"
    assert by_id["wf-006"]["dimensions"]["reference"]["status"] == "not_applicable"
    assert by_id["wf-006"]["dimensions"]["review"]["status"] == "scored"
    assert by_id["wf-007"]["dimensions"]["review"]["status"] == "failed"
    assert by_id["wf-009"]["dimensions"]["review"]["status"] == "pending"
    assert by_id["wf-001"]["dimensions"]["judge"]["status"] == "scored"


async def test_workflow_demo_reuse_is_idempotent(client, forbid_model):
    first = (await client.post("/api/demo/workflow")).json()
    second = (await client.post("/api/demo/workflow")).json()
    assert second["created"] is False
    assert second["project"]["id"] == first["project"]["id"]
    assert second["dataset"]["id"] == first["dataset"]["id"]
    assert second["run"]["id"] == first["run"]["id"]
    assert second["report_id"] == first["report_id"]
    assert second["project"]["workflow"] == first["project"]["workflow"]
    project_id = first["project"]["id"]
    runs = (await client.get(f"/api/runs?project_id={project_id}")).json()
    jobs = (await client.get(f"/api/annotations?project_id={project_id}")).json()
    results = (await client.get(f"/api/results?project_id={project_id}")).json()
    assert len(runs) == 1 and len(jobs) == 2 and len(results) == 2


async def test_workflow_demo_concurrent_seed_reuses_single_project(client, forbid_model):
    first, second = await asyncio.gather(
        client.post("/api/demo/workflow"), client.post("/api/demo/workflow"),
    )
    assert first.status_code == second.status_code == 201
    assert first.json()["project"]["id"] == second.json()["project"]["id"]
    assert sum([first.json()["created"], second.json()["created"]]) <= 1
    project_id = first.json()["project"]["id"]
    runs = (await client.get(f"/api/runs?project_id={project_id}")).json()
    assert len(runs) == 1


async def test_workflow_demo_simulated_jobs_rerun_without_model(client, forbid_model):
    from .conftest import wait_until

    response = await client.post("/api/demo/workflow")
    assert response.status_code == 201
    demo = response.json()
    gen_job, judge_job = demo["jobs"]
    for job in (gen_job, judge_job):
        resp = await client.post(f"/api/annotations/{job['id']}/run")
        assert resp.status_code == 200, resp.text

    async def done():
        states = [(await client.get(f"/api/annotations/{j['id']}")).json() for j in (gen_job, judge_job)]
        return states if all(s["revision"] >= 2 and s["status"] in ("ready", "failed") for s in states) else None

    states = await wait_until(done, timeout=15.0)
    for state in states:
        assert state["status"] == "ready", state
        assert state["revisions"][-1]["provenance"]["simulated"] is True
    judge_rs = states[1]["revisions"][-1]["result_set_id"]
    items = (await client.get(f"/api/results/{judge_rs}/preview")).json()["items"]
    assert all(row["value"]["status"] == "scored" for row in items)
    assert "模拟裁判" in items[0]["value"]["reason"]
