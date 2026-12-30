"""A new status can invalidate a query before the controller resumes or obtains the write lock."""

import asyncio
import time

import pytest
from test_w76_panel import GUID, _topic, body
from test_w76_transport import rig


def scenario(op):
    data = dict(operation=op, confirmed=True)
    if op.startswith("set_"):
        packet = bytearray(body(0, 0))
        packet[13:15] = bytes([4, 3])
        packet[20] += 1
        packet.extend([15, 1, 3])
        data.update(expected=4 if op == "set_rinse" else 3, level=2)
    elif op in ("start_now", "cancel_schedule"):
        packet = bytearray(body(2, 2))
        packet[7] = 1
        packet[9:13] = bytes([60, 0, 58, 0])
        data.update(mode=2, extra=0, scheduled=60, delay=58)
    elif op in ("pause", "stop", "resume"):
        power = 3 if op == "resume" else 2
        packet = bytearray(body(power, 1))
        data.update(mode=1, expected=power, held=True)
    elif op in ("power", "power_off"):
        packet = bytearray(body(0, 0) if op == "power" else body(1, 1))
    else:
        packet = bytearray(body(1, 1))
        data.update(mode=4, extra=14)
        if op == "schedule":
            data["target"] = (int(time.time()) // 60 + 10) * 60
    return packet, data


@pytest.mark.asyncio
@pytest.mark.parametrize("timing", ["burst", "lock"])
@pytest.mark.parametrize("op,change,allowed", [
    ("start", "same", True), ("start", "temperature", True), ("start", "heartbeat", True),
    ("start", "door", False), ("start", "door_then_closed", False), ("start", "off", False),
    ("start", "fan", False), ("start", "alarm", False), ("start", "interrupt", False),
    ("schedule", "door", False), ("power", "door", False), ("power_off", "reserved", False),
    ("stop", "door", True), ("stop", "mode", False),
    ("pause", "mode", False), ("resume", "door", False),
    ("start_now", "door", False), ("cancel_schedule", "door", True),
    ("cancel_schedule", "time", False), ("start_now", "time", False),
    ("set_salt", "salt", False), ("set_rinse", "rinse", False),
    ("set_detergent", "dose", False), ("set_detergent", "temperature", True),
])
async def test_new_status_before_write(rig, timing, op, change, allowed):
    panel = rig.panel
    first, data = scenario(op)
    data["session"] = panel.session

    def receive(cmd, payload):
        panel.receive(_topic(), GUID.encode() + bytes([cmd]) + payload)

    def push():
        if change == "interrupt":
            return receive(140, b"\x01")
        if change == "heartbeat":
            return receive(141, bytes([21]) + bytes(13) + bytes([2, 23, 1, 0, 25, 1, 0]))
        packet = first.copy()
        if change == "temperature":
            packet[20] += 1
            packet.extend([1, 2, 144, 1])
        elif change != "same":
            index = dict(door=16, door_then_closed=16, off=0, mode=2, reserved=7, time=9,
                         alarm=19, fan=15, salt=14, rinse=13, dose=-1)[change]
            packet[index] ^= 1
        receive(135, packet)
        if change == "door_then_closed":
            receive(135, first)

    class Lock(asyncio.Lock):
        async def __aenter__(self):
            if rig.frames == [134] and timing == "lock":
                await self.acquire()
                asyncio.get_running_loop().call_soon(push)
                asyncio.get_running_loop().call_soon(self.release)
            return await super().__aenter__()

    def send(packet):
        cmd = packet[6 + len(_topic()) + 17]
        rig.frames.append(cmd)
        if cmd == 134:
            receive(135, first)
            if timing == "burst":
                push()
        else:
            receive(cmd + 1, b"\x01")  # A synthetic refusal distinguishes a sent write from a block.

    rig.c._mqtt._writer.write = send
    rig.c._mqtt._write_lock = Lock()
    with pytest.raises(ValueError):
        await panel.perform(data)
    record = panel.records[-1]
    if allowed:
        assert len(rig.frames) == 2 and record["ack"] == "refused"
    else:
        assert rig.frames == [134]
        assert (record["result"], record["ack"]) == ("blocked", "none")
        assert not panel.block_until and not panel.start_pending_until
        if change == "door":
            assert panel.last["door"] == 1 and record["before"]["door"] == 0
        if change != "interrupt":
            assert panel.session != data["session"]
    assert panel._watch is panel._latest is None
    assert panel.transport.pending is None and not panel.lock.locked()
