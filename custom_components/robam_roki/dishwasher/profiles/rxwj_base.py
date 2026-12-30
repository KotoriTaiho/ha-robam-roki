"""RXWJ 系列协议约定。仅描述可复用的字段，具体机型显式开放操作。"""

from typing import ClassVar, NamedTuple


class Level(NamedTuple):
    """136 写入键、135 归一化字段、机身上限（含）、名称和云端属性。最低为 0 档。"""

    key: int | None  # None 表示档位只读，不能由状态字段推测写入键。
    field: str
    maximum: int
    title: str
    cloud: str


class Timing(NamedTuple):
    """秒。设备响应差异由子类用 TIMING._replace(...) 覆盖，控制冷却规则保持独立。"""

    precheck: float = 3  # 从收到预查到实际写入的最长间隔，也限制排队时间
    drain: float = 3
    reply: float = 9
    settle: float = 2.2
    retry: float = 3  # 仅用于补读
    power_settle: float = 0.3
    power_timeout: float = 3


class RXWJBase:
    TIMING = Timing()
    CODEC = "rxwj"  # 由本机登记的机型类指定，不使用设备上报或服务输入作路径。
    # 未配置的机型没有控制能力。只读阶段也必须由集成显式接入。
    HEARTBEAT = False  # 是否识别 141/21 在线心跳。

    @staticmethod
    def power_event(body: bytes) -> int | None:
        """未核实机身电源事件的机型沿用原有刷新方式。"""
        return None

    MODEL = ""
    LABEL = ""
    ACTIONS = frozenset()
    PROGRAMS: ClassVar[dict[int, tuple[int, ...]]] = {}
    NAMES: ClassVar[dict[int, str]] = {}
    EXTRAS: ClassVar[dict[int, str]] = {0: "无"}
    CYCLE: ClassVar[dict[str, int]] = {}
    LEVELS: ClassVar[dict[str, Level]] = {}
    DOOR_MODE = None
    CLEAN_MODE = None
    SPECIAL: ClassVar[dict[int, str]] = {}
    STORAGE_MODES = ()
    STAGE_OVERRIDES: ClassVar[dict[tuple[int, int], str]] = {}
    IDLE_FAN = "风机上报开启"  # 只有明确观测过洗后通风的机型才另作解释。
    # 128 使用目标电源状态。预约操作还需要机型确认过的附加参数。
    OPERATIONS: ClassVar[dict[str, int]] = {"pause": 3, "resume": 2, "stop": 0}
    BOOKING: ClassVar[dict[str, int]] = {"cancel_schedule": 0, "start_now": 2}
    BOOKING_SUFFIX = b""
    EXTENDED_START: ClassVar[dict[int, bytes]] = {}
    DOOR_MINUTES = None
    # 135 固定段之后为 TLV。必需的控制字段若出现重复或长度错误，整帧拒绝。
    CONTROL_FIELDS: ClassVar[dict[int, str]] = {2: "minutes", 3: "extra", 12: "auto"}
    # 可选读数的格式为（字段名、字节数、有效范围），错误值只影响本项。
    TELEMETRY: ClassVar[dict[int, tuple[str, int, range | None]]] = {
        1: ("temperature_raw", 2, None),
        10: ("progress", 1, None),
    }
    LIQUID_KEY = None
    # 141/12 完成事件的前三个数据字节。未核实单位时不累计。
    USAGE = ()
    PHASE_MODULE = None

    @classmethod
    def supports(cls, action):
        if not isinstance(action, str):
            return False
        if action in cls.LEVELS:
            return cls.LEVELS[action].key is not None
        return action == "read" or action in cls.ACTIONS

    @classmethod
    def is_wash(cls, mode):
        return mode in cls.PROGRAMS and mode not in cls.SPECIAL

    @classmethod
    def panel_attributes(cls):
        """给前端的纯数据。显式传顺序，避免 JS 将数字键自动按升序排列。"""
        # 面板分别接收可读参数与可写上限，二者交集才会进入调档菜单。
        catalog = {
            "label": cls.LABEL,
            "order": list(cls.PROGRAMS),
            "names": {str(k): v for k, v in cls.NAMES.items()},
            "extras": {str(k): v for k, v in cls.EXTRAS.items()},
            "cycle": dict(cls.CYCLE),
            "idle_fan": cls.IDLE_FAN,
            "door": cls.DOOR_MODE,
            "clean": cls.CLEAN_MODE,
            "wash": sorted(k for k in cls.PROGRAMS if cls.is_wash(k)),
            "actions": sorted(cls.ACTIONS),
            "levels": {op: [s.title, s.field, s.cloud, s.maximum] for op, s in cls.LEVELS.items()},
        }
        # 保留 1.6 的 programs 和 level_limits，避免外部模板失效。所有 JSON 键均为字符串。
        return {
            "catalog": catalog,
            "programs": {str(k): list(v) for k, v in cls.PROGRAMS.items()},
            "level_limits": {op: s.maximum for op, s in cls.LEVELS.items() if s.key is not None},
        }
