# Embedding model benchmark

- run: 2026-11-26T18:25:32+00:00Z
- ollama: 0.40.18
- corpus: 3093 movies, hash 8a198b1189e9bf7b, top-k: 20

## Models under test

| key | tag | dims | quant | size | docs/s | q p50 | q p95 | skipped |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | qwen3-embedding:0.6b-fp16 | 1024 | - | - | 1.5 | 270 | 326 | 0 |
| harrier-0.6b-f16 | harrier-0.6b:f16 | 1024 | - | - | 1.5 | 268 | 347 | 0 |
| pplx-0.6b | argus-ai/pplx-embed-v1-0.6b:f16 | 1024 | - | - | 1.6 | 172 | 224 | 0 |
| bge-m3 | bge-m3 | 1024 | - | - | 1.9 | 176 | 226 | 0 |
| arctic-embed2 | snowflake-arctic-embed2 | 1024 | - | - | 1.9 | 175 | 226 | 0 |

## Overall

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.576 | 0.632 | 0.631 | 0.611 | 89 |
| harrier-0.6b-f16 | 0.594 | 0.638 | 0.674 | 0.633 | 89 |
| pplx-0.6b | 0.624 | 0.690 | 0.673 | 0.637 | 89 |
| bge-m3 | 0.576 | 0.631 | 0.628 | 0.599 | 89 |
| arctic-embed2 | 0.552 | 0.610 | 0.598 | 0.578 | 89 |

## title

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 1.000 | 1.000 | 1.000 | 1.000 | 30 |
| harrier-0.6b-f16 | 1.000 | 1.000 | 0.983 | 0.988 | 30 |
| pplx-0.6b | 1.000 | 1.000 | 0.983 | 0.988 | 30 |
| bge-m3 | 1.000 | 1.000 | 1.000 | 1.000 | 30 |
| arctic-embed2 | 1.000 | 1.000 | 0.983 | 0.988 | 30 |

## typo

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.727 | 0.727 | 0.614 | 0.642 | 11 |
| harrier-0.6b-f16 | 0.818 | 0.818 | 0.682 | 0.714 | 11 |
| pplx-0.6b | 0.909 | 0.909 | 0.714 | 0.759 | 11 |
| bge-m3 | 1.000 | 1.000 | 0.788 | 0.842 | 11 |
| arctic-embed2 | 0.909 | 0.909 | 0.864 | 0.876 | 11 |

## actor

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |

## director

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |

## genre

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.067 | 0.132 | 0.845 | 0.789 | 10 |
| harrier-0.6b-f16 | 0.064 | 0.120 | 0.920 | 0.791 | 10 |
| pplx-0.6b | 0.057 | 0.107 | 0.933 | 0.753 | 10 |
| bge-m3 | 0.051 | 0.101 | 0.812 | 0.672 | 10 |
| arctic-embed2 | 0.050 | 0.092 | 0.837 | 0.661 | 10 |

## polish

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.279 | 0.375 | 0.207 | 0.195 | 20 |
| harrier-0.6b-f16 | 0.329 | 0.446 | 0.406 | 0.298 | 20 |
| pplx-0.6b | 0.483 | 0.608 | 0.497 | 0.402 | 20 |
| bge-m3 | 0.342 | 0.442 | 0.271 | 0.241 | 20 |
| arctic-embed2 | 0.250 | 0.371 | 0.217 | 0.183 | 20 |

## vibe

| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |
| --- | --- | --- | --- | --- | --- |
| qwen3-0.6b-f16 | 0.389 | 0.523 | 0.378 | 0.308 | 18 |
| harrier-0.6b-f16 | 0.370 | 0.426 | 0.317 | 0.277 | 18 |
| pplx-0.6b | 0.296 | 0.454 | 0.183 | 0.177 | 18 |
| bge-m3 | 0.162 | 0.296 | 0.202 | 0.141 | 18 |
| arctic-embed2 | 0.204 | 0.329 | 0.086 | 0.105 | 18 |

## Paired differences vs qwen3-0.6b-f16

Per-query deltas on shared queries; mean ± SE with a two-sided randomized sign-flip p-value (10,000 permutations). * marks p < 0.05.

| model | Δrecall@10 | Δrecall@20 | ΔMRR@10 | ΔnDCG@10 |
| --- | --- | --- | --- | --- |
| harrier-0.6b-f16 | +0.018 ± 0.019 (p=0.364) | +0.006 ± 0.023 (p=0.803) | +0.044 ± 0.028 (p=0.132) | +0.022 ± 0.018 (p=0.238) |
| pplx-0.6b | +0.048 ± 0.028 (p=0.089) | +0.058 ± 0.028 (p=0.041)* | +0.042 ± 0.037 (p=0.258) | +0.026 ± 0.028 (p=0.353) |
| bge-m3 | +0.000 ± 0.033 (p=0.998) | -0.001 ± 0.032 (p=0.987) | -0.003 ± 0.038 (p=0.928) | -0.012 ± 0.030 (p=0.695) |
| arctic-embed2 | -0.023 ± 0.032 (p=0.480) | -0.022 ± 0.029 (p=0.449) | -0.033 ± 0.035 (p=0.356) | -0.034 ± 0.029 (p=0.264) |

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
