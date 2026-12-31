"""共用上游 MQTT 连接和写锁。通道负责主题、QoS 1 封装及单次请求的收发。"""

import asyncio
import struct
import time

from ..mqtt import _mqtt_string, _remaining_length, topic_for
from . import protocol
from .operations import NotSent, require


class MQTTTransport:
    """每台设备独立等待一条应答。只将已匹配的设备状态用于下一次写入。"""

    def __init__(self, coordinator, codec=protocol):
        self.coordinator = coordinator
        self.codec = codec
        self.serial = 100
        self.pending = None
        self._precheck = None

    def receive(self, channel, topic, p) -> bool:
        """仅状态或心跳可更新在线时间。本端发布的回显不能确认设备在线。"""
        if len(p) < 18 or p[:17] != channel.guid.encode("ascii"):
            return False
        broadcast = topic == topic_for(channel.guid, broadcast=True)
        if not broadcast and topic not in (
            topic_for(channel.guid),
            topic_for(self.coordinator.client.app_guid),
        ):
            return False
        cmd = p[17]
        wait = self.pending
        # 换连接后的状态仍即时发布，但不能完成旧连接上的查询或写入。
        matching = (
            wait is not None and wait[0] == cmd
            and wait[2] is self.coordinator._mqtt
            and wait[3] is getattr(wait[2], "_writer", None)
        )
        waiting = matching and not wait[1].done()
        try:
            kind, value = self.codec.decode(channel.profile, cmd, p[18:], broadcast)
        except ValueError as err:
            if waiting:
                wait[1].set_exception(err)
            return False
        if kind == "heartbeat":
            return value is True
        if kind == "status":
            received = time.monotonic()
            # 只合并查询对应的状态。等待写入回执时收到的主动上报不能被延迟。
            if channel.notify(kind, value, matching) and waiting:
                self._received = received
                wait[1].set_result(value)
            return True
        if kind == "reply":
            if waiting:
                wait[1].set_result(value)
        else:
            channel.notify(kind, value, wait is not None)
        return False

    async def exchange(self, channel, action, *, mode=0, extra=0, delay=0, level=None):
        """等待写锁有时限。调用 write 之后的超时一律视为结果未知，不重发。"""
        c, profile = self.coordinator, channel.profile
        timing = profile.TIMING
        reading = action == "read"
        previous, self._precheck = self._precheck, None
        sent = False
        try:
            generation = channel.generation()
            payload, response = self.codec.frame(
                profile, str(c.client.user_id), action, mode, extra, delay, level=level
            )
            m = c._mqtt
            require(m and getattr(m, "connected", False) and c.mqtt_connected, "MQTT 未连接")
            writer = getattr(m, "_writer", None)
            require(writer is not None and hasattr(m, "_write_lock"), "MQTT 写入接口不可用")
            self.serial = self.serial % 65000 + 1
            data = (
                _mqtt_string(topic_for(channel.guid))
                + struct.pack(">H", self.serial)
                + channel.guid.encode("ascii")
                + payload
            )
            packet = b"\x32" + _remaining_length(len(data)) + data
            future = asyncio.get_running_loop().create_future()
            now = time.monotonic()
            if reading:
                deadline = now + timing.precheck
            else:
                require(previous is not None, "未取得有效预查")
                prior, connection, stream, counter, deadline = previous
                require(
                    prior is channel and connection is m and stream is writer and counter == generation,
                    "设备连接或状态已变化",
                )
                require(now < deadline, "预查已过期，请刷新")
            async with asyncio.timeout(deadline - now) as limit, m._write_lock:
                limit.reschedule(None)
                require(
                    m is c._mqtt
                    and m.connected
                    and c.mqtt_connected
                    and writer is m._writer
                    and channel.generation() == generation,
                    "连接或状态已变化",
                )
                require(time.monotonic() < deadline, "写锁等待超时或预查已过期，请刷新")
                self.pending = (response, future, m, writer)
                self._received = now
                if not reading:
                    channel.before_write()
                sent = True
                writer.write(packet)
                await asyncio.wait_for(writer.drain(), timing.drain)
            result = await asyncio.wait_for(future, timing.reply)
        except (TimeoutError, OSError, ValueError) as err:
            if not sent and not reading:
                raise NotSent(str(err) or "写锁等待超时，指令未发出") from err
            raise
        finally:
            self.pending = None
        if reading:
            self._precheck = (channel, m, writer, generation, self._received + timing.precheck)
            return result
        return self.codec.accepted(result)
