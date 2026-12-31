"""HA 适配入口。保留已部署的服务、实体、存储键和单设备约束。"""

import asyncio
from importlib import import_module
from pathlib import Path

from .dishwasher import protocol
from .dishwasher.controller import STATE, Control
from .dishwasher.profiles import resolve
from .dishwasher.statistics import phase_module
from .dishwasher.transport import MQTTTransport
from .w76g2_stats import Passive

SERVICE = "w76g2_control"
HISTORY = "w76g2_history"


def _optional(name):
    """仅在初始化时检查本机包内指定实现。存在但损坏时中止，不在收发途中改道。"""
    if not name.isascii() or not name.isidentifier():
        raise ValueError("无效通信模块名")
    folder = Path(__file__).parent / "dishwasher" / "overrides"
    path = folder / (name + ".py")
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("通信模块不能使用符号链接")
    if not path.is_file():
        return None
    return import_module(f".dishwasher.overrides.{name}", __package__)


def _implementations(profile, dedicated):
    """只在洗碗机独占 MQTT 连接时允许替换客户端，其他家电继续使用上游。"""
    codec = _optional(profile.CODEC)
    if codec is None and profile.CODEC == "rxwj":
        codec = protocol
    if not all(callable(getattr(codec, key, None)) for key in ("frame", "decode", "accepted")):
        raise ValueError("洗碗机协议实现不完整")
    mqtt = _optional("mqtt") if dedicated else None
    client = None
    if mqtt is not None:
        client = getattr(mqtt, "RokiMqttClient", None)
        methods = ("async_start", "async_stop", "async_wait_connected", "async_publish", "add_topics")
        if not isinstance(client, type) or not all(callable(getattr(client, k, None)) for k in methods):
            raise ValueError("MQTT 客户端实现不完整")
    return codec, client


async def setup(hass, entry, c):
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.storage import Store

    targets = [
        (g, profile) for g in c.mqtt_device_ids if (profile := resolve(c.device_info_for(g))) is not None
    ]

    def occupied():
        return any(hass.services.has_service("robam_roki", s) for s in (SERVICE, HISTORY))

    if len(targets) != 1 or occupied():
        return
    store = Store(hass, 1, "robam_roki.w76g2_" + entry.entry_id)
    guid, profile = targets[0]
    codec, client = await asyncio.to_thread(_implementations, profile, len(c.mqtt_device_ids) == 1)
    if client is not None:
        c.w76g2_client_type = client
    panel = Control(hass, c, guid, store, profile=profile, transport=MQTTTransport(c, codec))
    saved = await store.async_load() or {}
    panel.restore(saved)
    if hasattr(c, "async_add_listener"):
        estimate = phase_module(profile.MODEL)
        usage_store = Store(hass, 1, "robam_roki.w76g2_usage_" + entry.entry_id)
        try:
            usage_saved = await usage_store.async_load()
            panel.stats = Passive(panel, usage_store, usage_saved, estimate)
        except Exception:  # noqa: BLE001 - 隔离 HA 存储异常
            # 统计损坏时仍允许独立控制，禁止用空历史覆盖原文件。
            panel.stats = Passive(panel, None, None)
            panel.stats.failed = True
    # 读取存储期间其他账号可能已完成绑定。最终检查到注册之间不能再让出事件循环。
    if occupied():
        return
    c.w76g2_panel = panel
    if panel.stats is not None:
        panel.stats.update(publish=False)  # 服务注册后再发布一次完整初始状态。
        entry.async_on_unload(c.async_add_listener(panel.stats.update))

    async def handler(call):
        uid = call.context.user_id
        user = await hass.auth.async_get_user(uid) if uid else None
        if not user or not user.is_admin or not user.is_active:
            raise HomeAssistantError("请使用管理员账号操作洗碗机")
        if call.service == HISTORY:
            scope = getattr(call, "data", {}).get("scope", "all")
            if scope not in ("all", "usage", "records"):
                raise HomeAssistantError("未知记录范围")
            return panel.history(scope)
        try:
            await panel.perform(call.data)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

    from homeassistant.core import SupportsResponse

    hass.services.async_register("robam_roki", SERVICE, handler)
    hass.services.async_register("robam_roki", HISTORY, handler, supports_response=SupportsResponse.ONLY)
    panel.publish_state()

    def unload():
        panel.closed = True
        panel.cancel_power_sync()
        hass.services.async_remove("robam_roki", SERVICE)
        hass.services.async_remove("robam_roki", HISTORY)
        hass.states.async_remove(STATE)

    from homeassistant.core import callback

    entry.async_on_unload(callback(unload))
