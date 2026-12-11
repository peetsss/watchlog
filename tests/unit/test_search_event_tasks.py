from types import SimpleNamespace

from app.core.config import Settings
from app.tasks.search_events import cleanup_search_event_rows
from app.workers.runtime import dispose_worker_runtime, init_worker_runtime


def test_cleanup_task_uses_the_configured_retention(monkeypatch, test_database: Settings) -> None:
    init_worker_runtime(test_database)
    calls: list[int] = []
    monkeypatch.setattr(
        "app.tasks.search_events.get_settings",
        lambda: SimpleNamespace(search_event_retention_days=365),
    )
    monkeypatch.setattr(
        "app.tasks.search_events.cleanup_search_events",
        lambda session, *, retention_days: calls.append(retention_days) or 3,
    )
    try:
        assert cleanup_search_event_rows() == 3
    finally:
        dispose_worker_runtime()

    assert calls == [365]
