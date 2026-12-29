import asyncio
import json

import pytest

from backend.app.core.sse import SSEHub, VALID_TOPICS


@pytest.mark.asyncio
async def test_stream_filters_and_disconnect():
    hub = SSEHub()
    topics, stations = {"drift"}, {1}
    stream = hub.stream(topics, stations)
    try:
        assert (await anext(stream)).startswith("event: connected\n")
        topics.add("shortage")
        stations.add(2)
        await hub.publish("shortage", {}, station_id=1)
        await hub.publish("drift", {}, station_id=2)
        await hub.publish("drift", {"code": "D1"}, station_id=1)
        frame = await asyncio.wait_for(anext(stream), timeout=1)
        assert frame.startswith("event: drift\n")
        assert json.loads(frame.split("data: ")[1])["payload"] == {"code": "D1"}
    finally:
        await stream.aclose()
    assert not hub._subscribers


@pytest.mark.asyncio
async def test_identical_district_subscriptions_are_independent():
    hub = SSEHub()
    first = await hub.subscribe(set(VALID_TOPICS))
    second = await hub.subscribe(set(VALID_TOPICS))
    await hub.unsubscribe(first)
    await hub.publish("shortage", {}, station_id=2)
    assert first[0].empty()
    assert second[0].get_nowait()["station_id"] == 2


@pytest.mark.asyncio
async def test_empty_filters_do_not_expand_access():
    hub = SSEHub()
    no_topics = await hub.subscribe(topics=set())
    no_stations = await hub.subscribe(station_ids=set())
    await hub.publish("drift", {}, station_id=1)
    assert no_topics[0].empty()
    assert no_stations[0].empty()
