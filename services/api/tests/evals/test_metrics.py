"""Ranking metrics of the evaluation (evals/metrics.py), on hand-worked examples."""

from __future__ import annotations

import math

import pytest

from evals import metrics

RANKED = ["a", "b", "c", "d", "e"]


def test_dedupe_keeps_first_seen_order() -> None:
    assert metrics.dedupe(["x", "y", "x", "z", "y"]) == ["x", "y", "z"]


def test_recall_counts_the_share_of_relevant_ids_found() -> None:
    assert metrics.recall_at_k(RANKED, {"b", "e"}, 1) == 0.0
    assert metrics.recall_at_k(RANKED, {"b", "e"}, 2) == 0.5
    assert metrics.recall_at_k(RANKED, {"b", "e"}, 5) == 1.0
    assert metrics.recall_at_k(RANKED, {"b", "zz"}, 10) == 0.5  # k past the list end


def test_hit_only_asks_whether_any_relevant_id_is_found() -> None:
    assert metrics.hit_at_k(RANKED, {"b", "e"}, 2) == 1.0
    assert metrics.hit_at_k(RANKED, {"e"}, 4) == 0.0


def test_reciprocal_rank_uses_the_first_relevant_id() -> None:
    assert metrics.reciprocal_rank(RANKED, {"a"}) == 1.0
    assert metrics.reciprocal_rank(RANKED, {"d", "b"}) == 0.5
    assert metrics.reciprocal_rank(RANKED, {"d"}) == 0.25
    assert metrics.reciprocal_rank(RANKED, {"zz"}) == 0.0
    assert metrics.first_relevant_rank(RANKED, {"zz"}) is None


def test_ndcg_is_one_for_a_perfect_ordering_and_discounts_later_hits() -> None:
    assert metrics.ndcg_at_k(RANKED, {"a", "b"}, 5) == 1.0
    # one relevant id at rank 2: (1 / log2 3) / (1 / log2 2)
    assert metrics.ndcg_at_k(RANKED, {"b"}, 5) == pytest.approx(1 / math.log2(3))
    assert metrics.ndcg_at_k(RANKED, {"e"}, 3) == 0.0


def test_metrics_refuse_an_empty_relevant_set() -> None:
    with pytest.raises(ValueError):
        metrics.recall_at_k(RANKED, set(), 5)
    with pytest.raises(ValueError):
        metrics.ndcg_at_k(RANKED, set(), 5)


def test_mean_of_nothing_is_zero() -> None:
    assert metrics.mean([]) == 0.0
    assert metrics.mean([1.0, 0.0, 0.5]) == 0.5
