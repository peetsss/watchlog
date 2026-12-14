import contextlib
import logging
import sys
from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.tmdb_exports import PopularityRow
from app.core.config import Settings
from app.models.movie import Movie
from scripts import refresh_signals as refresh_signals_script
from scripts.refresh_signals import build_parser


class FakeExportStream:
    def __init__(self, rows: list[PopularityRow]) -> None:
        self._rows = rows

    def __enter__(self) -> Iterator[PopularityRow]:
        return iter(self._rows)

    def __exit__(self, *args: object) -> None:
        return None


class FakeDailySource:
    def __init__(self, rows: list[PopularityRow] | None) -> None:
        self._rows = rows

    def __enter__(self) -> FakeDailySource:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def open(self, day: date) -> FakeExportStream | None:
        if self._rows is None:
            return None
        return FakeExportStream(self._rows)


class FakePromotionClient:
    def __init__(self, payload: dict[str, object] | None) -> None:
        self._payload = payload

    def discover_by_votes(
        self,
        page: int = 1,
        min_votes: int = 500,
        genre_id: int | None = None,
    ) -> dict[str, object] | None:
        return self._payload

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        return {
            "id": tmdb_id,
            "title": "Promoted Film",
            "status": "Released",
            "overview": "Crossed the gate.",
            "adult": False,
            "release_date": "2026-01-15",
            "vote_average": 7.0,
            "vote_count": 700,
        }

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object] | None:
        return None


def _run_main(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
    argv: list[str],
) -> int:
    monkeypatch.setattr(refresh_signals_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", lambda movie_id: None)
    monkeypatch.setattr(sys, "argv", ["refresh_signals.py", *argv])
    return refresh_signals_script.main()


def test_parser_defaults() -> None:
    args = build_parser().parse_args(["daily"])

    assert args.command == "daily"
    assert args.date is None
    assert args.min_votes == 100
    assert args.fallback_days == 2

    promote_args = build_parser().parse_args(["promote"])

    assert promote_args.command == "promote"
    assert promote_args.min_votes == 500
    assert promote_args.max_pages == 500
    assert promote_args.max_requests == 10_000


def test_main_daily_unavailable_export_fails_the_run(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(
        refresh_signals_script,
        "tmdb_daily_export_client",
        lambda: FakeDailySource(None),
    )

    with caplog.at_level(logging.WARNING, logger="scripts.refresh_signals"):
        exit_code = _run_main(monkeypatch, test_settings, ["daily", "--fallback-days", "0"])

    assert exit_code == 1
    finished = [record for record in caplog.records if "popularity refresh finished" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].failed == 1


def test_main_daily_refresh_exits_zero(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync_session.add(Movie(tmdb_id=11, title="Film", media_type="movie", vote_count=500, popularity=1.0))
    sync_session.commit()
    source = FakeDailySource([PopularityRow(tmdb_id=11, popularity=9.0, adult=False)])
    monkeypatch.setattr(refresh_signals_script, "tmdb_daily_export_client", lambda: source)

    exit_code = _run_main(monkeypatch, test_settings, ["daily", "--fallback-days", "0"])

    assert exit_code == 0
    sync_session.expire_all()
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11))
    assert movie is not None
    assert movie.popularity == 9.0


def test_main_promote_imports_and_exits_zero(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakePromotionClient(
        {"total_pages": 1, "results": [{"id": 11, "vote_average": 7.0, "vote_count": 700, "popularity": 3.0}]}
    )
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )

    exit_code = _run_main(monkeypatch, test_settings, ["promote"])

    assert exit_code == 0
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11)) is not None


def test_main_promote_probe_failure_fails_the_run(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakePromotionClient(None)
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )

    exit_code = _run_main(monkeypatch, test_settings, ["promote"])

    assert exit_code == 1


def test_main_promote_budget_stop_is_a_clean_exit(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakePromotionClient(
        {"total_pages": 1, "results": [{"id": 11, "vote_average": 7.0, "vote_count": 700, "popularity": 3.0}]}
    )
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )

    with caplog.at_level(logging.WARNING, logger="scripts.refresh_signals"):
        exit_code = _run_main(monkeypatch, test_settings, ["promote", "--max-requests", "1"])

    assert exit_code == 0
    assert any(
        record.levelno == logging.WARNING and getattr(record, "budget_exhausted", None) is True
        for record in caplog.records
    )
