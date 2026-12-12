from collections.abc import Collection, Iterable
from typing import Final
from uuid import UUID

from sqlalchemy import ColumnElement, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import ideas as idea_rules
from app.domain.lobby import rules
from app.models.lobby import Lobby, LobbyIdea
from app.models.movie import Movie
from app.services import recommendations
from app.services.retrieval import SearchFilters, search

IDEA_MATCH_LIMIT: Final[int] = max(rules.FINALIST_COUNT // 2, 1)


def interleave(first: Collection[int], second: Collection[int]) -> list[int]:
    left = list(first)
    right = list(second)
    merged: list[int] = []
    for index in range(max(len(left), len(right))):
        if index < len(left):
            merged.append(left[index])
        if index < len(right):
            merged.append(right[index])
    return merged


async def select_normal_pool(
    db: AsyncSession,
    *,
    group_id: UUID | None = None,
    size: int = rules.POOL_SIZE,
    model: str | None = None,
    model_digest: str | None = None,
    exclude_movie_ids: Collection[int] = (),
) -> recommendations.PoolSelection:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    excluded = set(exclude_movie_ids)
    if group_id is not None:
        excluded |= await recommendations.watched_movie_ids(db, group_id)
    if group_id is None or model is None or model_digest is None:
        return await _popular_selection(db, excluded, size)

    centroid = await recommendations.taste_centroid(db, group_id, model=model, model_digest=model_digest)
    if centroid is None:
        return await _popular_selection(db, excluded, size)

    taste = await recommendations.rank_by_centroid(
        db,
        centroid,
        exclude_movie_ids=excluded,
        size=(size + 1) // 2,
        model=model,
        model_digest=model_digest,
    )
    if not taste:
        return await _popular_selection(db, excluded, size)
    diverse = await recommendations.diverse_popular_pool(
        db,
        exclude_movie_ids=excluded | set(taste),
        size=size,
    )
    movie_ids = interleave(taste, diverse)[:size]
    return recommendations.PoolSelection(movie_ids=movie_ids, strategy=rules.POOL_TASTE)


async def select_idea_pool(
    db: AsyncSession,
    lobby: Lobby,
    *,
    model: str | None = None,
    model_digest: str | None = None,
    size: int = rules.POOL_SIZE,
) -> recommendations.PoolSelection | None:
    ideas = list(
        await db.scalars(
            select(LobbyIdea)
            .where(LobbyIdea.lobby_id == lobby.id)
            .order_by(LobbyIdea.position, LobbyIdea.created_at, LobbyIdea.id)
        )
    )
    if not ideas:
        return None
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")

    excluded = await recommendations.watched_movie_ids(db, lobby.group_id) if lobby.group_id is not None else set()
    title_ideas, filter_ideas = _group_ideas(ideas)
    selected: list[int] = []
    for title, _ in title_ideas:
        movie_id = await _resolve_title(db, title.value, excluded | set(selected))
        if movie_id is not None:
            selected.append(movie_id)

    match_slots = max(IDEA_MATCH_LIMIT - len(selected), 0)
    selected.extend(await _weighted_filter_matches(db, filter_ideas, excluded | set(selected), match_slots))
    selected = selected[:size]

    fill_slots = size - len(selected)
    if fill_slots > 0:
        fill = await select_normal_pool(
            db,
            group_id=lobby.group_id,
            size=fill_slots,
            model=model,
            model_digest=model_digest,
            exclude_movie_ids=excluded | set(selected),
        )
        strategy = fill.strategy
        movie_ids = fill.movie_ids
    else:
        strategy = await _empty_fill_strategy(db, lobby, model, model_digest)
        movie_ids = []
    return recommendations.PoolSelection(
        movie_ids=list(dict.fromkeys(selected + movie_ids))[:size],
        strategy=strategy,
    )


def _group_ideas(
    ideas: Iterable[LobbyIdea],
) -> tuple[list[tuple[idea_rules.ParsedIdea, int]], list[tuple[idea_rules.ParsedIdea, int]]]:
    cloud = idea_rules.aggregate_cloud(
        (idea.kind, idea.value, idea.normalized_value, idea.participant_id) for idea in ideas
    )
    ordered = sorted(
        ((idea_rules.ParsedIdea(idea.kind, idea.label, idea.normalized_value), idea.count) for idea in cloud),
        key=lambda item: (-item[1], item[0].value.casefold(), item[0].normalized_value),
    )
    titles = [(parsed, weight) for parsed, weight in ordered if parsed.kind == idea_rules.TITLE]
    filters = [(parsed, weight) for parsed, weight in ordered if parsed.kind != idea_rules.TITLE]
    return titles, filters


async def _weighted_filter_matches(
    db: AsyncSession,
    filters: Collection[tuple[idea_rules.ParsedIdea, int]],
    excluded: Collection[int],
    limit: int,
) -> list[int]:
    if not filters or limit <= 0:
        return []
    conditions: list[ColumnElement[bool]] = []
    score: ColumnElement[int] | None = None
    for idea, weight in filters:
        condition = _filter_condition(idea)
        conditions.append(condition)
        term = case((condition, weight), else_=0)
        score = term if score is None else score + term
    if score is None:
        return []
    statement = (
        select(Movie.id)
        .where(or_(*conditions), Movie.adult.is_(False))
        .order_by(score.desc(), func.coalesce(Movie.popularity, 0.0).desc(), Movie.id)
        .limit(limit)
    )
    if excluded:
        statement = statement.where(Movie.id.not_in(excluded))
    return list(await db.scalars(statement))


def _filter_condition(idea: idea_rules.ParsedIdea) -> ColumnElement[bool]:
    if idea.kind == idea_rules.GENRE:
        return Movie.genres_arr.contains([idea.value])
    start, end = idea_rules.decade_bounds(idea.normalized_value)
    return Movie.release_year.between(start, end)


async def _resolve_title(db: AsyncSession, value: str, excluded: Collection[int]) -> int | None:
    statement = (
        select(Movie.id)
        .where(
            func.lower(Movie.title) == value.casefold(),
            Movie.adult.is_(False),
        )
        .order_by(func.coalesce(Movie.popularity, 0.0).desc(), Movie.id)
        .limit(1)
    )
    if excluded:
        statement = statement.where(Movie.id.not_in(excluded))
    exact = await db.scalar(statement)
    if exact is not None:
        return int(exact)
    hits = await search(
        db,
        value,
        SearchFilters(exclude_movie_ids=tuple(sorted(excluded))),
        strategy="lexical",
        limit=5,
    )
    return hits[0].movie.id if hits else None


async def _empty_fill_strategy(
    db: AsyncSession,
    lobby: Lobby,
    model: str | None,
    model_digest: str | None,
) -> str:
    if lobby.group_id is None or model is None or model_digest is None:
        return rules.POOL_POPULAR
    centroid = await recommendations.taste_centroid(db, lobby.group_id, model=model, model_digest=model_digest)
    return rules.POOL_TASTE if centroid is not None else rules.POOL_POPULAR


async def _popular_selection(
    db: AsyncSession,
    excluded: Collection[int],
    size: int,
) -> recommendations.PoolSelection:
    movie_ids = await recommendations.diverse_popular_pool(db, exclude_movie_ids=excluded, size=size)
    return recommendations.PoolSelection(movie_ids=movie_ids, strategy=rules.POOL_POPULAR)
