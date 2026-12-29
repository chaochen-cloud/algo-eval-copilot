from __future__ import annotations

from typing import Any

WORKFLOW_SAMPLES: list[tuple] = [
    ("求购 304 不锈钢保温杯 5000 个", "需要 500ml 容量、可印 logo，交期 30 天内",
     {"title": "304 不锈钢保温杯询价单", "description": "采购 5000 个 304 不锈钢保温杯，500ml，支持 logo 印刷，交期 30 天内。", "quantity": "5000", "quantityUnit": "个"},
     "消费品", "RFQ",
     {"title": "304 不锈钢保温杯询价单", "description": "采购 5000 个 304 不锈钢保温杯，容量 500ml，可印 logo，期望交期 30 天内。", "quantity": "5000", "quantityUnit": "个"},
     (9, 9, 10, 9, "PASS", [], "要素齐全，与需求一致，可直接报价。")),
    ("采购瓦楞纸箱 20000 个", "五层加硬，尺寸 40x30x30cm，用于家电出口包装",
     {"title": "五层加硬瓦楞纸箱询价单", "description": "采购 20000 个五层加硬瓦楞纸箱，尺寸 40x30x30cm，用于家电出口包装。", "quantity": "20000", "quantityUnit": "个"},
     "包装", "RFQ",
     {"title": "瓦楞纸箱采购询价单", "description": "采购五层加硬瓦楞纸箱 20000 个，尺寸 40x30x30cm，适用于家电出口包装。", "quantity": "20000", "quantityUnit": "个"},
     (9, 8, 9, 9, "PASS", [], "规格与用途完整，数量单位一致。")),
    ("询价深沟球轴承 6204 共 3000 套", "要求 P5 精度，含出厂检测报告",
     {"title": "6204 深沟球轴承询价单", "description": "采购 3000 套 6204 深沟球轴承，P5 精度，需附出厂检测报告。", "quantity": "3000", "quantityUnit": "套"},
     "工业品", "RFQ",
     {"title": "深沟球轴承询价单", "description": "采购 6204 深沟球轴承 3000 套，精度等级 P5。", "quantity": "3000", "quantityUnit": "套"},
     (8, 6, 9, 7, "WARN", ["missing_key_info"], "遗漏出厂检测报告要求，需补充澄清。")),
    ("求购食品级 PET 瓶胚 100000 只", "28mm 瓶口，克重 18g，透明",
     {"title": "食品级 PET 瓶胚询价单", "description": "采购 100000 只食品级 PET 瓶胚，28mm 瓶口，克重 18g，透明。", "quantity": "100000", "quantityUnit": "只"},
     "包装", "RFQ",
     {"title": "PET 瓶胚询价单", "description": "采购食品级 PET 瓶胚 100000 只，瓶口 28mm，克重 18g，颜色透明。", "quantity": "100000", "quantityUnit": "只"},
     (9, 9, 9, 9, "PASS", [], "瓶口、克重与颜色均覆盖，可直接报价。")),
    ("采购工业铝型材 4040 共 2 吨", "国标 6063-T5，表面阳极氧化",
     {"title": "4040 工业铝型材询价单", "description": "采购 2 吨 4040 工业铝型材，国标 6063-T5，表面阳极氧化处理。", "quantity": "2", "quantityUnit": "吨"},
     "工业品", "RFQ",
     {"title": "工业铝型材询价单", "description": "采购 4040 工业铝型材 2 吨，材质 6063-T5，表面阳极氧化。", "quantity": "2", "quantityUnit": "吨"},
     (8, 8, 9, 8, "PASS", [], "材质与表面处理明确，数量单位一致。")),
    ("求购一次性丁腈手套 500 箱", "M 码为主，蓝色，需食品接触认证", None,
     "消费品", "RFQ",
     {"title": "一次性丁腈手套询价单", "description": "采购 500 箱一次性丁腈手套，以 M 码为主，蓝色，需具备食品接触认证。", "quantity": "500", "quantityUnit": "箱"},
     (9, 9, 9, 9, "PASS", [], "码数、颜色与认证要求齐全。")),
    ("定制亚克力展示架 800 个", "桌面款三层，丝印品牌 logo", None,
     "消费品", "RFQ",
     {"title": "亚克力展示架询价单", "description": "定制桌面三层亚克力展示架，具体数量与工艺待补充。", "quantity": "待定", "quantityUnit": "个"},
     (4, 3, 5, 3, "FAIL", ["missing_key_info", "not_actionable"], "丢失数量 800 与丝印 logo 要求，无法报价。")),
    ("出口的订单一直卡在报关，能帮忙查一下吗", "订单号 EX-2024-118，目的港汉堡", None,
     "客服", "客服",
     {"title": "出口订单报关进度查询", "description": "查询订单 EX-2024-118 的报关进度，目的港汉堡，需反馈卡点原因与预计放行时间。", "quantity": "1", "quantityUnit": "单"},
     (8, 8, 8, 8, "PASS", [], "订单号与诉求明确，可直接流转处理。")),
    ("样品运费谁承担？", "首次合作的供应商寄样", None,
     "客服", "客服",
     {"title": "样品运费承担规则咨询", "description": "咨询首次合作供应商寄样的运费承担规则。", "quantity": "1", "quantityUnit": "次"},
     (8, 7, 8, 7, "PASS", [], "诉求清楚，缺少样品品类等次要信息。")),
    ("发票开错了怎么重新开？", "增值税专用发票，税号填错", None,
     "客服", "客服",
     {"title": "增值税专用发票重开申请", "description": "因税号填写错误申请重开增值税专用发票。", "quantity": "1", "quantityUnit": "张"},
     (8, 8, 8, 8, "PASS", [], "错误原因与票种明确，可执行。")),
]


def _fixtures() -> dict[str, tuple]:
    return {f"wf-{index:03d}": sample for index, sample in enumerate(WORKFLOW_SAMPLES, start=1)}


def _stub(typ: Any) -> Any:
    return {"string": "（模拟值）", "number": 0, "integer": 0, "boolean": False, "object": {}, "array": []}.get(str(typ), "")


def simulated_generation_rows(dataset_rows: list[dict], schema: dict) -> list[dict]:
    fixtures = _fixtures()
    rows = []
    for row in dataset_rows:
        sid = str(row["sample_id"])
        sample = fixtures.get(sid)
        prediction = sample[5] if sample is not None else {key: _stub(typ) for key, typ in schema.items()}
        rows.append({"sample_id": sid, **prediction, "status": "generated", "reason": "（模拟 generate，未调用真实模型）"})
    return rows


def simulated_annotation_rows(dataset_rows: list[dict], low: float, high: float) -> list[dict]:
    fixtures = _fixtures()
    rows = []
    for row in dataset_rows:
        sid = str(row["sample_id"])
        sample = fixtures.get(sid)
        if sample is not None:
            clarity, completeness, accuracy, actionability, verdict, flags, reason = sample[6]
            score = round((clarity + completeness + accuracy + actionability) / 4, 1)
            breakdown = f"clarity {clarity} / completeness {completeness} / accuracy {accuracy} / actionability {actionability}；判定 {verdict}"
            if flags:
                breakdown += f"；风险 {'、'.join(flags)}"
            reason_text = f"（模拟裁判，未调用真实模型）{breakdown}。{reason}"
        else:
            score = round((low + high) / 2, 1)
            reason_text = "（模拟裁判，未调用真实模型）统一模拟分。"
        rows.append({"sample_id": sid, "score": min(max(score, low), high), "status": "scored", "reason": reason_text, "reviewer": ""})
    return rows
