from uuid import uuid4

import pytest

from app.realtime.events import LobbyChanged, LobbyRestarted
from app.realtime.hub import (
    MemoryLobbyHub,
    RedisLobbyHub,
    channel_for,
    deserialize_event,
    publish_events_sync,
    serialize_event,
)


async def test_memory_hub_dispatches_and_unregisters() -> None:
    hub = MemoryLobbyHub()
    lobby_id = uuid4()
    received = []

    async def callback(event: object) -> None:
        received.append(event)

    event = LobbyChanged(lobby_id, 3, "vote")
    await hub.register(lobby_id, callback)
    await hub.publish(event)

    assert received == [event]

    await hub.unregister(lobby_id, callback)
    await hub.publish(LobbyChanged(lobby_id, 4, "vote"))

    assert len(received) == 1


async def test_memory_hub_isolates_a_failing_callback(caplog: pytest.LogCaptureFixture) -> None:
    hub = MemoryLobbyHub()
    lobby_id = uuid4()
    received = []

    async def failing(event: object) -> None:
        raise RuntimeError("callback failed")

    async def callback(event: object) -> None:
        received.append(event)

    event = LobbyChanged(lobby_id, 5, "vote")
    await hub.register(lobby_id, failing)
    await hub.register(lobby_id, callback)
    await hub.publish(event)

    assert received == [event]
    assert "Lobby callback failed" in caplog.text


def test_events_round_trip() -> None:
    changed = LobbyChanged(uuid4(), 7, "ready")
    restarted = LobbyRestarted(uuid4(), uuid4())

    assert deserialize_event(serialize_event(changed)) == changed
    assert deserialize_event(serialize_event(restarted)) == restarted
    assert deserialize_event("not json") is None
    assert deserialize_event('{"type": "unknown"}') is None


def test_sync_publisher_uses_the_same_channel_and_codec() -> None:
    class FakeRedis:
        def __init__(self) -> None:
            self.published: list[tuple[str, str]] = []

        def publish(self, channel: str, payload: str) -> None:
            self.published.append((channel, payload))

    lobby_id = uuid4()
    event = LobbyChanged(lobby_id, 4, "guest_cleanup")
    redis = FakeRedis()

    publish_events_sync(redis, [event], prefix="test:lobby:")

    assert redis.published[0][0] == f"test:lobby:{lobby_id}"
    assert channel_for(lobby_id) == f"watchlog:lobby:{lobby_id}"
    assert deserialize_event(redis.published[0][1]) == event


async def test_redis_hub_delegates_callbacks_to_the_shared_registry() -> None:
    hub = RedisLobbyHub(None)
    lobby_id = uuid4()
    received = []

    async def callback(event: object) -> None:
        received.append(event)

    event = LobbyChanged(lobby_id, 6, "vote")
    await hub.register(lobby_id, callback)
    await hub._dispatch(event)

    assert received == [event]

    await hub.unregister(lobby_id, callback)
    await hub._dispatch(LobbyChanged(lobby_id, 7, "vote"))

    assert len(received) == 1
