import asyncio
import hashlib
import json
import logging

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.services.embeddings import EMBED_DIMENSIONS, request_query_vector_async

logger = logging.getLogger(__name__)


class QueryEmbeddingService:
    def __init__(self, client: httpx.AsyncClient, redis: Redis, settings: Settings) -> None:
        self._client = client
        self._redis = redis
        self._settings = settings
        self._semaphore = asyncio.Semaphore(settings.embedding_query_concurrency)

    def _cache_key(self, query: str) -> str:
        digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
        return f"query-embedding:{self._settings.embedding_model}:{self._settings.embedding_model_digest}:{digest}"

    @staticmethod
    def _decode(raw: object) -> list[float] | None:
        try:
            values = json.loads(raw)
        except TypeError, ValueError:
            return None
        if not isinstance(values, list) or len(values) != EMBED_DIMENSIONS:
            return None
        try:
            return [float(value) for value in values]
        except TypeError, ValueError:
            return None

    async def get(self, query: str) -> list[float] | None:
        key = self._cache_key(query)
        try:
            cached = await self._redis.get(key)
        except RedisError:
            logger.exception("Failed to read the query embedding cache")
            cached = None
        if cached is not None:
            vector = self._decode(cached)
            if vector is not None:
                return vector
        try:
            async with self._semaphore:
                vector = await request_query_vector_async(
                    self._client,
                    query,
                    model=self._settings.embedding_model,
                    ollama_url=self._settings.ollama_url,
                    dimensions=self._settings.embedding_dimensions,
                    timeout=self._settings.embedding_query_timeout_seconds,
                )
        except httpx.HTTPError, ValueError, TypeError:
            logger.warning("Query embedding failed; using lexical retrieval", exc_info=True)
            return None
        try:
            await self._redis.set(
                key,
                json.dumps(vector),
                ex=self._settings.embedding_cache_ttl_seconds,
            )
        except RedisError:
            logger.exception("Failed to cache the query embedding")
        return vector
