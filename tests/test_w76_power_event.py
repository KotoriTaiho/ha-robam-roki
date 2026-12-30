"""实际 141/16 结构配合模拟 MQTT 和 HA 路由，全部离线。"""

import asyncio
from types import SimpleNamespace as NS

import pytest
from test_w76_panel import (
    GUID,
    OTHER_GUID,
    _make_coordinator,
    _topic,
    body,
    g2,
    m,
    transport,
)

ON = bytes.fromhex("10010000") + bytes(10) + bytes.fromhex("0119010d")
OFF = bytes.fromhex("10000000") + bytes(10) + bytes.fromhex("0214041500000019010d")
BROADCAST = transport.topic_for(GUID, broadcast=True)


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(g2, "TIMING", g2.TIMING._replace(power_settle=0.005, power_timeout=0.15))
    c = _make_coordinator()
    c.client.user_id = "0" * 10
    c._last_seen = {}
    states, sent = [], []
    c.hass.states = NS(async_set=lambda *args: states.append(args))
    c.hass.async_create_task = asyncio.create_task
    panel = c.w76g2_panel = m.Control(c.hass, c, GUID, None)
    ready = asyncio.Event()

    async def drain():
        pass

    def send(packet):
        raw = packet[6 + len(_topic()) :]
        assert raw == GUID.encode() + bytes([134]) + c.client.user_id.encode()
        sent.append(raw[17])
        ready.set()

    def event(data=ON, topic=BROADCAST, guid=GUID):
        panel.receive(topic, guid.encode() + bytes([141]) + data)

    def status(power, raw=None):
        c._handle_mqtt_message(
            _topic(), GUID.encode() + bytes([135]) + (body(power, power) if raw is None else raw)
        )

    c._mqtt = NS(connected=True, _write_lock=asyncio.Lock(), _writer=NS(write=send, drain=drain))
    return NS(p=panel, c=c, event=event, status=status, sent=sent, states=states, ready=ready)


@pytest.mark.asyncio
@pytest.mark.parametrize("edge,power", [(ON, 1), (OFF, 0)])
async def test_one_query(rig, edge, power):
    r = rig
    p = r.p
    p.last = m.parse(body(1 - power, 0))
    p.note = "旧的结果"
    old = p.session
    r.event(edge)
    task = p._power_task
    r.event(edge)
    assert task is p._power_task and p.session != old and not p.note
    assert not p.last and not p.seen and not r.c._last_seen
    await asyncio.wait_for(r.ready.wait(), 1)
    r.status(1 - power)
    assert p.last is None
    r.status(power)
    await task
    r.event(edge)
    assert p._power_task is None and p.power_target is None and p.transport.pending is None
    assert r.sent == [134] and not p.records and p.seen > 0
    _, state, a = r.states[-1]
    assert state == "idle" and a["report"] == m.parse(body(power, power))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "edge",
    [
        ON[:-1],
        ON + b"\0",
        OFF[:-1],
        OFF[:-2] + b"\x02\0",
        ON[:1] + b"\x02" + ON[2:],
        b"\x10",
        ON[:14] + bytes(4),
    ],
)
async def test_malformed_preserves_interrupt(rig, edge):
    rig.event(edge)
    assert rig.p.interrupt == 1
    assert not rig.states and not rig.sent and rig.p._power_task is None


@pytest.mark.asyncio
async def test_scope(rig, monkeypatch):
    rig.event(topic=_topic())
    rig.event(guid=OTHER_GUID)
    rig.event(topic="unrelated")
    monkeypatch.delattr(g2, "power_event")
    rig.event()
    assert rig.p._power_task is None and not rig.states


@pytest.mark.asyncio
async def test_push_avoids_query(rig):
    r = rig
    r.event()
    task = r.p._power_task
    r.status(0)
    assert not r.p.last
    r.status(1)
    await asyncio.gather(task, return_exceptions=True)
    assert r.p.last == m.parse(body(1, 1)) and not r.sent and r.p.power_target is None


@pytest.mark.asyncio
@pytest.mark.parametrize("inflight", [False, True])
async def test_reverse(rig, inflight):
    r = rig
    r.event()
    first = r.p._power_task
    if inflight:
        await asyncio.wait_for(r.ready.wait(), 1)
        r.ready.clear()
    r.event(OFF)
    second = r.p._power_task
    await asyncio.gather(first, return_exceptions=True)
    await asyncio.wait_for(r.ready.wait(), 1)
    r.status(1)
    assert r.p.last is None
    r.status(0)
    await second
    assert r.p.last["power"] == 0 and r.sent == [134] * (1 + inflight)
    assert not r.p.lock.locked() and not r.p.records and r.states[-1][1] == "idle"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", ["timeout", "malformed", "offline", "late_learn", "unload", "during_write_lock"]
)
async def test_cleanup(rig, failure):
    r = rig
    if failure == "during_write_lock":
        await r.c._mqtt._write_lock.acquire()
    r.event()
    task = r.p._power_task
    if failure == "offline":
        r.c._mqtt.connected = False
    elif failure == "late_learn":
        r.c._learn = {}
    elif failure == "during_write_lock":
        await asyncio.sleep(0.03)
        assert r.p.lock.locked()
        r.c._learn = {}
        r.c._mqtt._write_lock.release()
    else:
        await asyncio.wait_for(r.ready.wait(), 1)
        if failure == "unload":
            r.p.closed = True
            r.p.cancel_power_sync()
        if failure == "malformed":
            r.status(1, b"\x01")
    if failure == "unload":
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        await task
        assert r.states[-1][1] == "idle"
    assert r.p.transport.pending is None and r.p._power_task is None and r.p.power_target is None
    assert not r.p.lock.locked() and not r.p.records and not r.p.last
    assert r.sent == ([134] if failure in ("unload", "timeout", "malformed") else [])


@pytest.mark.asyncio
async def test_learning_and_manual_read(rig):
    r = rig
    r.c._learn = {}
    r.event()
    assert r.p._power_task is None
    r.c._learn = None
    r.event()
    task = asyncio.create_task(r.p.perform({"operation": "read"}))
    await asyncio.wait_for(r.ready.wait(), 1)
    r.event(OFF)
    assert r.p._power_task is None
    r.status(0)
    await task
    assert r.p.last["power"] == 0 and r.sent == [134] and not r.p.records
