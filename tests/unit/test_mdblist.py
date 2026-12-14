import json

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.mdblist import ExternalRating, MdbListClient, parse_movie_batch
from app.models.movie import Movie
from app.models.movie_external_rating import MovieExternalRating
from app.services.mdblist import compute_external_blend, fill_external_scores
from tests.unit.fakes import FakeExternalRatingsClient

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
        ],
    }
]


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
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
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
    assert seen["body"] == {"ids": [27205]}
    assert "apikey=secret-key" in str(seen["url"])


def test_client_rejects_oversized_batches() -> None:
    client = MdbListClient(api_key="k", transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[])))

    with pytest.raises(ValueError, match="200"):
        client.fetch_movie_ratings(list(range(201)))


def test_client_maps_daily_quota_429_to_quota_exhausted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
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


def test_client_returns_none_on_auth_and_transport_failures() -> None:
    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Invalid API key"})

    client = MdbListClient(api_key="bad", transport=httpx.MockTransport(unauthorized))
    assert client.fetch_movie_ratings([27205]) is None

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client = MdbListClient(api_key="k", transport=httpx.MockTransport(down))
    assert client.fetch_movie_ratings([27205]) is None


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
    )

    assert compute_external_blend(ratings) is None
    assert compute_external_blend(()) is None


def _seed_movie(sync_session: Session, tmdb_id: int, **values: object) -> Movie:
    defaults: dict[str, object] = {
        "title": f"Film {tmdb_id}",
        "media_type": "movie",
        "status": "Released",
        "poster_path": "/poster.jpg",
        "adult": False,
        "tmdb_score": 7.5,
        "vote_count": 5000,
        "popularity": 10.0,
    }
    defaults.update(values)
    movie = Movie(tmdb_id=tmdb_id, **defaults)  # type: ignore[arg-type]
    sync_session.add(movie)
    sync_session.commit()
    sync_session.refresh(movie)
    return movie


def test_fill_stores_ratings_blend_and_stamp(sync_session: Session) -> None:
    movie = _seed_movie(sync_session, 27205)
    title = parse_movie_batch(RECORDED_BATCH)[0]
    client = FakeExternalRatingsClient()
    client.titles = {27205: title}

    stats = fill_external_scores(sync_session, client)

    assert stats.failed_batches == 0
    assert stats.quota_stopped == 0
    assert stats.titles == 1
    assert stats.blended == 1
    sync_session.expire_all()
    stored = sync_session.scalars(select(MovieExternalRating).where(MovieExternalRating.movie_id == movie.id)).all()
    assert {row.source for row in stored} == {"imdb", "metacritic", "trakt", "tomatoes", "popcorn", "letterboxd"}
    refreshed = sync_session.get(Movie, movie.id)
    assert refreshed is not None
    assert refreshed.external_synced_at is not None
    assert refreshed.mdblist_score == 87.0
    assert refreshed.external_score is not None
    assert 7.0 < refreshed.external_score < 9.0


def test_fill_only_touches_stale_deck_eligible_movies(sync_session: Session) -> None:
    from datetime import UTC, datetime, timedelta

    fresh = _seed_movie(sync_session, 101, external_synced_at=datetime.now(UTC))
    stale = _seed_movie(sync_session, 102, external_synced_at=datetime.now(UTC) - timedelta(days=30))
    ineligible = _seed_movie(sync_session, 103, vote_count=10)
    series = _seed_movie(sync_session, 104, media_type="series")
    client = FakeExternalRatingsClient()
    client.titles = {
        tmdb_id: parse_movie_batch(
            [{"ids": {"tmdb": tmdb_id}, "score": 80, "ratings": [{"source": "imdb", "score": 80, "votes": 100}]}]
        )[0]
        for tmdb_id in (101, 102, 103, 104)
    }

    stats = fill_external_scores(sync_session, client)

    assert client.requested == [[102]]
    assert stats.titles == 1
    sync_session.expire_all()
    assert sync_session.get(Movie, fresh.id).external_score is None  # type: ignore[union-attr]
    assert sync_session.get(Movie, stale.id).external_score == pytest.approx(8.0)  # type: ignore[union-attr]
    assert sync_session.get(Movie, ineligible.id).external_score is None  # type: ignore[union-attr]
    assert sync_session.get(Movie, series.id).external_score is None  # type: ignore[union-attr]


def test_fill_stamps_missing_titles_without_blend(sync_session: Session) -> None:
    movie = _seed_movie(sync_session, 555)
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


def test_fill_stops_on_quota_and_keeps_committed_work(sync_session: Session) -> None:
    first = _seed_movie(sync_session, 201, tmdb_score=9.0)
    second = _seed_movie(sync_session, 202, tmdb_score=6.5)
    client = FakeExternalRatingsClient(quota_after=1)
    client.titles = {
        tmdb_id: parse_movie_batch(
            [{"ids": {"tmdb": tmdb_id}, "score": 80, "ratings": [{"source": "imdb", "score": 80, "votes": 100}]}]
        )[0]
        for tmdb_id in (201, 202)
    }

    stats = fill_external_scores(sync_session, client, batch_size=1, max_batches=10)

    assert stats.quota_stopped == 1
    assert stats.failed_batches == 0
    assert stats.titles == 1
    sync_session.expire_all()
    assert sync_session.get(Movie, first.id).external_synced_at is not None  # type: ignore[union-attr]
    assert sync_session.get(Movie, second.id).external_synced_at is None  # type: ignore[union-attr]


def test_fill_counts_failed_batches(sync_session: Session) -> None:
    _seed_movie(sync_session, 301)
    client = FakeExternalRatingsClient(fail=True)

    stats = fill_external_scores(sync_session, client)

    assert stats.failed_batches == 1
    assert stats.titles == 0
    assert stats.quota_stopped == 0
