"""老板 W76A-G2。云端型号为 W76G2，机身名称只用于显示。"""

from typing import ClassVar

from .rxwj_base import Level, RXWJBase


class W76G2(RXWJBase):
    HEARTBEAT = True  # 是否识别 141/21 在线心跳。

    @staticmethod
    def power_event(body: bytes) -> int | None:
        """141/16 仅作查询提示。跳过账号和扩展值，只认实测的两种扩展结构。"""
        if len(body) == 18 and body[:4] == b"\x10\x01\0\0" and body[14:17] == bytes((1, 25, 1)):
            return 1
        if (
            len(body) == 24
            and body[:4] == b"\x10\0\0\0"
            and body[14:17] == bytes((2, 20, 4))
            and body[21:23] == bytes((25, 1))
        ):
            return 0
        return None

    MODEL = "W76G2"
    LABEL = "老板 · W76A-G2"
    ACTIONS = frozenset(
        (
            "power",
            "power_off",
            "start",
            "schedule",
            "pause",
            "resume",
            "stop",
            "cancel_schedule",
            "start_now",
        )
    )
    # 左侧为程序码，右侧为可选的单个附加码（0 表示无）。28 仅见于回读。
    _full = (0, 1, 14, 13, 3)
    PROGRAMS: ClassVar[dict[int, tuple[int, ...]]] = {
        4: (0, 14),
        1: _full,
        2: _full,
        3: _full,
        5: (0, 14),
        26: _full,
        6: (0, 14, 3),
        15: (0,),
        29: (0,),
        27: (0,),
        25: (0,),
    }
    NAMES: ClassVar[dict[int, str]] = {
        1: "强力洗",
        2: "日常洗",
        3: "节能洗",
        4: "快速洗",
        5: "智能洗",
        6: "晶亮洗",
        15: "自清洁",
        25: "开门换气",
        26: "除菌洗",
        27: "UV 储存",
        28: "UV 储存交替阶段",
        29: "独立干燥",
    }
    EXTRAS: ClassVar[dict[int, str]] = {
        0: "无",
        1: "锅具强洗",
        3: "下层洗",
        13: "独立干燥",
        14: "UV 储存",
    }
    # 程序/附加 → 参考分钟数。缺少记录时不推算，也不用于发送或判断完成。
    CYCLE: ClassVar[dict[str, int]] = {
        "4/0": 35,
        "4/14": 58,
        "1/14": 160,
        "25/0": 10,
        "1/0": 150,
        "1/3": 99,  # 强力洗＋下层洗。设备启动回读的设定时长，实际用时受升温影响。
        "27/0": 60,
        "29/0": 180,
        "3/1": 268,
        "3/3": 135,
        "3/13": 253,
        "2/0": 98,
        "15/0": 84,
        "5/0": 130,
        "6/0": 92,
        "26/0": 120,
    }
    SPECIAL: ClassVar[dict[int, str]] = {
        25: "开门换气",
        27: "UV 储存",
        28: "储存交替阶段（28）",
        29: "独立干燥",
    }
    STORAGE_MODES = (27, 28)
    IDLE_FAN = "洗后通风（推测）"
    DOOR_MODE = 25  # 单独开门换气，禁止预约，运行时隐藏暂停。
    DOOR_MINUTES = 10
    CLEAN_MODE = 15
    # 快速洗无烘干。智能洗进度 1 会跨阶段，不能直接认作漂洗。
    STAGE_OVERRIDES: ClassVar[dict[tuple[int, int], str]] = {(4, 2): "运行中", (5, 1): "洗涤或漂洗"}
    PHASE_MODULE = ".phases.w76a_g2"

    # 官方 App 的日常洗、自清洁和预约管理携带 TLV 30=16，含义尚未确认。
    BOOKING_SUFFIX = bytes((1, 30, 1, 16))
    EXTENDED_START: ClassVar[dict[int, bytes]] = {2: bytes((30, 1, 16)), 15: bytes((30, 1, 16))}
    # 三项实机写入及恢复均验证过 3、4 档。范围取自机身，未逐档试写。
    LEVELS: ClassVar[dict[str, Level]] = {
        "set_rinse": Level(2, "rinse_level", 6, "光亮剂", "rinseAgentLevel"),
        "set_detergent": Level(6, "detergent_level", 8, "洗涤剂", "automaticReleaseSwitch"),
        "set_salt": Level(1, "salt_level", 8, "洗碗盐", "saltFlushingLevel"),
    }
    LIQUID_KEY = 14  # 缺液标志，与投放档位相互独立。
    TELEMETRY: ClassVar[dict[int, tuple[str, int, range | None]]] = {
        **RXWJBase.TELEMETRY,
        15: ("detergent_level", 1, range(9)),
    }
    # 下标从事件码之后开始。水量按 100 mL，电量按 10 Wh，App 仅对照过水量。
    USAGE = (("ml", 0, 100), ("wh", 2, 10))
