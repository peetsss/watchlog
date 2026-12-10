from app.celery_app import celery_app
from app.tasks import embeddings  # noqa: F401


def test_embedding_tasks_are_registered() -> None:
    assert "watchlog.embeddings.sweep" in celery_app.tasks
    assert "watchlog.embeddings.refresh_movie" in celery_app.tasks


def test_embedding_sweep_is_scheduled() -> None:
    schedule = celery_app.conf.beat_schedule["sweep-movie-embeddings"]

    assert schedule["task"] == "watchlog.embeddings.sweep"
