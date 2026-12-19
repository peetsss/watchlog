import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Final
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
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


class SpaRouteConfig(BaseModel):
    patterns: list[str]
    lobby_shell_prefix: str


def _load_spa_route_config() -> SpaRouteConfig:
    return SpaRouteConfig.model_validate_json(SPA_ROUTES_FILE.read_text(encoding="utf-8"))


SPA_ROUTE_CONFIG: Final[SpaRouteConfig] = _load_spa_route_config()
SPA_ROUTE_PATTERNS: Final[tuple[re.Pattern[str], ...]] = tuple(
    re.compile(pattern) for pattern in SPA_ROUTE_CONFIG.patterns
)
LOBBY_SHELL_PREFIX: Final[str] = SPA_ROUTE_CONFIG.lobby_shell_prefix


def _is_spa_route(path: str) -> bool:
    normalized = path.rstrip("/")
    return bool(normalized) and any(pattern.fullmatch(normalized) for pattern in SPA_ROUTE_PATTERNS)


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
            if (
                status_code == 200
                and full_path.rstrip("/").startswith(LOBBY_SHELL_PREFIX)
                and lobby_index_path.is_file()
            ):
                return FileResponse(
                    lobby_index_path,
                    status_code=status_code,
                    headers={"Cache-Control": "no-cache"},
                )
            return FileResponse(
                index_path,
                status_code=status_code,
                headers={"Cache-Control": "no-cache"},
            )
    else:
        app.include_router(root.router)

    return app


app = create_app()
