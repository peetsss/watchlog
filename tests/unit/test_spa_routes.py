import json
from pathlib import Path
from urllib.parse import unquote

import pytest

from app.main import _is_spa_route

ROOT = Path(__file__).resolve().parents[2]
ROUTE_CASES = json.loads((ROOT / "frontend" / "src" / "lib" / "spa-route-cases.json").read_text(encoding="utf-8"))


def _full_path(path: str) -> str:
    return path[1:] if path.startswith("/") else path


SPA_ROUTES = [_full_path(unquote(path)) for path in ROUTE_CASES["known_routes"] if path != "/"]
NOT_SPA_ROUTES = [_full_path(unquote(path)) for path in ROUTE_CASES["missing_routes"]] + [
    "",
    "assets/app.js",
]


@pytest.mark.parametrize("path", SPA_ROUTES)
def test_known_spa_routes(path: str) -> None:
    assert _is_spa_route(path)


@pytest.mark.parametrize("path", NOT_SPA_ROUTES)
def test_unknown_paths_are_not_spa_routes(path: str) -> None:
    assert not _is_spa_route(path)


@pytest.mark.parametrize("path", ["//", "///"])
def test_all_slash_non_root_paths_are_not_spa_routes(path: str) -> None:
    assert not _is_spa_route(path)


@pytest.mark.parametrize("path", ROUTE_CASES["double_leading_slash_routes"])
def test_double_leading_slash_paths_are_not_spa_routes(path: str) -> None:
    assert not _is_spa_route(unquote(path))
    assert not _is_spa_route(_full_path(unquote(path)))
