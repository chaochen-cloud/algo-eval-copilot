from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from typing import Any

from .metrics import validate_evaluation_label, validate_sample_pair

STATES = ("scored", "pending", "failed", "not_applicable")


def missing_reference(value: Any) -> bool:
    return value is None or isinstance(value, str) and not value.strip()


def finite_json(value: Any) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(finite_json(item) for item in value)
    if isinstance(value, dict):
        return all(finite_json(item) for item in value.values())
    return True


def reference_error(task: str, label: Any, inputs: Any) -> str | None:
    if not finite_json(label):
        return "参考值必须是有限数据"
    if task == "structured":
        return None
    if task in ("rag", "agent"):
        key = "question" if task == "rag" else "goal"
        if not isinstance(inputs, dict) or not isinstance(inputs.get(key), str) or not inputs[key].strip():
            return f"input.{key} 必须是非空文本"
        return None if missing_reference(label) else validate_evaluation_label(task, label, inputs)
    if missing_reference(label):
        return None
    return validate_sample_pair(task, label, [] if task == "ranking" else 0)


def plan_from_jobs(jobs: list) -> dict[str, Any]:
    dimensions = []
    for job in jobs:
        dim = {
            "id": job.id, "name": job.name.strip()[:120], "method": job.annotator_type, "scope": {"kind": "all"},
            "rubric": job.rubric, "rule_version": job.rule_version,
            "min_score": job.min_score, "max_score": job.max_score, "pass_threshold": job.pass_threshold,
        }
        if job.annotator_type == "agent":
            dim["annotation_source"] = job.revisions[-1]["result_set_id"]
        dimensions.append(dim)
    return {"version": 1, "revision": 1, "dimensions": dimensions}


def _cell(dim: dict, status: str, code: str = "", reason: str = "", **extra) -> dict:
    return {"status": status, "source": dim["method"], "rule_version": dim.get("rule_version"), "reason_code": code, "reason": reason, **extra}


def _prediction_error(task: str, row: dict) -> str | None:
    value = row["prediction"]
    if value is None:
        return "缺失预测结果"
    if not finite_json(value):
        return "预测包含非有限数值"
    examples = {"classification": 0, "ranking": [], "generation": "reference", "regression": 0}
    return validate_sample_pair(task, examples.get(task), value)


def _metrics_for_scores(dim: dict, cells: list[dict]) -> tuple[dict, dict]:
    scores = [cell["score"] for cell in cells if cell["status"] == "scored"]
    count = len(scores)
    metrics = {"mean_score": math.fsum(scores) / count if count else None}
    if dim["pass_threshold"] is not None:
        metrics["pass_rate"] = sum(score >= dim["pass_threshold"] for score in scores) / count if count else None
    return metrics, dict.fromkeys(metrics, count)


def _summary(dim: dict, cells: list[dict], metrics: dict, denominators: dict, details: dict | None = None) -> dict:
    counts = Counter(cell["status"] for cell in cells)
    return {
        "id": dim["id"], "name": dim["name"], "method": dim["method"], "type": dim.get("metric", {}).get("type", dim["method"]),
        "counts": {"total": len(cells), "applicable": len(cells) - counts["not_applicable"], **{state: counts[state] for state in STATES}},
        "metrics": metrics, "denominators": denominators,
        "unavailable_reasons": {name: "样本不足或参考值无方差" if name == "r2" and denominators[name] else "没有可用于此指标的评分" for name, value in metrics.items() if value is None},
        "details": details or {},
    }


def _summarize(dim: dict, rows: list[dict]) -> dict:
    cells = [row["dimensions"][dim["id"]] for row in rows]
    metrics, denominators = _metrics_for_scores(dim, cells)
    return _summary(dim, cells, metrics, denominators)


def _slice_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return "(空)"
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def slice_groups(rows: list[dict], field: str) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if field in row["metadata"]:
            groups[_slice_value(row["metadata"][field])].append(row)
    return groups


def _annotation_cell(dim: dict, ann_map: dict, sid: str, provenance: dict | None) -> dict:
    extra = {"provenance": provenance} if provenance else {}
    value = ann_map.get(sid)
    if not isinstance(value, dict):
        return _cell(dim, "failed", "missing_annotation", "缺少标注结果", **extra)
    status, score = value.get("status"), value.get("score")
    reason = str(value.get("reason") or "")
    if status == "failed" or score is None:
        return _cell(dim, "failed", "annotation_failed", reason or "标注失败", **extra)
    try:
        number = float(score)
        if not math.isfinite(number) or not dim["min_score"] <= number <= dim["max_score"]:
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        return _cell(dim, "failed", "annotation_failed", "标注分数无效或超出维度范围", **extra)
    cell = _cell(dim, "scored", reason=reason, score=number, **extra)
    reviewer = value.get("reviewer")
    if reviewer:
        cell["reviewer"] = str(reviewer)
    return cell


def run_combination(
    task: str, plan: dict, dataset_rows: list[dict], result_map: dict, slice_fields: list[str],
    *, source_maps: dict[str, dict] | None = None, source_provenance: dict[str, dict] | None = None,
    result_metadata: dict[str, dict] | None = None,
) -> tuple:
    source_maps = source_maps or {}
    source_provenance = source_provenance or {}
    rows = []
    for item in dataset_rows:
        ident = str(item["sample_id"])
        source = item.get("record") or {}
        raw_input = source.get("input")
        label, prediction = item.get("label"), result_map.get(ident)
        metadata = {key: value for key, value in (item.get("metadata") or {}).items() if key in source and finite_json(value)}
        extra = (result_metadata or {}).get(ident) or {}
        metadata.update({key: value for key, value in extra.items() if finite_json(value)})
        row = {"sample_id": ident, "label": label if finite_json(label) else None, "prediction": prediction if finite_json(prediction) else None,
               "input": raw_input if finite_json(raw_input) else None, "metadata": metadata, "scores": {}, "dimensions": {}}
        row["missing_prediction"] = ident not in result_map
        row["prediction_error"] = _prediction_error(task, {"prediction": prediction})
        rows.append(row)
    results = []
    for dim in plan["dimensions"]:
        ident, method = dim["id"], dim["method"]
        ann_source = dim.get("annotation_source")
        ann_map = source_maps.get(ann_source, {}) if ann_source else {}
        ann_provenance = source_provenance.get(ann_source) if ann_source else None
        for row in rows:
            sid = row["sample_id"]
            source_error = _prediction_error(task, {"prediction": row["prediction"]})
            if ann_source:
                cell = _annotation_cell(dim, ann_map, sid, ann_provenance)
            elif source_error:
                cell = _cell(dim, "failed", "invalid_prediction", source_error)
            elif method == "human":
                cell = _cell(dim, "pending", "awaiting_human", "待导入人工评分")
            else:
                cell = _cell(dim, "failed", "missing_annotation", "Agent 维度缺少标注来源")
            row["dimensions"][ident] = cell
        results.append(_summarize(dim, rows))
    slices = {}
    for field in slice_fields:
        groups = slice_groups(rows, field)
        if not groups:
            continue
        ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
        values = [{"value": value, "count": len(group), "dimensions": [_summarize(dim, group) for dim in plan["dimensions"]]} for value, group in ordered[:30]]
        slices[field] = {"values": values, "truncated": len(groups) > 30, "total_values": len(groups)}
    summary = {"combination": plan, "total_samples": len(rows), "missing": sum(row["missing_prediction"] for row in rows),
               "invalid": sum(bool(row["prediction_error"]) and not row["missing_prediction"] for row in rows),
               "extra": len(set(result_map) - {row["sample_id"] for row in rows})}
    summary["paired"] = len(rows) - summary["missing"] - summary["invalid"]
    return rows, results, slices, summary


def import_human_scores(plan: dict, rows: list[dict], submitted: list[dict]) -> bool:
    by_id = {row["sample_id"]: row for row in rows}
    dimensions = {dim["id"]: dim for dim in plan["dimensions"] if dim["method"] == "human" and not dim.get("annotation_source")}
    seen = set()
    updates = []
    for index, item in enumerate(submitted, 1):
        ident = str(item["sample_id"]).strip() if type(item.get("sample_id")) in (str, int, float, bool) else ""
        dim_id = item.get("dimension_id")
        if ident not in by_id or not isinstance(dim_id, str) or dim_id not in dimensions:
            raise ValueError(f"第 {index} 行样本 ID 或人工维度 ID 不存在")
        key = (ident, dim_id)
        if key in seen:
            raise ValueError(f"第 {index} 行重复提交同一样本和维度")
        seen.add(key)
        dim, row = dimensions[dim_id], by_id[ident]
        old = row["dimensions"][dim_id]
        if old["status"] == "not_applicable" or old["reason_code"] == "invalid_prediction":
            raise ValueError(f"第 {index} 行不适用，或缺少有效的待评输出")
        status = item.get("status") or "scored"
        reason, reviewer = item.get("reason"), item.get("reviewer")
        if any(value is not None and (not isinstance(value, str) or len(value) > limit) for value, limit in ((reason, 2000), (reviewer, 120))):
            raise ValueError(f"第 {index} 行理由或评审人格式无效")
        reason, reviewer = (reason or "").strip(), (reviewer or "").strip()
        extra = {"reviewer": reviewer}
        raw_score = item.get("score")
        if status == "scored":
            try:
                if type(raw_score) not in (int, float, str):
                    raise ValueError()
                value = float(raw_score)
                if not math.isfinite(value) or not dim["min_score"] <= value <= dim["max_score"]:
                    raise ValueError()
            except (ValueError, OverflowError):
                raise ValueError(f"第 {index} 行分数必须是评分范围内的有限数字") from None
            extra["score"] = value
        elif status != "failed" or not reason or raw_score not in (None, ""):
            raise ValueError(f"第 {index} 行状态无效；failed 必须填写理由且不包含分数")
        new = _cell(dim, status, "review_failed" if status == "failed" else "", reason, **extra)
        if old == new:
            continue
        if old["status"] == "scored":
            raise ValueError(f"第 {index} 行已有成功评分，不允许覆盖")
        updates.append((row, dim_id, new))
    for row, dim_id, new in updates:
        row["dimensions"][dim_id] = new
    return bool(updates)


def refresh_human_summaries(plan: dict, rows: list[dict], results: list[dict], slices: dict) -> tuple[list[dict], dict]:
    dimensions = {dim["id"]: dim for dim in plan["dimensions"] if dim["method"] == "human" and not dim.get("annotation_source")}

    def refresh(group: list[dict], previous: list[dict]) -> list[dict]:
        refreshed = []
        for result in previous:
            dim = dimensions.get(result["id"])
            if dim is None:
                refreshed.append(result)
                continue
            cells = [row["dimensions"][dim["id"]] for row in group]
            metrics, total = _metrics_for_scores(dim, cells)
            refreshed.append(_summary(dim, cells, metrics, total))
        return refreshed

    return refresh(rows, results), {
        field: {**block, "values": [{**value, "dimensions": refresh(groups[value["value"]], value["dimensions"])} for value in block["values"]]}
        for field, block in slices.items() if (groups := slice_groups(rows, field))
    }
