from dataclasses import dataclass
from typing import Literal

MediaType = Literal["all", "movie", "series"]


@dataclass(frozen=True)
class SearchFilters:
    media_type: MediaType = "all"
    genres: tuple[str, ...] = ()
    year_from: int | None = None
    year_to: int | None = None
    min_runtime: int | None = None
    max_runtime: int | None = None
    min_votes: int | None = None
    exclude_movie_ids: tuple[int, ...] = ()
