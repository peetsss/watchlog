from types import SimpleNamespace

from app.celery_app import TASK_MODULES, celery_app
from app.tasks.embeddings import refresh_movie_embedding, sweep_movie_embeddings


def test_embedding_module_is_registered() -> None:
    assert "app.tasks.embeddings" in TASK_MODULES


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
        lambda movie_ids, limit: calls.append((movie_ids, limit)) or {"processed": 1, "embedded": 1},
    )

    assert refresh_movie_embedding(7) == {"processed": 1, "embedded": 1}
    assert calls == [([7], 1)]


def test_sweep_task_uses_the_configured_limit(monkeypatch) -> None:
    calls: list[tuple[list[int] | None, int | None]] = []
    monkeypatch.setattr(
        "app.tasks.embeddings.get_settings",
        lambda: SimpleNamespace(embedding_refresh_enabled=True, embedding_sweep_limit=42),
    )
    monkeypatch.setattr(
        "app.tasks.embeddings._embed",
        lambda movie_ids, limit: calls.append((movie_ids, limit)) or {"processed": 0, "embedded": 0},
    )

    assert sweep_movie_embeddings() == {"processed": 0, "embedded": 0}
    assert calls == [(None, 42)]


def test_tasks_stop_when_the_toggle_is_off(monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        "app.tasks.embeddings.get_settings",
        lambda: SimpleNamespace(embedding_refresh_enabled=False),
    )
    monkeypatch.setattr("app.tasks.embeddings._embed", lambda *args, **kwargs: calls.append(1))

    assert refresh_movie_embedding(7) == {"processed": 0, "embedded": 0}
    assert sweep_movie_embeddings() == {"processed": 0, "embedded": 0}
    assert calls == []
