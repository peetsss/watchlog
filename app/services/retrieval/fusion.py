from collections.abc import Sequence
from typing import Final

RRF_K: Final[int] = 60


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[int]],
    k: int = RRF_K,
) -> list[tuple[int, float]]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, movie_id in enumerate(ranking, start=1):
            scores[movie_id] = scores.get(movie_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))
