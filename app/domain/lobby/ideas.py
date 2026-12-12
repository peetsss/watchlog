import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final
from uuid import UUID

GENRE: Final[str] = "genre"
DECADE: Final[str] = "decade"
TITLE: Final[str] = "title"
MAX_IDEAS: Final[int] = 3
MAX_IDEA_LENGTH: Final[int] = 80

_DECADE_PATTERN = re.compile(r"^(\d{4})s$")
_SHORT_DECADE_PATTERN = re.compile(r"^(\d{2})s$")
_YEAR_PATTERN = re.compile(r"^(\d{4})$")
MIN_YEAR: Final[int] = 1888
MAX_YEAR: Final[int] = 2100


@dataclass(frozen=True)
class ParsedIdea:
    kind: str
    value: str
    normalized_value: str


@dataclass(frozen=True)
class CloudIdea:
    kind: str
    label: str
    normalized_value: str
    count: int


def clean_text(value: str) -> str:
    return " ".join(value.split())


def parse_genre(value: str, genres: Sequence[str]) -> ParsedIdea:
    cleaned = _clean(value)
    lookup = {genre.casefold(): genre for genre in genres}
    canonical = lookup.get(cleaned.casefold())
    if canonical is None:
        raise ValueError("That genre is not in the list.")
    return ParsedIdea(GENRE, canonical, f"{GENRE}:{canonical.casefold()}")


def parse_decade(value: str) -> ParsedIdea:
    cleaned = _clean(value)
    if match := _DECADE_PATTERN.fullmatch(cleaned):
        return _decade(int(match.group(1)))
    if match := _SHORT_DECADE_PATTERN.fullmatch(cleaned):
        short = int(match.group(1))
        return _decade(2000 + short if short <= 29 else 1900 + short)
    if match := _YEAR_PATTERN.fullmatch(cleaned):
        year = int(match.group(1))
        if not MIN_YEAR <= year <= MAX_YEAR:
            raise ValueError("That year is out of range.")
        return ParsedIdea(DECADE, str(year), f"year:{year}")
    raise ValueError("Use a decade like 1990s or an exact year like 1999.")


def parse_title(value: str) -> ParsedIdea:
    cleaned = _clean(value)
    return ParsedIdea(TITLE, cleaned, f"{TITLE}:{cleaned.casefold()}")


def decade_bounds(normalized_value: str) -> tuple[int, int]:
    if normalized_value.startswith("decade:"):
        start = int(normalized_value.removeprefix("decade:"))
        return start, start + 9
    year = int(normalized_value.removeprefix("year:"))
    return year, year


def aggregate_cloud(rows: Iterable[tuple[str, str, str, UUID]]) -> list[CloudIdea]:
    grouped: dict[tuple[str, str], tuple[str, set[UUID]]] = {}
    for kind, label, normalized_value, participant_id in rows:
        key = (kind, normalized_value)
        current_label, people = grouped.get(key, (label, set()))
        grouped[key] = (current_label, people | {participant_id})
    cloud = [
        CloudIdea(kind=kind, label=label, normalized_value=normalized_value, count=len(people))
        for (kind, normalized_value), (label, people) in grouped.items()
    ]
    return sorted(cloud, key=lambda idea: (-idea.count, idea.label.casefold(), idea.kind))


def _decade(start: int) -> ParsedIdea:
    if start % 10 != 0:
        raise ValueError("Use a decade like 1990s or an exact year like 1999.")
    if start < 1880 or start > 2090:
        raise ValueError("That decade is out of range.")
    return ParsedIdea(DECADE, f"{start}s", f"decade:{start}")


def _clean(value: str) -> str:
    cleaned = clean_text(value)
    if not cleaned:
        raise ValueError("An idea cannot be empty.")
    if len(cleaned) > MAX_IDEA_LENGTH:
        raise ValueError(f"An idea can be at most {MAX_IDEA_LENGTH} characters.")
    return cleaned
