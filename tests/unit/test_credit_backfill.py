import contextlib
import logging
import sys

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.movie import Movie
from scripts import backfill_credits as credits_script
from scripts.backfill_credits import CreditBackfillStats, _movies, backfill_credits, main

DETAILS = {
    "credits": {
        "crew": [
            {"name": "Denis Villeneuve", "job": "Director"},
            {"name": "Jon Spaihts", "job": "Screenplay"},
        ],
        "cast": [{"name": "Timothée Chalamet"}, {"name": "Rebecca Ferguson"}],
    }
}


class FakeClient:
    def __init__(self, details: dict[int, dict[str, object]]) -> None:
        self.details = details

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        return self.details.get(tmdb_id)


def test_missing_scope_includes_partial_credits(sync_session: Session) -> None:
    empty = Movie(tmdb_id=920101, title="Empty", media_type="movie")
    partial = Movie(tmdb_id=920102, title="Partial", media_type="movie", director="Existing Director")
    complete = Movie(
        tmdb_id=920103,
        title="Complete",
        media_type="movie",
        director="Director",
        writers="Writer",
        actors="Actor",
    )
    adult = Movie(tmdb_id=920104, title="Adult", media_type="movie", adult=True)
    no_tmdb = Movie(title="No TMDB id", media_type="movie")
    sync_session.add_all([empty, partial, complete, adult, no_tmdb])
    sync_session.commit()

    assert [movie.id for movie in _movies(sync_session, "missing", 10)] == [empty.id, partial.id]
    assert [movie.id for movie in _movies(sync_session, "missing", 1)] == [empty.id]
    assert [movie.id for movie in _movies(sync_session, "all", 10)] == [
        empty.id,
        partial.id,
        complete.id,
    ]


def test_backfill_credits_updates_missing_and_counts_failures(sync_session: Session) -> None:
    missing = Movie(tmdb_id=920201, title="Missing", media_type="movie")
    partial = Movie(tmdb_id=920202, title="Partial", media_type="movie", director="Existing Director")
    complete = Movie(
        tmdb_id=920203,
        title="Complete",
        media_type="movie",
        director="Director",
        writers="Writer",
        actors="Actor",
    )
    failing = Movie(tmdb_id=920204, title="Failing", media_type="movie")
    sync_session.add_all([missing, partial, complete, failing])
    sync_session.commit()
    client = FakeClient(
        {
            920201: DETAILS,
            920202: DETAILS,
            920203: DETAILS,
        }
    )

    stats = backfill_credits(sync_session, client, [missing, partial, complete, failing])

    assert stats == CreditBackfillStats(updated=2, skipped=1, failed=1)
    refreshed = {
        movie.id: movie for movie in sync_session.scalars(select(Movie).where(Movie.tmdb_id.in_([920201, 920202])))
    }
    assert refreshed[missing.id].director == "Denis Villeneuve"
    assert refreshed[missing.id].actors == "Timothée Chalamet, Rebecca Ferguson"
    assert refreshed[partial.id].director == "Existing Director"
    assert refreshed[partial.id].writers == "Jon Spaihts"


def test_main_dry_run_lists_the_missing_scope(
    monkeypatch: pytest.MonkeyPatch,
    sync_session: Session,
    test_database: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    movie = Movie(tmdb_id=920301, title="Dry run", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    monkeypatch.setattr("scripts.backfill_credits.get_settings", lambda: test_database)
    monkeypatch.setattr(sys, "argv", ["backfill_credits.py", "--dry-run", "--limit", "10"])

    main()

    output = capsys.readouterr().out
    assert "dry run: 1 movies in scope=missing" in output
    assert "920301 Dry run" in output


def test_main_exits_one_when_details_are_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    sync_session: Session,
    test_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sync_session.add(Movie(tmdb_id=920401, title="Failing", media_type="movie"))
    sync_session.commit()
    settings = test_settings.model_copy(update={"tmdb_api_key": SecretStr("test-key")})
    monkeypatch.setattr(credits_script, "get_settings", lambda: settings)
    monkeypatch.setattr(
        credits_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(FakeClient({})),
    )
    monkeypatch.setattr(sys, "argv", ["backfill_credits.py", "--scope", "missing", "--limit", "10"])

    with caplog.at_level(logging.WARNING, logger="scripts.backfill_credits"):
        assert main() == 1

    finished = [record for record in caplog.records if "credit backfill finished" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].failed == 1


def test_main_exits_zero_when_credits_land(
    monkeypatch: pytest.MonkeyPatch,
    sync_session: Session,
    test_settings: Settings,
) -> None:
    sync_session.add(Movie(tmdb_id=920402, title="Landing", media_type="movie"))
    sync_session.commit()
    settings = test_settings.model_copy(update={"tmdb_api_key": SecretStr("test-key")})
    monkeypatch.setattr(credits_script, "get_settings", lambda: settings)
    monkeypatch.setattr(
        credits_script,
        "sync_tmdb_client",
        lambda settings: contextlib.nullcontext(FakeClient({920402: DETAILS})),
    )
    monkeypatch.setattr(sys, "argv", ["backfill_credits.py", "--scope", "missing", "--limit", "10"])

    assert main() == 0
