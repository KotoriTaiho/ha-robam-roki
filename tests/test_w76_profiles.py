"""1.7.0 机型隔离测试。下列虚拟机型只在测试内存在，未登记到 HA。"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import ClassVar

import pytest
from test_w76_panel import GUID, body, ctl, g2, protocol

# 测试入口先初始化 HA 模拟包，再加载业务模块。
# isort: split
from custom_components.robam_roki.dishwasher import statistics as stats
from custom_components.robam_roki.dishwasher.profiles import resolve
from custom_components.robam_roki.dishwasher.profiles.rxwj_base import Level, RXWJBase


class Example(RXWJBase):
    MODEL = "TEST"
    LABEL = "模拟机型"
    ACTIONS = frozenset({"start"})
    PROGRAMS: ClassVar[dict[int, tuple[int, ...]]] = {42: (0, 9)}
    EXTRAS: ClassVar[dict[int, str]] = {0: "无", 9: "模拟附加"}
    NAMES: ClassVar[dict[int, str]] = {42: "模拟程序"}
    CYCLE: ClassVar[dict[str, int]] = {"42/9": 68}
    LEVELS: ClassVar[dict[str, Level]] = {
        "set_salt": Level(8, "salt_level", 2, "盐", "saltFlushingLevel")
    }
    USAGE = (("ml", 1, 50),)


@pytest.mark.parametrize(
    "dc,dt",
    [
        ("RXWJ", "W76G1"),
        ("RXWJ", "W76G2plus"),
        ("rxwj", "W76G2"),
        ("RXWJ", "TEST"),
        ("other", "W76G2"),
        (None, None),
    ],
)
def test_resolve(dc, dt):
    assert resolve({"dc": dc, "dt": dt}) is None
    assert resolve({"dc": "RXWJ", "dt": "W76G2"}) is g2


@pytest.mark.parametrize("op", [*sorted(g2.ACTIONS), *g2.LEVELS])
def test_no_write_defaults(op):
    with pytest.raises(ValueError, match="机型不支持"):
        protocol.request(RXWJBase, "0" * 10, op)


def test_independent_catalog_and_wire():
    uid = "0" * 10
    for op in ("pause", "power", "schedule", "set_rinse"):
        with pytest.raises(ValueError):
            protocol.request(Example, uid, op, 42, 9)
    with pytest.raises(ValueError):
        protocol.request(Example, uid, "start", 4, 0)
    with pytest.raises(ValueError):
        protocol.request(g2, uid, "start", 42, 9)
    with pytest.raises(ValueError):
        protocol.request(Example, uid, "set_salt", level=3)
    assert protocol.request(Example, uid, "set_salt", level=2)[1][-4:] == bytes([1, 8, 1, 2])
    example = Example.panel_attributes()
    assert example["catalog"]["order"] == [42] and example["level_limits"] == {"set_salt": 2}
    assert example["catalog"]["wash"] == [42] and not example["catalog"]["door"]
    assert stats.phase_module("TEST") is None
    assert stats.amounts({"code": 12, "length": 4, "values": [6, 4, 7]}, Example) == {"ml": 200}
    v = {"power": 2, "mode": 42, "progress": 1, "left": 12, "delay": 0, "reserved": 0, "alarm": 0}
    assert stats.stage(v, Example) == "漂洗中"
    assert stats.stage(v, g2) == "运行中"
    dry = bytearray(body())
    dry[20] += 1
    dry.extend([15, 1, 3])
    assert "detergent_level" not in protocol.parse(Example, dry)
    assert protocol.parse(g2, dry)["detergent_level"] == 3


def test_controller_with_injected_transport(monkeypatch):
    sent = []
    saved = []

    async def exchange(panel, action, *, mode, extra, delay, level):
        sent.append((action, mode, extra))
        if action == "read":
            return {
                "power": 1 if len(sent) == 1 else 2,
                "mode": 42,
                "extra": 9,
                "minutes": 68,
                "left": 68,
                "reserved": 0,
                "delay": 0,
                "scheduled": 0,
                "auto": 0,
                "door": 0,
                "fan": 0,
                "lock": 0,
                "alarm": 0,
            }
        return True

    async def save(data):
        saved.append(data)

    async def skip(delay):
        pass

    monkeypatch.setattr(ctl.asyncio, "sleep", skip)
    hass = NS(states=NS(async_set=lambda *args: None))
    c = NS(learn_active=lambda: False, async_schedule_refresh=lambda **kw: None)
    panel = ctl.Control(
        hass, c, GUID, NS(async_save=save), profile=Example, transport=NS(exchange=exchange)
    )

    async def run():
        with pytest.raises(ValueError):
            await panel.perform({"operation": "power"})
        assert not sent
        await panel.perform(
            {"operation": "start", "mode": 42, "extra": 9, "confirmed": True, "session": panel.session}
        )

    asyncio.run(run())
    assert sent == [("read", 0, 0), ("start", 42, 9), ("read", 0, 0)]
    assert protocol.request(Example, "0" * 10, "start", 42, 9) == (
        132,
        b"0000000000" + bytes([42, 0, 0, 0, 0, 0, 0, 1, 1, 1, 9]),
    )
    assert saved[-1]["records"][0]["result"] == "matched"


def test_panel_payload():
    results = []
    panel = ctl.Control(
        NS(states=NS(async_set=lambda *args: results.append(args))),
        None,
        GUID,
        None,
        profile=g2,
        transport=None,
    )
    panel.publish_state()
    name, state, attrs = results[-1]
    assert (name, state) == ("sensor.w76g2_panel", "idle")
    fixture = Path(__file__).resolve().parents[1] / "panel-config.json"
    expected = json.loads(fixture.read_text("utf8"))
    assert expected == {k: attrs[k] for k in expected}
    assert json.loads(json.dumps(attrs)) == attrs
    assert len(attrs["programs"]) == 11 and sum(map(len, attrs["programs"].values())) == 31
    assert "28" not in attrs["programs"] and "28" in attrs["catalog"]["names"]
    assert not {"records", "verified", "user_id", "guid"} & set(attrs)
