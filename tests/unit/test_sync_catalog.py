import contextlib
import logging
import sys
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.movie import Movie
from app.services.catalog import discover_window
from scripts import sync_catalog as sync_catalog_script
from scripts.sync_catalog import BudgetClient, BudgetExhaustedError, build_parser


class FakeClient:
    def __init__(self) -> None:
        self.min_votes: list[int] = []

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object]:
        self.min_votes.append(min_votes)
        return {"total_pages": 1, "results": []}

    def discover_by_votes(
        self,
        page: int = 1,
        min_votes: int = 500,
        genre_id: int | None = None,
    ) -> dict[str, object]:
        self.min_votes.append(min_votes)
        return {"total_pages": 1, "results": []}

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        return {"id": tmdb_id, "title": "A Film"}


def test_budget_client_stops_after_the_budget() -> None:
    client = BudgetClient(FakeClient(), budget=2)

    assert client.discover("movie", date(2026, 1, 1), date(2026, 1, 2)) is not None
    assert client.get_details(1, "movie") is not None
    assert client.used == 2
    assert client.exhausted is True
    with pytest.raises(BudgetExhaustedError):
        client.discover("movie", date(2026, 1, 1), date(2026, 1, 2))
    with pytest.raises(BudgetExhaustedError):
        client.get_details(2, "movie")
    assert client.used == 2


def test_budget_client_spends_on_discover_by_votes() -> None:
    inner = FakeClient()
    client = BudgetClient(inner, budget=1)

    assert client.discover_by_votes(page=1, min_votes=500, genre_id=28) is not None
    assert client.used == 1
    assert client.exhausted is True
    assert inner.min_votes == [500]
    with pytest.raises(BudgetExhaustedError):
        client.discover_by_votes(page=2, min_votes=500, genre_id=28)


def test_budget_client_satisfies_the_discover_window_interface() -> None:
    inner = FakeClient()
    client = BudgetClient(inner, budget=10)

    window = discover_window(client, "movie", date(2026, 1, 1), date(2026, 1, 2), min_votes=10)

    assert window is not None
    assert window.complete is True
    assert inner.min_votes == [10]


def test_parser_defaults() -> None:
    args = build_parser().parse_args([])

    assert args.media_type == "movie"
    assert args.since is None
    assert args.until is None
    assert args.max_pages == 500
    assert args.max_requests == 10_000
    assert args.min_votes == 0
    assert args.dry_run is False


def test_parser_accepts_min_votes() -> None:
    args = build_parser().parse_args(["--min-votes", "10"])

    assert args.min_votes == 10


class ScriptFakeClient:
    def __init__(
        self,
        discover_result: dict[str, object] | None,
        later_pages_result: dict[str, object] | None = None,
    ) -> None:
        self._discover_result = discover_result
        self._later_pages_result = later_pages_result

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object] | None:
        return self._discover_result if page == 1 else self._later_pages_result

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        return {
            "id": tmdb_id,
            "title": "Budget Film",
            "status": "Released",
            "overview": "A newly released film.",
            "adult": False,
            "release_date": "2026-01-15",
        }


def _run_main(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
    client: ScriptFakeClient,
    argv: list[str],
) -> int:
    monkeypatch.setattr(sync_catalog_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr(
        sync_catalog_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", lambda movie_id: None)
    monkeypatch.setattr(sys, "argv", ["sync_catalog.py", *argv])
    return sync_catalog_script.main()


def test_main_budget_stop_is_a_clean_exit(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = ScriptFakeClient({"total_pages": 1, "results": [{"id": 991}, {"id": 992}]})

    with caplog.at_level(logging.WARNING, logger="scripts.sync_catalog"):
        exit_code = _run_main(
            monkeypatch,
            test_settings,
            client,
            ["--since", "2026-01-01", "--until", "2026-01-31", "--max-requests", "2"],
        )

    assert exit_code == 0
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id.in_([991, 992]))) is None
    assert any(
        record.levelno == logging.WARNING and getattr(record, "resume_from", None) == "2026-01-01"
        for record in caplog.records
    )


def test_main_discovery_unavailable_fails_the_run(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = ScriptFakeClient(None)

    with caplog.at_level(logging.WARNING, logger="scripts.sync_catalog"):
        exit_code = _run_main(
            monkeypatch,
            test_settings,
            client,
            ["--since", "2026-01-01", "--until", "2026-01-31"],
        )

    assert exit_code == 1
    finished = [record for record in caplog.records if "catalogue sync finished" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].failed == 1


def test_main_successful_import_exits_zero(
    sync_session: Session, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ScriptFakeClient({"total_pages": 1, "results": [{"id": 992}]})

    exit_code = _run_main(
        monkeypatch,
        test_settings,
        client,
        ["--since", "2026-01-01", "--until", "2026-01-31"],
    )

    assert exit_code == 0
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 992)) is not None


def test_main_dry_run_discovery_unavailable_fails_the_run(
    sync_session: Session, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ScriptFakeClient(None)

    exit_code = _run_main(
        monkeypatch,
        test_settings,
        client,
        ["--since", "2026-01-01", "--until", "2026-01-31", "--dry-run"],
    )

    assert exit_code == 1


def test_main_dry_run_clean_exits_zero(
    sync_session: Session, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = ScriptFakeClient({"total_pages": 1, "results": []})

    exit_code = _run_main(
        monkeypatch,
        test_settings,
        client,
        ["--since", "2026-01-01", "--until", "2026-01-31", "--dry-run"],
    )

    assert exit_code == 0


def test_main_dry_run_budget_stop_is_a_clean_exit(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = ScriptFakeClient({"total_pages": 1, "results": []})

    with caplog.at_level(logging.WARNING, logger="scripts.sync_catalog"):
        exit_code = _run_main(
            monkeypatch,
            test_settings,
            client,
            ["--since", "2026-01-01", "--until", "2026-02-28", "--dry-run", "--max-requests", "1"],
        )

    assert exit_code == 0
    assert any(
        record.levelno == logging.WARNING and getattr(record, "resume_from", None) == "2026-02-01"
        for record in caplog.records
    )


def test_main_dry_run_incomplete_window_warns_but_exits_zero(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = ScriptFakeClient({"total_pages": 2, "results": [{"id": 993}]}, later_pages_result=None)

    with caplog.at_level(logging.WARNING, logger="scripts.sync_catalog"):
        exit_code = _run_main(
            monkeypatch,
            test_settings,
            client,
            ["--since", "2026-01-01", "--until", "2026-01-31", "--dry-run"],
        )

    assert exit_code == 0
    assert any(
        record.levelno == logging.WARNING
        and "catalogue dry-run window" in record.getMessage()
        and getattr(record, "complete", None) is False
        for record in caplog.records
    )


def test_main_enqueues_embeddings_when_tier_flag_off(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    client = ScriptFakeClient({"total_pages": 1, "results": [{"id": 994}]})
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    monkeypatch.setattr(sync_catalog_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr(
        sync_catalog_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )
    monkeypatch.setattr(sys, "argv", ["sync_catalog.py", "--since", "2026-01-01", "--until", "2026-01-31"])

    assert sync_catalog_script.main() == 0
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 994))
    assert movie is not None
    assert enqueued == [movie.id]


def test_main_skips_embedding_enqueue_when_tier_flag_on(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    gated_settings = test_settings.model_copy(update={"embedding_tier_enabled": True})
    client = ScriptFakeClient({"total_pages": 1, "results": [{"id": 995}]})
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    monkeypatch.setattr(sync_catalog_script, "get_settings", lambda: gated_settings)
    monkeypatch.setattr(
        sync_catalog_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(client),
    )
    monkeypatch.setattr(sys, "argv", ["sync_catalog.py", "--since", "2026-01-01", "--until", "2026-01-31"])

    assert sync_catalog_script.main() == 0
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 995)) is not None
    assert enqueued == []
