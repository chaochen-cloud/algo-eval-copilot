from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import config
from ..db import SessionLocal
from ..models import EvalReport, EvalSpec, EvalTable, Execution, Project
from ..utils import new_id, now_utc, read_jsonl, write_json
from ..eval.simulated import WORKFLOW_SAMPLES
from ..eval.execution import execute_execution
from ..eval.report_metrics import compute_metrics, render_markdown
from . import eval_tables as table_service
from . import specs as spec_service

DEMO_PROJECT_ID = "demo-eval"

DIMENSIONS = [
    {"id": "completeness", "name": "报价要素完整性", "rules": "仅检查生成的询价单对象是否覆盖报价所需关键要素（材质/规格/数量/单位/用途/交期），0–10 分：10 分要素齐全可直接报价，6–9 分缺少次要信息，≤5 分缺少关键要素。",
     "fields": [{"key": "score", "type": "number", "score_range": [0, 10], "description": "完整性综合分"}]},
    {"id": "usability", "name": "可报价判定", "rules": "基于完整性判定是否可直接报价：PASS 可直接报价，WARN 需澄清次要信息，FAIL 缺关键要素无法报价。",
     "fields": [{"key": "verdict", "type": "enum", "enum": ["PASS", "WARN", "FAIL"], "description": "可报价判定"}]},
]

METRIC_CONFIG = {
    "metrics": [
        {"field": "completeness.score", "agg": "mean"},
        {"field": "completeness.score", "agg": "pass_rate", "params": {"threshold": 7}},
        {"field": "usability.verdict", "agg": "distribution"},
    ],
    "group_by": ["topic"],
}


def _demo_rows() -> list[dict[str, Any]]:
    rows = []
    for index, sample in enumerate(WORKFLOW_SAMPLES, start=1):
        title, question, _reference, topic, channel, generation, _scores = sample
        rows.append({
            "sample_id": f"wf-{index:03d}",
            "question": f"{title}（{question}）",
            "title": generation["title"], "description": generation["description"],
            "quantity": generation["quantity"], "quantityUnit": generation["quantityUnit"],
            "topic": topic, "channel": channel,
        })
    return rows


async def seed_eval_demo() -> dict[str, Any]:
    with SessionLocal() as db:
        project = db.get(Project, DEMO_PROJECT_ID)
        if project is not None and (project.workflow or {}).get("stage") == 4:
            wf = project.workflow
            if all(db.get(model, wf.get(key)) is not None for model, key in (
                (EvalTable, "evalTableId"), (EvalSpec, "specId"), (Execution, "executionId"), (EvalReport, "reportId"),
            )):
                return _payload(db, project, created=False)
        created = project is None
        if project is None:
            project = Project(id=DEMO_PROJECT_ID, name="示例 · RFQ 标注式评测",
                              description="四阶段标注式评测示例：原始二维表 → 规范 → 模拟执行 → 报告。全程模拟，不调用真实模型。",
                              workflow={}, created_at=now_utc(), updated_at=now_utc())
            db.add(project)
            db.commit()

    rows = _demo_rows()
    data = ("\n".join(json.dumps(row, ensure_ascii=False) for row in rows)).encode("utf-8")
    with SessionLocal() as db:
        project = db.get(Project, DEMO_PROJECT_ID)
        table = table_service.create_eval_table_upload(
            db, project, name="RFQ 询价单评测表", data=data, filename="rfq.jsonl",
            description="含待评询价单对象与原始需求、topic/channel 分桶字段。",
        )
        dimensions = spec_service.validate_dimensions(DIMENSIONS)
        spec = EvalSpec(id=new_id("spec"), project_id=DEMO_PROJECT_ID, name="RFQ 报价质量规范",
                        description="完整性评分 + 可报价判定", rules="按报价质量对每条询价单对象逐维度标注。",
                        dimensions=dimensions, input_columns=["question", "title", "description", "quantity", "quantityUnit"],
                        status="ready", created_at=now_utc(), updated_at=now_utc())
        db.add(spec)
        db.commit()
        db.refresh(spec)
        exe = Execution(
            id=new_id("exe"), project_id=DEMO_PROJECT_ID, eval_table_id=table.id, eval_spec_id=spec.id,
            name="RFQ 标注式评测 · 模拟执行", spec_snapshot={"rules": spec.rules, "dimensions": dimensions, "input_columns": spec.input_columns},
            simulated=True, concurrency=2, status="queued", created_at=now_utc(),
        )
        db.add(exe)
        db.commit()
        exe_id = exe.id

    await execute_execution(exe_id)

    with SessionLocal() as db:
        exe = db.get(Execution, exe_id)
        rows = read_jsonl(Path(exe.wide_table_path))
        result = compute_metrics(rows, METRIC_CONFIG)
        title = "RFQ 报价质量评测报告"
        markdown = render_markdown(title, exe.name, result, METRIC_CONFIG)
        report = EvalReport(id=new_id("rpt"), project_id=DEMO_PROJECT_ID, execution_id=exe.id, title=title,
                            metric_config=METRIC_CONFIG, metrics=result, status="ready", created_at=now_utc())
        directory = config.ensure_dir(config.WORKSPACE_DIR / config.EVAL_REPORTS_DIR / report.id)
        report.markdown_path = str(directory / "report.md")
        report.json_path = str(directory / "report.json")
        Path(report.markdown_path).write_text(markdown, encoding="utf-8")
        write_json(Path(report.json_path), {"title": title, "execution_id": exe.id, "metric_config": METRIC_CONFIG, "metrics": result})
        db.add(report)
        project = db.get(Project, DEMO_PROJECT_ID)
        project.workflow = {
            "stage": 4, "evalTableId": table.id, "specId": spec.id, "executionId": exe.id, "reportId": report.id,
            "updatedAt": now_utc().isoformat(),
        }
        db.commit()
        return _payload(db, project, created=created)


def _payload(db, project: Project, created: bool) -> dict[str, Any]:
    from ..serializers_eval import eval_report_dict, eval_spec_dict, eval_table_dict, execution_dict
    from ..serializers import project_dict

    wf = project.workflow
    return {
        "project": project_dict(project), "created": created,
        "eval_table": eval_table_dict(db.get(EvalTable, wf["evalTableId"])),
        "spec": eval_spec_dict(db.get(EvalSpec, wf["specId"])),
        "execution": execution_dict(db.get(Execution, wf["executionId"])),
        "report": eval_report_dict(db.get(EvalReport, wf["reportId"])),
    }