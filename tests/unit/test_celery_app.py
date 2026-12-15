from pathlib import Path

from app.celery_app import create_celery_app
from app.core.config import Settings
from app.tasks.health import ping


def test_celery_uses_the_configured_broker_and_ignores_results() -> None:
    app = create_celery_app(Settings(_env_file=None))

    assert app.conf.broker_url == "redis://127.0.0.1:6379/1"
    assert app.conf.task_serializer == "json"
    assert app.conf.task_ignore_result is True
    assert app.conf.task_acks_late is True
    assert "dispatch-email-outbox" in app.conf.beat_schedule
    assert "sync-recent-movies" in app.conf.beat_schedule
    assert "sync-recent-series" in app.conf.beat_schedule
    assert "app.tasks.search_events" in app.conf.include
    assert app.conf.beat_schedule["cleanup-search-events"]["task"] == "watchlog.search.cleanup_events"
    schedule = app.conf.beat_schedule["cleanup-search-events"]["schedule"]
    assert schedule.hour == {3}
    assert schedule.minute == {30}
    assert app.conf.beat_schedule["refresh-daily-popularity"]["task"] == "watchlog.catalog.refresh_daily_popularity"
    popularity_schedule = app.conf.beat_schedule["refresh-daily-popularity"]["schedule"]
    assert popularity_schedule.hour == {4}
    assert popularity_schedule.minute == {30}
    assert app.conf.beat_schedule["promote-catalogue"]["task"] == "watchlog.catalog.promote_catalogue"
    promote_schedule = app.conf.beat_schedule["promote-catalogue"]["schedule"]
    assert promote_schedule.day_of_week == {1}
    assert promote_schedule.hour == {6}
    assert promote_schedule.minute == {0}
    assert app.conf.beat_schedule["fill-external-scores"]["task"] == "watchlog.catalog.fill_external_scores"
    fill_schedule = app.conf.beat_schedule["fill-external-scores"]["schedule"]
    assert fill_schedule.hour == {5}
    assert fill_schedule.minute == {45}


def test_signal_settings_default_to_disabled_jobs() -> None:
    defaults = Settings(_env_file=None)

    assert defaults.signal_daily_popularity_enabled is False
    assert defaults.signal_promotion_enabled is False
    assert defaults.signal_popularity_min_votes == 100
    assert defaults.signal_promotion_min_votes == 500
    assert defaults.signal_export_fallback_days == 2
    assert defaults.mdblist_fill_enabled is False
    assert defaults.mdblist_max_batches_per_run == 10
    assert defaults.external_blend_weight == 0.0
    assert defaults.embedding_tier_enabled is False


def test_external_blend_weight_must_be_a_fraction() -> None:
    import pytest
    from pydantic import ValidationError

    for invalid in (-0.1, 1.5):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, external_blend_weight=invalid)
    assert Settings(_env_file=None, external_blend_weight=1.0).external_blend_weight == 1.0


def test_ping_task_runs_without_a_broker() -> None:
    result = ping.apply()

    assert result.get() == "pong"


def test_production_compose_allowlist_covers_deck_flags() -> None:
    compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8")
    expected = {
        "WATCHLOG_DECK_TIER_ENABLED": "false",
        "WATCHLOG_SIGNAL_DAILY_POPULARITY_ENABLED": "false",
        "WATCHLOG_SIGNAL_PROMOTION_ENABLED": "false",
        "WATCHLOG_SIGNAL_POPULARITY_MIN_VOTES": "100",
        "WATCHLOG_SIGNAL_PROMOTION_MIN_VOTES": "500",
        "WATCHLOG_SIGNAL_EXPORT_FALLBACK_DAYS": "2",
        "MDBLIST_API_KEY": "",
        "WATCHLOG_MDBLIST_FILL_ENABLED": "false",
        "WATCHLOG_MDBLIST_MAX_BATCHES_PER_RUN": "10",
        "WATCHLOG_EXTERNAL_BLEND_WEIGHT": "0",
        "WATCHLOG_EMBEDDING_TIER_ENABLED": "false",
    }
    for key, default in expected.items():
        assert f"{key}: ${{{key}:-{default}}}" in compose
