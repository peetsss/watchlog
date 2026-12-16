from collections.abc import Iterator
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.clients.mdblist import ExternalTitle, RatingBatchResult, parse_movie_batch
from app.clients.tmdb_exports import PopularityRow
from app.models.movie import Movie


def seed_movie(
    session: Session,
    tmdb_id: int,
    *,
    media_type: str = "movie",
    tmdb_score: float = 7.5,
    vote_count: int | None = 5000,
    popularity: float = 10.0,
    external_score: float | None = None,
    external_synced_at: datetime | None = None,
    mdblist_score: float | None = None,
) -> Movie:
    movie = Movie(
        tmdb_id=tmdb_id,
        title=f"Film {tmdb_id}",
        media_type=media_type,
        status="Released",
        poster_path="/poster.jpg",
        adult=False,
        tmdb_score=tmdb_score,
        vote_count=vote_count,
        popularity=popularity,
        external_score=external_score,
        external_synced_at=external_synced_at,
        mdblist_score=mdblist_score,
    )
    session.add(movie)
    session.commit()
    session.refresh(movie)
    return movie


def external_title(tmdb_id: int, ratings: list[dict[str, object]] | None = None) -> ExternalTitle:
    return parse_movie_batch(
        [
            {
                "ids": {"tmdb": tmdb_id},
                "score": 80,
                "ratings": ratings or [{"source": "imdb", "score": 80, "votes": 100}],
            }
        ]
    )[0]


class FakeExternalRatingsClient:
    def __init__(
        self,
        quota_after: int | None = None,
        quota_error_after: int | None = None,
        fail: bool = False,
        fail_after: int | None = None,
    ) -> None:
        self.titles: dict[int, ExternalTitle] = {}
        self.requested: list[list[int]] = []
        self.calls = 0
        self._quota_after = quota_after
        self._quota_error_after = quota_error_after
        self._fail = fail
        self._fail_after = fail_after

    def fetch_movie_ratings(self, tmdb_ids: list[int]) -> RatingBatchResult | None:
        self.calls += 1
        self.requested.append(list(tmdb_ids))
        if self._fail or (self._fail_after is not None and self.calls > self._fail_after):
            return None
        if self._quota_error_after is not None and self.calls > self._quota_error_after:
            return RatingBatchResult(titles=(), remaining=None, quota_exhausted=True)
        remaining = None if self._quota_after is None else max(self._quota_after - self.calls, 0)
        titles = tuple(title for tmdb_id in tmdb_ids if (title := self.titles.get(tmdb_id)) is not None)
        return RatingBatchResult(titles=titles, remaining=remaining, quota_exhausted=False)


class FakePromotionClient:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int, int | None]] = []
        self.payloads: dict[tuple[int | None, int], dict[str, object] | None] = {}
        self.details: dict[tuple[int, str], dict[str, object] | None] = {}

    def discover_by_votes(
        self,
        page: int = 1,
        min_votes: int = 500,
        genre_id: int | None = None,
    ) -> dict[str, object] | None:
        self.calls.append((page, min_votes, genre_id))
        payload = self.payloads.get((genre_id, page))
        if payload is None and genre_id is not None:
            payload = self.payloads.get((None, page))
        return payload

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        if (tmdb_id, media_type) in self.details:
            return self.details[(tmdb_id, media_type)]
        return {
            "id": tmdb_id,
            "title": "Promoted Film",
            "status": "Released" if media_type == "movie" else "Returning Series",
            "overview": "A film.",
            "adult": False,
            "release_date": "2026-01-15",
            "first_air_date": "2026-01-15",
            "vote_average": 7.0,
            "vote_count": 700,
            "popularity": 3.0,
        }

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object] | None:
        raise AssertionError("promotion must not use date-window discovery")


class FakeExportStream:
    def __init__(self, rows: list[PopularityRow]) -> None:
        self._rows = rows

    def __enter__(self) -> Iterator[PopularityRow]:
        return iter(self._rows)

    def __exit__(self, *args: object) -> None:
        return None


class FakeDailySource:
    def __init__(
        self,
        available: dict[date, list[PopularityRow]] | list[PopularityRow] | None,
    ) -> None:
        self._by_day: dict[date, list[PopularityRow]] = available if isinstance(available, dict) else {}
        self._every_day: list[PopularityRow] | None = available if isinstance(available, list) else None
        self.requested: list[date] = []

    def __enter__(self) -> FakeDailySource:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def open(self, day: date) -> FakeExportStream | None:
        self.requested.append(day)
        rows = self._by_day.get(day, self._every_day)
        if rows is None:
            return None
        return FakeExportStream(rows)
