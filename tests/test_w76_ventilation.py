"""12 月 29 日强力洗＋下层洗结束后的风机和门锁变化。"""

import pytest
from test_w76_panel import g2, m
from test_w76_profiles import Example
from test_w76_slim import Tracker, stats, status

IDLE = "待机 · 洗后通风（推测）"


def idle(**changes):
    return {**status(0), "fan": 1, "progress": 2, **changes}


def door_text(v):
    return m.door_display({name: v.get(key) for key, name in stats.KEYS.items()})


@pytest.mark.parametrize("progress", [None, 0, 1, 2, 255])
def test_standby_does_not_depend_on_last_progress(progress):
    v = idle(progress=progress)
    assert stats.stage(v, g2) == IDLE and door_text(v) == "已关闭"
    assert stats.stage(v, Example) == "待机 · 风机上报开启"
    m.guard(v, "power")
    with pytest.raises(ValueError, match="风机"):
        m.guard({**v, "power": 1}, "start")


@pytest.mark.parametrize(
    "patch,door",
    [
        ({"door": 1}, "已打开"),
        ({"auto": 1}, "正在开门"),
        ({"auto": 2}, "自动门已打开"),
        ({"auto": 3}, "正在关门（推测）"),
        ({"door": None}, "门位未知"),
        ({"auto": None}, "门位未知"),
        ({"alarm": 1}, "已关闭"),
        ({"reserved": 1}, "已关闭"),
        ({"delay": 3}, "已关闭"),
        ({"mode": 1}, "已关闭"),
        ({"left": 1}, "已关闭"),
        ({"fan": 0}, "已关闭"),
    ],
)
def test_no_unwarranted_inference(patch, door):
    v = idle(**patch)
    assert door_text(v) == door
    assert "洗后通风" not in stats.stage(v, g2)


def test_finish_then_two_ventilation_intervals():
    t = Tracker(estimate=stats.phase_module("W76G2"))
    start = 1798545301
    for i in range(31):
        t.observe(
            {**idle(), "power": 2, "mode": 1, "left": 31 - i, "fan": int(11 <= i < 30)}, start + 60 * i
        )
        assert t.label == "烘干中"
        assert bool(t.hint and "开门烘干" in t.hint) == (11 <= i < 30)
    t.event(bytes([12, 180, 0, 131]), start + 1837)
    t.observe(idle(power=4, mode=1, fan=0), start + 1838)
    assert t.label == "已完成" and not t.hint and len(t.rows) == 1
    for offset, fan, door, label in [
        (30, 0, 0, "待机"),
        (1830, 1, 0, IDLE),
        (4326, 0, 1, "待机"),
        (4476, 0, 0, "待机"),
        (4656, 1, 0, IDLE),
    ]:
        v = idle(fan=fan, door=door)
        t.observe(v, start + 1838 + offset)
        assert t.label == label and t.hint is None
        assert door_text(v) == ("已打开" if door else "已关闭")
        assert t.active is None and len(t.rows) == 1
    assert t.usage(t.last)["total"] == {"ml": 18000, "ml_count": 1, "wh": 1310, "wh_count": 1}


def test_lower_reference_only():
    menu = g2.panel_attributes()["catalog"]
    assert menu["cycle"]["1/3"] == 99 and menu["cycle"]["1/0"] == 150
    assert menu["cycle"]["3/3"] == 135 and "2/3" not in menu["cycle"]
    assert menu["extras"]["3"] == "下层洗"
