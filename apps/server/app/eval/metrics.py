from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..acp.judge import QoderJudge

TASK_TYPES = ("classification", "ranking", "generation", "regression", "rag", "agent", "structured")
TASK_LABELS = {
    "classification": "分类",
    "ranking": "排序 / 推荐",
    "generation": "文本生成",
    "regression": "回归",
    "rag": "RAG",
    "agent": "Agent（离线）",
    "structured": "结构化对象",
}


class MetricError(Exception):
    pass


@dataclass
class Sample:
    sample_id: str
    label: Any
    prediction: Any
    metadata: dict[str, Any] = field(default_factory=dict)
    input: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class MetricOutput:
    metrics: dict[str, float | None]
    per_sample: dict[str, dict[str, float]]
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class MetricContext:
    work_dir: Path
    judge: QoderJudge | None = None


def _is_scalar(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool))


def _label_key(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, (int, str)):
        return str(value).strip()
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _to_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(number):
        return None
    return number


def _sample_id(value: Any) -> str:
    key = _label_key(value)
    return key if key is not None else ""


# ---------------------------------------------------------------------------
# Task-specific parsing / validation
# ---------------------------------------------------------------------------

def parse_relevance(label: Any) -> dict[str, float] | None:
    if label is None:
        return None
    if isinstance(label, dict):
        grades: dict[str, float] = {}
        for key, value in label.items():
            number = _to_number(value)
            item_id = _label_key(key)
            if number is None or not item_id:
                return None
            grades[item_id] = number
        return grades
    if isinstance(label, (list, tuple)):
        grades = {}
        for item in label:
            if isinstance(item, dict):
                raw_id = item.get("id", item.get("item_id", item.get("doc_id")))
                raw_grade = item.get("grade", item.get("relevance", item.get("score", 1.0)))
                item_id = _label_key(raw_id)
                number = _to_number(raw_grade)
                if not item_id or number is None:
                    return None
                grades[item_id] = number
            else:
                item_id = _label_key(item)
                if not item_id:
                    return None
                grades[item_id] = grades.get(item_id, 0.0) + 1.0
        return grades
    if _is_scalar(label):
        key = _label_key(label)
        return {key: 1.0} if key else None
    return None


def parse_ranking(prediction: Any) -> list[str] | None:
    if prediction is None:
        return None
    if isinstance(prediction, (list, tuple)):
        result: list[str] = []
        for item in prediction:
            if isinstance(item, dict):
                raw_id = item.get("id", item.get("item_id", item.get("doc_id")))
            else:
                raw_id = item
            item_id = _label_key(raw_id)
            if not item_id:
                return None
            result.append(item_id)
        return result
    if isinstance(prediction, str):
        text = prediction.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except ValueError:
                return None
            if not isinstance(parsed, list):
                return None
            return parse_ranking(parsed)
        return [part.strip() for part in re.split(r"[,;]", text) if part.strip()]
    if _is_scalar(prediction):
        key = _label_key(prediction)
        return [key] if key else None
    return None


def parse_references(label: Any) -> list[str] | None:
    if label is None:
        return None
    if isinstance(label, (list, tuple)):
        refs: list[str] = []
        for item in label:
            if isinstance(item, (str, int, float)) and not isinstance(item, bool):
                refs.append(str(item))
            elif isinstance(item, bool):
                refs.append("true" if item else "false")
            else:
                return None
        return refs
    if isinstance(label, (str, int, float, bool)):
        if isinstance(label, float) and math.isnan(label):
            return None
        return [str(label)]
    return None


def validate_evaluation_label(task_type: str, label: Any, inputs: Any) -> str | None:
    if task_type not in ("rag", "agent"):
        return None
    input_name = "question" if task_type == "rag" else "goal"
    if not isinstance(inputs, dict) or not isinstance(inputs.get(input_name), str) or not inputs[input_name].strip():
        return f"input.{input_name} 必须是非空文本"
    if not isinstance(label, dict):
        return "label 必须是 JSON 对象"
    if task_type == "rag":
        if "references" not in label and "relevant_ids" not in label:
            return "RAG label 至少提供 references 或 relevant_ids"
        if "references" in label and (not isinstance(label["references"], list) or not label["references"] or any(not isinstance(ref, str) or not ref.strip() for ref in label["references"])):
            return "references 必须是非空参考答案文本数组"
        if "relevant_ids" in label and (not isinstance(label["relevant_ids"], list) or any(not isinstance(doc_id, str) or not doc_id.strip() for doc_id in label["relevant_ids"])):
            return "relevant_ids 必须是文本 ID 数组"
        return None
    checks = label.get("checks")
    if not isinstance(checks, list) or not checks:
        return "Agent checks 必须是非空校验规则数组"
    for check in checks:
        if not isinstance(check, dict) or check.get("op") not in ("eq", "exists"):
            return "checks 仅支持 eq / exists 操作"
        path = check.get("path")
        if not isinstance(path, str) or (path and not path.startswith("/")) or re.search(r"~(?![01])", path):
            return "checks.path 必须是合法 JSON Pointer"
        if check["op"] == "eq" and "value" not in check:
            return "eq 校验必须提供 value"
    if "expected_tool_calls" in label:
        calls = label["expected_tool_calls"]
        if not isinstance(calls, list) or any(not isinstance(call, dict) or not isinstance(call.get("name"), str) or not call["name"].strip() or not isinstance(call.get("arguments"), dict) for call in calls):
            return "expected_tool_calls 必须是包含 name 和 arguments 对象的数组"
    return None


def validate_sample_pair(task_type: str, label: Any, prediction: Any) -> str | None:
    """Returns None when valid, otherwise a human-readable reason."""
    if task_type == "structured":
        if not isinstance(prediction, dict) or not prediction:
            return "结构化预测必须是非空 JSON 对象"
        if not any(value is not None for value in prediction.values()):
            return "结构化预测缺少有效字段值"
        return None
    if task_type in ("rag", "agent"):
        if not isinstance(prediction, dict):
            return "预测必须是结构化 JSON 对象"
        if task_type == "rag":
            if "answer" in prediction and not isinstance(prediction["answer"], str):
                return "RAG answer 必须是文本"
            contexts = prediction.get("retrieved_contexts")
            if contexts is not None and (not isinstance(contexts, list) or any(not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip() or ("text" in item and not isinstance(item["text"], str)) for item in contexts)):
                return "retrieved_contexts 必须是包含文本 id、可选 text 的对象数组"
            return None
        if prediction.get("status") not in ("completed", "failed", "timeout", "cancelled"):
            return "Agent status 必须是 completed / failed / timeout / cancelled"
        if prediction.get("status") == "completed" and "final_state" not in prediction:
            return "已完成的 Agent 结果必须提供 final_state"
        calls = prediction.get("tool_calls")
        if not isinstance(calls, list) or any(not isinstance(call, dict) or not isinstance(call.get("name"), str) or not call["name"].strip() or not isinstance(call.get("arguments"), dict) or call.get("status") not in ("completed", "failed", "timeout", "cancelled") for call in calls):
            return "tool_calls 必须包含 name、arguments 对象和明确的 status"
        return None
    if task_type == "classification":
        if label is None or prediction is None:
            return "标注或预测为空"
        if not _is_scalar(prediction):
            return "分类预测必须是标量标签"
        if not _is_scalar(label):
            return "分类标注必须是标量标签"
        return None
    if task_type == "regression":
        if _to_number(label) is None or _to_number(prediction) is None:
            return "标注或预测不是有效数值"
        return None
    if task_type == "generation":
        refs = parse_references(label)
        if refs is None or len(refs) == 0:
            return "参考文本为空或格式无效"
        if prediction is None or isinstance(prediction, (dict, list, tuple)):
            return "生成预测必须是文本"
        if not _is_scalar(prediction):
            return "生成预测格式无效"
        return None
    if task_type == "ranking":
        grades = parse_relevance(label)
        if grades is None:
            return "相关性标注格式无效（应为相关 ID 列表或 {ID: 相关度}）"
        if parse_ranking(prediction) is None:
            return "排序预测格式无效（应为有序 ID 列表）"
        return None
    return f"未知任务类型: {task_type}"


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

class ClassificationMetric:
    type = "classification"
    task_type = "classification"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        average = str(params.get("average") or "macro").lower()
        if average not in ("macro", "weighted", "micro", "binary"):
            raise MetricError("classification.average 仅支持 macro / weighted / micro / binary")
        positive_label = params.get("positive_label")
        if positive_label is not None:
            positive_label = _label_key(positive_label)
        if average == "binary" and positive_label is None:
            raise MetricError("average=binary 时必须提供 positive_label")
        labels = params.get("labels")
        if labels is not None:
            if not isinstance(labels, list):
                raise MetricError("classification.labels 必须是标签列表")
            labels = [_label_key(x) for x in labels]
        return {"average": average, "positive_label": positive_label, "labels": labels}

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        pairs: list[tuple[str, str, str]] = []
        for sample in samples:
            label = _label_key(sample.label)
            pred = _label_key(sample.prediction)
            if label is None or pred is None:
                continue
            pairs.append((sample.sample_id, label, pred))
        if not pairs:
            raise MetricError("没有可用于分类评测的有效样本")
        y_true = [p[1] for p in pairs]
        y_pred = [p[2] for p in pairs]
        classes = params.get("labels") or sorted(set(y_true) | set(y_pred))
        n = len(pairs)
        accuracy = sum(1 for t, p in zip(y_true, y_pred) if t == p) / n

        per_class: dict[str, dict[str, float]] = {}
        total_support = 0
        for cls in classes:
            tp = sum(1 for t, p in zip(y_true, y_pred) if t == cls and p == cls)
            fp = sum(1 for t, p in zip(y_true, y_pred) if t != cls and p == cls)
            fn = sum(1 for t, p in zip(y_true, y_pred) if t == cls and p != cls)
            support = tp + fn
            total_support += support
            precision = tp / (tp + fp) if (tp + fp) else 0.0
            recall = tp / (tp + fn) if (tp + fn) else 0.0
            f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
            per_class[cls] = {
                "precision": precision,
                "recall": recall,
                "f1": f1,
                "support": float(support),
            }

        present = [c for c in classes if per_class[c]["support"] > 0 or any(p == c for p in y_pred)]
        divisor = len(present) or 1
        macro = {
            key: sum(per_class[c][key] for c in present) / divisor
            for key in ("precision", "recall", "f1")
        }
        weight_base = sum(per_class[c]["support"] for c in classes)
        if weight_base > 0:
            weighted = {
                key: sum(per_class[c][key] * per_class[c]["support"] for c in classes) / weight_base
                for key in ("precision", "recall", "f1")
            }
        else:
            weighted = {"precision": 0.0, "recall": 0.0, "f1": 0.0}
        micro = {"precision": accuracy, "recall": accuracy, "f1": accuracy}

        positive_label = params.get("positive_label")
        binary: dict[str, float] | None = None
        if positive_label is not None:
            tp = sum(1 for t, p in zip(y_true, y_pred) if t == positive_label and p == positive_label)
            fp = sum(1 for t, p in zip(y_true, y_pred) if t != positive_label and p == positive_label)
            fn = sum(1 for t, p in zip(y_true, y_pred) if t == positive_label and p != positive_label)
            precision = tp / (tp + fp) if (tp + fp) else 0.0
            recall = tp / (tp + fn) if (tp + fn) else 0.0
            f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
            binary = {"precision": precision, "recall": recall, "f1": f1}

        average = params.get("average", "macro")
        if average == "binary":
            primary = binary
        elif average == "weighted":
            primary = weighted
        elif average == "micro":
            primary = micro
        else:
            primary = macro

        metrics: dict[str, float | None] = {
            "accuracy": accuracy,
            "precision": primary["precision"],
            "recall": primary["recall"],
            "f1": primary["f1"],
            "macro_f1": macro["f1"],
            "weighted_f1": weighted["f1"],
            "micro_f1": micro["f1"],
        }
        index = {c: i for i, c in enumerate(classes)}
        matrix = [[0 for _ in classes] for _ in classes]
        for t, p in zip(y_true, y_pred):
            if t in index and p in index:
                matrix[index[t]][index[p]] += 1

        per_sample = {
            sid: {"accuracy": 1.0 if t == p else 0.0}
            for sid, t, p in pairs
        }
        details = {
            "classes": classes,
            "per_class": per_class,
            "confusion_matrix": {"labels": classes, "matrix": matrix},
            "average": average,
            "positive_label": positive_label,
        }
        return MetricOutput(metrics=metrics, per_sample=per_sample, details=details)


# ---------------------------------------------------------------------------
# Regression
# ---------------------------------------------------------------------------

class RegressionMetric:
    type = "regression"
    task_type = "regression"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        return {}

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        rows: list[tuple[str, float, float]] = []
        for sample in samples:
            y = _to_number(sample.label)
            yhat = _to_number(sample.prediction)
            if y is None or yhat is None:
                continue
            rows.append((sample.sample_id, y, yhat))
        if not rows:
            raise MetricError("没有可用于回归评测的有效样本")
        n = len(rows)
        abs_errors = [abs(y - yhat) for _, y, yhat in rows]
        sq_errors = [(y - yhat) ** 2 for _, y, yhat in rows]
        mae = sum(abs_errors) / n
        mse = sum(sq_errors) / n
        rmse = math.sqrt(mse)
        r2: float | None
        if n < 2:
            r2 = None
        else:
            mean_y = sum(y for _, y, _ in rows) / n
            sst = sum((y - mean_y) ** 2 for _, y, _ in rows)
            r2 = 1.0 - sum(sq_errors) / sst if sst > 0 else None
        per_sample = {
            sid: {"mae": abs_err, "squared_error": sq_err}
            for (sid, _, _), abs_err, sq_err in zip(rows, abs_errors, sq_errors)
        }
        metrics: dict[str, float | None] = {"mae": mae, "rmse": rmse, "r2": r2}
        return MetricOutput(metrics=metrics, per_sample=per_sample, details={"count": n})


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

def _normalize_text(text: Any, normalize: bool = True) -> str:
    value = unicodedata.normalize("NFKC", str(text))
    if normalize:
        value = value.lower()
        value = "".join(ch for ch in value if not unicodedata.category(ch).startswith("P"))
    return re.sub(r"\s+", " ", value).strip()


def _tokenize(text: str, token_mode: str) -> list[str]:
    if token_mode == "char":
        return list(text.replace(" ", ""))
    return text.split()


def _token_f1(prediction: str, reference: str, token_mode: str) -> float:
    pred_tokens = _tokenize(prediction, token_mode)
    ref_tokens = _tokenize(reference, token_mode)
    if not pred_tokens and not ref_tokens:
        return 1.0
    if not pred_tokens or not ref_tokens:
        return 0.0
    common = sum((Counter(pred_tokens) & Counter(ref_tokens)).values())
    if common == 0:
        return 0.0
    precision = common / len(pred_tokens)
    recall = common / len(ref_tokens)
    return 2 * precision * recall / (precision + recall)


class GenerationMetric:
    type = "generation"
    task_type = "generation"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        token_mode = str(params.get("token_mode") or "whitespace").lower()
        if token_mode not in ("whitespace", "char"):
            raise MetricError("generation.token_mode 仅支持 whitespace / char")
        return {"normalize": bool(params.get("normalize", True)), "token_mode": token_mode}

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        normalize = params["normalize"]
        token_mode = params["token_mode"]
        em_scores: list[float] = []
        f1_scores: list[float] = []
        per_sample: dict[str, dict[str, float]] = {}
        for sample in samples:
            refs = parse_references(sample.label)
            if not refs or sample.prediction is None:
                continue
            pred_norm = _normalize_text(sample.prediction, normalize)
            ref_norms = [_normalize_text(ref, normalize) for ref in refs]
            em = 1.0 if any(pred_norm == ref for ref in ref_norms) else 0.0
            f1 = max(_token_f1(pred_norm, ref, token_mode) for ref in ref_norms)
            em_scores.append(em)
            f1_scores.append(f1)
            per_sample[sample.sample_id] = {"exact_match": em, "token_f1": f1}
        if not em_scores:
            raise MetricError("没有可用于生成评测的有效样本")
        metrics: dict[str, float | None] = {
            "exact_match": sum(em_scores) / len(em_scores),
            "token_f1": sum(f1_scores) / len(f1_scores),
        }
        return MetricOutput(
            metrics=metrics,
            per_sample=per_sample,
            details={"count": len(em_scores), "normalize": normalize, "token_mode": token_mode},
        )


class LLMJudgeMetric:
    type = "llm_judge"
    task_type = "generation"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        min_score = float(params.get("min_score", 0))
        max_score = float(params.get("max_score", 10))
        threshold = float(params.get("pass_threshold", min_score + (max_score - min_score) * 0.8))
        timeout = float(params.get("timeout_seconds", 120))
        if not all(math.isfinite(value) for value in (min_score, max_score, threshold, timeout)):
            raise MetricError("LLM Judge 的评分参数必须为有限数值")
        if max_score <= min_score or timeout <= 0:
            raise MetricError("LLM Judge 要求 max_score 大于 min_score，且超时为正数")
        return {
            "transport": "acp", "agent_profile_id": "qoder",
            "rubric": str(params.get("rubric") or "请评估模型输出与参考答案在事实正确性、完整性和表达清晰度上的一致性。").strip(),
            "min_score": min_score, "max_score": max_score, "pass_threshold": threshold,
            "timeout_seconds": timeout, "concurrency": max(1, min(int(params.get("concurrency", 1)), 4)),
        }

    @staticmethod
    def _parse_score(content: str) -> tuple[float, str]:
        text = content.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        try:
            data = json.loads(text)
            if not isinstance(data, dict) or isinstance(data.get("score"), bool):
                raise ValueError()
            score = float(data["score"])
            reason = data["reason"]
            if not math.isfinite(score) or not isinstance(reason, str) or not reason.strip():
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            raise MetricError(f"Qoder 裁判未返回有效的 score / reason JSON: {content[:160]}")
        return score, reason[:600]

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        usable = []
        for sample in samples:
            refs = parse_references(sample.label)
            if refs and sample.prediction is not None:
                usable.append((sample, refs, str(sample.prediction)))
        if not usable:
            raise MetricError("没有可用于 LLM Judge 评测的有效样本")
        if ctx.judge is None:
            ctx.judge = QoderJudge.from_database()
        judge = ctx.judge
        cache_path = ctx.work_dir / "judge_acp_cache.json"
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}

        def key_for(refs: list[str], prediction: str) -> str:
            raw = json.dumps(["acp-qoder-v1", judge.identity, params["rubric"], params["min_score"], params["max_score"], refs, prediction], ensure_ascii=False)
            return hashlib.sha256(raw.encode()).hexdigest()

        missing = {}
        for _, refs, prediction in usable:
            key = key_for(refs, prediction)
            if key not in cache:
                missing[key] = {"key": key, "references": refs, "prediction": prediction}
        if missing:
            outputs = await judge.score(list(missing.values()), params, ctx.work_dir)
            for key, output in outputs.items():
                score, reason = self._parse_score(output["text"])
                if not params["min_score"] <= score <= params["max_score"]:
                    raise MetricError("Qoder 裁判分数超出配置范围，未采纳该评分")
                cache[key] = {"score": score, "reason": reason, "acp_session_id": output["acp_session_id"]}
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

        scores = []
        passes = []
        per_sample = {}
        reasons = []
        for sample, refs, prediction in usable:
            result = cache[key_for(refs, prediction)]
            score = result["score"]
            passed = 1.0 if score >= params["pass_threshold"] else 0.0
            scores.append(score)
            passes.append(passed)
            per_sample[sample.sample_id] = {"llm_judge": score, "llm_judge_pass": passed}
            if len(reasons) < 50:
                reasons.append({"sample_id": sample.sample_id, "score": score, "reason": result["reason"], "acp_session_id": result["acp_session_id"]})
        return MetricOutput(
            metrics={"llm_judge": sum(scores) / len(scores), "llm_judge_pass_rate": sum(passes) / len(passes)},
            per_sample=per_sample,
            details={
                "transport": "acp", "agent_profile_id": "qoder", "agent_name": judge.profile["name"],
                "agent_info": judge.agent_info, "count": len(scores), "reasons": reasons,
                "pass_threshold": params["pass_threshold"], "min_score": params["min_score"], "max_score": params["max_score"],
            },
        )


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------

def _normalize_k_values(raw: Any) -> list[int]:
    if raw is None:
        raw = [5, 10]
    if not isinstance(raw, (list, tuple)):
        raise MetricError("ranking.k_values 必须是正整数列表，例如 [5, 10]")
    values: set[int] = set()
    for item in raw:
        try:
            value = int(item)
        except (TypeError, ValueError):
            raise MetricError("ranking.k_values 必须全部是正整数")
        if value <= 0:
            raise MetricError("ranking.k_values 必须全部是正整数")
        values.add(value)
    if not values:
        raise MetricError("ranking.k_values 不能为空")
    return sorted(values)


def _dcg(gains: list[float], k: int) -> float:
    total = 0.0
    for index, gain in enumerate(gains[:k]):
        if gain <= 0:
            continue
        total += (2.0 ** gain - 1.0) / math.log2(index + 2.0)
    return total


class RankingMetric:
    type = "ranking"
    task_type = "ranking"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        return {"k_values": _normalize_k_values(params.get("k_values"))}

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        k_values: list[int] = params["k_values"]
        totals: dict[str, float] = {}
        per_sample: dict[str, dict[str, float]] = {}
        used = 0
        for sample in samples:
            grades = parse_relevance(sample.label)
            ranking = parse_ranking(sample.prediction)
            if grades is None or ranking is None:
                continue
            deduped: list[str] = []
            seen: set[str] = set()
            for item in ranking:
                if item not in seen:
                    seen.add(item)
                    deduped.append(item)
            grades = {str(k): float(v) for k, v in grades.items()}
            relevant_total = sum(1 for grade in grades.values() if grade > 0)
            gains = [grades.get(item, 0.0) for item in deduped]
            binary = [gain > 0 for gain in gains]
            ideal_gains = sorted((g for g in grades.values() if g > 0), reverse=True)

            first_rel_rank = next((i + 1 for i, flag in enumerate(binary) if flag), None)
            sample_scores: dict[str, float] = {}
            for k in k_values:
                dcg = _dcg(gains, k)
                idcg = _dcg(ideal_gains, k)
                ndcg = dcg / idcg if idcg > 0 else 0.0
                hits = sum(1 for flag in binary[:k] if flag)
                recall = hits / relevant_total if relevant_total > 0 else 0.0
                hitrate = 1.0 if hits > 0 else 0.0
                sample_scores[f"ndcg@{k}"] = ndcg
                sample_scores[f"recall@{k}"] = recall
                sample_scores[f"hitrate@{k}"] = hitrate
            sample_scores["mrr"] = 1.0 / first_rel_rank if first_rel_rank else 0.0
            per_sample[sample.sample_id] = sample_scores
            for name, value in sample_scores.items():
                totals[name] = totals.get(name, 0.0) + value
            used += 1
        if used == 0:
            raise MetricError("没有可用于排序评测的有效样本")

        metrics: dict[str, float | None] = {}
        for k in k_values:
            metrics[f"ndcg@{k}"] = totals[f"ndcg@{k}"] / used
        metrics["mrr"] = totals["mrr"] / used
        for k in k_values:
            metrics[f"recall@{k}"] = totals[f"recall@{k}"] / used
        for k in k_values:
            metrics[f"hitrate@{k}"] = totals[f"hitrate@{k}"] / used
        return MetricOutput(
            metrics=metrics,
            per_sample=per_sample,
            details={"k_values": k_values, "count": used},
        )


class RagRetrievalMetric:
    type = "rag_retrieval"
    task_type = "rag"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        return {"k_values": _normalize_k_values(params.get("k_values"))}

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        per_sample = {}
        details = {}
        for sample in samples:
            relevant = set(sample.label.get("relevant_ids") or [])
            if not relevant:
                details[sample.sample_id] = {"error": "缺少非空 relevant_ids，无法计算检索召回"}
                continue
            prediction = sample.prediction if isinstance(sample.prediction, dict) else {}
            contexts = prediction.get("retrieved_contexts") or []
            ids = list(dict.fromkeys(item["id"] for item in contexts)) if not sample.error else []
            per_sample[sample.sample_id] = {
                f"rag_recall@{k}": len(relevant.intersection(ids[:k])) / len(relevant)
                for k in params["k_values"]
            }
            details[sample.sample_id] = {"relevant_ids": sorted(relevant), "retrieved_ids": ids, "error": sample.error}
            if "retrieved_contexts" not in prediction and not sample.error:
                details[sample.sample_id]["error"] = "缺少 retrieved_contexts，召回按 0 计入"
        if not per_sample:
            raise MetricError("没有包含非空 relevant_ids 的样本，无法计算检索召回")
        metrics = {name: sum(scores[name] for scores in per_sample.values()) / len(per_sample) for name in next(iter(per_sample.values()))}
        return MetricOutput(metrics, per_sample, {"count": len(per_sample), "sample_details": details})


class RagJudgeMetric:
    task_type = "rag"

    def __init__(self, criterion: str) -> None:
        self.type = f"rag_{criterion}"
        self.criterion = criterion

    def normalize_params(self, params: dict[str, Any]) -> dict[str, Any]:
        rubric = (
            "仅依据问题和参考答案，评估回答的事实正确性和完整性，允许同义表达。"
            if self.criterion == "correctness" else
            "仅依据实际检索上下文，评估回答的事实陈述是否有证据支持；无依据或与上下文矛盾的陈述应扣分，不使用外部知识补足证据。"
        )
        return LLMJudgeMetric.normalize_params({**params, "rubric": params.get("rubric") or rubric})

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        details = {}
        items = {}
        keys = {}
        if ctx.judge is None:
            ctx.judge = QoderJudge.from_database()
        judge = ctx.judge
        for sample in samples:
            prediction = sample.prediction if isinstance(sample.prediction, dict) else {}
            answer = prediction.get("answer")
            question = sample.input.get("question")
            refs = sample.label.get("references") or []
            contexts = prediction.get("retrieved_contexts") or []
            error = sample.error
            if not error and (not isinstance(question, str) or not question.strip() or not isinstance(answer, str) or not answer.strip()):
                error = "缺少问题或非空回答，无法评分"
            if not error and self.criterion == "correctness" and not refs:
                error = "缺少参考答案，无法评价回答正确性"
            if not error and self.criterion == "faithfulness" and (not contexts or any(not item.get("text", "").strip() for item in contexts)):
                error = "缺少实际检索文本，无法评价忠实度"
            if error:
                details[sample.sample_id] = {"error": error}
                continue
            payload = {"question": question, "prediction": answer, "references": refs if self.criterion == "correctness" else []}
            if self.criterion == "faithfulness":
                payload["retrieved_contexts"] = [{"id": item["id"], "text": item["text"]} for item in contexts]
            raw = json.dumps([self.type, judge.identity, params["rubric"], params["min_score"], params["max_score"], payload], sort_keys=True, ensure_ascii=False)
            key = hashlib.sha256(raw.encode()).hexdigest()
            keys[sample.sample_id] = key
            items[key] = {"key": key, **payload}
        if not items:
            raise MetricError("没有可评分的 RAG 样本：" + "; ".join(sorted({item["error"] for item in details.values()})))
        cache_path = ctx.work_dir / f"{self.type}_cache.json"
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        missing = [item for key, item in items.items() if key not in cache]
        if missing:
            outputs = await judge.score(missing, params, ctx.work_dir)
            for key, output in outputs.items():
                score, reason = LLMJudgeMetric._parse_score(output["text"])
                if not params["min_score"] <= score <= params["max_score"]:
                    raise MetricError("Qoder 裁判分数超出配置范围，未采纳该评分")
                cache[key] = {"score": score, "reason": reason, "acp_session_id": output["acp_session_id"]}
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        per_sample = {}
        for sample_id, key in keys.items():
            result = cache[key]
            per_sample[sample_id] = {self.type: result["score"]}
            details[sample_id] = result
        return MetricOutput(
            {self.type: sum(row[self.type] for row in per_sample.values()) / len(per_sample)},
            per_sample, {"count": len(per_sample), "total": len(samples), "sample_details": details, "rubric": params["rubric"]},
        )


def _json_equal(actual: Any, expected: Any) -> bool:
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(actual, dict) and isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(_json_equal(actual[key], value) for key, value in expected.items())
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(_json_equal(a, e) for a, e in zip(actual, expected))
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return actual == expected
    return type(actual) is type(expected) and actual == expected


def _json_subset(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(key in actual and _json_subset(actual[key], value) for key, value in expected.items())
    return _json_equal(actual, expected)


def _pointer_value(document: Any, path: str) -> tuple[bool, Any]:
    value = document
    for token in path.split("/")[1:] if path else []:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", token) and int(token) < len(value):
            value = value[int(token)]
        else:
            return False, None
    return True, value


class AgentSuccessMetric:
    type = "agent_success"
    task_type = "agent"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        return {}

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        per_sample = {}
        details = {}
        for sample in samples:
            prediction = sample.prediction if isinstance(sample.prediction, dict) else {}
            checks = []
            for check in sample.label["checks"]:
                exists, value = _pointer_value(prediction.get("final_state"), check["path"])
                passed = not sample.error and "final_state" in prediction and exists and (check["op"] == "exists" or _json_equal(value, check["value"]))
                checks.append({**check, "actual": value, "exists": exists, "passed": bool(passed)})
            success = not sample.error and prediction.get("status") == "completed" and all(check["passed"] for check in checks)
            per_sample[sample.sample_id] = {"agent_success": float(bool(success))}
            details[sample.sample_id] = {"checks": checks, "status": prediction.get("status"), "error": sample.error, "verification": "仅校验上传的最终状态快照"}
        return MetricOutput({"agent_success": sum(row["agent_success"] for row in per_sample.values()) / len(samples)}, per_sample, {"count": len(samples), "sample_details": details})


def _matched_calls(expected: list[dict[str, Any]], actual: list[dict[str, Any]], arguments: bool) -> dict[int, int]:
    assigned = {}

    def match(index: int, visited: set[int]) -> bool:
        for other, call in enumerate(actual):
            if other in visited or call["status"] != "completed" or call["name"] != expected[index]["name"]:
                continue
            if arguments and not _json_subset(call["arguments"], expected[index]["arguments"]):
                continue
            visited.add(other)
            if other not in assigned or match(assigned[other], visited):
                assigned[other] = index
                return True
        return False

    for index in range(len(expected)):
        match(index, set())
    return assigned


class AgentToolsMetric:
    type = "agent_tools"
    task_type = "agent"

    @staticmethod
    def normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        return {}

    async def compute(self, samples: list[Sample], params: dict[str, Any], ctx: MetricContext) -> MetricOutput:
        per_sample = {}
        details = {}
        for sample in samples:
            if "expected_tool_calls" not in sample.label:
                details[sample.sample_id] = {"error": "未提供 expected_tool_calls，工具评测不可用"}
                continue
            expected = sample.label["expected_tool_calls"]
            prediction = sample.prediction if isinstance(sample.prediction, dict) else {}
            actual = prediction.get("tool_calls") or []
            if sample.error:
                actual = []
            matched = _matched_calls(expected, actual, False)
            argument_matches = _matched_calls(expected, actual, True)
            failed = sum(call["status"] != "completed" for call in actual)
            scores = {
                "tool_call_precision": len(matched) / len(actual) if actual else float(not expected),
                "tool_call_recall": len(matched) / len(expected) if expected else 1.0,
                "tool_argument_accuracy": len(argument_matches) / len(expected) if expected else float(not actual),
                "tool_error_rate": failed / len(actual) if actual else 0.0,
            }
            if sample.error:
                scores = {name: 0.0 for name in scores if name != "tool_error_rate"}
            per_sample[sample.sample_id] = scores
            details[sample.sample_id] = {"expected": expected, "actual": actual, "argument_matches": [{"expected_index": index, "actual_index": other} for other, index in argument_matches.items()], "error": sample.error}
        if not per_sample:
            raise MetricError("未提供 expected_tool_calls，无法进行工具调用评测")
        names = ("tool_call_precision", "tool_call_recall", "tool_argument_accuracy", "tool_error_rate")
        metrics = {}
        for name in names:
            values = [scores[name] for scores in per_sample.values() if name in scores]
            metrics[name] = sum(values) / len(values) if values else None
        return MetricOutput(metrics, per_sample, {"count": len(per_sample), "total": len(samples), "sample_details": details})


REGISTRY: dict[str, Any] = {
    "classification": ClassificationMetric(),
    "ranking": RankingMetric(),
    "generation": GenerationMetric(),
    "llm_judge": LLMJudgeMetric(),
    "regression": RegressionMetric(),
    "rag_retrieval": RagRetrievalMetric(),
    "rag_correctness": RagJudgeMetric("correctness"),
    "rag_faithfulness": RagJudgeMetric("faithfulness"),
    "agent_success": AgentSuccessMetric(),
    "agent_tools": AgentToolsMetric(),
}


def normalize_metric_specs(task_type: str, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if task_type not in TASK_TYPES:
        raise MetricError(f"未知任务类型: {task_type}")
    if task_type == "structured":
        if specs:
            raise MetricError("结构化任务没有参考指标插件，请使用组合评估的 Agent 规则 / 人工评分维度")
        return []
    if not specs:
        raise MetricError("至少需要选择一个指标")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in specs:
        if not isinstance(raw, dict) or not raw.get("type"):
            raise MetricError("指标配置格式无效，应为 {type, params}")
        metric_type = str(raw["type"])
        plugin = REGISTRY.get(metric_type)
        if plugin is None:
            raise MetricError(f"未知指标类型: {metric_type}")
        if plugin.task_type != task_type:
            raise MetricError(f"指标 {metric_type} 不适用于任务类型 {task_type}")
        if metric_type in seen:
            raise MetricError(f"指标 {metric_type} 重复配置")
        seen.add(metric_type)
        params = raw.get("params") or {}
        if not isinstance(params, dict):
            raise MetricError(f"指标 {metric_type} 的 params 必须是对象")
        normalized.append(
            {"type": metric_type, "params": plugin.normalize_params(params)}
        )
    return normalized


def default_metric_specs(task_type: str) -> list[dict[str, Any]]:
    if task_type == "structured":
        return []
    if task_type == "classification":
        return [{"type": "classification", "params": {"average": "macro"}}]
    if task_type == "ranking":
        return [{"type": "ranking", "params": {"k_values": [5, 10]}}]
    if task_type == "generation":
        return [{"type": "generation", "params": {"normalize": True, "token_mode": "whitespace"}}]
    if task_type == "rag":
        return [{"type": "rag_retrieval", "params": {"k_values": [5, 10]}}, {"type": "rag_correctness", "params": {}}, {"type": "rag_faithfulness", "params": {}}]
    if task_type == "agent":
        return [{"type": "agent_success", "params": {}}, {"type": "agent_tools", "params": {}}]
    return [{"type": "regression", "params": {}}]


async def compute_metric_specs(
    samples: list[Sample],
    specs: list[dict[str, Any]],
    ctx: MetricContext,
) -> tuple[dict[str, float | None], dict[str, dict[str, float]], list[dict[str, Any]]]:
    flat_metrics: dict[str, float | None] = {}
    merged_per_sample: dict[str, dict[str, float]] = {}
    results: list[dict[str, Any]] = []
    for spec in specs:
        metric_type = spec["type"]
        plugin = REGISTRY[metric_type]
        params = spec["params"]
        try:
            output: MetricOutput = await plugin.compute(samples, params, ctx)
            results.append(
                {
                    "type": metric_type,
                    "task_type": plugin.task_type,
                    "params": params,
                    "metrics": output.metrics,
                    "details": output.details,
                    "error": None,
                }
            )
            flat_metrics.update(output.metrics)
            for sample_id, scores in output.per_sample.items():
                merged_per_sample.setdefault(sample_id, {}).update(scores)
        except Exception as exc:  # metric failures are isolated per spec
            message = str(exc) or exc.__class__.__name__
            results.append(
                {
                    "type": metric_type,
                    "task_type": plugin.task_type,
                    "params": params,
                    "metrics": {},
                    "details": {},
                    "error": message,
                }
            )
    return flat_metrics, merged_per_sample, results


LOWER_BETTER = {"mae", "rmse", "squared_error", "tool_error_rate"}


def metric_label(name: str) -> str:
    labels = {
        "accuracy": "准确率",
        "precision": "精确率",
        "recall": "召回率",
        "f1": "F1",
        "macro_f1": "Macro F1",
        "weighted_f1": "Weighted F1",
        "micro_f1": "Micro F1",
        "exact_match": "Exact Match",
        "token_f1": "Token F1",
        "llm_judge": "LLM Judge",
        "llm_judge_pass_rate": "Judge 通过率",
        "mae": "MAE",
        "rmse": "RMSE",
        "r2": "R²",
        "mrr": "MRR",
        "rag_retrieval": "检索召回",
        "agent_tools": "工具调用评测",
        "rag_correctness": "RAG 回答正确性",
        "rag_faithfulness": "RAG 忠实度",
        "agent_success": "Agent 任务成功率",
        "tool_call_precision": "工具调用精确率",
        "tool_call_recall": "工具调用召回率",
        "tool_argument_accuracy": "工具参数匹配率",
        "tool_error_rate": "工具错误率",
    }
    if name.startswith("rag_recall@"):
        return "检索 Recall@" + name.split("@", 1)[1]
    if name in labels:
        return labels[name]
    match = re.match(r"^(ndcg|recall|hitrate)@(\d+)$", name)
    if match:
        return f"{match.group(1).upper()}@{match.group(2)}"
    return name
