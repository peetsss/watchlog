import asyncio
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
import time_machine
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text

from app.api.deps import get_tmdb_client
from app.core.config import Settings
from tests.api.helpers import (
    add_film,
    create_group,
    create_group_invite,
    create_group_lobby,
    csrf_headers,
    current_csrf,
    join_group,
    lobby_state,
    new_client,
    register_member,
    score_film,
    set_film_status,
)
from tests.conftest import _database_url
from tests.migrations import load_migration

BACKFILL_SQL = load_migration("000j_group_movie_source").BACKFILL_MOVIE_NIGHT_SOURCES_SQL


class FailingTMDB:
    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        return None


async def test_empty_group_list(client: AsyncClient) -> None:
    await register_member(client)

    response = await client.get("/api/groups")

    assert response.status_code == 200
    assert response.json() == {"groups": []}


async def test_group_invite_token_preview_join_and_revoke(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    invite = await create_group_invite(client, group["id"])
    token = invite["invite_link"].rsplit("/", 1)[-1]

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        preview = await bob.get(f"/api/group-invites/{token}")
        assert preview.status_code == 200
        assert preview.json()["is_member"] is False
        joined = await bob.post(
            f"/api/group-invites/{token}/join",
            headers=csrf_headers(current_csrf(bob)),
        )
        assert joined.status_code == 200
        assert joined.json()["member_count"] == 2
        again = await bob.post(
            f"/api/group-invites/{token}/join",
            headers=csrf_headers(current_csrf(bob)),
        )
        assert again.status_code == 200
        assert again.json()["member_count"] == 2

    revoked = await client.delete(
        f"/api/groups/{group['id']}/invite",
        headers=csrf_headers(current_csrf(client)),
    )
    assert revoked.status_code == 204

    async with new_client(app) as carol:
        await register_member(carol, "carol")
        assert (await carol.get(f"/api/group-invites/{token}")).status_code == 404


async def test_invite_creation_requires_post_with_csrf(client: AsyncClient) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    get_response = await client.get(f"/api/groups/{group['id']}/invite")
    post_response = await client.post(f"/api/groups/{group['id']}/invite")

    assert get_response.status_code == 405
    assert post_response.status_code == 403
    assert post_response.json()["error"]["code"] == "csrf_failed"
    assert (await create_group_invite(client, group["id"]))["invite_link"]


async def test_unverified_member_cannot_revoke_an_invite(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    await create_group_invite(client, group["id"])
    monkeypatch.setattr(app.state.settings, "require_verified_email", True)

    response = await client.delete(
        f"/api/groups/{group['id']}/invite",
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "email_unverified"


async def test_verified_gate_on_invite_create_and_revoke(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    monkeypatch.setattr(app.state.settings, "require_verified_email", True)

    denied = await client.post(
        f"/api/groups/{group['id']}/invite",
        headers=csrf_headers(current_csrf(client)),
    )

    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "email_unverified"

    with psycopg.connect(_database_url(test_settings)) as connection:
        row = connection.execute(
            "SELECT payload FROM email_outbox "
            "WHERE template = 'verify_email' AND recipient = 'alice@example.com' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert row is not None
    verified = await client.post(
        "/api/auth/verify-email",
        json={"token": row[0]["token"]},
        headers=csrf_headers(current_csrf(client)),
    )
    assert verified.status_code == 204

    created = await client.post(
        f"/api/groups/{group['id']}/invite",
        headers=csrf_headers(current_csrf(client)),
    )
    revoke = await client.delete(
        f"/api/groups/{group['id']}/invite",
        headers=csrf_headers(current_csrf(client)),
    )

    assert created.status_code == 200
    assert revoke.status_code == 204


async def test_invite_creation_is_rate_limited(client: AsyncClient) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    headers = csrf_headers(current_csrf(client))

    for _ in range(10):
        response = await client.post(f"/api/groups/{group['id']}/invite", headers=headers)
        assert response.status_code == 200

    blocked = await client.post(f"/api/groups/{group['id']}/invite", headers=headers)

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"


async def test_unverified_account_cannot_join_an_invite(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    invite = await create_group_invite(client, group["id"])
    token = invite["invite_link"].rsplit("/", 1)[-1]

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        monkeypatch.setattr(app.state.settings, "require_verified_email", True)

        preview = await bob.get(f"/api/group-invites/{token}")
        response = await bob.post(
            f"/api/group-invites/{token}/join",
            headers=csrf_headers(current_csrf(bob)),
        )
        detail = await bob.get(f"/api/groups/{group['id']}")

    assert preview.status_code == 200
    assert preview.json()["is_member"] is False
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "email_unverified"
    assert detail.status_code == 403
    assert detail.json()["error"]["code"] == "not_a_member"


async def test_verified_account_can_join_an_invite(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    invite = await create_group_invite(client, group["id"])
    token = invite["invite_link"].rsplit("/", 1)[-1]

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        with psycopg.connect(_database_url(test_settings)) as connection:
            row = connection.execute(
                "SELECT payload FROM email_outbox "
                "WHERE template = 'verify_email' AND recipient = 'bob@example.com' "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        assert row is not None
        verification = row[0]
        verified = await bob.post(
            "/api/auth/verify-email",
            json={"token": verification["token"]},
            headers=csrf_headers(current_csrf(bob)),
        )
        assert verified.status_code == 204

        monkeypatch.setattr(app.state.settings, "require_verified_email", True)
        joined = await bob.post(
            f"/api/group-invites/{token}/join",
            headers=csrf_headers(current_csrf(bob)),
        )

    assert joined.status_code == 200
    assert joined.json()["member_count"] == 2


async def test_unverified_account_cannot_join_via_the_legacy_endpoint(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        monkeypatch.setattr(app.state.settings, "require_verified_email", True)
        response = await bob.post(
            f"/api/groups/{group['id']}/members",
            headers=csrf_headers(current_csrf(bob)),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "email_unverified"


async def test_group_invite_expires_after_seven_days(client: AsyncClient) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    invite = await create_group_invite(client, group["id"])
    token = invite["invite_link"].rsplit("/", 1)[-1]

    with time_machine.travel(datetime.now(UTC) + timedelta(days=8), tick=False):
        response = await client.get(f"/api/group-invites/{token}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "invalid_invite"


async def test_legacy_group_join_is_disabled(
    client: AsyncClient,
    app: FastAPI,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        original = app.state.settings.legacy_group_join_enabled
        app.state.settings.legacy_group_join_enabled = False
        try:
            response = await bob.post(
                f"/api/groups/{group['id']}/members",
                headers=csrf_headers(current_csrf(bob)),
            )
        finally:
            app.state.settings.legacy_group_join_enabled = original

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "legacy_join_disabled"


async def test_create_group_is_rate_limited(client: AsyncClient) -> None:
    await register_member(client)
    headers = csrf_headers(current_csrf(client))

    for index in range(20):
        response = await client.post("/api/groups", json={"name": f"Club {index}"}, headers=headers)
        assert response.status_code == 201

    blocked = await client.post("/api/groups", json={"name": "Club blocked"}, headers=headers)

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"


async def test_add_film_is_rate_limited(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=900001, title="Rate Limited Film")
    headers = csrf_headers(current_csrf(client))

    for _ in range(60):
        response = await client.post(
            f"/api/groups/{group['id']}/films",
            json={"tmdb_id": 900001, "media_type": "movie"},
            headers=headers,
        )
        assert response.status_code == 200

    blocked = await client.post(
        f"/api/groups/{group['id']}/films",
        json={"tmdb_id": 900001, "media_type": "movie"},
        headers=headers,
    )

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"


async def test_group_lobby_creation_is_rate_limited(client: AsyncClient) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    headers = csrf_headers(current_csrf(client))

    first = await client.post(f"/api/groups/{group['id']}/lobbies", headers=headers)
    assert first.status_code == 201

    for _ in range(59):
        response = await client.post(f"/api/groups/{group['id']}/lobbies", headers=headers)
        assert response.status_code == 409

    blocked = await client.post(f"/api/groups/{group['id']}/lobbies", headers=headers)

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"


async def test_create_and_list_group(client: AsyncClient) -> None:
    viewer = await register_member(client)

    group = await create_group(client, "Friday Film Club", "Weekly picks")

    assert group["name"] == "Friday Film Club"
    assert group["description"] == "Weekly picks"
    assert group["member_count"] == 1
    assert group["film_count"] == 0
    assert group["members"][0]["id"] == int(viewer["id"])

    response = await client.get("/api/groups")
    groups = response.json()["groups"]

    assert len(groups) == 1
    assert groups[0]["id"] == group["id"]
    assert groups[0]["member_count"] == 1


async def test_create_group_validates_the_name(client: AsyncClient) -> None:
    await register_member(client)

    for name in ("", "   "):
        response = await client.post(
            "/api/groups",
            json={"name": name},
            headers=csrf_headers(current_csrf(client)),
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_request"


async def test_join_and_leave_group(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")

        joined = await join_group(bob_client, group["id"])
        assert joined["member_count"] == 2

        again = await join_group(bob_client, group["id"])
        assert again["member_count"] == 2

        detail = await bob_client.get(f"/api/groups/{group['id']}")
        assert detail.status_code == 200
        assert detail.json()["member_count"] == 2

        left = await bob_client.delete(
            f"/api/groups/{group['id']}/members/me",
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert left.status_code == 204
        assert (await bob_client.get(f"/api/groups/{group['id']}")).status_code == 403

    detail = await client.get(f"/api/groups/{group['id']}")
    assert detail.json()["member_count"] == 1


async def test_group_preview(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club", "Weekly picks")

    response = await client.get(f"/api/groups/{group['id']}/preview")
    assert response.status_code == 200
    assert response.json() == {
        "id": group["id"],
        "name": "Friday Film Club",
        "description": "Weekly picks",
        "member_count": 1,
        "film_count": 0,
        "is_member": True,
    }

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")

        preview = await bob_client.get(f"/api/groups/{group['id']}/preview")
        assert preview.status_code == 200
        assert preview.json()["is_member"] is False
        assert preview.json()["member_count"] == 1

    missing = await client.get(f"/api/groups/{uuid4()}/preview")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


async def test_non_members_are_forbidden(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")

        for path in (
            f"/api/groups/{group['id']}",
            f"/api/groups/{group['id']}/watchlist",
        ):
            response = await bob_client.get(path)
            assert response.status_code == 403, path
            assert response.json()["error"]["code"] == "not_a_member"

        invite = await bob_client.post(
            f"/api/groups/{group['id']}/invite",
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert invite.status_code == 403
        assert invite.json()["error"]["code"] == "not_a_member"

        revoke = await bob_client.delete(
            f"/api/groups/{group['id']}/invite",
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert revoke.status_code == 403
        assert revoke.json()["error"]["code"] == "not_a_member"

        add = await bob_client.post(
            f"/api/groups/{group['id']}/films",
            json={"tmdb_id": 1, "media_type": "movie"},
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert add.status_code == 403

        score = await bob_client.put(
            f"/api/groups/{group['id']}/films/1/score",
            json={"score": 8},
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert score.status_code == 403

        leave = await bob_client.delete(
            f"/api/groups/{group['id']}/members/me",
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert leave.status_code == 403


async def test_unknown_group_is_not_found(client: AsyncClient) -> None:
    await register_member(client)

    response = await client.get(f"/api/groups/{uuid4()}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_add_film_is_idempotent(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_id = movie_factory(
        tmdb_id=27205,
        title="Inception",
        release_date=date(2010, 7, 15),
        runtime=148,
    )

    film = await add_film(client, group["id"], 27205)

    assert film["movie"]["id"] == movie_id
    assert film["movie"]["title"] == "Inception"
    assert film["status"] == "up_next"
    assert film["source"] == "member"
    assert film["club_score"] is None
    assert film["score_count"] == 0
    assert film["your_score"] is None
    assert film["added_by"]["username"] == "alice"

    again = await add_film(client, group["id"], 27205)
    assert again["id"] == film["id"]

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
    assert watchlist.status_code == 200
    assert len(watchlist.json()["films"]) == 1


async def test_watchlist_backfills_movie_night_sources(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    winner_id = movie_factory(tmdb_id=910001, title="Winner")
    manual_id = movie_factory(tmdb_id=910002, title="Manual")
    finished_at = datetime.now(UTC) - timedelta(minutes=5)
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            """
            INSERT INTO lobbies (id, group_id, type, status, pool, finalists, winner_movie_ids, version, finished_at)
            VALUES (gen_random_uuid(), %s::uuid, 'group', 'finished', '[]'::jsonb, '[]'::jsonb, %s::jsonb, 0, %s)
            """,
            (group["id"], f"[{winner_id}]", finished_at),
        )
        connection.execute(
            """
            INSERT INTO group_movies (group_id, movie_id, status, source, added_at)
            VALUES (%s::uuid, %s, 'up_next', 'member', %s), (%s::uuid, %s, 'up_next', 'member', %s)
            """,
            (
                group["id"],
                winner_id,
                finished_at + timedelta(seconds=1),
                group["id"],
                manual_id,
                finished_at - timedelta(minutes=10),
            ),
        )
    async with app.state.sessionmaker() as session:
        await session.execute(text(BACKFILL_SQL))
        await session.commit()

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")

    assert watchlist.status_code == 200
    films = {film["movie"]["id"]: film for film in watchlist.json()["films"]}
    assert films[winner_id]["source"] == "movie_night"
    assert films[manual_id]["source"] == "member"


async def test_scores_and_the_watched_rule(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])

        alice = await score_film(client, group["id"], film["id"], 8.0)
        assert alice["club_score"] == 8.0
        assert alice["score_count"] == 1
        assert alice["your_score"] == 8.0
        assert alice["status"] == "up_next"

        bob = await score_film(bob_client, group["id"], film["id"], 7.0)
        assert bob["club_score"] == 7.5
        assert bob["score_count"] == 2
        assert bob["your_score"] == 7.0
        assert bob["status"] == "watched"

        scores = await client.get(f"/api/groups/{group['id']}/films/{film['id']}/scores")
        assert scores.status_code == 200
        assert [entry["username"] for entry in scores.json()["scores"]] == ["alice", "bob"]
        assert [entry["score"] for entry in scores.json()["scores"]] == [8.0, 7.0]

        watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
        assert watchlist.status_code == 200
        assert watchlist.json()["average_score"] == 7.5

        reset = await set_film_status(client, group["id"], film["id"], "up_next")
        assert reset["status"] == "up_next"

        me = await client.get("/api/me")
        assert me.json()["stats"] == {"titles_watched": 0, "average_score": None}


async def test_viewer_stats_count_group_watched_titles(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    first = await create_group(client, "First Club")
    second = await create_group(client, "Second Club")
    movie_factory(tmdb_id=27205, title="Inception")
    movie_factory(tmdb_id=157336, title="Interstellar")

    first_film = await add_film(client, first["id"], 27205)
    second_film = await add_film(client, second["id"], 27205)
    other_film = await add_film(client, first["id"], 157336)
    await score_film(client, first["id"], first_film["id"], 8.0)
    await score_film(client, second["id"], second_film["id"], 6.0)
    await score_film(client, first["id"], other_film["id"], 4.0)

    me = await client.get("/api/me")

    assert me.status_code == 200
    assert me.json()["stats"] == {"titles_watched": 2, "average_score": 5.5}
    session = await client.get("/api/auth/session")
    assert session.status_code == 200
    assert session.json()["stats"] == {"titles_watched": 2, "average_score": 5.5}


async def test_club_score_rounds_half_up(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])
        await score_film(client, group["id"], film["id"], 8.5)
        scored = await score_film(bob_client, group["id"], film["id"], 8.0)

    assert scored["club_score"] == 8.3

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
    assert watchlist.json()["average_score"] == 8.3


async def test_majority_of_members_must_score(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob_client, new_client(app) as carol_client:
        await register_member(bob_client, "bob")
        await register_member(carol_client, "carol")
        await join_group(bob_client, group["id"])
        await join_group(carol_client, group["id"])

        await score_film(client, group["id"], film["id"], 8.0)
        after_two = await score_film(bob_client, group["id"], film["id"], 7.0)
        assert after_two["status"] == "watched"
        assert after_two["score_count"] == 2

        after_three = await score_film(carol_client, group["id"], film["id"], 9.0)
        assert after_three["status"] == "watched"
        assert after_three["score_count"] == 3
        assert after_three["club_score"] == 8.0


async def test_watchlist_shows_every_group_with_the_movie(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    first = await create_group(client, "First Club")
    second = await create_group(client, "Second Club")
    movie_factory(tmdb_id=27205, title="Inception")

    film = await add_film(client, first["id"], 27205)
    await add_film(client, second["id"], 27205)

    watchlist = await client.get(f"/api/groups/{first['id']}/watchlist")
    assert watchlist.status_code == 200
    also_in = watchlist.json()["films"][0]["also_in_groups"]

    assert {group["name"] for group in also_in} == {"First Club", "Second Club"}
    assert film["also_in_groups"][0]["name"] == "First Club"


async def test_watchlist_carries_media_type_for_movies_and_series(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=424242, title="Shared Movie", media_type="movie")
    movie_factory(tmdb_id=424242, title="Shared Series", media_type="series")

    await add_film(client, group["id"], 424242, media_type="movie")
    await add_film(client, group["id"], 424242, media_type="series")

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")

    assert watchlist.status_code == 200
    media_types = {film["movie"]["title"]: film["movie"]["media_type"] for film in watchlist.json()["films"]}
    assert media_types == {
        "Shared Movie": "movie",
        "Shared Series": "series",
    }


async def test_leave_recomputes_the_watched_rule(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob_client, new_client(app) as carol_client:
        await register_member(bob_client, "bob")
        await register_member(carol_client, "carol")
        await join_group(bob_client, group["id"])
        await join_group(carol_client, group["id"])

        await score_film(client, group["id"], film["id"], 8.0)

        await bob_client.delete(
            f"/api/groups/{group['id']}/members/me",
            headers=csrf_headers(current_csrf(bob_client)),
        )
        watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
        assert watchlist.json()["films"][0]["status"] == "up_next"

        await carol_client.delete(
            f"/api/groups/{group['id']}/members/me",
            headers=csrf_headers(current_csrf(carol_client)),
        )
        watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
        assert watchlist.json()["films"][0]["status"] == "watched"


async def test_leaving_a_group_closes_a_solo_group_room(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    lobby = await create_group_lobby(client, group["id"])
    published = []

    async def fake_publish(event: object) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", fake_publish)
    response = await client.delete(
        f"/api/groups/{group['id']}/members/me",
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 204
    state = await client.get(f"/api/lobby/{lobby['uuid']}/")
    assert state.status_code == 404
    deletion = next(event for event in published if getattr(event, "reason", None) == "lobby_deleted")
    assert str(deletion.lobby_id) == lobby["uuid"]
    assert deletion.version == 1


async def test_join_recomputes_the_watched_status(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob, new_client(app) as carol:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        await register_member(carol, "carol")
        await join_group(carol, group["id"])
        await score_film(client, group["id"], film["id"], 8.0)
        await score_film(bob, group["id"], film["id"], 7.0)

        watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
        assert watchlist.json()["films"][0]["status"] == "watched"

        async with new_client(app) as dave:
            await register_member(dave, "dave")
            await join_group(dave, group["id"])

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
    assert watchlist.json()["films"][0]["status"] == "up_next"


async def test_invite_join_recomputes_the_watched_status(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob, new_client(app) as carol:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        await register_member(carol, "carol")
        await join_group(carol, group["id"])
        await score_film(client, group["id"], film["id"], 8.0)
        await score_film(bob, group["id"], film["id"], 7.0)

        invite = await create_group_invite(client, group["id"])
        token = invite["invite_link"].rsplit("/", 1)[-1]
        async with new_client(app) as dave:
            await register_member(dave, "dave")
            response = await dave.post(
                f"/api/group-invites/{token}/join",
                headers=csrf_headers(current_csrf(dave)),
            )
            assert response.status_code == 200

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
    assert watchlist.json()["films"][0]["status"] == "up_next"


async def test_concurrent_scores_both_persist(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        await asyncio.gather(
            score_film(client, group["id"], film["id"], 8.0),
            score_film(bob, group["id"], film["id"], 9.0),
        )

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
    updated = watchlist.json()["films"][0]
    assert updated["score_count"] == 2
    assert updated["status"] == "watched"


async def test_non_host_leaving_a_group_removes_the_lobby_seat(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    published = []

    async def fake_publish(event: object) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", fake_publish)
    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        lobby = await create_group_lobby(client, group["id"])
        response = await bob.delete(
            f"/api/groups/{group['id']}/members/me",
            headers=csrf_headers(current_csrf(bob)),
        )
        assert response.status_code == 204
        state = await lobby_state(client, lobby["uuid"])

    assert state["player_count"] == 1
    assert state["viewer_is_host"] is True
    assert any(getattr(event, "reason", None) == "member_left" for event in published)


async def test_leaving_a_group_reassigns_the_host_in_a_live_room(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        lobby = await create_group_lobby(client, group["id"])
        response = await client.delete(
            f"/api/groups/{group['id']}/members/me",
            headers=csrf_headers(current_csrf(client)),
        )
        assert response.status_code == 204
        state = await lobby_state(bob, lobby["uuid"])

    assert state["player_count"] == 1
    assert state["viewer_is_host"] is True


async def test_join_with_a_revoked_invite_fails(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    invite = await create_group_invite(client, group["id"])
    token = invite["invite_link"].rsplit("/", 1)[-1]
    revoked = await client.delete(
        f"/api/groups/{group['id']}/invite",
        headers=csrf_headers(current_csrf(client)),
    )
    assert revoked.status_code == 204

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        response = await bob.post(
            f"/api/group-invites/{token}/join",
            headers=csrf_headers(current_csrf(bob)),
        )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "invalid_invite"


async def test_new_invite_revokes_the_previous_link(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    first = (await create_group_invite(client, group["id"]))["invite_link"].rsplit("/", 1)[-1]
    second = (await create_group_invite(client, group["id"]))["invite_link"].rsplit("/", 1)[-1]

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        stale = await bob.get(f"/api/group-invites/{first}")
        fresh = await bob.get(f"/api/group-invites/{second}")

    assert stale.status_code == 404
    assert fresh.status_code == 200


async def test_invite_link(client: AsyncClient) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    response = await create_group_invite(client, group["id"])

    link = response["invite_link"]
    assert link.startswith("http://testserver/join/group/")
    assert len(link.rsplit("/", 1)[-1]) > 20
    assert group["id"] not in link


async def test_group_watchlist_average_when_empty(client: AsyncClient) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    response = await client.get(f"/api/groups/{group['id']}/watchlist")

    assert response.status_code == 200
    assert response.json() == {"films": [], "average_score": None}


async def test_score_validation(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    film = await add_film(client, group["id"], 27205)

    for score in (0, 11):
        response = await client.put(
            f"/api/groups/{group['id']}/films/{film['id']}/score",
            json={"score": score},
            headers=csrf_headers(current_csrf(client)),
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_request"


async def test_add_film_reports_tmdb_failure(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    app.dependency_overrides[get_tmdb_client] = lambda: FailingTMDB()

    response = await client.post(
        f"/api/groups/{group['id']}/films",
        json={"tmdb_id": 999999, "media_type": "movie"},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "tmdb_unavailable"
