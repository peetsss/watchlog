import json
import logging
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Final, Protocol

import httpx

from app.clients.tmdb_payload import as_float, as_int

logger = logging.getLogger(__name__)

EXPORT_TIMEOUT_SECONDS: Final[float] = 120.0
EXPORT_BASE_URL: Final[str] = "https://files.tmdb.org/p/exports"
STREAM_ERRORS: Final[tuple[type[Exception], ...]] = (httpx.HTTPError, zlib.error, EOFError, OSError)


@dataclass(frozen=True)
class PopularityRow:
    tmdb_id: int
    popularity: float
    adult: bool


class DailyExportStream(Protocol):
    def __enter__(self) -> Iterator[PopularityRow]: ...

    def __exit__(self, *args: object) -> None: ...


class DailyPopularitySource(Protocol):
    def open(self, day: date) -> DailyExportStream | None: ...


def parse_daily_export(lines: Iterator[bytes]) -> Iterator[PopularityRow]:
    for line in lines:
        text = line.decode("utf-8", errors="ignore").strip()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except ValueError:
            logger.warning("skipping malformed TMDB daily export line")
            continue
        if not isinstance(payload, dict):
            continue
        tmdb_id = as_int(payload.get("id"))
        popularity = as_float(payload.get("popularity"))
        if tmdb_id is None or popularity is None:
            continue
        yield PopularityRow(tmdb_id=tmdb_id, popularity=popularity, adult=payload.get("adult") is True)


def _gunzip_lines(chunks: Iterator[bytes]) -> Iterator[bytes]:
    decompressor = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
    buffer = b""
    for chunk in chunks:
        buffer += decompressor.decompress(chunk)
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            yield line
    buffer += decompressor.flush()
    if buffer:
        yield buffer
    if not decompressor.eof:
        raise EOFError("truncated TMDB daily export gzip stream")


class _TmdbDailyExportStream:
    def __init__(self, response: httpx.Response) -> None:
        self._response = response

    def __enter__(self) -> Iterator[PopularityRow]:
        return parse_daily_export(_gunzip_lines(self._response.iter_raw()))

    def __exit__(self, *args: object) -> None:
        self._response.close()


class TmdbDailyExportClient:
    def __init__(
        self,
        timeout: float = EXPORT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(base_url=EXPORT_BASE_URL, timeout=timeout, transport=transport)

    def __enter__(self) -> TmdbDailyExportClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def open(self, day: date) -> _TmdbDailyExportStream | None:
        filename = f"movie_ids_{day.strftime('%m_%d_%Y')}.json.gz"
        request = self._client.build_request("GET", filename)
        try:
            response = self._client.send(request, stream=True)
        except httpx.HTTPError as exc:
            logger.error("TMDB daily export request for %s failed: %s", filename, type(exc).__name__)
            return None
        if response.status_code != 200:
            logger.warning(
                "TMDB daily export %s unavailable (HTTP %s); export date %s",
                filename,
                response.status_code,
                day.isoformat(),
            )
            response.close()
            return None
        return _TmdbDailyExportStream(response)


def tmdb_daily_export_client() -> TmdbDailyExportClient:
    return TmdbDailyExportClient()
