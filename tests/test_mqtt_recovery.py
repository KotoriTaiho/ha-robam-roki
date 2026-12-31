"""Simulate an unresponsive stream without opening sockets."""

import asyncio
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from test_learn_mode import APP_GUID, mqtt

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("fault", ["write", "drain", "lock", "expired", "eof", "stop"])
async def test_connection_lifetime(monkeypatch, fault):
    client = mqtt.RokiMqttClient(APP_GUID)
    blocked = asyncio.Event()
    connected_again = asyncio.Event()
    read_done = asyncio.Event()
    closed = Mock()
    abort = Mock()
    attempts = []
    sleep = asyncio.sleep

    async def tick(seconds):
        await sleep(0)
        if seconds == 2:
            assert read_done.is_set() and not client.connected
            closed.assert_called_once()

    async def drain():
        if fault == "write":
            raise ConnectionError()
        await blocked.wait()

    async def close():
        if fault == "drain":
            await blocked.wait()

    async def connect():
        attempts.append(1)
        client._last_rx = time.monotonic() - (100 if fault == "expired" else 0)
        client._writer = NS(write=Mock(), drain=drain, close=closed, wait_closed=close,
                            transport=NS(abort=abort))
        if len(attempts) > 1:
            connected_again.set()

    async def read():
        try:
            if fault == "eof" and len(attempts) == 1:
                raise EOFError()
            await blocked.wait()
        finally:
            read_done.set()

    monkeypatch.setattr(client, "_async_connect_once", connect)
    monkeypatch.setattr(client, "_async_read_loop", read)
    monkeypatch.setattr(mqtt, "MQTT_IO_TIMEOUT", 0.02)
    monkeypatch.setattr(mqtt, "asyncio", NS(**{**vars(asyncio), "sleep": tick}))
    if fault == "lock":
        await client._write_lock.acquire()
    await client.async_start()
    try:
        await client.async_wait_connected(0.5)
        if fault != "stop":
            await asyncio.wait_for(connected_again.wait(), 0.5)
            assert client.connected
    finally:
        await asyncio.wait_for(client.async_stop(), 0.5)
    assert not client.connected and client._writer is None and client._task is None
    assert len(attempts) == closed.call_count == (1 if fault == "stop" else 2)
    assert abort.call_count == (2 if fault == "drain" else 0)


async def test_blocked_publish_releases_lock():
    client = mqtt.RokiMqttClient(APP_GUID)
    client._writer = NS(write=Mock(), drain=asyncio.Event().wait)
    client._connected.set()
    with pytest.raises(mqtt.RokiMqttError):
        await asyncio.wait_for(client.async_publish("topic", b"sample", 0.02), 0.5)
    assert not client._write_lock.locked()
    client._writer.write.assert_called_once()


async def test_waiting_publish_cannot_cross_connections():
    client = mqtt.RokiMqttClient(APP_GUID)
    old, new = Mock(), Mock()
    client._writer = old
    client._connected.set()
    async with client._write_lock:
        task = asyncio.create_task(client.async_publish("topic", b"sample"))
        await asyncio.sleep(0)
        client._writer = new
    with pytest.raises(mqtt.RokiMqttError):
        await task
    old.write.assert_not_called()
    new.write.assert_not_called()
