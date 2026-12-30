"""通道共用的操作约束。只依赖机型能力和归一化字段，不接触账号、网络与 HA。"""

from collections.abc import Callable
from typing import NamedTuple


class Channel(NamedTuple):
    """控制器维护事件计数。通道在真正写出控制帧前结束本次预查。"""

    guid: str
    profile: type
    generation: Callable[[], int]
    notify: Callable[[str, object, bool], bool]
    before_write: Callable[[], None]


class NotSent(ValueError):
    """在接触写入接口前被拦截。与已经写出但未收到回复严格区分。"""


class Rejected(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(f"设备返回 {code}，请核对官方 App")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def valid_level(profile, action, value):
    return type(value) is int and 0 <= value <= profile.LEVELS[action].maximum


def validate_start(profile, action, mode, extra, delay):
    """即时启动和预约共用组合表，预约为 1–1440 分钟，开门换气不允许预约。"""
    require(profile.supports(action), "该机型不支持此操作")
    require(
        action in ("start", "schedule")
        and type(mode) is int
        and type(extra) is int
        and extra in profile.PROGRAMS.get(mode, ()),
        "程序与附加功能不匹配",
    )
    if action == "schedule":
        require(
            mode != profile.DOOR_MODE and type(delay) is int and 1 <= delay <= 1440, "预约程序或时间无效"
        )
    else:
        require(delay == 0, "即时启动不能携带延迟")


def validate_status(values):
    """控制预查要有完整的保护字段。缺值、布尔值和未知状态不能按 0 处理。"""
    required = (
        "power",
        "mode",
        "left",
        "auto",
        "door",
        "lock",
        "fan",
        "alarm",
        "reserved",
        "scheduled",
        "delay",
    )
    require(
        isinstance(values, dict)
        and all(type(values.get(k)) is int and values[k] >= 0 for k in required),
        "设备状态不完整，请刷新",
    )
