import contextlib
import sys
from collections.abc import Callable

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from scripts import backfill_watch_providers as watch_script


class FakeWatchClient:
    def get_watch_providers(self, tmdb_id: int, media_type: str) -> None:
        return None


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
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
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

    assert watch_script.main() == 1
