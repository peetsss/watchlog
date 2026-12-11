from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.domain.lobby.exceptions import InvalidActionError
from app.models.group import Group
from app.services import recommendations


def validate_pool_request(
    strategy: str,
    group: Group | None,
    model: str | None,
    model_digest: str | None,
) -> None:
    if strategy not in rules.REQUESTED_POOL_STRATEGIES:
        raise ValueError(f"Unsupported pool strategy: {strategy}")
    if strategy == rules.POOL_TASTE and group is None:
        raise InvalidActionError("Taste picks require a group.")
    if strategy == rules.POOL_TASTE and (model is None or model_digest is None):
        raise ValueError("Taste pools require an embedding model and digest")


async def select_pool(
    db: AsyncSession,
    group: Group | None = None,
    size: int = rules.POOL_SIZE,
    *,
    strategy: str = rules.POOL_RANDOM,
    model: str | None = None,
    model_digest: str | None = None,
) -> recommendations.PoolSelection:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    validate_pool_request(strategy, group, model, model_digest)

    excluded = await recommendations.watched_movie_ids(db, group.id) if group is not None else set()
    if strategy == rules.POOL_RANDOM:
        return recommendations.PoolSelection(
            movie_ids=await recommendations.random_pool(db, exclude_movie_ids=excluded, size=size),
            strategy=rules.POOL_RANDOM,
        )
    taste_group = cast(Group, group)
    taste_model = cast(str, model)
    taste_model_digest = cast(str, model_digest)

    centroid = await recommendations.taste_centroid(
        db,
        taste_group.id,
        model=taste_model,
        model_digest=taste_model_digest,
    )
    if centroid is None:
        return recommendations.PoolSelection(
            movie_ids=await recommendations.diverse_popular_pool(db, exclude_movie_ids=excluded, size=size),
            strategy=rules.POOL_POPULAR,
        )

    movie_ids = await recommendations.rank_by_centroid(
        db,
        centroid,
        exclude_movie_ids=excluded,
        size=size,
        model=taste_model,
        model_digest=taste_model_digest,
    )
    if len(movie_ids) < size:
        movie_ids.extend(
            await recommendations.diverse_popular_pool(
                db,
                exclude_movie_ids=excluded | set(movie_ids),
                size=size - len(movie_ids),
            )
        )
    return recommendations.PoolSelection(movie_ids=movie_ids, strategy=rules.POOL_TASTE)
