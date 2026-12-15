import contextlib
import logging
import sys
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.tmdb_exports import PopularityRow
from app.core.config import Settings
from app.models.movie import Movie
from scripts import refresh_signals as refresh_signals_script
from scripts.refresh_signals import build_parser
from tests.unit.fakes import FakeDailySource, FakePromotionClient


def _run_main(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
    argv: list[str],
) -> int:
    monkeypatch.setattr(refresh_signals_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", lambda movie_id: None)
    monkeypatch.setattr(sys, "argv", ["refresh_signals.py", *argv])
    return refresh_signals_script.main()


def _item(tmdb_id: int) -> dict[str, object]:
    return {"id": tmdb_id, "vote_average": 7.0, "vote_count": 700, "popularity": 3.0}


def _promote_client(payloads: dict[tuple[int | None, int], dict[str, object] | None]) -> FakePromotionClient:
    client = FakePromotionClient()
    client.payloads = payloads
    return client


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


def test_parser_defaults_come_from_settings() -> None:
    settings = Settings(
        _env_file=None,
        signal_popularity_min_votes=7,
        signal_export_fallback_days=3,
        signal_promotion_min_votes=9,
    )

    daily_args = build_parser(settings).parse_args(["daily"])
    promote_args = build_parser(settings).parse_args(["promote"])

    assert daily_args.min_votes == 7
    assert daily_args.fallback_days == 3
    assert promote_args.min_votes == 9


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
    client = _promote_client({(None, 1): {"total_pages": 1, "results": [_item(11)]}})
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
    client = _promote_client({(None, 1): None})
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )

    exit_code = _run_main(monkeypatch, test_settings, ["promote"])

    assert exit_code == 1


def test_main_promote_budget_stop_keeps_committed_stats(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _promote_client(
        {
            (None, 1): {"total_pages": 2, "results": [_item(101)]},
            (None, 2): {"total_pages": 2, "results": [_item(102)]},
        }
    )
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )

    with caplog.at_level(logging.INFO, logger="scripts.refresh_signals"):
        exit_code = _run_main(monkeypatch, test_settings, ["promote", "--max-requests", "2"])

    assert exit_code == 0
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 101)) is not None
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 102)) is None
    assert any(
        record.levelno == logging.WARNING and getattr(record, "budget_exhausted", None) is True
        for record in caplog.records
    )
    finished = [record for record in caplog.records if "catalogue promotion finished" in record.getMessage()]
    assert finished[-1].budget_stopped == 1
    assert finished[-1].inserted == 1
    assert finished[-1].discovered == 1


def test_main_daily_uses_the_requested_date(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = FakeDailySource([])
    monkeypatch.setattr(refresh_signals_script, "tmdb_daily_export_client", lambda: source)

    exit_code = _run_main(monkeypatch, test_settings, ["daily", "--date", "2026-01-02", "--fallback-days", "0"])

    assert exit_code == 0
    assert source.requested == [date(2026, 1, 2)]


def test_main_promote_max_pages_caps_pagination(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _promote_client(
        {
            (None, 1): {"total_pages": 3, "results": [_item(101)]},
            (None, 2): {"total_pages": 3, "results": [_item(102)]},
            (None, 3): {"total_pages": 3, "results": [_item(103)]},
        }
    )
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )

    exit_code = _run_main(monkeypatch, test_settings, ["promote", "--max-pages", "1"])

    assert exit_code == 0
    assert {page for page, _, _ in client.calls} == {1}
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 101)) is not None
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 102)) is None


def test_main_promote_enqueues_embeddings_when_tier_flag_off(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    client = _promote_client({(None, 1): {"total_pages": 1, "results": [_item(11)]}})
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    monkeypatch.setattr(refresh_signals_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )
    monkeypatch.setattr(sys, "argv", ["refresh_signals.py", "promote"])

    assert refresh_signals_script.main() == 0
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11))
    assert movie is not None
    assert enqueued == [movie.id]


def test_main_promote_skips_embedding_enqueue_when_tier_flag_on(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    gated_settings = test_settings.model_copy(update={"embedding_tier_enabled": True})
    client = _promote_client({(None, 1): {"total_pages": 1, "results": [_item(12)]}})
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    monkeypatch.setattr(refresh_signals_script, "get_settings", lambda: gated_settings)
    monkeypatch.setattr(
        refresh_signals_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )
    monkeypatch.setattr(sys, "argv", ["refresh_signals.py", "promote"])

    assert refresh_signals_script.main() == 0
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 12)) is not None
    assert enqueued == []
