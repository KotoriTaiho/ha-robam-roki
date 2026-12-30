"""本机参考时长只补缺，和实耗、预约倒计时及程序指令隔离。"""

import asyncio
from types import SimpleNamespace as NS

from test_w76_slim import T, control, st, status


def reading(minutes=88):
    return dict(status(minutes), mode=2, extra=3, minutes=minutes, progress=0)


def start(minutes=88, **changes):
    row = {
        "operation": "start",
        "result": "matched",
        "ack": "ok",
        "mode": 2,
        "extra": 3,
        "after": reading(minutes),
    }
    return {**row, **changes}


def test_upgrade_and_rollover():
    panel = control()
    panel.restore({"records": [start(), start(90, operation="start_now")], "verified": {"old": True}})
    saved = {}

    async def save(data):
        saved.update(data)

    panel.store = NS(async_save=save)

    async def run():
        await panel.remember(start(85, after=dict(reading(85), left=84)))
        for _ in range(50):
            await panel.remember({"operation": "power"})

    asyncio.run(run())
    assert len(saved["records"]) == 50 and saved["verified"] == {"old": True}
    assert saved["cycle_minutes"] == {"2/3": [85, 90]}
    fresh = control()
    assert not fresh.learned and "2/3" not in fresh.profile.CYCLE
    fresh.restore(saved)
    assert fresh.learned == panel.learned


def test_ignore_invalid_and_known():
    panel = control()
    bad = [
        start(operation="schedule"),
        start(ack="timeout"),
        start(result="mismatch"),
        start(operation="resume"),
        start(1440),
        start(0),
        start(mode=1),
        start(extra=1),
        start(mode=1, after=dict(reading(), mode=1)),
        None,
    ]
    bad.extend(
        start(after=dict(reading(), **x))
        for x in [
            {"left": 9300},
            {"left": 84},
            {"left": 0},
            {"power": 1},
            {"power": 3},
            {"delay": 1},
            {"reserved": 1},
            {"alarm": 1},
            {"minutes": "88"},
            {"extra": None},
        ]
    )
    panel.restore(
        {
            "records": bad,
            "cycle_minutes": {
                "1/3": [100, 104],
                "2/3": [99, 86],
                "2/13": [False, 1],
                "4/3": [75, 75],
                "999/0": [98, 98],
                "2/14": [33],
            },
        }
    )
    assert not panel.learned and panel.profile.CYCLE["1/3"] == 99


def test_completed_cycle_and_restart(monkeypatch):
    panel = control()
    for i, left in enumerate((88, 87, 2, 1, 0)):
        monkeypatch.setattr(st, "time", NS(time=lambda i=i: T + i * 60))
        panel.stats.ingest("status", dict(reading(), left=left) if left else status(0))
        assert not panel.stats.failed
        if left:
            assert not panel.learned
    assert panel.learned == {"2/3": [88, 88]}
    saved = panel.stats.tracker.dump()
    fresh = control()
    st.Passive(fresh, None, saved)
    assert fresh.learned == panel.learned
    row = saved["rows"][0]
    reject = control()
    for key in ("partial", "uncertain", "conflict", "fault", "stopped"):
        reject.learn_cycle(dict(row, **{key: True}))
    for values in (
        {"steps": [None]},
        {"extra": None},
        {"minutes": None},
        {"end": T},
        {"start": T - 1},
        {"steps": [dict(row["steps"][0], progress=1)]},
    ):
        reject.learn_cycle(dict(row, **values))
    assert not reject.learned
