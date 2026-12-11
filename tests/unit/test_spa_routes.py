import pytest

from app.main import _is_spa_route

SPA_ROUTES = [
    "auth",
    "login",
    "about",
    "privacy",
    "terms",
    "verify-email",
    "forgot-password",
    "reset-password",
    "start",
    "search",
    "account",
    "groups",
    "groups/crew",
    "lobby/5f0c2a4e-6c3b-4f1a-9a2d-2f0f4c1b7e11",
    "join/group/invite-token",
    "join/5f0c2a4e-6c3b-4f1a-9a2d-2f0f4c1b7e11",
]

NOT_SPA_ROUTES = [
    "",
    "not-a-page",
    "join/group",
    "groups/crew/extra",
    "join/invite/extra",
    "assets/app.js",
]


@pytest.mark.parametrize("path", SPA_ROUTES)
def test_known_spa_routes(path: str) -> None:
    assert _is_spa_route(path)


@pytest.mark.parametrize("path", NOT_SPA_ROUTES)
def test_unknown_paths_are_not_spa_routes(path: str) -> None:
    assert not _is_spa_route(path)
