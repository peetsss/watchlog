from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from starlette.responses import Response

from app.core.config import Settings
from app.core.sessions import (
    USER_SESSIONS_PREFIX,
    MemorySessionStore,
    RedisSessionStore,
    SessionData,
    clear_auth_cookies,
    hash_session_id,
    new_session,
    set_auth_cookies,
    ttl_for,
)


def test_session_data_requires_matching_identity() -> None:
    now = datetime.now(UTC)

    with pytest.raises(ValidationError):
        SessionData(kind="member", csrf="token", created_at=now, last_seen=now)

    with pytest.raises(ValidationError):
        SessionData(kind="guest", csrf="token", created_at=now, last_seen=now)

    with pytest.raises(ValidationError):
        SessionData(kind="anonymous", user_id=1, csrf="token", created_at=now, last_seen=now)


def test_new_session_requires_a_valid_member_epoch() -> None:
    with pytest.raises(ValueError, match="requires a session epoch"):
        new_session("member", user_id=1)
    with pytest.raises(ValueError, match="Only a member session"):
        new_session("guest", guest_id=uuid4(), session_epoch=1)
    with pytest.raises(ValueError, match="must be positive"):
        new_session("member", user_id=1, session_epoch=0)


async def test_memory_store_round_trip_and_rotation() -> None:
    store = MemorySessionStore()
    data = new_session("member", user_id=42, session_epoch=1)

    session_id = await store.create(data, 60)
    assert await store.get(session_id) == data

    rotated_id = await store.rotate(session_id, data.model_copy(update={"csrf": "new"}), 60)

    assert rotated_id != session_id
    assert await store.get(session_id) is None
    rotated = await store.get(rotated_id)
    assert rotated is not None
    assert rotated.csrf == "new"

    await store.delete(rotated_id)
    assert await store.get(rotated_id) is None


async def test_memory_store_expires_sessions() -> None:
    now = [1000.0]
    store = MemorySessionStore(clock=lambda: now[0])
    session_id = await store.create(new_session("anonymous"), ttl=10)

    now[0] += 9
    assert await store.get(session_id) is not None

    now[0] += 2
    assert await store.get(session_id) is None


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.expiries: dict[str, int] = {}
        self.sets: dict[str, set[str]] = {}
        self.xx_calls: list[bool] = []

    async def set(self, key: str, value: str, ex: int | None = None, xx: bool = False) -> bool | None:
        self.xx_calls.append(xx)
        if xx and key not in self.data:
            return None
        self.data[key] = value
        if ex is not None:
            self.expiries[key] = ex
        return True

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def sadd(self, key: str, value: str) -> int:
        self.sets.setdefault(key, set()).add(value)
        return 1

    async def expire(self, key: str, ttl: int) -> int:
        self.expiries[key] = ttl
        return 1


async def test_redis_store_refresh_only_updates_existing_sessions() -> None:
    fake = FakeRedis()
    store = RedisSessionStore(fake, prefix="test:")
    data = new_session("member", user_id=42, session_epoch=1)
    session_id = await store.create(data, 30)
    refreshed = data.model_copy(update={"csrf": "new-csrf"})
    fake.sets.clear()

    assert await store.refresh(session_id, refreshed, 60) is True
    stored = await store.get(session_id)
    assert stored is not None
    assert stored.csrf == "new-csrf"
    user_key = f"{USER_SESSIONS_PREFIX}{data.user_id}"
    assert fake.sets[user_key] == {hash_session_id(session_id)}
    assert fake.expiries[user_key] == 60
    assert fake.expiries[store._key(session_id)] == 60

    sets_before = {key: set(value) for key, value in fake.sets.items()}
    assert await store.refresh("missing", refreshed, 60) is False
    assert len(fake.data) == 1
    assert fake.sets == sets_before


async def test_memory_store_refresh_extends_the_ttl() -> None:
    now = [1000.0]
    store = MemorySessionStore(clock=lambda: now[0])
    data = new_session("member", user_id=42, session_epoch=1)
    session_id = await store.create(data, 10)
    now[0] += 5

    assert await store.refresh(session_id, data, 10) is True
    now[0] += 6
    assert await store.get(session_id) is not None
    now[0] += 5
    assert await store.get(session_id) is None


async def test_memory_store_refresh_rejects_an_expired_session() -> None:
    now = [1000.0]
    store = MemorySessionStore(clock=lambda: now[0])
    data = new_session("member", user_id=42, session_epoch=1)
    session_id = await store.create(data, 10)
    now[0] += 11

    assert await store.refresh(session_id, data, 10) is False
    assert await store.get(session_id) is None


async def test_memory_store_refresh_only_updates_existing_sessions() -> None:
    store = MemorySessionStore()
    data = new_session("member", user_id=42, session_epoch=1)
    session_id = await store.create(data, 60)
    refreshed = data.model_copy(update={"csrf": "new-csrf"})

    assert await store.refresh(session_id, refreshed, 60) is True
    stored = await store.get(session_id)
    assert stored is not None
    assert stored.csrf == "new-csrf"

    await store.delete(session_id)

    assert await store.refresh(session_id, refreshed, 60) is False
    assert await store.get(session_id) is None


async def test_touch_extends_the_session() -> None:
    now = [1000.0]
    store = MemorySessionStore(clock=lambda: now[0])
    session_id = await store.create(new_session("anonymous"), ttl=10)

    now[0] += 9
    await store.touch(session_id, ttl=10)
    now[0] += 9

    assert await store.get(session_id) is not None


async def test_revoke_user_sessions_keeps_anonymous_sessions() -> None:
    store = MemorySessionStore()
    first = await store.create(new_session("member", user_id=42, session_epoch=1), ttl=60)
    second = await store.create(new_session("member", user_id=42, session_epoch=1), ttl=60)
    anonymous = await store.create(new_session("anonymous"), ttl=60)

    await store.revoke_user_sessions(42)

    assert await store.get(first) is None
    assert await store.get(second) is None
    assert await store.get(anonymous) is not None


async def test_rotated_session_stays_in_the_user_index() -> None:
    store = MemorySessionStore()
    original = await store.create(new_session("member", user_id=42, session_epoch=1), ttl=60)
    rotated = await store.rotate(original, new_session("member", user_id=42, session_epoch=1), ttl=60)

    await store.revoke_user_sessions(42)

    assert await store.get(rotated) is None


def test_session_id_hash_is_stable_and_one_way() -> None:
    session_id = "a-secret-session-id"

    digest = hash_session_id(session_id)

    assert digest == hash_session_id(session_id)
    assert len(digest) == 64
    assert session_id not in digest


def test_auth_cookies_use_security_flags() -> None:
    settings = Settings(
        _env_file=None,
        env="prod",
        secret_key="a" * 32,
        public_url="https://watchlog.example",
        database_url="postgresql+psycopg://user:secret@db.example:5432/watchlog",
        allowed_hosts="watchlog.example",
        trusted_origins="https://watchlog.example",
        trusted_proxy_ips="172.18.0.0/16",
        docs_enabled=False,
        mail_backend="resend",
        mail_from="watchlog <hello@watchlog.example>",
        resend_api_key="re_test",
    )
    response = Response()
    data = new_session("member", user_id=1, session_epoch=1)

    set_auth_cookies(response, "session-id", data, settings)

    cookies = response.headers.getlist("set-cookie")
    session_cookie = next(cookie for cookie in cookies if cookie.startswith("__Host-wl_session="))
    csrf_cookie = next(cookie for cookie in cookies if cookie.startswith("wl_csrf="))

    assert "HttpOnly" in session_cookie
    assert "Secure" in session_cookie
    assert "SameSite=lax" in session_cookie
    assert "Path=/" in session_cookie
    assert "HttpOnly" not in csrf_cookie
    assert "Secure" in csrf_cookie


def test_clear_auth_cookies_uses_production_names_and_flags() -> None:
    settings = Settings(
        _env_file=None,
        env="prod",
        secret_key="a" * 32,
        public_url="https://watchlog.example",
        database_url="postgresql+psycopg://user:secret@db.example:5432/watchlog",
        allowed_hosts="watchlog.example",
        trusted_origins="https://watchlog.example",
        trusted_proxy_ips="172.18.0.0/16",
        docs_enabled=False,
        mail_backend="resend",
        mail_from="watchlog <hello@watchlog.example>",
        resend_api_key="re_test",
    )
    response = Response()

    clear_auth_cookies(response, settings)

    cookies = response.headers.getlist("set-cookie")
    session_cookie = next(cookie for cookie in cookies if cookie.startswith("__Host-wl_session="))
    csrf_cookie = next(cookie for cookie in cookies if cookie.startswith("wl_csrf="))
    for cookie in (session_cookie, csrf_cookie):
        assert "Max-Age=0" in cookie
        assert "Path=/" in cookie
        assert "Secure" in cookie
    assert "HttpOnly" in session_cookie
    assert "HttpOnly" not in csrf_cookie


def test_ttl_for_uses_the_session_kind() -> None:
    settings = Settings(
        _env_file=None,
        session_ttl_seconds=100,
        guest_session_ttl_seconds=50,
        anonymous_session_ttl_seconds=10,
    )

    assert ttl_for("member", settings) == 100
    assert ttl_for("guest", settings) == 50
    assert ttl_for("anonymous", settings) == 10
