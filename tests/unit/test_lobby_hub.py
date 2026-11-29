from uuid import uuid4

from app.realtime.events import LobbyChanged, LobbyRestarted
from app.realtime.hub import (
    MemoryLobbyHub,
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
