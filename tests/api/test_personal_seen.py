from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant, LobbyVote
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry, PersonalEntry
from app.models.user import User
from app.services import personal_list
from tests.api.helpers import (
    create_guest,
    create_lobby,
    csrf_headers,
    current_csrf,
    join_open_lobby,
    lobby_action,
    lobby_state,
    new_client,
    register_member,
)


async def put_entry(
    client: AsyncClient,
    movie_id: int,
    status: str,
    score: float | None = None,
) -> dict:
    body: dict[str, object] = {"status": status}
    if score is not None:
        body["score"] = score
    response = await client.put(
        f"/api/me/list/{movie_id}",
        json=body,
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 200, response.text
    return response.json()


async def entries_by_movie(client: AsyncClient) -> dict[int, dict]:
    response = await client.get("/api/me/list")
    assert response.status_code == 200
    return {entry["movie"]["id"]: entry for entry in response.json()["entries"]}


async def set_lobby_pool(app: FastAPI, lobby_uuid: str, movie_ids: list[int]) -> None:
    async with app.state.sessionmaker() as session:
        await session.execute(update(Lobby).where(Lobby.id == UUID(lobby_uuid)).values(pool=movie_ids))
        await session.commit()


async def start_solo_lobby(
    client: AsyncClient,
    app: FastAPI,
    movie_ids: list[int],
) -> tuple[dict, int]:
    lobby = await create_lobby(client)
    await set_lobby_pool(app, lobby["uuid"], movie_ids)
    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")
    assert started["current_movie"]["id"] == movie_ids[0]
    return lobby, movie_ids[0]


@pytest.mark.parametrize(
    ("initial_status", "initial_score", "expected_status", "expected_score"),
    [
        (None, None, "seen", None),
        ("want_to_watch", None, "seen", None),
        ("seen", None, "seen", None),
        ("watched", 8.5, "watched", 8.5),
    ],
)
async def test_member_seen_it_ensures_personal_entry(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    initial_status: str | None,
    initial_score: float | None,
    expected_status: str,
    expected_score: float | None,
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=7001, title="Reel Seen")
    lobby, current = await start_solo_lobby(client, app, [movie_id])
    existing_id = None
    if initial_status is not None:
        existing_id = (await put_entry(client, movie_id, initial_status, initial_score))["id"]

    revealed = await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": current, "choice": "watched"},
    )

    assert revealed["viewer_vote"] == "watched"
    assert revealed["revealed"] is True
    assert revealed["shortlisted"] is False
    assert revealed["finalists"] == []
    entries = await entries_by_movie(client)
    assert list(entries) == [movie_id]
    entry = entries[movie_id]
    assert entry["status"] == expected_status
    assert entry["score"] == expected_score
    if existing_id is not None:
        assert entry["id"] == existing_id


async def test_member_seen_it_is_idempotent_and_survives_vote_changes(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client, "alice")
    movie_id = movie_factory(tmdb_id=7002, title="Reel Vote")
    lobby = await create_lobby(client)
    await set_lobby_pool(app, lobby["uuid"], [movie_id])
    await lobby_action(client, lobby["uuid"], "ready")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_open_lobby(bob, lobby["uuid"])
        await lobby_action(bob, lobby["uuid"], "ready")
        started = await lobby_action(client, lobby["uuid"], "start")
        current = started["current_movie"]["id"]
        assert current == movie_id

        first = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "watched"},
        )
        assert first["revealed"] is False
        assert (await entries_by_movie(client))[movie_id]["status"] == "seen"

        repeated = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "watched"},
        )
        assert repeated["version"] == first["version"]
        entries = await entries_by_movie(client)
        assert len(entries) == 1
        assert entries[movie_id]["status"] == "seen"
        assert entries[movie_id]["score"] is None

        changed = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "interested"},
        )
        assert changed["viewer_vote"] == "interested"
        assert (await entries_by_movie(client))[movie_id]["status"] == "seen"

        revealed = await lobby_action(
            bob,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "interested"},
        )
        assert revealed["revealed"] is True
        assert revealed["shortlisted"] is True
        assert [entry["movie"]["id"] for entry in revealed["finalists"]] == [current]
        assert (await entries_by_movie(client))[movie_id]["status"] == "seen"
        assert await entries_by_movie(bob) == {}


async def test_rejected_votes_write_nothing(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client, "alice")
    movie_id = movie_factory(tmdb_id=7003, title="Current")
    other_id = movie_factory(tmdb_id=7004, title="Stale")
    lobby, current = await start_solo_lobby(client, app, [movie_id])

    invalid = await client.post(
        f"/api/lobby/{lobby['uuid']}/vote/",
        json={"movie_id": current, "choice": "maybe"},
        headers=csrf_headers(current_csrf(client)),
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "invalid_choice"

    stale = await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": other_id, "choice": "watched"},
    )
    assert stale["viewer_vote"] is None
    assert await entries_by_movie(client) == {}

    async with new_client(app) as outsider:
        await register_member(outsider, "bob")
        forbidden = await outsider.post(
            f"/api/lobby/{lobby['uuid']}/vote/",
            json={"movie_id": current, "choice": "watched"},
            headers=csrf_headers(current_csrf(outsider)),
        )
        assert forbidden.status_code == 403
        assert await entries_by_movie(outsider) == {}

    revealed = await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": current, "choice": "interested"},
    )
    assert revealed["revealed"] is True
    rejected = await client.post(
        f"/api/lobby/{lobby['uuid']}/vote/",
        json={"movie_id": current, "choice": "watched"},
        headers=csrf_headers(current_csrf(client)),
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "invalid_state"
    assert await entries_by_movie(client) == {}


async def test_guest_seen_log_is_created_idempotently_and_kept_on_vote_change(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    movie_id = movie_factory(tmdb_id=7005, title="Guest Reel")
    guest = await create_guest(client, "Riley")
    guest_id = UUID(guest["id"])
    lobby = await create_lobby(client)
    await set_lobby_pool(app, lobby["uuid"], [movie_id])
    await lobby_action(client, lobby["uuid"], "ready")

    async with new_client(app) as alex:
        await create_guest(alex, "Alex")
        await join_open_lobby(alex, lobby["uuid"])
        await lobby_action(alex, lobby["uuid"], "ready")
        started = await lobby_action(client, lobby["uuid"], "start")
        current = started["current_movie"]["id"]
        assert current == movie_id

        first = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "watched"},
        )
        assert first["revealed"] is False
        rows = list(await _guest_seen_rows(app, guest_id))
        assert [(row.guest_id, row.movie_id) for row in rows] == [(guest_id, movie_id)]

        repeated = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "watched"},
        )
        assert repeated["version"] == first["version"]
        assert await _guest_seen_count(app, guest_id) == 1

        changed = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "interested"},
        )
        assert changed["viewer_vote"] == "interested"
        assert await _guest_seen_count(app, guest_id) == 1
        async with app.state.sessionmaker() as session:
            assert await session.scalar(select(func.count()).select_from(PersonalEntry)) == 0


async def test_rejected_guest_votes_write_nothing(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    movie_id = movie_factory(tmdb_id=7006, title="Guest Current")
    other_id = movie_factory(tmdb_id=7007, title="Guest Stale")
    guest = await create_guest(client, "Riley")
    guest_id = UUID(guest["id"])
    lobby, current = await start_solo_lobby(client, app, [movie_id])

    invalid = await client.post(
        f"/api/lobby/{lobby['uuid']}/vote/",
        json={"movie_id": current, "choice": "maybe"},
        headers=csrf_headers(current_csrf(client)),
    )
    assert invalid.status_code == 400
    stale = await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": other_id, "choice": "watched"},
    )
    assert stale["viewer_vote"] is None
    assert await _guest_seen_count(app, guest_id) == 0

    await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": current, "choice": "interested"},
    )
    rejected = await client.post(
        f"/api/lobby/{lobby['uuid']}/vote/",
        json={"movie_id": current, "choice": "watched"},
        headers=csrf_headers(current_csrf(client)),
    )
    assert rejected.status_code == 409
    assert await _guest_seen_count(app, guest_id) == 0


async def _guest_seen_rows(app: FastAPI, guest_id: UUID) -> list[GuestSeenEntry]:
    async with app.state.sessionmaker() as session:
        return list(await session.scalars(select(GuestSeenEntry).where(GuestSeenEntry.guest_id == guest_id)))


async def _guest_seen_count(app: FastAPI, guest_id: UUID) -> int:
    async with app.state.sessionmaker() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(GuestSeenEntry).where(GuestSeenEntry.guest_id == guest_id)
            )
            or 0
        )


async def test_guest_claim_merges_seen_log_without_downgrades(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    absent_id = movie_factory(tmdb_id=7101, title="Absent")
    want_id = movie_factory(tmdb_id=7102, title="Want")
    seen_id = movie_factory(tmdb_id=7103, title="Seen")
    watched_id = movie_factory(tmdb_id=7104, title="Watched")
    await register_member(client, "alice")
    await put_entry(client, want_id, "want_to_watch")
    await put_entry(client, seen_id, "seen")
    await put_entry(client, watched_id, "watched", 8.5)
    before = await entries_by_movie(client)
    await client.post("/api/auth/logout", headers=csrf_headers(current_csrf(client)))

    async with new_client(app) as guest_client:
        guest = await create_guest(guest_client, "Riley")
        guest_id = UUID(guest["id"])
        lobby = await create_lobby(guest_client)
        await set_lobby_pool(app, lobby["uuid"], [absent_id, want_id, seen_id, watched_id])
        await lobby_action(guest_client, lobby["uuid"], "ready")
        state = await lobby_action(guest_client, lobby["uuid"], "start")
        for movie_id in (absent_id, want_id, seen_id, watched_id):
            assert state["current_movie"]["id"] == movie_id
            state = await lobby_action(
                guest_client,
                lobby["uuid"],
                "vote",
                {"movie_id": movie_id, "choice": "watched"},
            )
            assert state["revealed"] is True
            if movie_id != watched_id:
                state = await lobby_action(guest_client, lobby["uuid"], "next-round")
        assert await _guest_seen_count(app, guest_id) == 4

        login = await guest_client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(guest_client)),
        )
        assert login.status_code == 200

        merged = await entries_by_movie(guest_client)
        assert set(merged) == {absent_id, want_id, seen_id, watched_id}
        assert (merged[absent_id]["status"], merged[absent_id]["score"]) == ("seen", None)
        assert (merged[want_id]["status"], merged[want_id]["score"]) == ("seen", None)
        assert (merged[seen_id]["status"], merged[seen_id]["score"]) == ("seen", None)
        assert (merged[watched_id]["status"], merged[watched_id]["score"]) == ("watched", 8.5)
        assert merged[want_id]["id"] == before[want_id]["id"]
        assert merged[seen_id]["id"] == before[seen_id]["id"]
        assert merged[watched_id]["id"] == before[watched_id]["id"]
        assert await _guest_seen_count(app, guest_id) == 0


async def test_guest_claim_merges_seen_log_without_a_lobby_seat(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    absent_id = movie_factory(tmdb_id=7201, title="Absent")
    want_id = movie_factory(tmdb_id=7202, title="Want")
    await register_member(client, "alice")
    await put_entry(client, want_id, "want_to_watch")
    await client.post("/api/auth/logout", headers=csrf_headers(current_csrf(client)))

    async with new_client(app) as guest_client:
        guest = await create_guest(guest_client, "Riley")
        guest_id = UUID(guest["id"])
        async with app.state.sessionmaker() as session:
            session.add_all(
                [
                    GuestSeenEntry(guest_id=guest_id, movie_id=absent_id),
                    GuestSeenEntry(guest_id=guest_id, movie_id=want_id),
                ]
            )
            await session.commit()

        login = await guest_client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(guest_client)),
        )
        assert login.status_code == 200
        merged = await entries_by_movie(guest_client)
        assert set(merged) == {absent_id, want_id}
        assert merged[absent_id]["status"] == "seen"
        assert merged[want_id]["status"] == "seen"
        assert await _guest_seen_count(app, guest_id) == 0


async def test_failed_guest_claim_rolls_back_seats_votes_and_seen_merge(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    absent_id = movie_factory(tmdb_id=7301, title="Absent")
    want_id = movie_factory(tmdb_id=7302, title="Want")
    await register_member(client, "alice")
    await put_entry(client, want_id, "want_to_watch")
    await client.post("/api/auth/logout", headers=csrf_headers(current_csrf(client)))

    async with new_client(app) as guest_client:
        guest = await create_guest(guest_client, "Riley")
        guest_id = UUID(guest["id"])
        lobby = await create_lobby(guest_client)
        await set_lobby_pool(app, lobby["uuid"], [absent_id, want_id])
        await lobby_action(guest_client, lobby["uuid"], "ready")
        await lobby_action(guest_client, lobby["uuid"], "start")
        for movie_id in (absent_id, want_id):
            await lobby_action(
                guest_client,
                lobby["uuid"],
                "vote",
                {"movie_id": movie_id, "choice": "watched"},
            )
            if movie_id == absent_id:
                await lobby_action(guest_client, lobby["uuid"], "next-round")
        before = await lobby_state(guest_client, lobby["uuid"])
        assert await _guest_seen_count(app, guest_id) == 2

        real_ensure = personal_list.ensure_seen_entry_locked
        calls = 0

        async def fail_second(db: AsyncSession, user_id: int, movie_id: int) -> PersonalEntry:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("seen merge failed")
            return await real_ensure(db, user_id, movie_id)

        monkeypatch.setattr("app.services.personal_list.ensure_seen_entry_locked", fail_second)
        login = await guest_client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(guest_client)),
        )

        assert login.status_code == 503
        assert login.json()["error"]["code"] == "guest_claim_failed"
        assert (await guest_client.get("/api/auth/session")).json()["mode"] == "guest"
        after = await lobby_state(guest_client, lobby["uuid"])
        assert after["version"] == before["version"]
        assert after["player_count"] == 1
        assert after["players"][0]["is_guest"] is True
        assert await _guest_seen_count(app, guest_id) == 2

        async with app.state.sessionmaker() as session:
            user = await session.scalar(select(User).where(User.username == "alice"))
            assert user is not None
            entries = list(await session.scalars(select(PersonalEntry).where(PersonalEntry.user_id == user.id)))
            assert [(entry.movie_id, entry.status, entry.score) for entry in entries] == [
                (want_id, "want_to_watch", None)
            ]
            participants = list(
                await session.scalars(select(LobbyParticipant).where(LobbyParticipant.lobby_id == UUID(lobby["uuid"])))
            )
            assert [(row.guest_id, row.user_id) for row in participants] == [(guest_id, None)]
            votes = list(await session.scalars(select(LobbyVote).where(LobbyVote.lobby_id == UUID(lobby["uuid"]))))
            assert len(votes) == 2
            assert all(vote.participant_id == participants[0].id for vote in votes)


async def test_guest_seen_entry_is_unique_and_cascades(db_session: AsyncSession) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    other_guest = Guest(display_name="Alex", expires_at=datetime.now(UTC) + timedelta(hours=1))
    movie = Movie(tmdb_id=7401, title="Film One")
    other_movie = Movie(tmdb_id=7402, title="Film Two")
    db_session.add_all([guest, other_guest, movie, other_movie])
    await db_session.flush()
    db_session.add_all(
        [
            GuestSeenEntry(guest_id=guest.id, movie_id=movie.id),
            GuestSeenEntry(guest_id=other_guest.id, movie_id=other_movie.id),
        ]
    )
    await db_session.flush()

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(GuestSeenEntry(guest_id=guest.id, movie_id=movie.id))
            await db_session.flush()

    await db_session.commit()
    await db_session.delete(guest)
    await db_session.delete(movie)
    await db_session.commit()

    remaining = list(await db_session.scalars(select(GuestSeenEntry)))
    assert [(row.guest_id, row.movie_id) for row in remaining] == [(other_guest.id, other_movie.id)]
    await db_session.delete(other_guest)
    await db_session.delete(other_movie)
    await db_session.commit()
    assert await db_session.scalar(select(func.count()).select_from(GuestSeenEntry)) == 0
