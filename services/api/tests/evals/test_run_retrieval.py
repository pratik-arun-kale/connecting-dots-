"""The retrieval report's bookkeeping (evals/run_retrieval.py), on made-up traces: no models or database."""

from __future__ import annotations

from evals import run_retrieval

STAGES = tuple(run_retrieval.STAGE_KS)


def _trace(qid: str, kind: str, relevant: list[str], ranked: list[str], confidence: str = "HIGH",
           **overrides: list[str]) -> dict:
    stages = {s: list(ranked) for s in STAGES}
    stages.update(overrides)
    return {
        "id": qid, "kind": kind, "relevant": relevant, "stages": stages,
        "context": stages["ask"][:3], "confidence": confidence, "corrective": False,
        "top_note_relevant": bool(stages["ask"]) and stages["ask"][0] in relevant,
    }


TRACES = [
    _trace("q1", "factual", ["a"], ["a", "b", "c"]),
    _trace("q2", "factual", ["c"], ["a", "b", "c"], confidence="MEDIUM"),
    _trace("q3", "typo", ["z"], ["x"], confidence="LOW", bm25=["x"], vector=["x"]),
    _trace("q4", "unanswerable", [], ["a"], confidence="LOW"),
    _trace("q5", "unanswerable", [], ["a"], confidence="HIGH"),
]


def test_aggregate_scores_answerable_questions_and_counts_refusals() -> None:
    report = run_retrieval.aggregate(TRACES, reviewed=2)

    assert (report["answerable"], report["unanswerable"], report["reviewed"]) == (3, 2, 2)
    ask = report["stages"]["ask"]
    assert ask["recall@1"] == 1 / 3          # only q1 at rank 1
    assert ask["recall@3"] == 2 / 3          # q1 and q2
    assert ask["mrr"] == (1 + 1 / 3 + 0) / 3
    assert report["refusal"]["unanswerable_low"] == 0.5
    assert report["refusal"]["answerable_low"] == 1 / 3
    assert report["refusal"]["high_precision"] == 1.0  # q1 is the only answerable HIGH, and it's right
    assert report["by_kind"]["typo"]["ask.recall@5"] == 0.0
    assert report["misses"] == [{"id": "q3", "kind": "typo", "lost": "not in BM25 or vector top 50"}]


def test_where_lost_names_the_first_stage_that_dropped_the_note() -> None:
    lost = run_retrieval._where_lost
    assert lost(_trace("q", "factual", ["a"], [], bm25=["a"], vector=[])) == \
        "found deeper, but outside both top-10 lists fed to fusion"
    assert lost(_trace("q", "factual", ["a"], [], bm25=["a"], vector=["a"], fused=["a"])) == \
        "fused, but the reranker dropped it"
    assert lost(_trace("q", "factual", ["a"], [], bm25=["a"], vector=["a"], fused=["a"], reranked=["a"])) == \
        "reranked in, but the reworded-query retry replaced it"


def test_gate_fails_only_beyond_the_tolerance_and_names_the_questions() -> None:
    before = run_retrieval.aggregate(TRACES, reviewed=0)
    baseline = run_retrieval.baseline_of(before)
    assert run_retrieval.compare_to_baseline(before, baseline) == []

    worse = [*TRACES]
    worse[0] = _trace("q1", "factual", ["a"], ["b", "c", "a"])  # rank 1 -> 3
    worse[1] = _trace("q2", "factual", ["c"], ["x"], confidence="MEDIUM")  # rank 3 -> gone
    problems = run_retrieval.compare_to_baseline(run_retrieval.aggregate(worse, reviewed=0), baseline)

    assert any(p.startswith("ask.mrr:") for p in problems)
    assert any(p.startswith("ask.recall@5:") for p in problems)
    assert "  q1: Ask AI rank 1 -> 3" in problems
    assert "  q2: Ask AI rank 3 -> None" in problems


def test_markdown_report_has_every_stage_and_the_misses() -> None:
    text = run_retrieval.render_markdown(run_retrieval.aggregate(TRACES, reviewed=0))
    for stage in STAGES:
        assert f"| {stage} |" in text
    assert "`q3` (typo): not in BM25 or vector top 50" in text
