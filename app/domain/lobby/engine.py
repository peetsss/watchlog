from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from app.domain.lobby.exceptions import InvalidChoiceError
from app.domain.lobby.rules import (
    FINAL_ROUND,
    FINALIST_COUNT,
    FINISHED,
    INTERESTED,
    NOT_INTERESTED,
    PLAYING,
    READY,
    VOTE_CHOICES,
    WATCHED,
)

__all__ = [
    "FINALIST_COUNT",
    "FINAL_ROUND",
    "FINISHED",
    "INTERESTED",
    "NOT_INTERESTED",
    "PLAYING",
    "READY",
    "VOTE_CHOICES",
    "WATCHED",
    "Game",
    "advance",
    "end",
    "finalize",
    "mark_ready",
    "new_game",
    "next_round",
    "pick",
    "reconcile",
    "start",
    "unready",
    "vote",
]


@dataclass(frozen=True, slots=True)
class Game:
    status: str
    players: frozenset[str]
    ready: frozenset[str]
    pool: tuple[int, ...]
    pool_index: int
    current: int | None = None
    votes: dict[int, dict[str, str]] = field(default_factory=dict)
    picks: dict[str, frozenset[int]] = field(default_factory=dict)
    candidates: tuple[int, ...] = ()
    winners: tuple[int, ...] = ()
    revealed: bool = False
    picks_revealed: bool = False


def new_game(players: Iterable[str], pool: Iterable[int]) -> Game:
    return Game(
        status=READY,
        players=frozenset(dict.fromkeys(players)),
        ready=frozenset(),
        pool=tuple(dict.fromkeys(pool)),
        pool_index=0,
        current=None,
        votes={},
        picks={},
        candidates=(),
        winners=(),
        revealed=False,
        picks_revealed=False,
    )


def mark_ready(game: Game, user_id: str) -> Game:
    if game.status != READY or user_id not in game.players or user_id in game.ready:
        return game
    return replace(game, ready=game.ready | {user_id})


def unready(game: Game, user_id: str) -> Game:
    if game.status != READY or user_id not in game.ready:
        return game
    return replace(game, ready=game.ready - {user_id})


def start(game: Game, players: Iterable[str] | None = None) -> Game:
    if game.status != READY:
        return game
    selected = frozenset(user for user in (players if players is not None else game.players) if user in game.players)
    if not selected:
        return replace(game, status=FINISHED, ready=frozenset(), current=None, winners=())
    if not game.pool:
        return replace(
            game,
            status=FINISHED,
            players=selected,
            ready=selected,
            current=None,
            winners=(),
            revealed=False,
            picks_revealed=False,
        )
    return replace(
        game,
        status=PLAYING,
        players=selected,
        ready=selected,
        pool_index=0,
        current=game.pool[0],
        votes={},
        picks={},
        candidates=(),
        winners=(),
        revealed=False,
        picks_revealed=False,
    )


def vote(game: Game, user_id: str, movie_id: int, choice: str) -> Game:
    if choice not in VOTE_CHOICES:
        raise InvalidChoiceError("That vote is not valid.")
    if game.status != PLAYING or game.revealed or game.current is None or user_id not in game.players:
        return game
    if movie_id != game.current:
        return game
    current_votes = game.votes.get(movie_id, {})
    if current_votes.get(user_id) == choice:
        return game
    votes = {**game.votes, movie_id: {**current_votes, user_id: choice}}
    player_votes = [user for user in votes[movie_id] if user in game.players]
    if len(player_votes) == len(game.players):
        return _reveal_round(replace(game, votes=votes), movie_id, votes)
    return replace(game, votes=votes)


def advance(game: Game) -> Game:
    if game.status != PLAYING or game.revealed:
        return game
    if game.current is None:
        return _end_playing(replace(game, current=None, revealed=False))
    return _next_film(game, game.votes, game.candidates)


def next_round(game: Game) -> Game:
    if game.status != PLAYING or not game.revealed:
        return game
    if len(game.candidates) >= FINALIST_COUNT:
        return replace(game, status=FINAL_ROUND, current=None, revealed=False)
    return _next_film(replace(game, revealed=False), game.votes, game.candidates)


def pick(game: Game, user_id: str, movie_ids: Iterable[int]) -> Game:
    if game.status != FINAL_ROUND or game.picks_revealed or user_id not in game.players:
        return game
    if game.picks.get(user_id):
        return game
    selected = frozenset(movie_ids)
    if not selected or any(movie_id not in game.candidates for movie_id in selected):
        return game
    picks = {user: movies for user, movies in game.picks.items() if user in game.players and movies}
    picks[user_id] = selected
    if _all_players_picked(game.players, picks):
        return replace(game, picks=picks, picks_revealed=True)
    return replace(game, picks=picks)


def finalize(game: Game) -> Game:
    if game.status != FINAL_ROUND:
        return game
    picks = {
        user: frozenset(movie_id for movie_id in movie_ids if movie_id in game.candidates)
        for user, movie_ids in game.picks.items()
        if user in game.players and movie_ids
    }
    picks = {user: movie_ids for user, movie_ids in picks.items() if movie_ids}
    return _resolve_winners(game, picks)


def end(game: Game) -> Game:
    if game.status == FINISHED:
        return game
    return replace(
        game,
        status=FINISHED,
        current=None,
        winners=(),
        picks={},
        revealed=False,
        picks_revealed=False,
    )


def reconcile(game: Game) -> Game:
    if game.status == FINISHED:
        return game
    players = game.players
    ready = frozenset(user for user in game.ready if user in players)
    votes: dict[int, dict[str, str]] = {}
    for movie_id, user_votes in game.votes.items():
        pruned = {user: choice for user, choice in user_votes.items() if user in players}
        if pruned:
            votes[movie_id] = pruned
    picks: dict[str, frozenset[int]] = {}
    for user, movie_ids in game.picks.items():
        if user not in players:
            continue
        pruned = frozenset(movie_id for movie_id in movie_ids if movie_id in game.candidates)
        if pruned:
            picks[user] = pruned
    cleaned = replace(game, ready=ready, votes=votes, picks=picks)

    if not players:
        return replace(cleaned, status=FINISHED, current=None, winners=(), revealed=False, picks_revealed=False)
    if cleaned.status == READY:
        return cleaned
    if cleaned.status == PLAYING:
        if cleaned.current is None or not 0 <= cleaned.pool_index < len(cleaned.pool):
            return _end_playing(replace(cleaned, current=None, revealed=False))
        if not cleaned.revealed and len(cleaned.votes.get(cleaned.current, {})) == len(players):
            return _reveal_round(cleaned, cleaned.current, cleaned.votes)
        return cleaned
    if cleaned.status == FINAL_ROUND:
        if not cleaned.candidates:
            return replace(cleaned, status=FINISHED, current=None, winners=(), revealed=False, picks_revealed=False)
        if not cleaned.picks_revealed and _all_players_picked(players, cleaned.picks):
            return replace(cleaned, picks_revealed=True)
        return cleaned
    return cleaned


def _reveal_round(game: Game, movie_id: int, votes: dict[int, dict[str, str]]) -> Game:
    choices = [choice for user, choice in votes[movie_id].items() if user in game.players]
    advanced = len(choices) == len(game.players) and all(choice == INTERESTED for choice in choices)
    candidates = game.candidates
    if advanced and movie_id not in candidates and len(candidates) < FINALIST_COUNT:
        candidates = candidates + (movie_id,)
    return replace(game, votes=votes, candidates=candidates, revealed=True)


def _next_film(game: Game, votes: dict[int, dict[str, str]], candidates: tuple[int, ...]) -> Game:
    next_index = game.pool_index + 1
    if next_index >= len(game.pool):
        return _end_playing(replace(game, votes=votes, candidates=candidates, revealed=False))
    return replace(
        game,
        votes=votes,
        candidates=candidates,
        pool_index=next_index,
        current=game.pool[next_index],
        revealed=False,
    )


def _end_playing(game: Game) -> Game:
    if game.candidates:
        return replace(
            game,
            status=FINAL_ROUND,
            current=None,
            winners=(),
            revealed=False,
            picks_revealed=False,
        )
    return replace(game, status=FINISHED, current=None, winners=(), revealed=False, picks_revealed=False)


def _all_players_picked(players: frozenset[str], picks: dict[str, frozenset[int]]) -> bool:
    return bool(players) and all(picks.get(user) for user in players)


def _resolve_winners(game: Game, picks: dict[str, frozenset[int]]) -> Game:
    submitted = list(picks.values())
    common = frozenset.intersection(*submitted) if submitted else frozenset()
    winners = tuple(movie_id for movie_id in game.candidates if movie_id in common)
    return replace(
        game,
        status=FINISHED,
        picks=picks,
        current=None,
        winners=winners,
        revealed=False,
        picks_revealed=True,
    )
