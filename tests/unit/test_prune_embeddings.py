import logging
import sys

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.embedding import EMBED_DIMENSIONS, EMBEDDING_HNSW_INDEX, MovieEmbedding
from app.models.group import Group, GroupMovie
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.services.embeddings import prune_out_of_tier_embeddings
from scripts import prune_embeddings as prune_script


def _embedding(movie_id: int) -> MovieEmbedding:
    return MovieEmbedding(
        movie_id=movie_id,
        model="harrier-0.6b:f16",
        model_digest="harrier-0.6b-f16",
        dimensions=EMBED_DIMENSIONS,
        source_digest="digest",
        embedding=[0.1] * EMBED_DIMENSIONS,
    )


def _movie(tmdb_id: int, title: str, *, vote_count: int | None = 1000, tmdb_score: float = 7.0) -> Movie:
    return Movie(
        tmdb_id=tmdb_id,
        title=title,
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        adult=False,
        vote_count=vote_count,
        tmdb_score=tmdb_score,
    )


def _seed_mixed_catalogue(sync_session: Session) -> tuple[Movie, Movie, Movie, Movie]:
    tier_one = _movie(1, "Tier One")
    group_film = _movie(2, "Group Film", vote_count=5, tmdb_score=3.0)
    winner = _movie(3, "Winner Film", vote_count=None, tmdb_score=3.0)
    out_of_tier = _movie(4, "Out Film", vote_count=5, tmdb_score=3.0)
    group = Group(name="Friday Film Club")
    sync_session.add_all([tier_one, group_film, winner, out_of_tier, group])
    sync_session.flush()
    sync_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=group_film.id, status="up_next"),
            Lobby(
                type="open",
                status="finished",
                pool_strategy="popular",
                pool=[],
                finalists=[],
                winner_movie_ids=[winner.id],
            ),
            _embedding(tier_one.id),
            _embedding(group_film.id),
            _embedding(winner.id),
            _embedding(out_of_tier.id),
        ]
    )
    sync_session.commit()
    return tier_one, group_film, winner, out_of_tier


def _recording_statements(sync_session: Session) -> list[str]:
    statements: list[str] = []

    def capture(
        conn: object, cursor: object, statement: str, parameters: object, context: object, executemany: bool
    ) -> None:
        statements.append(statement)

    event.listen(sync_session.get_bind(), "before_cursor_execute", capture)
    return statements


def test_prune_dry_run_reports_counts_without_deleting(sync_session: Session) -> None:
    _seed_mixed_catalogue(sync_session)
    statements = _recording_statements(sync_session)

    stats = prune_out_of_tier_embeddings(sync_session, dry_run=True)

    assert stats == {"pruned": 1, "kept": 3}
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 4
    assert not any("REINDEX" in statement for statement in statements)


def test_prune_deletes_out_of_tier_rows_and_rebuilds_the_index(sync_session: Session) -> None:
    tier_one, group_film, winner, out_of_tier = _seed_mixed_catalogue(sync_session)
    statements = _recording_statements(sync_session)

    stats = prune_out_of_tier_embeddings(sync_session)

    assert stats == {"pruned": 1, "kept": 3}
    sync_session.expire_all()
    remaining = set(sync_session.scalars(select(MovieEmbedding.movie_id)))
    assert remaining == {tier_one.id, group_film.id, winner.id}
    reindex_count = sum(1 for statement in statements if f"REINDEX INDEX {EMBEDDING_HNSW_INDEX}" in statement)
    assert reindex_count == 1
    assert prune_out_of_tier_embeddings(sync_session) == {"pruned": 0, "kept": 3}
    assert sum(1 for statement in statements if f"REINDEX INDEX {EMBEDDING_HNSW_INDEX}" in statement) == 1


def test_prune_dry_run_never_reindexes_even_with_reindex_flag(sync_session: Session) -> None:
    _seed_mixed_catalogue(sync_session)
    statements = _recording_statements(sync_session)

    stats = prune_out_of_tier_embeddings(sync_session, dry_run=True, reindex=True)

    assert stats == {"pruned": 1, "kept": 3}
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 4
    assert not any("REINDEX" in statement for statement in statements)


def test_prune_handles_an_empty_table(sync_session: Session) -> None:
    statements = _recording_statements(sync_session)

    assert prune_out_of_tier_embeddings(sync_session) == {"pruned": 0, "kept": 0}
    assert not any("REINDEX" in statement for statement in statements)


def test_prune_reindex_flag_rebuilds_index_when_nothing_is_pruned(sync_session: Session) -> None:
    kept = _movie(1, "Tier One")
    sync_session.add(kept)
    sync_session.flush()
    sync_session.add(_embedding(kept.id))
    sync_session.commit()
    statements = _recording_statements(sync_session)

    stats = prune_out_of_tier_embeddings(sync_session, reindex=True)

    assert stats == {"pruned": 0, "kept": 1}
    assert any(f"REINDEX INDEX {EMBEDDING_HNSW_INDEX}" in statement for statement in statements)


def test_main_reindex_flag_rebuilds_when_nothing_is_pruned(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    kept = _movie(1, "Tier One")
    sync_session.add(kept)
    sync_session.flush()
    sync_session.add(_embedding(kept.id))
    sync_session.commit()
    statements: list[str] = []

    def capture(
        conn: object, cursor: object, statement: str, parameters: object, context: object, executemany: bool
    ) -> None:
        statements.append(statement)

    def recording_create_engine(url: str, **kwargs: object) -> object:
        created = create_engine(url, **kwargs)
        event.listen(created, "before_cursor_execute", capture)
        return created

    monkeypatch.setattr(prune_script, "create_engine", recording_create_engine)
    monkeypatch.setattr(prune_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr(sys, "argv", ["prune_embeddings.py", "--reindex"])

    with caplog.at_level(logging.INFO, logger="scripts.prune_embeddings"):
        exit_code = prune_script.main()

    assert exit_code == 0
    assert any(f"REINDEX INDEX {EMBEDDING_HNSW_INDEX}" in statement for statement in statements)
    finished = [record for record in caplog.records if "embedding prune finished" in record.getMessage()]
    assert finished[-1].pruned == 0


def test_main_logs_counters_and_deletes_rows(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tier_one, group_film, winner, _ = _seed_mixed_catalogue(sync_session)
    monkeypatch.setattr(prune_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr(sys, "argv", ["prune_embeddings.py"])

    with caplog.at_level(logging.INFO, logger="scripts.prune_embeddings"):
        exit_code = prune_script.main()

    assert exit_code == 0
    finished = [record for record in caplog.records if "embedding prune finished" in record.getMessage()]
    assert finished[-1].pruned == 1
    assert finished[-1].kept == 3
    sync_session.expire_all()
    remaining = set(sync_session.scalars(select(MovieEmbedding.movie_id)))
    assert remaining == {tier_one.id, group_film.id, winner.id}


def test_main_dry_run_flag_keeps_rows(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _seed_mixed_catalogue(sync_session)
    monkeypatch.setattr(prune_script, "get_settings", lambda: test_settings)
    monkeypatch.setattr(sys, "argv", ["prune_embeddings.py", "--dry-run"])

    with caplog.at_level(logging.INFO, logger="scripts.prune_embeddings"):
        exit_code = prune_script.main()

    assert exit_code == 0
    finished = [record for record in caplog.records if "embedding prune finished" in record.getMessage()]
    assert finished[-1].pruned == 1
    assert finished[-1].dry_run is True
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 4
