"""M1 · 用真实消息分发和模拟 MQTT 检查面板写入及状态时效。"""

import asyncio
import time
from types import SimpleNamespace as NS

import pytest
from test_w76_panel import GUID, _topic, body, g2
from test_w76_power_event import ON, BROADCAST, rig
from custom_components.robam_roki import w76g2_stats as stats

BEAT = bytes([141, 21]) + bytes(13) + bytes([2, 23, 1, 0, 25, 1, 0])


@pytest.fixture
def panel(rig):
    rig.p.stats = stats.Passive(rig.p, None, None)
    rig.feed = lambda raw, topic=_topic(): rig.c._handle_mqtt_message(topic, GUID.encode() + raw)
    return rig


def test_heartbeats_only_extend_online_time(panel, monkeypatch):
    r = panel
    for t in (100, 102, 104):
        monkeypatch.setattr(time, "time", lambda: t)
        r.feed(BEAT)
        assert r.c._last_seen[GUID] == t and r.c.online_state(GUID)
        assert r.c.online_details(GUID)["最近上报"] is None
    monkeypatch.setattr(time, "time", lambda: 1000)
    r.feed(BEAT[:-1])
    assert r.c._last_seen[GUID] == 104 and not r.c.online_state(GUID)
    assert not r.states and not r.sent


def test_push_without_power_event_survives_repeated_stale_polls(panel, monkeypatch):
    r = panel
    clock = NS(t=100)
    monkeypatch.setattr(stats, "time", NS(time=time.time, monotonic=lambda: clock.t))
    stale = dict(powerState=0, workMode=0, workRemainSeconds=0, alarm=0, automaticReleaseSwitch=4)
    r.c.data[GUID] = stale
    r.p.stats.update()
    first = r.states[-1][2]["readings"]
    for elapsed in range(0, 91, 10):
        clock.t = 100 + elapsed
        r.status(1)
        if elapsed % 30 == 0:
            r.c.data[GUID] = dict(stale)
            r.p.stats.update()
        attrs = r.states[-1][2]
        assert attrs["readings"]["powerState"] == attrs["wash"]["power"] == 1
        assert attrs["readings"]["automaticReleaseSwitch"] == 4
    assert first["powerState"] == 0 and len(r.states) == 2 and not r.sent
    r.status(0, b"\x00")
    assert len(r.states) == 2
    r.status(0)
    assert len(r.states) == 3 and r.states[-1][2]["readings"]["powerState"] == 0


def test_push_updates_readings_without_changing_phase(panel):
    r = panel
    frame = bytearray(body(2, 4, 14))
    frame[3] = 18
    frame[20] += 3
    frame.extend([10, 1, 1, 1, 2, 145, 1, 15, 1, 4])
    r.status(2, frame)
    frame[3] = 17
    frame[-1] = 9  # Invalid detergent level must not turn into a usable value.
    r.status(2, frame)
    r.status(2, frame)
    assert len(r.states) == 2
    before, after = [s[2]["readings"] for s in r.states]
    assert before["automaticReleaseSwitch"] == 4 and after["automaticReleaseSwitch"] is None
    assert after["workRemainSeconds"] == 17 and after["currentWaterTemp"] == 401
    assert after["workProgressState"] == 1 and after["additionalFunction"] == 14


def test_missing_tlv_uses_cloud_only_until_cloud_failure(panel):
    r = panel
    r.c.data[GUID] = dict(powerState=1, workMode=1, automaticReleaseSwitch=4)
    r.p.stats.update()
    frame = bytearray(body(1, 1))
    frame[20] += 1
    r.status(1, frame + bytes([15, 1, 3]))
    assert r.p.readings["automaticReleaseSwitch"] == 3
    r.status(1)
    assert r.p.readings["automaticReleaseSwitch"] == 4
    r.c.last_update_success = False
    r.p.stats.update()
    assert r.p.readings == {}
    r.status(1)
    assert r.p.readings["automaticReleaseSwitch"] is None
    assert r.p.readings["powerState"] == 1


def test_same_status_and_late_cloud(panel, monkeypatch):
    r = panel
    clock = NS(t=100)
    monkeypatch.setattr(stats, "time", NS(time=time.time, monotonic=lambda: clock.t))
    r.status(1)
    clock.t += 20
    r.status(1)
    assert len(r.states) == 1
    stale = dict(powerState=0, workMode=0, workRemainSeconds=0, alarm=0)
    r.c.data[GUID] = stale
    clock.t += 10  # 首帧已过期，重复回报仍须延长 MQTT 优先窗口。
    r.p.stats.update()
    assert r.p.stats.prefer_live(stale)
    clock.t += stats.MQTT_GRACE
    r.p.stats.update()
    assert len(r.states) == 1 and r.p.stats.live()["power"] == 1
    r.c.data[GUID] = dict(stale)
    r.p.stats.update()
    assert len(r.states) == 2 and r.p.stats.live()["power"] == 0


@pytest.mark.asyncio
async def test_reconnect_needs_fresh_precheck(panel, monkeypatch):
    r = panel
    task = asyncio.create_task(r.p.exchange("read"))
    await asyncio.wait_for(r.ready.wait(), 1)
    r.status(1)
    await task
    r.c._mqtt_connected = False
    assert r.c.online_state(GUID) is None
    later = r.c._last_seen[GUID] + 3600
    monkeypatch.setattr(time, "time", lambda: later)
    r.c._mqtt = NS(**vars(r.c._mqtt))
    r.c._mqtt_connected = True
    assert r.c.online_state(GUID) is False
    with pytest.raises(ValueError, match="连接或状态已变化"):
        await r.p.exchange("power_off")
    r.feed(BEAT)
    assert r.c.online_state(GUID) and r.sent == [134]
    r.status(0)
    assert r.states[-1][2]["wash"]["power"] == 0


@pytest.mark.asyncio
async def test_power_query_publishes_one_consistent_report(panel):
    r = panel
    old_session = r.p.session
    for _ in range(2):
        r.feed(bytes([141]) + ON, BROADCAST)
    task = r.p._power_task
    await asyncio.wait_for(r.ready.wait(), 1)
    r.status(1)
    await task
    assert r.sent == [134] and old_session != r.p.session
    assert [state for _, state, _ in r.states] == ["busy", "busy", "idle"]
    assert r.states[0][2]["report"] is None
    for _, _, attrs in r.states[1:]:
        assert attrs["wash"]["power"] == attrs["report"]["power"] == 1
        assert attrs["seen"] > 0 and attrs["session"] == r.p.session


@pytest.mark.asyncio
async def test_push_before_query_no_intermediate_wash(panel):
    r = panel
    r.event()
    task = r.p._power_task
    await asyncio.sleep(0)
    r.status(1)
    await asyncio.gather(task, return_exceptions=True)
    assert not r.sent
    assert [state for _, state, _ in r.states] == ["busy", "idle"]
    assert r.states[-1][2]["wash"]["power"] == r.p.last["power"] == 1


@pytest.mark.asyncio
async def test_repeat_manual_read_keeps_freshness(panel, monkeypatch):
    r = panel
    for t in (100, 120):
        monkeypatch.setattr(time, "time", lambda: t)
        r.ready.clear()
        task = asyncio.create_task(r.p.perform({"operation": "read"}))
        await asyncio.wait_for(r.ready.wait(), 1)
        r.status(1)
        await task
        assert r.states[-1][2]["seen"] == r.c._last_seen[GUID] == t
    assert r.sent == [134, 134]
    assert [s for _, s, _ in r.states] == ["busy", "busy", "idle"] * 2


@pytest.mark.asyncio
async def test_push_while_waiting_for_write_lock_restores_idle(panel):
    r = panel
    async with r.c._mqtt._write_lock:
        r.event()
        task = r.p._power_task
        async with asyncio.timeout(1):
            while not r.p.lock.locked():
                await asyncio.sleep(0.001)
        r.status(1)
        await asyncio.gather(task, return_exceptions=True)
    assert not r.sent and not r.p.lock.locked()
    assert r.states[-1][1] == "idle" and r.states[-1][2]["report"]["power"] == 1


@pytest.mark.asyncio
async def test_status_during_write_ack_is_not_deferred(panel):
    r = panel
    read = asyncio.create_task(r.p.exchange("read"))
    await asyncio.wait_for(r.ready.wait(), 1)
    r.status(1)
    await read
    r.ready.clear()
    r.c._mqtt._writer.write = lambda packet: r.ready.set()
    write = asyncio.create_task(r.p.exchange("power_off"))
    await asyncio.wait_for(r.ready.wait(), 1)
    r.status(0)
    assert r.states[-1][2]["wash"]["power"] == 0 and not write.done()
    attrs = r.states[-1][2]
    assert attrs["readings"]["powerState"] == 0
    assert not attrs["report"] or attrs["report"]["power"] == 0
    r.feed(bytes([129, 0]))
    await write


@pytest.mark.asyncio
async def test_start_reports_keep_session_and_final_result(panel, monkeypatch):
    r = panel
    monkeypatch.setattr(g2, "TIMING", g2.TIMING._replace(settle=0))
    saved, scheduled = [], []

    async def save(data):
        saved.append(data)

    def reply(packet):
        cmd = packet[6 + len(_topic()) + 17]
        r.sent.append(cmd)
        if cmd == 134:
            r.status(1, body() if len(r.sent) == 1 else body(2, 4, 14))
        else:
            r.feed(bytes([133, 0]))

    r.p.store = NS(async_save=save)
    r.c.async_schedule_refresh = lambda **kwargs: scheduled.append(kwargs)
    r.c._mqtt._writer.write = reply
    session = r.p.session
    await r.p.perform(dict(operation="start", session=session, mode=4, extra=14, confirmed=True))
    assert r.sent == [134, 132, 134] and scheduled == [{"delay": 3}]
    assert [s for _, s, _ in r.states] == ["busy", "busy", "busy", "idle"]
    _, before, after, done = [attrs for _, _, attrs in r.states]
    assert before["wash"]["power"] == before["report"]["power"] == 1
    assert after["wash"]["power"] == after["report"]["power"] == 2
    assert before["session"] == session != after["session"] == done["session"]
    assert done["history_count"] == 1 and done["note"]
    assert saved[0]["records"][-1]["result"] == "matched"
