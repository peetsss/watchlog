import hashlib
from collections import deque
from collections.abc import Collection, Iterable, Sequence
from fractions import Fraction
from typing import Final
from uuid import UUID

from sqlalchemy import ColumnElement, case, false, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain.lobby import ideas as idea_rules
from app.domain.lobby import rules
from app.models.lobby import Lobby, LobbyIdea, LobbyParticipant
from app.models.movie import Movie
from app.services import recommendations
from app.services.retrieval import SearchFilters, search

NORMAL_FILL_MIN: Final[int] = 5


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
    seated_member_ids: Collection[int] = (),
    size: int = rules.POOL_SIZE,
    pool_config: recommendations.PoolConfig | None = None,
    model: str | None = None,
    model_digest: str | None = None,
    exclude_movie_ids: Collection[int] = (),
    use_group_taste: bool = True,
    use_member_taste: bool = True,
    pool_options: recommendations.PoolOptions | None = None,
) -> recommendations.PoolSelection:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    config = recommendations.coerce_pool_config(
        pool_config,
        embedding_model=model,
        embedding_model_digest=model_digest,
        pool_options=pool_options,
    )
    excluded = set(exclude_movie_ids)
    if group_id is not None:
        excluded |= await recommendations.group_lobby_excluded_movie_ids(db, group_id)
        taste_vector = None
        if config.model is not None and config.model_digest is not None:
            taste_vector = await _group_room_taste_vector(
                db,
                group_id,
                model=config.model,
                model_digest=config.model_digest,
                use_group_taste=use_group_taste,
                use_member_taste=use_member_taste,
            )
    else:
        member_ids = await recommendations.active_user_ids(db, seated_member_ids)
        excluded |= await recommendations.open_excluded_movie_ids(db, member_ids)
        taste_vector = None
        if use_member_taste and config.model is not None and config.model_digest is not None:
            member_vector = await recommendations.member_average_vector(
                db,
                member_ids,
                model=config.model,
                model_digest=config.model_digest,
            )
            taste_vector = recommendations.blend_taste_vectors(
                None,
                member_vector,
                use_group_taste=False,
                use_member_taste=True,
            )
    if taste_vector is not None and config.model is not None and config.model_digest is not None:
        selection = await select_taste_pool(
            db,
            taste_vector,
            exclude_movie_ids=excluded,
            size=size,
            model=config.model,
            model_digest=config.model_digest,
            pool_options=config.pool_options,
        )
        if selection is not None:
            return selection
    return await select_popular_pool(db, excluded, size, pool_options=config.pool_options)


def seated_user_ids(participants: Iterable[LobbyParticipant]) -> list[int]:
    return sorted({participant.user_id for participant in participants if participant.user_id is not None})


async def lobby_seated_member_ids(db: AsyncSession, lobby_id: UUID) -> list[int]:
    user_ids = await db.scalars(
        select(LobbyParticipant.user_id).where(
            LobbyParticipant.lobby_id == lobby_id,
            LobbyParticipant.user_id.is_not(None),
        )
    )
    return await recommendations.active_user_ids(db, [int(user_id) for user_id in user_ids if user_id is not None])


async def select_lobby_pool(
    db: AsyncSession,
    lobby: Lobby,
    *,
    participants: Sequence[LobbyParticipant] | None = None,
    size: int = rules.POOL_SIZE,
    pool_config: recommendations.PoolConfig | None = None,
    model: str | None = None,
    model_digest: str | None = None,
    pool_options: recommendations.PoolOptions | None = None,
) -> recommendations.PoolSelection:
    config = recommendations.coerce_pool_config(
        pool_config,
        embedding_model=model,
        embedding_model_digest=model_digest,
        pool_options=pool_options,
    )
    if lobby.group_id is not None:
        return await select_normal_pool(
            db,
            group_id=lobby.group_id,
            size=size,
            pool_config=config,
            use_group_taste=lobby.use_group_taste,
            use_member_taste=lobby.use_member_taste,
        )
    member_ids = (
        seated_user_ids(participants) if participants is not None else await lobby_seated_member_ids(db, lobby.id)
    )
    return await select_normal_pool(
        db,
        seated_member_ids=member_ids,
        size=size,
        pool_config=config,
        use_group_taste=False,
        use_member_taste=lobby.use_member_taste,
    )


async def rebuild_open_lobby_pool(
    db: AsyncSession,
    lobby: Lobby,
    participants: Sequence[LobbyParticipant],
    *,
    pool_config: recommendations.PoolConfig | None = None,
    model: str | None = None,
    model_digest: str | None = None,
    pool_options: recommendations.PoolOptions | None = None,
) -> recommendations.PoolSelection | None:
    if lobby.type != rules.OPEN_LOBBY or lobby.status != rules.READY:
        return None
    config = recommendations.coerce_pool_config(
        pool_config,
        embedding_model=model,
        embedding_model_digest=model_digest,
        pool_options=pool_options,
    )
    selection = await select_lobby_pool(
        db,
        lobby,
        participants=participants,
        pool_config=config,
    )
    lobby.pool = selection.movie_ids
    lobby.pool_strategy = selection.strategy
    return selection


def rebuild_open_lobby_pool_sync(
    session: Session,
    lobby: Lobby,
    participants: Sequence[LobbyParticipant],
    *,
    pool_config: recommendations.PoolConfig | None = None,
    model: str | None = None,
    model_digest: str | None = None,
    pool_options: recommendations.PoolOptions | None = None,
) -> recommendations.PoolSelection | None:
    if lobby.type != rules.OPEN_LOBBY or lobby.status != rules.READY:
        return None
    config = recommendations.sync_pool_config(
        pool_config,
        settings=get_settings,
        embedding_model=model,
        embedding_model_digest=model_digest,
        pool_options=pool_options,
    )
    selection = select_open_pool_sync(
        session,
        seated_member_ids=seated_user_ids(participants),
        pool_config=config,
        use_member_taste=lobby.use_member_taste,
    )
    lobby.pool = selection.movie_ids
    lobby.pool_strategy = selection.strategy
    return selection


def select_open_pool_sync(
    session: Session,
    *,
    seated_member_ids: Collection[int] = (),
    size: int = rules.POOL_SIZE,
    pool_config: recommendations.PoolConfig | None = None,
    model: str | None = None,
    model_digest: str | None = None,
    exclude_movie_ids: Collection[int] = (),
    use_member_taste: bool = True,
    pool_options: recommendations.PoolOptions | None = None,
) -> recommendations.PoolSelection:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    config = recommendations.sync_pool_config(
        pool_config,
        settings=get_settings,
        embedding_model=model,
        embedding_model_digest=model_digest,
        pool_options=pool_options,
    )
    member_ids = recommendations.active_user_ids_sync(session, seated_member_ids)
    excluded = set(exclude_movie_ids) | recommendations.open_excluded_movie_ids_sync(session, member_ids)
    taste_vector = _open_taste_vector_sync(
        session,
        member_ids,
        pool_config=config,
        use_member_taste=use_member_taste,
    )
    if taste_vector is not None and config.model is not None and config.model_digest is not None:
        selection = select_taste_pool_sync(
            session,
            taste_vector,
            exclude_movie_ids=excluded,
            size=size,
            model=config.model,
            model_digest=config.model_digest,
            pool_options=config.pool_options,
        )
        if selection is not None:
            return selection
    return select_popular_pool_sync(session, excluded, size, pool_options=config.pool_options)


def _open_taste_vector_sync(
    session: Session,
    member_ids: Sequence[int],
    *,
    pool_config: recommendations.PoolConfig,
    use_member_taste: bool,
) -> list[float] | None:
    if not use_member_taste or pool_config.model is None or pool_config.model_digest is None:
        return None
    member_vector = recommendations.member_average_vector_sync(
        session,
        member_ids,
        model=pool_config.model,
        model_digest=pool_config.model_digest,
    )
    return recommendations.blend_taste_vectors(
        None,
        member_vector,
        use_group_taste=False,
        use_member_taste=True,
    )


async def _group_room_taste_vector(
    db: AsyncSession,
    group_id: UUID,
    *,
    model: str,
    model_digest: str,
    use_group_taste: bool,
    use_member_taste: bool,
) -> list[float] | None:
    group_vector = (
        await recommendations.group_taste_vector(db, group_id, model=model, model_digest=model_digest)
        if use_group_taste
        else None
    )
    member_vector = None
    if use_member_taste:
        member_ids = await recommendations.active_group_member_ids(db, group_id)
        member_vector = await recommendations.member_average_vector(
            db,
            member_ids,
            model=model,
            model_digest=model_digest,
        )
    return recommendations.blend_taste_vectors(
        group_vector,
        member_vector,
        use_group_taste=use_group_taste,
        use_member_taste=use_member_taste,
    )


async def select_taste_pool(
    db: AsyncSession,
    taste_vector: Sequence[float] | None,
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    model: str,
    model_digest: str,
    pool_options: recommendations.PoolOptions = recommendations.DEFAULT_POOL_OPTIONS,
) -> recommendations.PoolSelection | None:
    if taste_vector is None:
        return None
    excluded = set(exclude_movie_ids)
    taste = await recommendations.rank_by_centroid(
        db,
        taste_vector,
        exclude_movie_ids=excluded,
        size=(size + 1) // 2,
        model=model,
        model_digest=model_digest,
        pool_options=pool_options,
    )
    if not taste:
        return None
    diverse = await recommendations.diverse_popular_pool(
        db,
        exclude_movie_ids=excluded | set(taste),
        size=size,
        pool_options=pool_options,
    )
    return _taste_selection(taste, diverse, size)


def select_taste_pool_sync(
    session: Session,
    taste_vector: Sequence[float] | None,
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    model: str,
    model_digest: str,
    pool_options: recommendations.PoolOptions = recommendations.DEFAULT_POOL_OPTIONS,
) -> recommendations.PoolSelection | None:
    if taste_vector is None:
        return None
    excluded = set(exclude_movie_ids)
    taste = recommendations.rank_by_centroid_sync(
        session,
        taste_vector,
        exclude_movie_ids=excluded,
        size=(size + 1) // 2,
        model=model,
        model_digest=model_digest,
        pool_options=pool_options,
    )
    if not taste:
        return None
    diverse = recommendations.diverse_popular_pool_sync(
        session,
        exclude_movie_ids=excluded | set(taste),
        size=size,
        pool_options=pool_options,
    )
    return _taste_selection(taste, diverse, size)


def _taste_selection(
    taste: Sequence[int],
    diverse: Sequence[int],
    size: int,
) -> recommendations.PoolSelection:
    return recommendations.PoolSelection(
        movie_ids=interleave(taste, diverse)[:size],
        strategy=rules.POOL_TASTE,
    )


async def select_idea_pool(
    db: AsyncSession,
    lobby: Lobby,
    *,
    pool_config: recommendations.PoolConfig | None = None,
    model: str | None = None,
    model_digest: str | None = None,
    size: int = rules.POOL_SIZE,
    pool_options: recommendations.PoolOptions | None = None,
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
    config = recommendations.coerce_pool_config(
        pool_config,
        embedding_model=model,
        embedding_model_digest=model_digest,
        pool_options=pool_options,
    )

    if lobby.group_id is not None:
        excluded = await recommendations.group_lobby_excluded_movie_ids(db, lobby.group_id)
        seated_member_ids: list[int] = []
    else:
        seated_member_ids = await lobby_seated_member_ids(db, lobby.id)
        excluded = await recommendations.open_excluded_movie_ids(db, seated_member_ids)
    title_ideas, filter_ideas = _group_ideas(ideas)
    idea_limit = max(size - NORMAL_FILL_MIN, 0)
    selected: list[int] = []
    for title, _ in _weighted_idea_order(title_ideas, lobby.id):
        if len(selected) >= idea_limit:
            break
        movie_id = await _resolve_title(
            db,
            title.value,
            excluded | set(selected),
            pool_options=config.pool_options,
        )
        if movie_id is not None:
            selected.append(movie_id)

    filter_slots = idea_limit - len(selected)
    if filter_slots > 0 and filter_ideas:
        selected.extend(
            await _weighted_filter_matches(
                db,
                filter_ideas,
                excluded | set(selected),
                filter_slots,
                lobby_id=lobby.id,
                pool_options=config.pool_options,
            )
        )

    fill_slots = size - len(selected)
    if fill_slots > 0:
        fill = await select_normal_pool(
            db,
            group_id=lobby.group_id,
            seated_member_ids=seated_member_ids,
            size=fill_slots,
            pool_config=config,
            exclude_movie_ids=excluded | set(selected),
            use_group_taste=lobby.use_group_taste if lobby.group_id is not None else False,
            use_member_taste=lobby.use_member_taste,
        )
        strategy = fill.strategy
        movie_ids = fill.movie_ids
    else:
        strategy = _empty_fill_strategy(lobby)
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


def _weighted_idea_order(
    ideas: Sequence[tuple[idea_rules.ParsedIdea, int]],
    lobby_id: UUID,
) -> list[tuple[idea_rules.ParsedIdea, int]]:
    ordered: list[tuple[idea_rules.ParsedIdea, int]] = []
    for weight in sorted({weight for _, weight in ideas}, reverse=True):
        group = [(idea, idea_weight) for idea, idea_weight in ideas if idea_weight == weight]
        group.sort(key=lambda item: hashlib.sha256(f"{lobby_id}:{item[0].normalized_value}".encode()).hexdigest())
        ordered.extend(group)
    return ordered


def _award_highest_averages(
    weights: Sequence[int],
    eligible: Sequence[int],
    seats: int,
    allocation: list[int],
) -> None:
    for _ in range(seats):
        best = max(eligible, key=lambda index: (Fraction(weights[index], allocation[index] + 1), -index))
        allocation[best] += 1


def _highest_averages_seats(weights: Sequence[int], eligible: Sequence[int], seats: int) -> list[int]:
    allocation = [0 for _ in weights]
    if seats > 0 and eligible:
        _award_highest_averages(weights, eligible, seats, allocation)
    return allocation


def _initial_quotas(weights: Sequence[int], eligible: Sequence[int], seats: int) -> list[int]:
    allocation = [0 for _ in weights]
    if seats <= 0 or not eligible:
        return allocation
    guaranteed = eligible[:seats]
    for index in guaranteed:
        allocation[index] = 1
    _award_highest_averages(weights, eligible, seats - len(guaranteed), allocation)
    return allocation


def _matched_total(
    conditions: Sequence[ColumnElement[bool]],
    values: Sequence[int],
) -> ColumnElement[int]:
    terms = [case((condition, value), else_=0) for condition, value in zip(conditions, values, strict=True)]
    total = terms[0]
    for term in terms[1:]:
        total = total + term
    return total


async def _filter_candidates(
    db: AsyncSession,
    filters: Sequence[tuple[idea_rules.ParsedIdea, int]],
    excluded: Collection[int],
    limit: int,
    *,
    pool_options: recommendations.PoolOptions,
) -> tuple[list[list[int]], list[tuple[int, tuple[int, ...]]]]:
    conditions = [_filter_condition(idea) for idea, _ in filters]
    weights = [weight for _, weight in filters]
    matched_count = _matched_total(conditions, [1 for _ in conditions])
    matched_weight = _matched_total(conditions, weights)
    if pool_options.deck_tier_enabled:
        mean_score = await recommendations.deck_tier_mean_score(db)
        eligibility = recommendations.deck_eligible_conditions()
        rank_order = (
            *recommendations.evergreen_order(mean_score, pool_options.external_blend_weight),
            Movie.id,
        )
    else:
        eligibility = (Movie.adult.is_(False),)
        rank_order = (func.coalesce(Movie.popularity, 0.0).desc(), Movie.id)
    base_conditions: list[ColumnElement[bool]] = [*eligibility]
    if excluded:
        base_conditions.append(Movie.id.not_in(excluded))
    single_lists: list[list[int]] = [[] for _ in filters]
    overlaps: dict[int, tuple[int, ...]] = {}
    for index, condition in enumerate(conditions):
        statement = (
            select(
                Movie.id,
                *(case((matched, true()), else_=false()) for matched in conditions),
            )
            .where(condition, *base_conditions)
            .order_by(matched_count.desc(), matched_weight.desc(), *rank_order)
            .limit(limit)
        )
        for row in (await db.execute(statement)).all():
            movie_id = int(row[0])
            matched = tuple(idea_index for idea_index, flag in enumerate(row[1:]) if flag)
            if len(matched) == 1:
                single_lists[index].append(movie_id)
            else:
                overlaps[movie_id] = matched
    ordered_overlaps: list[tuple[int, tuple[int, ...]]] = []
    if overlaps:
        rank_statement = select(Movie.id).where(Movie.id.in_(list(overlaps))).order_by(*rank_order)
        ranked_ids = list(await db.scalars(rank_statement))
        internal_index = {movie_id: index for index, movie_id in enumerate(ranked_ids)}
        ordered_overlaps = sorted(
            overlaps.items(),
            key=lambda item: (
                -len(item[1]),
                -sum(weights[idea_index] for idea_index in item[1]),
                internal_index[item[0]],
            ),
        )
    return single_lists, ordered_overlaps


class _MatchPicker:
    def __init__(self, single_lists: Sequence[Sequence[int]], limit: int) -> None:
        self.single_lists = single_lists
        self.limit = limit
        self.selected: set[int] = set()
        self.selected_overlaps: set[int] = set()
        self.single_selected: list[list[int]] = [[] for _ in single_lists]
        self.single_positions = [0 for _ in single_lists]

    def pick_overlaps(
        self,
        overlaps: Sequence[tuple[int, tuple[int, ...]]],
        quotas: Sequence[int],
    ) -> list[int]:
        remaining = list(quotas)
        for movie_id, matched in overlaps:
            if len(self.selected) >= self.limit:
                break
            if not any(remaining[index] > 0 for index in matched):
                continue
            self.selected.add(movie_id)
            self.selected_overlaps.add(movie_id)
            for index in matched:
                if remaining[index] > 0:
                    remaining[index] -= 1
        return remaining

    def pick_singles(self, quotas: Sequence[int]) -> None:
        for idea_index, count in enumerate(quotas):
            if count <= 0:
                continue
            idea_singles = self.single_lists[idea_index]
            position = self.single_positions[idea_index]
            taken = 0
            while position < len(idea_singles) and taken < count and len(self.selected) < self.limit:
                movie_id = idea_singles[position]
                position += 1
                self.selected.add(movie_id)
                self.single_selected[idea_index].append(movie_id)
                taken += 1
            self.single_positions[idea_index] = position

    def has_unused_single(self, idea_index: int) -> bool:
        return self.single_positions[idea_index] < len(self.single_lists[idea_index])

    def unused_overlaps(
        self,
        overlaps: Sequence[tuple[int, tuple[int, ...]]],
    ) -> list[tuple[int, tuple[int, ...]]]:
        return [(movie_id, matched) for movie_id, matched in overlaps if movie_id not in self.selected_overlaps]

    def deck(self, overlap_priority: dict[int, int]) -> list[int]:
        deck = sorted(self.selected_overlaps, key=lambda movie_id: overlap_priority[movie_id])
        queues = [deque(movie_ids) for movie_ids in self.single_selected]
        while any(queues):
            for queue in queues:
                if queue:
                    deck.append(queue.popleft())
        return deck[: self.limit]


async def _weighted_filter_matches(
    db: AsyncSession,
    filters: Collection[tuple[idea_rules.ParsedIdea, int]],
    excluded: Collection[int],
    limit: int,
    *,
    lobby_id: UUID,
    pool_options: recommendations.PoolOptions = recommendations.DEFAULT_POOL_OPTIONS,
) -> list[int]:
    if not filters or limit <= 0:
        return []
    ordered = _weighted_idea_order(list(filters), lobby_id)
    weights = [weight for _, weight in ordered]
    single_lists, overlaps = await _filter_candidates(
        db,
        ordered,
        excluded,
        limit,
        pool_options=pool_options,
    )
    if not overlaps and not any(single_lists):
        return []
    overlap_priority = {movie_id: index for index, (movie_id, _) in enumerate(overlaps)}
    matched_ideas = {index for index, movie_ids in enumerate(single_lists) if movie_ids}
    matched_ideas.update(idea_index for _, matched in overlaps for idea_index in matched)
    eligible = sorted(matched_ideas)
    picker = _MatchPicker(single_lists, limit)
    remaining_quota = picker.pick_overlaps(overlaps, _initial_quotas(weights, eligible, limit))
    picker.pick_singles(remaining_quota)

    while len(picker.selected) < limit:
        unused_overlaps = picker.unused_overlaps(overlaps)
        eligible_extra = [
            idea_index
            for idea_index in range(len(ordered))
            if picker.has_unused_single(idea_index) or any(idea_index in matched for _, matched in unused_overlaps)
        ]
        if not eligible_extra:
            break
        previously_selected = len(picker.selected)
        extra_quota = picker.pick_overlaps(
            unused_overlaps,
            _highest_averages_seats(weights, eligible_extra, limit - len(picker.selected)),
        )
        picker.pick_singles(extra_quota)
        if len(picker.selected) == previously_selected:
            break
    return picker.deck(overlap_priority)


def _filter_condition(idea: idea_rules.ParsedIdea) -> ColumnElement[bool]:
    if idea.kind == idea_rules.GENRE:
        return Movie.genres_arr.contains([idea.value])
    start, end = idea_rules.decade_bounds(idea.normalized_value)
    return Movie.release_year.between(start, end)


async def _resolve_title(
    db: AsyncSession,
    value: str,
    excluded: Collection[int],
    *,
    pool_options: recommendations.PoolOptions = recommendations.DEFAULT_POOL_OPTIONS,
) -> int | None:
    exact = select(Movie.id).where(func.lower(Movie.title) == value.casefold())
    if pool_options.deck_tier_enabled:
        exact = exact.where(Movie.media_type == "movie")
    eligible = exact.where(Movie.adult.is_(False))
    if excluded:
        eligible = eligible.where(Movie.id.not_in(excluded))
    eligible_id = await db.scalar(eligible.order_by(func.coalesce(Movie.popularity, 0.0).desc(), Movie.id).limit(1))
    if eligible_id is not None:
        return int(eligible_id)
    if await db.scalar(exact.limit(1)) is not None:
        return None
    hits = await search(
        db,
        value,
        SearchFilters(
            media_type="movie" if pool_options.deck_tier_enabled else "all",
            exclude_movie_ids=tuple(sorted(excluded)),
        ),
        strategy="lexical",
        limit=5,
    )
    return hits[0].movie.id if hits else None


def _empty_fill_strategy(lobby: Lobby) -> str:
    return rules.POOL_TASTE if lobby.pool_strategy == rules.POOL_TASTE else rules.POOL_POPULAR


async def select_popular_pool(
    db: AsyncSession,
    excluded: Collection[int],
    size: int,
    *,
    pool_options: recommendations.PoolOptions = recommendations.DEFAULT_POOL_OPTIONS,
) -> recommendations.PoolSelection:
    movie_ids = await recommendations.diverse_popular_pool(
        db,
        exclude_movie_ids=excluded,
        size=size,
        pool_options=pool_options,
    )
    return recommendations.PoolSelection(movie_ids=movie_ids, strategy=rules.POOL_POPULAR)


def select_popular_pool_sync(
    session: Session,
    excluded: Collection[int],
    size: int,
    *,
    pool_options: recommendations.PoolOptions = recommendations.DEFAULT_POOL_OPTIONS,
) -> recommendations.PoolSelection:
    movie_ids = recommendations.diverse_popular_pool_sync(
        session,
        exclude_movie_ids=excluded,
        size=size,
        pool_options=pool_options,
    )
    return recommendations.PoolSelection(movie_ids=movie_ids, strategy=rules.POOL_POPULAR)
