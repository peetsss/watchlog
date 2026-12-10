# Embedding model benchmark

A bake-off to pick the 1024-dim F16 embedding model that replaces the current
`qwen3-embedding:8b` vectors. Phase A (3,093 films) eliminated 2 of 5
candidates; Phase B (6,461 films, 105 queries) compared the three finalists.

```text
5 models -> Phase A (3,093 films) -> 3 finalists -> Phase B (6,461 films, 105 queries) -> harrier-0.6b
```

**Selected for the dense stage:** harrier-0.6b, the best overall model and the
only one with a statistically significant recall gain.

## Models under test

| model | params | quant | license | notes |
| --- | --- | --- | --- | --- |
| qwen3-embedding:0.6b | 0.6B | F16 | Apache 2.0 | official Ollama tag |
| harrier-oss-v1-0.6b | 0.6B | F16 | MIT | pinned GGUF import |
| pplx-embed-v1-0.6b | 0.6B | F16 | MIT | official model, community tag |
| bge-m3 | 0.6B | F16 | MIT | eliminated in Phase A |
| snowflake-arctic-embed2 | 0.6B | F16 | Apache 2.0 | eliminated in Phase A |

## Criteria

- **recall@k** — share of expected films that appear in the model's top-k
  results.
- **MRR@10** — 1 / rank of the first expected film within the top 10; rewards
  finding *a* correct film early.
- **nDCG@10** — position-weighted ranking quality of the whole top 10 against
  the ideal order; punishes correct films buried at the bottom.
- **Paired differences** — per-query delta against qwen3, reported as
  mean ± SE with a randomized sign-flip p-value; `*` marks p < 0.05.
- **Categories** — title (exact), typo (misspelled), actor/director (name →
  filmography), genre (broad sets; read MRR/nDCG, recall is bounded by
  design), polish (cross-lingual Polish → English catalogue), vibe (subjective
  mood queries, editorial ground truth).
- **Latency & throughput** — per-query embedding time (p50/p95) and document
  embedding rate on the 4 vCPU / 8 GB production host.

## Overall — Phase B

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 |
| --- | --- | --- | --- | --- |
| qwen3-0.6b | 0.495 | 0.568 | 0.649 | 0.625 |
| **harrier-0.6b** | **0.541** | **0.604** | **0.663** | **0.650** |
| pplx-0.6b | 0.511 | 0.571 | 0.658 | 0.621 |

## Genre

| model | MRR@10 | nDCG@10 |
| --- | --- | --- |
| qwen3-0.6b | 0.850 | 0.790 |
| **harrier-0.6b** | **0.920** | **0.796** |
| pplx-0.6b | 0.820 | 0.715 |

## Actors & directors

| model | actor recall@20 | actor nDCG@10 | director recall@20 | director nDCG@10 |
| --- | --- | --- | --- | --- |
| qwen3-0.6b | 0.288 | 0.938 | 0.831 | 0.869 |
| **harrier-0.6b** | **0.360** | **1.000** | **0.878** | **0.883** |
| pplx-0.6b | 0.273 | 0.938 | 0.774 | 0.832 |

## Polish (cross-lingual)

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 |
| --- | --- | --- | --- | --- |
| qwen3-0.6b | 0.183 | 0.275 | 0.138 | 0.122 |
| harrier-0.6b | 0.287 | 0.375 | 0.321 | 0.245 |
| **pplx-0.6b** | **0.342** | **0.392** | **0.388** | **0.286** |

## Vibe

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 |
| --- | --- | --- | --- | --- |
| **qwen3-0.6b** | 0.287 | **0.370** | **0.271** | **0.213** |
| harrier-0.6b | **0.306** | 0.361 | 0.146 | 0.160 |
| pplx-0.6b | 0.111 | 0.185 | 0.060 | 0.059 |

## Typos

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 |
| --- | --- | --- | --- | --- |
| qwen3-0.6b | 0.727 | 0.727 | 0.727 | 0.727 |
| harrier-0.6b | 0.818 | 0.818 | 0.712 | 0.739 |
| **pplx-0.6b** | 0.818 | **0.909** | **0.758** | **0.773** |

## Latency & throughput

| model | query p50 | query p95 | docs/s |
| --- | --- | --- | --- |
| qwen3-0.6b | 268 ms | 327 ms | 1.6 |
| harrier-0.6b | 267 ms | 326 ms | 1.6 |
| **pplx-0.6b** | **169 ms** | **213 ms** | 1.6 |

## Paired differences vs qwen3-0.6b

Per-query deltas, mean ± SE, randomized sign-flip p (10,000 permutations).
`*` = p < 0.05.

| model | Δrecall@10 | Δrecall@20 | ΔMRR@10 | ΔnDCG@10 |
| --- | --- | --- | --- | --- |
| harrier-0.6b | **+0.045 ± 0.020 (p=0.025)\*** | **+0.036 ± 0.018 (p=0.047)\*** | +0.014 ± 0.026 (p=0.597) | +0.025 ± 0.019 (p=0.212) |
| pplx-0.6b | +0.015 ± 0.024 (p=0.528) | +0.003 ± 0.025 (p=0.911) | +0.009 ± 0.030 (p=0.775) | −0.004 ± 0.021 (p=0.857) |

## Options

- **harrier-oss-v1-0.6b** — best overall, genre and people; the only model with
  statistically significant gains. Needs a pinned GGUF import.
- **qwen3-embedding:0.6b** — best vibe queries, official Ollama, Apache 2.0.
- **pplx-embed-v1-0.6b** — best Polish and latency; weak on vibe.

Full data: `results/phase-a/`, `results/phase-b/`. Harness:
`scripts/benchmark_embeddings.py`. The committed manual query set is
`scripts/data/embed_bench_queries.json` (69 queries); the harness adds
generated title, genre and people queries to reach 105.
