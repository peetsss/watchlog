import logging
from uuid import uuid4

import pytest

from app.services import prefetch
from app.tasks import watch_providers


def test_prefetch_enqueues_the_lobby(monkeypatch: pytest.MonkeyPatch) -> None:
    queued: list[str] = []
    monkeypatch.setattr(
        watch_providers.prefetch_finalist_watch_providers,
        "delay",
        lambda lobby_id: queued.append(lobby_id),
    )
    lobby_id = uuid4()

    prefetch.prefetch_finalists()(lobby_id)

    assert queued == [str(lobby_id)]


def test_prefetch_swallows_a_broker_failure(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fail(_lobby_id: str) -> None:
        raise RuntimeError("broker down")

    monkeypatch.setattr(watch_providers.prefetch_finalist_watch_providers, "delay", fail)

    with caplog.at_level(logging.ERROR):
        prefetch.prefetch_finalists()(uuid4())

    assert "Failed to enqueue finalist watch-provider prefetch" in caplog.text
