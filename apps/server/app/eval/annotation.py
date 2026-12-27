from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

from .. import config
from ..acp.judge import QoderJudge
from ..db import SessionLocal
from ..events import emit
from ..models import AnnotationJob, Dataset, Project, ResultSet
from ..serializers import annotation_job_dict, result_set_dict
from ..utils import iso, new_id, now_utc, read_jsonl
from .metrics import LLMJudgeMetric, MetricError
from .providers import finalize_result_rows

ANNOTATION_VALUE_FIELDS = {"score": "score", "status": "status", "reason": "reason", "reviewer": "reviewer"}


def validate_annotation_params(
    rubric: Any, rule_version: Any, min_score: Any, max_score: Any, pass_threshold: Any,
) -> dict[str, Any]:
    if not isinstance(rubric, str) or not rubric.strip() or len(rubric) > 8000:
        raise ValueError("评分规则必须是 1–8000 字符")
    if not isinstance(rule_version, str) or not rule_version.strip() or len(rule_version) > 80:
        raise ValueError("规则版本必须是 1–80 字符")
    numbers = [min_score, max_score] + ([] if pass_threshold is None else [pass_threshold])
    if any(type(n) not in (int, float) or not -1e12 <= n <= 1e12 for n in numbers) or min_score >= max_score or pass_threshold is not None and not min_score <= pass_threshold <= max_score:
        raise ValueError("评分范围或通过阈值无效")
    return {
        "rubric": rubric.strip(), "rule_version": rule_version.strip(),
        "min_score": min_score, "max_score": max_score, "pass_threshold": pass_threshold,
    }


def materialize_annotation_result(
    job: AnnotationJob, project: Project, dataset_rows: list[dict], raw_rows: list[dict],
    *, annotator: str, judge: QoderJudge | None = None, simulated: bool = False,
) -> tuple[ResultSet, int, dict]:
    revision = (job.revision or 0) + 1
    provenance = {
        "annotator": annotator,
        "job_id": job.id,
        "job_name": job.name,
        "rubric_sha256": hashlib.sha256((job.rubric or "").encode("utf-8")).hexdigest(),
        "rule_version": job.rule_version,
        "revision": revision,
        "simulated": simulated,
        "judge_identity": getattr(judge, "identity", None) if judge is not None else None,
        "agent_info": getattr(judge, "agent_info", {}) if judge is not None else {},
    }
    rs = ResultSet(
        id=new_id("rs"),
        project_id=job.project_id,
        dataset_id=job.dataset_id,
        name=f"{job.name} · 修订 {revision}",
        task_type=project.task_type,
        provider_type="annotation",
        provider_config={"value_fields": dict(ANNOTATION_VALUE_FIELDS), "provenance": provenance},
        sample_id_field="sample_id",
        value_field="annotation",
        annotation_job_id=job.id,
        annotation_revision=revision,
        status="pending",
        session_id=job.session_id,
        created_at=now_utc(),
        updated_at=now_utc(),
    )
    finalize_result_rows(rs, raw_rows, dataset_rows)
    return rs, revision, provenance


def record_annotation_revision(job: AnnotationJob, rs: ResultSet, revision: int, provenance: dict) -> None:
    job.revision = revision
    job.revisions = [*(job.revisions or []), {
        "revision": revision, "result_set_id": rs.id, "provenance": provenance, "created_at": iso(now_utc()),
    }]
    job.status = "ready"
    job.error = None
    job.updated_at = now_utc()


async def execute_annotation_job(job_id: str) -> None:
    with SessionLocal() as db:
        job = db.get(AnnotationJob, job_id)
        if job is None or job.status == "running":
            return
        if job.annotator_type != "agent":
            job.status = "failed"
            job.error = "人工标注作业请使用导入入口"
            job.updated_at = now_utc()
            db.commit()
            return
        job.status = "running"
        job.error = None
        job.updated_at = now_utc()
        db.commit()
        session_id = job.session_id
        project_id, dataset_id = job.project_id, job.dataset_id
        source_rs_id = job.source_result_set_id
        rubric, low, high = job.rubric, job.min_score, job.max_score
        next_revision = (job.revision or 0) + 1
    await emit(session_id, "annotation_job.status", {"job_id": job_id, "status": "running", "error": None})

    error: str | None = None
    judge: QoderJudge | None = None
    outputs: dict[str, dict] = {}
    dataset_rows: list[dict] = []
    try:
        with SessionLocal() as db:
            dataset = db.get(Dataset, dataset_id)
            if dataset is None:
                raise RuntimeError("标注作业关联的数据集不存在")
            dataset_artifact = dataset.artifact_path
        dataset_rows = read_jsonl(Path(dataset_artifact))
        source_map: dict[str, Any] = {}
        if source_rs_id:
            with SessionLocal() as db:
                src = db.get(ResultSet, source_rs_id)
            if src is None or src.status != "ready":
                raise RuntimeError(f"标注上下文结果集不可用: {source_rs_id}")
            source_map = {str(r["sample_id"]): r.get("value") for r in read_jsonl(Path(src.artifact_path))}
        work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.ANNOTATIONS_DIR / job_id / f"r{next_revision}")
        judge = QoderJudge.from_database()
        params = {"rubric": rubric, "min_score": low, "max_score": high, "timeout_seconds": 120, "concurrency": 1, "isolate_errors": True}
        payloads = [
            {"key": str(r["sample_id"]), "rule_only": True, "input": (r.get("record") or {}).get("input"), "prediction": source_map.get(str(r["sample_id"]))}
            for r in dataset_rows
        ]
        outputs = await judge.score(payloads, params, work_dir)
    except Exception as exc:
        error = str(exc) or exc.__class__.__name__

    raw_rows: list[dict] = []
    for r in dataset_rows:
        sid = str(r["sample_id"])
        if error is not None:
            raw_rows.append({"sample_id": sid, "score": None, "status": "failed", "reason": error[:300], "reviewer": ""})
            continue
        answer = outputs.get(sid, {})
        try:
            if answer.get("error"):
                raise MetricError(answer["error"])
            if "text" not in answer:
                raise MetricError("裁判未返回评分")
            score, reason = LLMJudgeMetric._parse_score(answer["text"])
            if not low <= score <= high:
                raise MetricError("裁判分数超出配置范围")
            raw_rows.append({"sample_id": sid, "score": score, "status": "scored", "reason": reason, "reviewer": ""})
        except (MetricError, TypeError, ValueError, OverflowError) as exc:
            raw_rows.append({"sample_id": sid, "score": None, "status": "failed", "reason": str(exc)[:300], "reviewer": ""})

    with SessionLocal() as db:
        job = db.get(AnnotationJob, job_id)
        if job is None:
            return
        if error is not None and judge is None:
            job.status = "failed"
            job.error = error
            job.updated_at = now_utc()
            db.commit()
            await emit(session_id, "annotation_job.status", {"job_id": job_id, "status": "failed", "error": error})
            return
        project = db.get(Project, project_id)
        rs, revision, provenance = materialize_annotation_result(job, project, dataset_rows, raw_rows, annotator="agent", judge=judge)
        db.add(rs)
        record_annotation_revision(job, rs, revision, provenance)
        db.commit()
        rs_payload, job_payload = result_set_dict(rs), annotation_job_dict(job)
    await emit(session_id, "result_set.status", {
        "result_set_id": rs_payload["id"], "name": rs_payload["name"], "status": rs_payload["status"],
        "row_count": rs_payload["row_count"], "summary": rs_payload["summary"], "error": None,
    })
    await emit(session_id, "annotation_job.status", job_payload)


def import_annotation_scores(job: AnnotationJob, dataset_rows: list[dict], submitted: list[dict]) -> list[dict]:
    ids = {str(r["sample_id"]) for r in dataset_rows}
    seen: set[str] = set()
    raw_rows: list[dict] = []
    for index, item in enumerate(submitted, 1):
        ident = str(item["sample_id"]).strip() if type(item.get("sample_id")) in (str, int, float, bool) else ""
        if ident not in ids:
            raise ValueError(f"第 {index} 行样本 ID 不存在")
        if ident in seen:
            raise ValueError(f"第 {index} 行重复提交同一样本")
        seen.add(ident)
        status = item.get("status") or "scored"
        reason, reviewer = item.get("reason"), item.get("reviewer")
        if any(value is not None and (not isinstance(value, str) or len(value) > limit) for value, limit in ((reason, 2000), (reviewer, 120))):
            raise ValueError(f"第 {index} 行理由或评审人格式无效")
        reason, reviewer = (reason or "").strip(), (reviewer or "").strip()
        raw_score = item.get("score")
        if status == "scored":
            try:
                if type(raw_score) not in (int, float, str):
                    raise ValueError()
                value = float(raw_score)
                if not math.isfinite(value) or not job.min_score <= value <= job.max_score:
                    raise ValueError()
            except (ValueError, OverflowError):
                raise ValueError(f"第 {index} 行分数必须是评分范围内的有限数字") from None
            raw_rows.append({"sample_id": ident, "score": value, "status": "scored", "reason": reason, "reviewer": reviewer})
        elif status == "failed" and reason and raw_score in (None, ""):
            raw_rows.append({"sample_id": ident, "score": None, "status": "failed", "reason": reason, "reviewer": reviewer})
        else:
            raise ValueError(f"第 {index} 行状态无效；failed 必须填写理由且不包含分数")
    if not raw_rows:
        raise ValueError("标注文件没有有效评分行")
    return raw_rows