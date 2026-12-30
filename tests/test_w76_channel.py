"""1.8.0 通道、只读档位和预查边界。无网络、真实账号或真实设备。"""

import asyncio
from types import SimpleNamespace as NS
from typing import ClassVar

import pytest
from test_w76_panel import (
    GUID,
    _make_coordinator,
    body,
    ctl,
    g2,
    m,
    protocol,
    transport,
)

# isort: split
from custom_components.robam_roki.dishwasher.operations import validate_status


class ReadOnlyDose(g2):
    LEVELS: ClassVar[dict] = {**g2.LEVELS, "set_detergent": g2.LEVELS["set_detergent"]._replace(key=None)}


def make_panel(channel, profile=g2):
    saved = []

    async def save(item):
        saved.append(item)

    c = NS(learn_active=lambda: False, async_schedule_refresh=lambda **kw: None)
    hass = NS(states=NS(async_set=lambda *args: None))
    return ctl.Control(hass, c, GUID, NS(async_save=save), profile=profile, transport=channel), saved


def test_read_only_dose():
    profile = ReadOnlyDose
    payload = profile.panel_attributes()
    assert payload["catalog"]["levels"]["set_detergent"] == [
        "洗涤剂",
        "detergent_level",
        "automaticReleaseSwitch",
        8,
    ]
    assert payload["level_limits"] == {"set_rinse": 6, "set_salt": 8}
    assert not profile.supports("set_detergent")
    assert profile.supports("set_salt") and g2.supports("set_detergent")
    with pytest.raises(ValueError):
        protocol.request(profile, "0" * 10, "set_detergent", level=3)
    panel, saved = make_panel(NS(), profile)
    with pytest.raises(ValueError, match="不支持"):
        asyncio.run(
            panel.perform(
                {
                    "operation": "set_detergent",
                    "expected": 4,
                    "level": 3,
                    "confirmed": True,
                    "session": panel.session,
                }
            )
        )
    assert not saved


@pytest.mark.parametrize(
    "key",
    ["power", "mode", "left", "auto", "door", "lock", "fan", "alarm", "reserved", "scheduled", "delay"],
)
def test_partial_read_not_a_precheck(key):
    state = m.parse(body(0, 0))
    validate_status(state)
    for invalid in (None, False, -1, "0"):
        with pytest.raises(ValueError, match="状态不完整"):
            validate_status({**state, key: invalid})
    del state[key]
    with pytest.raises(ValueError):
        validate_status(state)


@pytest.mark.parametrize("reply", [None, False, 0, 1, b"\x00", {"ok": True}])
def test_never_assume_acceptance(reply):
    calls = []

    async def exchange(panel, action, **kwargs):
        calls.append(action)
        return m.parse(body(0, 0)) if action == "read" else reply

    panel, saved = make_panel(NS(exchange=exchange))
    with pytest.raises(ValueError, match="明确回执"):
        asyncio.run(panel.perform({"operation": "power"}))
    assert calls == ["read", "power"]
    row = saved[-1]["records"][-1]
    assert row["ack"] == "none" and row["result"] == "error"


@pytest.mark.parametrize("ack", ["success", "timeout", "refused"])
def test_one_channel_no_fallback(monkeypatch, ack):
    calls = []

    async def skip(*args):
        pass

    async def exchange(port, action, **params):
        calls.append(action)
        assert port is panel.channel and not hasattr(port, "c") and not hasattr(port, "stats")
        assert panel.transport is channel and not hasattr(panel.c, "client")
        with pytest.raises(AttributeError):
            panel.transport = NS()
        if action == "read":
            return m.parse(body(0 if len(calls) == 1 else 1, 0))
        if ack == "timeout":
            raise TimeoutError
        if ack == "refused":
            raise ctl.Rejected(4)
        return True

    channel = NS(exchange=exchange)
    panel, saved = make_panel(channel)
    monkeypatch.setattr(ctl.asyncio, "sleep", skip)
    if ack == "refused":
        with pytest.raises(ValueError, match="设备返回"):
            asyncio.run(panel.perform({"operation": "power"}))
        assert calls == ["read", "power"]
    else:
        asyncio.run(panel.perform({"operation": "power"}))
        assert calls == ["read", "power", "read"]
    assert (
        saved[-1]["records"][-1]["result"]
        == {"success": "matched", "refused": "refused", "timeout": "unconfirmed"}[ack]
    )


@pytest.mark.parametrize("change", ["interrupt", "reconnect", "closed"])
def test_mqtt_recheck_at_write_lock(change):
    """原始读数仍为空闲时，等待写锁期间连接或门锁变化也必须拦住写入。"""
    frames = []
    c = _make_coordinator()
    c.client.user_id = "0" * 10
    c.hass.states = NS(async_set=lambda *args: None)
    panel = m.Control(c.hass, c, GUID, None)

    async def drain():
        pass

    def send(packet):
        frames.append(packet)
        panel.transport.pending[1].set_result(m.parse(body(0, 0)))

    class ChangingLock:
        async def __aenter__(self):
            if frames:
                if change == "interrupt":
                    panel.interrupt += 1
                elif change == "closed":
                    panel.closed = True
                else:
                    c._mqtt._writer = NS(write=send, drain=drain)

        async def __aexit__(self, *args):
            pass

    c._mqtt = NS(connected=True, _write_lock=ChangingLock(), _writer=NS(write=send, drain=drain))

    async def run():
        await panel.exchange("read")
        with pytest.raises(ValueError, match="变化"):
            await panel.exchange("power")
        assert len(frames) == 1 and panel.transport.pending is None

    asyncio.run(run())


def test_bad_combination_never_reaches_transport():
    panel, saved = make_panel(NS())
    with pytest.raises(ValueError, match="不匹配"):
        asyncio.run(
            panel.perform(
                {
                    "operation": "start",
                    "session": panel.session,
                    "confirmed": True,
                    "mode": 4,
                    "extra": 3,
                }
            )
        )
    assert not saved


def test_sessions_are_isolated():
    a, b = transport.MQTTTransport(NS()), transport.MQTTTransport(NS())
    a.serial += 1
    a.pending = (135, object())
    assert b.serial == 100 and b.pending is None
