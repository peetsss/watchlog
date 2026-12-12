# Retrieval experiments

Progression of retrieval strategies on the local catalogue, measured with the
golden query set. The manual set has 69 queries (20 title, 11 typo, 20 Polish,
18 vibe); the CLI adds 10 title and 10 genre queries. People queries are
skipped when the catalogue has no credits.

## Current state (2026-12-12)

- Lexical retrieval is live in the search API: local-first, with TMDB fallback
  when fewer than three local hits remain. Query-time hybrid is opt-in and
  defaults off (`WATCHLOG_EMBEDDING_QUERY_ENABLED=false`).
- Dense retrieval infrastructure is implemented: `movie_embeddings`, the Ollama
  embedding pipeline, vector/hybrid strategies and HNSW.
- Group recommendations V1 is merged (#40) and deployed as v0.2.1. Group rooms
  persist `pool_strategy` (`random`, `taste` or `popular`) and show the resolved
  label in the room header. Taste pools fall back to **Popular picks** until the
  production `movie_embeddings` backfill covers the catalogue.
- The recommendation table below is a synthetic corpus benchmark; a production
  leave-one-out run is still pending.
- Next: V4 query understanding, V5 search reranking and hybrid cutover, V7
  recommendation MMR/fairness, then the bounded agentic lobby RAG layer.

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
**0.663**, nDCG@10 **0.650**. Full-catalogue V2/V3 numbers are not recorded here
yet; run the evaluation against a populated catalogue to produce them. Polish
and vibe are the expected gains.

## V6 — group recommendation pools

The lobby pool is no longer only a blind shuffle. A host can start a group room
with **Surprise us** (taste) or **Random**; open lobbies stay random. The
resolved strategy is stored as `lobbies.pool_strategy` and shown in the room
header as **Group taste** or **Popular picks**. Restart reuses the strategy;
a `popular` room re-evaluates as `taste` on restart.

![Group recommendation dataflow](diagrams/dataflow-recommendations-dark.svg)

- **Signals**: group reviews with a score of 7 or more, plus winners of finished
  group lobbies.
- **Centroid**: the mean of the active `movie_embeddings` for those signals.
- **Candidates**: the adult-free catalogue, excluding only group films whose
  status is `watched`. Films on the group watchlist with status `up_next` are
  eligible.
- **Taste pool**: the cosine top 25. If there are no signals or no active
  embeddings, the pool falls back to popularity plus a primary-genre
  round-robin, labelled **Popular picks**. A short taste pool is topped up with
  the same popular picks.
- **Not in V1**: fairness, per-member profiles, a negative centroid, MMR,
  collaborative filtering and LLM curation.

`just eval-recommendations` runs a leave-one-out check: hold out one liked film,
build the centroid from the rest, allow the held-out film, exclude the group's
other watched films, and rank the top 25. Baselines are popularity and seeded
random. It reports hit rate@25 and primary-genre diversity (normalised Shannon
entropy).

The implementation environment had no `movie_embeddings`, so the table below
uses the committed synthetic corpus. Run it against a disposable database:

```bash
just seed-recommendation-eval --reset
just eval-recommendations
```

The committed corpus generator is `scripts/seed_recommendation_eval.py`; the
corpus is 96 films in 8 genre clusters, 16 groups with 6 liked films each, and
deterministic genre-cluster embeddings. It validates the mechanics, not
production taste. `--source synthetic` is only a fallback that samples existing
embeddings; it does not create a corpus.

| strategy | hit rate@25 | genre diversity |
| --- | --- | --- |
| taste centroid | **1.000** | 0.327 |
| popularity | 0.292 | 0.276 |
| fallback (genre-diverse) | 0.448 | **0.644** |
| random | 0.273 | 0.607 |

The taste pool wins on relevance and loses on diversity, which is the expected
V1 trade-off: no MMR or fairness reranking is applied. The pure popularity
baseline is less diverse than the genre-diverse cold-start fallback, which is
why the two are reported separately. Re-run against the deployed catalogue once
embeddings are populated; `--source synthetic` samples existing embeddings when
there are too few rated groups. The production eval is pending, so this table
validates the mechanics, not production taste.

## What V1 teaches

- FTS + trigram solves exact titles and typos before any embedding model runs.
- The zero rows show the ceiling: no cross-lingual or subjective queries.
- Genre needs query understanding, not only text matching.
- The backfill is mandatory; the trigger covers only new and updated rows.

## Next

- V4: deterministic query parsing into `SearchFilters`.
- V5: reranking and hybrid cutover for search.
- V7: MMR and per-member fairness for recommendation diversity once production
  taste data exists.
- Agentic lobby RAG: bounded, read-only workflows; one structured LLM call;
  night recap first, watchlist nights deterministic.
