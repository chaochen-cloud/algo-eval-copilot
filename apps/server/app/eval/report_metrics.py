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


def render_meta(meta: dict | None) -> str:
    if not meta:
        return ""
    lines = ["## 评测配置", ""]
    if meta.get("table_name"):
        lines.append(f"- 数据集：{meta['table_name']}")
    if meta.get("spec_name"):
        lines.append(f"- 规范：{meta['spec_name']}")
    if meta.get("agent_name"):
        lines.append(f"- Agent：{meta['agent_name']}")
    model = meta.get("model") or "默认"
    args = meta.get("model_args") or {}
    arg_str = "，".join(f"{k}={v}" for k, v in args.items())
    lines.append(f"- 模型：{model}" + (f"（{arg_str}）" if arg_str else ""))
    lines.append(f"- 执行方式：{'模拟执行' if meta.get('simulated') else '真实 ' + (meta.get('agent_name') or 'Agent') + ' 调用'}")
    lines.append("")
    return "\n".join(lines)


def render_markdown(title: str, execution_name: str, result: dict, metric_config: dict, meta: dict | None = None) -> str:
    lines = [f"# 评测报告 · {title}", "", f"执行：{execution_name}", ""]
    meta_block = render_meta(meta)
    if meta_block:
        lines.append(meta_block)
    lines += [f"样本总数 {result['total_rows']}，过滤后 {result['filtered_rows']}。", "", "## 总体度量", ""]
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


REPORT_TEMPLATES = {
    "comprehensive": "产出综合质量报告：总体质量概览、各维度强弱项、通过率与分布分析、改进建议。",
    "diagnosis": "产出问题诊断报告：聚焦低分与异常样本，归纳主要问题与归因，给出可操作的修复建议。",
}


def _auto_metric_config(rows: list[dict], dimensions: list[dict], raw_cols: list[str]) -> dict:
    metrics = []
    for dim in dimensions:
        for field in dim["fields"]:
            column = f"{dim['id']}.{field['key']}"
            if field["type"] in ("number", "integer"):
                rng = field.get("score_range") or [0, 10]
                metrics.append({"field": column, "agg": "mean"})
                metrics.append({"field": column, "agg": "pass_rate", "params": {"threshold": (rng[0] + rng[1]) / 2}})
            elif field["type"] in ("enum", "boolean"):
                metrics.append({"field": column, "agg": "distribution"})
    config: dict[str, Any] = {"metrics": metrics}
    if raw_cols:
        config["group_by"] = [raw_cols[0]]
    return config


def _normalize_metric_config(cfg: dict, ann_cols: list[str], raw_cols: list[str], rows: list[dict], dimensions: list[dict]) -> dict:
    valid_cols = set(ann_cols) | set(raw_cols)
    metrics = []
    for metric in (cfg.get("metrics") or []):
        if not isinstance(metric, dict):
            continue
        field = metric.get("field")
        agg = metric.get("agg")
        if field not in valid_cols or agg not in AGGREGATIONS:
            continue
        entry: dict[str, Any] = {"field": field, "agg": agg}
        if agg == "pass_rate":
            threshold = (metric.get("params") or {}).get("threshold")
            entry["params"] = {"threshold": threshold if isinstance(threshold, (int, float)) else 0}
        metrics.append(entry)
    if not metrics:
        return _auto_metric_config(rows, dimensions, raw_cols)
    config: dict[str, Any] = {"metrics": metrics}
    group_by = cfg.get("group_by") or []
    if isinstance(group_by, list) and group_by and group_by[0] in valid_cols:
        config["group_by"] = [group_by[0]]
    elif raw_cols:
        config["group_by"] = [raw_cols[0]]
    return config


def _representative_samples(rows: list[dict], ann_cols: list[str], limit: int = 5) -> list[dict]:
    numeric_cols = [c for c in ann_cols if any(isinstance(r.get(c), (int, float)) and not isinstance(r.get(c), bool) for r in rows[:20])]

    def avg_score(row: dict) -> float:
        vals = [row[c] for c in numeric_cols if isinstance(row.get(c), (int, float)) and not isinstance(row.get(c), bool)]
        return sum(vals) / len(vals) if vals else 0.0

    ordered = sorted(rows, key=avg_score)
    picked = ordered[:3] + ordered[-2:] if len(ordered) > 5 else ordered
    samples = []
    for row in picked[:limit]:
        samples.append({k: (str(v)[:120] if isinstance(v, str) else v) for k, v in row.items()})
    return samples


async def generate_ai_report(
    rows: list[dict], spec: dict, counters: dict, *,
    template: str = "comprehensive", custom_prompt: str | None = None,
    model: str | None = None, execution_name: str = "", meta: dict | None = None,
    inspection: dict | None = None, agent_profile_id: str | None = None,
) -> dict[str, Any]:
    import json
    from .. import config
    from ..acp.judge import Judge
    from .structured import extract_json
    from .inspection import render_inspection
    from ..utils import new_id

    if not rows:
        raise ValueError("执行无宽表数据，无法生成报告")
    dimensions = spec.get("dimensions") or []
    ann_cols = [f"{d['id']}.{f['key']}" for d in dimensions for f in d["fields"]]
    all_cols = list(dict.fromkeys(k for r in rows[:50] for k in r))
    raw_cols = [c for c in all_cols if c not in ann_cols and not c.startswith("inspection.")]
    spec_summary = "\n".join(
        f"- 维度 {d['id']}（{d.get('name', '')}）：{d.get('rules', '')}；字段 "
        + ", ".join(f"{f['key']}({f['type']})" for f in d["fields"])
        for d in dimensions
    )
    judge = Judge.from_database(model, None, agent_profile_id or "qoder")
    work_dir = config.ensure_dir(config.WORKSPACE_DIR / ".ai-report" / new_id("rpt"))

    cfg_prompt = (
        "你是评测指标设计助手。根据评测规范与数据列，设计一份度量配置，只返回一个 JSON 对象，不要解释。\n"
        f"评测规范：\n{spec_summary}\n"
        f"标注列：{', '.join(ann_cols)}\n原始列：{', '.join(raw_cols)}\n"
        '度量配置结构：{"metrics":[{"field":"列名","agg":"mean|pass_rate|distribution|count","params":{"threshold":数}}],"group_by":["原始列"]}\n'
        "规则：数值标注列用 mean 与 pass_rate（按 score_range 设合理阈值）；枚举/布尔列用 distribution；可选按一个原始列分桶。只输出 JSON。"
    )
    cfg_text = (await judge.complete(cfg_prompt, work_dir, timeout=120))["text"]
    try:
        cfg = extract_json(cfg_text)
    except ValueError:
        cfg = {}
    metric_config = _normalize_metric_config(cfg, ann_cols, raw_cols, rows, dimensions)
    result = compute_metrics(rows, metric_config)

    examples = _representative_samples(rows, ann_cols)
    instruction = custom_prompt if template == "custom" and custom_prompt else REPORT_TEMPLATES.get(template, REPORT_TEMPLATES["comprehensive"])
    inspection_ctx = ""
    if inspection and inspection.get("reviewed"):
        inspection_ctx = (
            "人工抽检（对机器标注的人工复核，可作为质量参考引用）：\n"
            f"{json.dumps(inspection, ensure_ascii=False)}\n"
        )
    narr_prompt = (
        f"{instruction}\n"
        "你是评测分析专家。基于下方真实计算指标与样本撰写一份结构化 markdown 评测分析报告（含概览、各维度分析、问题与建议）。"
        "所有数字必须引用下方计算指标，不得编造；样本仅作定性例证。\n"
        f"评测规范：\n{spec_summary}\n"
        f"执行概况：{json.dumps(counters, ensure_ascii=False)}\n"
        f"{inspection_ctx}"
        f"计算指标（JSON）：\n{json.dumps(result, ensure_ascii=False)}\n"
        f"代表性样本（JSON）：\n{json.dumps(examples, ensure_ascii=False)}\n"
        "只输出 markdown 报告正文。"
    )
    narrative = (await judge.complete(narr_prompt, work_dir, timeout=180))["text"].strip()
    metrics_md = render_markdown("指标明细", execution_name, result, metric_config)
    markdown = render_meta(meta) + narrative + "\n\n---\n\n" + metrics_md
    inspection_md = render_inspection(inspection)
    if inspection_md:
        markdown += "\n" + inspection_md
    return {"metric_config": metric_config, "metrics": result, "markdown": markdown, "template": template}

def report_meta(exe, db) -> dict:
    from ..models import AgentProfile, EvalSpec, EvalTable

    table = db.get(EvalTable, exe.eval_table_id)
    spec = db.get(EvalSpec, exe.eval_spec_id)
    agent = db.get(AgentProfile, exe.agent_profile_id)
    return {
        "table_name": table.name if table else "",
        "spec_name": (spec.name if spec else "") or (exe.spec_snapshot or {}).get("name", ""),
        "agent_name": agent.name if agent else exe.agent_profile_id,
        "model": exe.model,
        "model_args": exe.model_args or {},
        "simulated": bool(exe.simulated),
    }
