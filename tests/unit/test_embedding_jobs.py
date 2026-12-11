import logging
from types import SimpleNamespace

from app.services import embedding_jobs
from app.tasks import embeddings  # noqa: F401


def test_enqueue_movie_embedding_calls_the_task(monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(embedding_jobs, "get_settings", lambda: SimpleNamespace(embedding_refresh_enabled=True))
    monkeypatch.setattr(
        "app.tasks.embeddings.refresh_movie_embedding.delay",
        lambda movie_id: calls.append(movie_id),
    )

    embedding_jobs.enqueue_movie_embedding(7)

    assert calls == [7]


def test_enqueue_movie_embedding_respects_the_toggle(monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(embedding_jobs, "get_settings", lambda: SimpleNamespace(embedding_refresh_enabled=False))
    monkeypatch.setattr(
        "app.tasks.embeddings.refresh_movie_embedding.delay",
        lambda movie_id: calls.append(movie_id),
    )

    embedding_jobs.enqueue_movie_embedding(7)

    assert calls == []


def test_enqueue_movie_embedding_swallows_broker_failure(monkeypatch, caplog) -> None:
    monkeypatch.setattr(embedding_jobs, "get_settings", lambda: SimpleNamespace(embedding_refresh_enabled=True))

    def fail(movie_id: int) -> None:
        raise RuntimeError("broker down")

    monkeypatch.setattr("app.tasks.embeddings.refresh_movie_embedding.delay", fail)

    with caplog.at_level(logging.ERROR):
        embedding_jobs.enqueue_movie_embedding(7)

    assert "Failed to enqueue" in caplog.text
