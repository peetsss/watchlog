import contextlib
import logging
import sys

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.embedding import MovieEmbedding
from app.models.movie import Movie
from app.services.embeddings import DEFAULT_MODEL, DEFAULT_MODEL_DIGEST, EMBED_DIMENSIONS
from scripts import embed_movies as embed_movies_script
from scripts.embed_movies import main, run_verify


def test_rejects_zero_batch_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--batch-size", "0"])

    with pytest.raises(SystemExit, match="--batch-size must be positive"):
        main()


def test_rejects_wrong_dimensions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--dimensions", "2048"])

    with pytest.raises(SystemExit, match="--dimensions"):
        main()


def test_rejects_non_positive_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--ollama-timeout", "0"])

    with pytest.raises(SystemExit, match="--ollama-timeout must be positive"):
        main()


def test_rejects_negative_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--limit", "-1"])

    with pytest.raises(SystemExit, match="--limit"):
        main()


def test_main_passes_the_embedding_tier_flag(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    gated_settings = test_settings.model_copy(update={"embedding_tier_enabled": True})

    def fake_backfill(session: object, client: object, **kwargs: object) -> dict[str, int]:
        captured.update(kwargs)
        return {"scanned": 2, "stale": 1, "embedded": 1, "unchanged": 1, "failed": 0}

    monkeypatch.setattr(embed_movies_script, "Settings", lambda: gated_settings)
    monkeypatch.setattr(embed_movies_script.httpx, "Client", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(embed_movies_script, "backfill_embeddings", fake_backfill)
    monkeypatch.setattr(sys, "argv", ["embed_movies.py"])

    assert main() == 0
    assert captured["tier_enabled"] is True


def test_main_coverage_reports_tier_and_bucket_rows(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    movie = Movie(
        tmdb_id=1,
        title="Covered",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        adult=False,
        vote_count=900,
        tmdb_score=7.0,
    )
    sync_session.add(movie)
    sync_session.flush()
    sync_session.add(
        MovieEmbedding(
            movie_id=movie.id,
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
            dimensions=EMBED_DIMENSIONS,
            source_digest="x",
            embedding=[0.5] * EMBED_DIMENSIONS,
        )
    )
    sync_session.commit()
    monkeypatch.setattr(embed_movies_script, "Settings", lambda: test_settings)
    monkeypatch.setattr(sys, "argv", ["embed_movies.py", "--coverage"])

    with caplog.at_level(logging.INFO, logger="scripts.embed_movies"):
        assert main() == 0

    tier_one_rows = [
        record
        for record in caplog.records
        if getattr(record, "tier", None) == "tier_1" and getattr(record, "vote_bucket", None) == "500-1999"
    ]
    assert tier_one_rows
    assert tier_one_rows[-1].movies == 1
    assert tier_one_rows[-1].embedded == 1
    assert tier_one_rows[-1].coverage == pytest.approx(1.0)


def test_verify_exits_when_no_active_embeddings(sync_session: Session) -> None:
    with pytest.raises(SystemExit, match="no embeddings"):
        run_verify(sync_session, DEFAULT_MODEL, DEFAULT_MODEL_DIGEST)


def test_main_exits_one_when_batches_failed(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(embed_movies_script, "Settings", lambda: test_settings)
    monkeypatch.setattr(embed_movies_script.httpx, "Client", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(
        embed_movies_script,
        "backfill_embeddings",
        lambda *args, **kwargs: {"scanned": 3, "stale": 2, "embedded": 1, "unchanged": 1, "failed": 2},
    )
    monkeypatch.setattr(sys, "argv", ["embed_movies.py"])

    with caplog.at_level(logging.WARNING, logger="scripts.embed_movies"):
        assert main() == 1

    finished = [record for record in caplog.records if "embedding backfill finished" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].failed == 2


def test_main_exits_zero_when_batches_succeed(
    sync_session: Session, test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    def fake_backfill(session: object, client: object, **kwargs: object) -> dict[str, int]:
        captured.update(kwargs)
        return {"scanned": 3, "stale": 3, "embedded": 3, "unchanged": 0, "failed": 0}

    monkeypatch.setattr(embed_movies_script, "Settings", lambda: test_settings)
    monkeypatch.setattr(embed_movies_script.httpx, "Client", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(embed_movies_script, "backfill_embeddings", fake_backfill)
    monkeypatch.setattr(sys, "argv", ["embed_movies.py"])

    assert main() == 0
    assert captured["tier_enabled"] is test_settings.embedding_tier_enabled


def test_verify_accepts_active_embeddings(sync_session: Session) -> None:
    movie = Movie(tmdb_id=1, title="One")
    sync_session.add(movie)
    sync_session.commit()
    sync_session.add(
        MovieEmbedding(
            movie_id=movie.id,
            model=DEFAULT_MODEL,
            model_digest=DEFAULT_MODEL_DIGEST,
            dimensions=EMBED_DIMENSIONS,
            source_digest="x",
            embedding=[0.5] * EMBED_DIMENSIONS,
        )
    )
    sync_session.commit()

    run_verify(sync_session, DEFAULT_MODEL, DEFAULT_MODEL_DIGEST)
