from __future__ import annotations

import asyncio
import math
from pathlib import Path

import pytest

from app.eval.metrics import (
    MetricContext,
    MetricError,
    Sample,
    compute_metric_specs,
    normalize_metric_specs,
)


def ctx(tmp_path: Path) -> MetricContext:
    return MetricContext(work_dir=tmp_path)


async def test_classification_metrics(tmp_path):
    specs = normalize_metric_specs("classification", [{"type": "classification", "params": {"average": "macro"}}])
    samples = [
        Sample("s1", "a", "a"),
        Sample("s2", "b", "a"),
        Sample("s3", "a", "a"),
        Sample("s4", "b", "b"),
    ]
    metrics, per_sample, results = await compute_metric_specs(samples, specs, ctx(tmp_path))
    assert metrics["accuracy"] == pytest.approx(0.75)
    assert metrics["precision"] == pytest.approx((2 / 3 + 1) / 2)
    assert metrics["recall"] == pytest.approx(0.75)
    assert metrics["f1"] == pytest.approx((0.8 + 2 / 3) / 2)
    assert metrics["macro_f1"] == pytest.approx((0.8 + 2 / 3) / 2)
    assert metrics["weighted_f1"] == pytest.approx((2 * 0.8 + 2 * (2 / 3)) / 4)
    assert per_sample["s1"]["accuracy"] == 1.0
    assert per_sample["s2"]["accuracy"] == 0.0
    details = results[0]["details"]
    assert details["per_class"]["a"]["precision"] == pytest.approx(2 / 3)
    assert details["per_class"]["a"]["recall"] == pytest.approx(1.0)
    assert details["per_class"]["a"]["f1"] == pytest.approx(0.8)
    assert details["per_class"]["b"]["precision"] == pytest.approx(1.0)
    assert details["per_class"]["b"]["recall"] == pytest.approx(0.5)
    assert details["per_class"]["b"]["f1"] == pytest.approx(2 / 3)
    assert details["confusion_matrix"] == {"labels": ["a", "b"], "matrix": [[2, 0], [1, 1]]}


async def test_classification_binary_positive_label(tmp_path):
    specs = normalize_metric_specs(
        "classification",
        [{"type": "classification", "params": {"average": "binary", "positive_label": "b"}}],
    )
    samples = [
        Sample("s1", "a", "a"),
        Sample("s2", "b", "a"),
        Sample("s3", "a", "a"),
        Sample("s4", "b", "b"),
    ]
    metrics, _, _ = await compute_metric_specs(samples, specs, ctx(tmp_path))
    assert metrics["accuracy"] == pytest.approx(0.75)
    assert metrics["precision"] == pytest.approx(1.0)
    assert metrics["recall"] == pytest.approx(0.5)
    assert metrics["f1"] == pytest.approx(2 / 3)


async def test_ranking_metrics(tmp_path):
    specs = normalize_metric_specs("ranking", [{"type": "ranking", "params": {"k_values": [1, 2, 3]}}])
    samples = [
        Sample("q1", ["a", "b"], ["x", "a", "b"]),
        Sample("q2", {"a": 1.0}, "[\"a\",\"c\"]"),
    ]
    metrics, per_sample, results = await compute_metric_specs(samples, specs, ctx(tmp_path))
    # q1: first relevant at rank 2; DCG@2 = 1/log2(3); IDCG@2 = 1 + 1/log2(3)
    ndcg2 = (1 / math.log2(3)) / (1 + 1 / math.log2(3))
    ndcg3_q1 = (1 / math.log2(3) + 1 / math.log2(4)) / (1 + 1 / math.log2(3))
    assert metrics["ndcg@1"] == pytest.approx(0.5)  # (0 + 1) / 2
    assert metrics["ndcg@2"] == pytest.approx((ndcg2 + 1.0) / 2)
    assert metrics["ndcg@3"] == pytest.approx((ndcg3_q1 + 1.0) / 2)
    assert metrics["recall@1"] == pytest.approx(0.5)  # (0 + 1) / 2
    assert metrics["recall@2"] == pytest.approx(0.75)  # (0.5 + 1) / 2
    assert metrics["hitrate@2"] == pytest.approx(1.0)
    assert metrics["mrr"] == pytest.approx((0.5 + 1.0) / 2)
    assert set(per_sample["q1"].keys()) >= {"ndcg@2", "mrr", "recall@2", "hitrate@2"}
    assert results[0]["details"]["count"] == 2


async def test_ranking_string_and_duplicates(tmp_path):
    specs = normalize_metric_specs("ranking", [{"type": "ranking", "params": {"k_values": [2]}}])
    samples = [Sample("q1", "a", "b, a, a")]
    metrics, _, _ = await compute_metric_specs(samples, specs, ctx(tmp_path))
    assert metrics["mrr"] == pytest.approx(0.5)
    assert metrics["recall@2"] == pytest.approx(1.0)
    assert metrics["hitrate@2"] == pytest.approx(1.0)


async def test_generation_metrics(tmp_path):
    specs = normalize_metric_specs(
        "generation", [{"type": "generation", "params": {"normalize": True, "token_mode": "whitespace"}}]
    )
    samples = [
        Sample("g1", "The cat sat!", "the, cat SAT"),
        Sample("g2", ["a b", "x y"], "a b"),
        Sample("g3", "a b c d", "a b x"),
    ]
    metrics, per_sample, _ = await compute_metric_specs(samples, specs, ctx(tmp_path))
    assert metrics["exact_match"] == pytest.approx(2 / 3)
    # g3 token F1: p=2/3, r=2/4 -> 4/7
    assert per_sample["g3"]["token_f1"] == pytest.approx(4 / 7)
    assert metrics["token_f1"] == pytest.approx((1 + 1 + 4 / 7) / 3)


async def test_generation_char_mode(tmp_path):
    specs = normalize_metric_specs(
        "generation", [{"type": "generation", "params": {"normalize": False, "token_mode": "char"}}]
    )
    samples = [Sample("g1", "你好世界", "你好呀世界")]
    metrics, _, _ = await compute_metric_specs(samples, specs, ctx(tmp_path))
    assert metrics["exact_match"] == 0.0
    assert metrics["token_f1"] == pytest.approx(8 / 9)


async def test_regression_metrics(tmp_path):
    specs = normalize_metric_specs("regression", [{"type": "regression", "params": {}}])
    samples = [Sample("r1", 1, 1), Sample("r2", "2", "2.0"), Sample("r3", 3, 4)]
    metrics, per_sample, _ = await compute_metric_specs(samples, specs, ctx(tmp_path))
    assert metrics["mae"] == pytest.approx(1 / 3)
    assert metrics["rmse"] == pytest.approx(math.sqrt(1 / 3))
    assert metrics["r2"] == pytest.approx(0.5)
    assert per_sample["r3"]["mae"] == pytest.approx(1.0)


async def test_llm_judge_without_qoder_is_isolated(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from app.acp.judge import JudgeError

    monkeypatch.setattr("app.acp.judge.QoderJudge.from_database", Mock(side_effect=JudgeError("未配置 Qoder Agent")))
    specs = normalize_metric_specs("generation", [{"type": "generation", "params": {}}, {"type": "llm_judge", "params": {}}])
    metrics, _, results = await compute_metric_specs([Sample("g1", "ref", "pred")], specs, ctx(tmp_path))
    assert "exact_match" in metrics and "token_f1" in metrics
    assert "llm_judge" not in metrics
    judged = next(result for result in results if result["type"] == "llm_judge")
    assert judged["error"] == "未配置 Qoder Agent"


def test_metric_spec_validation():
    with pytest.raises(MetricError):
        normalize_metric_specs("classification", [{"type": "ranking"}])
    with pytest.raises(MetricError):
        normalize_metric_specs("classification", [])
    with pytest.raises(MetricError):
        normalize_metric_specs("ranking", [{"type": "ranking", "params": {"k_values": [0]}}])
    with pytest.raises(MetricError):
        normalize_metric_specs("generation", [{"type": "generation", "params": {"token_mode": "bogus"}}])


async def test_rag_retrieval_known_values_and_missing_predictions(tmp_path):
    specs = normalize_metric_specs("rag", [{"type": "rag_retrieval", "params": {"k_values": [1, 2]}}])
    samples = [
        Sample("r1", {"relevant_ids": ["a", "b", "a"]}, {"retrieved_contexts": [{"id": "a"}, {"id": "a"}, {"id": "x"}]}),
        Sample("r2", {"relevant_ids": ["b"]}, None, error="缺失预测结果"),
        Sample("r3", {"references": ["ref"]}, {"answer": "answer"}),
    ]
    metrics, scores, results = await compute_metric_specs(samples, specs, ctx(tmp_path))
    assert metrics == {"rag_recall@1": 0.25, "rag_recall@2": 0.25}
    assert scores["r2"]["rag_recall@1"] == 0
    assert "r3" not in scores
    assert results[0]["details"]["count"] == 2
    assert results[0]["details"]["sample_details"]["r3"]["error"]


@pytest.mark.parametrize("state,check,passed", [
    ({"a/b": {"~key": [False]}}, {"path": "/a~1b/~0key/0", "op": "eq", "value": False}, True),
    ({"ok": True}, {"path": "/ok", "op": "eq", "value": 1}, False),
    ({"items": [2]}, {"path": "/items/0", "op": "eq", "value": 2.0}, True),
    ({"nullable": None}, {"path": "/nullable", "op": "exists"}, True),
    ({}, {"path": "/missing", "op": "exists"}, False),
    ([], {"path": "/-1", "op": "exists"}, False),
    ({"ok": True}, {"path": "", "op": "eq", "value": {"ok": True}}, True),
])
async def test_agent_success_safe_json_pointer_checks(tmp_path, state, check, passed):
    specs = normalize_metric_specs("agent", [{"type": "agent_success"}])
    sample = Sample("a", {"checks": [check]}, {"status": "completed", "final_state": state, "tool_calls": []})
    metrics, _, results = await compute_metric_specs([sample], specs, ctx(tmp_path))
    assert metrics["agent_success"] == float(passed)
    assert results[0]["details"]["sample_details"]["a"]["checks"][0]["passed"] is passed


async def test_agent_success_counts_failed_timeout_missing_and_invalid(tmp_path):
    label = {"checks": [{"path": "/ok", "op": "eq", "value": True}]}
    samples = [Sample(status, label, {"status": status, "final_state": {"ok": True}, "tool_calls": []}) for status in ("completed", "failed", "timeout")]
    samples += [Sample("missing", label, None, error="missing"), Sample("invalid", label, "claimed success", error="invalid")]
    metrics, scores, result = await compute_metric_specs(samples, normalize_metric_specs("agent", [{"type": "agent_success"}]), ctx(tmp_path))
    assert metrics["agent_success"] == 0.2
    assert len(scores) == result[0]["details"]["count"] == 5
    assert scores["timeout"]["agent_success"] == 0


async def test_agent_tools_maximum_one_to_one_subset_matching(tmp_path):
    label = {"expected_tool_calls": [{"name": "search", "arguments": {}}, {"name": "search", "arguments": {"q": "specific"}}]}
    calls = [{"name": "search", "arguments": {"q": "specific", "limit": 2}, "status": "completed"}, {"name": "search", "arguments": {"q": "other"}, "status": "completed"}]
    metrics, _, results = await compute_metric_specs([Sample("a", label, {"tool_calls": calls})], normalize_metric_specs("agent", [{"type": "agent_tools"}]), ctx(tmp_path))
    assert metrics == {"tool_call_precision": 1, "tool_call_recall": 1, "tool_argument_accuracy": 1, "tool_error_rate": 0}
    assert len(results[0]["details"]["sample_details"]["a"]["argument_matches"]) == 2


async def test_agent_tools_failed_duplicates_and_typed_arguments(tmp_path):
    label = {"expected_tool_calls": [{"name": "refund", "arguments": {"amount": 1}}]}
    calls = [{"name": "refund", "arguments": {"amount": True}, "status": "completed"}, {"name": "refund", "arguments": {"amount": 1}, "status": "failed"}]
    metrics, _, _ = await compute_metric_specs([Sample("a", label, {"tool_calls": calls})], normalize_metric_specs("agent", [{"type": "agent_tools"}]), ctx(tmp_path))
    assert metrics == {"tool_call_precision": 0.5, "tool_call_recall": 1, "tool_argument_accuracy": 0, "tool_error_rate": 0.5}


async def test_agent_tools_missing_and_explicit_empty_expectations(tmp_path):
    specs = normalize_metric_specs("agent", [{"type": "agent_tools"}])
    metrics, _, _ = await compute_metric_specs([Sample("a", {}, {"tool_calls": []})], specs, ctx(tmp_path))
    assert metrics == {}
    metrics, _, _ = await compute_metric_specs([Sample("a", {"expected_tool_calls": []}, {"tool_calls": []})], specs, ctx(tmp_path))
    assert metrics["tool_call_precision"] == metrics["tool_call_recall"] == metrics["tool_argument_accuracy"] == 1
    metrics, _, _ = await compute_metric_specs([Sample("a", {"expected_tool_calls": []}, None, error="missing")], specs, ctx(tmp_path))
    assert metrics["tool_call_recall"] == 0 and metrics["tool_error_rate"] is None


@pytest.mark.parametrize("label", [
    {"checks": []}, {"checks": [{"path": "/x", "op": "exec", "value": "rm"}]},
    {"checks": [{"path": "x", "op": "exists"}]}, {"checks": [{"path": "/~2", "op": "exists"}]},
    {"checks": [{"path": "/x", "op": "eq"}]},
    {"checks": [{"path": "/x", "op": "exists"}], "expected_tool_calls": "bad"},
])
def test_agent_rejects_invalid_or_executable_rules(label):
    from app.eval.metrics import validate_evaluation_label
    assert validate_evaluation_label("agent", label, {"goal": "goal"})
