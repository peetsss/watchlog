from collections.abc import Sequence
from typing import Final
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import ideas as idea_rules
from app.domain.lobby import rules
from app.domain.lobby.exceptions import InvalidChoiceError
from app.models.lobby import LobbyIdea
from app.models.movie import Movie
from app.realtime.events import LobbyChanged
from app.schemas.lobby import IdeaVocabulary, LobbyIdeaIn
from app.services.identity import Viewer
from app.services.lobby_lock import LockedLobby
from app.services.lobby_pipeline import require_status
from app.services.lobby_store import SaveOutcome, participant_for_viewer
from app.services.moderation import is_allowed_name

GENRES: Final[tuple[str, ...]] = (
    "Action",
    "Adventure",
    "Animation",
    "Comedy",
    "Crime",
    "Documentary",
    "Drama",
    "Family",
    "Fantasy",
    "History",
    "Horror",
    "Music",
    "Mystery",
    "Romance",
    "Science Fiction",
    "TV Movie",
    "Thriller",
    "War",
    "Western",
)


def normalize_ideas(ideas: Sequence[LobbyIdeaIn]) -> list[idea_rules.ParsedIdea]:
    normalized: list[idea_rules.ParsedIdea] = []
    seen: set[str] = set()
    for index, idea in enumerate(ideas):
        try:
            if idea.kind == idea_rules.GENRE:
                parsed = idea_rules.parse_genre(idea.value, GENRES)
            elif idea.kind == idea_rules.DECADE:
                parsed = idea_rules.parse_decade(idea.value)
            elif idea.kind == idea_rules.TITLE:
                parsed = idea_rules.parse_title(idea.value)
            else:
                raise ValueError("That idea type is not supported.")
        except ValueError as exc:
            raise InvalidChoiceError(f"Idea {index + 1}: {exc}") from exc
        if not is_allowed_name(parsed.value):
            raise InvalidChoiceError(f"Idea {index + 1}: That idea cannot be used.")
        if parsed.normalized_value in seen:
            continue
        seen.add(parsed.normalized_value)
        normalized.append(parsed)
    if len(normalized) > idea_rules.MAX_IDEAS:
        raise InvalidChoiceError(f"Pick at most {idea_rules.MAX_IDEAS} ideas.")
    return normalized


async def load_ideas(db: AsyncSession, lobby_id: UUID) -> list[LobbyIdea]:
    return list(
        await db.scalars(
            select(LobbyIdea)
            .where(LobbyIdea.lobby_id == lobby_id)
            .order_by(LobbyIdea.position, LobbyIdea.created_at, LobbyIdea.id)
        )
    )


async def replace_ideas(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    ideas: Sequence[LobbyIdeaIn],
) -> SaveOutcome:
    locked = await LockedLobby.open(db, lobby_id, viewer)
    lobby = locked.lobby
    participant = participant_for_viewer(locked.participants, viewer)
    require_status(lobby, rules.READY)
    normalized = normalize_ideas(ideas)

    existing = list(
        await db.scalars(
            select(LobbyIdea)
            .where(
                LobbyIdea.lobby_id == lobby.id,
                LobbyIdea.participant_id == participant.id,
            )
            .order_by(LobbyIdea.position, LobbyIdea.created_at, LobbyIdea.id)
        )
    )
    existing_values = {(idea.kind, idea.normalized_value) for idea in existing}
    next_values = {(idea.kind, idea.normalized_value) for idea in normalized}
    if existing_values == next_values:
        return SaveOutcome(lobby=lobby, changed=False)

    await db.execute(
        delete(LobbyIdea).where(
            LobbyIdea.lobby_id == lobby.id,
            LobbyIdea.participant_id == participant.id,
        )
    )
    db.add_all(
        [
            LobbyIdea(
                lobby_id=lobby.id,
                participant_id=participant.id,
                kind=idea.kind,
                value=idea.value,
                normalized_value=idea.normalized_value,
                position=index,
            )
            for index, idea in enumerate(normalized)
        ]
    )
    lobby.version += 1
    await db.flush()
    return SaveOutcome(
        lobby=lobby,
        changed=True,
        event=LobbyChanged.changed(lobby.id, lobby.version, "ideas"),
    )


async def vocabulary(db: AsyncSession) -> IdeaVocabulary:
    years = await db.scalars(select(Movie.release_year).where(Movie.release_year.is_not(None)).distinct())
    decades = sorted({f"{year // 10 * 10}s" for year in years if year is not None})
    return IdeaVocabulary(genres=list(GENRES), decades=decades)
