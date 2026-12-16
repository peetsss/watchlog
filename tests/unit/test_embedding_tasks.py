import logging
from types import SimpleNamespace

from app.celery_app import TASK_MODULES, celery_app
from app.core.config import Settings
from app.tasks.embeddings import _embed, refresh_movie_embedding, sweep_movie_embeddings
from app.workers.runtime import dispose_worker_runtime, init_worker_runtime


def test_embedding_module_is_registered() -> None:
    assert "app.tasks.embeddings" in TASK_MODULES
    assert "watchlog.embeddings.sweep" in celery_app.tasks
    assert "watchlog.embeddings.refresh_movie" in celery_app.tasks


def test_embedding_sweep_is_scheduled_nightly() -> None:
    schedule = celery_app.conf.beat_schedule["sweep-movie-embeddings"]

    assert schedule["task"] == "watchlog.embeddings.sweep"
    assert schedule["schedule"].hour == {3}
    assert schedule["schedule"].minute == {0}


def test_refresh_task_passes_one_movie(monkeypatch) -> None:
    calls: list[tuple[list[int] | None, int | None]] = []
    monkeypatch.setattr(
        "app.tasks.embeddings.get_settings",
        lambda: SimpleNamespace(embedding_refresh_enabled=True),
    )
    monkeypatch.setattr(
        "app.tasks.embeddings._embed",
        lambda movie_ids, limit: (
            calls.append((movie_ids, limit)) or {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
        ),
    )

    assert refresh_movie_embedding(7) == {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
    assert calls == [([7], 1)]


def test_sweep_task_uses_the_configured_limit(monkeypatch) -> None:
    calls: list[tuple[list[int] | None, int | None]] = []
    monkeypatch.setattr(
        "app.tasks.embeddings.get_settings",
        lambda: SimpleNamespace(embedding_refresh_enabled=True, embedding_sweep_limit=42),
    )
    monkeypatch.setattr(
        "app.tasks.embeddings._embed",
        lambda movie_ids, limit: (
            calls.append((movie_ids, limit)) or {"scanned": 0, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 0}
        ),
    )

    assert sweep_movie_embeddings() == {"scanned": 0, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 0}
    assert calls == [(None, 42)]


def test_tasks_stop_when_the_toggle_is_off(monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        "app.tasks.embeddings.get_settings",
        lambda: SimpleNamespace(embedding_refresh_enabled=False),
    )
    monkeypatch.setattr("app.tasks.embeddings._embed", lambda *args, **kwargs: calls.append(1))

    assert refresh_movie_embedding(7) == {"scanned": 0, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 0}
    assert sweep_movie_embeddings() == {"scanned": 0, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 0}
    assert calls == []


def test_embed_passes_settings_to_backfill(monkeypatch, test_settings: Settings) -> None:
    init_worker_runtime(test_settings)
    captured: dict[str, object] = {}

    class FakeClient:
        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    def fake_backfill(session, client, **kwargs) -> dict[str, int]:
        captured.update(kwargs)
        return {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}

    monkeypatch.setattr("app.tasks.embeddings.backfill_embeddings", fake_backfill)
    monkeypatch.setattr("app.tasks.embeddings.httpx.Client", FakeClient)
    monkeypatch.setattr("app.tasks.embeddings.get_settings", lambda: test_settings)
    try:
        assert _embed([1], 1) == {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
    finally:
        dispose_worker_runtime()

    assert captured["model"] == test_settings.embedding_model
    assert captured["model_digest"] == test_settings.embedding_model_digest
    assert captured["dimensions"] == test_settings.embedding_dimensions
    assert captured["batch_size"] == test_settings.embedding_batch_size
    assert captured["ollama_url"] == test_settings.ollama_url
    assert captured["timeout"] == test_settings.embedding_timeout_seconds
    assert captured["tier_enabled"] is False


def test_embed_passes_the_embedding_tier_flag(monkeypatch, test_settings: Settings) -> None:
    init_worker_runtime(test_settings)
    captured: dict[str, object] = {}
    gated_settings = test_settings.model_copy(update={"embedding_tier_enabled": True})

    class FakeClient:
        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    def fake_backfill(session, client, **kwargs) -> dict[str, int]:
        captured.update(kwargs)
        return {"scanned": 0, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 0}

    monkeypatch.setattr("app.tasks.embeddings.backfill_embeddings", fake_backfill)
    monkeypatch.setattr("app.tasks.embeddings.httpx.Client", FakeClient)
    monkeypatch.setattr("app.tasks.embeddings.get_settings", lambda: gated_settings)
    try:
        _embed(None, 10)
    finally:
        dispose_worker_runtime()

    assert captured["tier_enabled"] is True


def test_embed_warns_when_batches_failed(monkeypatch, test_settings: Settings, caplog) -> None:
    init_worker_runtime(test_settings)

    class FakeClient:
        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    monkeypatch.setattr(
        "app.tasks.embeddings.backfill_embeddings",
        lambda *args, **kwargs: {"scanned": 3, "stale": 2, "embedded": 1, "unchanged": 1, "failed": 2},
    )
    monkeypatch.setattr("app.tasks.embeddings.httpx.Client", FakeClient)
    monkeypatch.setattr("app.tasks.embeddings.get_settings", lambda: test_settings)
    try:
        with caplog.at_level(logging.WARNING, logger="app.tasks.embeddings"):
            assert _embed([1], 3) == {"scanned": 3, "stale": 2, "embedded": 1, "unchanged": 1, "failed": 2}
    finally:
        dispose_worker_runtime()

    assert any(
        record.levelno == logging.WARNING and "embedding refresh finished" in record.getMessage()
        for record in caplog.records
    )
