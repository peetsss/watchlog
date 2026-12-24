import json
from html import unescape
from pathlib import Path

from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from app import __version__
from app.core.config import Settings
from app.core.sessions import MemorySessionStore
from app.main import PAGE_METADATA_CONFIG, create_app
from app.realtime.hub import MemoryLobbyHub


async def test_root_describes_the_service(client: AsyncClient) -> None:
    response = await client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "name": "watchlog API",
        "version": __version__,
        "docs": "/api/docs",
    }


async def test_openapi_and_docs_are_available_in_dev(client: AsyncClient) -> None:
    openapi = await client.get("/api/openapi.json")
    docs = await client.get("/api/docs")

    assert openapi.status_code == 200
    assert openapi.json()["info"]["title"] == "watchlog API"
    assert docs.status_code == 200
    assert "text/html" in docs.headers["content-type"]


SPA_ROUTE_CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "spa-route-cases.json").read_text(
        encoding="utf-8"
    )
)
SPA_PATHS = tuple(SPA_ROUTE_CASES["known_routes"])
MISSING_PATHS = tuple(SPA_ROUTE_CASES["missing_routes"])
DOUBLE_SLASH_PATHS = tuple(SPA_ROUTE_CASES["double_leading_slash_routes"])


async def test_built_spa_is_served_when_configured(test_database: Settings, tmp_path: Path) -> None:
    index_html = "<div id=root>watchlog</div>"
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(index_html, encoding="utf-8")
    (assets / "app.js").write_text("console.log('watchlog')", encoding="utf-8")
    (dist / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    (dist / "sitemap.xml").write_text('<?xml version="1.0"?><urlset />', encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            root = await client.get("/")
            pages = {path: await client.get(path) for path in SPA_PATHS}
            missing_pages = {path: await client.get(path) for path in MISSING_PATHS}
            double_slash_pages = {path: await client.get(f"http://testserver{path}") for path in DOUBLE_SLASH_PATHS}
            asset = await client.get("/assets/app.js")
            robots = await client.get("/robots.txt")
            sitemap = await client.get("/sitemap.xml")
            api_me = await client.get("/api/me")
            api_missing = await client.get("/api/does-not-exist")
            health = await client.get("/health")

    assert root.status_code == 200
    assert root.text == index_html
    for path, page in pages.items():
        assert page.status_code == 200, path
        assert page.text == index_html, path
        assert page.headers["content-type"].startswith("text/html"), path
    for path, page in missing_pages.items():
        assert page.status_code == 404, path
        assert page.text == index_html, path
        assert page.headers["content-type"].startswith("text/html"), path
    for path, page in double_slash_pages.items():
        assert page.status_code == 404, path
        assert page.text == index_html, path
        assert page.headers["content-type"].startswith("text/html"), path
    assert asset.status_code == 200
    assert "javascript" in asset.headers["content-type"]
    assert robots.status_code == 200
    assert robots.headers["content-type"].startswith("text/plain")
    assert "User-agent" in robots.text
    assert sitemap.status_code == 200
    assert sitemap.headers["content-type"].startswith("application/xml")
    assert api_me.status_code == 401
    assert api_me.headers["content-type"].startswith("application/json")
    assert api_missing.status_code == 404
    assert api_missing.headers["content-type"].startswith("application/json")
    assert health.status_code == 200
    assert health.text == "ok"


async def test_spa_shells_render_route_metadata_before_javascript(test_database: Settings, tmp_path: Path) -> None:
    shell_html = """<!doctype html>
<html>
  <head>
    <title>Movie nights · watchlog</title>
    <meta name="description" content="Default description" />
    <meta property="og:title" content="Movie nights · watchlog" />
    <meta property="og:description" content="Default description" />
    <meta name="twitter:title" content="Movie nights · watchlog" />
    <meta name="twitter:description" content="Default description" />
    <link rel="canonical" href="https://watchlog.org/" />
  </head>
  <body><div id="root"></div></body>
</html>"""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(shell_html, encoding="utf-8")
    (dist / "lobby.html").write_text(shell_html, encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            root = await client.get("/")
            about = await client.get("/about")
            account = await client.get("/account")
            lobby = await client.get("/lobby/abc")
            missing = await client.get("/not-a-page")

    root_text = unescape(root.text)
    assert root.status_code == 200
    assert "<title>Movie nights · watchlog</title>" in root_text
    assert (
        '<meta name="description" content="A quieter place for movie people. '
        "Open a room, send one link, and let the club settle tonight's film.\" />" in root_text
    )
    assert '<link rel="canonical" href="https://watchlog.org/" />' in root_text
    assert '<meta property="og:url" content="https://watchlog.org/" />' in root_text
    assert 'name="robots"' not in root_text
    assert about.status_code == 200
    assert "<title>About &amp; credits · watchlog</title>" in about.text
    assert (
        '<meta name="description" content="What watchlog is, how a movie night works, '
        'and the data and credits behind it." />' in about.text
    )
    assert '<link rel="canonical" href="https://watchlog.org/about" />' in about.text
    assert '<meta property="og:url" content="https://watchlog.org/about" />' in about.text
    assert 'name="robots"' not in about.text
    assert account.status_code == 200
    assert "<title>Account · watchlog</title>" in account.text
    assert '<meta name="robots" content="noindex" />' in account.text
    assert 'rel="canonical"' not in account.text
    assert 'property="og:url"' not in account.text
    assert lobby.status_code == 200
    assert "<title>Movie night · watchlog</title>" in lobby.text
    assert '<meta name="robots" content="noindex" />' in lobby.text
    assert 'rel="canonical"' not in lobby.text
    assert missing.status_code == 404
    assert "<title>Page not found · watchlog</title>" in missing.text
    assert '<meta name="robots" content="noindex" />' in missing.text
    assert 'rel="canonical"' not in missing.text


async def test_spa_shell_metadata_matrix_matches_shared_config(test_database: Settings, tmp_path: Path) -> None:
    shell_html = """<!doctype html>
<html>
  <head>
    <title>Movie nights · watchlog</title>
    <meta name="description" content="Default description" />
    <meta property="og:title" content="Movie nights · watchlog" />
    <meta property="og:description" content="Default description" />
    <meta name="twitter:title" content="Movie nights · watchlog" />
    <meta name="twitter:description" content="Default description" />
    <meta name="robots" content="index" />
    <link rel="canonical" href="https://watchlog.org/" />
  </head>
  <body><div id="root"></div></body>
</html>"""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(shell_html, encoding="utf-8")
    (dist / "lobby.html").write_text(shell_html, encoding="utf-8")

    cases = (
        ("/", "landing", 200),
        ("/auth", "auth", 200),
        ("/login", "auth", 200),
        ("/about", "about", 200),
        ("/privacy", "privacy", 200),
        ("/terms", "terms", 200),
        ("/verify-email", "verifyEmail", 200),
        ("/forgot-password", "forgotPassword", 200),
        ("/reset-password", "resetPassword", 200),
        ("/start", "start", 200),
        ("/search", "search", 200),
        ("/account", "account", 200),
        ("/list", "list", 200),
        ("/groups", "groups", 200),
        ("/groups/crew", "group", 200),
        ("/lobby/abc", "lobby", 200),
        ("/join/group/token", "groupJoin", 200),
        ("/join/abc123", "join", 200),
        ("/not-a-page", "notFound", 404),
    )
    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            responses = {path: await client.get(path) for path, _key, _status in cases}

    for path, key, status_code in cases:
        response = responses[path]
        metadata = PAGE_METADATA_CONFIG.routes[key]
        page_title = f"{metadata.title} · watchlog"
        canonical_url = f"{PAGE_METADATA_CONFIG.site_url}/{path.lstrip('/')}"
        text = unescape(response.text)
        assert response.status_code == status_code, path
        assert f"<title>{page_title}</title>" in text, path
        assert f'<meta name="description" content="{metadata.description}" />' in text, path
        assert f'<meta property="og:title" content="{page_title}" />' in text, path
        assert f'<meta property="og:description" content="{metadata.description}" />' in text, path
        assert f'<meta name="twitter:title" content="{page_title}" />' in text, path
        assert f'<meta name="twitter:description" content="{metadata.description}" />' in text, path
        if metadata.noindex:
            assert text.count('name="robots"') == 1, path
            assert '<meta name="robots" content="noindex" />' in text, path
            assert 'rel="canonical"' not in text, path
            assert 'property="og:url"' not in text, path
        else:
            assert 'name="robots"' not in text, path
            assert f'<link rel="canonical" href="{canonical_url}" />' in text, path
            assert f'<meta property="og:url" content="{canonical_url}" />' in text, path


async def test_every_known_spa_route_renders_configured_metadata(test_database: Settings, tmp_path: Path) -> None:
    shell_html = """<!doctype html>
<html>
  <head>
    <title>Movie nights · watchlog</title>
    <meta name="description" content="Default description" />
    <meta name="robots" content="index" />
    <link rel="canonical" href="https://watchlog.org/" />
  </head>
  <body><div id="root"></div></body>
</html>"""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(shell_html, encoding="utf-8")
    (dist / "lobby.html").write_text(shell_html, encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            responses = {path: await client.get(path) for path in SPA_ROUTE_CASES["known_routes"]}

    for path, response in responses.items():
        assert response.status_code == 200, path
        text = unescape(response.text)
        assert "<title>Page not found · watchlog</title>" not in text, path
        if path == "/":
            assert "<title>Movie nights · watchlog</title>" in text, path
        assert 'content="Default description"' not in text, path


async def test_built_spa_shell_and_text_assets_are_gzipped_for_gzip_clients(
    test_database: Settings, tmp_path: Path
) -> None:
    index_html = f"<html><body>{'<div>watchlog shell</div>' * 120}</body></html>"
    asset_js = "\n".join(f"console.log('watchlog {index}');" for index in range(120))
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(index_html, encoding="utf-8")
    (assets / "app.js").write_text(asset_js, encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            root = await client.get("/", headers={"Accept-Encoding": "gzip"})
            asset = await client.get("/assets/app.js", headers={"Accept-Encoding": "gzip"})

    assert root.status_code == 200
    assert root.headers["content-encoding"] == "gzip"
    assert root.text == index_html
    assert asset.status_code == 200
    assert asset.headers["content-encoding"] == "gzip"
    assert "javascript" in asset.headers["content-type"]
    assert asset.text == asset_js


async def test_lobby_routes_serve_the_lobby_variant_when_present(test_database: Settings, tmp_path: Path) -> None:
    index_html = '<html><head><link rel="stylesheet" href="/assets/app.css"></head><body>index</body></html>'
    lobby_html = "<html><head><style>.boot-shell{font-family:system-ui}</style></head><body>lobby</body></html>"
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(index_html, encoding="utf-8")
    (dist / "lobby.html").write_text(lobby_html, encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            lobby = await client.get("/lobby/abc")
            lobby_nested = await client.get("/lobby/abc/extra")
            home = await client.get("/")
            group = await client.get("/groups/crew")

    assert lobby.status_code == 200
    assert "<title>Movie night · watchlog</title>" in lobby.text
    assert '<meta name="robots" content="noindex" />' in lobby.text
    assert 'rel="canonical"' not in lobby.text
    assert lobby.headers["cache-control"] == "no-cache"
    assert lobby_nested.status_code == 404
    assert "<title>Page not found · watchlog</title>" in lobby_nested.text
    assert '<meta name="robots" content="noindex" />' in lobby_nested.text
    assert 'rel="canonical"' not in lobby_nested.text
    assert home.status_code == 200
    assert "<title>Movie nights · watchlog</title>" in home.text
    assert '<link rel="canonical" href="https://watchlog.org/" />' in home.text
    assert 'name="robots"' not in home.text
    assert group.status_code == 200
    assert "<title>Group · watchlog</title>" in group.text
    assert '<link rel="canonical" href="https://watchlog.org/groups/crew" />' in group.text
    assert 'name="robots"' not in group.text


async def test_malformed_percent_encoded_lobby_path_serves_the_lobby_shell_safely(
    test_database: Settings, tmp_path: Path
) -> None:
    index_html = "<html><body>index</body></html>"
    lobby_html = "<html><body>lobby</body></html>"
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(index_html, encoding="utf-8")
    (dist / "lobby.html").write_text(lobby_html, encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/lobby/%E0%A4%A")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == lobby_html


async def test_percent_encoded_slash_paths_return_404_without_server_errors(
    test_database: Settings, tmp_path: Path
) -> None:
    index_html = "<html><body>index</body></html>"
    lobby_html = "<html><body>lobby</body></html>"
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(index_html, encoding="utf-8")
    (dist / "lobby.html").write_text(lobby_html, encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            lobby_encoded_slash = await client.get("/lobby/a%2Fb")
            group_encoded_slash = await client.get("/groups/a%2Fb")
            escaped_known = await client.get("/groups/cr%65w")

    for response, path in (
        (lobby_encoded_slash, "/lobby/a%2Fb"),
        (group_encoded_slash, "/groups/a%2Fb"),
    ):
        assert response.status_code == 404, path
        assert response.headers["content-type"].startswith("text/html"), path
        assert response.text == index_html, path
    assert escaped_known.status_code == 200
    assert escaped_known.headers["content-type"].startswith("text/html")
    assert escaped_known.text == index_html


async def test_lobby_routes_fall_back_to_index_when_variant_absent(test_database: Settings, tmp_path: Path) -> None:
    index_html = '<html><head><link rel="stylesheet" href="/assets/app.css"></head><body>index</body></html>'
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(index_html, encoding="utf-8")

    settings = test_database.model_copy(update={"frontend_dir": str(dist)})
    app = create_app(settings, session_store=MemorySessionStore(), hub=MemoryLobbyHub())

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            lobby = await client.get("/lobby/abc")

    assert lobby.status_code == 200
    assert "<title>Movie night · watchlog</title>" in lobby.text
    assert '<meta name="robots" content="noindex" />' in lobby.text
    assert 'rel="canonical"' not in lobby.text
