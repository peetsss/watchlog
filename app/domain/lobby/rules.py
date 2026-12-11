from typing import Final

FINALIST_COUNT: Final[int] = 10
POOL_SIZE: Final[int] = 25

POOL_RANDOM: Final[str] = "random"
POOL_TASTE: Final[str] = "taste"
POOL_POPULAR: Final[str] = "popular"
REQUESTED_POOL_STRATEGIES: Final[frozenset[str]] = frozenset({POOL_RANDOM, POOL_TASTE})

GROUP_LOBBY: Final[str] = "group"
OPEN_LOBBY: Final[str] = "open"

READY: Final[str] = "ready"
PLAYING: Final[str] = "playing"
FINAL_ROUND: Final[str] = "final_round"
FINISHED: Final[str] = "finished"

ACTIVE_STATUSES: Final[frozenset[str]] = frozenset({READY, PLAYING, FINAL_ROUND})

INTERESTED: Final[str] = "interested"
WATCHED: Final[str] = "watched"
NOT_INTERESTED: Final[str] = "not_interested"

VOTE_CHOICES: Final[frozenset[str]] = frozenset({INTERESTED, WATCHED, NOT_INTERESTED})
