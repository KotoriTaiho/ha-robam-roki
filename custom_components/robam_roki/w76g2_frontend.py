"""按配置项注册卡片资源，无需增加导航入口或改写用户的仪表盘。静态路由属于 HTTP 服务，重载配置时复用。"""

from pathlib import Path

from .dishwasher.controller import STATE

SCRIPT = "w76g2-panel.js"
ROUTE = "/robam_roki/" + SCRIPT
REGISTERED = "robam_roki.w76g2_static"


async def register(hass, entry):
    from homeassistant.components import frontend
    from homeassistant.components.http import StaticPathConfig
    from homeassistant.core import callback

    if not hass.data.get(REGISTERED):
        path = Path(__file__).with_name(SCRIPT)
        await hass.http.async_register_static_paths([StaticPathConfig(ROUTE, str(path), False)])
        hass.data[REGISTERED] = True

    version = hass.states.get(STATE).attributes["version"]
    url = f"{ROUTE}?v={version}"
    # 只添加自有模块，不改动 Lovelace 中已有的资源或卡片。
    frontend.add_extra_js_url(hass, url)

    @callback
    def unload():
        frontend.remove_extra_js_url(hass, url)

    entry.async_on_unload(unload)
