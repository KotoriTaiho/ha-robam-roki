"""HA 统计适配。复用协调器轮询和 MQTT 通知，负责去重、节流及延迟存盘。"""

import logging
import time

from .dishwasher.statistics import KEYS, WINDOW, Tracker, cloud, number, terminal

_LOGGER = logging.getLogger(__name__)
MQTT_GRACE = 25  # 秒。云端状态曾落后 18 秒，新鲜的 MQTT 状态优先。

# 只传面板实际使用的数值，避免暴露完整云端属性或依赖用户的实体名。
PANEL_FIELDS = {
    **KEYS, "lock": "childLockState", "rinse": "lackRinseState", "salt": "lackSaltState",
    "liquid_flag": "dishwashingLiquidState", "scheduled": "reservationSettingTime",
    "auto_vent": "automaticVentilationSwitch", "extra": "additionalFunction",
}


class Passive:
    """缓存引用去重，停止操作被明确拒绝时恢复对应的统计周期。"""

    def __init__(self, panel, store, saved, estimate=None):
        self.panel, self.store = panel, store
        self.tracker = Tracker(saved, estimate, profile=panel.profile)
        for row in self.tracker.rows:
            panel.learn_cycle(row)
        self.listeners = set()
        self.failed = False
        self._last_props = None
        self._fields = PANEL_FIELDS | {s.field: s.cloud for s in panel.profile.LEVELS.values()}
        self._cloud_readings = {}
        self._mqtt_until = 0.0

    def prefer_live(self, props):
        # 跳过的旧云端属性即使过了优先期也不能覆盖更新的设备回报。
        return bool(
            self._mqtt_until and (props is self._last_props or time.monotonic() < self._mqtt_until)
        )

    def begin_stop(self):
        active = self.tracker.active
        if active and not active.get("stopped"):
            self.ingest("stop", None)
            return active
        return None

    def reject_stop(self, token):
        # Only a definite refusal cancels the tentative stop on this exact run.
        if token is not None:
            self.ingest("refusal", token)

    def ingest(self, kind, data, *, publish=True):
        if self.panel.closed:
            return
        try:
            now = int(time.time())
            tracker = self.tracker
            before = self.live() if publish else None
            readings = self.panel.readings
            previous_row = tracker.rows[-1] if tracker.rows else None
            last = dict(tracker.latest)
            if kind == "event":
                tracker.event(data, now)
            elif kind == "stop":
                tracker.mark_stop()
            elif kind == "refusal":
                end = data.pop("pending_end", None)
                if tracker.active is data or end:
                    data.pop("stopped", None)
                    tracker.dirty = True
                if end:
                    for ev in tracker.events:
                        if 0 <= ev["at"] - end[0] <= WINDOW:
                            tracker._attach(data, ev)
                    tracker._complete(data, *end)
            elif kind in ("status", "mqtt"):
                tracker.observe(data, now)
                if kind == "mqtt":
                    complete = data["power"] in (0, 1, 3, 4) or (
                        data["power"] == 2 and data.get("progress") in (0, 1, 2)
                    )
                    self._mqtt_until = time.monotonic() + MQTT_GRACE if complete else 0.0
                    # 缺失项沿用最近采纳的云端值。明确无效的扩展字段保留为未知。
                    self.panel.readings = {
                        key: number(data[field]) if field in data else self._cloud_readings.get(key)
                        for field, key in self._fields.items()
                    }
            if tracker.rows and tracker.rows[-1] is not previous_row:
                self.panel.learn_cycle(tracker.rows[-1])
            if tracker.dirty:
                if self.store is not None:
                    self.store.async_delay_save(tracker.dump, 2)
                tracker.dirty = False
                tracker.persisted = now
            if publish and (readings != self.panel.readings or self.live() != before):
                self.panel.publish_state()
            if last != tracker.latest:
                for refresh in tuple(self.listeners):
                    refresh()
        except Exception:  # noqa: BLE001 - 隔离统计与控制，避免 MQTT 回调中断
            if not self.failed:
                _LOGGER.warning("W76G2 passive statistics unavailable")
            self.failed = True

    def update(self, *, publish=True):
        c = self.panel.c
        props = (c.data or {}).get(self.panel.g)
        if not props or not getattr(c, "last_update_success", True):
            if self.panel.readings:
                self._cloud_readings = self.panel.readings = {}
                if publish:
                    self.panel.publish_state()
            return
        if props is self._last_props:
            return
        # 即使云端数据暂时被跳过，也不可因其他设备刷新而重放这个旧对象。
        self._last_props = props
        v = cloud(props)
        if self._mqtt_until and time.monotonic() < self._mqtt_until:
            run = self.tracker.active
            ending = (
                run and run["left"] <= 2 and run["ticks"] >= 2
                and terminal(v, self.tracker.profile)
            )
            if not v["alarm"] and not ending:
                return
        self._mqtt_until = 0.0
        readings = {k: number(props.get(k)) for k in self._fields.values()}
        readings["additionalFunction"] = v["extra"]
        changed = readings != self.panel.readings
        self._cloud_readings = self.panel.readings = readings
        self.ingest("status", v, publish=publish and not changed)
        if changed and publish:
            self.panel.publish_state()

    async def flush(self):
        if self.store is not None:
            try:
                await self.store.async_save(self.tracker.dump())
            except Exception:  # noqa: BLE001 - 卸载时不阻断其他设备
                _LOGGER.warning("W76G2 statistics could not be flushed")

    def live(self):
        t = self.tracker
        return {
            "phase": t.label,
            "hint": t.hint,
            "mode": t.previous.get("mode"),
            "progress": t.previous.get("progress"),
            "power": t.previous.get("power"),
        }

    def usage(self):
        return {**self.tracker.usage(int(time.time())), "failed": self.failed}
