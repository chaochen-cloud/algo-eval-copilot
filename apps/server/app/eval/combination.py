from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .metrics import (
    MetricContext, MetricError, REGISTRY, Sample,
    normalize_metric_specs, validate_evaluation_label, validate_sample_pair,
)

REFERENCE_METRICS = {"classification", "ranking", "generation", "regression", "rag_retrieval", "agent_success", "agent_tools"}
STATES = ("scored", "pending", "failed", "not_applicable")
SOURCE_KEYS = ("prediction_source", "reference_source", "annotation_source")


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


def normalize_combination(task: str, raw: dict[str, Any], metadata_fields: list[str]) -> dict[str, Any]:
    dimensions = raw.get("dimensions")
    if not isinstance(dimensions, list) or not 1 <= len(dimensions) <= 20:
        raise MetricError("组合评估需要 1–20 个评分维度")
    seen: set[str] = set()
    normalized = []
    for item in dimensions:
        if not isinstance(item, dict):
            raise MetricError("维度必须是 JSON 对象")
        ident, name, method = item.get("id"), item.get("name"), item.get("method")
        if not isinstance(ident, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", ident) or ident in seen:
            raise MetricError("维度 ID 必须唯一，长度 1–40，只用字母、数字、下划线或连字符，并以字母或数字开头")
        seen.add(ident)
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise MetricError(f"维度 {ident} 的名称必须是 1–120 字符")
        scope = item.get("scope")
        if not isinstance(scope, dict) or scope.get("kind") not in ("all", "has_reference", "no_reference", "metadata"):
            raise MetricError(f"维度 {ident} 的适用范围无效")
        scope_kind = scope["kind"]
        rule = {"kind": scope_kind}
        if scope_kind == "metadata":
            value = scope.get("value")
            if scope.get("field") not in metadata_fields or "value" not in scope or (value is not None and not isinstance(value, (str, int, float, bool))) or not finite_json(value) or isinstance(value, str) and len(value) > 500:
                raise MetricError(f"维度 {ident} 必须选择已有分组字段并填写 JSON 标量")
            rule.update(field=scope["field"], value=value)
        dim = {"id": ident, "name": name.strip(), "method": method, "scope": rule}
        for key in SOURCE_KEYS:
            value = item.get(key)
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 40:
                raise MetricError(f"维度 {ident} 的 {key} 必须是结果集 ID（1–40 字符）")
            dim[key] = value.strip()
        if method == "reference":
            if task == "structured":
                raise MetricError(f"维度 {ident}：结构化任务不支持参考值比对，请使用 Agent 规则或人工评分")
            if "annotation_source" in dim:
                raise MetricError(f"维度 {ident}：参考值比对维度不支持 annotation_source")
            spec = item.get("metric")
            if not isinstance(spec, dict) or not isinstance(spec.get("type"), str) or spec["type"] not in REFERENCE_METRICS:
                raise MetricError(f"维度 {ident} 必须选择本任务的参考指标")
            try:
                dim["metric"] = normalize_metric_specs(task, [spec])[0]
            except (TypeError, ValueError, OverflowError) as exc:
                raise MetricError(f"维度 {ident} 的指标参数无效：{exc}") from exc
        elif method in ("agent", "human"):
            if method == "agent" and "annotation_source" not in dim:
                raise MetricError(f"维度 {ident}：Agent 规则评分已迁移为标注作业，请提供 annotation_source（标注派生结果集 ID）；运行内 inline 评分已移除")
            rubric, version = item.get("rubric"), item.get("rule_version")
            if not isinstance(rubric, str) or not rubric.strip() or len(rubric) > 8000:
                raise MetricError(f"维度 {ident} 必须提供 1–8000 字符的评分规则")
            if not isinstance(version, str) or not version.strip() or len(version) > 80:
                raise MetricError(f"维度 {ident} 必须提供 1–80 字符的规则版本")
            low, high, threshold = item.get("min_score", 0), item.get("max_score", 10), item.get("pass_threshold")
            numbers = [low, high] + ([] if threshold is None else [threshold])
            if any(type(number) not in (int, float) or not -1e12 <= number <= 1e12 for number in numbers) or low >= high or threshold is not None and not low <= threshold <= high:
                raise MetricError(f"维度 {ident} 的评分范围或通过阈值无效")
            dim.update(rubric=rubric.strip(), rule_version=version.strip(), min_score=low, max_score=high, pass_threshold=threshold)
        else:
            raise MetricError(f"维度 {ident} 的评分方式无效")
        normalized.append(dim)
    return {"version": 1, "revision": 1, "dimensions": normalized}


def in_scope(scope: dict, row: dict) -> bool:
    kind = scope["kind"]
    if kind == "all":
        return True
    if kind != "metadata":
        present = not missing_reference(row["label"])
        return present if kind == "has_reference" else not present
    metadata = row["metadata"]
    field, expected = scope["field"], scope["value"]
    if field not in metadata:
        return False
    actual = metadata[field]
    same_type = type(actual) is type(expected) or type(actual) in (int, float) and type(expected) in (int, float)
    return same_type and actual == expected


def _has_evidence(metric: str, label: Any) -> bool:
    if missing_reference(label):
        return False
    if metric == "rag_retrieval":
        return isinstance(label, dict) and bool(label.get("relevant_ids"))
    if metric == "agent_tools":
        return isinstance(label, dict) and "expected_tool_calls" in label
    return True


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


def _reference_names(spec: dict) -> list[str]:
    name, params = spec["type"], spec["params"]
    if name == "ranking":
        return ["mrr", *(f"{metric}@{k}" for k in params["k_values"] for metric in ("ndcg", "recall", "hitrate"))]
    if name == "rag_retrieval":
        return [f"rag_recall@{k}" for k in params["k_values"]]
    return {
        "classification": ["accuracy", "precision", "recall", "f1", "macro_f1", "weighted_f1", "micro_f1"],
        "generation": ["exact_match", "token_f1"], "regression": ["mae", "rmse", "r2"],
        "agent_success": ["agent_success"],
        "agent_tools": ["tool_call_precision", "tool_call_recall", "tool_argument_accuracy", "tool_error_rate"],
    }[name]


def _sample(row: dict, override: dict | None = None) -> Sample:
    if override is not None:
        return Sample(row["sample_id"], override["label"], override["prediction"], row["metadata"], row["input"], override["error"])
    return Sample(row["sample_id"], row["label"], row["prediction"], row["metadata"], row["input"], row["prediction_error"])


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


async def _summarize(dim: dict, rows: list[dict], ctx: MetricContext, *, mark: bool = False, effective: dict | None = None) -> dict:
    ident = dim["id"]
    cells = [row["dimensions"][ident] for row in rows]
    if dim["method"] != "reference":
        metrics, denominators = _metrics_for_scores(dim, cells)
        return _summary(dim, cells, metrics, denominators)
    spec = dim["metric"]
    included = [row for row in rows if row["dimensions"][ident]["status"] == "scored"]
    overrides = (effective or {}).get(ident, {})
    metrics = dict.fromkeys(_reference_names(spec))
    denominators = dict.fromkeys(metrics, 0)
    details = {}
    if included:
        try:
            output = await REGISTRY[spec["type"]].compute([_sample(row, overrides.get(row["sample_id"])) for row in included], spec["params"], ctx)
            metrics.update({name: value if value is None or math.isfinite(value) else None for name, value in output.metrics.items()})
            for name in metrics:
                denominators[name] = sum(name in scores for scores in output.per_sample.values()) if spec["type"] == "agent_tools" else len(included)
            details = {k: v for k, v in output.details.items() if k != "sample_details"}
            if mark:
                for row in included:
                    cell = row["dimensions"][ident]
                    cell["scores"] = {key: score for key, score in output.per_sample.get(row["sample_id"], {}).items() if math.isfinite(score)}
        except Exception as exc:
            details = {"error": str(exc)[:300] or "参考指标计算失败"}
            if mark:
                for row in included:
                    row["dimensions"][ident].update(_cell(dim, "failed", "metric_error", details["error"]))
    return _summary(dim, cells, metrics, denominators, details)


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


async def run_combination(
    task: str, plan: dict, dataset_rows: list[dict], result_map: dict, slice_fields: list[str], work_dir: Path,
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
    ctx = MetricContext(work_dir=work_dir)
    results = []
    effective: dict[str, dict] = {}
    for dim in plan["dimensions"]:
        ident, method = dim["id"], dim["method"]
        pred_source = source_maps.get(dim["prediction_source"]) if dim.get("prediction_source") else None
        ref_source = source_maps.get(dim["reference_source"]) if dim.get("reference_source") else None
        ann_source = dim.get("annotation_source")
        ann_map = source_maps.get(ann_source, {}) if ann_source else {}
        ann_provenance = source_provenance.get(ann_source) if ann_source else None
        eff: dict[str, dict] = {}
        for row in rows:
            sid = row["sample_id"]
            prediction = pred_source.get(sid) if pred_source is not None else row["prediction"]
            label = ref_source.get(sid) if ref_source is not None else row["label"]
            prediction = prediction if finite_json(prediction) else None
            label = label if finite_json(label) else None
            source_error = _prediction_error(task, {"prediction": prediction})
            eff[sid] = {"label": label, "prediction": prediction, "error": source_error}
            if not in_scope(dim["scope"], row):
                cell = _cell(dim, "not_applicable", "out_of_scope", "不在本维度适用范围内")
            elif ann_source:
                cell = _annotation_cell(dim, ann_map, sid, ann_provenance)
            elif method == "reference":
                plugin = dim["metric"]["type"]
                if not _has_evidence(plugin, label):
                    cell = _cell(dim, "not_applicable", "missing_reference", "缺少该指标所需的参考值")
                elif error := reference_error(task, label, row["input"]):
                    cell = _cell(dim, "failed", "invalid_reference", error)
                elif source_error and plugin != "agent_success":
                    cell = _cell(dim, "failed", "invalid_prediction", source_error)
                elif plugin == "rag_retrieval" and not isinstance(prediction.get("retrieved_contexts"), list):
                    cell = _cell(dim, "failed", "missing_retrieval", "缺少检索结果 retrieved_contexts")
                else:
                    reason = source_error or (f"离线任务状态：{prediction['status']}" if plugin == "agent_success" and prediction["status"] != "completed" else "")
                    cell = _cell(dim, "scored", "offline_task_failed" if reason else "", reason)
            elif source_error:
                cell = _cell(dim, "failed", "invalid_prediction", source_error)
            elif method == "human":
                cell = _cell(dim, "pending", "awaiting_human", "待导入人工评分")
            else:
                cell = _cell(dim, "failed", "missing_annotation", "Agent 维度缺少标注来源")
            row["dimensions"][ident] = cell
        effective[ident] = eff
        results.append(await _summarize(dim, rows, ctx, mark=True, effective=effective))
    slices = {}
    for field in slice_fields:
        groups = slice_groups(rows, field)
        if not groups:
            continue
        ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
        values = [{"value": value, "count": len(group), "dimensions": [await _summarize(dim, group, ctx, effective=effective) for dim in plan["dimensions"]]} for value, group in ordered[:30]]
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
