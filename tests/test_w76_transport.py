"""1.11.0 的收发边界。使用内存写锁、模拟时钟和临时 Python 包。"""

import asyncio
import sys
from types import SimpleNamespace as NS

import pytest
from test_w76_panel import (
    GUID,
    _make_coordinator,
    _topic,
    body,
    ctl,
    g2,
    ha,
    m,
    protocol,
    transport,
)


@pytest.fixture
def rig(monkeypatch):
    c = _make_coordinator()
    c.client.user_id = "0" * 10
    c.hass.states = NS(async_set=lambda *a: None)
    c.async_schedule_refresh = lambda **kwargs: None
    clock = NS(t=100, wait=0)
    monkeypatch.setattr(transport, "time", NS(monotonic=lambda: clock.t))
    monkeypatch.setattr(g2, "TIMING", g2.TIMING._replace(settle=0, retry=0))
    frames = []

    async def save(data):
        pass

    panel = m.Control(c.hass, c, GUID, NS(async_save=save))
    state = NS(panel=panel, c=c, clock=clock, frames=frames, reply=body(1, 1), ack=b"\x00")

    class Lock:
        async def __aenter__(self):
            if frames:
                clock.t += clock.wait

        async def __aexit__(self, *args):
            pass

    def send(data):
        assert data[0] == 0x32
        frame = data[len(_topic()) + 6 :]
        assert frame[:17] == GUID.encode()
        cmd = frame[17]
        frames.append(cmd)
        payload = state.reply if cmd == 134 else state.ack
        if payload is not None:
            panel.receive(_topic(), GUID.encode() + bytes([cmd + 1]) + payload)

    async def drain():
        pass

    c._mqtt = NS(connected=True, _writer=NS(write=send, drain=drain), _write_lock=Lock())
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("action", sorted(g2.ACTIONS | set(g2.LEVELS)))
@pytest.mark.parametrize("elapsed", [2.9, 3, 5])
async def test_one_shot_precheck_for_every_write(rig, action, elapsed):
    p = rig.panel
    kw = {}
    if action in ("start", "schedule"):
        kw = {"mode": 1, "extra": 3, "delay": 60 if action == "schedule" else 0}
    if action in g2.LEVELS:
        kw = {"level": 3}
    await p.exchange("read")
    rig.clock.wait = elapsed
    if elapsed < 3:
        await p.exchange(action, **kw)
    else:
        with pytest.raises(ctl.NotSent, match="过期"):
            await p.exchange(action, **kw)
    with pytest.raises(ctl.NotSent):
        await p.exchange(action, **kw)
    assert len(rig.frames) == 1 + int(elapsed < 3)
    assert p.transport.pending is None


@pytest.mark.asyncio
async def test_missing_writer_and_invalidated_precheck(rig):
    p = rig.panel
    await p.exchange("read")
    writer = rig.c._mqtt._writer
    del rig.c._mqtt._writer
    with pytest.raises(ctl.NotSent, match="接口"):
        await p.exchange("power_off")
    rig.c._mqtt._writer = writer
    with pytest.raises(ctl.NotSent, match="预查"):
        await p.exchange("power_off")
    assert rig.frames == [134]


@pytest.mark.asyncio
async def test_event_between_read_and_write(rig):
    p = rig.panel
    await p.exchange("read")
    p.receive(_topic(), GUID.encode() + bytes([140, 1]))
    with pytest.raises(ctl.NotSent, match="变化"):
        await p.exchange("power_off")
    assert rig.frames == [134]


@pytest.mark.asyncio
async def test_wait_timeout_precedes_write(rig, monkeypatch):
    monkeypatch.setattr(g2, "TIMING", g2.TIMING._replace(precheck=0.05))
    await rig.panel.exchange("read")
    lock = rig.c._mqtt._write_lock = asyncio.Lock()
    async with lock:
        with pytest.raises(ctl.NotSent, match="超时"):
            await asyncio.wait_for(rig.panel.exchange("power_off"), 1)
    assert rig.frames == [134] and rig.panel.transport.pending is None


@pytest.mark.asyncio
async def test_deadline_from_arrival_not_drain_or_write(rig):
    async def drain():
        rig.clock.t += 2

    rig.c._mqtt._writer.drain = drain
    await rig.panel.exchange("read")
    rig.clock.t += 1.1
    with pytest.raises(ctl.NotSent):
        await rig.panel.exchange("power_off")
    assert rig.frames == [134]


@pytest.mark.asyncio
async def test_expired_start_does_not_block_power_off(rig):
    p = rig.panel
    rig.clock.wait = 5
    with pytest.raises(ValueError, match="过期"):
        await p.perform(
            {"operation": "start", "confirmed": True, "mode": 1, "extra": 0, "session": p.session}
        )
    assert p.records[-1]["result"] == "blocked" and p.records[-1]["ack"] == "none"
    assert rig.frames == [134] and p.start_pending_until == p.block_until == 0


@pytest.mark.asyncio
async def test_blocked_stop_restores_statistics(rig):
    p = rig.panel
    restored = []
    p.stats = NS(begin_stop=lambda: 42, reject_stop=restored.append, live=dict, ingest=lambda *a, **kw: None)
    rig.reply = body(2, 1)
    rig.clock.wait = 5
    with pytest.raises(ValueError, match="过期"):
        await p.perform(
            {"operation": "stop", "expected": 2, "held": True, "mode": 1, "session": p.session}
        )
    assert restored == [42] and rig.frames == [134]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["ack", "drain", "writer", "client", "malformed"])
async def test_post_write_timeout_only_reads(rig, monkeypatch, fault):
    p = rig.panel
    rig.reply = body(0, 0)
    rig.ack = None
    monkeypatch.setattr(g2, "TIMING", g2.TIMING._replace(reply=0.04, drain=0.04))

    async def drain():
        if rig.frames[-1] == 128:
            rig.reply = body(1, 0)
            if fault == "drain":
                await asyncio.Event().wait()
            if fault in ("writer", "client", "malformed"):
                if fault == "client":
                    rig.c._mqtt = NS(**vars(rig.c._mqtt))
                else:
                    rig.c._mqtt._writer = NS(**vars(rig.c._mqtt._writer))
                ack = b"" if fault == "malformed" else b"\x00"
                p.receive(_topic(), GUID.encode() + bytes([129]) + ack)

    rig.c._mqtt._writer.drain = drain
    await asyncio.wait_for(p.perform({"operation": "power"}), 1)
    assert rig.frames == [134, 128, 134] and p.transport.pending is None
    assert (p.records[-1]["ack"], p.records[-1]["result"]) == ("timeout", "unconfirmed")


@pytest.mark.asyncio
async def test_ack_already_received_survives_disconnect(rig):
    await rig.panel.exchange("read")

    async def drain():
        rig.c._mqtt._writer = None

    rig.c._mqtt._writer.drain = drain
    await rig.panel.exchange("power_off")
    assert rig.frames == [134, 128]


@pytest.mark.asyncio
async def test_reconnected_status_is_live_but_cannot_complete_old_read(rig, monkeypatch):
    monkeypatch.setattr(g2, "TIMING", g2.TIMING._replace(reply=0.04))
    p = rig.panel
    rig.reply = None
    published = []
    p.stats = NS(live=dict, ingest=lambda kind, value, publish: published.append(publish))

    async def drain():
        rig.c._mqtt._writer = NS(**vars(rig.c._mqtt._writer))
        p.receive(_topic(), GUID.encode() + bytes([135]) + body(1, 1))

    rig.c._mqtt._writer.drain = drain
    with pytest.raises(TimeoutError):
        await p.exchange("read")
    assert published == [True] and p.transport.pending is None
    with pytest.raises(ctl.NotSent):
        await p.exchange("power_off")
    assert rig.frames == [134]


@pytest.mark.asyncio
async def test_custom_codec_owns_response_id(rig):
    calls = []

    def decode(profile, cmd, raw, broadcast):
        calls.append(cmd)
        return "status", protocol.parse(profile, raw)

    def send(packet):
        assert packet.endswith(b"\x63\x01")
        rig.panel.receive(_topic(), GUID.encode() + bytes([201]) + rig.reply)

    rig.c._mqtt._writer.write = send
    codec = NS(frame=lambda *a, **kw: (b"\x63\x01", 201), decode=decode)
    link = transport.MQTTTransport(rig.c, codec)
    panel = ctl.Control(rig.c.hass, rig.c, GUID, None, profile=g2, transport=link)
    rig.panel = panel
    assert (await asyncio.wait_for(panel.exchange("read"), 1))["power"] == 1
    assert calls == [201]


@pytest.fixture
def optional(tmp_path, monkeypatch):
    name = "_w76_optional_fixture"
    monkeypatch.syspath_prepend(str(tmp_path))
    root = tmp_path / name
    monkeypatch.setattr(ha, "__file__", str(root / "w76g2_control.py"))
    monkeypatch.setattr(ha, "__package__", name)
    try:
        yield root / "dishwasher" / "overrides"
    finally:
        for key in tuple(sys.modules):
            if key == name or key.startswith(name + "."):
                sys.modules.pop(key)


def test_missing_and_unrelated_files(optional):
    assert ha._implementations(g2, True) == (ha.protocol, None)
    assert not optional.exists()
    optional.mkdir(parents=True)
    (optional / "unused.py").write_text("raise AssertionError")
    assert ha._implementations(g2, True) == (ha.protocol, None)
    with pytest.raises(ValueError):
        ha._optional("../mqtt")


def test_override_selection_and_shared_client(optional):
    optional.mkdir(parents=True)
    (optional / "rxwj.py").write_text("def op(): pass\nframe = decode = accepted = op\n")
    (optional / "mqtt.py").write_text("from custom_components.robam_roki.mqtt import RokiMqttClient\n")
    codec, client = ha._implementations(g2, False)
    assert codec is not ha.protocol and client is None
    assert "_w76_optional_fixture.dishwasher.overrides.mqtt" not in sys.modules
    codec2, client = ha._implementations(g2, True)
    assert codec2 is codec and client.__name__ == "RokiMqttClient"


@pytest.mark.parametrize("name", ["rxwj", "mqtt"])
def test_incomplete_override_never_silently_swaps(optional, name):
    optional.mkdir(parents=True)
    (optional / (name + ".py")).write_text("pass\n")
    with pytest.raises(ValueError, match="不完整"):
        ha._implementations(g2, True)


@pytest.mark.asyncio
@pytest.mark.parametrize("custom", [False,True])
async def test_coordinator_uses_selected_client_without_network(monkeypatch,custom):
    c=_make_coordinator()
    c._mqtt=None
    c.devices=c.devices[:1]
    calls=[]

    async def guid():
        return c.client.app_guid

    class Client:
        def __init__(self,name,*,on_message):
            calls.append((type(self),name,on_message))

        def add_topics(self,topics):
            calls.append(topics)

        async def async_start(self):
            c._stopping=True

        async def async_wait_connected(self,timeout):
            pass

        async def async_stop(self):
            calls.append("closed")

    class Replacement(Client):
        pass

    monkeypatch.setitem(c._mqtt_loop.__func__.__globals__, "RokiMqttClient", Client)
    c.client=NS(user_id="0"*10,async_get_app_guid=guid,app_guid="A"*17)
    if custom:
        c.w76g2_client_type=Replacement
    await asyncio.wait_for(c._mqtt_loop(),1)
    assert calls==[
        (Replacement if custom else Client,c.client.app_guid,c._handle_mqtt_message),
        {_topic(GUID),transport.topic_for(GUID,broadcast=True),_topic(c.client.app_guid)},
        "closed"]
    assert c._mqtt is None and not c.mqtt_connected
