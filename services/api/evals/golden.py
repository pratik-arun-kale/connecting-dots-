"""
evals/golden.py
────────────────
Loads and checks the labelled questions (docs/EVAL_PLAN.md, E0).

datasets/golden.jsonl holds one question per line:

    id                unique, "<project>-NNN"
    project           "rag" | "rust" | "db" (evals/corpus.py)
    kind              factual | paraphrase | typo | multi_note | unanswerable
    question          what a user would type
    relevant_notes    keys of the corpus notes that answer it; empty only
                      for "unanswerable", where the right reply is the fixed
                      "couldn't find" message
    reference_answer  a short correct answer, for the correctness judge (E3)
    reviewed          false until a person has checked the question, its
                      notes and its answer

Print the mix and the review status:

    python -m evals.golden
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

GOLDEN = Path(__file__).parent / "datasets" / "golden.jsonl"
KINDS = ("factual", "paraphrase", "typo", "multi_note", "unanswerable")
_FIELDS = {"id", "project", "kind", "question", "relevant_notes", "reference_answer", "reviewed"}


@dataclass(frozen=True)
class Question:
    id: str
    project: str
    kind: str
    question: str
    relevant_notes: tuple[str, ...]
    reference_answer: str
    reviewed: bool


def load(path: Path = GOLDEN) -> list[Question]:
    """Every question in the file; raises ValueError naming the line on a malformed one."""
    out: list[Question] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{number}: not valid JSON ({exc.msg})") from exc
        if set(row) != _FIELDS:
            raise ValueError(f"{path.name}:{number}: fields {sorted(row)} != {sorted(_FIELDS)}")
        out.append(Question(
            id=row["id"], project=row["project"], kind=row["kind"], question=row["question"],
            relevant_notes=tuple(row["relevant_notes"]), reference_answer=row["reference_answer"],
            reviewed=row["reviewed"],
        ))
    return out


def problems(questions: list[Question]) -> list[str]:
    """Everything wrong with the labels, checked against the corpus; empty when valid."""
    from evals import corpus

    notes = corpus.notes_by_key()
    found: list[str] = []
    seen: set[str] = set()
    for q in questions:
        where = q.id
        if q.id in seen:
            found.append(f"{where}: duplicate id")
        seen.add(q.id)
        if q.project not in corpus.PROJECTS:
            found.append(f"{where}: unknown project {q.project!r}")
        if not q.id.startswith(f"{q.project}-"):
            found.append(f"{where}: id doesn't start with its project")
        if q.kind not in KINDS:
            found.append(f"{where}: unknown kind {q.kind!r}")
        if len(q.question.strip()) < 3 or len(q.question) > 1000:
            found.append(f"{where}: question must be 3-1000 characters, like the API's")
        if not q.reference_answer.strip():
            found.append(f"{where}: empty reference_answer")
        if not isinstance(q.reviewed, bool):
            found.append(f"{where}: reviewed must be true or false")
        if (q.kind == "unanswerable") != (not q.relevant_notes):
            found.append(f"{where}: relevant_notes must be empty exactly when kind is unanswerable")
        if q.kind == "multi_note" and len(q.relevant_notes) < 2:
            found.append(f"{where}: multi_note needs at least two relevant notes")
        if len(set(q.relevant_notes)) != len(q.relevant_notes):
            found.append(f"{where}: a relevant note is listed twice")
        for key in q.relevant_notes:
            if key not in notes:
                found.append(f"{where}: unknown note {key!r}")
            elif corpus.project_of(notes[key]) != q.project:
                found.append(f"{where}: note {key!r} belongs to another project")
    return found


def summary(questions: list[Question]) -> str:
    total = len(questions)
    kinds = Counter(q.kind for q in questions)
    projects = Counter(q.project for q in questions)
    reviewed = sum(q.reviewed for q in questions)
    lines = [f"{total} questions, {reviewed} reviewed ({total - reviewed} still to check)"]
    lines.append("by kind:    " + ", ".join(f"{k} {kinds[k]} ({kinds[k] / total:.0%})" for k in KINDS))
    lines.append("by project: " + ", ".join(f"{p} {n}" for p, n in sorted(projects.items())))
    return "\n".join(lines)


if __name__ == "__main__":
    qs = load()
    print(summary(qs))
    bad = problems(qs)
    print("\n".join(bad) if bad else "labels valid")
