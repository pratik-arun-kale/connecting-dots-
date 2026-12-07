"""
tests/evals/test_golden_set.py
───────────────────────────────
The labelled questions of the evaluation (evals/datasets/golden.jsonl, loaded by evals/golden.py) stay
valid: every question names notes that exist in its own project, and the mix
keeps enough unanswerable questions to measure refusals. No database or
models needed.
"""

from __future__ import annotations

import json

import pytest

from app.core.rag.chunker import chunk_context
from evals import corpus, golden


def test_every_label_is_valid() -> None:
    problems = golden.problems(golden.load())
    assert not problems, "\n".join(problems)


def test_the_set_is_big_and_mixed_enough() -> None:
    questions = golden.load()
    assert len(questions) >= 60
    kinds = {q.kind for q in questions}
    assert kinds == set(golden.KINDS)
    unanswerable = sum(q.kind == "unanswerable" for q in questions) / len(questions)
    assert unanswerable >= 0.10, "refusals can't be measured with fewer unanswerable questions"
    for project in corpus.PROJECTS:
        assert any(q.project == project for q in questions), f"no questions for {project}"


def test_the_checks_catch_bad_labels(tmp_path) -> None:
    rows = [
        {"id": "rag-1", "project": "rag", "kind": "factual", "question": "What is RRF?",
         "relevant_notes": ["db-vacuum"], "reference_answer": "x", "reviewed": False},
        {"id": "rag-1", "project": "rag", "kind": "unanswerable", "question": "Hm?",
         "relevant_notes": ["seed-rag-1"], "reference_answer": "x", "reviewed": False},
        {"id": "rust-9", "project": "rust", "kind": "multi_note", "question": "Why?",
         "relevant_notes": ["no-such-note"], "reference_answer": "", "reviewed": False},
    ]
    path = tmp_path / "bad.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")

    problems = "\n".join(golden.problems(golden.load(path)))

    assert "rag-1: note 'db-vacuum' belongs to another project" in problems
    assert "rag-1: duplicate id" in problems
    assert "rag-1: relevant_notes must be empty exactly when kind is unanswerable" in problems
    assert "rust-9: unknown note 'no-such-note'" in problems
    assert "rust-9: multi_note needs at least two relevant notes" in problems
    assert "rust-9: empty reference_answer" in problems


def test_a_malformed_line_names_its_line_number(tmp_path) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text('{"id": "rag-1"}\n{not json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="bad.jsonl:1: fields"):
        golden.load(path)


def test_corpus_keeps_the_search_baseline_notes_unchanged() -> None:
    """The first 30 notes are search_equivalence's, with the same ids, so its
    recorded baseline still applies to them."""
    from tests.core.rag import search_equivalence

    ours = corpus.corpus()[: len(search_equivalence.corpus())]
    for mine, theirs in zip(ours, search_equivalence.corpus(), strict=True):
        assert {k: v for k, v in mine.items() if k not in ("key", "tags")} == theirs


@pytest.mark.parametrize("key,needle", [
    ("rag-code-chunker", "min_words: int = 40"),
    ("rust-code-pool", "MAX_ATTEMPTS: u32 = 6"),
])
def test_long_code_notes_lose_their_last_facts_to_the_code_cut_off(key, needle) -> None:
    """These notes exist to show what the chunker's 450-word code cut-off
    drops (EVAL_PLAN E4). If the cut-off changes, this fails: update the
    plan's chunking comparison rather than the notes."""
    note = corpus.notes_by_key()[key]
    chunks = chunk_context(note["context_id"], note["session_id"], note["project_id"], note["raw_content"])
    assert any(needle in m["content"] for m in note["raw_content"]["messages"])
    assert not any(needle in c["text"] for c in chunks)
