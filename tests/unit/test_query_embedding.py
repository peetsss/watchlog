import asyncio
import json

import httpx
import pytest
from redis.exceptions import RedisError

from app.core.config import Settings
from app.services.query_embedding import QueryEmbeddingService


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.writes: list[tuple[str, str, int | None]] = []
        self.fail_get = False
        self.fail_set = False

    async def get(self, key: str) -> str | None:
        if self.fail_get:
            raise RedisError("redis down")
        return self.values.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        if self.fail_set:
            raise RedisError("redis down")
        self.values[key] = value
        self.writes.append((key, value, ex))


def _settings() -> Settings:
    return Settings(_env_file=None)


async def test_query_embedding_caches_the_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    settings = Settings(_env_file=None, embedding_cache_ttl_seconds=1234)
    service = QueryEmbeddingService(None, redis, settings)
    calls: list[str] = []
    captured: dict[str, object] = {}

    async def fake_request(client, query, **kwargs):
        calls.append(query)
        captured.update(kwargs)
        return [0.5] * 1024

    monkeypatch.setattr("app.services.query_embedding.request_query_vector_async", fake_request)

    first = await service.get("space opera")
    second = await service.get("space opera")

    assert first == second == [0.5] * 1024
    assert calls == ["space opera"]
    assert redis.writes[0][2] == 1234
    assert captured["timeout"] == settings.embedding_query_timeout_seconds


def test_query_embedding_cache_key_includes_the_model_and_digest() -> None:
    first = QueryEmbeddingService(
        None,
        FakeRedis(),
        Settings(_env_file=None, embedding_model="model-a", embedding_model_digest="digest-a"),
    )
    second = QueryEmbeddingService(
        None,
        FakeRedis(),
        Settings(_env_file=None, embedding_model="model-b", embedding_model_digest="digest-b"),
    )

    assert first._cache_key("space opera") != second._cache_key("space opera")


async def test_query_embedding_bounds_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, embedding_query_concurrency=2)
    service = QueryEmbeddingService(None, FakeRedis(), settings)
    active = 0
    max_active = 0

    async def fake_request(client, query, **kwargs):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.01)
        active -= 1
        return [0.5] * 1024

    monkeypatch.setattr("app.services.query_embedding.request_query_vector_async", fake_request)

    await asyncio.gather(*(service.get(f"query {index}") for index in range(5)))

    assert max_active == 2


async def test_query_embedding_falls_back_when_ollama_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    service = QueryEmbeddingService(None, FakeRedis(), _settings())

    async def fail(*args, **kwargs):
        raise httpx.ConnectError("ollama down")

    monkeypatch.setattr("app.services.query_embedding.request_query_vector_async", fail)

    assert await service.get("space opera") is None


async def test_query_embedding_bypasses_a_failed_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    redis.fail_get = True
    redis.fail_set = True
    service = QueryEmbeddingService(None, redis, _settings())

    async def fake_request(client, query, **kwargs):
        return [0.5] * 1024

    monkeypatch.setattr("app.services.query_embedding.request_query_vector_async", fake_request)

    assert await service.get("space opera") == [0.5] * 1024


async def test_query_embedding_ignores_malformed_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    service = QueryEmbeddingService(None, redis, _settings())
    redis.values[service._cache_key("space opera")] = "not-json"
    calls: list[str] = []

    async def fake_request(client, query, **kwargs):
        calls.append(query)
        return [0.5] * 1024

    monkeypatch.setattr("app.services.query_embedding.request_query_vector_async", fake_request)

    assert await service.get("space opera") == [0.5] * 1024
    assert calls == ["space opera"]


async def test_query_embedding_ignores_wrong_length_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    service = QueryEmbeddingService(None, redis, _settings())
    redis.values[service._cache_key("space opera")] = json.dumps([0.1, 0.2])
    calls: list[str] = []

    async def fake_request(client, query, **kwargs):
        calls.append(query)
        return [0.5] * 1024

    monkeypatch.setattr("app.services.query_embedding.request_query_vector_async", fake_request)

    assert await service.get("space opera") == [0.5] * 1024
    assert calls == ["space opera"]
