"""洗涤周期、阶段和用量统计。只接收归一化状态和完成事件，不主动查询机器。"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from importlib import import_module

from .profiles import MODELS

_LOGGER = logging.getLogger(__name__)
ZONE = timezone(timedelta(hours=8))
MAX_RUNS = 180  # 仅保留近期明细，超出后合并历史总量。
WINDOW = 150  # 秒。完成事件与末次有效运行状态允许的最大时间差。
PHASE_MODULES = {p.MODEL: p.PHASE_MODULE for p in MODELS.values() if p.PHASE_MODULE}
KEYS = {
    "power": "powerState",
    "mode": "workMode",
    "left": "workRemainSeconds",
    "progress": "workProgressState",
    "fan": "fanSwitch",
    "alarm": "alarm",
    "reserved": "reservationSwitch",
    "delay": "reservationRemainingTime",
    "temperature_raw": "currentWaterTemp",
    "door": "doorLockState",
    "auto": "automaticDoorState",
}


def phase_module(model):
    """启动时只加载已登记的本地模块。缺失或损坏时保留基础阶段。"""
    path = PHASE_MODULES.get(model)
    if path:
        try:
            return import_module(path, __package__).estimate
        except Exception:
            _LOGGER.debug("Optional phase module unavailable for %s", model, exc_info=True)
    return None


def number(v):
    if type(v) is int and 0 <= v <= 65535:
        return v
    if isinstance(v, str) and v.isascii() and v.isdecimal() and len(v) <= 5:
        return number(int(v))
    return None


def celsius(v):
    # G2 回读如 466 表示 46.6 ℃，0 与超出范围的值不显示。
    raw = number(v)
    return raw / 10 if raw is not None and 0 < raw < 1000 else None


def cloud(props):
    v = {key: number(props.get(name)) for key, name in KEYS.items()}
    extra = props.get("additionalFunction")
    v["extra"] = number(extra[0] if isinstance(extra, list) and len(extra) == 1 else extra)
    v["minutes"] = number(props.get("setWorkTime"))
    return v


def terminal(v, profile):
    p, m, n = v["power"], v["mode"], v["left"]
    return (
        (p == 4 and n == 0) or (p == 0 and m == 0 and n == 0) or (p == 2 and m in profile.STORAGE_MODES)
    )


def stage(v, profile):
    """先处理电源、报警和预约，再解释进度 0/1/2。没有匹配规则时仅显示运行中。"""
    p, m, progress, left = (v.get(k) for k in ("power", "mode", "progress", "left"))
    if p is None:
        return "未知"
    if v.get("alarm"):
        return "报警"
    if p == 0:
        # 关机后进度可能停留在 2。只解释无预约、门已复位的待机风机，不推断门位。
        if (
            v.get("fan") == 1
            and m == left == 0
            and all(v.get(k) == 0 for k in ("door", "auto", "reserved", "delay", "alarm"))
        ):
            return "待机 · " + profile.IDLE_FAN
        return "待机 · 风机上报开启" if v.get("fan") == 1 else "待机"
    if v.get("reserved") or v.get("delay"):
        return "预约中"
    if p != 2:
        return {1: "待选择", 3: "已暂停", 4: "已完成"}.get(p, "未知")
    if m in profile.SPECIAL:
        return profile.SPECIAL[m]
    if (
        not profile.is_wash(m)
        or not left
        or left >= 1440
        or any(v.get(k) != 0 for k in ("reserved", "delay", "alarm"))
    ):
        return "运行中"
    if progress not in (0, 1, 2):
        return "运行中"
    if (m, progress) in profile.STAGE_OVERRIDES:
        return profile.STAGE_OVERRIDES[m, progress]
    return ("洗涤中", "漂洗中", "烘干中")[progress]


def month(t):
    return datetime.fromtimestamp(t, ZONE).strftime("%Y-%m")


def amounts(event, profile):
    """按机型倍率转为整数 mL 和 Wh。缺失值、全 FF 和无效占位值不计入。"""
    if not event or event.get("code") != 12 or event.get("length", 0) < 4:
        return {}
    data = event.get("values", [])
    if len(data) != 3 or data == [255, 255, 255]:
        return {}
    return {
        k: data[i] * scale
        for k, i, scale in profile.USAGE
        if type(data[i]) is int and 0 < data[i] <= 255
    }


def measured(row, profile):
    if row.get("conflict") or row.get("uncertain") or not profile.is_wash(row.get("mode")):
        return {}
    return amounts(row.get("event"), profile)


def snapshot(v):
    return {k: number(v.get(k)) for k in KEYS}


class Tracker:
    """每轮最多保存 24 个阶段变化快照，原始报文不入库。"""

    def __init__(self, saved=None, estimate=None, *, profile):
        self.profile = profile
        self.estimate = estimate
        self.hint = None
        data = saved if isinstance(saved, dict) and saved.get("schema") == 1 else {}
        self.active = data.get("active")
        self.rows = data.get("rows", [])[-MAX_RUNS:]
        # 保留旧存储字段。last_g1 / g1_archive 是历史键名，不代表接入了 G1。
        self.events = [e for e in data.get("events", []) if e.get("code") == 12][-24:]
        self.previous = data.get("previous", {})
        self.last = data.get("last", 0)
        self.archived = data.get("g1_archive", {})
        self.latest = data.get("last_g1", {})
        if not self.latest:
            for event in self.events:
                self.remember(event)
        self.label = "未知"
        self.dirty = False
        self.persisted = 0

    def dump(self):
        return {
            "schema": 1,
            "active": self.active,
            "rows": self.rows,
            "events": self.events,
            "previous": self.previous,
            "last": self.last,
            "last_g1": self.latest,
            "g1_archive": self.archived,
        }

    def remember(self, event):
        # Direct event reception is independent of whether HA observed the whole wash.
        for k, n in amounts(event, self.profile).items():
            if event["at"] >= self.latest.get(k, {}).get("at", 0):
                self.latest[k] = {"value": n, "at": event["at"]}

    def mark_stop(self):
        if self.active:
            self.active["stopped"] = True
            self.dirty = True

    def event(self, body, now):
        # 只取完成事件的前三个数据字节，同值十秒内去重。
        if len(body) < 4 or body[0] != 12:
            return
        ev = {"code": 12, "length": len(body), "values": list(body[1:4]), "at": now}
        values = amounts(ev, self.profile)
        if not values:
            return
        if (
            self.events
            and 0 <= now - self.events[-1]["at"] <= 10
            and amounts(self.events[-1], self.profile) == values
        ):
            return
        self.events = (self.events + [ev])[-24:]
        self.dirty = True
        self.remember(ev)
        if self.active and self.active["left"] <= 2 and 0 <= now - self.last <= WINDOW:
            row = self.active
        elif not self.active and self.rows and 0 <= now - self.rows[-1]["end"] <= WINDOW:
            row = self.rows[-1]
        else:
            return
        self._attach(row, ev)

    def _attach(self, row, ev):
        prior = amounts(row.get("event"), self.profile)
        if not prior:
            row["event"] = ev
        elif prior != amounts(ev, self.profile):
            row["conflict"] = True

    def _finish(self, t, v):
        a, self.active = self.active, None
        self.dirty = True
        if not a:
            return
        if a.get("stopped"):
            # The in-flight stop token may still need this end if explicitly
            # refused. This detached object is never persisted as a finished row.
            a["pending_end"] = (t, v)
            return
        self._complete(a, t, v)

    def _complete(self, a, t, v):
        a.pop("inference", None)
        if a.get("fault") or v.get("alarm") != 0:
            return
        if not (0 <= t - a["seen"] <= WINDOW and a["left"] <= 2 and a["ticks"] >= 2):
            return
        if a.get("event") and abs(t - a["event"]["at"]) > WINDOW:
            a.pop("event")
        a.update(end=t, terminal=v)
        a["uncertain"] = a["left"] > 1 and v["power"] != 4
        if self.rows and self.rows[-1]["end"] >= a["start"]:
            return
        self.rows.append(a)
        if len(self.rows) > MAX_RUNS:
            old = self.rows.pop(0)
            self._add(self.archived, old)

    def observe(self, data, now):
        """now 为 Unix 秒，left 为剩余分钟。提示单独存储，禁止参与完成或用量判断。"""
        v = snapshot(data)
        p, m, n, step = (v[k] for k in ("power", "mode", "left", "progress"))
        if p is None or m is None or now < self.last:
            return
        a = self.active
        if a and now - a["seen"] > WINDOW:
            self.active = a = None
            self.dirty = True
        if a and v["alarm"] and not a.get("fault"):
            a["fault"] = True
            self.dirty = True
        if a and terminal(v, self.profile):
            self._finish(now, v)
            a = None
        if a and (p == 1 or v["reserved"] or v["delay"] or (p in (2, 3) and m != a["mode"])):
            self.active = a = None
            self.dirty = True
        run = (
            self.profile.is_wash(m)
            and p == 2
            and v["alarm"] == v["delay"] == v["reserved"] == 0
            and n
            and n < 1440
        )
        if run:
            if not a or n > a["left"] + 5:
                self.active = a = {
                    "start": now,
                    "mode": m,
                    "seen": now,
                    "left": n,
                    "ticks": 0,
                    "steps": [],
                    "partial": step != 0,
                }
                self.dirty = True
            for key in ("extra", "minutes"):
                if key not in a and (value := number(data.get(key))) is not None:
                    a[key] = value
                    self.dirty = True
            if n < a["left"]:
                a["ticks"] = min(20, a["ticks"] + 1)
                if n == 1:
                    self.dirty = True
            a.update(seen=now, left=n)
        elif a and p == 3:
            a["seen"] = now
        self.label = stage(v, self.profile)
        self.hint = None
        if run and self.estimate and not a.get("fault") and not a.get("stopped"):
            try:
                hint = self.estimate(v.copy(), a.setdefault("inference", {}), now)
                if hint is not None and not isinstance(hint, str):
                    raise TypeError("phase hint must be text")
                self.hint = hint
            except Exception:
                self.estimate = None
                a.pop("inference", None)
                _LOGGER.warning("Optional phase hints disabled", exc_info=True)
        elif a:
            a.pop("inference", None)
        if a and (run or p == 3):
            steps = a["steps"]
            if (
                not steps
                or steps[-1]["phase"] != self.label
                or steps[-1].get("hint") != self.hint
                or any(steps[-1].get(k) != v[k] for k in ("progress", "fan", "door", "auto"))
            ):
                steps.append({"time": now, "phase": self.label, **v})
                if self.hint:
                    steps[-1]["hint"] = self.hint
                del steps[:-24]
                self.dirty = True
            if now - self.persisted >= 90:
                self.dirty = True
        self.previous, self.last = v, now

    def _add(self, totals, row):
        for k, n in measured(row, self.profile).items():
            totals[k] = totals.get(k, 0) + n
            totals[k + "_count"] = totals.get(k + "_count", 0) + 1

    def usage(self, now):
        totals = dict(self.archived)
        monthly = {}
        key = month(now)
        for row in self.rows:
            self._add(totals, row)
            if month(row["end"]) == key:
                self._add(monthly, row)
        return {
            "total": totals,
            "month": key,
            "monthly": monthly,
            "last": self.latest,
            "recent": [{**r, **measured(r, self.profile)} for r in reversed(self.rows[-20:])],
            "active": self.active,
        }
