"""G2 可选提示。模式 1 强力洗、5 智能洗。未匹配时仅显示实际进度。"""

from datetime import datetime, timedelta, timezone

ZONE = timezone(timedelta(hours=8))


def estimate(v, state, now):
    """state 仅属于本轮洗涤。只返回附加文字，不能改变原始进度码。"""
    mode, step = v["mode"], v["progress"]
    if mode not in (1, 5) or step not in (0, 1, 2):
        state.clear()
        return None
    if step != state.get("step"):
        previous = state.get("step")
        state.clear()
        state.update(step=step, from_wash=previous == 0)

    if step == 2:
        # 只记录烘干阶段风机 0→1 的时刻。风机运行中也可能关门，不能用它判断当前门位。
        fan = v["fan"]
        if fan == 1 and state.get("fan") == 0 and "opened" not in state:
            state["opened"] = datetime.fromtimestamp(now, ZONE).strftime("%H:%M")
        state["fan"] = fan
        if fan == 1 and state.get("opened"):
            return "开门烘干 · 开门时间约 " + state["opened"]
        return None

    if (mode, step) not in ((1, 0), (5, 1)):
        return None
    temp = v["temperature_raw"]
    if temp is None or not 0 < temp < 1000:
        return None
    # 温度为 0.1 ℃。同阶段先达到 36 ℃、下降至少 11 ℃、再回升至少 5 ℃。强力洗还须回到 40 ℃。
    if "low" not in state:
        peak = state["peak"] = max(state.get("peak", 0), temp)
        if peak >= 360 and peak - temp >= 110:
            state["low"] = temp
    else:
        low = state["low"] = min(temp, state["low"])
        if temp - low >= 50 and (mode == 5 or temp >= 400):
            state["reheated"] = True
    if state.get("reheated"):
        return "主洗" if mode == 1 else "漂洗"
    if mode == 5 and state["from_wash"] and temp >= 360:
        return "主洗"
    return None
