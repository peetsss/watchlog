# Embedding model benchmark

- run: 2026-11-28T02:49:15+00:00Z
- ollama: 0.40.18
- corpus: 6461 movies, hash 1ff2842d6bffed6b, top-k: 20

## Models under test

| key | tag | dims | quant | size | docs/s | q p50 | q p95 | skipped |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | qwen3-embedding:0.6b-fp16 | 1024 | F16 | 1.2 | 1.6 | 268 | 327 | 0 |
| harrier-0.6b-f16 | harrier-0.6b:f16 | 1024 | F16 | 1.2 | 1.6 | 267 | 326 | 0 |
| pplx-0.6b | argus-ai/pplx-embed-v1-0.6b:f16 | 1024 | F16 | 1.2 | 1.6 | 169 | 213 | 0 |

## Overall

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.495 | 0.568 | 0.649 | 0.625 | 105 |
| harrier-0.6b-f16 | 0.541 | 0.604 | 0.663 | 0.650 | 105 |
| pplx-0.6b | 0.511 | 0.571 | 0.658 | 0.621 | 105 |

## title

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.967 | 1.000 | 0.967 | 0.967 | 30 |
| harrier-0.6b-f16 | 1.000 | 1.000 | 0.967 | 0.975 | 30 |
| pplx-0.6b | 1.000 | 1.000 | 0.939 | 0.954 | 30 |

## typo

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.727 | 0.727 | 0.727 | 0.727 | 11 |
| harrier-0.6b-f16 | 0.818 | 0.818 | 0.712 | 0.739 | 11 |
| pplx-0.6b | 0.818 | 0.909 | 0.758 | 0.773 | 11 |

## actor

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.173 | 0.288 | 1.000 | 0.938 | 8 |
| harrier-0.6b-f16 | 0.189 | 0.360 | 1.000 | 1.000 | 8 |
| pplx-0.6b | 0.169 | 0.273 | 1.000 | 0.938 | 8 |

## director

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.566 | 0.831 | 0.875 | 0.869 | 8 |
| harrier-0.6b-f16 | 0.592 | 0.878 | 0.812 | 0.883 | 8 |
| pplx-0.6b | 0.525 | 0.774 | 0.938 | 0.832 | 8 |

## genre

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.027 | 0.057 | 0.850 | 0.790 | 10 |
| harrier-0.6b-f16 | 0.028 | 0.055 | 0.920 | 0.796 | 10 |
| pplx-0.6b | 0.024 | 0.045 | 0.820 | 0.715 | 10 |

## polish

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.183 | 0.275 | 0.138 | 0.122 | 20 |
| harrier-0.6b-f16 | 0.287 | 0.375 | 0.321 | 0.245 | 20 |
| pplx-0.6b | 0.342 | 0.392 | 0.388 | 0.286 | 20 |

## vibe

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.287 | 0.370 | 0.271 | 0.213 | 18 |
| harrier-0.6b-f16 | 0.306 | 0.361 | 0.146 | 0.160 | 18 |
| pplx-0.6b | 0.111 | 0.185 | 0.060 | 0.059 | 18 |

## Paired differences vs qwen3-0.6b-f16

Per-query deltas on shared queries; mean ± SE with a two-sided randomized sign-flip p-value (10,000 permutations). * marks p < 0.05.

| model | Δrecall@10 | Δrecall@20 | ΔMRR@10 | ΔnDCG@10 |
| --- | --- | --- | --- | --- |
| harrier-0.6b-f16 | +0.045 ± 0.020 (p=0.025)* | +0.036 ± 0.018 (p=0.047)* | +0.014 ± 0.026 (p=0.597) | +0.025 ± 0.019 (p=0.212) |
| pplx-0.6b | +0.015 ± 0.024 (p=0.528) | +0.003 ± 0.025 (p=0.911) | +0.009 ± 0.030 (p=0.775) | -0.004 ± 0.021 (p=0.857) |

## Caveats

- Vibe and Polish ground truth is hand-curated and editorial; use these categories for relative comparison, not absolute levels.
- Genre relevant sets are large, so recall@10 is bounded by design; prefer MRR@10 and nDCG@10 there.
- Corpus is a stratified sample of the catalogue, not the full 77k; distractor density is lower than production. Validate the winner on a larger corpus before the full backfill.
- Title queries dominate the overall average; inspect per-category tables.

## Reproduction

```bash
uv run python scripts/benchmark_embeddings.py \
  --export-corpus corpus.json --export-queries queries.json \
  --sample-size 3000 --augment-people --seed 42
uv run python scripts/benchmark_embeddings.py --corpus-json corpus.json --queries-json queries.json \
  --ollama-url http://127.0.0.1:11434 --out-dir out \
  --reference qwen3-0.6b-f16
```
