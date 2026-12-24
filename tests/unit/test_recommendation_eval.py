import json
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.embedding import MovieEmbedding
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services.embeddings import EMBED_DIMENSIONS
from app.services.recommendations import HNSW_MIN_DEPTH
from scripts.eval_recommendations import (
    MEMBER_TOP_AFFINITIES,
    STRATEGIES,
    EvaluationCase,
    GroupMemberMetrics,
    StrategyResult,
    build_group_cases,
    build_synthetic_cases,
    evaluate,
    load_group_member_metrics,
    pool_member_metrics,
    select_cases,
    validate_evaluation_data,
    write_report,
)
from scripts.eval_recommendations import (
    main as eval_main,
)
from scripts.seed_recommendation_eval import _seed
from scripts.seed_recommendation_eval import main as seed_main


def _axis_vector(index: int) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    vector[index] = 1.0
    return vector


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


async def _join(db: AsyncSession, group: Group, user: User) -> None:
    db.add(GroupMembership(group_id=group.id, user_id=user.id))
    await db.flush()


async def test_build_group_cases_holds_out_each_signal(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    movies = [Movie(tmdb_id=700 + index, title=f"Film {index}", media_type="movie") for index in range(3)]
    db_session.add_all(movies)
    await db_session.flush()
    for index, movie in enumerate(movies):
        group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
        db_session.add(group_movie)
        await db_session.flush()
        db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=8))
        db_session.add(
            MovieEmbedding(
                movie_id=movie.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_axis_vector(index),
            )
        )
    scored_up_next = Movie(tmdb_id=709, title="Scored up next", media_type="movie")
    db_session.add(scored_up_next)
    await db_session.flush()
    db_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=scored_up_next.id, status="up_next"),
            PersonalEntry(user_id=user.id, movie_id=scored_up_next.id, status="watched", score=6),
        ]
    )
    await db_session.flush()

    cases = await build_group_cases(db_session, test_settings, min_signals=2)

    assert len(cases) == 3
    for case in cases:
        assert case.held_out_movie_id not in case.signal_movie_ids
        assert len(case.signal_movie_ids) == 2
        assert case.held_out_movie_id not in case.excluded_movie_ids
        assert set(case.signal_movie_ids) <= case.excluded_movie_ids
        assert scored_up_next.id in case.excluded_movie_ids


async def test_build_group_cases_skips_groups_with_fewer_than_two_signals(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    movie = Movie(tmdb_id=710, title="Only film", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    db_session.add(group_movie)
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=9))
    await db_session.flush()

    assert await build_group_cases(db_session, test_settings, min_signals=2) == []


async def test_build_group_cases_skips_signals_without_embeddings(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    movies = [Movie(tmdb_id=711 + index, title=f"Film {index}", media_type="movie") for index in range(2)]
    db_session.add_all(movies)
    await db_session.flush()
    for movie in movies:
        group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
        db_session.add(group_movie)
        await db_session.flush()
        db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=9))
    await db_session.flush()

    assert await build_group_cases(db_session, test_settings, min_signals=2) == []


async def test_build_synthetic_cases_samples_embedded_neighbours(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    movies = [Movie(tmdb_id=720 + index, title=f"Film {index}", media_type="movie") for index in range(3)]
    db_session.add_all(movies)
    await db_session.flush()
    for index, movie in enumerate(movies):
        db_session.add(
            MovieEmbedding(
                movie_id=movie.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_axis_vector(index),
            )
        )
    await db_session.flush()

    cases = await build_synthetic_cases(
        db_session,
        test_settings,
        group_count=1,
        likes=2,
        seed=1,
    )
    repeated = await build_synthetic_cases(
        db_session,
        test_settings,
        group_count=1,
        likes=2,
        seed=1,
    )

    assert len(cases) == 2
    assert cases == repeated
    held_out = {case.held_out_movie_id for case in cases}
    assert held_out <= {movie.id for movie in movies}
    assert len(held_out) == 2
    for case in cases:
        assert len(case.signal_movie_ids) == 1
        assert case.held_out_movie_id not in case.signal_movie_ids
        assert case.excluded_movie_ids == frozenset()


async def test_evaluate_reports_every_strategy_and_repeats_the_seed(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    first = Movie(
        tmdb_id=730,
        title="First",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        tmdb_score=8.0,
        vote_count=1000,
    )
    second = Movie(
        tmdb_id=731,
        title="Second",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        tmdb_score=8.0,
        vote_count=1000,
    )
    near = Movie(
        tmdb_id=732,
        title="Near",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        tmdb_score=7.0,
        vote_count=1000,
        popularity=10,
        genres="Comedy",
    )
    farther = Movie(
        tmdb_id=733,
        title="Farther",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        tmdb_score=7.0,
        vote_count=1000,
        popularity=100,
        genres="Drama",
    )
    third = Movie(
        tmdb_id=734,
        title="Third",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        tmdb_score=7.0,
        vote_count=1000,
        popularity=90,
        genres="Drama",
    )
    db_session.add_all([first, second, near, farther, third])
    await db_session.flush()
    for movie, score in ((first, 9), (second, 8)):
        group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
        db_session.add(group_movie)
        await db_session.flush()
        db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=score))
    vectors = {
        first.id: _vector(1.0, 0.0),
        second.id: _vector(0.9, 0.1),
        near.id: _vector(0.8, 0.2),
        farther.id: _vector(0.7, 0.3),
        third.id: _vector(0.6, 0.4),
    }
    for movie_id, vector in vectors.items():
        db_session.add(
            MovieEmbedding(
                movie_id=movie_id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=vector,
            )
        )
    await db_session.flush()
    cases = await build_group_cases(db_session, test_settings, min_signals=2)

    first_run = await evaluate(
        db_session,
        cases,
        test_settings,
        limit=2,
        random_trials=2,
        seed=7,
    )
    second_run = await evaluate(
        db_session,
        cases,
        test_settings,
        limit=2,
        random_trials=2,
        seed=7,
    )

    assert set(first_run) == {"taste", "popularity", "fallback", "evergreen", "blended", "random"}
    assert first_run["taste"].hit_rate == 1.0
    for strategy in ("taste", "popularity", "fallback", "evergreen", "blended"):
        assert len(first_run[strategy].hits) == len(cases)
    assert len(first_run["random"].hits) == len(cases) * 2
    assert len(first_run["random"].repeat_overlaps) == len(cases) - 1
    assert first_run["random"].repeat_overlaps == second_run["random"].repeat_overlaps
    assert first_run["popularity"].mean_diversity == pytest.approx(0.0)
    assert first_run["fallback"].mean_diversity == pytest.approx(1.0)
    assert first_run["random"].hits == second_run["random"].hits
    assert first_run["random"].diversity == second_run["random"].diversity
    for strategy in ("taste", "popularity", "fallback", "evergreen", "blended"):
        assert first_run[strategy].leakage_count == 0


async def test_seed_reset_is_deterministic(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    await _seed(db_session, test_settings)
    first_movies = [
        tuple(row)
        for row in await db_session.execute(
            select(Movie.id, Movie.tmdb_id, Movie.title)
            .where(Movie.imdb_id.like("eval-synthetic-%"))
            .order_by(Movie.id)
        )
    ]
    first_groups = list(await db_session.scalars(select(Group.name).order_by(Group.name)))
    first_likes = [
        tuple(row)
        for row in await db_session.execute(
            select(Group.name, Movie.title, PersonalEntry.score)
            .join(GroupMembership, GroupMembership.group_id == Group.id)
            .join(GroupMovie, GroupMovie.group_id == Group.id)
            .join(Movie, Movie.id == GroupMovie.movie_id)
            .join(
                PersonalEntry,
                and_(
                    PersonalEntry.user_id == GroupMembership.user_id,
                    PersonalEntry.movie_id == GroupMovie.movie_id,
                ),
            )
            .where(Group.name.like("Eval %"))
            .order_by(Group.name, Movie.title)
        )
    ]

    await _seed(db_session, test_settings)
    second_movies = [
        tuple(row)
        for row in await db_session.execute(
            select(Movie.id, Movie.tmdb_id, Movie.title)
            .where(Movie.imdb_id.like("eval-synthetic-%"))
            .order_by(Movie.id)
        )
    ]
    second_groups = list(await db_session.scalars(select(Group.name).order_by(Group.name)))
    second_likes = [
        tuple(row)
        for row in await db_session.execute(
            select(Group.name, Movie.title, PersonalEntry.score)
            .join(GroupMembership, GroupMembership.group_id == Group.id)
            .join(GroupMovie, GroupMovie.group_id == Group.id)
            .join(Movie, Movie.id == GroupMovie.movie_id)
            .join(
                PersonalEntry,
                and_(
                    PersonalEntry.user_id == GroupMembership.user_id,
                    PersonalEntry.movie_id == GroupMovie.movie_id,
                ),
            )
            .where(Group.name.like("Eval %"))
            .order_by(Group.name, Movie.title)
        )
    ]

    assert first_movies == second_movies
    assert first_groups == second_groups
    assert first_likes == second_likes
    assert len(first_movies) == 96
    assert len(first_groups) == 16


async def test_seed_reset_truncates_unrelated_rows(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    db_session.add_all(
        [
            Group(name="Real Club"),
            User(username="real-user", email="real@example.com", password_hash="unused"),
            Movie(tmdb_id=123, title="Real film", media_type="movie"),
        ]
    )
    await db_session.commit()

    await _seed(db_session, test_settings)

    assert await db_session.scalar(select(func.count()).select_from(Group).where(Group.name == "Real Club")) == 0
    assert await db_session.scalar(select(func.count()).select_from(User).where(User.username == "real-user")) == 0
    assert await db_session.scalar(select(func.count()).select_from(Movie).where(Movie.tmdb_id == 123)) == 0


async def test_seed_requires_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["seed_recommendation_eval.py"])

    with pytest.raises(SystemExit):
        await seed_main()


def test_write_report_lists_every_strategy(tmp_path: Path) -> None:
    case = EvaluationCase(
        group_id=uuid4(),
        held_out_movie_id=1,
        signal_movie_ids=(2,),
        excluded_movie_ids=frozenset(),
    )
    results = {strategy: StrategyResult() for strategy in STRATEGIES}
    results["taste"].add(1, [1], [["Drama"]])

    write_report(tmp_path, source="groups", cases=[case], results=results, limit=25, blend_weight=0.0)

    markdown = (tmp_path / "report.md").read_text(encoding="utf-8")
    payload = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    for strategy in STRATEGIES:
        assert f"| {strategy} |" in markdown
        assert strategy in payload["results"]
        assert {"hit_rate", "genre_diversity", "member_coverage", "fairness", "repeat_overlap", "leakage_count"} <= set(
            payload["results"][strategy]
        )
    assert payload["cases"] == 1
    assert payload["limit"] == 25
    assert "member coverage" in markdown
    assert "repeat overlap" in markdown
    assert "leakage" in markdown


async def test_select_cases_falls_back_to_synthetic(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    case = EvaluationCase(
        group_id=uuid4(),
        held_out_movie_id=1,
        signal_movie_ids=(2,),
        excluded_movie_ids=frozenset(),
    )

    async def no_groups(session: object, settings: object, min_signals: int) -> list[EvaluationCase]:
        return []

    async def synthetic_cases(
        session: object,
        settings: object,
        *,
        group_count: int,
        likes: int,
        seed: int,
    ) -> list[EvaluationCase]:
        return [case]

    monkeypatch.setattr("scripts.eval_recommendations.build_group_cases", no_groups)
    monkeypatch.setattr("scripts.eval_recommendations.build_synthetic_cases", synthetic_cases)

    source, cases = await select_cases(
        None,
        test_settings,
        source="auto",
        min_signals=2,
        synthetic_groups=1,
        synthetic_likes=2,
        seed=1,
    )

    assert source == "synthetic"
    assert cases == [case]


async def test_select_cases_keeps_real_groups(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    case = EvaluationCase(
        group_id=uuid4(),
        held_out_movie_id=1,
        signal_movie_ids=(2,),
        excluded_movie_ids=frozenset(),
    )

    async def groups(session: object, settings: object, min_signals: int) -> list[EvaluationCase]:
        return [case]

    async def synthetic_cases(*args: object, **kwargs: object) -> list[EvaluationCase]:
        raise AssertionError("synthetic cases must not run")

    monkeypatch.setattr("scripts.eval_recommendations.build_group_cases", groups)
    monkeypatch.setattr("scripts.eval_recommendations.build_synthetic_cases", synthetic_cases)

    source, cases = await select_cases(
        None,
        test_settings,
        source="auto",
        min_signals=2,
        synthetic_groups=1,
        synthetic_likes=2,
        seed=1,
    )

    assert source == "groups"
    assert cases == [case]


async def test_select_cases_does_not_synthesize_for_groups_source(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    async def no_groups(session: object, settings: object, min_signals: int) -> list[EvaluationCase]:
        return []

    async def synthetic_cases(*args: object, **kwargs: object) -> list[EvaluationCase]:
        raise AssertionError("synthetic cases must not run")

    monkeypatch.setattr("scripts.eval_recommendations.build_group_cases", no_groups)
    monkeypatch.setattr("scripts.eval_recommendations.build_synthetic_cases", synthetic_cases)

    source, cases = await select_cases(
        None,
        test_settings,
        source="groups",
        min_signals=2,
        synthetic_groups=1,
        synthetic_likes=2,
        seed=1,
    )

    assert source == "groups"
    assert cases == []


def test_strategy_result_reports_hit_rate_and_diversity() -> None:
    result = StrategyResult()
    result.add(1, [1, 2], [["Drama"], ["Comedy"]])
    result.add(3, [2], [["Drama"]])

    assert result.hit_rate == pytest.approx(0.5)
    assert result.mean_diversity == pytest.approx(0.5)


def test_strategy_result_tracks_coverage_fairness_overlap_and_leakage() -> None:
    result = StrategyResult()
    group_id = uuid4()
    result.add(
        1,
        [1, 2],
        [["Drama"], ["Comedy"]],
        group_id=group_id,
        leakage=1,
        member_coverage=0.5,
        fairness=0.75,
    )
    result.add(
        3,
        [2, 3],
        [["Drama"], ["Drama"]],
        group_id=group_id,
        leakage=0,
        member_coverage=1.0,
        fairness=0.95,
    )

    assert result.mean_member_coverage == pytest.approx(0.75)
    assert result.mean_fairness == pytest.approx(0.85)
    assert result.mean_repeat_overlap == pytest.approx(1 / 3)
    assert result.leakage_count == 1


def _deck_movie(
    tmdb_id: int,
    title: str,
    *,
    status: str | None = "Released",
    poster_path: str | None = "/p.jpg",
    tmdb_score: float | None = 7.0,
    vote_count: int | None = 1000,
    external_score: float | None = None,
    popularity: float | None = None,
) -> Movie:
    return Movie(
        tmdb_id=tmdb_id,
        title=title,
        media_type="movie",
        status=status,
        poster_path=poster_path,
        adult=False,
        vote_count=vote_count,
        tmdb_score=tmdb_score,
        external_score=external_score,
        popularity=popularity,
    )


def _embedded(movie_id: int, test_settings: Settings, vector: list[float]) -> MovieEmbedding:
    return MovieEmbedding(
        movie_id=movie_id,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
        dimensions=EMBED_DIMENSIONS,
        source_digest="test",
        embedding=vector,
    )


async def test_validate_evaluation_data_fails_loudly_on_missing_inputs(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    with pytest.raises(ValueError, match="embeddings"):
        await validate_evaluation_data(db_session, test_settings, blend_weight=0.0)

    unembedded = _deck_movie(900, "Unembedded", status=None, poster_path=None, tmdb_score=None, vote_count=None)
    db_session.add(unembedded)
    await db_session.flush()
    db_session.add(_embedded(unembedded.id, test_settings, _axis_vector(0)))
    await db_session.flush()
    with pytest.raises(ValueError, match="ranking signals"):
        await validate_evaluation_data(db_session, test_settings, blend_weight=0.0)

    eligible = _deck_movie(901, "Eligible")
    db_session.add(eligible)
    await db_session.flush()
    await validate_evaluation_data(db_session, test_settings, blend_weight=0.0)
    with pytest.raises(ValueError, match="external scores"):
        await validate_evaluation_data(db_session, test_settings, blend_weight=0.5)

    eligible.external_score = 7.5
    await db_session.flush()
    await validate_evaluation_data(db_session, test_settings, blend_weight=0.5)


async def test_evaluate_fails_loudly_when_case_signals_are_not_embedded(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    embedded_movie = _deck_movie(902, "Embedded")
    unembedded_signal = _deck_movie(903, "Unembedded signal")
    db_session.add_all([embedded_movie, unembedded_signal])
    await db_session.flush()
    db_session.add(_embedded(embedded_movie.id, test_settings, _axis_vector(0)))
    await db_session.flush()
    for signal_ids in ((unembedded_signal.id,), (embedded_movie.id, unembedded_signal.id)):
        case = EvaluationCase(
            group_id=uuid4(),
            held_out_movie_id=embedded_movie.id,
            signal_movie_ids=signal_ids,
            excluded_movie_ids=frozenset(),
        )

        with pytest.raises(ValueError, match="missing embeddings"):
            await evaluate(db_session, [case], test_settings, limit=2, random_trials=1, seed=1)


async def test_evaluate_blended_strategy_honours_blend_weight(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    evergreen_leader = _deck_movie(910, "Evergreen", tmdb_score=9.0, external_score=4.0)
    external_leader = _deck_movie(911, "External", tmdb_score=7.0, external_score=10.0)
    signal = _deck_movie(912, "Signal", tmdb_score=8.0)
    db_session.add_all([evergreen_leader, external_leader, signal])
    await db_session.flush()
    for movie, vector in (
        (evergreen_leader, _axis_vector(0)),
        (external_leader, _axis_vector(1)),
        (signal, _axis_vector(2)),
    ):
        db_session.add(_embedded(movie.id, test_settings, vector))
    await db_session.flush()
    case = EvaluationCase(
        group_id=uuid4(),
        held_out_movie_id=external_leader.id,
        signal_movie_ids=(signal.id,),
        excluded_movie_ids=frozenset(),
    )

    pure_evergreen = await evaluate(
        db_session, [case], test_settings, limit=1, random_trials=1, seed=1, blend_weight=0.0
    )
    pure_external = await evaluate(
        db_session, [case], test_settings, limit=1, random_trials=1, seed=1, blend_weight=1.0
    )

    assert pure_evergreen["blended"].hits == [False]
    assert pure_external["blended"].hits == [True]
    assert pure_evergreen["evergreen"].hits == [False]
    assert pure_external["evergreen"].hits == [False]

    weighted_settings = test_settings.model_copy(update={"external_blend_weight": 1.0})
    defaulted = await evaluate(db_session, [case], weighted_settings, limit=1, random_trials=1, seed=1)
    assert defaulted["blended"].hits == [True]
    with pytest.raises(ValueError, match="blend_weight must be between 0 and 1"):
        await evaluate(db_session, [case], test_settings, limit=1, random_trials=1, seed=1, blend_weight=1.5)


async def test_evaluate_validates_corpus_before_running(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    case = EvaluationCase(
        group_id=uuid4(),
        held_out_movie_id=1,
        signal_movie_ids=(2,),
        excluded_movie_ids=frozenset(),
    )

    with pytest.raises(ValueError, match="evaluation requires movie embeddings"):
        await evaluate(db_session, [case], test_settings, limit=1, random_trials=1, seed=1)

    unembedded = _deck_movie(944, "Unembedded", status=None, poster_path=None, tmdb_score=None, vote_count=None)
    db_session.add(unembedded)
    await db_session.flush()
    db_session.add(_embedded(unembedded.id, test_settings, _axis_vector(0)))
    await db_session.flush()
    with pytest.raises(ValueError, match="ranking signals"):
        await evaluate(db_session, [case], test_settings, limit=1, random_trials=1, seed=1)

    eligible = _deck_movie(945, "Eligible")
    db_session.add(eligible)
    await db_session.flush()
    db_session.add(_embedded(eligible.id, test_settings, _axis_vector(1)))
    await db_session.flush()
    with pytest.raises(ValueError, match="external scores"):
        await evaluate(db_session, [case], test_settings, limit=1, random_trials=1, seed=1, blend_weight=0.5)


async def test_load_group_member_metrics_returns_none_without_active_positive_scores(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="No Signals Club")
    user = User(username="low-only", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    movie = _deck_movie(946, "Low Rated")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(_embedded(movie.id, test_settings, _axis_vector(0)))
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    db_session.add(group_movie)
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=4))
    await db_session.flush()

    assert await load_group_member_metrics(db_session, test_settings, group.id) is None


async def test_evaluate_reports_member_coverage_fairness_and_repeat_overlap(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Fairness Club")
    first_member = User(username="member-one", password_hash="unused")
    second_member = User(username="member-two", password_hash="unused")
    db_session.add_all([group, first_member, second_member])
    await db_session.flush()
    await _join(db_session, group, first_member)
    await _join(db_session, group, second_member)
    first = _deck_movie(920, "First")
    second = _deck_movie(921, "Second")
    third = _deck_movie(922, "Third")
    db_session.add_all([first, second, third])
    await db_session.flush()
    for movie, vector in ((first, _vector(1.0, 0.0)), (second, _vector(0.0, 1.0)), (third, _vector(1.0, 0.0))):
        db_session.add(_embedded(movie.id, test_settings, vector))
    first_group_movie = GroupMovie(group_id=group.id, movie_id=first.id, status="watched")
    second_group_movie = GroupMovie(group_id=group.id, movie_id=second.id, status="watched")
    db_session.add_all([first_group_movie, second_group_movie])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=first_member.id, movie_id=first.id, status="watched", score=8),
            PersonalEntry(user_id=second_member.id, movie_id=second.id, status="watched", score=9),
        ]
    )
    await db_session.flush()
    cases = [
        EvaluationCase(
            group_id=group.id,
            held_out_movie_id=first.id,
            signal_movie_ids=(second.id,),
            excluded_movie_ids=frozenset(),
        ),
        EvaluationCase(
            group_id=group.id,
            held_out_movie_id=second.id,
            signal_movie_ids=(first.id,),
            excluded_movie_ids=frozenset(),
        ),
    ]

    results = await evaluate(db_session, cases, test_settings, limit=2, random_trials=1, seed=3)

    assert results["evergreen"].mean_member_coverage == pytest.approx(1.0)
    assert results["evergreen"].mean_fairness == pytest.approx(0.7 * 0.75 + 0.3 * 0.5)
    assert results["evergreen"].mean_repeat_overlap == pytest.approx(1.0)


async def test_evaluate_reports_leakage_counts_for_ungated_baselines(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    eligible = _deck_movie(930, "Eligible", popularity=10.0)
    leaky = Movie(
        tmdb_id=931,
        title="Leaky",
        media_type="movie",
        popularity=1000.0,
        adult=False,
        genres="Drama",
    )
    signal = _deck_movie(932, "Signal")
    db_session.add_all([eligible, leaky, signal])
    await db_session.flush()
    db_session.add_all(
        [
            _embedded(eligible.id, test_settings, _axis_vector(0)),
            _embedded(signal.id, test_settings, _axis_vector(1)),
        ]
    )
    await db_session.flush()
    case = EvaluationCase(
        group_id=uuid4(),
        held_out_movie_id=eligible.id,
        signal_movie_ids=(signal.id,),
        excluded_movie_ids=frozenset(),
    )

    results = await evaluate(db_session, [case], test_settings, limit=1, random_trials=1, seed=1)

    assert results["popularity"].leakage_count == 1
    assert results["fallback"].leakage_count == 1
    assert results["evergreen"].leakage_count == 0
    assert results["blended"].leakage_count == 0


async def test_seed_gives_realistic_signal_distributions_and_runs_evaluation(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    await _seed(db_session, test_settings)
    movies = list(
        await db_session.scalars(select(Movie).where(Movie.imdb_id.like("eval-synthetic-%")).order_by(Movie.id))
    )
    votes = [movie.vote_count for movie in movies if movie.vote_count is not None]
    scores = {movie.tmdb_score for movie in movies if movie.tmdb_score is not None}
    external = [movie.external_score for movie in movies]
    eligible = [
        movie
        for movie in movies
        if movie.status == "Released"
        and movie.poster_path
        and movie.vote_count is not None
        and movie.vote_count >= 500
        and movie.tmdb_score is not None
        and movie.tmdb_score >= 6.0
    ]

    assert len(scores) > 5
    assert min(votes) < 500
    assert max(votes) >= 500
    assert 0 < len(eligible) < len(movies)
    assert any(score is None for score in external)
    assert any(score is not None for score in external)
    assert all(movie.genres_arr for movie in movies)
    assert any(movie.status != "Released" for movie in movies)
    assert any(movie.poster_path is None for movie in movies)
    by_popularity = [
        movie.id for movie in sorted(movies, key=lambda movie: (movie.popularity or 0.0, movie.id), reverse=True)
    ]
    by_votes = [movie.id for movie in sorted(movies, key=lambda movie: (movie.vote_count or 0, movie.id), reverse=True)]
    assert by_popularity != by_votes

    cases = await build_synthetic_cases(db_session, test_settings, group_count=2, likes=2, seed=42)
    assert cases
    results = await evaluate(db_session, cases, test_settings, limit=3, random_trials=1, seed=42)
    assert results["evergreen"].leakage_count == 0
    assert results["blended"].leakage_count == 0


def test_strategy_result_repeat_overlap_uses_case_first_pool() -> None:
    result = StrategyResult()
    group_id = uuid4()
    result.add(1, [1, 2], [["Drama"]], group_id=group_id)
    result.add(1, [3, 4], [["Drama"]], group_id=group_id)
    result.add(2, [2, 3], [["Drama"]], group_id=group_id)

    assert result.repeat_overlaps == [pytest.approx(1 / 3)]


async def test_load_group_member_metrics_uses_active_positive_scores(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Taste Club")
    active = User(username="active", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    low_score = User(username="low-score", password_hash="unused")
    non_member = User(username="non-member", password_hash="unused")
    db_session.add_all([group, active, inactive, low_score, non_member])
    await db_session.flush()
    await _join(db_session, group, active)
    await _join(db_session, group, inactive)
    await _join(db_session, group, low_score)
    first = _deck_movie(940, "First")
    second = _deck_movie(941, "Second")
    db_session.add_all([first, second])
    await db_session.flush()
    db_session.add_all(
        [
            MovieEmbedding(
                movie_id=first.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=second.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.0, 1.0),
            ),
        ]
    )
    first_movie = GroupMovie(group_id=group.id, movie_id=first.id, status="watched")
    second_movie = GroupMovie(group_id=group.id, movie_id=second.id, status="watched")
    db_session.add_all([first_movie, second_movie])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=active.id, movie_id=first.id, status="watched", score=8),
            PersonalEntry(user_id=active.id, movie_id=second.id, status="watched", score=9),
            PersonalEntry(user_id=inactive.id, movie_id=first.id, status="watched", score=9),
            PersonalEntry(user_id=low_score.id, movie_id=second.id, status="watched", score=4),
            PersonalEntry(user_id=non_member.id, movie_id=first.id, status="watched", score=9),
        ]
    )
    await db_session.flush()

    metrics = await load_group_member_metrics(db_session, test_settings, group.id)

    assert metrics is not None
    assert set(metrics.profiles) == {active.id}
    assert metrics.profiles[active.id][:2] == pytest.approx([0.5, 0.5])
    assert all(abs(value) < 1e-9 for value in metrics.profiles[active.id][2:])
    assert set(metrics.top_affinities) == {active.id}


async def test_load_group_member_metrics_caps_affinities_and_configures_hnsw(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("scripts.eval_recommendations.HNSW_DEPTH_MULTIPLIER", 5)
    group = Group(name="Top Affinity Club")
    user = User(username="top-affinity", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    movies = [_deck_movie(950 + index, f"Film {index}") for index in range(27)]
    db_session.add_all(movies)
    await db_session.flush()
    db_session.add_all(
        [_embedded(movie.id, test_settings, _vector(1.0, index * 0.02)) for index, movie in enumerate(movies)]
    )
    group_movie = GroupMovie(group_id=group.id, movie_id=movies[0].id, status="watched")
    db_session.add(group_movie)
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=user.id, movie_id=movies[0].id, status="watched", score=8))
    await db_session.flush()

    metrics = await load_group_member_metrics(db_session, test_settings, group.id)

    assert metrics is not None
    assert metrics.top_affinities[user.id] == frozenset(movie.id for movie in movies[:MEMBER_TOP_AFFINITIES])
    ef_search = await db_session.scalar(select(func.current_setting("hnsw.ef_search")))
    assert int(ef_search or 0) == max(MEMBER_TOP_AFFINITIES * 5, HNSW_MIN_DEPTH)


async def test_pool_member_metrics_reports_partial_coverage_and_fairness(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    first = _deck_movie(942, "First")
    second = _deck_movie(943, "Second")
    db_session.add_all([first, second])
    await db_session.flush()
    db_session.add_all(
        [
            _embedded(first.id, test_settings, _vector(1.0, 0.0)),
            _embedded(second.id, test_settings, _vector(0.0, 1.0)),
        ]
    )
    await db_session.flush()
    metrics = GroupMemberMetrics(
        profiles={
            1: _vector(1.0, 0.0),
            2: _vector(0.0, 1.0),
        },
        top_affinities={
            1: frozenset({first.id}),
            2: frozenset({second.id}),
        },
    )

    coverage, fairness = await pool_member_metrics(db_session, test_settings, [first.id], metrics)

    assert coverage == pytest.approx(0.5)
    assert fairness == pytest.approx(0.7 * 0.75 + 0.3 * 0.5)


async def test_main_resolves_blend_weight_and_writes_report(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    await _seed(db_session, test_settings)
    weighted = test_settings.model_copy(update={"external_blend_weight": 0.25})
    monkeypatch.setattr("scripts.eval_recommendations.Settings", lambda: weighted)
    first_out = tmp_path / "first"
    base_argv = [
        "eval_recommendations.py",
        "--source",
        "synthetic",
        "--synthetic-groups",
        "1",
        "--synthetic-likes",
        "2",
        "--random-trials",
        "1",
        "--limit",
        "2",
    ]

    monkeypatch.setattr(sys, "argv", [*base_argv, "--out-dir", str(first_out)])
    await eval_main()
    first_payload = json.loads((first_out / "report.json").read_text(encoding="utf-8"))
    assert first_payload["blend_weight"] == pytest.approx(0.25)
    assert first_payload["source"] == "synthetic"
    assert first_payload["cases"] > 0

    second_out = tmp_path / "second"
    monkeypatch.setattr(sys, "argv", [*base_argv, "--blend-weight", "0.5", "--out-dir", str(second_out)])
    await eval_main()
    second_payload = json.loads((second_out / "report.json").read_text(encoding="utf-8"))
    assert second_payload["blend_weight"] == pytest.approx(0.5)


async def test_main_rejects_an_invalid_blend_weight(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["eval_recommendations.py", "--blend-weight", "2"])

    with pytest.raises(SystemExit):
        await eval_main()
    assert "--blend-weight must be between 0 and 1" in capsys.readouterr().err


async def test_main_fails_loudly_without_embeddings(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("scripts.eval_recommendations.Settings", lambda: test_settings)
    monkeypatch.setattr(sys, "argv", ["eval_recommendations.py", "--source", "groups"])

    with pytest.raises(SystemExit):
        await eval_main()
    assert "embeddings" in capsys.readouterr().err
