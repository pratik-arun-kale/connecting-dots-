"""
tests/evals/test_retrieval_quality.py
──────────────────────────────────────
Search and Ask AI retrieval don't get worse (docs/EVAL_PLAN.md, E1.3).

Runs the labelled questions of evals/datasets/golden.jsonl through the real
models and compares the gate metrics (Ask AI recall@5, MRR, context recall,
search recall@5, unanswerable questions graded LOW) with the saved baseline,
evals/baselines/retrieval.json. Each may drop at most 2 points.

A change that improves retrieval updates the baseline in the same pull
request:

    EVAL_DATABASE_URL=... python -m evals.run_retrieval --save-baseline

Needs pgvector, like every search index test; takes a couple of minutes.
"""

from __future__ import annotations

import json

import pytest

from evals import run_retrieval

pytestmark = pytest.mark.usefixtures("pgvector_db")


def test_retrieval_is_not_worse_than_the_baseline() -> None:
    if not run_retrieval.BASELINE.exists():
        pytest.skip("no baseline yet: run python -m evals.run_retrieval --save-baseline")
    baseline = json.loads(run_retrieval.BASELINE.read_text(encoding="utf-8"))

    run_retrieval.prepare_index(create_tables=False)  # the fixture made the tables
    report = run_retrieval.evaluate()

    problems = run_retrieval.compare_to_baseline(report, baseline)
    assert not problems, "Retrieval got worse:\n" + "\n".join(problems)
