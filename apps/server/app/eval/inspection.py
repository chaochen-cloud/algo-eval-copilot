from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from ..utils import now_utc, read_jsonl, write_json, write_jsonl

VERDICT_SCORE = {"correct": 1.0, "partial": 0.5, "wrong": 0.0}
VERDICT_LABELS = {"correct": "正确", "partial": "部份正确", "wrong": "错误"}
COL_VERDICT = "inspection.verdict"
COL_SCORE = "inspection.score"
COL_NOTE = "inspection.note"
COL_REVIEWED_AT = "inspection.reviewed_at"
INSPECTION_COLS = (COL_VERDICT, COL_SCORE, COL_NOTE, COL_REVIEWED_AT)


def sidecar_path(exe) -> Path:
    return Path(exe.wide_table_path).parent / "inspection.json"


def load_meta(exe) -> dict | None:
    path = sidecar_path(exe)
    if not path.exists():
        return None
    import json

    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def save_meta(exe, meta: dict) -> None:
    write_json(sidecar_path(exe), meta)


def _annotation_columns(exe) -> list[str]:
    dims = (exe.spec_snapshot or {}).get("dimensions") or []
    return [f"{d['id']}.{f['key']}" for d in dims for f in d.get("fields", [])]


def _eligible_rows(rows: list[dict], ann_cols: list[str]) -> list[dict]:
    if not ann_cols:
        return rows
    return [r for r in rows if any(r.get(c) is not None for c in ann_cols)]


def counters(rows: list[dict]) -> dict[str, int]:
    out = {"sample_size": 0, "reviewed": 0, "correct": 0, "partial": 0, "wrong": 0, "pending": 0}
    for row in rows:
        verdict = row.get(COL_VERDICT)
        if not verdict:
            continue
        out["sample_size"] += 1
        if verdict == "pending":
            out["pending"] += 1
        elif verdict in VERDICT_SCORE:
            out["reviewed"] += 1
            out[verdict] += 1
    return out


def summary_from_rows(rows: list[dict]) -> dict[str, Any]:
    c = counters(rows)
    reviewed = c["reviewed"]
    correct_rate = c["correct"] / reviewed if reviewed else None
    weighted_rate = (c["correct"] + 0.5 * c["partial"]) / reviewed if reviewed else None
    return {
        **c,
        "correct_rate": correct_rate,
        "weighted_rate": weighted_rate,
        "distribution": {v: c[v] for v in ("correct", "partial", "wrong")},
    }


def render_inspection(summary: dict | None) -> str:
    if not summary or not summary.get("sample_size"):
        return ""

    def pct(value: Any) -> str:
        return f"{value * 100:.1f}%" if isinstance(value, (int, float)) else "—"

    lines = [
        "## 人工抽检",
        "",
        f"抽样 {summary['sample_size']} 条，已评 {summary['reviewed']} 条（未评 {summary['pending']} 条）。",
        "",
        "| 判定 | 数量 | 占比（已评） |",
        "| --- | --- | --- |",
    ]
    reviewed = summary["reviewed"]
    for verdict in ("correct", "partial", "wrong"):
        count = summary[verdict]
        share = f"{count / reviewed * 100:.1f}%" if reviewed else "—"
        lines.append(f"| {VERDICT_LABELS[verdict]} | {count} | {share} |")
    lines += [
        "",
        f"- 严格正确率（正确 / 已评）：{pct(summary['correct_rate'])}",
        f"- 加权正确率（部份正确按 0.5 计）：{pct(summary['weighted_rate'])}",
        "",
        "人工抽检针对本次执行的机器标注，由人工逐条判定，作为评测数据质量的参考；分母仅含已评样本。",
        "",
    ]
    return "\n".join(lines)


def create_inspection(exe, *, ratio: float, name: str, seed: int | None = None) -> dict:
    rows = read_jsonl(Path(exe.wide_table_path))
    if not rows:
        raise ValueError("执行无宽表数据，无法抽检")
    ann_cols = _annotation_columns(exe)
    eligible = _eligible_rows(rows, ann_cols)
    if not eligible:
        raise ValueError("执行无有效标注样本，无法抽检")
    ratio = max(0.01, min(1.0, ratio))
    sample_size = max(1, min(len(eligible), round(len(eligible) * ratio)))
    seed = seed if seed is not None else random.randint(0, 2**31 - 1)
    picked = random.Random(seed).sample(eligible, sample_size)
    picked_ids = {str(r.get("sample_id")) for r in picked}
    for row in rows:
        if str(row.get("sample_id")) in picked_ids:
            row[COL_VERDICT] = "pending"
            row[COL_SCORE] = None
            row.setdefault(COL_NOTE, "")
            row.setdefault(COL_REVIEWED_AT, None)
    write_jsonl(Path(exe.wide_table_path), rows)
    meta = {
        "execution_id": exe.id,
        "name": name or f"人工抽检 · {exe.name}",
        "ratio": ratio,
        "seed": seed,
        "sample_size": sample_size,
        "sampled_ids": sorted(picked_ids),
        "status": "in_progress",
        "created_at": now_utc().isoformat(),
        "finished_at": None,
    }
    save_meta(exe, meta)
    return meta


def set_verdict(exe, sample_id: str, verdict: str, note: str | None = None) -> dict:
    if verdict not in VERDICT_SCORE:
        raise ValueError("判定必须为 correct / partial / wrong")
    rows = read_jsonl(Path(exe.wide_table_path))
    found = False
    for row in rows:
        if str(row.get("sample_id")) == sample_id and row.get(COL_VERDICT):
            row[COL_VERDICT] = verdict
            row[COL_SCORE] = VERDICT_SCORE[verdict]
            if note is not None:
                row[COL_NOTE] = note
            row[COL_REVIEWED_AT] = now_utc().isoformat()
            found = True
            break
    if not found:
        raise ValueError("该样本不在本次抽检范围内")
    write_jsonl(Path(exe.wide_table_path), rows)
    meta = load_meta(exe) or {}
    c = counters(rows)
    meta["status"] = "completed" if c["pending"] == 0 and c["sample_size"] > 0 else "in_progress"
    meta["finished_at"] = now_utc().isoformat() if meta["status"] == "completed" else None
    save_meta(exe, meta)
    return meta


def delete_inspection(exe) -> None:
    path = Path(exe.wide_table_path)
    if path.exists():
        rows = read_jsonl(path)
        for row in rows:
            for col in INSPECTION_COLS:
                row.pop(col, None)
        write_jsonl(path, rows)
    sidecar = sidecar_path(exe)
    if sidecar.exists():
        sidecar.unlink()