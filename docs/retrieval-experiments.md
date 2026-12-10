# Retrieval experiments

Progression of retrieval strategies on the local catalogue, measured with the
same golden query set as the embedding benchmark. The manual set has 69 queries
(20 title, 11 typo, 20 Polish, 18 vibe); `scripts/eval_retrieval.py` adds 10
title and 10 genre queries from the catalogue. People queries are skipped when
the catalogue has no credits.

## V1 — lexical retrieval (Postgres FTS + trigram)

Migration `000d_movies_retrieval` adds a trigger-maintained `search_vector`
(weighted title, people, keywords and overview), `genres_arr`, `release_year`
and their indexes. `search_vector` is backfilled in batches with
`scripts/backfill_retrieval_fields.py`; the trigger and the backfill share the
`movies_search_document` SQL function.

| strategy | recall@10 | recall@20 | MRR@10 | nDCG@10 |
| --- | --- | --- | --- | --- |
| naive `ILIKE` baseline | 0.331 | 0.331 | 0.341 | 0.331 |
| lexical FTS + trigram | **0.461** | **0.461** | **0.489** | **0.479** |

| category | naive MRR@10 | lexical MRR@10 | note |
| --- | --- | --- | --- |
| title | 0.978 | 0.949 | both near-perfect; lexical loses a little on remakes |
| typo | 0.000 | **0.919** | trigram is the whole win |
| genre | 0.100 | **0.496** | ranking improved; recall is bounded by broad genre sets |
| polish | 0.000 | 0.000 | no lexical overlap; vector stage required |
| vibe | 0.000 | 0.000 | semantic query; vector stage required |

The trigram predicate uses the indexable `%` operator; `EXPLAIN` shows a
BitmapOr over `ix_movies_search_vector` and `ix_movies_title_trgm`. The lexical
score coalesces `ts_rank_cd` to 0 when `search_vector` is NULL, and the model
defers `search_vector` and `embeddings` on normal `Movie` reads. The eval CLI
accepts only `naive` and `lexical`; `vector` and `hybrid` fail until a
query-embedding runtime exists.

Reproduce:

```bash
just migrate
just backfill-retrieval
just eval-retrieval
```

## What V1 teaches

- FTS + trigram is a large, cheap step: exact titles and typos are solved
  before any embedding model runs.
- The ceiling is visible in the zero rows: lexical retrieval cannot answer
  cross-lingual or subjective queries. That is the case for the dense stage.
- Genre queries expose why query understanding and filters matter: a title/text
  search is not a genre filter.
- The backfill is mandatory after the migration. The trigger only covers new and
  updated rows.

## Next

- V2/V3: vector and hybrid recall with the migrated embedding model, fused with
  RRF; measure the delta on the Polish and vibe rows.
- V4: deterministic query parsing into `SearchFilters`.
- V5: reranking and MMR once recall is strong.
