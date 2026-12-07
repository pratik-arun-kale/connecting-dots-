# ruff: noqa: E501  (the note texts below are indexed as written; wrapping them would change the chunks)
"""
evals/corpus.py
────────────────
The notes every evaluation indexes (docs/EVAL_PLAN.md, E0.2).

Each note has a readable key, so the labelled questions in
datasets/golden.jsonl can name the note that answers them ("seed-rag-2")
instead of a UUID. Context ids are derived from the keys, so they never change
between runs.

Two parts:
  * the 30 notes of tests/core/rag/search_equivalence.py, unchanged and with
    the same context ids (keys seed-rag-N, seed-rust-N, eq-N);
  * EVAL_NOTES below: notes written to stress chunking (long prose that splits
    into several chunks, code blocks over the 450-word cut-off, Markdown
    tables, answers in a later message of a conversation) and a third
    project, "db", whose vocabulary overlaps with "rag" (HNSW, BM25,
    indexes) for the project isolation tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tests.core.rag import search_equivalence as _eq

PROJECTS = ("rag", "rust", "db")


@dataclass(frozen=True)
class Note:
    key: str
    project: str
    platform: str
    chat_url: str
    title: str
    messages: tuple[tuple[str, str], ...]  # (role, content)
    tags: tuple[str, ...] = ()  # what the note stresses: long_prose, long_code, table, later_message


def _ctx_id(key: str) -> str:
    return _eq._id("context", f"eval:{key}")


# ── Notes written for the evaluation ─────────────────────────────────────────

_ZERO_DOWNTIME = """Zero-downtime migrations on Postgres come down to one rule: never hold a strong lock for long on a busy table. Most DDL takes an ACCESS EXCLUSIVE lock, which blocks reads as well as writes, and while it waits in the lock queue it blocks everyone queued behind it. So the first thing every migration script should do is SET lock_timeout = '5s', so a migration that cannot get its lock fails fast instead of freezing the application; retry it later. Statement timeouts help too, but lock_timeout is the important one.

Adding a column is cheap when it is nullable or, since Postgres 11, when its default is a constant: the default is stored in the catalog and no table rewrite happens. A volatile default such as random() or clock_timestamp() still rewrites the whole table, so add the column without it and backfill. Backfills should run in batches of a few thousand rows, each in its own transaction, keyed on the primary key, with a short sleep between batches so replication and autovacuum keep up. One giant UPDATE creates a huge amount of dead tuples and holds row locks for the whole run.

Indexes must be built with CREATE INDEX CONCURRENTLY. It takes longer and scans the table twice, and it cannot run inside a transaction block, which means migration tools that wrap every migration in a transaction (Alembic does by default) need that migration marked to run outside one. If a concurrent build fails it leaves an INVALID index behind that has to be dropped before retrying.

Constraints follow the same pattern. Add a foreign key or check constraint with NOT VALID, which only checks new rows and needs a brief lock, then run ALTER TABLE ... VALIDATE CONSTRAINT separately; validation takes a weaker SHARE UPDATE EXCLUSIVE lock and lets normal traffic continue. Making a column NOT NULL on a big table is cheapest by first adding a validated CHECK (col IS NOT NULL) constraint, after which SET NOT NULL skips the full scan.

Renames and type changes are never done in place. Use expand and contract: add the new column, write to both columns from the application, backfill the old rows, switch reads to the new column, stop writing the old one, and drop it in a later release. Each step is deployable on its own and every step can be rolled back, which is the whole point. Dropping a column is fast, but deploy the code that stops reading it first, or the running version will error the moment the column disappears."""

_RAG_EVAL = """Notes from the evaluation chapter. Retrieval and generation have to be measured separately, otherwise a bad answer can't be traced to its cause. For retrieval, recall@k is the share of the relevant documents that appear in the top k results; hit rate@k only asks whether at least one relevant document appears. MRR, mean reciprocal rank, averages 1/rank of the first relevant result, so it rewards putting the right document first: a hit at rank 1 scores 1.0, at rank 2 scores 0.5, at rank 4 scores 0.25. nDCG@k handles graded relevance, where some documents are more relevant than others, and discounts gains logarithmically by position.

Measure retrieval at every stage of the pipeline, not only at the end. If the right passage never appears in the candidates from BM25 or the vector index, no reranker can recover it; if it appears in the top 50 but drops out of the top 5 after reranking, the reranker is the problem. Candidate recall at 50 or 100 is the number to watch for the first stage, and precision near the top for the reranker.

For generation, faithfulness asks whether every claim in the answer is supported by the retrieved context, and answer relevance asks whether the answer addresses the question at all. They are independent: an answer can be perfectly faithful and useless. Correctness against a reference answer needs a labelled set. The usual approach is an LLM judge, but judges have known biases: they prefer longer answers, they prefer the first option when comparing two, and they are lenient toward their own model family's style. Calibrate the judge against a few dozen human labels before trusting it, and keep the judge prompt and model fixed between runs so numbers stay comparable.

Size matters. With 30 questions a single question moves recall by more than three points, so small differences are noise. Aim for at least 100 questions before comparing configurations, and keep 20% of them as a held-out set that is never looked at while tuning, so the improvements are not overfitted to the questions. Include unanswerable questions too: a system that always answers will look fine on recall and still invent answers when the notes are silent."""

_ASYNC_PITFALLS = """Async Rust pitfalls I keep hitting. First, a future that holds a std::sync::MutexGuard across an .await point is not Send, because the guard isn't Send, so tokio::spawn rejects it with a long error about the future not being Send. Either drop the guard before the await by putting the locked section in its own block, or use tokio::sync::Mutex, whose guard can be held across awaits; the std mutex is faster and fine when the critical section never awaits.

Second, never block inside async code. A CPU-heavy loop or a synchronous file read inside an async task stalls the worker thread and every other task scheduled on it. Move CPU-bound work to tokio::task::spawn_blocking, or to rayon for data-parallel work, and use tokio::fs or spawn_blocking for blocking IO. A rule of thumb from the Tokio docs: a task should not go more than about 10 to 100 microseconds between awaits.

Third, calling Runtime::block_on from inside a runtime panics with "Cannot start a runtime from within a runtime". If sync code that runs inside async context needs a result, restructure so it is async all the way, or use block_in_place on the multi-threaded runtime.

Fourth, spawned tasks are detached: if the JoinHandle is dropped, the task keeps running but its panic is swallowed. Keep the handles, or use a JoinSet, and await them so errors surface. JoinSet also aborts all its tasks when it is dropped, which makes shutdown much simpler.

Finally, #[tokio::main] defaults to the multi-threaded runtime with one worker per CPU core, while #[tokio::test] defaults to the current-thread runtime, so a test can pass while the same code deadlocks in production, or the other way round, if it relies on another worker thread making progress. Use #[tokio::test(flavor = "multi_thread")] for those tests."""

_CHUNKER_CODE = '''```python
"""Paragraph-aware chunker for markdown notes."""
import re
from dataclasses import dataclass, field

HEADING = re.compile(r"^(#{1,6})\\s+(.*)$")


@dataclass
class Chunk:
    text: str
    heading_path: list[str] = field(default_factory=list)
    start_line: int = 0
    end_line: int = 0

    @property
    def words(self) -> int:
        return len(self.text.split())


def split_sections(markdown: str) -> list[tuple[list[str], list[str], int]]:
    """Split a document on headings, keeping the path of parent headings."""
    sections = []
    path: list[str] = []
    current: list[str] = []
    start = 0
    for number, line in enumerate(markdown.splitlines()):
        match = HEADING.match(line)
        if match:
            if current:
                sections.append((list(path), current, start))
            level = len(match.group(1))
            path = path[: level - 1] + [match.group(2).strip()]
            current = []
            start = number + 1
        else:
            current.append(line)
    if current:
        sections.append((list(path), current, start))
    return sections


def split_paragraphs(lines: list[str]) -> list[str]:
    """Group lines into paragraphs separated by blank lines."""
    paragraphs, buffer = [], []
    for line in lines:
        if line.strip():
            buffer.append(line.strip())
        elif buffer:
            paragraphs.append(" ".join(buffer))
            buffer = []
    if buffer:
        paragraphs.append(" ".join(buffer))
    return paragraphs


def window(words: list[str], size: int, overlap: int) -> list[str]:
    """Fixed-size word windows, used only when one paragraph is too long."""
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    out, start = [], 0
    while start < len(words):
        out.append(" ".join(words[start : start + size]))
        if start + size >= len(words):
            break
        start += size - overlap
    return out


def chunk_document(markdown: str, max_words: int = 220, overlap: int = 30) -> list[Chunk]:
    """Pack whole paragraphs into chunks of at most max_words words."""
    chunks: list[Chunk] = []
    for path, lines, start in split_sections(markdown):
        packed: list[str] = []
        count = 0
        for paragraph in split_paragraphs(lines):
            size = len(paragraph.split())
            if size > max_words:
                if packed:
                    chunks.append(Chunk(" ".join(packed), path, start, start))
                    packed, count = [], 0
                for piece in window(paragraph.split(), max_words, overlap):
                    chunks.append(Chunk(piece, path, start, start))
                continue
            if count + size > max_words and packed:
                chunks.append(Chunk(" ".join(packed), path, start, start))
                packed, count = [], 0
            packed.append(paragraph)
            count += size
        if packed:
            chunks.append(Chunk(" ".join(packed), path, start, start))
    return chunks


def with_heading_prefix(chunks: list[Chunk]) -> list[str]:
    """Prefix each chunk with its heading path so the embedding sees the topic."""
    out = []
    for chunk in chunks:
        prefix = " > ".join(chunk.heading_path)
        out.append(f"[{prefix}] {chunk.text}" if prefix else chunk.text)
    return out


def estimate_tokens(text: str) -> int:
    """Rough token count: about 1.3 tokens per English word, more for code."""
    words = text.split()
    symbols = sum(1 for ch in text if not ch.isalnum() and not ch.isspace())
    return int(len(words) * 1.3 + symbols * 0.5)


def dedupe_chunks(chunks: list[Chunk]) -> list[Chunk]:
    """Drop chunks whose normalised text was already seen (copied boilerplate)."""
    seen: set[str] = set()
    out: list[Chunk] = []
    for chunk in chunks:
        key = " ".join(chunk.text.lower().split())
        if key in seen:
            continue
        seen.add(key)
        out.append(chunk)
    return out


def chunk_stats(chunks: list[Chunk]) -> dict[str, float]:
    """Summary numbers for tuning max_words: count, mean, smallest and largest chunk."""
    if not chunks:
        return {"count": 0, "mean": 0.0, "smallest": 0, "largest": 0}
    sizes = [chunk.words for chunk in chunks]
    return {
        "count": len(sizes),
        "mean": sum(sizes) / len(sizes),
        "smallest": min(sizes),
        "largest": max(sizes),
    }


def merge_small_chunks(chunks: list[Chunk], min_words: int = 40) -> list[Chunk]:
    """Fold chunks shorter than min_words into the previous chunk of the same section.

    Tiny chunks (a one-line paragraph under a heading) embed badly and crowd the
    top-k with near-empty matches, so they are merged backwards. A small chunk
    that starts a new section is kept, because merging across headings mixes topics.
    """
    merged: list[Chunk] = []
    for chunk in chunks:
        if merged and chunk.words < min_words and merged[-1].heading_path == chunk.heading_path:
            merged[-1].text = merged[-1].text + " " + chunk.text
            merged[-1].end_line = chunk.end_line
        else:
            merged.append(chunk)
    return merged
```'''

_WORKER_POOL_CODE = '''```rust
use std::sync::Arc;
use std::time::Duration;

use tokio::sync::{mpsc, Semaphore};
use tokio::task::JoinSet;

#[derive(Debug, Clone)]
pub struct Job {
    pub id: u64,
    pub url: String,
    pub attempt: u32,
}

#[derive(Debug)]
pub enum JobError {
    Retryable(String),
    Fatal(String),
}

pub struct Pool {
    sender: mpsc::Sender<Job>,
    workers: JoinSet<()>,
}

impl Pool {
    /// Start `size` workers reading from one bounded queue.
    pub fn start(size: usize, queue: usize, client: reqwest::Client) -> Self {
        let (sender, receiver) = mpsc::channel::<Job>(queue);
        let receiver = Arc::new(tokio::sync::Mutex::new(receiver));
        let limit = Arc::new(Semaphore::new(size));
        let mut workers = JoinSet::new();
        for worker_id in 0..size {
            let receiver = Arc::clone(&receiver);
            let limit = Arc::clone(&limit);
            let client = client.clone();
            let retry = sender.clone();
            workers.spawn(async move {
                loop {
                    let job = {
                        let mut guard = receiver.lock().await;
                        match guard.recv().await {
                            Some(job) => job,
                            None => break,
                        }
                    };
                    let _permit = limit.acquire().await.expect("semaphore closed");
                    match run(&client, &job).await {
                        Ok(()) => tracing::info!(worker_id, job = job.id, "done"),
                        Err(JobError::Fatal(reason)) => {
                            tracing::error!(worker_id, job = job.id, %reason, "giving up")
                        }
                        Err(JobError::Retryable(reason)) => {
                            requeue(&retry, job, reason).await;
                        }
                    }
                }
            });
        }
        Pool { sender, workers }
    }

    pub async fn submit(&self, job: Job) -> Result<(), mpsc::error::SendError<Job>> {
        self.sender.send(job).await
    }

    /// Close the queue and wait for every worker to drain it.
    pub async fn shutdown(mut self) {
        drop(self.sender);
        while let Some(result) = self.workers.join_next().await {
            if let Err(error) = result {
                tracing::error!(%error, "worker panicked");
            }
        }
    }
}

async fn run(client: &reqwest::Client, job: &Job) -> Result<(), JobError> {
    let response = client
        .get(&job.url)
        .timeout(Duration::from_secs(30))
        .send()
        .await
        .map_err(|e| JobError::Retryable(e.to_string()))?;
    match response.status().as_u16() {
        200..=299 => Ok(()),
        429 | 500..=599 => Err(JobError::Retryable(format!("status {}", response.status()))),
        other => Err(JobError::Fatal(format!("status {other}"))),
    }
}

/// Counters the pool exposes on its /metrics endpoint.
#[derive(Debug, Default)]
pub struct Stats {
    pub done: std::sync::atomic::AtomicU64,
    pub failed: std::sync::atomic::AtomicU64,
    pub retried: std::sync::atomic::AtomicU64,
}

impl Stats {
    pub fn snapshot(&self) -> (u64, u64, u64) {
        use std::sync::atomic::Ordering::Relaxed;
        (self.done.load(Relaxed), self.failed.load(Relaxed), self.retried.load(Relaxed))
    }

    pub fn render(&self) -> String {
        let (done, failed, retried) = self.snapshot();
        format!("pool_jobs_done {done}\\npool_jobs_failed {failed}\\npool_jobs_retried {retried}\\n")
    }
}

/// One semaphore per host so a slow site can't take every worker.
#[derive(Default)]
pub struct HostLimits {
    limits: std::sync::Mutex<std::collections::HashMap<String, Arc<Semaphore>>>,
    per_host: usize,
}

impl HostLimits {
    pub fn new(per_host: usize) -> Self {
        HostLimits { limits: Default::default(), per_host }
    }

    pub fn for_host(&self, host: &str) -> Arc<Semaphore> {
        let mut limits = self.limits.lock().expect("host limits poisoned");
        limits
            .entry(host.to_owned())
            .or_insert_with(|| Arc::new(Semaphore::new(self.per_host)))
            .clone()
    }
}

fn host_of(url: &str) -> Option<String> {
    reqwest::Url::parse(url).ok().and_then(|u| u.host_str().map(str::to_owned))
}

fn is_retryable_error(error: &reqwest::Error) -> bool {
    error.is_timeout() || error.is_connect() || error.is_request()
}

async fn requeue(sender: &mpsc::Sender<Job>, mut job: Job, reason: String) {
    if job.attempt >= MAX_ATTEMPTS {
        tracing::error!(job = job.id, %reason, attempts = job.attempt, "retries exhausted");
        return;
    }
    job.attempt += 1;
    let delay = backoff(job.attempt);
    let sender = sender.clone();
    tokio::spawn(async move {
        tokio::time::sleep(delay).await;
        let _ = sender.send(job).await;
    });
}

const MAX_ATTEMPTS: u32 = 6;

/// Exponential backoff: 250 ms, doubling each attempt, never more than 30 s,
/// with up to 20% random jitter so retries from many workers don't line up.
fn backoff(attempt: u32) -> Duration {
    let base = 250u64.saturating_mul(1u64 << attempt.min(16));
    let capped = base.min(30_000);
    let jitter = rand::random::<u64>() % (capped / 5 + 1);
    Duration::from_millis(capped + jitter)
}
```'''

EVAL_NOTES: tuple[Note, ...] = (
    # ── rag ──
    Note("rag-long-eval", "rag", "claude", "https://claude.ai/chat/eval-rag-1",
         "How should I evaluate my RAG pipeline?",
         (("user", "How should I evaluate my RAG pipeline? Which metrics, and how many questions?"),
          ("assistant", _RAG_EVAL)),
         ("long_prose",)),
    Note("rag-code-chunker", "rag", "chatgpt", "https://chatgpt.com/c/eval-rag-2",
         "Paragraph-aware markdown chunker",
         (("user", "Write me a paragraph-aware chunker for markdown notes that keeps the heading path."),
          ("assistant", "Here is a small module. It splits on headings first, packs whole paragraphs "
                        "into chunks, and only falls back to word windows for a paragraph that is too "
                        "long on its own.\n\n" + _CHUNKER_CODE + "\n\nRun chunk_document first, then "
                        "the merge step, and add the heading prefix last, just before embedding.")),
         ("long_code",)),
    Note("rag-table-embedders", "rag", "note", "https://chatgpt.com/c/eval-rag-3",
         "Embedding models compared",
         (("user", "Embedding models I looked at for the notes app:\n\n"
                   "| Model | Dimensions | Max input tokens | Runs locally |\n"
                   "|---|---|---|---|\n"
                   "| all-MiniLM-L6-v2 | 384 | 256 | yes |\n"
                   "| bge-small-en-v1.5 | 384 | 512 | yes |\n"
                   "| e5-base-v2 | 768 | 512 | yes |\n"
                   "| text-embedding-3-small | 1536 | 8191 | no (API) |\n\n"
                   "Text past the max input length is silently cut off before embedding, so chunks "
                   "should stay under it."),),
         ("table",)),
    Note("rag-multi-query", "rag", "gemini", "https://gemini.google.com/app/eval-rag-4",
         "Does query rewriting slow search down?",
         (("user", "Does query rewriting slow search down?"),
          ("assistant", "A rewrite needs one LLM call before retrieval, typically 300 to 800 ms with "
                        "a small model. Cache rewrites of frequent questions, and skip the rewrite "
                        "when the question already matches the corpus vocabulary."),
          ("user", "And multi-query retrieval? Is that the same thing?"),
          ("assistant", "Related but different. Multi-query asks the LLM for 3 to 5 alternative "
                        "phrasings of the question in one call, runs retrieval for each, and merges "
                        "the result lists with reciprocal rank fusion. It costs the same single LLM "
                        "call as a rewrite, but N retrievals instead of one, and it mainly raises "
                        "recall for vague questions.")),
         ("later_message",)),
    # ── rust ──
    Note("rust-long-async", "rust", "claude", "https://claude.ai/chat/eval-rust-1",
         "Async Rust pitfalls",
         (("user", "What are the common async Rust pitfalls with Tokio?"),
          ("assistant", _ASYNC_PITFALLS)),
         ("long_prose",)),
    Note("rust-code-pool", "rust", "chatgpt", "https://chatgpt.com/c/eval-rust-2",
         "Tokio worker pool with retries",
         (("user", "Write a Tokio worker pool that fetches URLs with a bounded queue and retries."),
          ("assistant", "Here is a pool with a bounded queue, a semaphore for concurrency, and "
                        "retries for timeouts, 429s and 5xx responses.\n\n" + _WORKER_POOL_CODE),
          ("user", "shutdown() never returns, even after every job finished. Why?"),
          ("assistant", "Every worker holds a clone of the sender (`retry`) so it can requeue "
                        "failed jobs. A channel only closes when every sender is dropped, so "
                        "dropping the pool's own sender in shutdown() is not enough: recv() keeps "
                        "waiting and the workers never exit. Fix it with a CancellationToken from "
                        "tokio-util that shutdown() cancels and each worker checks in a "
                        "tokio::select! next to recv(), or count jobs in flight and stop once the "
                        "count reaches zero after the queue is closed.")),
         ("long_code", "later_message")),
    Note("rust-table-pointers", "rust", "note", "", "Smart pointers cheat sheet",
         (("user", "Smart pointers cheat sheet:\n\n"
                   "| Type | Ownership | Thread-safe | Use it for |\n"
                   "|---|---|---|---|\n"
                   "| Box<T> | single owner | if T is | heap allocation, recursive types, trait objects |\n"
                   "| Rc<T> | shared | no | shared ownership on one thread |\n"
                   "| Arc<T> | shared | yes | shared ownership across threads |\n"
                   "| Cell<T> | single owner | no | interior mutability for Copy types |\n"
                   "| RefCell<T> | single owner | no | interior mutability with runtime borrow checks |\n"
                   "| Mutex<T> | single owner | yes | interior mutability across threads |\n\n"
                   "RefCell panics at runtime on a second mutable borrow instead of failing to "
                   "compile."),),
         ("table",)),
    Note("rust-clippy-unwrap", "rust", "claude", "https://claude.ai/chat/eval-rust-4",
         "Which clippy lints should I turn on?",
         (("user", "Which clippy lints should I turn on for a new crate?"),
          ("assistant", "Start with the default set plus clippy::pedantic as warnings, and allow "
                        "the noisy ones (module_name_repetitions, must_use_candidate) explicitly. "
                        "Run cargo clippy -- -D warnings in CI so warnings fail the build."),
          ("user", "I want to ban unwrap in the library but still use it in tests."),
          ("assistant", "Put #![deny(clippy::unwrap_used)] at the top of lib.rs and add "
                        "#![cfg_attr(test, allow(clippy::unwrap_used))] next to it, so test builds "
                        "allow it. Use expect(\"reason\") in the few places where a panic really is "
                        "impossible, or deny clippy::expect_used too if you want none at all.")),
         ("later_message",)),
    # ── db ──
    Note("db-pgvector-index", "db", "note", "https://chatgpt.com/c/eval-db-1",
         "HNSW or IVFFlat in pgvector?",
         (("user", "HNSW or IVFFlat in pgvector?"),
          ("assistant", "HNSW gives a better speed and recall trade-off and needs no training "
                        "step, but it builds slower and uses more memory. IVFFlat clusters rows "
                        "into lists, so create it only after the table has data; a starting point "
                        "is lists = rows / 1000 up to a million rows, and probes = sqrt(lists) at "
                        "query time.")),
         ()),
    Note("db-full-text", "db", "claude", "https://claude.ai/chat/eval-db-2",
         "Keyword search inside Postgres",
         (("user", "Can I do keyword search inside Postgres instead of a separate search engine?"),
          ("assistant", "Yes. Store a generated tsvector column, for example to_tsvector('english', "
                        "title || ' ' || body), put a GIN index on it, and query it with "
                        "websearch_to_tsquery, which accepts the quotes and minus signs people type "
                        "into search boxes. ts_rank orders the matches, but it is not BM25: it "
                        "ignores document frequency across the corpus, so for real BM25 use an "
                        "extension such as pg_search.")),
         ()),
    Note("db-pooling", "db", "note", "https://gemini.google.com/app/eval-db-3",
         "Why do migrations fail through the pooler?",
         (("user", "Why do my migrations fail through the connection pooler?"),
          ("assistant", "PgBouncer in transaction mode gives each transaction a possibly different "
                        "server connection, so anything that lives on a session breaks: SET without "
                        "LOCAL, advisory locks taken outside a transaction, LISTEN, and, on older "
                        "versions, prepared statements. Run migrations over the direct (unpooled) "
                        "connection and keep the pooled URL for the application.")),
         ()),
    Note("db-vacuum", "db", "note", "", "Autovacuum notes",
         (("user", "Autovacuum notes: an UPDATE writes a new row version and leaves the old one as "
                   "a dead tuple; VACUUM marks that space reusable but does not shrink the file. "
                   "On big, busy tables lower autovacuum_vacuum_scale_factor from the default 0.2 "
                   "to around 0.01, otherwise autovacuum waits for 20% of the table to be dead. "
                   "Long-running transactions stop VACUUM from removing anything newer than them."),),
         ()),
    Note("db-explain", "db", "chatgpt", "https://chatgpt.com/c/eval-db-5",
         "How do I read EXPLAIN ANALYZE?",
         (("user", "How do I read EXPLAIN ANALYZE output?"),
          ("assistant", "Read it from the innermost node outwards. Compare the estimated rows with "
                        "the actual rows on each node: a difference of 10x or more means stale or "
                        "missing statistics, so run ANALYZE on the table. Add BUFFERS to see how "
                        "many pages came from cache (shared hit) versus disk (read). A Seq Scan on "
                        "a small table is fine; on a big one with a selective filter it means a "
                        "missing index.")),
         ()),
    Note("db-partial-index", "db", "note", "https://claude.ai/chat/eval-db-6",
         "Partial and covering indexes",
         (("user", "When should I use a partial or a covering index?"),
          ("assistant", "A partial index covers only the rows matching its WHERE clause, for "
                        "example CREATE INDEX ON orders (created_at) WHERE status = 'pending', so it "
                        "stays small when most rows are excluded; the query must repeat the same "
                        "condition for the planner to use it. A covering index adds columns with "
                        "INCLUDE (...) so the query can be answered by an index-only scan without "
                        "visiting the table.")),
         ()),
    Note("db-long-migrations", "db", "claude", "https://claude.ai/chat/eval-db-7",
         "How do I run migrations without downtime?",
         (("user", "How do I run Postgres schema migrations without downtime?"),
          ("assistant", _ZERO_DOWNTIME)),
         ("long_prose",)),
    Note("db-table-isolation", "db", "note", "", "Isolation levels",
         (("user", "Postgres isolation levels:\n\n"
                   "| Level | Dirty read | Non-repeatable read | Phantom read | Serialization anomaly |\n"
                   "|---|---|---|---|---|\n"
                   "| Read committed (default) | no | possible | possible | possible |\n"
                   "| Repeatable read | no | no | no in Postgres | possible |\n"
                   "| Serializable | no | no | no | no |\n\n"
                   "Repeatable read and serializable can fail with a serialization error "
                   "(SQLSTATE 40001); the application has to retry the whole transaction."),),
         ("table",)),
    Note("db-deadlocks", "db", "chatgpt", "https://chatgpt.com/c/eval-db-9",
         "Why do I get deadlocks?",
         (("user", "Why do I get deadlock detected errors?"),
          ("assistant", "Two transactions each hold a row lock the other one needs. Postgres "
                        "notices after deadlock_timeout (1 second by default) and aborts one of "
                        "them. Lock rows in a consistent order, for example by sorting ids before "
                        "an UPDATE ... WHERE id = ANY(...), and keep transactions short."),
          ("user", "Would advisory locks help for a job that must only run once at a time?"),
          ("assistant", "Yes. pg_try_advisory_xact_lock(key) returns false immediately if another "
                        "session holds the lock, and the xact variants release the lock "
                        "automatically when the transaction ends, so a crashed worker can't leave it "
                        "stuck. The session variants (pg_advisory_lock) stay held until you unlock "
                        "or disconnect, which breaks behind a transaction-mode pooler.")),
         ("later_message",)),
)


# ── The full corpus ───────────────────────────────────────────────────────────

def _equivalence_keys() -> list[str]:
    """Keys for search_equivalence's notes, in its order: seed notes numbered
    within their project, then the extra notes as eq-1..eq-10 (their chat URLs
    already end in eq-N)."""
    keys: list[str] = []
    per_project: dict[str, int] = {}
    for project, *_ in _eq._seed_notes():
        per_project[project] = per_project.get(project, 0) + 1
        keys.append(f"seed-{project}-{per_project[project]}")
    keys += [f"eq-{i}" for i in range(1, len(_eq.EXTRA_NOTES) + 1)]
    return keys


def corpus() -> list[dict[str, Any]]:
    """Every note, in a fixed order, in the shape RagService._index_sync takes,
    plus "key" and "tags". The first 30 are exactly search_equivalence.corpus()."""
    out: list[dict[str, Any]] = []
    for key, note in zip(_equivalence_keys(), _eq.corpus(), strict=True):
        out.append({**note, "key": key, "tags": ()})
    for note in EVAL_NOTES:
        out.append({
            "key": note.key,
            "tags": note.tags,
            "context_id": _ctx_id(note.key),
            "session_id": _eq._id("session", note.project),
            "project_id": project_id(note.project),
            "raw_content": {
                "title": note.title,
                "platform": note.platform,
                "chat_url": note.chat_url,
                "messages": [
                    {"role": role, "content": content, "timestamp": None, "index": i}
                    for i, (role, content) in enumerate(note.messages)
                ],
                "metadata": {},
            },
        })
    return out


def project_id(name: str) -> str:
    return _eq.project_id(name)


def notes_by_key() -> dict[str, dict[str, Any]]:
    return {note["key"]: note for note in corpus()}


def project_of(note: dict[str, Any]) -> str:
    """The project name ("rag", "rust", "db") a corpus note belongs to."""
    by_id = {project_id(name): name for name in PROJECTS}
    return by_id[note["project_id"]]


def index_corpus() -> None:
    """Index every note into the current search index (needs pgvector)."""
    from app.services.rag_service import RagService

    service = RagService()
    for note in corpus():
        service._index_sync(note["context_id"], note["session_id"], note["project_id"], note["raw_content"])
