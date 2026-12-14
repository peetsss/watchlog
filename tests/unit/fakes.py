from collections.abc import Iterator
from datetime import date

from app.clients.tmdb_exports import PopularityRow


class FakeExportStream:
    def __init__(self, rows: list[PopularityRow]) -> None:
        self._rows = rows

    def __enter__(self) -> Iterator[PopularityRow]:
        return iter(self._rows)

    def __exit__(self, *args: object) -> None:
        return None


class FakeDailySource:
    def __init__(
        self,
        available: dict[date, list[PopularityRow]] | list[PopularityRow] | None,
    ) -> None:
        self._by_day: dict[date, list[PopularityRow]] = available if isinstance(available, dict) else {}
        self._every_day: list[PopularityRow] | None = available if isinstance(available, list) else None
        self.requested: list[date] = []

    def __enter__(self) -> FakeDailySource:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def open(self, day: date) -> FakeExportStream | None:
        self.requested.append(day)
        rows = self._by_day.get(day, self._every_day)
        if rows is None:
            return None
        return FakeExportStream(rows)
