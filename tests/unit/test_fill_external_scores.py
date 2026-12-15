import contextlib
import logging
import sys

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.movie import Movie
from scripts import fill_external_scores as fill_script
from scripts.fill_external_scores import build_parser
from tests.unit.fakes import FakeExternalRatingsClient, external_title, seed_movie


def _run_main(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
    argv: list[str],
) -> int:
    monkeypatch.setattr(fill_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr(sys, "argv", ["fill_external_scores.py", *argv])
    return fill_script.main()


def _seed(sync_session: Session, tmdb_id: int) -> None:
    seed_movie(sync_session, tmdb_id, tmdb_score=8.0)


def _client_for(
    tmdb_ids: list[int],
    *,
    quota_after: int | None = None,
    fail: bool = False,
) -> FakeExternalRatingsClient:
    client = FakeExternalRatingsClient(quota_after=quota_after, fail=fail)
    client.titles = {tmdb_id: external_title(tmdb_id) for tmdb_id in tmdb_ids}
    return client


def test_parser_defaults_come_from_settings() -> None:
    settings = Settings(_env_file=None, mdblist_max_batches_per_run=3)

    args = build_parser(settings).parse_args([])

    assert args.max_batches == 3
    assert args.batch_size == 200


def test_main_quota_stop_is_a_clean_exit(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _seed(sync_session, 401)
    _seed(sync_session, 402)
    client = _client_for([401, 402], quota_after=1)
    monkeypatch.setattr(
        fill_script,
        "mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    with caplog.at_level(logging.INFO, logger="scripts.fill_external_scores"):
        exit_code = _run_main(monkeypatch, test_settings, ["--batch-size", "1"])

    assert exit_code == 0
    finished = [record for record in caplog.records if "external score fill finished" in record.getMessage()]
    assert finished[-1].quota_stopped == 1
    assert finished[-1].titles == 1


def test_main_failed_batch_fails_the_run(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed(sync_session, 501)
    client = _client_for([501], fail=True)
    monkeypatch.setattr(
        fill_script,
        "mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    exit_code = _run_main(monkeypatch, test_settings, [])

    assert exit_code == 1
    sync_session.expire_all()
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 501))
    assert movie is not None
    assert movie.external_synced_at is None


def test_main_success_exits_zero(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed(sync_session, 601)
    client = _client_for([601])
    monkeypatch.setattr(
        fill_script,
        "mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    exit_code = _run_main(monkeypatch, test_settings, [])

    assert exit_code == 0
    sync_session.expire_all()
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 601))
    assert movie is not None
    assert movie.external_score == pytest.approx(8.0)


def test_main_max_batches_limits_the_run(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_movie(sync_session, 701, tmdb_score=9.0)
    seed_movie(sync_session, 702, tmdb_score=8.0)
    client = _client_for([701, 702])
    monkeypatch.setattr(
        fill_script,
        "mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    exit_code = _run_main(monkeypatch, test_settings, ["--batch-size", "1", "--max-batches", "1"])

    assert exit_code == 0
    assert client.requested == [[701]]
    sync_session.expire_all()
    synced = sync_session.scalar(select(func.count()).select_from(Movie).where(Movie.external_synced_at.is_not(None)))
    assert synced == 1
