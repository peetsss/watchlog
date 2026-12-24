from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant, LobbyPick, LobbyVote
from app.models.movie import Movie
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services.identity import Viewer
from app.services.lobby_eviction import (
    remove_group_member_from_lobbies,
    remove_user_from_lobbies_sync,
)
from app.services.lobby_store import (
    add_participant,
    load_game,
    load_game_sync,
    merge_participant,
    remove_participants,
    save_game,
    save_game_sync,
)
from app.services.lobby_unit import LobbyUnit
from app.services.recommendations import PoolConfig


async def _playing_lobby(db_session: AsyncSession) -> tuple[Lobby, list[LobbyParticipant], Movie]:
    users = [User(username=f"player{index}", password_hash="unused") for index in range(2)]
    movie = Movie(tmdb_id=900001, title="Dune", media_type="movie")
    db_session.add_all([*users, movie])
    await db_session.flush()
    lobby = Lobby(
        type="open",
        status="playing",
        pool=[movie.id],
        pool_index=0,
        finalists=[],
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    players = [LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username) for user in users]
    db_session.add_all(players)
    await db_session.flush()
    lobby.host_participant_id = players[0].id
    db_session.add(
        LobbyVote(
            lobby_id=lobby.id,
            movie_id=movie.id,
            participant_id=players[0].id,
            choice="interested",
        )
    )
    await db_session.flush()
    return lobby, players, movie


async def test_load_game_reads_participants_and_votes(db_session: AsyncSession) -> None:
    lobby, players, movie = await _playing_lobby(db_session)

    game = await load_game(db_session, lobby, players)

    assert game.players == frozenset(str(player.id) for player in players)
    assert game.votes == {movie.id: {str(players[0].id): "interested"}}


async def test_save_game_bumps_the_version_and_returns_an_event(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)
    before = await load_game(db_session, lobby, players)
    after = replace(before, revealed=True)

    outcome = await save_game(db_session, lobby, players, before, after, "reveal")

    assert lobby.version == 1
    assert lobby.revealed is True
    assert outcome.event is not None
    assert outcome.event.reason == "reveal"


async def test_save_game_replaces_vote_rows_through_the_plan(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)
    before = await load_game(db_session, lobby, players)
    other = Movie(tmdb_id=900010, title="Arrival", media_type="movie")
    db_session.add(other)
    await db_session.flush()
    after = replace(before, votes={other.id: {str(players[1].id): "interested"}}, picks={})

    await save_game(db_session, lobby, players, before, after, "revote")

    rows = list(await db_session.scalars(select(LobbyVote).where(LobbyVote.lobby_id == lobby.id)))
    assert [(row.movie_id, row.participant_id, row.choice) for row in rows] == [(other.id, players[1].id, "interested")]


async def test_game_round_trips_multiple_picks_per_participant(db_session: AsyncSession) -> None:
    lobby, players, movie = await _playing_lobby(db_session)
    other = Movie(tmdb_id=900011, title="Arrival", media_type="movie")
    db_session.add(other)
    await db_session.flush()
    before = await load_game(db_session, lobby, players)
    after = replace(
        before,
        status="final_round",
        candidates=(movie.id, other.id),
        picks={
            str(players[0].id): frozenset({movie.id, other.id}),
            str(players[1].id): frozenset({other.id}),
        },
    )

    await save_game(db_session, lobby, players, before, after, "pick")

    rows = list(await db_session.scalars(select(LobbyPick).where(LobbyPick.lobby_id == lobby.id)))
    assert {(row.participant_id, row.movie_id) for row in rows} == {
        (players[0].id, movie.id),
        (players[0].id, other.id),
        (players[1].id, other.id),
    }
    loaded = await load_game(db_session, lobby, players)
    assert loaded.picks == {
        str(players[0].id): frozenset({movie.id, other.id}),
        str(players[1].id): frozenset({other.id}),
    }


async def test_game_round_trips_winner_list(db_session: AsyncSession) -> None:
    lobby, players, movie = await _playing_lobby(db_session)
    other = Movie(tmdb_id=900013, title="Arrival", media_type="movie")
    db_session.add(other)
    await db_session.flush()
    before = await load_game(db_session, lobby, players)
    after = replace(
        before,
        status="finished",
        candidates=(movie.id, other.id),
        picks={
            str(players[0].id): frozenset({movie.id, other.id}),
            str(players[1].id): frozenset({movie.id, other.id}),
        },
        winners=(movie.id, other.id),
        picks_revealed=True,
    )

    await save_game(db_session, lobby, players, before, after, "finalize")

    assert lobby.winner_movie_ids == [movie.id, other.id]
    loaded = await load_game(db_session, lobby, players)
    assert loaded.winners == (movie.id, other.id)

    cleared = replace(loaded, status="finished", winners=(), picks={})
    await save_game(db_session, lobby, players, loaded, cleared, "clear")
    assert lobby.winner_movie_ids == []
    assert (await load_game(db_session, lobby, players)).winners == ()


async def test_save_game_is_a_noop_without_force(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)
    game = await load_game(db_session, lobby, players)

    outcome = await save_game(db_session, lobby, players, game, game, "noop")

    assert lobby.version == 0
    assert outcome.changed is False
    assert outcome.event is None


async def test_add_participant_returns_its_event(db_session: AsyncSession) -> None:
    lobby, _, _ = await _playing_lobby(db_session)
    user = User(username="newcomer", password_hash="unused")
    db_session.add(user)
    await db_session.flush()

    outcome = await add_participant(db_session, lobby, Viewer.for_user(user), pool_config=PoolConfig())

    assert lobby.version == 1
    assert outcome.event is not None
    assert outcome.event.reason == "join"
    await db_session.rollback()


async def test_force_saves_an_unchanged_game(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)
    game = await load_game(db_session, lobby, players)

    await save_game(
        db_session,
        lobby,
        players,
        game,
        game,
        "participant_change",
        force=True,
    )

    assert lobby.version == 1


async def test_saved_event_publishes_after_unit_commit(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)
    before = await load_game(db_session, lobby, players)
    after = replace(before, revealed=True)
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    outcome = await save_game(db_session, lobby, players, before, after, "reveal")
    unit = LobbyUnit(db_session, publisher)
    unit.record(outcome)

    assert published == []
    await unit.commit_and_publish()

    assert lobby.version == 1
    assert len(published) == 1
    assert published[0].version == 1


async def test_remove_participants_returns_and_publishes_its_event(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    outcome = await remove_participants(db_session, lobby, {players[1].id}, "leave", pool_config=PoolConfig())

    assert await db_session.get(LobbyParticipant, players[1].id) is None
    assert outcome.event is not None
    assert outcome.event.reason == "leave"

    unit = LobbyUnit(db_session, publisher)
    unit.record(outcome)
    await unit.commit_and_publish()

    assert len(published) == 1
    assert published[0].lobby_id == lobby.id
    assert published[0].reason == "leave"


async def test_merge_participant_unions_picks_and_drops_duplicate_votes_and_picks(
    db_session: AsyncSession,
) -> None:
    lobby, players, movie = await _playing_lobby(db_session)
    other = Movie(tmdb_id=900012, title="Arrival", media_type="movie")
    target_only = Movie(tmdb_id=900014, title="Moonlight", media_type="movie")
    db_session.add_all([other, target_only])
    await db_session.flush()
    db_session.add(
        LobbyVote(
            lobby_id=lobby.id,
            movie_id=movie.id,
            participant_id=players[1].id,
            choice="interested",
        )
    )
    db_session.add_all(
        [
            LobbyPick(lobby_id=lobby.id, participant_id=players[0].id, movie_id=movie.id),
            LobbyPick(lobby_id=lobby.id, participant_id=players[0].id, movie_id=target_only.id),
            LobbyPick(lobby_id=lobby.id, participant_id=players[1].id, movie_id=movie.id),
            LobbyPick(lobby_id=lobby.id, participant_id=players[1].id, movie_id=other.id),
        ]
    )
    await db_session.flush()

    await merge_participant(db_session, lobby, players[1], players[0])
    await db_session.flush()

    votes = list(await db_session.scalars(select(LobbyVote).where(LobbyVote.lobby_id == lobby.id)))
    picks = list(await db_session.scalars(select(LobbyPick).where(LobbyPick.lobby_id == lobby.id)))
    assert [vote.participant_id for vote in votes] == [players[0].id]
    assert {(pick.participant_id, pick.movie_id) for pick in picks} == {
        (players[0].id, movie.id),
        (players[0].id, other.id),
        (players[0].id, target_only.id),
    }
    assert await db_session.get(LobbyParticipant, players[1].id) is None


async def test_merge_participant_with_itself_is_a_noop(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)

    await merge_participant(db_session, lobby, players[0], players[0])
    await db_session.flush()

    assert await db_session.get(LobbyParticipant, players[0].id) is not None


def test_remove_user_from_lobbies_sync_reassigns_the_host(sync_session: Session) -> None:
    host = User(username="host", password_hash="unused")
    member = User(username="member", password_hash="unused")
    sync_session.add_all([host, member])
    sync_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], pool_index=0, finalists=[], version=0)
    sync_session.add(lobby)
    sync_session.flush()
    host_participant = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    member_participant = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    sync_session.add_all([host_participant, member_participant])
    sync_session.flush()
    lobby.host_participant_id = host_participant.id
    sync_session.flush()
    lobby_id = lobby.id

    events = remove_user_from_lobbies_sync(sync_session, host.id, pool_config=PoolConfig())
    sync_session.commit()

    assert [event.reason for event in events] == ["member_disabled"]
    assert events[0].lobby_id == lobby_id
    assert events[0].version == 1
    assert sync_session.get(LobbyParticipant, host_participant.id) is None
    assert lobby.host_participant_id == member_participant.id


def test_remove_user_from_lobbies_sync_deletes_a_hostless_lobby(sync_session: Session) -> None:
    host = User(username="host", password_hash="unused")
    sync_session.add(host)
    sync_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], pool_index=0, finalists=[], version=0)
    sync_session.add(lobby)
    sync_session.flush()
    host_participant = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    sync_session.add(host_participant)
    sync_session.flush()
    lobby.host_participant_id = host_participant.id
    sync_session.flush()
    lobby_id = lobby.id

    events = remove_user_from_lobbies_sync(sync_session, host.id, pool_config=PoolConfig())
    sync_session.commit()

    assert [event.reason for event in events] == ["lobby_deleted"]
    assert events[0].lobby_id == lobby_id
    assert events[0].version == 1
    assert sync_session.get(Lobby, lobby_id) is None


def test_save_game_sync_records_a_group_winner(sync_session: Session) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=900002, title="Dune", media_type="movie")
    sync_session.add_all([user, group, movie])
    sync_session.flush()
    lobby = Lobby(
        type="group",
        group_id=group.id,
        status="finished",
        pool=[movie.id],
        pool_index=0,
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        version=0,
    )
    sync_session.add(lobby)
    sync_session.flush()
    participant = LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username)
    sync_session.add(participant)
    sync_session.flush()
    lobby.host_participant_id = participant.id
    sync_session.commit()

    game = load_game_sync(sync_session, lobby, [participant])
    save_game_sync(sync_session, lobby, [participant], game, game, "finish", force=True)
    sync_session.commit()

    group_movie = sync_session.scalar(
        select(GroupMovie).where(GroupMovie.group_id == group.id, GroupMovie.movie_id == movie.id)
    )
    assert group_movie is not None
    assert group_movie.suggested_by_id == user.id


async def test_remove_group_member_does_not_commit(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    host = User(username="host", password_hash="unused")
    member = User(username="member", password_hash="unused")
    db_session.add_all([host, member])
    await db_session.flush()
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    member_seat = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    db_session.add_all([host_seat, member_seat])
    await db_session.flush()
    lobby.host_participant_id = host_seat.id
    await db_session.commit()
    member_seat_id = member_seat.id

    await remove_group_member_from_lobbies(db_session, group.id, member.id, pool_config=PoolConfig())
    await db_session.rollback()

    assert await db_session.get(LobbyParticipant, member_seat_id) is not None


async def test_remove_group_member_returns_a_member_left_event(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    host = User(username="host", password_hash="unused")
    member = User(username="member", password_hash="unused")
    db_session.add_all([group, host, member])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id))
    membership = GroupMembership(group_id=group.id, user_id=member.id)
    db_session.add(membership)
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    member_seat = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    db_session.add_all([host_seat, member_seat])
    await db_session.flush()
    lobby.host_participant_id = host_seat.id
    await db_session.delete(membership)
    await db_session.flush()

    events = await remove_group_member_from_lobbies(db_session, group.id, member.id, pool_config=PoolConfig())

    assert [event.reason for event in events] == ["member_left"]
    assert events[0].lobby_id == lobby.id


async def test_remove_last_group_member_returns_lobby_deleted(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    member = User(username="member", password_hash="unused")
    db_session.add_all([group, member])
    await db_session.flush()
    membership = GroupMembership(group_id=group.id, user_id=member.id)
    db_session.add(membership)
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    lobby_id = lobby.id
    await db_session.delete(membership)
    await db_session.flush()

    events = await remove_group_member_from_lobbies(db_session, group.id, member.id, pool_config=PoolConfig())

    assert [event.reason for event in events] == ["lobby_deleted"]
    assert events[0].lobby_id == lobby_id
    await db_session.flush()
    assert await db_session.get(Lobby, lobby_id) is None


async def test_remove_host_requires_a_remaining_replacement(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)

    with pytest.raises(ValueError, match="replacement"):
        await remove_participants(db_session, lobby, {players[0].id}, "leave", pool_config=PoolConfig())

    assert await db_session.get(LobbyParticipant, players[0].id) is not None


async def test_remove_host_rejects_a_replacement_that_is_not_present(db_session: AsyncSession) -> None:
    lobby, players, _ = await _playing_lobby(db_session)

    with pytest.raises(ValueError, match="current participant"):
        await remove_participants(
            db_session,
            lobby,
            {players[0].id},
            "leave",
            host_replacement_id=uuid4(),
            pool_config=PoolConfig(),
        )


async def test_group_leave_replacement_skips_inactive_members(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    host = User(username="host", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    active = User(username="active", password_hash="unused")
    db_session.add_all([group, host, inactive, active])
    await db_session.flush()
    for user in (host, inactive, active):
        db_session.add(GroupMembership(group_id=group.id, user_id=user.id))
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username)
        for user in (host, inactive, active)
    ]
    db_session.add_all(seats)
    await db_session.flush()
    lobby.host_participant_id = seats[0].id
    await db_session.commit()

    await remove_group_member_from_lobbies(db_session, group.id, host.id, pool_config=PoolConfig())

    stored = await db_session.get(Lobby, lobby.id)
    assert stored is not None
    host_seat = await db_session.get(LobbyParticipant, stored.host_participant_id)
    assert host_seat is not None
    assert host_seat.user_id == active.id
