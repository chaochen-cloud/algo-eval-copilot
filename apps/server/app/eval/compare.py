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
    if any((run.summary or {}).get("combination") for run in (candidate, baseline)):
        raise ValueError("组合评估首版不支持基线对比，请查看各运行的逐维度报告")
    if candidate.status != "completed" or baseline.status != "completed":
        raise ValueError("只有已完成的评测运行才能对比")
    if candidate.dataset_id != baseline.dataset_id:
        raise ValueError("基线运行与候选运行使用的数据集不一致，无法对比")
    if candidate.task_type != baseline.task_type:
        raise ValueError("基线运行与候选运行的任务类型不一致，无法对比")
    if candidate.id == baseline.id:
        raise ValueError("基线运行不能与自身对比")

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
