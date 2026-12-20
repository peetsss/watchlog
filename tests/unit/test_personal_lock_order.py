from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services import personal_list


class UnexpectedTmdbClient:
    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        raise AssertionError("existing local movie should not call TMDB")


async def _membership_fixture(
    db_session: AsyncSession,
    *,
    with_entry: bool,
) -> tuple[User, Movie, list[UUID]]:
    user = User(username="alice", password_hash="unused")
    movie = Movie(tmdb_id=27205, title="Inception", media_type="movie")
    groups = [
        Group(id=UUID("00000000-0000-0000-0000-000000000003"), name="Group 3"),
        Group(id=UUID("00000000-0000-0000-0000-000000000001"), name="Group 1"),
        Group(id=UUID("00000000-0000-0000-0000-000000000002"), name="Group 2"),
    ]
    db_session.add_all([user, movie, *groups])
    await db_session.flush()
    for group in groups:
        db_session.add(GroupMembership(group_id=group.id, user_id=user.id))
        db_session.add(GroupMovie(group_id=group.id, movie_id=movie.id, status="watched"))
    if with_entry:
        db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=7))
    await db_session.commit()
    return user, movie, sorted(group.id for group in groups)


def _record_personal_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[str], list[str], list[UUID]]:
    order: list[str] = []
    statements: list[str] = []
    recomputed: list[UUID] = []
    original_execute = db_session.execute
    original_scalar = db_session.scalar
    original_scalars = db_session.scalars

    def record(statement: object) -> None:
        text = str(statement.compile(dialect=postgresql.dialect())).lower()
        if "for update" not in text:
            return
        if "from groups" in text:
            order.append("group")
            statements.append(text)
        elif "from personal_entries" in text:
            order.append("personal")
            statements.append(text)

    async def execute(statement: object, *args: object, **kwargs: object) -> object:
        record(statement)
        return await original_execute(statement, *args, **kwargs)

    async def scalar(statement: object, *args: object, **kwargs: object) -> object:
        record(statement)
        return await original_scalar(statement, *args, **kwargs)

    async def scalars(statement: object, *args: object, **kwargs: object) -> object:
        return await original_scalars(statement, *args, **kwargs)

    original_recompute = personal_list.recompute_watched_statuses

    async def recompute(
        db: AsyncSession,
        group_id: UUID,
        *,
        lock_group: bool = True,
    ) -> None:
        recomputed.append(group_id)
        await original_recompute(db, group_id, lock_group=lock_group)

    monkeypatch.setattr(db_session, "execute", execute)
    monkeypatch.setattr(db_session, "scalar", scalar)
    monkeypatch.setattr(db_session, "scalars", scalars)
    monkeypatch.setattr(personal_list, "recompute_watched_statuses", recompute)
    return order, statements, recomputed


@pytest.mark.parametrize("action", ["set", "by_tmdb", "upsert", "delete"])
async def test_public_personal_writes_lock_sorted_groups_before_entry(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    user, movie, group_ids = await _membership_fixture(db_session, with_entry=action == "delete")
    order, statements, recomputed = _record_personal_locks(db_session, monkeypatch)

    if action == "set":
        await personal_list.set_personal_entry(db_session, user, movie.id, "watched", 8)
    elif action == "by_tmdb":
        await personal_list.set_personal_entry_by_tmdb(
            db_session,
            user,
            "movie",
            27205,
            "watched",
            8,
            UnexpectedTmdbClient(),
        )
    elif action == "upsert":
        await personal_list.upsert_watched_score(db_session, user, movie.id, 8)
    else:
        await personal_list.delete_personal_entry(db_session, user, movie.id)

    assert order == ["group", "personal"]
    assert "order by groups.id" in statements[0]
    assert "for update of groups" in statements[0]
    assert recomputed == group_ids
