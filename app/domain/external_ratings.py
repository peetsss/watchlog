from typing import Final

EXTERNAL_RATING_SOURCES: Final[tuple[str, ...]] = (
    "imdb",
    "letterboxd",
    "tomatoes",
    "popcorn",
    "metacritic",
    "trakt",
)

EXTERNAL_RATING_SOURCE_LIST: Final[str] = ", ".join(f"'{source}'" for source in EXTERNAL_RATING_SOURCES)
MAX_EXTERNAL_SCORE: Final[float] = 100.0
MAX_RATING_VOTES: Final[int] = 2_147_483_647
