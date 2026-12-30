"""RXWJ 报文编解码。只处理设备命令号与正文，不依赖 HA 或 MQTT。"""

import struct

from .operations import Rejected, require, valid_level, validate_start


def frame(profile, uid, action, mode=0, extra=0, delay=0, *, level=None):
    """返回 GUID 后面的负载和预期的设备响应号。"""
    cmd, body = request(profile, uid, action, mode, extra, delay, level=level)
    return bytes([cmd]) + body, cmd + 1


def accepted(body):
    require(len(body) == 1, "回执长度异常，请核对设备")
    if body[0] != 0:
        raise Rejected(body[0])
    return True


def decode(profile, cmd, body, broadcast):
    """区分状态、设备事件和普通指令回执。心跳仅证明在线。"""
    if cmd == 135:
        return "status", parse(profile, body)
    if cmd == 140 and body != b"\0":
        return "interrupt", None
    if cmd == 141 and body:
        event = body[0]
        if event == 21 and profile.HEARTBEAT:
            valid = (
                len(body) == 21 and body[14:17] == bytes((2, 23, 1)) and body[18:20] == bytes((25, 1))
            )
            return "heartbeat", valid
        if event == 12:
            return "usage", body
        if event == 16 and broadcast:
            power = profile.power_event(body)
            if power is not None:
                return "power", power
        if event in (11, 13, 14, 15, 16, 17, 20):
            return "interrupt", None
    return "reply", body


def request(profile, uid, action, mode=0, extra=0, delay=0, *, level=None):
    """134 查询，128 电源/运行状态，132 启动，136 调档。delay 单位为分钟。"""
    require(profile.supports(action), "该机型不支持此操作")
    require(len(uid) == 10 and uid.isascii() and uid.isdigit(), "账号长度异常")
    b = uid.encode("ascii")
    if action in profile.LEVELS:
        require(valid_level(profile, action, level) and mode == extra == delay == 0, "档位或参数无效")
        return 136, b + bytes([1, profile.LEVELS[action].key, 1, level])
    if action == "read":
        return 134, b
    if action == "power":
        return 128, b + b"\x01"
    if action == "power_off":
        return 128, b + b"\x00"
    if action in profile.OPERATIONS:
        return 128, b + bytes([profile.OPERATIONS[action]])
    if action in profile.BOOKING:
        # 预约管理操作作用于已有预约，缺少扩展时拒绝，避免误发普通电源命令。
        require(profile.BOOKING_SUFFIX, "未配置预约操作")
        return 128, b + bytes([profile.BOOKING[action]]) + profile.BOOKING_SUFFIX
    validate_start(profile, action, mode, extra, delay)
    # 独立开门换气使用固定标志，不带普通附加功能。其余模式携带一个附加码和可选 TLV。
    if mode == profile.DOOR_MODE:
        return 132, b + bytes([mode, 0, 1, 0, 0, 0, 0])
    suffix = profile.EXTENDED_START.get(mode, b"")
    ext = bytes([2 if suffix else 1, 1, 1, extra]) + suffix
    return 132, b + bytes([mode, 0, 0, 0, int(action == "schedule")]) + struct.pack("<H", delay) + ext


def parse(profile, body):
    """135 状态。left、scheduled、delay 均为分钟，温度原值为 0.1 ℃，多字节小端。
    固定段 13/14 是光亮剂/盐档位，17/18 是缺料标志，20 为后续 TLV 数量。
    """
    require(len(body) >= 21, "状态不完整")
    # power 0 待机、1 待选、2 运行或预约、3 暂停、4 完成。自动门 auto 与门锁 door 分开判断。
    v = {
        "power": body[0],
        "lock": body[1],
        "mode": body[2],
        "left": int.from_bytes(body[3:5], "little"),
        "reserved": body[7],
        "scheduled": int.from_bytes(body[9:11], "little"),
        "delay": int.from_bytes(body[11:13], "little"),
        "fan": body[15],
        "door": body[16],
        "rinse": body[17],
        "salt": body[18],
        "alarm": body[19],
        "rinse_level": body[13],
        "salt_level": body[14],
        "auto_vent": body[8],
    }
    pos = 21
    seen = set()
    for _ in range(body[20]):
        require(pos + 2 <= len(body), "状态扩展缺失")
        key, n = body[pos : pos + 2]
        pos += 2
        require(pos + n <= len(body), "状态扩展被截断")
        val = body[pos : pos + n]
        pos += n
        if key in profile.CONTROL_FIELDS:
            require(key not in seen and 1 <= n <= 4, "状态扩展异常")
            seen.add(key)
            v[profile.CONTROL_FIELDS[key]] = int.from_bytes(val, "little")
        if key == profile.LIQUID_KEY and n and val[0] in (0, 1):
            v["liquid_flag"] = val[0]
        # 状态 TLV 和 136 写入键属于两个编号空间，不能互相推导。
        if key in profile.TELEMETRY:
            field, size, allowed = profile.TELEMETRY[key]
            value = int.from_bytes(val, "little") if size == n and key not in seen else None
            seen.add(key)
            if allowed is not None and value not in allowed:
                value = None
            v[field] = value
    require(pos == len(body) and "auto" in v, "自动门或状态格式不明")
    return v
