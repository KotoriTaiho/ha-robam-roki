"""控制流程。一次请求按预查、校验、单次写入、只读复核、保存记录顺序执行。"""

import asyncio
import secrets
import time
from functools import partial

from .operations import (
    Channel,
    NotSent,
    Rejected,
    require,
    valid_level,
    validate_start,
    validate_status,
)

LIMIT = 50  # 最近控制记录上限。明细由历史服务按需返回，面板属性只放计数。
FIELDS = (
    "power",
    "mode",
    "extra",
    "minutes",
    "left",
    "auto",
    "fan",
    "door",
    "lock",
    "alarm",
    "reserved",
    "scheduled",
    "delay",
    "rinse_level",
    "salt_level",
    "detergent_level",
    "progress",
    "temperature_raw",
    "auto_vent",
)


def idle_for_level(v):
    return all(
        v.get(k) == 0
        for k in ("power", "mode", "left", "auto", "fan", "door", "lock", "alarm", "reserved", "delay")
    )


def level_matches(profile, v, action, value, before):
    field = profile.LEVELS[action].field
    return (
        idle_for_level(v)
        and v.get(field) == value
        and all(
            v.get(spec.field) == before.get(spec.field) and valid_level(profile, op, v.get(spec.field))
            for op, spec in profile.LEVELS.items()
            if spec.key is not None and spec.field != field
        )
    )


def snapshot(v):
    return {k: v[k] for k in (*FIELDS, "salt", "rinse", "liquid_flag") if k in v}


STATE = "sensor.w76g2_panel"
TITLES = {
    "pause": "暂停",
    "resume": "继续",
    "stop": "停止",
    "cancel_schedule": "结束预约",
    "start_now": "立即工作",
}


def minutes_until(target, now=None):
    # target 是前端确认的整分钟 Unix 秒数，过期后禁止自动顺延到明天。
    require(type(target) is int and target % 60 == 0, "预约时间无效，请重新选择")
    seconds = target - (time.time() if now is None else now)
    require(60 <= seconds <= 86400, "请重新选择未来 1 分钟至 24 小时内的时间")
    return int(seconds // 60)


def cloud_number(props, name):
    value = props.get(name)
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 6:
        return int(value)
    return None


def door_display(profile, props):
    """只改变机门文字提示。安全校验继续使用实际门锁和自动门读数。"""

    def get(key):
        return cloud_number(props, key)

    contact, auto = get("doorLockState"), get("automaticDoorState")
    if contact == 1:
        return "已打开"
    if auto in (1, 2, 3):
        return {1: "正在开门", 2: "自动门已打开", 3: "正在关门（推测）"}[auto]
    if contact != 0 or auto != 0:
        return "门位未知"
    # 洗后待机可保留进度 2 并间歇通风。风机本身不提供门位信息。
    if (
        get("powerState") == 2
        and profile.is_wash(get("workMode"))
        and (get("workMode"), 2) not in profile.STAGE_OVERRIDES
        and get("reservationSwitch") == get("reservationRemainingTime") == get("alarm") == 0
        and get("workProgressState") == 2
        and 0 < (get("workRemainSeconds") or 0) < 1440
    ):
        return "烘干中 · 门位未确认"
    return "已关闭"


def leftover(v):
    return (
        v["power"] == v["mode"] == v["left"] == 0
        and v["reserved"] == 1
        and 0 < v["delay"] <= v["scheduled"] <= 1440
    )


def guard(v, action):
    require(v["power"] == (0 if action == "power" else 1), "电源状态已变化，请重新查看")
    if action == "power_off":
        # 开机待选时可能带有预设程序和总时长，允许直接关机。
        require(not v["lock"] and not v["alarm"], "请检查童锁和报警")
        require(not v["reserved"] and not v["delay"], "已有预约，未关机")
        require(v["auto"] == 0, "自动门未复位")
        return
    for k, title in (
        ("door", "机门未复位"),
        ("auto", "自动门未复位"),
        ("lock", "童锁开启"),
        ("alarm", "设备报警"),
        ("reserved", "已有预约"),
        ("delay", "预约未结束"),
    ):
        if action == "power" and k in ("reserved", "delay") and leftover(v):
            continue
        require(v[k] == 0, title)
    if action == "power":
        require(v["mode"] == 0 and v["left"] == 0, "待机状态异常")
        require(v["fan"] in (0, 1), "风机状态异常")
    else:
        require(v["fan"] == 0, "风机运行中，暂不能启动程序")


def guard_booking(profile, v, data):
    mode, extra, delay, scheduled = (data.get(k) for k in ("mode", "extra", "delay", "scheduled"))
    require(all(type(x) is int for x in (mode, extra, delay, scheduled)), "预约参数不全，请刷新")
    require(
        v["power"] == 2
        and v["reserved"] == 1
        and v["mode"] == mode
        and mode != profile.DOOR_MODE
        and v.get("extra") == extra
        and extra in profile.PROGRAMS.get(mode, ()),
        "预约或程序已变化，请刷新",
    )
    # 128/0 也能停止洗涤。预约到点前最后一分钟禁止操作，避免误停。
    require(
        2 <= v["delay"] <= delay <= scheduled <= 1440
        and delay - v["delay"] <= 1
        and v["scheduled"] == scheduled,
        "预约即将到点或已变化，请核对设备",
    )
    require(not v["lock"] and not v["alarm"], "请检查童锁和报警")
    if data["operation"] == "start_now":
        require(v["auto"] == v["door"] == v["fan"] == 0, "请检查机门、自动门和风机")


def booking_changed(profile, v, action, mode, extra):
    if action == "cancel_schedule":
        return changed(profile, v, "power_off", mode) and (
            leftover(v) or v["reserved"] == v["delay"] == 0
        )
    return matches(profile, v, mode, extra) and v["left"] > 0


def guard_operation(profile, v, data):
    op = data["operation"]
    mode = data.get("mode")
    require(type(mode) is int and mode > 0 and v["mode"] == mode, "程序已变化，请刷新")
    require(v["power"] == data.get("expected") and v["power"] in (2, 3), "工作状态已变化，请刷新")
    require(v["lock"] == 0, "童锁开启，请检查设备")
    require(not v["reserved"] and not v["delay"], "预约中，请使用预约操作")
    if op == "stop":
        require(data.get("held") is True, "请长按停止")
        return
    if op == "pause":
        require(v["power"] == 2, "仅运行中可暂停")
        return
    require(op == "resume" and v["power"] == 3, "仅暂停中可继续")
    require(
        v["alarm"] == 0 and v["door"] == 0 and v["reserved"] == 0 and v["delay"] == 0,
        "请检查机门、报警与预约，暂不能继续",
    )
    require(v["auto"] == 0 or (mode == profile.DOOR_MODE and v["auto"] == 2), "自动门尚未就绪")


def guard_request(profile, v, data):
    """初次预查与写入前的后续状态共用相同条件。停止与启动各用自己的规则。"""
    action = data["operation"]
    if action in profile.LEVELS:
        require(idle_for_level(v), "请在关机、无预约、机门复位且风机停止后调档")
        require(
            v.get(profile.LEVELS[action].field) == data["expected"]
            and all(
                valid_level(profile, op, v.get(spec.field))
                for op, spec in profile.LEVELS.items()
                if spec.key is not None
            ),
            "档位已变化或读数异常，请刷新",
        )
    elif action in profile.BOOKING:
        guard_booking(profile, v, data)
    elif action in profile.OPERATIONS:
        guard_operation(profile, v, data)
    else:
        guard(v, action)


def changed(profile, v, op, mode):
    if op == "power_off":
        return v["power"] == v["mode"] == v["left"] == 0 and not v["alarm"]
    if op == "stop":
        return v["power"] == 0 and v["mode"] == 0 and v["fan"] == 0 and v["left"] == 0
    return v["mode"] == mode and v["power"] == profile.OPERATIONS[op] and not v["alarm"]


def schedule_matches(v, mode, extra, delay):
    return (
        v["power"] == 2
        and v["reserved"] == 1
        and v["scheduled"] == delay
        and v["mode"] == mode
        and v.get("extra") == extra
        and not v["alarm"]
        and v["delay"] > 0
        and v["delay"] in (delay, delay - 1)
    )


def matches(profile, v, mode, extra):
    if v.get("reserved") or v.get("delay"):
        return False
    if v.get("power") != 2 or v.get("mode") != mode or v.get("alarm") != 0:
        return False
    if mode == profile.DOOR_MODE:
        return v["fan"] == 1 and v["auto"] in (1, 2) and v.get("minutes") == profile.DOOR_MINUTES
    return v.get("extra") == extra and v.get("minutes", 0) > 0


def readback_matches(profile, row, actual):
    """比较请求与新读数，不信任前端预览或仅凭成功回执认定执行。"""
    op = row["operation"]
    mode, extra = row.get("mode"), row.get("extra")
    if op in profile.LEVELS:
        return level_matches(profile, actual, op, row["level"], row["before"])
    if op in profile.BOOKING:
        return booking_changed(profile, actual, op, mode, extra)
    if op in profile.OPERATIONS or op == "power_off":
        return changed(profile, actual, op, mode)
    if op == "power":
        return actual["power"] == 1
    if op == "schedule":
        return schedule_matches(actual, mode, extra, row["requested_delay"])
    return op == "start" and matches(profile, actual, mode, extra)


def readback_note(profile, row):
    """回执超时但回读相符仍标记 unconfirmed，绝不重发启动。"""
    op = row["operation"]
    missed = row["ack"] == "timeout"
    if op == "start":
        if row["result"] == "matched":
            return "已启动，程序与回读相符"
        reason = "未收到控制回执" if missed else "程序或附加项与回读不符"
        return reason + "，请查看机器，勿重复启动"
    if row["result"] == "mismatch":
        if op in profile.LEVELS:
            return profile.LEVELS[op].title + "设置未确认，请核对机身档位，勿连续操作"
        if op == "power":
            raise ValueError("未确认已就绪，请查看设备")
        if op == "power_off":
            return "未确认关机，请查看机器，勿连续操作"
        if op == "schedule":
            return "预约未确认，可能已立即启动。请查看机器或官方 App，勿重复操作"
        return "未确认" + TITLES[op] + "生效，请查看机身或官方 App，勿连续操作"
    if op in profile.LEVELS:
        note = f"{profile.LEVELS[op].title}当前为 {row['level']} 档"
    elif op == "schedule":
        note = f"设备已回读预约 {row['requested_delay']} 分钟，请核对 App"
    else:
        note = {
            "cancel_schedule": "预约已结束，设备已关机",
            "start_now": "预约已转为立即工作",
            "power_off": "已关机",
            "power": "已开机，可选择程序",
            "stop": "设备已停止并关机",
            "pause": "设备已暂停",
            "resume": "设备已继续运行",
        }[op]
    return note + ("，未收到回执" if missed else "")


class Control:
    def __init__(self, hass, coordinator, guid, store, *, profile, transport):
        self.profile = profile
        self._transport = transport
        self.door_display = partial(door_display, profile)
        self.menu = profile.panel_attributes()
        self.hass, self.c, self.g, self.store = hass, coordinator, guid, store
        self.lock = asyncio.Lock()
        self.closed = False
        self._archive = {}
        self.records = []
        self.learned = {}
        self.save_failed = False
        self.stats = None
        self.readings = {}
        self.init_runtime()
        self.channel = Channel(guid, profile, self._generation, self._notify, self._end_precheck)

    def restore(self, saved):
        # 旧核验数据只保留供回滚，不重新计算，也不写入状态属性。
        self._archive = {
            k: saved[k] for k in ("verified", "verified_actions", "level_evidence") if k in saved
        }
        self.records = list(saved.get("records", []))[-LIMIT:]
        # 机型默认值始终优先。仅恢复本机仍支持的缺项，旧版从控制记录补齐。
        self.learned = {}
        saved_times = saved.get("cycle_minutes")
        if isinstance(saved_times, dict):
            for mode, extras in self.profile.PROGRAMS.items():
                for extra in extras:
                    pair = saved_times.get(f"{mode}/{extra}")
                    if isinstance(pair, list) and len(pair) == 2:
                        self._learn(mode, extra, *pair)
        for row in self.records:
            self._learn_start(row)

    def _learn(self, mode, extra, low, high):
        """仅缓存设备设定分钟的范围。既不修改机型配置，也不参与控制判断。"""
        if not all(type(x) is int for x in (mode, extra, low, high)) or not 0 < low <= high < 1440:
            return
        key = f"{mode}/{extra}"
        if key in self.profile.CYCLE or extra not in self.profile.PROGRAMS.get(mode, ()):
            return
        a, b = self.learned.get(key, (low, high))
        self.learned[key] = [min(a, low), max(b, high)]

    def _learn_start(self, row):
        if not isinstance(row, dict) or row.get("operation") not in ("start", "start_now"):
            return
        v = row.get("after")
        if row.get("result") != "matched" or row.get("ack") != "ok" or not isinstance(v, dict):
            return
        mode, extra = row.get("mode"), row.get("extra")
        if (
            type(v.get("extra")) is int
            and type(v.get("mode")) is int
            and v["mode"] == mode
            and v["extra"] == extra
        ):
            self._learn_reading(mode, extra, v.get("minutes"), v)

    def learn_cycle(self, row):
        """App 或机身启动时，完整周期的首帧也可提供证据，随原统计历史留存。"""
        if not isinstance(row, dict) or any(
            row.get(k) for k in ("partial", "uncertain", "conflict", "fault", "stopped")
        ):
            return
        start, end, steps = row.get("start"), row.get("end"), row.get("steps")
        if (
            type(start) is not int
            or type(end) is not int
            or end <= start
            or not isinstance(steps, list)
            or not steps
        ):
            return
        first = steps[0]
        if (
            isinstance(first, dict)
            and first.get("time") == start
            and first.get("mode") == row.get("mode")
            and first.get("progress") == 0
        ):
            self._learn_reading(row.get("mode"), row.get("extra"), row.get("minutes"), first)

    def _learn_reading(self, mode, extra, minutes, v):
        # 预约等待和待选时 left 可能为秒。只接受刚开始运行且设定与剩余相符的读数。
        left = v.get("left")
        if (
            v.get("power") == 2
            and v.get("alarm") == v.get("delay") == v.get("reserved") == 0
            and type(minutes) is int
            and type(left) is int
            and 0 < left <= minutes <= left + 1
        ):
            self._learn(mode, extra, minutes, minutes)

    def history(self, scope="all"):
        result = {}
        if scope in ("records", "all"):
            result.update(records=list(reversed(self.records)), save_failed=self.save_failed)
        if scope in ("usage", "all") and self.stats:
            result["usage"] = self.stats.usage()
        return result

    async def remember(self, row):
        self.records = (self.records + [row])[-LIMIT:]
        self._learn_start(row)
        try:
            await self.store.async_save(
                {**self._archive, "records": self.records, "cycle_minutes": dict(self.learned)}
            )
            self.save_failed = False
        except Exception:  # noqa: BLE001 - 记录保存失败时不得重发机器控制
            self.save_failed = True
            self.note += "（未能保存记录，请勿重发）"

    def init_runtime(self):
        """冷却使用单调时钟，控制记录使用 Unix 秒。interrupt 标记预查期间的设备变化。"""
        self.block_until = 0
        self.start_pending_until = 0
        self.interrupt = 0
        self._end_precheck()
        self.power_target = None
        self._power_task = None
        self._last_edge = (None, 0)
        self.last = None
        self.seen = 0
        self.note = ""
        self.session = secrets.token_hex(8)

    def publish_state(self):
        if self.closed:
            return
        attrs = dict(
            friendly_name=self.profile.MODEL + " 控制面板",
            icon="mdi:dishwasher",
            session=self.session,
            version="1.14.2",
            readings=self.readings,
            cycle_minutes=dict(self.learned),
            **self.menu,
            history_count=len(self.records),
            save_failed=self.save_failed,
            note=self.note,
            report=self.last,
            seen=self.seen,
        )
        if self.stats:
            attrs["wash"] = self.stats.live()
        busy = self.lock.locked() or self.power_target is not None
        self.hass.states.async_set(STATE, "busy" if busy else "idle", attrs)

    @property
    def transport(self):
        """初始化时绑定一个实例。预查、单次写入和只读复核共用该通道。"""
        return self._transport

    def receive(self, topic, payload):
        return not self.closed and self.transport.receive(self.channel, topic, payload)

    def _generation(self):
        require(not self.closed and not self.c.learn_active(), "通道状态已变化，已关闭或正在学习")
        return self.interrupt

    def _end_precheck(self):
        self._watch = self._latest = None

    def _notify(self, kind, value, pending=False):
        """处理归一化事件。返回 False 的旧状态不能用于完成正在等待的查询。"""
        if self.closed:
            return False
        if kind == "status":
            target = self.power_target
            if target is not None and value["power"] in (0, 1) and value["power"] != target:
                return False
            if self._watch is not None and (pending or self._latest is not None):
                # 首帧由 _perform 校验。后续冲突立即使本次预查失效，恢复原值也不能复用。
                if self._latest is not None:
                    try:
                        validate_status(value)  # 首帧已由 exchange → apply_report 检查完整性。
                        guard_request(self.profile, value, self._watch)
                    except ValueError:
                        self.interrupt += 1
                        self.session = secrets.token_hex(8)
                self._latest = (value, int(time.time()))
            # 新推送不能被前端仍在优先显示的旧回读遮住。阶段和读数只发布一次。
            replace = target is not None or (self.last is not None and self.last != value)
            if self.stats:
                self.stats.ingest("mqtt", value, publish=not pending and not replace)
            if replace and not pending:
                self.cancel_power_sync()
                self.apply_report(value)
        else:
            self.interrupt += 1
            if kind == "power":
                self.on_power_event(value)
            elif kind == "usage" and self.stats:
                self.stats.ingest("event", value)
        return True

    def cancel_power_sync(self):
        if self._power_task is not None:
            self._power_task.cancel()
            self._power_task = self.power_target = None

    def on_power_event(self, power):
        """面板自己的控制已有预查和回读。空闲时合并重复广播，反向切换以最新一次为准。"""
        if self.closed or self.c.learn_active() or not self.profile.supports("read"):
            return
        if self.lock.locked() and self._power_task is None:
            return
        prev, when = self._last_edge
        now = time.monotonic()
        if power == self.power_target or (prev == power and now - when < 2):
            return
        self.cancel_power_sync()
        self._last_edge = (power, now)
        self.power_target = power
        self.session = secrets.token_hex(8)
        self.last, self.seen, self.note = None, 0, ""
        self._power_task = self.hass.async_create_task(self._sync_power())
        self.publish_state()

    async def _sync_power(self):
        reading = False
        try:
            await asyncio.sleep(self.profile.TIMING.power_settle)
            if self.closed or self.c.learn_active() or self.lock.locked():
                return
            async with self.lock, asyncio.timeout(self.profile.TIMING.power_timeout):
                reading = True  # 电源事件已经发布 busy，取得锁时无需重复发布。
                await self.exchange("read")
        except (OSError, TimeoutError, ValueError):
            # 不补发，继续使用协调器的常规状态。
            pass
        finally:
            current = self._power_task is asyncio.current_task()
            if current:
                self._power_task = self.power_target = None
            # 推送若在等待写锁时抢先到达，仍需在释放控制锁后恢复 idle。
            if current or (reading and self.power_target is None):
                self.publish_state()

    def apply_report(self, v):
        validate_status(v)
        self.last = v
        self.seen = int(time.time())
        self.publish_state()

    async def exchange(self, action, mode=0, extra=0, delay=0, *, level=None):
        """只传操作语义。查询返回归一化状态，写入必须明确确认接受，另由回读核对结果。"""
        require(not self.closed, "控制已关闭")
        require(self.profile.supports(action), "不支持该操作")
        v = await self.transport.exchange(
            self.channel,
            action,
            mode=mode,
            extra=extra,
            delay=delay,
            level=level,
        )
        if action != "read":
            require(v is True, "未收到明确回执，请核对设备")
            return
        self.apply_report(v)
        return v

    async def _readback(self, row):
        """回执与实际状态分开保存。只有调档、预约管理、运行控制和关机可延迟补读一次。"""
        op = row["operation"]
        timing = self.profile.TIMING
        waits = (
            (timing.settle,) if op in ("power", "start", "schedule") else (timing.settle, timing.retry)
        )
        for delay in waits:
            await asyncio.sleep(delay)
            actual = await self.exchange("read")
            row["after"] = snapshot(actual)
            if readback_matches(self.profile, row, actual):
                row["result"] = "matched" if row["ack"] == "ok" else "unconfirmed"
                break
        else:
            row["result"] = "mismatch"
        self.note = readback_note(self.profile, row)

    async def perform(self, data):
        try:
            await self._perform(data)
        finally:
            self.publish_state()

    async def _perform(self, data):
        action = data.get("operation")
        profile = self.profile
        require(profile.supports(action), "不支持该操作")
        booking = action in profile.BOOKING
        setting = action in profile.LEVELS
        require(setting or "level" not in data, "请使用档位设置")
        if setting:
            require(
                set(data) == {"operation", "level", "expected", "confirmed", "session"}
                and data.get("confirmed") is True,
                "请重新确认档位",
            )
            level, expected = data.get("level"), data.get("expected")
            require(
                valid_level(profile, action, level)
                and valid_level(profile, action, expected)
                and level != expected,
                "档位未改变或超出范围",
            )
        staged = action in ("start", "schedule")
        target = data.get("target")
        require(action == "schedule" or "target" not in data, "请使用预约入口")
        mode, extra = data.get("mode"), data.get("extra")
        if booking:
            require(data.get("confirmed") is True, "请确认预约操作")
        if action in profile.OPERATIONS or action == "power_off" or booking or setting:
            require(data.get("session") == self.session, "操作已过期，请刷新")
        if action == "power_off":
            require(time.monotonic() >= self.start_pending_until, "刚发送启动请求，请先核对状态")
        if staged:
            require(
                data.get("confirmed") is True and data.get("session") == self.session,
                "请在面板重新确认程序",
            )
            validate_start(
                profile,
                action,
                mode,
                extra,
                minutes_until(target) if action == "schedule" else 0,
            )
        require(not self.lock.locked(), "设备正在处理，请稍候")
        require(not self.closed and not self.c.learn_active(), "请先结束学习或等待连接恢复")
        if action == "power" or staged or setting:
            require(time.monotonic() >= self.block_until, "上一条命令尚未稳定，请先核对状态")
        row = None
        self.cancel_power_sync()  # 合并等待中的自动同步，接下来的手动操作会自行查询。
        async with self.lock:
            try:
                self.note = ""
                self.publish_state()
                if action != "read":
                    row = {
                        "time": int(time.time()),
                        "operation": action,
                        "ack": "none",
                        "phase": "precheck",
                        "result": "unknown",
                    }
                    if action in profile.OPERATIONS or staged or booking:
                        row["mode"] = mode if type(mode) is int else None
                    if staged or booking:
                        row["extra"] = extra if type(extra) is int else None
                    if booking:
                        for k in ("scheduled", "delay"):
                            if type(data.get(k)) is int:
                                row[k] = data[k]
                    if action == "schedule":
                        row["target"] = target
                    if setting:
                        row.update(level=level, expected=expected)
                change = self.interrupt
                self._watch = data if row else None
                v = await self.exchange("read")
                if action == "read":
                    return
                row.update(before=snapshot(v), phase="guard")
                guard_request(profile, v, data)
                require(self.interrupt == change, "机门或设备状态已变化")
                if action == "schedule":
                    delay = minutes_until(target)
                    row["requested_delay"] = delay
                # 写之前轮换会话，旧页面即使重复提交也不能复用确认。
                self.session = secrets.token_hex(8)
                previous_limits = self.block_until, self.start_pending_until
                self.block_until = time.monotonic() + (30 if staged or action == "start_now" else 5)
                if staged or action == "start_now":
                    self.start_pending_until = self.block_until
                row["phase"] = "command"
                if action == "stop" and self.stats:
                    stop_token = self.stats.begin_stop()
                try:
                    if setting:
                        await self.exchange(action, level=level)
                    elif action == "schedule":
                        await self.exchange(action, mode, extra, delay)
                    else:
                        await self.exchange(action, mode, extra)
                    row["ack"] = "ok"
                except TimeoutError:
                    row["ack"] = "timeout"
                except (NotSent, Rejected) as err:
                    if action == "stop" and self.stats:
                        self.stats.reject_stop(stop_token)
                    if isinstance(err, NotSent):
                        self.block_until, self.start_pending_until = previous_limits
                        row["result"] = "blocked"
                        raise
                    row.update(ack="refused", result="refused", code=err.code)
                    raise
                row["phase"] = "readback"
                await self._readback(row)
                row["phase"] = "done"
                self.c.async_schedule_refresh(delay=3)
            except (TimeoutError, OSError, ValueError) as err:
                self.note = (
                    str(err) if isinstance(err, ValueError) else "连接异常或超时，请核对机器，勿重复操作"
                )
                if row and row["result"] == "unknown":
                    row["result"] = (
                        "blocked"
                        if row["phase"] == "guard"
                        else ("timeout" if isinstance(err, TimeoutError) else "error")
                    )
                raise ValueError(self.note) from err
            finally:
                latest = self._latest
                self._end_precheck()
                if latest is not None and row and row["result"] == "blocked":
                    # 记录里的 before 保留初次预查，面板显示触发拦截后的最新状态。
                    self.last, self.seen = latest
                if row:
                    row["elapsed"] = round(time.time() - row["time"])
                    await self.remember(row)
