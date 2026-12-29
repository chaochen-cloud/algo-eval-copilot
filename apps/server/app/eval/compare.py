from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..models import EvalRun
from ..serializers import run_brief
from ..utils import read_jsonl, truncate
from .metrics import LOWER_BETTER
from .runner import determine_primary_metric

EPS = 1e-12


def _verdict(baseline: float | None, candidate: float | None, name: str) -> tuple[float | None, str]:
    if baseline is None or candidate is None:
        return None, "unknown"
    delta = candidate - baseline
    if abs(delta) <= EPS:
        return 0.0, "same"
    higher_better = name not in LOWER_BETTER
    better = delta > 0 if higher_better else delta < 0
    return delta, ("better" if better else "worse")


def _metric_entry(name: str, baseline: float | None, candidate: float | None) -> dict[str, Any]:
    delta, verdict = _verdict(baseline, candidate, name)
    pct_delta = None
    if delta is not None and baseline not in (None, 0):
        pct_delta = delta / abs(float(baseline))
    higher_better = name not in LOWER_BETTER
    return {
        "name": name,
        "baseline": baseline,
        "candidate": candidate,
        "delta": delta,
        "pct_delta": pct_delta,
        "direction": "higher" if higher_better else "lower",
        "verdict": verdict,
        "improved": True if verdict == "better" else (False if verdict == "worse" else None),
    }


def _brief_value(value: Any, limit: int = 180) -> Any:
    if isinstance(value, str):
        return truncate(value, limit)
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return truncate(str(value), limit)
    return truncate(text, limit)


def build_comparison(db, candidate: EvalRun, baseline: EvalRun) -> dict[str, Any]:
    cand_combination = (candidate.summary or {}).get("combination")
    base_combination = (baseline.summary or {}).get("combination")
    if bool(cand_combination) != bool(base_combination):
        raise ValueError("宽表快照运行只能与宽表快照运行对比，普通评测运行只能与普通评测运行对比")
    if candidate.status != "completed" or baseline.status != "completed":
        raise ValueError("只有已完成的评测运行才能对比")
    if candidate.dataset_id != baseline.dataset_id:
        raise ValueError("基线运行与候选运行使用的数据集不一致，无法对比")
    if candidate.task_type != baseline.task_type:
        raise ValueError("基线运行与候选运行的任务类型不一致，无法对比")
    if candidate.id == baseline.id:
        raise ValueError("基线运行不能与自身对比")
    if cand_combination:
        return build_combination_comparison(candidate, baseline, cand_combination, base_combination)
    return _build_metric_comparison(candidate, baseline)


def _build_metric_comparison(candidate: EvalRun, baseline: EvalRun) -> dict[str, Any]:
    warnings: list[str] = []
    base_metrics = baseline.metrics or {}
    cand_metrics = candidate.metrics or {}
    names: list[str] = list(cand_metrics.keys())
    for name in base_metrics:
        if name not in names:
            names.append(name)
    metric_rows = [_metric_entry(name, base_metrics.get(name), cand_metrics.get(name)) for name in names]

    # ---- slices ----
    slices: dict[str, Any] = {}
    base_slices = baseline.slices or {}
    cand_slices = candidate.slices or {}
    for field in sorted(set(base_slices.keys()) & set(cand_slices.keys())):
        base_values = {row["value"]: row for row in base_slices[field].get("values", [])}
        cand_values = {row["value"]: row for row in cand_slices[field].get("values", [])}
        rows: list[dict[str, Any]] = []
        for value in set(base_values.keys()) | set(cand_values.keys()):
            b_row = base_values.get(value) or {}
            c_row = cand_values.get(value) or {}
            b_metrics = b_row.get("metrics") or {}
            c_metrics = c_row.get("metrics") or {}
            slice_names = list(c_metrics.keys())
            for n in b_metrics:
                if n not in slice_names:
                    slice_names.append(n)
            rows.append(
                {
                    "value": value,
                    "count": c_row.get("count", b_row.get("count", 0)),
                    "metrics": [
                        _metric_entry(n, b_metrics.get(n), c_metrics.get(n)) for n in slice_names
                    ],
                }
            )
        rows.sort(key=lambda r: (-int(r.get("count") or 0), str(r["value"])))
        slices[field] = rows
    if set(base_slices.keys()) != set(cand_slices.keys()):
        warnings.append("两次运行的分桶字段不完全一致，仅对比共同的分桶字段")

    # ---- sample outcomes ----
    outcomes: dict[str, Any] = {
        "total": 0,
        "wins": 0,
        "losses": 0,
        "ties": 0,
        "primary_metric": None,
        "higher_is_better": True,
        "wins_examples": [],
        "losses_examples": [],
    }
    try:
        base_samples = {str(r["sample_id"]): r for r in read_jsonl(Path(baseline.samples_path))}
        cand_samples = {str(r["sample_id"]): r for r in read_jsonl(Path(candidate.samples_path))}
    except OSError:
        base_samples, cand_samples = {}, {}
        warnings.append("样本级结果文件缺失，跳过样本胜负统计")

    common_ids = [sid for sid in cand_samples if sid in base_samples]
    if common_ids:
        intended = (candidate.summary or {}).get("primary_metric") or determine_primary_metric(
            candidate.task_type, cand_metrics
        )[0]
        common_keys = set()
        for sid in common_ids:
            keys_b = set((base_samples[sid].get("scores") or {}).keys())
            keys_c = set((cand_samples[sid].get("scores") or {}).keys())
            common_keys |= keys_b & keys_c
        key = intended
        if key not in common_keys:
            fallback = determine_primary_metric(candidate.task_type, {k: 0 for k in common_keys})[0]
            key = fallback if fallback in common_keys else None
        if key is None:
            warnings.append("两次运行没有可比较的样本级指标，跳过样本胜负统计")
        else:
            higher = key not in LOWER_BETTER
            wins: list[dict[str, Any]] = []
            losses: list[dict[str, Any]] = []
            for sid in common_ids:
                b_scores = base_samples[sid].get("scores") or {}
                c_scores = cand_samples[sid].get("scores") or {}
                if key not in b_scores or key not in c_scores:
                    continue
                b_score = float(b_scores[key])
                c_score = float(c_scores[key])
                diff = c_score - b_score
                outcomes["total"] += 1
                if abs(diff) <= EPS:
                    outcomes["ties"] += 1
                else:
                    is_win = diff > 0 if higher else diff < 0
                    example = {
                        "sample_id": sid,
                        "label": _brief_value(cand_samples[sid].get("label")),
                        "baseline_prediction": _brief_value(base_samples[sid].get("prediction")),
                        "candidate_prediction": _brief_value(cand_samples[sid].get("prediction")),
                        "baseline_score": b_score,
                        "candidate_score": c_score,
                        "delta": diff,
                    }
                    if is_win:
                        outcomes["wins"] += 1
                        wins.append(example)
                    else:
                        outcomes["losses"] += 1
                        losses.append(example)
            wins.sort(key=lambda e: -abs(e["delta"]))
            losses.sort(key=lambda e: -abs(e["delta"]))
            outcomes["wins_examples"] = wins[:3]
            outcomes["losses_examples"] = losses[:3]
            outcomes["primary_metric"] = key
            outcomes["higher_is_better"] = higher

    return {
        "baseline_run": run_brief(baseline),
        "candidate_run": run_brief(candidate),
        "dataset_id": candidate.dataset_id,
        "task_type": candidate.task_type,
        "metrics": metric_rows,
        "slices": slices,
        "sample_outcomes": outcomes,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Combination regression comparison + promotion gate
# ---------------------------------------------------------------------------

CHANGE_LIMIT = 200


def _cell_scores(cell: dict[str, Any] | None) -> dict[str, float]:
    if not cell or cell.get("status") != "scored":
        return {}
    score = cell.get("score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        return {"score": float(score)}
    return {
        name: float(value)
        for name, value in (cell.get("scores") or {}).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }


def _json_key(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)


def _dimension_summaries(run: EvalRun) -> dict[str, dict]:
    return {str(item.get("id")): item for item in run.metric_results or [] if item.get("id")}


def _transition(b_cell: dict | None, c_cell: dict | None) -> tuple[str | None, dict[str, float]]:
    """Classify a sample×dimension cell transition; returns (kind, deltas)."""
    b_status = (b_cell or {}).get("status")
    c_status = (c_cell or {}).get("status")
    if b_status == "scored" and c_status == "failed":
        return "regression", {}
    if b_status == "failed" and c_status == "scored":
        return "fix", {}
    if b_status != "scored" or c_status != "scored":
        return None, {}
    b_scores, c_scores = _cell_scores(b_cell), _cell_scores(c_cell)
    deltas: dict[str, float] = {}
    worse = better = False
    for name in b_scores.keys() & c_scores.keys():
        delta = c_scores[name] - b_scores[name]
        deltas[name] = delta
        if abs(delta) <= EPS:
            continue
        improved = delta < 0 if name in LOWER_BETTER else delta > 0
        worse |= not improved
        better |= improved
    if worse:
        return "regression", deltas
    if better:
        return "fix", deltas
    return None, deltas


def build_combination_comparison(candidate: EvalRun, baseline: EvalRun, cand_plan: dict, base_plan: dict) -> dict[str, Any]:
    warnings: list[str] = []
    cand_dims = {dim["id"]: dim for dim in cand_plan.get("dimensions") or []}
    base_dims = {dim["id"]: dim for dim in base_plan.get("dimensions") or []}
    ordered_ids = list(cand_dims) + [ident for ident in base_dims if ident not in cand_dims]
    base_summaries, cand_summaries = _dimension_summaries(baseline), _dimension_summaries(candidate)

    dimensions: list[dict[str, Any]] = []
    for ident in ordered_ids:
        dim = cand_dims.get(ident) or base_dims[ident]
        b_summary, c_summary = base_summaries.get(ident) or {}, cand_summaries.get(ident) or {}
        b_metrics, c_metrics = b_summary.get("metrics") or {}, c_summary.get("metrics") or {}
        names = list(c_metrics) + [name for name in b_metrics if name not in c_metrics]
        dimensions.append({
            "id": ident, "name": dim.get("name", ident), "method": dim.get("method"),
            "in_baseline": ident in base_dims, "in_candidate": ident in cand_dims,
            "baseline_counts": b_summary.get("counts"), "candidate_counts": c_summary.get("counts"),
            "metrics": [_metric_entry(name, b_metrics.get(name), c_metrics.get(name)) for name in names],
        })
        if ident not in base_dims:
            warnings.append(f"维度 {ident} 仅存在于候选运行，其单元计入新增清单")
        elif ident not in cand_dims:
            warnings.append(f"维度 {ident} 仅存在于基线运行，其单元计入移除清单")

    changes: dict[str, list[dict[str, Any]]] = {"regression": [], "fix": [], "changed_output": [], "new": [], "removed": []}
    counts = {kind: 0 for kind in changes}
    try:
        base_samples = {str(r["sample_id"]): r for r in read_jsonl(Path(baseline.samples_path))}
        cand_samples = {str(r["sample_id"]): r for r in read_jsonl(Path(candidate.samples_path))}
        sample_data = True
    except OSError:
        base_samples, cand_samples = {}, {}
        sample_data = False
        warnings.append("样本级结果文件缺失，无法计算回归 / 修复 / 输出变化清单")

    if sample_data:
        touched: set[str] = set()
        common_dims = [ident for ident in ordered_ids if ident in base_dims and ident in cand_dims]
        cand_only = [ident for ident in cand_dims if ident not in base_dims]
        base_only = [ident for ident in base_dims if ident not in cand_dims]
        for sid in cand_samples:
            if sid not in base_samples:
                counts["new"] += 1
                if len(changes["new"]) < CHANGE_LIMIT:
                    changes["new"].append({"sample_id": sid, "candidate_prediction": _brief_value(cand_samples[sid].get("prediction"))})
                continue
            b_row, c_row = base_samples[sid], cand_samples[sid]
            for ident in common_dims:
                b_cell = (b_row.get("dimensions") or {}).get(ident)
                c_cell = (c_row.get("dimensions") or {}).get(ident)
                kind, deltas = _transition(b_cell, c_cell)
                if kind is None:
                    continue
                touched.add(sid)
                counts[kind] += 1
                if len(changes[kind]) < CHANGE_LIMIT:
                    dim = cand_dims[ident]
                    changes[kind].append({
                        "sample_id": sid, "dimension_id": ident, "dimension_name": dim.get("name", ident),
                        "baseline_status": (b_cell or {}).get("status"), "candidate_status": (c_cell or {}).get("status"),
                        "baseline_scores": _cell_scores(b_cell), "candidate_scores": _cell_scores(c_cell),
                        "deltas": deltas,
                        "reason": (c_cell or {}).get("reason") or (b_cell or {}).get("reason") or "",
                    })
            if sid not in touched and _json_key(b_row.get("prediction")) != _json_key(c_row.get("prediction")):
                counts["changed_output"] += 1
                if len(changes["changed_output"]) < CHANGE_LIMIT:
                    changes["changed_output"].append({
                        "sample_id": sid,
                        "baseline_prediction": _brief_value(b_row.get("prediction")),
                        "candidate_prediction": _brief_value(c_row.get("prediction")),
                    })
            for ident in cand_only:
                c_cell = (c_row.get("dimensions") or {}).get(ident)
                counts["new"] += 1
                if len(changes["new"]) < CHANGE_LIMIT:
                    changes["new"].append({
                        "sample_id": sid, "dimension_id": ident, "dimension_name": cand_dims[ident].get("name", ident),
                        "candidate_status": (c_cell or {}).get("status"), "candidate_scores": _cell_scores(c_cell),
                    })
            for ident in base_only:
                b_cell = (b_row.get("dimensions") or {}).get(ident)
                counts["removed"] += 1
                if len(changes["removed"]) < CHANGE_LIMIT:
                    changes["removed"].append({
                        "sample_id": sid, "dimension_id": ident, "dimension_name": base_dims[ident].get("name", ident),
                        "baseline_status": (b_cell or {}).get("status"), "baseline_scores": _cell_scores(b_cell),
                    })
        for sid in base_samples:
            if sid not in cand_samples:
                counts["removed"] += 1
                if len(changes["removed"]) < CHANGE_LIMIT:
                    changes["removed"].append({"sample_id": sid, "baseline_prediction": _brief_value(base_samples[sid].get("prediction"))})
        for kind, items in changes.items():
            if counts[kind] > len(items):
                warnings.append(f"{kind} 清单共 {counts[kind]} 条，仅展示前 {len(items)} 条")

    promotion = (candidate.summary or {}).get("promotion") or None
    revision = cand_plan.get("revision")
    approved = bool(promotion and promotion.get("approved") and promotion.get("revision") == revision)
    reasons: list[str] = []
    if not sample_data:
        reasons.append("样本级结果不可读，回归数量未知")
    elif counts["regression"]:
        reasons.append(f"存在 {counts['regression']} 个回归单元（样本 × 维度），须先修复")
    if not promotion or not promotion.get("approved"):
        reasons.append("尚无人工晋升批准")
    elif promotion.get("revision") != revision:
        reasons.append(f"人工批准针对修订 {promotion.get('revision')}，当前修订为 {revision}，需重新批准")
    gate = {
        "passed": not reasons,
        "regressions": counts["regression"] if sample_data else None,
        "approved": approved,
        "promotion": promotion,
        "revision": revision,
        "sample_data_available": sample_data,
        "reasons": reasons,
    }

    return {
        "kind": "combination",
        "baseline_run": run_brief(baseline),
        "candidate_run": run_brief(candidate),
        "dataset_id": candidate.dataset_id,
        "task_type": candidate.task_type,
        "dimensions": dimensions,
        "changes": changes,
        "counts": counts,
        "gate": gate,
        "warnings": warnings,
    }
