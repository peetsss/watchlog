import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from typing import Final
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import __version__
from app.api.routers import account, auth, group_invites, groups, health, home, lobby, me, movies, root
from app.core.body_limit import RequestBodyLimitMiddleware
from app.core.config import Settings, get_settings
from app.core.csrf import CSRFMiddleware
from app.core.db import create_engine, create_sessionmaker
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.observability import init_sentry
from app.core.rate_limit import MemoryRateLimiter, RedisRateLimiter
from app.core.redis import create_redis
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.session_middleware import SessionMiddleware
from app.core.sessions import RedisSessionStore, SessionStore
from app.realtime.hub import LobbyHub, RedisLobbyHub
from app.realtime.lobby_broadcast import LobbyBroadcast
from app.realtime.ws_lobby import router as lobby_ws_router
from app.services.prefetch import prefetch_finalists as default_prefetch_finalists
from app.services.query_embedding import QueryEmbeddingService
from app.services.session_service import SessionService

SPA_ROUTES_FILE: Final[Path] = Path(__file__).with_name("spa_routes.json")
PAGE_METADATA_FILE: Final[Path] = Path(__file__).with_name("page_metadata.json")


class SpaRouteConfig(BaseModel):
    patterns: list[str]
    lobby_shell_prefix: str


class PageShellMetadata(BaseModel):
    title: str
    description: str
    noindex: bool = False


class PageMetadataConfig(BaseModel):
    site_url: str
    routes: dict[str, PageShellMetadata]


def _load_spa_route_config() -> SpaRouteConfig:
    return SpaRouteConfig.model_validate_json(SPA_ROUTES_FILE.read_text(encoding="utf-8"))


def _load_page_metadata_config() -> PageMetadataConfig:
    return PageMetadataConfig.model_validate_json(PAGE_METADATA_FILE.read_text(encoding="utf-8"))


SPA_ROUTE_CONFIG: Final[SpaRouteConfig] = _load_spa_route_config()
SPA_ROUTE_PATTERNS: Final[tuple[re.Pattern[str], ...]] = tuple(
    re.compile(pattern) for pattern in SPA_ROUTE_CONFIG.patterns
)
LOBBY_SHELL_PREFIX: Final[str] = SPA_ROUTE_CONFIG.lobby_shell_prefix
PAGE_METADATA_CONFIG: Final[PageMetadataConfig] = _load_page_metadata_config()
STATIC_SHELL_ROUTES: Final[dict[str, str]] = {
    "auth": "auth",
    "login": "auth",
    "about": "about",
    "privacy": "privacy",
    "terms": "terms",
    "verify-email": "verifyEmail",
    "forgot-password": "forgotPassword",
    "reset-password": "resetPassword",
    "start": "start",
    "search": "search",
    "account": "account",
    "groups": "groups",
    "join/group": "groupJoin",
}


def _is_spa_route(path: str) -> bool:
    normalized = path.rstrip("/")
    return bool(normalized) and any(pattern.fullmatch(normalized) for pattern in SPA_ROUTE_PATTERNS)


def _shell_metadata_key(path: str) -> str:
    normalized = path.rstrip("/")
    if normalized in STATIC_SHELL_ROUTES:
        return STATIC_SHELL_ROUTES[normalized]
    if re.fullmatch(r"groups/[^/]+", normalized):
        return "group"
    if re.fullmatch(r"lobby/[^/]+", normalized):
        return "lobby"
    if re.fullmatch(r"join/group/[^/]+", normalized):
        return "groupJoin"
    if re.fullmatch(r"join/(?!group(?:/|$))[^/]+", normalized):
        return "join"
    return "notFound"


def _replace_meta_tag(
    html_text: str,
    attribute: str,
    key: str,
    content: str | None,
) -> str:
    pattern = re.compile(
        rf"<meta\b(?=[^>]*\b{attribute}=[\"']{re.escape(key)}[\"'])[^>]*>",
        re.IGNORECASE | re.DOTALL,
    )
    if content is None:
        return pattern.sub("", html_text)
    tag = f'<meta {attribute}="{key}" content="{escape(content, quote=True)}" />'
    if pattern.search(html_text):
        return pattern.sub(lambda _match: tag, html_text, count=1)
    return html_text.replace("</head>", f"    {tag}\n  </head>", 1)


def _apply_shell_metadata(html_text: str, metadata: PageShellMetadata, canonical_url: str) -> str:
    if "</head>" not in html_text:
        return html_text
    page_title = f"{metadata.title} · watchlog"
    rendered = re.sub(
        r"<title>.*?</title>",
        lambda _match: f"<title>{escape(page_title)}</title>",
        html_text,
        count=1,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if rendered == html_text and "<title>" not in rendered:
        rendered = rendered.replace("</head>", f"    <title>{escape(page_title)}</title>\n  </head>", 1)
    rendered = _replace_meta_tag(rendered, "name", "description", metadata.description)
    rendered = _replace_meta_tag(rendered, "property", "og:title", page_title)
    rendered = _replace_meta_tag(rendered, "property", "og:description", metadata.description)
    rendered = _replace_meta_tag(rendered, "name", "twitter:title", page_title)
    rendered = _replace_meta_tag(rendered, "name", "twitter:description", metadata.description)
    rendered = _replace_meta_tag(rendered, "name", "robots", "noindex" if metadata.noindex else None)
    rendered = _replace_meta_tag(rendered, "property", "og:url", None if metadata.noindex else canonical_url)
    canonical_pattern = re.compile(
        r"<link\b(?=[^>]*\brel=[\"']canonical[\"'])[^>]*>",
        re.IGNORECASE | re.DOTALL,
    )
    if metadata.noindex:
        rendered = canonical_pattern.sub("", rendered)
    else:
        canonical_tag = f'<link rel="canonical" href="{escape(canonical_url, quote=True)}" />'
        if canonical_pattern.search(rendered):
            rendered = canonical_pattern.sub(lambda _match: canonical_tag, rendered, count=1)
        else:
            rendered = rendered.replace("</head>", f"    {canonical_tag}\n  </head>", 1)
    return rendered


def _spa_shell_response(
    shell_path: Path,
    full_path: str,
    status_code: int,
) -> HTMLResponse:
    metadata_key = _shell_metadata_key(full_path) if status_code == 200 else "notFound"
    metadata = PAGE_METADATA_CONFIG.routes[metadata_key]
    canonical_url = f"{PAGE_METADATA_CONFIG.site_url}/{full_path}"
    rendered = _apply_shell_metadata(
        shell_path.read_text(encoding="utf-8"),
        metadata,
        canonical_url,
    )
    return HTMLResponse(rendered, status_code=status_code, headers={"Cache-Control": "no-cache"})


def create_app(
    settings: Settings | None = None,
    session_store: SessionStore | None = None,
    hub: LobbyHub | None = None,
    prefetch_finalists: Callable[[UUID], None] | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level, resolved_settings.log_format)
    init_sentry(resolved_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = resolved_settings
        app.state.engine = create_engine(resolved_settings)
        app.state.sessionmaker = create_sessionmaker(app.state.engine)
        app.state.redis = create_redis(resolved_settings)
        app.state.query_http = httpx.AsyncClient()
        app.state.query_embedding = QueryEmbeddingService(
            app.state.query_http,
            app.state.redis,
            resolved_settings,
        )
        app.state.session_store = session_store or RedisSessionStore(app.state.redis)
        app.state.session_service = SessionService(app.state.session_store, resolved_settings)
        app.state.rate_limiter = (
            MemoryRateLimiter() if resolved_settings.env == "test" else RedisRateLimiter(app.state.redis)
        )
        app.state.lobby_broadcast = LobbyBroadcast(app.state.sessionmaker, resolved_settings)
        app.state.hub = hub or RedisLobbyHub(app.state.redis)
        app.state.prefetch_finalists = prefetch_finalists or default_prefetch_finalists()
        await app.state.hub.start()
        try:
            yield
        finally:
            await app.state.hub.stop()
            await app.state.query_http.aclose()
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(
        title="watchlog API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs" if resolved_settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if resolved_settings.docs_enabled else None,
    )

    app.add_middleware(CSRFMiddleware)
    app.add_middleware(SessionMiddleware)
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=resolved_settings.max_request_body_bytes)
    if resolved_settings.env != "test":
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=resolved_settings.allowed_hosts)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(account.router)
    app.include_router(me.router)
    app.include_router(movies.router)
    app.include_router(groups.router)
    app.include_router(group_invites.router)
    app.include_router(home.router)
    app.include_router(lobby.router)
    app.include_router(lobby_ws_router)

    frontend_dir = Path(resolved_settings.frontend_dir) if resolved_settings.frontend_dir else None
    if frontend_dir is not None and (frontend_dir / "index.html").is_file():
        assets_dir = frontend_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="frontend-assets")
        index_path = frontend_dir / "index.html"
        lobby_index_path = frontend_dir / "lobby.html"

        @app.get("/", include_in_schema=False)
        async def frontend_root() -> FileResponse:
            return FileResponse(index_path, headers={"Cache-Control": "no-cache"})

        @app.get("/{full_path:path}", include_in_schema=False)
        async def frontend_spa(full_path: str) -> Response:
            if full_path == "api" or full_path.startswith(("api/", "ws/", "health", "ready")):
                raise HTTPException(status_code=404)
            candidate = (frontend_dir / full_path).resolve()
            if full_path and candidate.is_relative_to(frontend_dir.resolve()) and candidate.is_file():
                return FileResponse(candidate)
            status_code = 200 if _is_spa_route(full_path) else 404
            shell_path = (
                lobby_index_path
                if status_code == 200
                and full_path.rstrip("/").startswith(LOBBY_SHELL_PREFIX)
                and lobby_index_path.is_file()
                else index_path
            )
            return _spa_shell_response(shell_path, full_path, status_code)
    else:
        app.include_router(root.router)

    return app


app = create_app()
