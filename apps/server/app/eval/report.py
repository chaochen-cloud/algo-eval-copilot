from __future__ import annotations

import json
import math
import zipfile
from pathlib import Path
from typing import Any

from .. import config as app_config
from ..events import emit
from ..models import EvalRun, Project, Report
from ..serializers import project_dict, report_dict, run_dict
from ..utils import iso, new_id, now_utc, read_jsonl, write_json
from .combination import slice_groups
from .metrics import LOWER_BETTER, TASK_LABELS, metric_label

VERDICT_CN = {"better": "提升", "worse": "下降", "same": "持平", "unknown": "—"}


def fmt_num(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number == 0:
        return "0.0000"
    if abs(number) >= 1000:
        return f"{number:,.2f}"
    return f"{number:.4f}"


def fmt_time(dt) -> str:
    if dt is None:
        return "—"
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _on(config: dict[str, Any] | None, key: str, default: bool = True) -> bool:
    if not config:
        return default
    sections = config.get("sections") or {}
    value = sections.get(key)
    return default if value is None else bool(value)


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        cells = []
        for cell in row:
            text = "" if cell is None else str(cell)
            cells.append(text.replace("|", "\\|").replace("\n", " "))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _delta_text(entry: dict[str, Any]) -> str:
    delta = entry.get("delta")
    if delta is None:
        return "—"
    pct = entry.get("pct_delta")
    sign = "+" if delta >= 0 else ""
    text = f"{sign}{fmt_num(delta)}"
    if pct is not None:
        text += f" ({sign}{pct * 100:.2f}%)"
    return text


def _quality_rows(run: EvalRun) -> list[list[Any]]:
    summary = run.summary or {}
    return [
        ["数据集样本数", summary.get("total_samples", 0)],
        ["有效配对样本", summary.get("paired", 0)],
        ["缺失预测", summary.get("missing", 0)],
        ["无效预测", summary.get("invalid", 0)],
        ["多余预测（结果集中未使用）", summary.get("extra", 0)],
    ]


def _threshold_overrides(plan: dict, config: dict[str, Any] | None) -> dict[str, float]:
    raw = (config or {}).get("thresholds")
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not raw:
        raise ValueError("thresholds 必须是非空 JSON 对象（评分列 ID → 通过阈值）")
    by_id = {dim["id"]: dim for dim in plan["dimensions"]}
    overrides: dict[str, float] = {}
    for ident, value in raw.items():
        dim = by_id.get(ident)
        if dim is None or dim["method"] not in ("agent", "human"):
            raise ValueError(f"阈值覆盖的评分列不存在或不支持评分：{ident}")
        if type(value) not in (int, float) or not math.isfinite(value) or not dim["min_score"] <= value <= dim["max_score"]:
            raise ValueError(f"评分列 {ident} 的覆盖阈值必须是 {dim['min_score']}–{dim['max_score']} 范围内的有限数字")
        overrides[ident] = float(value)
    return overrides


def _apply_thresholds(dimensions: list[dict], rows: list[dict], overrides: dict[str, float]) -> list[dict]:
    adjusted = []
    for dim in dimensions:
        threshold = overrides.get(dim["id"])
        if threshold is None:
            adjusted.append(dim)
            continue
        scores = [row["dimensions"][dim["id"]]["score"] for row in rows
                  if (row["dimensions"].get(dim["id"]) or {}).get("status") == "scored"]
        count = len(scores)
        metrics = {**dim["metrics"], "pass_rate": sum(score >= threshold for score in scores) / count if count else None}
        denominators = {**dim["denominators"], "pass_rate": count}
        unavailable = {name: reason for name, reason in (dim.get("unavailable_reasons") or {}).items() if name != "pass_rate"}
        if metrics["pass_rate"] is None:
            unavailable["pass_rate"] = "没有可用于此指标的评分"
        adjusted.append({**dim, "metrics": metrics, "denominators": denominators, "unavailable_reasons": unavailable})
    return adjusted


def _combination_markdown(project: Project, run: EvalRun, plan: dict, config: dict[str, Any] | None = None) -> str:
    methods = {"reference": "参考值比对", "agent": "Agent 规则评分", "human": "人工评分"}
    allowed_metrics = (config or {}).get("metrics")
    allowed_slices = (config or {}).get("sliceFields")
    allowed_dims = (config or {}).get("dimensions")
    overrides = _threshold_overrides(plan, config)
    sample_rows: list[dict] = []
    if overrides:
        if not run.samples_path or not Path(run.samples_path).exists():
            raise ValueError("缺少样本文件，无法应用阈值覆盖")
        sample_rows = read_jsonl(Path(run.samples_path))

    def keep(dim: dict) -> bool:
        return allowed_dims is None or dim["id"] in allowed_dims

    lines = [f"# 宽表快照报告 · {run.name}", "", f"项目：{project.name} · 运行 `{run.id}` · 修订 **{plan['revision']}**", "",
             "各评分列独立统计，不合成总分。待评、失败和不适用不计为零分；分数仅基于有效评分。"]
    if overrides:
        plan_by_id = {dim["id"]: dim for dim in plan["dimensions"]}
        notes = "；".join(f"{plan_by_id[ident]['name']}（`{ident}`）{fmt_num(plan_by_id[ident]['pass_threshold'])}→{fmt_num(value)}" for ident, value in overrides.items())
        lines += ["", f"阈值覆盖（仅影响本报告展示，不改运行存储指标与晋升门禁）：{notes}。"]

    def status_table(dimensions: list[dict]) -> str:
        return _md_table(["评分列", "方式", "适用", "已评分", "待评", "失败", "不适用"], [
            [f"{dim['name']} (`{dim['id']}`)", methods[dim["method"]], *(dim["counts"][key] for key in ("applicable", "scored", "pending", "failed", "not_applicable"))]
            for dim in dimensions
        ])

    def numeric_table(dimensions: list[dict]) -> str:
        return _md_table(["评分列", "指标", "数值", "计算样本数", "无值原因"], [
            [dim["name"], metric_label(name), fmt_num(value), dim["denominators"][name], dim.get("unavailable_reasons", {}).get(name, "")]
            for dim in dimensions for name, value in dim["metrics"].items()
            if allowed_metrics is None or name in allowed_metrics
        ])

    if _on(config, "quality"):
        lines += ["", "## 数据质量", "", _md_table(["项目", "数量"], _quality_rows(run))]
    if _on(config, "scoreStatus"):
        lines += ["", "## 评分状态", "", status_table([dim for dim in run.metric_results if keep(dim)])]
    if _on(config, "perDimension"):
        lines += ["", "## 逐列指标", "", numeric_table(_apply_thresholds([dim for dim in run.metric_results if keep(dim)], sample_rows, overrides))]
    if _on(config, "rubricConfig"):
        lines += ["", "## 评分配置", ""]
        for dim in [d for d in plan["dimensions"] if keep(d)]:
            lines += [f"### {dim['name']} (`{dim['id']}`)", "", f"方式：{methods[dim['method']]}；范围：`{json.dumps(dim['scope'], ensure_ascii=False)}`", ""]
            if dim.get("rubric"):
                threshold = overrides.get(dim["id"], dim["pass_threshold"])
                note = f"（覆盖自 {fmt_num(dim['pass_threshold'])}，仅影响本报告）" if dim["id"] in overrides else ""
                lines += [f"规则版本：{dim['rule_version']}；分数范围：{dim['min_score']}–{dim['max_score']}；通过阈值：{fmt_num(threshold)}{note}", "", dim["rubric"], ""]
    if _on(config, "slices"):
        for field, block in (run.slices or {}).items():
            if allowed_slices is not None and field not in allowed_slices:
                continue
            groups = slice_groups(sample_rows, field) if overrides else {}
            lines += [f"## 分桶 · {field}", ""]
            for value in block["values"]:
                dims = _apply_thresholds([dim for dim in value["dimensions"] if keep(dim)], groups.get(value["value"], []), overrides)
                lines += [f"### {value['value']}（{value['count']} 条）", "", status_table(dims), "", numeric_table(dims), ""]
    lines += ["逐样本状态、评分来源、版本及原因见导出包的 `candidate_samples.jsonl`。", ""]
    return "\n".join(lines)


def _run_markdown(project: Project, run: EvalRun, config: dict[str, Any] | None = None) -> str:
    if plan := (run.summary or {}).get("combination"):
        return _combination_markdown(project, run, plan, config)
    allowed_metrics = (config or {}).get("metrics")
    allowed_slices = (config or {}).get("sliceFields")
    sample_limit = (config or {}).get("sampleLimit")
    if not isinstance(sample_limit, int) or sample_limit <= 0:
        sample_limit = 20
    lines: list[str] = []
    lines.append(f"# 评测报告 · {run.name}")
    lines.append("")
    if _on(config, "basic"):
        lines.append("## 基本信息")
        lines.append("")
        lines.append(
            _md_table(
                ["项目", "内容"],
                [
                    ["评测项目", project.name],
                    ["运行名称", run.name],
                    ["运行 ID", f"`{run.id}`"],
                    ["任务类型", TASK_LABELS.get(run.task_type, run.task_type)],
                    ["数据集", f"{run.dataset_name} (`{run.dataset_id}`)"],
                    ["结果集", f"{run.result_name} (`{run.result_set_id}`)"],
                    ["状态", run.status],
                    ["创建时间", fmt_time(run.created_at)],
                    ["完成时间", fmt_time(run.finished_at)],
                ],
            )
        )
        lines.append("")
    if _on(config, "quality"):
        lines.append("## 数据质量")
        lines.append("")
        lines.append(_md_table(["项目", "数量"], _quality_rows(run)))
        lines.append("")
    if _on(config, "metrics"):
        lines.append("## 指标总览")
        lines.append("")
        metric_rows = [
            [f"`{name}`", metric_label(name), fmt_num(value)]
            for name, value in (run.metrics or {}).items()
            if allowed_metrics is None or name in allowed_metrics
        ]
        lines.append(_md_table(["指标", "说明", "数值"], metric_rows) if metric_rows else "本次运行没有可用指标。")
        lines.append("")

    for result in run.metric_results or []:
        if result.get("error"):
            lines.append(f"> 指标 `{result['type']}` 计算失败：{result['error']}")
            lines.append("")
        details = result.get("details") or {}
        if result.get("type") == "classification" and details.get("per_class"):
            classes = details.get("classes") or list(details["per_class"].keys())
            rows = [
                [
                    cls,
                    fmt_num(details["per_class"][cls].get("precision")),
                    fmt_num(details["per_class"][cls].get("recall")),
                    fmt_num(details["per_class"][cls].get("f1")),
                    fmt_num(details["per_class"][cls].get("support")),
                ]
                for cls in classes
            ]
            if _on(config, "perClass"):
                lines.append("### 分类别指标")
                lines.append("")
                lines.append(_md_table(["类别", "Precision", "Recall", "F1", "Support"], rows))
                lines.append("")
            matrix = details.get("confusion_matrix") or {}
            labels = matrix.get("labels") or []
            data = matrix.get("matrix") or []
            if labels and data and _on(config, "confusion"):
                lines.append("### 混淆矩阵")
                lines.append("")
                lines.append(
                    _md_table(
                        ["真实 \\ 预测", *[str(x) for x in labels]],
                        [[str(labels[i]), *[str(v) for v in data[i]]] for i in range(len(labels))],
                    )
                )
                lines.append("")

    if run.task_type in ("rag", "agent"):
        lines.extend(["## 结构化评测说明", ""])
        if run.task_type == "agent":
            lines.append("仅校验上传的状态快照与工具调用记录，不重放工具，也不独立验证真实业务系统；失败和缺失结果计入任务成功率分母。")
        else:
            lines.append("检索召回基于标注 ID；回答正确性与忠实度分别评分，模型评分仅汇总可评分样本，请同时检查覆盖情况。")
        lines.extend(["", "完整输入、检索证据、离线轨迹和逐样本判定见报告包中的 candidate_samples.jsonl。", ""])
        if _on(config, "samples"):
            for result in run.metric_results or []:
                records = (result.get("details") or {}).get("sample_details") or {}
                if records:
                    lines.extend([f"### {result['type']} 判定明细（前 {sample_limit} 条）", ""])
                    lines.append(_md_table(["样本", "判定证据"], [[sample_id, json.dumps(detail, ensure_ascii=False)] for sample_id, detail in list(records.items())[:sample_limit]]))
                    lines.append("")

    slices = run.slices or {}
    if slices and _on(config, "slices"):
        lines.append("## 分桶指标")
        lines.append("")
        for field, block in slices.items():
            if allowed_slices is not None and field not in allowed_slices:
                continue
            values = block.get("values") or []
            if not values:
                continue
            metric_names = list((values[0].get("metrics") or {}).keys())
            rows = []
            for row in values:
                rows.append(
                    [
                        row["value"],
                        row["count"],
                        *[fmt_num((row.get("metrics") or {}).get(name)) for name in metric_names],
                    ]
                )
            lines.append(f"### {field}")
            lines.append("")
            lines.append(
                _md_table(
                    ["取值", "样本数", *[metric_label(name) for name in metric_names]],
                    rows,
                )
            )
            if block.get("truncated"):
                lines.append("")
                lines.append(f"> 仅展示样本数最多的 {len(values)} / {block.get('total_values')} 个取值。")
            lines.append("")

    warnings = (run.summary or {}).get("warnings") or []
    if warnings and _on(config, "warnings"):
        lines.append("## 告警与说明")
        lines.append("")
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"由 AlgoEval Copilot 生成于 {fmt_time(now_utc())}")
    lines.append("")
    return "\n".join(lines)


def _combination_comparison_markdown(project: Project, comparison: dict[str, Any], candidate: EvalRun, baseline: EvalRun, config: dict[str, Any] | None = None) -> str:
    allowed_dims = (config or {}).get("dimensions")

    def keep_id(ident: str | None) -> bool:
        return allowed_dims is None or ident is None or ident in allowed_dims

    gate = comparison.get("gate") or {}
    counts = comparison.get("counts") or {}
    changes = comparison.get("changes") or {}
    promotion = gate.get("promotion") or {}
    lines = [f"# 宽表快照对比报告 · {baseline.name} → {candidate.name}", "",
             _md_table(["项目", "内容"], [
                 ["评测项目", project.name],
                 ["任务类型", TASK_LABELS.get(candidate.task_type, candidate.task_type)],
                 ["数据集", f"{candidate.dataset_name} (`{candidate.dataset_id}`)"],
                 ["基线运行", f"{baseline.name} (`{baseline.id}`)"],
                 ["候选运行", f"{candidate.name} (`{candidate.id}`) · 修订 {gate.get('revision', '—')}"],
                 ["生成时间", fmt_time(now_utc())],
             ]), ""]
    if _on(config, "gate"):
        lines += ["## 晋升门禁", "",
                  f"**{'通过' if gate.get('passed') else '未通过'}**", ""]
        lines += [_md_table(["项目", "状态"], [
            ["回归单元（样本 × 评分列）", gate.get("regressions") if gate.get("regressions") is not None else "未知"],
            ["人工批准", f"{promotion.get('reviewer', '—')} · 修订 {promotion.get('revision', '—')} · {promotion.get('approved_at', '—')}" if gate.get("approved") else ("已失效（修订不一致）" if promotion.get("approved") else "未批准")],
            ["批准备注", promotion.get("note") or "—"],
        ]), ""]
        for reason in gate.get("reasons") or []:
            lines.append(f"- {reason}")
        if gate.get("passed"):
            lines.append("- 零回归且已获得当前修订的人工批准，可晋升为新基线。")
    lines += ["", "## 变化统计", "",
              _md_table(["类别", "数量"], [
                  ["回归（regression）", counts.get("regression", 0)],
                  ["修复 / 提升（fix）", counts.get("fix", 0)],
                  ["输出变化（changed_output）", counts.get("changed_output", 0)],
                  ["新增单元 / 样本（new）", counts.get("new", 0)],
                  ["移除单元 / 样本（removed）", counts.get("removed", 0)],
              ]), "", "## 逐列指标对比", ""]
    for dim in [d for d in (comparison.get("dimensions") or []) if keep_id(d["id"])]:
        scope_note = "" if dim.get("in_baseline") and dim.get("in_candidate") else "（仅存在于单次运行，单元计入新增 / 移除清单）"
        lines += [f"### {dim['name']} (`{dim['id']}`){scope_note}", ""]
        rows = [
            [metric_label(entry["name"]), fmt_num(entry["baseline"]), fmt_num(entry["candidate"]), _delta_text(entry), VERDICT_CN.get(entry["verdict"], "—")]
            for entry in dim.get("metrics") or []
        ]
        lines += [_md_table(["指标", "基线", "候选", "变化", "结论"], rows) if rows else "无可比较的指标。", ""]

    def cell_table(title: str, items: list[dict]) -> list[str]:
        items = [item for item in items if keep_id(item.get("dimension_id"))]
        if not items:
            return [f"## {title}", "", "无。", ""]
        rows = []
        for item in items:
            b_scores = "、".join(f"{metric_label(k)}={fmt_num(v)}" for k, v in (item.get("baseline_scores") or {}).items()) or "—"
            c_scores = "、".join(f"{metric_label(k)}={fmt_num(v)}" for k, v in (item.get("candidate_scores") or {}).items()) or "—"
            rows.append([item["sample_id"], item.get("dimension_id"), f"{item.get('baseline_status')} → {item.get('candidate_status')}", b_scores, c_scores, item.get("reason") or ""])
        return [f"## {title}", "", _md_table(["样本", "评分列", "状态转移", "基线得分", "候选得分", "原因"], rows), ""]

    lines += cell_table("回归清单", changes.get("regression") or [])
    lines += cell_table("修复 / 提升清单", changes.get("fix") or [])
    changed = changes.get("changed_output") or []
    lines += ["## 输出变化清单（得分未回归 / 未提升）", ""]
    lines += [_md_table(["样本", "基线预测", "候选预测"], [[item["sample_id"], item.get("baseline_prediction"), item.get("candidate_prediction")] for item in changed]) if changed else "无。", ""]
    for title, key in (("新增单元 / 样本", "new"), ("移除单元 / 样本", "removed")):
        items = [item for item in (changes.get(key) or []) if keep_id(item.get("dimension_id"))]
        rows = [
            [item["sample_id"], item.get("dimension_id") or "（整条样本）",
             item.get("candidate_status") or item.get("baseline_status") or "—",
             item.get("candidate_prediction") or item.get("baseline_prediction") or ""]
            for item in items
        ]
        lines += [f"## {title}", ""]
        lines += [_md_table(["样本", "评分列", "状态", "预测"], rows) if rows else "无。", ""]
    warnings = comparison.get("warnings") or []
    if warnings:
        lines += ["## 告警与说明", ""]
        lines += [f"- {warning}" for warning in warnings]
        lines.append("")
    lines += ["门禁口径：回归 = 基线已评分单元在候选中评分失败，或任一共同得分下降（越低越好的指标反向）；修复 = 失败转已评分或得分提升。待评 / 不适用不计为回归。晋升需零回归 + 当前修订的人工批准；人工回填产生新修订后需重新批准。", "", "---", "", f"由 AlgoEval Copilot 生成于 {fmt_time(now_utc())}", ""]
    return "\n".join(lines)


def _comparison_markdown(project: Project, comparison: dict[str, Any], candidate: EvalRun, baseline: EvalRun, config: dict[str, Any] | None = None) -> str:
    if comparison.get("kind") == "combination":
        return _combination_comparison_markdown(project, comparison, candidate, baseline, config)
    lines: list[str] = []
    lines.append(f"# 对比报告 · {baseline.name} → {candidate.name}")
    lines.append("")
    lines.append("## 基本信息")
    lines.append("")
    lines.append(
        _md_table(
            ["项目", "内容"],
            [
                ["评测项目", project.name],
                ["任务类型", TASK_LABELS.get(candidate.task_type, candidate.task_type)],
                ["数据集", f"{candidate.dataset_name} (`{candidate.dataset_id}`)"],
                ["基线运行", f"{baseline.name} (`{baseline.id}`)"],
                ["候选运行", f"{candidate.name} (`{candidate.id}`)"],
                ["生成时间", fmt_time(now_utc())],
            ],
        )
    )
    lines.append("")
    lines.append("## 指标对比")
    lines.append("")
    rows = [
        [
            f"`{entry['name']}`",
            metric_label(entry["name"]),
            fmt_num(entry["baseline"]),
            fmt_num(entry["candidate"]),
            _delta_text(entry),
            VERDICT_CN.get(entry["verdict"], "—"),
        ]
        for entry in comparison.get("metrics", [])
    ]
    lines.append(_md_table(["指标", "说明", "基线", "候选", "变化", "结论"], rows))
    lines.append("")

    better = [e["name"] for e in comparison.get("metrics", []) if e["verdict"] == "better"]
    worse = [e["name"] for e in comparison.get("metrics", []) if e["verdict"] == "worse"]
    same = [e["name"] for e in comparison.get("metrics", []) if e["verdict"] == "same"]
    lines.append("### 结论摘要")
    lines.append("")
    if better:
        lines.append("- 提升指标：" + "、".join(f"`{metric_label(n)}`" for n in better))
    if worse:
        lines.append("- 下降指标：" + "、".join(f"`{metric_label(n)}`" for n in worse))
    if same:
        lines.append("- 持平指标：" + "、".join(f"`{metric_label(n)}`" for n in same))
    if not (better or worse or same):
        lines.append("- 暂无可比较的指标结果。")
    lines.append("")

    outcomes = comparison.get("sample_outcomes") or {}
    if outcomes.get("total"):
        lines.append(f"## 样本胜负（主指标 `{outcomes.get('primary_metric')}`）")
        lines.append("")
        lines.append(
            _md_table(
                ["可比较样本", "候选更优", "基线更优", "持平"],
                [[outcomes.get("total", 0), outcomes.get("wins", 0), outcomes.get("losses", 0), outcomes.get("ties", 0)]],
            )
        )
        lines.append("")
        for title, key in (("候选更优示例", "wins_examples"), ("基线更优示例", "losses_examples")):
            examples = outcomes.get(key) or []
            if not examples:
                continue
            lines.append(f"### {title}")
            lines.append("")
            example_rows = [
                [
                    f"`{ex['sample_id']}`",
                    ex.get("label"),
                    ex.get("baseline_prediction"),
                    ex.get("candidate_prediction"),
                    fmt_num(ex.get("baseline_score")),
                    fmt_num(ex.get("candidate_score")),
                ]
                for ex in examples
            ]
            lines.append(_md_table(["样本", "标注", "基线预测", "候选预测", "基线得分", "候选得分"], example_rows))
            lines.append("")

    slices = comparison.get("slices") or {}
    if slices:
        lines.append("## 分桶对比")
        lines.append("")
        for field, slice_rows in slices.items():
            if not slice_rows:
                continue
            metric_names = [m["name"] for m in slice_rows[0].get("metrics", [])]
            rows = []
            for srow in slice_rows:
                row = [srow["value"], srow["count"]]
                for m in srow.get("metrics", []):
                    delta = m.get("delta")
                    sign = "+" if delta is not None and delta >= 0 else ""
                    row.append(
                        f"{fmt_num(m.get('baseline'))} → {fmt_num(m.get('candidate'))}"
                        + (f" ({sign}{fmt_num(delta)})" if delta is not None else "")
                    )
                rows.append(row)
            lines.append(f"### {field}")
            lines.append("")
            lines.append(_md_table(["取值", "样本数", *[metric_label(n) for n in metric_names]], rows))
            lines.append("")

    warnings = comparison.get("warnings") or []
    if warnings:
        lines.append("## 告警与说明")
        lines.append("")
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"由 AlgoEval Copilot 生成于 {fmt_time(now_utc())}")
    lines.append("")
    return "\n".join(lines)


def stage_report_record(
    db,
    *,
    project: Project,
    candidate: EvalRun,
    kind: str,
    baseline: EvalRun | None = None,
    comparison: dict[str, Any] | None = None,
    title: str | None = None,
    session_id: str | None = None,
    report_id: str | None = None,
    config: dict[str, Any] | None = None,
) -> Report:
    if kind not in ("run", "comparison"):
        raise ValueError("报告类型仅支持 run / comparison")
    if kind == "comparison" and (config or {}).get("thresholds"):
        raise ValueError("对比报告不支持阈值覆盖（thresholds 仅用于单运行报告）")
    if candidate.status != "completed":
        raise ValueError("只有已完成的评测运行才能生成报告")
    if kind == "comparison" and baseline is None:
        raise ValueError("对比报告需要指定基线运行")

    report_id = report_id or new_id("rep")
    work_dir = app_config.ensure_dir(app_config.WORKSPACE_DIR / app_config.REPORTS_DIR / report_id)
    if kind == "comparison":
        assert baseline is not None
        if comparison is None:
            raise ValueError("缺少对比结果")
        markdown = _comparison_markdown(project, comparison, candidate, baseline, config)
        default_title = f"对比报告 · {baseline.name} → {candidate.name}"
        bundle: dict[str, Any] = {
            "meta": {
                "report_id": report_id,
                "kind": kind,
                "title": title or default_title,
                "created_at": iso(now_utc()),
                "config": config,
            },
            "project": project_dict(project),
            "run": run_dict(candidate),
            "baseline": run_dict(baseline),
            "comparison": comparison,
        }
    else:
        markdown = _run_markdown(project, candidate, config)
        default_title = f"评测报告 · {candidate.name}"
        bundle = {
            "meta": {
                "report_id": report_id,
                "kind": kind,
                "title": title or default_title,
                "created_at": iso(now_utc()),
                "config": config,
            },
            "project": project_dict(project),
            "run": run_dict(candidate),
        }

    markdown_path = work_dir / "report.md"
    json_path = work_dir / "report.json"
    zip_path = work_dir / "bundle.zip"
    markdown_path.write_text(markdown, encoding="utf-8")
    write_json(json_path, bundle)

    extra_files: list[tuple[str, Path]] = [("report.md", markdown_path), ("report.json", json_path)]
    for label, run_obj in (("candidate", candidate), ("baseline", baseline)):
        if run_obj and run_obj.samples_path and Path(run_obj.samples_path).exists():
            extra_files.append((f"{label}_samples.jsonl", Path(run_obj.samples_path)))
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, path in extra_files:
            zf.write(path, arcname)

    report = Report(
        id=report_id,
        project_id=project.id,
        kind=kind,
        run_id=candidate.id,
        baseline_run_id=baseline.id if baseline else None,
        title=(title or default_title).strip(),
        markdown_path=str(markdown_path),
        json_path=str(json_path),
        zip_path=str(zip_path),
        session_id=session_id or candidate.session_id,
        created_at=now_utc(),
    )
    db.add(report)
    return report


async def emit_report_created(report: Report) -> None:
    await emit(
        report.session_id,
        "report.created",
        {
            "report_id": report.id,
            "title": report.title,
            "kind": report.kind,
            "run_id": report.run_id,
            "baseline_run_id": report.baseline_run_id,
            "download_url": f"/api/reports/{report.id}/download",
            "created_at": iso(report.created_at),
        },
    )


async def create_report_record(db, **kwargs) -> Report:
    report = stage_report_record(db, **kwargs)
    db.commit()
    db.refresh(report)
    await emit_report_created(report)
    return report
