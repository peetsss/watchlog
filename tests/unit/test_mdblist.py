import json
import logging
import math
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clients.mdblist import ExternalRating, MdbListClient, RatingBatchResult, parse_movie_batch
from app.core.config import Settings
from app.models.movie import Movie
from app.models.movie_external_rating import MovieExternalRating
from app.services.mdblist import FILL_LOCK_KEY, compute_external_blend, fill_external_scores
from tests.unit.fakes import FakeExternalRatingsClient, external_title, seed_movie

RECORDED_BATCH = [
    {
        "id": 27205,
        "score": 87,
        "ids": {"tmdb": 27205, "imdb": "tt1375666"},
        "ratings": [
            {"source": "imdb", "value": 8.8, "score": 88, "votes": 2871757, "url": 96},
            {"source": "metacritic", "value": 74, "score": 74, "votes": 42, "url": "/inception"},
            {"source": "trakt", "value": 87, "score": 87, "votes": 68590, "url": None},
            {"source": "tomatoes", "value": 86, "score": 86, "votes": 364, "url": "/m/inception"},
            {"source": "popcorn", "value": 91, "score": 91, "votes": 41618, "url": "/m/inception"},
            {"source": "tmdb", "value": 83, "score": 83, "votes": 40254, "url": None},
            {"source": "letterboxd", "value": 4.2, "score": 84, "votes": 4470284, "url": "/film/inception/"},
            {"source": "rogerebert", "value": 4.0, "score": None, "votes": None, "url": "inception-2010"},
            {"source": "metacriticuser", "value": 8.0, "score": 80, "votes": 500, "url": None},
            {"source": "myanimelist", "value": 8.0, "score": 80, "votes": 500, "url": None},
        ],
    }
]

RECORDED_EXPECTED_BLEND = sum(
    factor * (score / 10.0)
    for factor, score in (
        (math.log(2871757), 88),
        (math.log(42), 74),
        (math.log(68590), 87),
        (math.log(364), 86),
        (math.log(41618), 91),
        (math.log(4470284), 84),
    )
) / sum(math.log(votes) for votes in (2871757, 42, 68590, 364, 41618, 4470284))


def test_parse_movie_batch_keeps_blend_sources_with_scores() -> None:
    titles = parse_movie_batch(RECORDED_BATCH)

    assert len(titles) == 1
    title = titles[0]
    assert title.tmdb_id == 27205
    assert title.aggregate_score == 87.0
    by_source = {rating.source: rating for rating in title.ratings}
    assert set(by_source) == {"imdb", "metacritic", "trakt", "tomatoes", "popcorn", "letterboxd"}
    assert by_source["imdb"] == ExternalRating(source="imdb", score=88.0, votes=2871757)
    assert by_source["letterboxd"].score == 84.0


def test_parse_movie_batch_rejects_duplicates_and_out_of_range_values() -> None:
    payload = [
        {
            "ids": {"tmdb": 11},
            "ratings": [
                {"source": "imdb", "score": 80, "votes": 100},
                {"source": "imdb", "score": 10, "votes": 999},
                {"source": "trakt", "score": 101, "votes": 100},
                {"source": "tomatoes", "score": -5, "votes": 100},
                {"source": "metacritic", "score": float("inf"), "votes": 100},
                {"source": "popcorn", "score": float("nan"), "votes": 100},
                {"source": "letterboxd", "score": 85, "votes": 3_000_000_000},
            ],
        }
    ]

    ratings = parse_movie_batch(payload)[0].ratings

    assert ratings == (
        ExternalRating(source="imdb", score=80.0, votes=100),
        ExternalRating(source="letterboxd", score=85.0, votes=None),
    )


def test_parse_movie_batch_drops_invalid_aggregate_scores() -> None:
    payload = [
        {"ids": {"tmdb": 1}, "score": 150, "ratings": []},
        {"ids": {"tmdb": 2}, "score": -1, "ratings": []},
        {"ids": {"tmdb": 3}, "score": float("nan"), "ratings": []},
        {"ids": {"tmdb": 4}, "score": float("inf"), "ratings": []},
        {"ids": {"tmdb": 5}, "score": 87, "ratings": []},
    ]

    titles = parse_movie_batch(payload)

    assert [title.aggregate_score for title in titles] == [None, None, None, None, 87.0]


def test_parse_movie_batch_tolerates_malformed_items() -> None:
    payload = [
        "not-a-dict",
        {"ids": {"imdb": "tt1"}, "ratings": []},
        {"ids": {"tmdb": 11}, "ratings": [{"source": "imdb", "score": "high"}, {"source": "imdb", "score": 80}]},
        {"ids": {"tmdb": 12}},
    ]

    titles = parse_movie_batch(payload)

    assert [title.tmdb_id for title in titles] == [11, 12]
    assert titles[0].ratings == (ExternalRating(source="imdb", score=80.0, votes=None),)
    assert titles[1].ratings == ()


def test_client_posts_ids_and_reads_remaining_header() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json=RECORDED_BATCH,
            headers={"X-RateLimit-Remaining": "995", "X-RateLimit-Limit": "1000"},
        )

    client = MdbListClient(api_key="secret-key", transport=httpx.MockTransport(handler))
    result = client.fetch_movie_ratings([27205])

    assert result is not None
    assert result.remaining == 995
    assert result.quota_exhausted is False
    assert [title.tmdb_id for title in result.titles] == [27205]
    assert len(calls) == 1
    request = calls[0]
    assert request.method == "POST"
    assert request.url.path == "/tmdb/movie/"
    assert request.url.params["apikey"] == "secret-key"
    assert json.loads(request.content) == {"ids": [27205]}


def test_client_rejects_oversized_batches() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=[])

    client = MdbListClient(api_key="k", transport=httpx.MockTransport(handler))

    with pytest.raises(ValueError, match="200"):
        client.fetch_movie_ratings(list(range(201)))
    assert calls == []


def test_client_accepts_exactly_max_batch_ids() -> None:
    seen: list[list[int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["ids"])
        return httpx.Response(200, json=[])

    client = MdbListClient(api_key="k", transport=httpx.MockTransport(handler))
    result = client.fetch_movie_ratings(list(range(200)))

    assert result is not None
    assert result.titles == ()
    assert seen == [list(range(200))]


def test_client_maps_daily_quota_429_to_quota_exhausted() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            429,
            json={"error": "Daily API limit exceeded!"},
            headers={"X-RateLimit-Remaining": "0", "Retry-After": "3600"},
        )

    client = MdbListClient(api_key="k", transport=httpx.MockTransport(handler))
    result = client.fetch_movie_ratings([27205])

    assert result is not None
    assert result.quota_exhausted is True
    assert result.titles == ()
    assert result.remaining == 0
    assert len(calls) == 1


def test_client_returns_none_on_auth_transport_and_non_json_failures() -> None:
    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Invalid API key"})

    client = MdbListClient(api_key="bad", transport=httpx.MockTransport(unauthorized))
    assert client.fetch_movie_ratings([27205]) is None

    server_calls: list[httpx.Request] = []

    def server_error(request: httpx.Request) -> httpx.Response:
        server_calls.append(request)
        return httpx.Response(500, json={"error": "boom"})

    client = MdbListClient(api_key="k", transport=httpx.MockTransport(server_error))
    assert client.fetch_movie_ratings([27205]) is None
    assert len(server_calls) == 1

    def non_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>nope</html>")

    client = MdbListClient(api_key="k", transport=httpx.MockTransport(non_json))
    assert client.fetch_movie_ratings([27205]) is None

    for malformed in (None, {}, {"error": "nope"}):

        def non_list(request: httpx.Request, payload: object = malformed) -> httpx.Response:
            return httpx.Response(200, json=payload)

        client = MdbListClient(api_key="k", transport=httpx.MockTransport(non_list))
        assert client.fetch_movie_ratings([27205]) is None

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client = MdbListClient(api_key="k", transport=httpx.MockTransport(down))
    assert client.fetch_movie_ratings([27205]) is None


def test_client_never_logs_the_api_key(caplog: pytest.LogCaptureFixture) -> None:
    secret = "super-secret-mdblist-key"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    client = MdbListClient(api_key=secret, transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.DEBUG):
        client.fetch_movie_ratings([27205])

    assert caplog.records
    assert secret not in caplog.text


def test_compute_external_blend_weights_by_log_votes() -> None:
    ratings = (
        ExternalRating(source="imdb", score=88.0, votes=100),
        ExternalRating(source="trakt", score=60.0, votes=10),
    )

    blend = compute_external_blend(ratings)

    assert blend is not None
    expected = (8.8 * 4.605170185988092 + 6.0 * 2.302585092994046) / (4.605170185988092 + 2.302585092994046)
    assert blend == pytest.approx(expected)


def test_compute_external_blend_excludes_tmdb_and_unusable_rows() -> None:
    ratings = (
        ExternalRating(source="tmdb", score=100.0, votes=10_000_000),
        ExternalRating(source="imdb", score=80.0, votes=None),
        ExternalRating(source="trakt", score=80.0, votes=1),
        ExternalRating(source="metacritic", score=float("nan"), votes=100),
        ExternalRating(source="tomatoes", score=150.0, votes=100),
        ExternalRating(source="popcorn", score=80.0, votes=3_000_000_000),
    )

    assert compute_external_blend(ratings) is None
    assert compute_external_blend(()) is None


def _movie(session: Session, movie_id: int) -> Movie:
    movie = session.get(Movie, movie_id)
    assert movie is not None
    return movie


def test_fill_stores_ratings_blend_and_stamp(sync_session: Session) -> None:
    movie = seed_movie(sync_session, 27205)
    title = parse_movie_batch(RECORDED_BATCH)[0]
    client = FakeExternalRatingsClient()
    client.titles = {27205: title}
    stamp = datetime(2026, 12, 15, tzinfo=UTC)

    stats = fill_external_scores(sync_session, client, now=stamp)

    assert stats.failed_batches == 0
    assert stats.quota_stopped == 0
    assert stats.titles == 1
    assert stats.blended == 1
    sync_session.expire_all()
    stored = sync_session.scalars(select(MovieExternalRating).where(MovieExternalRating.movie_id == movie.id)).all()
    by_source = {row.source: row for row in stored}
    assert set(by_source) == {"imdb", "metacritic", "trakt", "tomatoes", "popcorn", "letterboxd"}
    assert by_source["imdb"].score == 88.0
    assert by_source["imdb"].votes == 2871757
    assert by_source["imdb"].fetched_at == stamp
    refreshed = sync_session.get(Movie, movie.id)
    assert refreshed is not None
    assert refreshed.external_synced_at == stamp
    assert refreshed.mdblist_score == 87.0
    assert refreshed.external_score == pytest.approx(RECORDED_EXPECTED_BLEND)


def test_fill_refill_replaces_existing_ratings(sync_session: Session) -> None:
    movie = seed_movie(sync_session, 701)
    sync_session.add_all(
        [
            MovieExternalRating(
                movie_id=movie.id, source="imdb", score=50.0, votes=10, fetched_at=datetime(2026, 1, 1, tzinfo=UTC)
            ),
            MovieExternalRating(
                movie_id=movie.id, source="trakt", score=60.0, votes=10, fetched_at=datetime(2026, 1, 1, tzinfo=UTC)
            ),
        ]
    )
    sync_session.commit()
    client = FakeExternalRatingsClient()
    client.titles = {701: external_title(701, [{"source": "imdb", "score": 90, "votes": 5000}])}

    stats = fill_external_scores(sync_session, client)

    assert stats.ratings_stored == 1
    sync_session.expire_all()
    stored = sync_session.scalars(select(MovieExternalRating).where(MovieExternalRating.movie_id == movie.id)).all()
    assert [(row.source, row.score) for row in stored] == [("imdb", 90.0)]
    assert stored[0].votes == 5000


def test_fill_only_touches_stale_deck_eligible_movies(sync_session: Session) -> None:
    now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    fresh = seed_movie(sync_session, 101, external_synced_at=now - timedelta(hours=1))
    boundary = seed_movie(sync_session, 105, external_synced_at=now - timedelta(days=7))
    stale = seed_movie(sync_session, 102, external_synced_at=now - timedelta(days=7, seconds=1))
    ineligible = seed_movie(sync_session, 103, vote_count=10)
    series = seed_movie(sync_session, 104, media_type="series")
    client = FakeExternalRatingsClient()
    client.titles = {tmdb_id: external_title(tmdb_id) for tmdb_id in (101, 102, 103, 104, 105)}

    stats = fill_external_scores(sync_session, client, now=now)

    assert client.requested == [[102]]
    assert stats.titles == 1
    sync_session.expire_all()
    assert _movie(sync_session, fresh.id).external_score is None
    assert _movie(sync_session, boundary.id).external_score is None
    assert _movie(sync_session, stale.id).external_score == pytest.approx(8.0)
    assert _movie(sync_session, ineligible.id).external_score is None
    assert _movie(sync_session, series.id).external_score is None


def test_fill_clears_blend_when_present_title_has_no_usable_ratings(sync_session: Session) -> None:
    movie = seed_movie(sync_session, 556, external_score=7.0, mdblist_score=75.0)
    sync_session.add(
        MovieExternalRating(
            movie_id=movie.id, source="imdb", score=80.0, votes=100, fetched_at=datetime(2026, 1, 1, tzinfo=UTC)
        )
    )
    sync_session.commit()
    client = FakeExternalRatingsClient()
    client.titles = {556: external_title(556, [{"source": "tmdb", "score": 90, "votes": 100}])}

    stats = fill_external_scores(sync_session, client)

    assert stats.titles == 1
    assert stats.missing == 0
    assert stats.blended == 0
    assert stats.ratings_stored == 0
    sync_session.expire_all()
    refreshed = _movie(sync_session, movie.id)
    assert refreshed.external_synced_at is not None
    assert refreshed.external_score is None
    assert refreshed.mdblist_score == 80.0
    assert sync_session.scalar(select(func.count()).where(MovieExternalRating.movie_id == movie.id)) == 0


def test_fill_stamps_missing_titles_and_drops_their_ratings(sync_session: Session) -> None:
    movie = seed_movie(sync_session, 555, external_score=7.0, mdblist_score=75.0)
    sync_session.add(
        MovieExternalRating(
            movie_id=movie.id, source="imdb", score=80.0, votes=100, fetched_at=datetime(2026, 1, 1, tzinfo=UTC)
        )
    )
    sync_session.commit()
    client = FakeExternalRatingsClient()

    stats = fill_external_scores(sync_session, client)

    assert stats.titles == 1
    assert stats.missing == 1
    assert stats.blended == 0
    sync_session.expire_all()
    refreshed = sync_session.get(Movie, movie.id)
    assert refreshed is not None
    assert refreshed.external_synced_at is not None
    assert refreshed.external_score is None
    assert refreshed.mdblist_score is None
    assert sync_session.scalar(select(func.count()).where(MovieExternalRating.movie_id == movie.id)) == 0


def _seed_winner_with_higher_id(sync_session: Session) -> tuple[Movie, Movie]:
    loser = seed_movie(sync_session, 201, tmdb_score=6.5)
    winner = seed_movie(sync_session, 202, tmdb_score=9.0)
    assert winner.id > loser.id
    return winner, loser


def _fresh_synced_at(sync_session: Session, movie_id: int) -> datetime | None:
    with Session(sync_session.get_bind()) as fresh:
        movie = fresh.get(Movie, movie_id)
        assert movie is not None
        return movie.external_synced_at


def test_fill_stops_on_quota_remaining_header_and_keeps_committed_work(
    sync_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    winner, loser = _seed_winner_with_higher_id(sync_session)
    winner_id, loser_id = winner.id, loser.id
    client = FakeExternalRatingsClient(quota_after=1)
    client.titles = {tmdb_id: external_title(tmdb_id) for tmdb_id in (201, 202)}

    with caplog.at_level(logging.INFO, logger="app.services.mdblist"):
        stats = fill_external_scores(sync_session, client, batch_size=1, max_batches=10)

    assert client.requested == [[202]]
    assert stats.quota_stopped == 1
    assert stats.failed_batches == 0
    assert stats.titles == 1
    assert _fresh_synced_at(sync_session, winner_id) is not None
    assert _fresh_synced_at(sync_session, loser_id) is None
    assert any(getattr(record, "remaining", None) == 0 for record in caplog.records)


def test_fill_stops_on_429_quota_error_and_keeps_committed_batch(sync_session: Session) -> None:
    winner, loser = _seed_winner_with_higher_id(sync_session)
    winner_id, loser_id = winner.id, loser.id
    client = FakeExternalRatingsClient(quota_error_after=1)
    client.titles = {tmdb_id: external_title(tmdb_id) for tmdb_id in (201, 202)}

    stats = fill_external_scores(sync_session, client, batch_size=1, max_batches=10)

    assert client.requested == [[202], [201]]
    assert stats.quota_stopped == 1
    assert stats.failed_batches == 0
    assert stats.batches == 2
    assert stats.titles == 1
    assert stats.blended == 1
    assert _fresh_synced_at(sync_session, winner_id) is not None
    assert _fresh_synced_at(sync_session, loser_id) is None


def test_fill_respects_max_batches(sync_session: Session) -> None:
    movies = [seed_movie(sync_session, 900 + index, tmdb_score=8.8 + index * 0.1) for index in range(3)]
    client = FakeExternalRatingsClient()
    client.titles = {int(movie.tmdb_id): external_title(int(movie.tmdb_id)) for movie in movies if movie.tmdb_id}

    stats = fill_external_scores(sync_session, client, batch_size=1, max_batches=2)

    assert client.requested == [[902], [901]]
    assert stats.batches == 2
    assert stats.titles == 2
    sync_session.expire_all()
    synced = sync_session.scalar(select(func.count()).select_from(Movie).where(Movie.external_synced_at.is_not(None)))
    assert synced == 2


def test_fill_orders_candidates_by_evergreen_not_raw_score(sync_session: Session) -> None:
    seed_movie(sync_session, 201, tmdb_score=9.0, vote_count=500)
    seed_movie(sync_session, 202, tmdb_score=8.5, vote_count=100000)
    for index in range(10):
        seed_movie(sync_session, 300 + index, tmdb_score=6.0, vote_count=500)
    client = FakeExternalRatingsClient()
    client.titles = {201: external_title(201), 202: external_title(202)}

    fill_external_scores(sync_session, client, batch_size=1, max_batches=1)

    assert client.requested == [[202]]


def test_fill_counts_failed_batches(sync_session: Session) -> None:
    seed_movie(sync_session, 301)
    client = FakeExternalRatingsClient(fail=True)

    stats = fill_external_scores(sync_session, client)

    assert stats.failed_batches == 1
    assert stats.titles == 0
    assert stats.quota_stopped == 0


def test_fill_stops_on_failure_after_a_committed_batch(sync_session: Session) -> None:
    winner, loser = _seed_winner_with_higher_id(sync_session)
    winner_id, loser_id = winner.id, loser.id
    client = FakeExternalRatingsClient(fail_after=1)
    client.titles = {tmdb_id: external_title(tmdb_id) for tmdb_id in (201, 202)}

    stats = fill_external_scores(sync_session, client, batch_size=1, max_batches=10)

    assert client.requested == [[202], [201]]
    assert stats.failed_batches == 1
    assert stats.titles == 1
    assert stats.batches == 2
    assert _fresh_synced_at(sync_session, winner_id) is not None
    assert _fresh_synced_at(sync_session, loser_id) is None


@pytest.mark.parametrize("batch_size", [0, 201])
def test_fill_rejects_invalid_batch_sizes(sync_session: Session, batch_size: int) -> None:
    with pytest.raises(ValueError, match="batch_size"):
        fill_external_scores(sync_session, FakeExternalRatingsClient(), batch_size=batch_size)


def _try_lock_independently(test_database: Settings) -> bool:
    engine = create_engine(test_database.sqlalchemy_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            acquired = bool(connection.scalar(select(func.pg_try_advisory_lock(FILL_LOCK_KEY))))
            if acquired:
                connection.execute(select(func.pg_advisory_unlock(FILL_LOCK_KEY)))
                connection.commit()
            return acquired
    finally:
        engine.dispose()


def test_fill_skips_when_another_run_holds_the_lock(sync_session: Session, test_database: Settings) -> None:
    movie = seed_movie(sync_session, 950)
    client = FakeExternalRatingsClient()
    client.titles = {950: external_title(950)}
    holder_engine = create_engine(test_database.sqlalchemy_url, pool_pre_ping=True)
    try:
        with holder_engine.connect() as holder:
            assert holder.scalar(select(func.pg_try_advisory_lock(FILL_LOCK_KEY))) is True
            holder.commit()
            stats = fill_external_scores(sync_session, client)
    finally:
        holder_engine.dispose()

    assert stats.already_running == 1
    assert client.calls == 0
    sync_session.expire_all()
    assert _movie(sync_session, movie.id).external_synced_at is None

    retried = fill_external_scores(sync_session, client)

    assert retried.already_running == 0
    assert retried.titles == 1
    assert _try_lock_independently(test_database) is True


def test_fill_releases_the_lock_after_success(sync_session: Session, test_database: Settings) -> None:
    seed_movie(sync_session, 951)
    client = FakeExternalRatingsClient()
    client.titles = {951: external_title(951)}

    stats = fill_external_scores(sync_session, client)

    assert stats.titles == 1
    assert _try_lock_independently(test_database) is True


def test_fill_releases_the_lock_after_a_failed_batch(sync_session: Session, test_database: Settings) -> None:
    seed_movie(sync_session, 952)
    client = FakeExternalRatingsClient(fail=True)

    stats = fill_external_scores(sync_session, client)

    assert stats.failed_batches == 1
    assert _try_lock_independently(test_database) is True


def test_fill_releases_the_lock_after_an_exception(sync_session: Session, test_database: Settings) -> None:
    seed_movie(sync_session, 953)

    class BoomClient:
        def fetch_movie_ratings(self, tmdb_ids: list[int]) -> RatingBatchResult | None:
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        fill_external_scores(sync_session, BoomClient())
    sync_session.rollback()

    assert _try_lock_independently(test_database) is True


def test_fill_keeps_the_lock_on_its_own_connection_across_commits(
    sync_session: Session, test_database: Settings
) -> None:
    seed_movie(sync_session, 201, tmdb_score=6.5)
    seed_movie(sync_session, 202, tmdb_score=9.0)
    engine = create_engine(test_database.sqlalchemy_url, pool_size=3, max_overflow=0, pool_pre_ping=True)
    held: list[Connection] = []
    lock_states: list[bool] = []

    class CheckingClient(FakeExternalRatingsClient):
        def fetch_movie_ratings(self, tmdb_ids: list[int]) -> RatingBatchResult | None:
            lock_states.append(_try_lock_independently(test_database))
            if self.calls == 1:
                held.append(engine.connect())
            return super().fetch_movie_ratings(tmdb_ids)

    first, second = engine.connect(), engine.connect()
    first.close()
    second.close()
    client = CheckingClient()
    client.titles = {201: external_title(201), 202: external_title(202)}
    try:
        with Session(engine) as session:
            stats = fill_external_scores(session, client, batch_size=1, max_batches=2)
        lock_released = _try_lock_independently(test_database)
    finally:
        for connection in held:
            connection.close()
        engine.dispose()

    assert stats.titles == 2
    assert lock_states == [False, False]
    assert lock_released is True


def test_fill_delete_only_touches_candidates(sync_session: Session) -> None:
    now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    old = datetime(2026, 1, 1, tzinfo=UTC)
    candidate = seed_movie(sync_session, 960)
    fresh = seed_movie(sync_session, 961, external_synced_at=now)
    ineligible = seed_movie(sync_session, 962, vote_count=10)
    for movie in (candidate, fresh, ineligible):
        sync_session.add(MovieExternalRating(movie_id=movie.id, source="imdb", score=70.0, votes=100, fetched_at=old))
    sync_session.commit()
    client = FakeExternalRatingsClient()
    client.titles = {960: external_title(960)}

    fill_external_scores(sync_session, client, now=now)

    sync_session.expire_all()
    candidate_rows = sync_session.scalars(
        select(MovieExternalRating).where(MovieExternalRating.movie_id == candidate.id)
    ).all()
    fresh_rows = sync_session.scalars(select(MovieExternalRating).where(MovieExternalRating.movie_id == fresh.id)).all()
    ineligible_rows = sync_session.scalars(
        select(MovieExternalRating).where(MovieExternalRating.movie_id == ineligible.id)
    ).all()
    assert [(row.source, row.score) for row in candidate_rows] == [("imdb", 80.0)]
    assert [(row.source, row.score, row.fetched_at) for row in fresh_rows] == [("imdb", 70.0, old)]
    assert [(row.source, row.score, row.fetched_at) for row in ineligible_rows] == [("imdb", 70.0, old)]


def test_fill_skips_eligible_movies_without_tmdb_id(sync_session: Session) -> None:
    no_tmdb = Movie(
        title="No TMDB",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        adult=False,
        vote_count=5000,
        tmdb_score=9.5,
    )
    real = seed_movie(sync_session, 970, tmdb_score=7.0)
    sync_session.add(no_tmdb)
    sync_session.commit()
    client = FakeExternalRatingsClient()
    client.titles = {970: external_title(970)}

    stats = fill_external_scores(sync_session, client)

    assert client.requested == [[970]]
    assert stats.titles == 1
    sync_session.expire_all()
    no_tmdb_after = sync_session.get(Movie, no_tmdb.id)
    assert no_tmdb_after is not None
    assert no_tmdb_after.external_synced_at is None
    real_after = sync_session.get(Movie, real.id)
    assert real_after is not None
    assert real_after.external_synced_at is not None


def test_external_rating_rows_are_unique_and_cascade_with_the_movie(sync_session: Session) -> None:
    movie = seed_movie(sync_session, 801)
    stamp = datetime(2026, 12, 15, tzinfo=UTC)
    sync_session.add(MovieExternalRating(movie_id=movie.id, source="imdb", score=80.0, votes=10, fetched_at=stamp))
    sync_session.commit()
    sync_session.add(MovieExternalRating(movie_id=movie.id, source="imdb", score=70.0, votes=10, fetched_at=stamp))
    with pytest.raises(IntegrityError):
        sync_session.commit()
    sync_session.rollback()

    sync_session.add(MovieExternalRating(movie_id=movie.id, source="tmdb", score=80.0, votes=10, fetched_at=stamp))
    with pytest.raises(IntegrityError):
        sync_session.commit()
    sync_session.rollback()

    sync_session.delete(_movie(sync_session, movie.id))
    sync_session.commit()
    assert sync_session.scalar(select(func.count()).where(MovieExternalRating.movie_id == movie.id)) == 0
