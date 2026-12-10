# Retrieval experiments

Progression of retrieval strategies on the local catalogue, measured with the
golden query set. The manual set has 69 queries (20 title, 11 typo, 20 Polish,
18 vibe); the CLI adds 10 title and 10 genre queries. People queries are
skipped when the catalogue has no credits.

![Lexical retrieval dataflow](diagrams/dataflow-retrieval-dark.svg)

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
BitmapOr over both GIN indexes. The score coalesces a NULL `ts_rank_cd` to 0,
and `search_vector` is deferred on normal `Movie` reads; vectors live in
`movie_embeddings`. The CLI accepts `naive`, `lexical`, `vector` and `hybrid`;
vector/hybrid need the Ollama runtime and a populated table.

Reproduce:

```bash
just migrate
just backfill-retrieval
just eval-retrieval
```

## V2/V3 — dense stage

`movie_embeddings` and the vector/hybrid strategies are implemented. The
catalogue re-embed and full-catalogue evaluation are operational:

```bash
just embed
just embed --verify
just eval-retrieval --strategies naive,lexical,vector,hybrid
```

The Phase B benchmark is the reference: harrier recall@10 **0.541**, MRR@10
**0.663**, nDCG@10 **0.650**. Record the full-catalogue V2/V3 numbers here after
the run; Polish and vibe are the expected gains.

## What V1 teaches

- FTS + trigram solves exact titles and typos before any embedding model runs.
- The zero rows show the ceiling: no cross-lingual or subjective queries.
- Genre needs query understanding, not only text matching.
- The backfill is mandatory; the trigger covers only new and updated rows.

## Next

- V4: deterministic query parsing into `SearchFilters`.
- V5: reranking and MMR once recall is strong.
