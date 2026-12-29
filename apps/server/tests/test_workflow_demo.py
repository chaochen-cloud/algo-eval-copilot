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
    assert wf["version"] == 3 and wf["stage"] == 4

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
    gen_job, judge_job, completeness_job = demo["jobs"]
    assert gen_job["mode"] == "generate" and gen_job["status"] == "ready"
    assert judge_job["mode"] == "judge" and judge_job["status"] == "ready"
    assert completeness_job["mode"] == "judge" and completeness_job["status"] == "ready"
    assert completeness_job["output_schema"] == {"completeness_score": "number"}
    assert gen_job["output_schema"] == {"title": "string", "description": "string", "quantity": "string", "quantityUnit": "string"}
    assert set(judge_job["output_schema"]) == {
        "clarity_score", "completeness_score", "accuracy_score", "actionability_score",
        "overall_verdict", "risk_flags", "reason",
    }
    results = (await client.get(f"/api/results?project_id={project['id']}")).json()
    gen_rs = next(rs for rs in results if rs["provider_type"] == "generation")
    judge_rs = next(rs for rs in results if rs["annotation_job_id"] == judge_job["id"])
    completeness_rs = next(rs for rs in results if rs["annotation_job_id"] == completeness_job["id"])
    assert gen_rs["status"] == "ready" and judge_rs["status"] == "ready" and completeness_rs["status"] == "ready"
    assert gen_rs["provider_config"]["provenance"]["simulated"] is True
    assert judge_rs["provider_config"]["provenance"]["simulated"] is True
    assert completeness_rs["provider_config"]["provenance"]["simulated"] is True
    assert judge_job["source_result_set_id"] == gen_rs["id"]
    assert gen_job["revision"] == judge_job["revision"] == completeness_job["revision"] == 1

    stage2 = wf["stage2"]
    assert stage2["kind"] == "generate"
    assert stage2["resultSetId"] == gen_rs["id"] and stage2["jobId"] == gen_job["id"]
    assert stage2["annotationRevision"] == gen_job["revision"]
    assert stage2["config"]["simulated"] is True
    assert "judgeJobId" not in stage2 and "judgeResultSetId" not in stage2
    assert stage2["configFingerprint"] == stage2["appliedFingerprint"] is not None
    assert gen_rs["dataset_id"] == wf["datasetId"]

    # Stage 3: completed wide-table snapshot run with two machine (agent) score columns.
    run = demo["run"]
    assert run["status"] == "completed" and run["task_type"] == "structured"
    plan = run["summary"]["combination"]
    assert plan["revision"] == 1
    dims = {d["id"]: d for d in plan["dimensions"]}
    assert set(dims) == {judge_job["id"], completeness_job["id"]}
    assert dims[judge_job["id"]]["method"] == "agent" and dims[judge_job["id"]]["annotation_source"] == judge_rs["id"]
    assert dims[completeness_job["id"]]["method"] == "agent" and dims[completeness_job["id"]]["annotation_source"] == completeness_rs["id"]
    assert run["summary"]["annotation_jobs"] == [judge_job["id"], completeness_job["id"]]
    summaries = {s["id"]: s for s in run["metric_results"]}
    assert summaries[judge_job["id"]]["counts"]["scored"] == 10
    assert summaries[completeness_job["id"]]["counts"]["scored"] == 10
    stage3 = wf["stage3"]
    assert stage3["runId"] == run["id"]
    assert stage3["annotationJobs"] == [judge_job["id"], completeness_job["id"]]
    assert "combination" not in stage3 and "judgeJobs" not in stage3
    assert stage3["sliceFields"] == ["topic"]
    assert stage3["revisionSnapshot"] == {judge_job["id"]: judge_job["revision"], completeness_job["id"]: completeness_job["revision"]}
    assert stage3["configFingerprint"] == stage3["appliedFingerprint"] is not None
    assert run["dataset_id"] == wf["datasetId"]

    # Stage 4: report exists and is readable; reportConfig null means all sections.
    assert wf["stage4"]["reportId"] == demo["report_id"]
    assert wf["stage4"]["reportConfig"] is None
    assert wf["stage4"]["configFingerprint"] == wf["stage4"]["appliedFingerprint"] is not None
    report = (await client.get(f"/api/reports/{demo['report_id']}")).json()
    assert report["run_id"] == run["id"]
    assert report["markdown"].strip()

    # Sample-level machine scores match the simulated fixtures.
    samples = (await client.get(f"/api/runs/{run['id']}/samples")).json()["items"]
    by_id = {row["sample_id"]: row for row in samples}
    judge_id, completeness_id = judge_job["id"], completeness_job["id"]
    assert by_id["wf-001"]["dimensions"][judge_id]["status"] == "scored"
    assert by_id["wf-001"]["dimensions"][completeness_id]["score"] == 9.0
    assert by_id["wf-007"]["dimensions"][completeness_id]["score"] == 3.0
    assert all(row["dimensions"][judge_id]["status"] == "scored" for row in samples)
    assert all(row["dimensions"][completeness_id]["status"] == "scored" for row in samples)
    report_md = (await client.get(f"/api/reports/{demo['report_id']}")).json()["markdown"]
    assert "多字段评审" in report_md and "报价要素完整性" in report_md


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
    assert len(runs) == 1 and len(jobs) == 3 and len(results) == 3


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
    gen_job, judge_job, completeness_job = demo["jobs"]
    for job in (gen_job, judge_job, completeness_job):
        resp = await client.post(f"/api/annotations/{job['id']}/run")
        assert resp.status_code == 200, resp.text

    async def done():
        states = [(await client.get(f"/api/annotations/{j['id']}")).json() for j in (gen_job, judge_job, completeness_job)]
        return states if all(s["revision"] >= 2 and s["status"] in ("ready", "failed") for s in states) else None

    states = await wait_until(done, timeout=15.0)
    for state in states:
        assert state["status"] == "ready", state
        assert state["revisions"][-1]["provenance"]["simulated"] is True
    judge_rs = states[1]["revisions"][-1]["result_set_id"]
    items = (await client.get(f"/api/results/{judge_rs}/preview")).json()["items"]
    assert all(row["value"]["status"] == "scored" for row in items)
    assert "模拟裁判" in items[0]["value"]["reason"]
