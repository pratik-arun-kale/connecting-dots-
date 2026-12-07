"""
evals/run_retrieval.py
───────────────────────
Retrieval quality, stage by stage (docs/EVAL_PLAN.md, E1). No OpenAI calls.

Indexes the evaluation corpus (evals/corpus.py), runs every labelled question
(datasets/golden.jsonl) through the pipeline's own functions, and scores each
stage against the labels:

    bm25      BM25 over the project's chunks          (pipeline keeps the top 10)
    vector    pgvector cosine search                  (pipeline keeps the top 10)
    fused     RRF of those two lists                  (top 20)
    reranked  cross-encoder over the fused list       (top 5)
    ask       what Ask AI retrieves: reranked, plus the reworded-query retry
    search    conversation search (POST /search/conversations), top 5

BM25 and vector search are also read 50 deep, to show what a larger
candidate pool would find. Every metric is on notes, not chunks.

Needs a Postgres with pgvector of its own, never the app's database:

    EVAL_DATABASE_URL=postgresql://... python -m evals.run_retrieval
    ... --save-baseline     also write evals/baselines/retrieval.json (+ .md)

Or push to an eval/** branch: .github/workflows/evals.yml runs it in CI.

It creates the two search index tables if missing and replaces only the
evaluation projects' rows. Reports go to evals/reports/ (git-ignored).
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from evals import corpus, golden
from evals import metrics as m

BASELINE = Path(__file__).parent / "baselines" / "retrieval.json"
REPORTS = Path(__file__).parent / "reports"
DEEP = 50
ASK_RERANK_K = 5  # pipeline.run_query calls _retrieve(..., rerank_top_k=5)

STAGE_KS: dict[str, tuple[int, ...]] = {
    "bm25": (1, 3, 5, 10, 20, 50),
    "vector": (1, 3, 5, 10, 20, 50),
    "fused": (1, 3, 5, 10, 20),
    "reranked": (1, 3, 5),
    "ask": (1, 3, 5),
    "search": (1, 3, 5),
}

# The CI gate (tests/evals/test_retrieval_quality.py): each may drop at most
# GATE_TOLERANCE below the saved baseline. Higher is better for all of them.
GATE_METRICS = (
    "ask.recall@5",
    "ask.mrr",
    "ask.context_recall",
    "search.recall@5",
    "refusal.unanswerable_low",
)
GATE_TOLERANCE = 0.02


def _default(fn: Any, name: str) -> int:
    return inspect.signature(fn).parameters[name].default


def _notes_of(chunks: list[dict[str, Any]]) -> list[str]:
    return m.dedupe(c["metadata"]["context_id"] for c in chunks)


# ── Indexing ──────────────────────────────────────────────────────────────────

def prepare_index(create_tables: bool) -> None:
    """Replace the evaluation projects' rows in the search index with the corpus."""
    from sqlalchemy import delete, text

    from app.core.rag import index_db, vocabulary
    from app.models.search_index import ContextChunk, ProjectVocabulary

    engine = index_db.engine()
    if create_tables:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        for model in (ContextChunk, ProjectVocabulary):
            model.__table__.create(engine, checkfirst=True)
    pids = [corpus.project_id(p) for p in corpus.PROJECTS]
    with engine.begin() as conn:
        conn.execute(delete(ContextChunk.__table__).where(ContextChunk.__table__.c.project_id.in_(pids)))
        conn.execute(delete(ProjectVocabulary.__table__).where(ProjectVocabulary.__table__.c.project_id.in_(pids)))
    vocabulary.clear_cache()
    corpus.index_corpus()


# ── One question ──────────────────────────────────────────────────────────────

def trace(q: golden.Question, keys_to_ids: dict[str, str]) -> dict[str, Any]:
    """Ranked note ids at every stage for one question, plus Ask AI's confidence."""
    from app.core.rag import embedder, pipeline, vector_store
    from app.core.settings import settings

    pid = corpus.project_id(q.project)
    chunks = vector_store.get_all_chunks(pid)
    bm25 = pipeline._bm25_retrieve(chunks, q.question, top_k=DEEP)
    vector = vector_store.retrieve(pid, embedder.embed_query(q.question), top_k=DEEP)
    # Exactly what _retrieve does, with the pipeline's own list lengths.
    fused = pipeline._rrf(bm25[: _default(pipeline._bm25_retrieve, "top_k")],
                          vector[: _default(vector_store.retrieve, "top_k")])
    reranked = pipeline._rerank(q.question, fused, top_k=ASK_RERANK_K)
    ask = pipeline._retrieve(pid, q.question, rerank_top_k=ASK_RERANK_K)
    search = pipeline.search_conversations(pid, q.question, top_k=ASK_RERANK_K)

    return {
        "id": q.id,
        "kind": q.kind,
        "relevant": sorted(keys_to_ids[k] for k in q.relevant_notes),
        "stages": {
            "bm25": _notes_of(bm25),
            "vector": _notes_of(vector),
            "fused": _notes_of(fused),
            "reranked": _notes_of(reranked),
            "ask": _notes_of(ask["reranked"]),
            "search": m.dedupe(c["conversation_id"] for c in search["conversations"]),
        },
        # What the LLM is given: the first openai_context_chunks reranked chunks.
        "context": _notes_of(ask["reranked"][: settings.openai_context_chunks]),
        "confidence": ask["confidence"],
        "corrective": ask["corrective_triggered"],
        "top_note_relevant": bool(ask["reranked"])
        and ask["reranked"][0]["metadata"]["context_id"] in set(keys_to_ids[k] for k in q.relevant_notes),
    }


def _where_lost(t: dict[str, Any]) -> str:
    """For an answerable question Ask AI missed: the first stage that dropped every relevant note."""
    rel = set(t["relevant"])
    s = t["stages"]
    if not rel.intersection(s["bm25"]) and not rel.intersection(s["vector"]):
        return f"not in BM25 or vector top {DEEP}"
    if not rel.intersection(s["fused"]):
        return "found deeper, but outside both top-10 lists fed to fusion"
    if not rel.intersection(s["reranked"]):
        return "fused, but the reranker dropped it"
    return "reranked in, but the reworded-query retry replaced it"


# ── All questions ─────────────────────────────────────────────────────────────

def aggregate(traces: list[dict[str, Any]], reviewed: int) -> dict[str, Any]:
    answerable = [t for t in traces if t["relevant"]]
    unanswerable = [t for t in traces if not t["relevant"]]

    def stage_scores(ts: list[dict[str, Any]], stage: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for k in STAGE_KS[stage]:
            out[f"recall@{k}"] = m.mean(m.recall_at_k(t["stages"][stage], set(t["relevant"]), k) for t in ts)
        for k in STAGE_KS[stage]:
            out[f"hit@{k}"] = m.mean(m.hit_at_k(t["stages"][stage], set(t["relevant"]), k) for t in ts)
        out["mrr"] = m.mean(m.reciprocal_rank(t["stages"][stage], set(t["relevant"])) for t in ts)
        out["ndcg@10"] = m.mean(m.ndcg_at_k(t["stages"][stage], set(t["relevant"]), 10) for t in ts)
        return out

    stages = {stage: stage_scores(answerable, stage) for stage in STAGE_KS}
    stages["ask"]["context_recall"] = m.mean(m.recall_at_k(t["context"], set(t["relevant"]), 99) for t in answerable)

    by_kind: dict[str, dict[str, float]] = {}
    for kind in golden.KINDS:
        ts = [t for t in answerable if t["kind"] == kind]
        if ts:
            by_kind[kind] = {
                "questions": len(ts),
                "ask.recall@5": m.mean(m.recall_at_k(t["stages"]["ask"], set(t["relevant"]), 5) for t in ts),
                "ask.mrr": m.mean(m.reciprocal_rank(t["stages"]["ask"], set(t["relevant"])) for t in ts),
                "ask.context_recall": m.mean(m.recall_at_k(t["context"], set(t["relevant"]), 99) for t in ts),
                "search.recall@5": m.mean(m.recall_at_k(t["stages"]["search"], set(t["relevant"]), 5) for t in ts),
            }

    conf_ans = Counter(t["confidence"] for t in answerable)
    conf_un = Counter(t["confidence"] for t in unanswerable)
    high = [t for t in answerable if t["confidence"] == "HIGH"]
    refusal = {
        "answerable_confidence": dict(conf_ans),
        "unanswerable_confidence": dict(conf_un),
        # Share of HIGH answers whose top chunk comes from a right note.
        "high_precision": m.mean(1.0 if t["top_note_relevant"] else 0.0 for t in high),
        # Unanswerable questions graded LOW: Ask AI replies "couldn't find" without calling the LLM.
        "unanswerable_low": conf_un["LOW"] / len(unanswerable) if unanswerable else 0.0,
        # Answerable questions graded LOW: Ask AI refuses although the notes answer them.
        "answerable_low": conf_ans["LOW"] / len(answerable) if answerable else 0.0,
    }

    misses = [
        {"id": t["id"], "kind": t["kind"], "lost": _where_lost(t)}
        for t in answerable
        if not set(t["relevant"]).intersection(t["stages"]["ask"])
    ]
    per_question = {
        t["id"]: {
            "ask_rank": m.first_relevant_rank(t["stages"]["ask"], set(t["relevant"])),
            "confidence": t["confidence"],
        }
        for t in traces
    }
    return {
        "questions": len(traces),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "reviewed": reviewed,
        "stages": stages,
        "by_kind": by_kind,
        "refusal": refusal,
        "misses": misses,
        "per_question": per_question,
    }


def evaluate() -> dict[str, Any]:
    """Run every labelled question against an already indexed corpus."""
    questions = golden.load()
    bad = golden.problems(questions)
    if bad:
        raise ValueError("golden.jsonl has invalid labels:\n" + "\n".join(bad))
    keys_to_ids = {key: note["context_id"] for key, note in corpus.notes_by_key().items()}
    traces = [trace(q, keys_to_ids) for q in questions]
    return aggregate(traces, reviewed=sum(q.reviewed for q in questions))


def gate_values(report: dict[str, Any]) -> dict[str, float]:
    return {
        "ask.recall@5": report["stages"]["ask"]["recall@5"],
        "ask.mrr": report["stages"]["ask"]["mrr"],
        "ask.context_recall": report["stages"]["ask"]["context_recall"],
        "search.recall@5": report["stages"]["search"]["recall@5"],
        "refusal.unanswerable_low": report["refusal"]["unanswerable_low"],
    }


def compare_to_baseline(report: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Gate metrics that dropped more than GATE_TOLERANCE, with the questions that got worse."""
    now, then = gate_values(report), baseline["gate"]
    problems = [
        f"{name}: {now[name]:.3f} < baseline {then[name]:.3f} - {GATE_TOLERANCE}"
        for name in GATE_METRICS
        if now[name] < then[name] - GATE_TOLERANCE
    ]
    if problems:
        for qid, was in baseline.get("per_question", {}).items():
            cur = report["per_question"].get(qid)
            if cur and was["ask_rank"] is not None and (cur["ask_rank"] is None or cur["ask_rank"] > was["ask_rank"]):
                problems.append(f"  {qid}: Ask AI rank {was['ask_rank']} -> {cur['ask_rank']}")
    return problems


def baseline_of(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "gate": gate_values(report),
        "tolerance": GATE_TOLERANCE,
        "questions": report["questions"],
        "reviewed": report["reviewed"],
        "stages": report["stages"],
        "refusal": report["refusal"],
        "per_question": report["per_question"],
    }


# ── Report ────────────────────────────────────────────────────────────────────

def render_markdown(report: dict[str, Any]) -> str:
    def pct(x: float) -> str:
        return f"{x * 100:.1f}"

    lines = [
        "# Retrieval evaluation",
        "",
        f"{report['questions']} questions ({report['answerable']} answerable, {report['unanswerable']} unanswerable), "
        f"{report['reviewed']} reviewed by a person. Scores in %, on notes, answerable questions only.",
        "",
    ]
    all_ks = (1, 3, 5, 10, 20, 50)
    header = "| Stage | " + " | ".join(f"R@{k}" for k in all_ks) + " | MRR | nDCG@10 |"
    lines += [header, "|---" * (len(all_ks) + 3) + "|"]
    for stage, scores in report["stages"].items():
        cells = [pct(scores[f"recall@{k}"]) if f"recall@{k}" in scores else "" for k in all_ks]
        lines.append(f"| {stage} | " + " | ".join(cells) + f" | {pct(scores['mrr'])} | {pct(scores['ndcg@10'])} |")
    lines += [
        "",
        f"**Context recall** (right notes among the chunks sent to the LLM): "
        f"{pct(report['stages']['ask']['context_recall'])}",
        "",
        "## By kind",
        "",
        "| Kind | Questions | Ask R@5 | Ask MRR | Context recall | Search R@5 |",
        "|---|---|---|---|---|---|",
    ]
    for kind, s in report["by_kind"].items():
        lines.append(f"| {kind} | {s['questions']} | {pct(s['ask.recall@5'])} | {pct(s['ask.mrr'])} | "
                     f"{pct(s['ask.context_recall'])} | {pct(s['search.recall@5'])} |")
    r = report["refusal"]
    lines += [
        "",
        "## Confidence",
        "",
        f"- Answerable questions: {r['answerable_confidence']}; graded LOW (wrongly refused): "
        f"{pct(r['answerable_low'])}",
        f"- Unanswerable questions: {r['unanswerable_confidence']}; graded LOW (correctly refused): "
        f"{pct(r['unanswerable_low'])}",
        f"- HIGH answers whose top chunk is from a right note: {pct(r['high_precision'])}",
        "",
        f"## Answerable questions Ask AI missed ({len(report['misses'])})",
        "",
    ]
    lines += [f"- `{x['id']}` ({x['kind']}): {x['lost']}" for x in report["misses"]] or ["None."]
    return "\n".join(lines) + "\n"


def _use_eval_database() -> None:
    url = os.environ.get("EVAL_DATABASE_URL")
    if not url:
        sys.exit("Set EVAL_DATABASE_URL to a throwaway Postgres with pgvector (never the app's database).")
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    from app.core.rag import index_db

    sa_url = make_url(url).set(drivername="postgresql+psycopg2")
    index_db.use_engine(create_engine(sa_url, pool_size=2, max_overflow=2, pool_pre_ping=True))


def main() -> int:
    parser = argparse.ArgumentParser(description="Retrieval quality, stage by stage (no OpenAI calls).")
    parser.add_argument("--save-baseline", action="store_true", help=f"also write {BASELINE.name}")
    args = parser.parse_args()

    os.environ.setdefault("LOG_LEVEL", "WARNING")
    import app.db  # noqa: F401  (models first, or app.services hits a circular import)

    _use_eval_database()
    prepare_index(create_tables=True)
    report = evaluate()

    REPORTS.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    (REPORTS / f"retrieval-{stamp}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    markdown = render_markdown(report)
    (REPORTS / f"retrieval-{stamp}.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"reports: {REPORTS / f'retrieval-{stamp}'}.{{json,md}}")

    if BASELINE.exists():
        problems = compare_to_baseline(report, json.loads(BASELINE.read_text(encoding="utf-8")))
        print("\n".join(["Below baseline:", *problems]) if problems else "Within the baseline's tolerance.")
    if args.save_baseline:
        BASELINE.parent.mkdir(exist_ok=True)
        BASELINE.write_text(json.dumps(baseline_of(report), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        BASELINE.with_suffix(".md").write_text(markdown, encoding="utf-8")  # the same numbers, for reviewers
        print(f"baseline written: {BASELINE} (+ {BASELINE.with_suffix('.md').name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
