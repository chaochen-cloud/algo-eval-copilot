from __future__ import annotations

import math
from collections import Counter
from typing import Any

AGGREGATIONS = {"mean", "pass_rate", "distribution", "count"}
FILTER_OPS = {"eq", "ne", "in", "gt", "lt", "contains"}


def _match_filter(row: dict, flt: dict) -> bool:
    value = row.get(flt["column"])
    op = flt.get("op", "eq")
    target = flt.get("value")
    if op == "eq":
        return value == target
    if op == "ne":
        return value != target
    if op == "in":
        return isinstance(target, list) and value in target
    if op == "contains":
        return isinstance(value, str) and isinstance(target, str) and target in value
    if op in ("gt", "lt"):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return False
        return value > target if op == "gt" else value < target
    return True


def apply_filters(rows: list[dict], filters: list[dict]) -> list[dict]:
    return [row for row in rows if all(_match_filter(row, flt) for flt in filters)]


def _aggregate(values: list[Any], agg: str, params: dict) -> dict[str, Any]:
    non_null = [v for v in values if v is not None]
    denominator = len(non_null)
    if agg == "count":
        return {"value": denominator, "denominator": len(values)}
    if agg == "mean":
        numbers = [v for v in non_null if isinstance(v, (int, float)) and not isinstance(v, bool)]
        return {"value": math.fsum(numbers) / len(numbers) if numbers else None, "denominator": len(numbers)}
    if agg == "pass_rate":
        threshold = params.get("threshold", 0)
        numbers = [v for v in non_null if isinstance(v, (int, float)) and not isinstance(v, bool)]
        passed = sum(v >= threshold for v in numbers)
        return {"value": passed / len(numbers) if numbers else None, "denominator": len(numbers), "threshold": threshold}
    if agg == "distribution":
        counts = Counter(str(v) for v in non_null)
        return {"value": dict(counts), "denominator": denominator}
    return {"value": None, "denominator": denominator}


def compute_metrics(rows: list[dict], metric_config: dict) -> dict[str, Any]:
    metrics = metric_config.get("metrics") or []
    filters = metric_config.get("filters") or []
    group_by = metric_config.get("group_by") or []
    filtered = apply_filters(rows, filters)

    def metric_results(subset: list[dict]) -> list[dict]:
        results = []
        for metric in metrics:
            field = metric["field"]
            agg = metric.get("agg", "mean")
            values = [row.get(field) for row in subset]
            results.append({"id": metric.get("id") or field, "field": field, "agg": agg, **_aggregate(values, agg, metric.get("params") or {})})
        return results

    overall = metric_results(filtered)
    groups: dict[str, Any] = {}
    if group_by:
        column = group_by[0]
        buckets: dict[str, list[dict]] = {}
        for row in filtered:
            key = row.get(column)
            label = "(空)" if key is None else str(key)
            buckets.setdefault(label, []).append(row)
        groups = {
            "column": column,
            "values": [
                {"value": label, "count": len(subset), "metrics": metric_results(subset)}
                for label, subset in sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            ],
        }
    return {"total_rows": len(rows), "filtered_rows": len(filtered), "overall": overall, "groups": groups}


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.4f}"
    if isinstance(value, dict):
        return "、".join(f"{k}:{v}" for k, v in value.items())
    return str(value)


def render_markdown(title: str, execution_name: str, result: dict, metric_config: dict) -> str:
    lines = [f"# 评测报告 · {title}", "", f"执行：{execution_name}", "",
             f"样本总数 {result['total_rows']}，过滤后 {result['filtered_rows']}。", "", "## 总体度量", ""]
    lines += ["| 字段 | 度量 | 数值 | 分母 |", "| --- | --- | --- | --- |"]
    for metric in result["overall"]:
        lines.append(f"| {metric['field']} | {metric['agg']} | {_fmt(metric['value'])} | {metric['denominator']} |")
    groups = result.get("groups") or {}
    if groups.get("values"):
        lines += ["", f"## 分桶 · {groups['column']}", ""]
        for bucket in groups["values"]:
            lines += [f"### {bucket['value']}（{bucket['count']} 条）", "",
                      "| 字段 | 度量 | 数值 | 分母 |", "| --- | --- | --- | --- |"]
            for metric in bucket["metrics"]:
                lines.append(f"| {metric['field']} | {metric['agg']} | {_fmt(metric['value'])} | {metric['denominator']} |")
            lines.append("")
    lines += ["", "度量基于执行产出的标注宽表；null / 错误值不计入分母。", ""]
    return "\n".join(lines)