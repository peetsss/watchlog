from app.celery_app import celery_app
from app.core.config import get_settings
from app.services.search_events import cleanup_search_events
from app.workers.runtime import get_worker_runtime


@celery_app.task(name="watchlog.search.cleanup_events")
def cleanup_search_event_rows() -> int:
    settings = get_settings()
    with get_worker_runtime().sessionmaker() as session:
        return cleanup_search_events(session, retention_days=settings.search_event_retention_days)
