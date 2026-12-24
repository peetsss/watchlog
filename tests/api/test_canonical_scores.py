from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from scripts import admin
from tests.api.helpers import (
    add_film,
    create_group,
    csrf_headers,
    current_csrf,
    join_group,
    new_client,
    register_member,
    score_film,
    set_film_status,
)
from tests.conftest import _database_url


async def put_personal(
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


async def test_group_add_creates_want_to_watch_only_when_absent(
    client: AsyncClient, app: FastAPI, movie_factory
) -> None:
    first_movie = movie_factory(tmdb_id=27205, title="Inception")
    second_movie = movie_factory(tmdb_id=157336, title="Interstellar")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        await put_personal(bob, second_movie, "seen")

        film = await add_film(client, group["id"], 27205)
        assert film["movie"]["id"] == first_movie
        alice_entries = (await client.get("/api/me/list")).json()["entries"]
        assert [(entry["movie"]["id"], entry["status"], entry["score"]) for entry in alice_entries] == [
            (first_movie, "want_to_watch", None)
        ]
        assert (await bob.get("/api/me/list")).json()["entries"][0]["status"] == "seen"

        await put_personal(client, first_movie, "watched", 8.5)
        await add_film(client, group["id"], 27205)
        alice_entries = (await client.get("/api/me/list")).json()["entries"]
        first_entry = next(entry for entry in alice_entries if entry["movie"]["id"] == first_movie)
        assert (first_entry["status"], first_entry["score"]) == ("watched", 8.5)

        await put_personal(client, second_movie, "seen")
        await add_film(client, group["id"], 157336)
        alice_entries = (await client.get("/api/me/list")).json()["entries"]
        second_entry = next(entry for entry in alice_entries if entry["movie"]["id"] == second_movie)
        assert (second_entry["status"], second_entry["score"]) == ("seen", None)
        bob_entries = (await bob.get("/api/me/list")).json()["entries"]
        assert len(bob_entries) == 1
        assert (bob_entries[0]["movie"]["id"], bob_entries[0]["status"]) == (second_movie, "seen")


async def test_group_add_recomputes_status_from_other_members_scores_without_downgrades(
    client: AsyncClient,
    app: FastAPI,
    movie_factory,
) -> None:
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob, new_client(app) as carol:
        await register_member(bob, "bob")
        await register_member(carol, "carol")
        await join_group(bob, group["id"])
        await join_group(carol, group["id"])
        await put_personal(bob, movie_id, "watched", 8.0)
        await put_personal(carol, movie_id, "watched", 9.0)
        await put_personal(client, movie_id, "seen")

        film = await add_film(client, group["id"], 27205)

        assert film["status"] == "watched"
        assert film["score_count"] == 2
        assert film["club_score"] == 8.5
        alice_entries = (await client.get("/api/me/list")).json()["entries"]
        assert [(entry["movie"]["id"], entry["status"], entry["score"]) for entry in alice_entries] == [
            (movie_id, "seen", None)
        ]
        bob_entries = (await bob.get("/api/me/list")).json()["entries"]
        assert [(entry["movie"]["id"], entry["status"], entry["score"]) for entry in bob_entries] == [
            (movie_id, "watched", 8.0)
        ]


async def test_group_score_upserts_personal_entry_and_propagates_across_groups(
    client: AsyncClient,
    movie_factory,
) -> None:
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    await register_member(client)
    first = await create_group(client, "First Club")
    second = await create_group(client, "Second Club")
    first_film = await add_film(client, first["id"], 27205)
    await add_film(client, second["id"], 27205)

    scored = await score_film(client, first["id"], first_film["id"], 8.0)
    assert scored["status"] == "watched"
    assert scored["club_score"] == 8.0
    assert scored["score_count"] == 1
    assert scored["your_score"] == 8.0

    entries = (await client.get("/api/me/list")).json()["entries"]
    assert len(entries) == 1
    assert (entries[0]["movie"]["id"], entries[0]["status"], entries[0]["score"]) == (movie_id, "watched", 8.0)

    second_watchlist = (await client.get(f"/api/groups/{second['id']}/watchlist")).json()
    second_film = second_watchlist["films"][0]
    assert second_film["status"] == "watched"
    assert second_film["club_score"] == 8.0
    assert second_film["score_count"] == 1
    assert second_film["your_score"] == 8.0
    assert second_watchlist["average_score"] == 8.0

    await put_personal(client, movie_id, "watched", 9.5)
    first_watchlist = (await client.get(f"/api/groups/{first['id']}/watchlist")).json()
    second_watchlist = (await client.get(f"/api/groups/{second['id']}/watchlist")).json()
    assert first_watchlist["films"][0]["club_score"] == 9.5
    assert second_watchlist["films"][0]["club_score"] == 9.5
    assert second_watchlist["average_score"] == 9.5

    rescored = await score_film(client, second["id"], second_film["id"], 7.0)
    assert rescored["club_score"] == 7.0
    assert rescored["your_score"] == 7.0
    first_watchlist = (await client.get(f"/api/groups/{first['id']}/watchlist")).json()
    assert first_watchlist["films"][0]["club_score"] == 7.0


async def test_clearing_and_removing_personal_entry_demotes_group(client: AsyncClient, movie_factory) -> None:
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    film = await add_film(client, group["id"], 27205)
    await score_film(client, group["id"], film["id"], 8.0)
    assert (await client.get(f"/api/groups/{group['id']}/watchlist")).json()["films"][0]["status"] == "watched"

    cleared = await put_personal(client, movie_id, "seen")
    assert (cleared["status"], cleared["score"]) == ("seen", None)
    watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
    demoted = watchlist["films"][0]
    assert demoted["status"] == "up_next"
    assert demoted["club_score"] is None
    assert demoted["score_count"] == 0
    assert demoted["your_score"] is None

    await put_personal(client, movie_id, "watched", 8.0)
    assert (await client.get(f"/api/groups/{group['id']}/watchlist")).json()["films"][0]["status"] == "watched"

    deleted = await client.delete(
        f"/api/me/list/{movie_id}",
        headers=csrf_headers(current_csrf(client)),
    )
    assert deleted.status_code == 204
    watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
    assert watchlist["films"][0]["status"] == "up_next"
    assert watchlist["films"][0]["score_count"] == 0
    assert (await client.get("/api/me/list")).json() == {"entries": []}


async def test_manual_status_is_overwritten_by_threshold_recomputation(
    client: AsyncClient,
    app: FastAPI,
    movie_factory,
) -> None:
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])

        manual = await set_film_status(client, group["id"], film["id"], "watched")
        assert manual["status"] == "watched"

        await score_film(client, group["id"], film["id"], 8.0)
        assert (await client.get(f"/api/groups/{group['id']}/watchlist")).json()["films"][0]["status"] == "up_next"

        manual_again = await set_film_status(client, group["id"], film["id"], "watched")
        assert manual_again["status"] == "watched"

        await score_film(bob, group["id"], film["id"], 7.0)
        assert (await client.get(f"/api/groups/{group['id']}/watchlist")).json()["films"][0]["status"] == "watched"

        await put_personal(client, movie_id, "seen")
        watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
        assert watchlist["films"][0]["status"] == "up_next"
        assert watchlist["films"][0]["club_score"] == 7.0
        assert watchlist["films"][0]["score_count"] == 1


async def test_leave_keeps_personal_scores_and_rejoin_counts_again(
    client: AsyncClient,
    app: FastAPI,
    movie_factory,
) -> None:
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob, new_client(app) as carol:
        await register_member(bob, "bob")
        await register_member(carol, "carol")
        await join_group(bob, group["id"])
        await join_group(carol, group["id"])
        await score_film(client, group["id"], film["id"], 8.0)
        await score_film(bob, group["id"], film["id"], 10.0)

        watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
        assert watchlist["films"][0]["status"] == "watched"
        assert watchlist["average_score"] == 9.0

        left = await bob.delete(
            f"/api/groups/{group['id']}/members/me",
            headers=csrf_headers(current_csrf(bob)),
        )
        assert left.status_code == 204
        watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
        assert watchlist["films"][0]["status"] == "up_next"
        assert watchlist["films"][0]["club_score"] == 8.0
        assert watchlist["films"][0]["score_count"] == 1
        bob_entries = (await bob.get("/api/me/list")).json()["entries"]
        assert [(entry["movie"]["id"], entry["status"], entry["score"]) for entry in bob_entries] == [
            (movie_id, "watched", 10.0)
        ]

        await join_group(bob, group["id"])
        watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
        assert watchlist["films"][0]["status"] == "watched"
        assert watchlist["films"][0]["club_score"] == 9.0
        assert watchlist["films"][0]["score_count"] == 2


async def test_inactive_members_do_not_count_in_group_reads_or_home(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    test_settings: Settings,
    movie_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movie_factory(tmdb_id=27205, title="Inception")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob, new_client(app) as carol:
        await register_member(bob, "bob")
        await register_member(carol, "carol")
        await join_group(bob, group["id"])
        await join_group(carol, group["id"])
        await score_film(client, group["id"], film["id"], 8.0)
        await score_film(bob, group["id"], film["id"], 10.0)
        watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
        assert watchlist["films"][0]["status"] == "watched"
        assert watchlist["average_score"] == 9.0

        monkeypatch.setattr(admin, "_publish", lambda events: None)
        engine = create_engine(test_database.sqlalchemy_url, pool_pre_ping=True)
        try:
            with Session(engine) as session:
                admin.cmd_user(session, SimpleNamespace(action="disable", username="bob"), test_settings)
        finally:
            engine.dispose()

        watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
        demoted = watchlist["films"][0]
        assert demoted["status"] == "up_next"
        assert demoted["club_score"] == 8.0
        assert demoted["score_count"] == 1
        assert watchlist["average_score"] == 8.0
        scores = (await client.get(f"/api/groups/{group['id']}/films/{film['id']}/scores")).json()
        assert [entry["username"] for entry in scores["scores"]] == ["alice"]
        home = (await client.get("/api/home")).json()
        assert home["crews"]["watched_count"] == 0
        assert home["log"] == []

        engine = create_engine(test_database.sqlalchemy_url, pool_pre_ping=True)
        try:
            with Session(engine) as session:
                admin.cmd_user(session, SimpleNamespace(action="enable", username="bob"), test_settings)
        finally:
            engine.dispose()

        watchlist = (await client.get(f"/api/groups/{group['id']}/watchlist")).json()
        assert watchlist["films"][0]["status"] == "watched"
        assert watchlist["films"][0]["club_score"] == 9.0
        assert watchlist["films"][0]["score_count"] == 2


async def test_account_export_includes_personal_entries_and_group_comments(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory,
) -> None:
    first_movie = movie_factory(tmdb_id=27205, title="Inception")
    second_movie = movie_factory(tmdb_id=157336, title="Interstellar")
    third_movie = movie_factory(tmdb_id=603, title="The Matrix")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    film = await add_film(client, group["id"], 27205)
    await score_film(client, group["id"], film["id"], 8.5)
    await put_personal(client, second_movie, "seen")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        await put_personal(bob, third_movie, "watched", 9.0)

    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        user_id = connection.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        bob_id = connection.execute("SELECT id FROM users WHERE username = 'bob'").fetchone()[0]
        connection.execute(
            """
            INSERT INTO group_comments (group_movie_id, user_id, comment, contains_spoilers)
            VALUES (%s, %s, %s, %s), (%s, %s, %s, %s)
            """,
            (film["id"], user_id, "Great twist", True, film["id"], bob_id, "Bob's take", False),
        )

    response = await client.get("/api/account/export")

    assert response.status_code == 200
    payload = response.json()
    entries = {entry["movie_id"]: entry for entry in payload["personal_entries"]}
    assert set(entries) == {first_movie, second_movie}
    assert entries[first_movie]["movie_title"] == "Inception"
    assert (entries[first_movie]["status"], entries[first_movie]["score"]) == ("watched", 8.5)
    assert entries[first_movie]["created_at"]
    assert entries[first_movie]["updated_at"]
    assert entries[second_movie]["movie_title"] == "Interstellar"
    assert (entries[second_movie]["status"], entries[second_movie]["score"]) == ("seen", None)
    assert len(payload["group_comments"]) == 1
    comment = payload["group_comments"][0]
    assert {
        "group_id",
        "group_name",
        "film_id",
        "movie_title",
        "comment",
        "contains_spoilers",
        "created_at",
        "updated_at",
    } == set(comment)
    assert comment["group_id"] == group["id"]
    assert comment["group_name"] == "Friday Film Club"
    assert comment["film_id"] == film["id"]
    assert comment["movie_title"] == "Inception"
    assert comment["comment"] == "Great twist"
    assert comment["contains_spoilers"] is True


async def test_personal_write_rolls_back_when_group_recompute_fails(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmdb_id = 27205
    movie_id = movie_factory(tmdb_id=tmdb_id, title="Inception")
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    film = await add_film(client, group["id"], tmdb_id)

    async def failing_recompute(db: object, group_id: object, *, lock_group: bool = True) -> None:
        raise RuntimeError("recompute failed")

    monkeypatch.setattr("app.services.group_status.recompute_watched_statuses", failing_recompute)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver", cookies=client.cookies) as failing:
        response = await failing.put(
            f"/api/me/list/{movie_id}",
            json={"status": "watched", "score": 8.0},
            headers=csrf_headers(current_csrf(client)),
        )

    assert response.status_code == 500
    with psycopg.connect(_database_url(test_database)) as connection:
        entry_status = connection.execute(
            """
            SELECT personal_entries.status
            FROM personal_entries
            JOIN users ON users.id = personal_entries.user_id
            WHERE users.username = 'alice' AND personal_entries.movie_id = %s
            """,
            (movie_id,),
        ).fetchone()[0]
        film_status = connection.execute(
            "SELECT status FROM group_movies WHERE id = %s",
            (film["id"],),
        ).fetchone()[0]
    assert entry_status == "want_to_watch"
    assert film_status == "up_next"
