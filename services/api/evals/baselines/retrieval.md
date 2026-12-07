# Retrieval evaluation

120 questions (106 answerable, 14 unanswerable), 0 reviewed by a person. Scores in %, on notes, answerable questions only.

| Stage | R@1 | R@3 | R@5 | R@10 | R@20 | R@50 | MRR | nDCG@10 |
|---|---|---|---|---|---|---|---|---|
| bm25 | 69.0 | 89.8 | 93.1 | 95.9 | 100.0 | 100.0 | 84.9 | 86.5 |
| vector | 78.9 | 92.6 | 97.6 | 98.1 | 100.0 | 100.0 | 92.5 | 93.2 |
| fused | 80.3 | 93.1 | 96.9 | 99.5 | 100.0 |  | 93.3 | 93.9 |
| reranked | 82.7 | 98.1 | 98.1 |  |  |  | 96.1 | 95.6 |
| ask | 83.6 | 98.1 | 98.1 |  |  |  | 96.5 | 96.0 |
| search | 63.4 | 66.2 | 66.2 |  |  |  | 69.8 | 66.9 |

**Context recall** (right notes among the chunks sent to the LLM): 97.3

## By kind

| Kind | Questions | Ask R@5 | Ask MRR | Context recall | Search R@5 |
|---|---|---|---|---|---|
| factual | 68 | 100.0 | 99.3 | 99.5 | 82.8 |
| paraphrase | 16 | 96.9 | 83.3 | 96.9 | 6.2 |
| typo | 12 | 100.0 | 95.8 | 100.0 | 83.3 |
| multi_note | 10 | 85.0 | 100.0 | 80.0 | 28.3 |

## Confidence

- Answerable questions: {'HIGH': 79, 'LOW': 21, 'MEDIUM': 6}; graded LOW (wrongly refused): 19.8
- Unanswerable questions: {'MEDIUM': 1, 'HIGH': 3, 'LOW': 10}; graded LOW (correctly refused): 71.4
- HIGH answers whose top chunk is from a right note: 98.7

## Answerable questions Ask AI missed (0)

None.
