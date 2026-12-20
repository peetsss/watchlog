from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.group import Group, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.models.watch import MovieWatchProvider, MovieWatchRegion
from app.tasks.watch_providers import (
    prefetch_finalist_watch_providers,
    refresh_movie_watch_providers,
    refresh_stale_watch_providers,
)
from app.workers.runtime import dispose_worker_runtime, init_worker_runtime

WATCH_PAYLOAD = {
    "results": {
        "PL": {
            "link": "https://www.themoviedb.org/movie/1/watch?locale=PL",
            "flatrate": [
                {
                    "provider_id": 8,
                    "provider_name": "Netflix",
                    "logo_path": "/netflix.jpg",
                    "display_priority": 1,
                }
            ],
        }
    }
}


class FakeWatchClient:
    def __enter__(self) -> FakeWatchClient:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        return WATCH_PAYLOAD


def _movie(session: Session, tmdb_id: int = 501) -> Movie:
    movie = Movie(tmdb_id=tmdb_id, title="Dune", media_type="movie")
    session.add(movie)
    session.commit()
    session.refresh(movie)
    return movie


def test_refresh_movie_watch_providers_upserts_snapshot(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session)
    monkeypatch.setattr("app.tasks.watch_providers.sync_watch_provider_client", lambda _: FakeWatchClient())
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL", True]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    region_row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    providers = list(sync_session.scalars(select(MovieWatchProvider).where(MovieWatchProvider.movie_id == movie.id)))
    assert result is True
    assert region_row is not None
    assert region_row.offer_count == 1
    assert providers[0].provider_name == "Netflix"


def test_refresh_movie_watch_providers_recovers_after_an_aborted_transaction(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, 502)

    def fail(session: Session, movie: Movie, region: str, client: object, **kwargs: object) -> None:
        session.execute(text("SELECT 1/0"))

    monkeypatch.setattr("app.tasks.watch_providers.refresh_watch_availability_sync", fail)
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL"]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert result is False
    assert row is not None
    assert row.last_error == "TMDB unavailable"
    assert row.last_attempt_at is not None


def test_prefetch_finalists_enqueues_each_movie(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session)
    lobby = Lobby(type="open", status="final_round", pool=[], finalists=[movie.id], version=0)
    sync_session.add(lobby)
    sync_session.commit()
    enqueued: list[tuple[int, str, bool]] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region, force=False: enqueued.append((movie_id, region, force)),
    )
    init_worker_runtime(test_settings)

    try:
        result = prefetch_finalist_watch_providers.apply(args=[str(lobby.id), True]).get()
    finally:
        dispose_worker_runtime()

    assert result == 1
    assert enqueued == [(movie.id, "PL", True)]


@pytest.mark.parametrize("winner_count", [0, 1, 3])
def test_prefetch_finalists_enqueues_every_winner(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    winner_count: int,
) -> None:
    finalist = _movie(sync_session, tmdb_id=800)
    winners = [_movie(sync_session, tmdb_id=810 + index) for index in range(winner_count)]
    lobby = Lobby(
        type="open",
        status="finished",
        pool=[],
        finalists=[finalist.id],
        winner_movie_ids=[movie.id for movie in winners],
        version=0,
    )
    sync_session.add(lobby)
    sync_session.commit()
    enqueued: list[tuple[int, str, bool]] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region, force=False: enqueued.append((movie_id, region, force)),
    )
    init_worker_runtime(test_settings)

    try:
        result = prefetch_finalist_watch_providers.apply(args=[str(lobby.id), True]).get()
    finally:
        dispose_worker_runtime()

    expected_movie_ids = {finalist.id, *(movie.id for movie in winners)}
    assert result == winner_count + 1
    assert set(enqueued) == {(movie_id, "PL", True) for movie_id in expected_movie_ids}


def test_prefetch_deduplicates_movies_and_participant_regions(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finalist_a = _movie(sync_session, tmdb_id=901)
    finalist_b = _movie(sync_session, tmdb_id=902)
    winner = _movie(sync_session, tmdb_id=903)
    alice = User(username="alice", password_hash="unused", region="GB")
    bob = User(username="bob", password_hash="unused", region="GB")
    carol = User(username="carol", password_hash="unused", region="US")
    sync_session.add_all([alice, bob, carol])
    sync_session.flush()
    lobby = Lobby(
        type="open",
        status="finished",
        pool=[],
        finalists=[finalist_a.id, finalist_b.id],
        winner_movie_ids=[finalist_a.id, winner.id, finalist_b.id, winner.id],
        version=0,
    )
    sync_session.add(lobby)
    sync_session.flush()
    sync_session.add_all(
        [
            LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username),
            LobbyParticipant(lobby_id=lobby.id, user_id=bob.id, display_name=bob.username),
            LobbyParticipant(lobby_id=lobby.id, user_id=carol.id, display_name=carol.username),
        ]
    )
    sync_session.commit()
    enqueued: list[tuple[int, str]] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region, force=False: enqueued.append((movie_id, region)),
    )
    init_worker_runtime(test_settings)

    try:
        result = prefetch_finalist_watch_providers.apply(args=[str(lobby.id)]).get()
    finally:
        dispose_worker_runtime()

    movie_ids = {finalist_a.id, finalist_b.id, winner.id}
    regions = {"PL", "GB", "US"}
    assert result == len(movie_ids) * len(regions)
    assert len(enqueued) == result
    assert set(enqueued) == {(movie_id, region) for movie_id in movie_ids for region in regions}


def test_prefetch_warms_each_participant_region(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=701)
    user = User(username="alice", password_hash="unused", region="GB")
    sync_session.add(user)
    sync_session.flush()
    lobby = Lobby(type="open", status="final_round", pool=[], finalists=[movie.id], version=0)
    sync_session.add(lobby)
    sync_session.flush()
    sync_session.add(LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username))
    sync_session.commit()
    enqueued: list[tuple[int, str]] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region, force=False: enqueued.append((movie_id, region)),
    )
    init_worker_runtime(test_settings)

    try:
        result = prefetch_finalist_watch_providers.apply(args=[str(lobby.id)]).get()
    finally:
        dispose_worker_runtime()

    assert result == 2
    assert set(enqueued) == {(movie.id, "PL"), (movie.id, "GB")}


def test_stale_refresh_enqueues_watchlist_movies(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session)
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    sync_session.add(GroupMovie(group_id=group.id, movie_id=movie.id))
    sync_session.commit()
    enqueued: list[int] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region: enqueued.append(movie_id),
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_stale_watch_providers.apply().get()
    finally:
        dispose_worker_runtime()

    assert result == 1
    assert enqueued == [movie.id]


def test_refresh_replaces_an_existing_snapshot(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=600)
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://old.example",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
            offer_count=1,
        )
    )
    sync_session.flush()
    sync_session.add(
        MovieWatchProvider(
            movie_id=movie.id,
            region="PL",
            offer_type="flatrate",
            provider_id=99,
            provider_name="Old Provider",
        )
    )
    sync_session.commit()
    monkeypatch.setattr("app.tasks.watch_providers.sync_watch_provider_client", lambda _: FakeWatchClient())
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL"]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    providers = list(sync_session.scalars(select(MovieWatchProvider).where(MovieWatchProvider.movie_id == movie.id)))
    assert result is True
    assert row is not None
    assert row.tmdb_link == "https://www.themoviedb.org/movie/1/watch?locale=PL"
    assert row.offer_count == 1
    assert [(provider.offer_type, provider.provider_name) for provider in providers] == [("flatrate", "Netflix")]


def test_stale_refresh_enqueues_a_stale_snapshot(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=601)
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    sync_session.add(GroupMovie(group_id=group.id, movie_id=movie.id))
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
        )
    )
    sync_session.commit()
    enqueued: list[int] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region: enqueued.append(movie_id),
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_stale_watch_providers.apply().get()
    finally:
        dispose_worker_runtime()

    assert result == 1
    assert enqueued == [movie.id]


def test_stale_refresh_skips_recent_failures_and_movies_without_tmdb_ids(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failing = _movie(sync_session, tmdb_id=606)
    missing_tmdb = _movie(sync_session, tmdb_id=None)
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    sync_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=failing.id),
            GroupMovie(group_id=group.id, movie_id=missing_tmdb.id),
        ]
    )
    sync_session.add(
        MovieWatchRegion(
            movie_id=failing.id,
            region="PL",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
            last_error="TMDB unavailable",
            last_attempt_at=datetime.now(UTC),
        )
    )
    sync_session.add(
        MovieWatchRegion(
            movie_id=missing_tmdb.id,
            region="PL",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
        )
    )
    sync_session.commit()
    enqueued: list[int] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region: enqueued.append(movie_id),
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_stale_watch_providers.apply().get()
    finally:
        dispose_worker_runtime()

    assert result == 0
    assert enqueued == []


def test_stale_refresh_limit_applies_after_the_stale_filter(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fresh = _movie(sync_session, tmdb_id=602)
    missing = _movie(sync_session, tmdb_id=603)
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    sync_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=fresh.id),
            GroupMovie(group_id=group.id, movie_id=missing.id),
        ]
    )
    sync_session.add(MovieWatchRegion(movie_id=fresh.id, region="PL", fetched_at=datetime.now(UTC)))
    sync_session.commit()
    enqueued: list[int] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region: enqueued.append(movie_id),
    )
    monkeypatch.setattr(
        "app.tasks.watch_providers.get_settings",
        lambda: test_settings.model_copy(update={"provider_refresh_limit": 1}),
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_stale_watch_providers.apply().get()
    finally:
        dispose_worker_runtime()

    assert result == 1
    assert enqueued == [missing.id]


def test_refresh_skips_a_fresh_snapshot_without_force(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=604)
    sync_session.add(MovieWatchRegion(movie_id=movie.id, region="PL", fetched_at=datetime.now(UTC)))
    sync_session.commit()
    calls = 0

    class CountingWatchClient(FakeWatchClient):
        def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
            nonlocal calls
            calls += 1
            return WATCH_PAYLOAD

    monkeypatch.setattr("app.tasks.watch_providers.sync_watch_provider_client", lambda _: CountingWatchClient())
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL"]).get()
    finally:
        dispose_worker_runtime()

    assert result is False
    assert calls == 0


def test_refresh_retries_after_backoff_expires(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=605)
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            last_error="TMDB unavailable",
            last_attempt_at=datetime.now(UTC) - timedelta(minutes=16),
        )
    )
    sync_session.commit()
    monkeypatch.setattr("app.tasks.watch_providers.sync_watch_provider_client", lambda _: FakeWatchClient())
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL"]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert result is True
    assert row is not None
    assert row.last_error is None
    assert row.fetched_at is not None


def test_stale_refresh_uses_the_default_region(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=606)
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    sync_session.add(GroupMovie(group_id=group.id, movie_id=movie.id))
    sync_session.add(MovieWatchRegion(movie_id=movie.id, region="PL", fetched_at=datetime.now(UTC)))
    sync_session.commit()
    enqueued: list[tuple[int, str]] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region: enqueued.append((movie_id, region)),
    )
    monkeypatch.setattr(
        "app.tasks.watch_providers.get_settings",
        lambda: test_settings.model_copy(update={"default_region": "US"}),
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_stale_watch_providers.apply().get()
    finally:
        dispose_worker_runtime()

    assert result == 1
    assert enqueued == [(movie.id, "US")]


def test_stale_refresh_skips_fresh_snapshots(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = _movie(sync_session, tmdb_id=601)
    fresh = _movie(sync_session, tmdb_id=602)
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    sync_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=stale.id),
            GroupMovie(group_id=group.id, movie_id=fresh.id),
        ]
    )
    sync_session.add(MovieWatchRegion(movie_id=fresh.id, region="PL", fetched_at=datetime.now(UTC)))
    sync_session.commit()
    enqueued: list[int] = []
    monkeypatch.setattr(
        "app.tasks.watch_providers.refresh_movie_watch_providers.delay",
        lambda movie_id, region: enqueued.append(movie_id),
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_stale_watch_providers.apply().get()
    finally:
        dispose_worker_runtime()

    assert result == 1
    assert enqueued == [stale.id]


def test_refresh_skips_a_recent_failure(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=603)
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            last_error="TMDB unavailable",
            last_attempt_at=datetime.now(UTC),
        )
    )
    sync_session.commit()
    calls = 0

    class CountingWatchClient(FakeWatchClient):
        def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
            nonlocal calls
            calls += 1
            return WATCH_PAYLOAD

    monkeypatch.setattr("app.tasks.watch_providers.sync_watch_provider_client", lambda _: CountingWatchClient())
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL"]).get()
    finally:
        dispose_worker_runtime()

    assert result is False
    assert calls == 0


def test_forced_refresh_bypasses_a_recent_failure(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=608)
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
            last_error="TMDB unavailable",
            last_attempt_at=datetime.now(UTC),
        )
    )
    sync_session.commit()
    calls = 0

    class CountingWatchClient(FakeWatchClient):
        def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
            nonlocal calls
            calls += 1
            return WATCH_PAYLOAD

    monkeypatch.setattr(
        "app.tasks.watch_providers.sync_watch_provider_client",
        lambda _: CountingWatchClient(),
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL", True]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert result is True
    assert calls == 1
    assert row is not None
    assert row.last_error is None
    assert row.fetched_at is not None


def test_refresh_records_a_failure_without_an_existing_snapshot(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=604)
    monkeypatch.setattr("app.tasks.watch_providers.sync_watch_provider_client", lambda _: FailingWatchClient())
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL"]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert result is False
    assert row is not None
    assert row.last_error == "TMDB unavailable"
    assert row.last_attempt_at is not None


class FailingWatchClient(FakeWatchClient):
    def get_watch_providers(self, tmdb_id: int, media_type: str) -> None:
        return None


def test_refresh_does_not_record_a_failure_over_a_newer_snapshot(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session, tmdb_id=607)
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://old.example",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
        )
    )
    sync_session.commit()
    newer: datetime | None = None
    session_factory = sessionmaker(sync_session.bind)

    class RacingFailingClient(FakeWatchClient):
        calls = 0

        def get_watch_providers(self, tmdb_id: int, media_type: str) -> None:
            nonlocal newer
            self.calls += 1
            newer = datetime.now(UTC)
            with session_factory() as other:
                row = other.get(MovieWatchRegion, (movie.id, "PL"))
                assert row is not None
                row.fetched_at = newer
                other.commit()
            return None

    client = RacingFailingClient()
    monkeypatch.setattr(
        "app.tasks.watch_providers.sync_watch_provider_client",
        lambda _: client,
    )
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL", True]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert client.calls == 1
    assert result is False
    assert row is not None
    assert newer is not None
    assert row.last_error is None
    assert row.last_attempt_at is None
    assert row.fetched_at == newer


def test_refresh_marks_the_region_failed_when_tmdb_is_unavailable(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie = _movie(sync_session)
    row = MovieWatchRegion(
        movie_id=movie.id,
        region="PL",
        fetched_at=datetime.now(UTC) - timedelta(days=2),
    )
    sync_session.add(row)
    sync_session.commit()
    monkeypatch.setattr("app.tasks.watch_providers.sync_watch_provider_client", lambda _: FailingWatchClient())
    init_worker_runtime(test_settings)

    try:
        result = refresh_movie_watch_providers.apply(args=[movie.id, "PL", True]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    region_row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert result is False
    assert region_row is not None
    assert region_row.last_error == "TMDB unavailable"
