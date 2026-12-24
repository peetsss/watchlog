from collections.abc import Callable
from datetime import UTC, date, datetime

import psycopg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tmdb_client
from app.core.config import Settings
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from tests.api.helpers import (
    create_guest,
    csrf_headers,
    csrf_token,
    current_csrf,
    new_client,
    register_member,
)
from tests.conftest import _database_url

MOVIE_DETAILS: dict[str, object] = {
    "id": 438631,
    "title": "Dune",
    "original_title": "Dune",
    "overview": "A noble family becomes embroiled in a war.",
    "status": "Released",
    "runtime": 155,
    "release_date": "2021-10-22",
    "genres": [{"name": "Science Fiction"}, {"name": "Adventure"}],
    "poster_path": "/dune.jpg",
    "backdrop_path": "/dune-wide.jpg",
    "vote_average": 7.8,
    "vote_count": 5000,
    "credits": {
        "crew": [{"name": "Denis Villeneuve", "job": "Director"}],
        "cast": [{"name": "Timothée Chalamet"}],
    },
}

SERIES_DETAILS: dict[str, object] = {
    "id": 1399,
    "name": "Game of Thrones",
    "original_name": "Game of Thrones",
    "overview": "Noble families fight for control.",
    "status": "Ended",
    "first_air_date": "2011-04-17",
    "episode_run_time": [57],
    "genres": [{"name": "Drama"}],
}


class FakeTMDB:
    def __init__(self, details: dict[str, object] | None, *, payload_by_id: dict[int, dict[str, object]] | None = None):
        self.details = details
        self.payload_by_id = payload_by_id or {}
        self.calls: list[tuple[int, str]] = []

    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        self.calls.append((tmdb_id, media_type))
        if tmdb_id in self.payload_by_id:
            return self.payload_by_id[tmdb_id]
        return self.details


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


async def test_personal_list_rejects_anonymous_and_guest_callers(client: AsyncClient) -> None:
    anonymous_token = await csrf_token(client)
    anonymous_headers = csrf_headers(anonymous_token)
    assert (await client.get("/api/me/list")).status_code == 401
    for method, path in (
        ("PUT", "/api/me/list/1"),
        ("PUT", "/api/me/list/by-tmdb/movie/438631"),
        ("DELETE", "/api/me/list/1"),
    ):
        response = await client.request(
            method,
            path,
            json={"status": "want_to_watch"} if method == "PUT" else None,
            headers=anonymous_headers,
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthorized"

    await create_guest(client, "Riley")
    assert (await client.get("/api/me/list")).status_code == 401
    headers = csrf_headers(current_csrf(client))
    put_response = await client.put(
        "/api/me/list/1",
        json={"status": "want_to_watch"},
        headers=headers,
    )
    put_tmdb_response = await client.put(
        "/api/me/list/by-tmdb/movie/438631",
        json={"status": "want_to_watch"},
        headers=headers,
    )
    delete_response = await client.delete("/api/me/list/1", headers=headers)
    assert put_response.status_code == 401
    assert put_tmdb_response.status_code == 401
    assert delete_response.status_code == 401


async def test_unverified_member_can_use_personal_list(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    monkeypatch.setattr(app.state.settings, "require_verified_email", True)
    movie_id = movie_factory(tmdb_id=27205, title="Inception")

    response = await client.put(
        f"/api/me/list/{movie_id}",
        json={"status": "want_to_watch"},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "want_to_watch"
    listed = await client.get("/api/me/list")
    assert listed.status_code == 200
    assert [entry["movie"]["id"] for entry in listed.json()["entries"]] == [movie_id]


async def test_personal_list_writes_require_csrf(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=27205, title="Inception")

    put_response = await client.put(
        f"/api/me/list/{movie_id}",
        json={"status": "want_to_watch"},
    )
    put_tmdb_response = await client.put(
        "/api/me/list/by-tmdb/movie/438631",
        json={"status": "want_to_watch"},
    )
    delete_response = await client.delete(f"/api/me/list/{movie_id}")

    assert put_response.status_code == 403
    assert put_response.json()["error"]["code"] == "csrf_failed"
    assert put_tmdb_response.status_code == 403
    assert put_tmdb_response.json()["error"]["code"] == "csrf_failed"
    assert delete_response.status_code == 403
    assert delete_response.json()["error"]["code"] == "csrf_failed"
    assert (await client.get("/api/me/list")).json() == {"entries": []}


async def test_personal_list_crud_returns_movie_summary(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(
        tmdb_id=27205,
        title="Inception",
        description="A thief steals secrets from dreams.",
        release_date=date(2010, 7, 15),
        runtime=148,
        genres="Action, Science Fiction",
        director="Christopher Nolan",
        poster_path="/inception.jpg",
        backdrop_path="/inception-wide.jpg",
    )

    assert (await client.get("/api/me/list")).json() == {"entries": []}

    created = await put_entry(client, movie_id, "want_to_watch")

    assert set(created) == {"id", "movie", "status", "score", "created_at", "updated_at"}
    assert created["status"] == "want_to_watch"
    assert created["score"] is None
    assert created["movie"] == {
        "id": movie_id,
        "tmdb_id": 27205,
        "title": "Inception",
        "media_type": "movie",
        "release_date": "2010-07-15",
        "runtime": 148,
        "genres": "Action, Science Fiction",
        "director": "Christopher Nolan",
        "description": "A thief steals secrets from dreams.",
        "poster_path": "/inception.jpg",
        "backdrop_path": "/inception-wide.jpg",
    }
    listed = await client.get("/api/me/list")
    assert listed.status_code == 200
    assert listed.json() == {"entries": [created]}

    updated = await put_entry(client, movie_id, "seen")

    assert updated["id"] == created["id"]
    assert updated["status"] == "seen"
    assert updated["score"] is None
    entries = (await client.get("/api/me/list")).json()["entries"]
    assert len(entries) == 1
    assert entries[0]["id"] == created["id"]


async def test_personal_entry_state_transitions_and_score_rounding(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=27205, title="Inception")

    wanted = await put_entry(client, movie_id, "want_to_watch")
    assert (wanted["status"], wanted["score"]) == ("want_to_watch", None)

    scored = await put_entry(client, movie_id, "watched", 8.26)
    assert scored["id"] == wanted["id"]
    assert (scored["status"], scored["score"]) == ("watched", 8.3)

    changed = await put_entry(client, movie_id, "watched", 8.85)
    assert changed["id"] == wanted["id"]
    assert (changed["status"], changed["score"]) == ("watched", 8.9)

    cleared = await put_entry(client, movie_id, "seen")
    assert (cleared["status"], cleared["score"]) == ("seen", None)

    scored_again = await put_entry(client, movie_id, "watched", 6.0)
    assert (scored_again["status"], scored_again["score"]) == ("watched", 6.0)

    downgraded = await put_entry(client, movie_id, "want_to_watch")
    assert (downgraded["status"], downgraded["score"]) == ("want_to_watch", None)
    assert len((await client.get("/api/me/list")).json()["entries"]) == 1


@pytest.mark.parametrize("score", [1.0, 10.0])
async def test_personal_entry_accepts_score_bounds(
    client: AsyncClient,
    movie_factory: Callable[..., int],
    score: float,
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=27205, title="Inception")

    entry = await put_entry(client, movie_id, "watched", score)

    assert (entry["status"], entry["score"]) == ("watched", score)


@pytest.mark.parametrize(
    "body",
    [
        {"status": "watched"},
        {"status": "watched", "score": None},
        {"status": "watched", "score": 0.9},
        {"status": "watched", "score": 10.1},
        {"status": "seen", "score": 8},
        {"status": "want_to_watch", "score": 8},
        {"status": "invalid", "score": None},
        {},
    ],
)
async def test_personal_entry_invalid_payloads_return_422(
    client: AsyncClient,
    movie_factory: Callable[..., int],
    body: dict[str, object],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=27205, title="Inception")

    response = await client.put(
        f"/api/me/list/{movie_id}",
        json=body,
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert (await client.get("/api/me/list")).json() == {"entries": []}


async def test_unknown_movie_is_404_and_delete_is_idempotent(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    headers = csrf_headers(current_csrf(client))

    missing = await client.put(
        "/api/me/list/999999",
        json={"status": "want_to_watch"},
        headers=headers,
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    assert (await client.delete("/api/me/list/999999", headers=headers)).status_code == 204

    await put_entry(client, movie_id, "seen")
    first = await client.delete(f"/api/me/list/{movie_id}", headers=headers)
    second = await client.delete(f"/api/me/list/{movie_id}", headers=headers)

    assert first.status_code == 204
    assert second.status_code == 204
    assert (await client.get("/api/me/list")).json() == {"entries": []}


async def test_personal_list_orders_newest_updated_first(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    first = movie_factory(tmdb_id=1, title="First")
    second = movie_factory(tmdb_id=2, title="Second")
    third = movie_factory(tmdb_id=3, title="Third")
    for movie_id in (first, second, third):
        await put_entry(client, movie_id, "want_to_watch")

    async with app.state.sessionmaker() as session:
        for movie_id, moment in (
            (first, datetime(2026, 1, 1, 10, 0, tzinfo=UTC)),
            (second, datetime(2026, 1, 1, 10, 1, tzinfo=UTC)),
            (third, datetime(2026, 1, 1, 10, 2, tzinfo=UTC)),
        ):
            await session.execute(
                update(PersonalEntry).where(PersonalEntry.movie_id == movie_id).values(updated_at=moment)
            )
        await session.commit()

    listed = (await client.get("/api/me/list")).json()["entries"]
    assert [entry["movie"]["id"] for entry in listed] == [third, second, first]

    await put_entry(client, first, "seen")

    reordered = (await client.get("/api/me/list")).json()["entries"]
    assert [entry["movie"]["id"] for entry in reordered] == [first, third, second]


async def test_personal_lists_are_private_to_each_member(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client, "alice")
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    alice_entry = await put_entry(client, movie_id, "watched", 9.0)

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        assert (await bob.get("/api/me/list")).json() == {"entries": []}
        bob_entry = await put_entry(bob, movie_id, "want_to_watch")
        assert bob_entry["id"] != alice_entry["id"]
        assert bob_entry["status"] == "want_to_watch"
        deleted = await bob.delete(
            f"/api/me/list/{movie_id}",
            headers=csrf_headers(current_csrf(bob)),
        )
        assert deleted.status_code == 204
        assert (await bob.get("/api/me/list")).json() == {"entries": []}

    alice_entries = (await client.get("/api/me/list")).json()["entries"]
    assert [entry["id"] for entry in alice_entries] == [alice_entry["id"]]
    assert alice_entries[0]["score"] == 9.0


async def test_by_tmdb_resolves_existing_local_movie(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=438631, title="Dune")
    fake = FakeTMDB(None)
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    response = await client.put(
        "/api/me/list/by-tmdb/movie/438631",
        json={"status": "seen"},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 200
    entry = response.json()
    assert entry["movie"]["id"] == movie_id
    assert entry["movie"]["title"] == "Dune"
    assert entry["status"] == "seen"
    assert fake.calls == []


async def test_by_tmdb_imports_movie_and_series(
    client: AsyncClient,
    app: FastAPI,
) -> None:
    await register_member(client)
    fake = FakeTMDB(
        None,
        payload_by_id={438631: MOVIE_DETAILS, 1399: SERIES_DETAILS},
    )
    app.dependency_overrides[get_tmdb_client] = lambda: fake
    movie_headers = csrf_headers(current_csrf(client))

    movie_response = await client.put(
        "/api/me/list/by-tmdb/movie/438631",
        json={"status": "watched", "score": 8.5},
        headers=movie_headers,
    )

    assert movie_response.status_code == 200
    movie_entry = movie_response.json()
    assert movie_entry["movie"]["tmdb_id"] == 438631
    assert movie_entry["movie"]["title"] == "Dune"
    assert movie_entry["movie"]["media_type"] == "movie"
    assert movie_entry["movie"]["release_date"] == "2021-10-22"
    assert movie_entry["status"] == "watched"
    assert movie_entry["score"] == 8.5

    series_response = await client.put(
        "/api/me/list/by-tmdb/series/1399",
        json={"status": "want_to_watch"},
        headers=csrf_headers(current_csrf(client)),
    )

    assert series_response.status_code == 200
    series_entry = series_response.json()
    assert series_entry["movie"]["tmdb_id"] == 1399
    assert series_entry["movie"]["title"] == "Game of Thrones"
    assert series_entry["movie"]["media_type"] == "series"
    assert series_entry["movie"]["release_date"] == "2011-04-17"

    async with app.state.sessionmaker() as session:
        movies = list(await session.scalars(select(Movie).order_by(Movie.tmdb_id)))
    assert [(movie.tmdb_id, movie.media_type) for movie in movies] == [
        (1399, "series"),
        (438631, "movie"),
    ]

    repeated = await client.put(
        "/api/me/list/by-tmdb/movie/438631",
        json={"status": "seen"},
        headers=csrf_headers(current_csrf(client)),
    )

    assert repeated.status_code == 200
    assert repeated.json()["id"] == movie_entry["id"]
    assert fake.calls == [(438631, "movie"), (1399, "series")]


async def test_by_tmdb_reports_tmdb_unavailable(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(None)

    response = await client.put(
        "/api/me/list/by-tmdb/movie/999999",
        json={"status": "want_to_watch"},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "tmdb_unavailable"
    assert (await client.get("/api/me/list")).json() == {"entries": []}


async def test_by_tmdb_invalid_payload_returns_422(client: AsyncClient) -> None:
    await register_member(client)

    response = await client.put(
        "/api/me/list/by-tmdb/movie/438631",
        json={"status": "seen", "score": 8},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert (await client.get("/api/me/list")).json() == {"entries": []}


async def test_by_tmdb_validates_media_type_and_tmdb_id(client: AsyncClient) -> None:
    await register_member(client)
    headers = csrf_headers(current_csrf(client))

    bad_media = await client.put(
        "/api/me/list/by-tmdb/podcast/438631",
        json={"status": "want_to_watch"},
        headers=headers,
    )
    bad_id = await client.put(
        "/api/me/list/by-tmdb/movie/0",
        json={"status": "want_to_watch"},
        headers=headers,
    )

    assert bad_media.status_code == 422
    assert bad_id.status_code == 422


async def test_personal_list_writes_are_rate_limited(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=27205, title="Inception")
    headers = csrf_headers(current_csrf(client))

    for _ in range(60):
        response = await client.delete("/api/me/list/999999", headers=headers)
        assert response.status_code == 204

    blocked = await client.put(
        f"/api/me/list/{movie_id}",
        json={"status": "want_to_watch"},
        headers=headers,
    )
    blocked_tmdb = await client.put(
        "/api/me/list/by-tmdb/movie/438631",
        json={"status": "want_to_watch"},
        headers=headers,
    )

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert blocked_tmdb.status_code == 429
    assert blocked_tmdb.json()["error"]["code"] == "rate_limited"


@pytest.mark.parametrize(
    ("status", "score"),
    [
        ("want_to_watch", 8),
        ("seen", 8),
        ("watched", None),
        ("watched", 0.9),
        ("watched", 10.1),
        ("invalid", None),
    ],
)
async def test_database_enforces_personal_entry_constraints(
    db_session: AsyncSession,
    status: str,
    score: float | None,
) -> None:
    user = User(username="alice", password_hash="unused")
    movie = Movie(tmdb_id=27205, title="Inception")
    db_session.add_all([user, movie])
    await db_session.flush()

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                PersonalEntry(
                    user_id=user.id,
                    movie_id=movie.id,
                    status=status,
                    score=score,
                )
            )
            await db_session.flush()


async def test_personal_entry_is_unique_per_member_and_movie_and_cascades(
    db_session: AsyncSession,
) -> None:
    user = User(username="alice", password_hash="unused")
    movie = Movie(tmdb_id=27205, title="Inception")
    db_session.add_all([user, movie])
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="seen"))
    await db_session.flush()

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=8))
            await db_session.flush()

    await db_session.commit()
    await db_session.delete(user)
    await db_session.commit()

    count = await db_session.scalar(select(func.count()).select_from(PersonalEntry))
    assert count == 0


async def test_personal_write_outside_group_membership_leaves_group_untouched(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    movie_id = movie_factory(tmdb_id=993001, title="Club film", media_type="movie")
    await register_member(client, "alice")
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        group_id = connection.execute(
            "INSERT INTO groups (id, name) VALUES (gen_random_uuid(), %s) RETURNING id", ("Club",)
        ).fetchone()[0]
        member_ids = [
            connection.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, 'unused') RETURNING id",
                (username,),
            ).fetchone()[0]
            for username in ("bob", "carol")
        ]
        for member_id in member_ids:
            connection.execute(
                "INSERT INTO group_memberships (group_id, user_id) VALUES (%s, %s)",
                (group_id, member_id),
            )
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group_id, movie_id),
        )
        connection.execute(
            "INSERT INTO personal_entries (user_id, movie_id, status, score) VALUES (%s, %s, 'watched', 8)",
            (member_ids[1], movie_id),
        )

    response = await client.put(
        f"/api/me/list/{movie_id}",
        json={"status": "watched", "score": 9},
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 200
    delete = await client.delete(
        f"/api/me/list/{movie_id}",
        headers=csrf_headers(current_csrf(client)),
    )
    assert delete.status_code == 204

    with psycopg.connect(_database_url(test_database)) as connection:
        status = connection.execute(
            "SELECT status FROM group_movies WHERE group_id = %s AND movie_id = %s",
            (group_id, movie_id),
        ).fetchone()[0]
    assert status == "up_next"
