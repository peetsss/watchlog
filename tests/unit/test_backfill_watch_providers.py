import contextlib
import logging
import sys
from collections.abc import Callable

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.movie import Movie
from app.models.watch import MovieWatchProvider
from scripts import backfill_watch_providers as watch_script


class FakeWatchClient:
    def __init__(self, payload: dict[str, object] | None = None) -> None:
        self._payload = payload

    def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        return self._payload


def _settings_with_key(test_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = test_settings.model_copy(update={"tmdb_api_key": SecretStr("test-key")})
    monkeypatch.setattr(watch_script, "get_settings", lambda: settings)
    return settings


def test_main_dry_run_exits_zero(test_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    _settings_with_key(test_settings, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["backfill_watch_providers.py", "--dry-run", "--scope", "all", "--limit", "1"])

    assert watch_script.main() == 0


def test_main_exits_one_when_provider_fetch_fails(
    test_settings: Settings,
    sync_session: Session,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _settings_with_key(test_settings, monkeypatch)
    movie_factory(tmdb_id=771, title="Watch Me", media_type="movie", adult=False)
    monkeypatch.setattr(
        watch_script,
        "sync_watch_provider_client",
        lambda settings: contextlib.nullcontext(FakeWatchClient()),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["backfill_watch_providers.py", "--scope", "all", "--limit", "5", "--force"],
    )

    with caplog.at_level(logging.WARNING, logger="scripts.backfill_watch_providers"):
        assert watch_script.main() == 1

    finished = [record for record in caplog.records if "watch provider backfill finished" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].failed == 1


def test_main_exits_zero_when_providers_land(
    test_settings: Settings,
    sync_session: Session,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _settings_with_key(test_settings, monkeypatch)
    movie_factory(tmdb_id=772, title="Watch Me Too", media_type="movie", adult=False)
    payload: dict[str, object] = {
        "results": {
            "PL": {
                "link": "https://example.test/watch",
                "flatrate": [
                    {
                        "provider_id": 8,
                        "provider_name": "Example",
                        "logo_path": "/logo.jpg",
                        "display_priority": 1,
                    }
                ],
            }
        }
    }
    monkeypatch.setattr(
        watch_script,
        "sync_watch_provider_client",
        lambda settings: contextlib.nullcontext(FakeWatchClient(payload)),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["backfill_watch_providers.py", "--scope", "all", "--limit", "5", "--force"],
    )

    assert watch_script.main() == 0

    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 772))
    assert movie is not None
    providers = list(sync_session.scalars(select(MovieWatchProvider).where(MovieWatchProvider.movie_id == movie.id)))
    assert [provider.provider_id for provider in providers] == [8]
