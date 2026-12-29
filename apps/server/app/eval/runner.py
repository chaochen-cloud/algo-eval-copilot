from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .. import config
from ..db import SessionLocal
from ..events import emit
from ..models import Dataset, EvalRun, ResultSet
from ..serializers import run_dict
from ..utils import now_utc, read_jsonl, truncate, write_jsonl
from .combination import run_combination
from .metrics import (
    LOWER_BETTER,
    MetricContext,
    Sample,
    compute_metric_specs,
    normalize_metric_specs,
    validate_sample_pair,
    validate_evaluation_label,
)

MAX_SLICE_VALUES = 30


def slice_value(value: Any) -> str:
    if value is None:
        return "(空)"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def determine_primary_metric(task_type: str, metrics: dict[str, Any]) -> tuple[str, bool]:
    """Returns (per-sample score key, higher_is_better)."""
    names = list(metrics.keys())
    if task_type == "agent":
        return ("agent_success" if "agent_success" in names else "tool_call_recall"), True
    if task_type == "rag":
        if "rag_correctness" in names:
            return "rag_correctness", True
        recalls = [name for name in names if name.startswith("rag_recall@")]
        if recalls:
            return max(recalls, key=lambda name: int(name.split("@")[1])), True
        return "rag_faithfulness", True
    if task_type == "classification":
        return "accuracy", True
    if task_type == "regression":
        return "mae", False
    if task_type == "ranking":
        ndcg_keys = [m for m in names if re.match(r"^ndcg@\d+$", m)]
        if ndcg_keys:
            key = max(ndcg_keys, key=lambda m: int(m.split("@")[1]))
            return key, True
        return ("mrr" if "mrr" in names else (names[0] if names else "mrr")), True
    if task_type == "generation":
        for candidate in ("token_f1", "llm_judge", "exact_match"):
            if candidate in names:
                return candidate, True
        return (names[0] if names else "token_f1"), True
    if names:
        return names[0], names[0] not in LOWER_BETTER
    return "score", True


async def _emit_run(run_id: str) -> None:
    with SessionLocal() as db:
        run = db.get(EvalRun, run_id)
        if run is None:
            return
        payload = run_dict(run)
        session_id = run.session_id
    await emit(session_id, "eval.run", payload)


async def execute_run(run_id: str) -> None:
    with SessionLocal() as db:
        run = db.get(EvalRun, run_id)
        if run is None or run.status != "queued":
            return
        run.status = "running"
        run.started_at = now_utc()
        run.progress = 0.05
        run.error = None
        db.commit()
    await _emit_run(run_id)

    try:
        with SessionLocal() as db:
            run = db.get(EvalRun, run_id)
            assert run is not None
            dataset = db.get(Dataset, run.dataset_id)
            result_set = db.get(ResultSet, run.result_set_id)
            if dataset is None or result_set is None:
                raise RuntimeError("数据集或结果集不存在")
            if result_set.status != "ready":
                raise RuntimeError(f"结果集尚未就绪（当前状态: {result_set.status}）")
            task_type = run.task_type
            combination = (run.summary or {}).get("combination")
            specs = [] if combination else normalize_metric_specs(task_type, run.metric_specs or [])
            dataset_path = Path(dataset.artifact_path)
            results_path = Path(result_set.artifact_path)
            slice_fields = list(run.slice_fields or [])
            source_artifacts: dict[str, str] = {}
            source_provenance: dict[str, dict] = {}
            if combination:
                source_ids = {dim[key] for dim in combination.get("dimensions", []) for key in ("annotation_source",) if dim.get(key)}
                for rs_id in source_ids:
                    src = db.get(ResultSet, rs_id)
                    if src is None or src.status != "ready":
                        raise RuntimeError(f"维度来源结果集不可用: {rs_id}")
                    source_artifacts[rs_id] = src.artifact_path
                    source_provenance[rs_id] = (src.provider_config or {}).get("provenance") or {}

        dataset_rows = read_jsonl(dataset_path)
        result_rows = read_jsonl(results_path)
        result_map: dict[str, Any] = {str(r["sample_id"]): r.get("value") for r in result_rows}
        result_metadata: dict[str, dict] = {str(r["sample_id"]): r["metadata"] for r in result_rows if isinstance(r.get("metadata"), dict)}

        if combination:
            source_maps = {rs_id: {str(r["sample_id"]): r.get("value") for r in read_jsonl(Path(path))} for rs_id, path in source_artifacts.items()}
            work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.RUNS_DIR / run_id)
            rows, results, slices, summary = run_combination(
                task_type, combination, dataset_rows, result_map, slice_fields,
                source_maps=source_maps, source_provenance=source_provenance, result_metadata=result_metadata,
            )
            samples_path = work_dir / "samples-r1.jsonl"
            write_jsonl(samples_path, rows)
            with SessionLocal() as db:
                run = db.get(EvalRun, run_id)
                run.status, run.progress = "completed", 1.0
                run.metric_results, run.slices = results, slices
                run.summary = {**summary, "annotation_jobs": (run.summary or {}).get("annotation_jobs", [])}
                run.samples_path, run.finished_at = str(samples_path), now_utc()
                db.commit()
            await _emit_run(run_id)
            return

        valid_samples: list[Sample] = []
        missing_examples: list[str] = []
        invalid_examples: list[dict[str, Any]] = []
        missing_count = 0
        invalid_count = 0
        dataset_ids: set[str] = set()
        for row in dataset_rows:
            sample_id = str(row["sample_id"])
            dataset_ids.add(sample_id)
            structured = task_type in ("rag", "agent")
            inputs = (row.get("record") or {}).get("input") or {}
            label_error = validate_evaluation_label(task_type, row.get("label"), inputs)
            if label_error:
                raise RuntimeError(f"样本 {sample_id} 标注无效：{label_error}")
            value = result_map.get(sample_id)
            reason = None
            if sample_id not in result_map:
                missing_count += 1
                reason = "缺失预测结果"
                if len(missing_examples) < 10:
                    missing_examples.append(sample_id)
            else:
                reason = validate_sample_pair(task_type, row.get("label"), value)
                if reason:
                    invalid_count += 1
                    if len(invalid_examples) < 10:
                        invalid_examples.append({"sample_id": sample_id, "reason": reason, "label": row.get("label"), "prediction": truncate(str(value), 120)})
            if reason and not structured:
                continue
            valid_samples.append(
                Sample(
                    sample_id=sample_id, label=row.get("label"), prediction=value,
                    metadata={**(row.get("metadata") or {}), **(result_metadata.get(sample_id) or {})},
                    input=inputs if structured else {}, error=reason,
                )
            )

        if not valid_samples:
            raise RuntimeError(
                f"没有可用于评测的有效样本（缺失 {missing_count}，无效 {invalid_count}，共 {len(dataset_rows)}）"
            )

        work_dir = config.ensure_dir(config.WORKSPACE_DIR / config.RUNS_DIR / run_id)
        warnings: list[str] = []
        ctx = MetricContext(work_dir=work_dir)
        flat_metrics, per_sample, metric_results = await compute_metric_specs(valid_samples, specs, ctx)
        metric_errors = [f"{r['type']}: {r['error']}" for r in metric_results if r.get("error")]
        warnings.extend(f"指标计算失败（{e}）" for e in metric_errors)
        for result in metric_results:
            unscorable = [sample_id for sample_id, detail in ((result.get("details") or {}).get("sample_details") or {}).items() if detail.get("error")]
            if unscorable:
                warnings.append(f"{result['type']} 有 {len(unscorable)} 条样本缺少数据或无法正常评分，请查看样本明细：{', '.join(unscorable[:5])}")
        if not flat_metrics:
            raise RuntimeError("全部指标计算失败: " + "; ".join(metric_errors))

        slices_data: dict[str, Any] = {}
        for field in slice_fields:
            groups: dict[str, list[Sample]] = defaultdict(list)
            for sample in valid_samples:
                if field in sample.metadata:
                    groups[slice_value(sample.metadata.get(field))].append(sample)
            if not groups:
                warnings.append(f"分桶字段 '{field}' 在所有样本中均不存在，已跳过")
                continue
            ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            total_values = len(ordered)
            truncated_flag = total_values > MAX_SLICE_VALUES
            ordered = ordered[:MAX_SLICE_VALUES]
            values: list[dict[str, Any]] = []
            for value, group in ordered:
                group_metrics, _, group_results = await compute_metric_specs(group, specs, ctx)
                group_errors = [f"{r['type']}: {r['error']}" for r in group_results if r.get("error")]
                values.append(
                    {"value": value, "count": len(group), "metrics": group_metrics,
                     "error": "; ".join(group_errors) if group_errors else None}
                )
            slices_data[field] = {"values": values, "truncated": truncated_flag, "total_values": total_values}

        sample_rows = []
        for sample in valid_samples:
            record = {
                "sample_id": sample.sample_id, "label": sample.label, "prediction": sample.prediction,
                "metadata": sample.metadata, "scores": per_sample.get(sample.sample_id, {}),
            }
            if task_type in ("rag", "agent"):
                record.update({"input": sample.input, "error": sample.error, "details": {
                    result["type"]: result["details"]["sample_details"][sample.sample_id]
                    for result in metric_results
                    if sample.sample_id in ((result.get("details") or {}).get("sample_details") or {})
                }})
            sample_rows.append(record)
        samples_path = work_dir / "samples.jsonl"
        write_jsonl(samples_path, sample_rows)

        extra_count = len(set(result_map.keys()) - dataset_ids)
        summary: dict[str, Any] = {
            "total_samples": len(dataset_rows),
            "paired": len(dataset_rows) - missing_count - invalid_count,
            "evaluated": len(valid_samples),
            "missing": missing_count,
            "invalid": invalid_count,
            "extra": extra_count,
            "missing_ids_example": missing_examples,
            "invalid_examples": invalid_examples,
            "warnings": warnings,
            "primary_metric": determine_primary_metric(task_type, flat_metrics)[0],
        }

        with SessionLocal() as db:
            run = db.get(EvalRun, run_id)
            assert run is not None
            run.status = "completed"
            run.progress = 1.0
            run.metrics = flat_metrics
            run.metric_results = metric_results
            run.slices = slices_data
            run.summary = summary
            run.samples_path = str(samples_path)
            run.finished_at = now_utc()
            run.error = None
            db.commit()
    except Exception as exc:
        message = str(exc) or exc.__class__.__name__
        with SessionLocal() as db:
            run = db.get(EvalRun, run_id)
            if run is not None:
                run.status = "failed"
                run.progress = 1.0
                run.error = message
                run.finished_at = now_utc()
                db.commit()
    await _emit_run(run_id)
