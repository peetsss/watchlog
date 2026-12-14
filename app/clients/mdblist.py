import logging
import math
from dataclasses import dataclass
from typing import Final, Protocol

import httpx

from app.clients.tmdb_payload import as_float, as_int, as_list, as_str
from app.core.config import Settings
from app.domain.external_ratings import (
    EXTERNAL_RATING_SOURCES,
    MAX_EXTERNAL_SCORE,
    MAX_RATING_VOTES,
)

logger = logging.getLogger(__name__)

MDBLIST_BASE_URL: Final[str] = "https://api.mdblist.com"
MDBLIST_TIMEOUT_SECONDS: Final[float] = 30.0
MAX_BATCH_IDS: Final[int] = 200
REMAINING_HEADER: Final[str] = "x-ratelimit-remaining"
RETRY_AFTER_HEADER: Final[str] = "retry-after"


@dataclass(frozen=True)
class ExternalRating:
    source: str
    score: float
    votes: int | None


@dataclass(frozen=True)
class ExternalTitle:
    tmdb_id: int
    ratings: tuple[ExternalRating, ...]
    aggregate_score: float | None


@dataclass(frozen=True)
class RatingBatchResult:
    titles: tuple[ExternalTitle, ...]
    remaining: int | None
    quota_exhausted: bool


class ExternalRatingsClient(Protocol):
    def fetch_movie_ratings(self, tmdb_ids: list[int]) -> RatingBatchResult | None: ...


def _header_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _parse_rating(raw: object) -> ExternalRating | None:
    if not isinstance(raw, dict):
        return None
    source = as_str(raw.get("source"))
    score = as_float(raw.get("score"))
    if source not in EXTERNAL_RATING_SOURCES or score is None:
        return None
    if not math.isfinite(score) or not 0.0 <= score <= MAX_EXTERNAL_SCORE:
        return None
    votes = as_int(raw.get("votes"))
    if votes is not None and not 0 <= votes <= MAX_RATING_VOTES:
        votes = None
    return ExternalRating(source=source, score=score, votes=votes)


def _parse_aggregate_score(value: object) -> float | None:
    score = as_float(value)
    if score is None or not math.isfinite(score) or not 0.0 <= score <= MAX_EXTERNAL_SCORE:
        return None
    return score


def parse_movie_batch(payload: object) -> list[ExternalTitle]:
    titles: list[ExternalTitle] = []
    for item in as_list(payload if isinstance(payload, list) else None):
        if not isinstance(item, dict):
            continue
        ids = item.get("ids")
        tmdb_id = as_int(ids.get("tmdb")) if isinstance(ids, dict) else None
        if tmdb_id is None:
            continue
        ratings: list[ExternalRating] = []
        seen_sources: set[str] = set()
        for raw in as_list(item.get("ratings")):
            rating = _parse_rating(raw)
            if rating is None or rating.source in seen_sources:
                continue
            seen_sources.add(rating.source)
            ratings.append(rating)
        titles.append(
            ExternalTitle(
                tmdb_id=tmdb_id,
                ratings=tuple(ratings),
                aggregate_score=_parse_aggregate_score(item.get("score")),
            )
        )
    return titles


class MdbListClient:
    def __init__(
        self,
        api_key: str,
        timeout: float = MDBLIST_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._client = httpx.Client(base_url=MDBLIST_BASE_URL, timeout=timeout, transport=transport)

    def __enter__(self) -> MdbListClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def fetch_movie_ratings(self, tmdb_ids: list[int]) -> RatingBatchResult | None:
        if len(tmdb_ids) > MAX_BATCH_IDS:
            raise ValueError(f"MDBList batch holds at most {MAX_BATCH_IDS} ids, got {len(tmdb_ids)}")
        try:
            response = self._client.post(
                "/tmdb/movie/",
                params={"apikey": self._api_key},
                json={"ids": list(tmdb_ids)},
            )
        except httpx.HTTPError as exc:
            logger.error("MDBList batch request failed: %s", type(exc).__name__)
            return None
        remaining = _header_int(response.headers.get(REMAINING_HEADER))
        if response.status_code == 429:
            logger.warning(
                "MDBList quota exhausted (remaining=%s, retry_after=%s)",
                remaining,
                response.headers.get(RETRY_AFTER_HEADER),
                extra={"remaining": remaining, "retry_after": response.headers.get(RETRY_AFTER_HEADER)},
            )
            return RatingBatchResult(titles=(), remaining=remaining, quota_exhausted=True)
        if response.status_code >= 400:
            logger.error("MDBList batch request failed with HTTP %s", response.status_code)
            return None
        try:
            payload = response.json()
        except ValueError:
            logger.error("MDBList returned a non-JSON payload")
            return None
        if not isinstance(payload, list):
            logger.error("MDBList returned an unexpected payload shape: %s", type(payload).__name__)
            return None
        titles = parse_movie_batch(payload)
        return RatingBatchResult(titles=tuple(titles), remaining=remaining, quota_exhausted=False)


def mdblist_client(settings: Settings) -> MdbListClient:
    return MdbListClient(api_key=settings.mdblist_api_key.get_secret_value())
