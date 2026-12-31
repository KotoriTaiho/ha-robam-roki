"""Offline embedded panel lifecycle and automatic device binding."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest
from test_w76_panel import GUID, OTHER_GUID, _make_coordinator, m
from custom_components.robam_roki import w76g2_frontend as ui
from custom_components.robam_roki.w76g2_stats import Passive

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def frontend(monkeypatch):
    from homeassistant import components

    app = NS(add_extra_js_url=Mock(), remove_extra_js_url=Mock())
    monkeypatch.setattr(components, "frontend", app, raising=False)
    monkeypatch.setitem(sys.modules, "homeassistant.components.http", NS(StaticPathConfig=lambda *a: a))
    monkeypatch.setattr(sys.modules["homeassistant.core"], "callback", lambda f: f, raising=False)
    version = (ROOT / "VERSION").read_text().strip()
    hass = NS(data={}, http=NS(async_register_static_paths=AsyncMock()),
              states={ui.STATE: NS(attributes={"version": version})})
    callbacks = []
    return NS(hass=hass, app=app, callbacks=callbacks, url=f"{ui.ROUTE}?v={version}",
              entry=NS(async_on_unload=callbacks.append))


@pytest.mark.asyncio
async def test_register_reload_and_unload(frontend):
    f = frontend
    for _ in range(2):
        await ui.register(f.hass, f.entry)
        f.app.add_extra_js_url.assert_called_with(f.hass, f.url)
        f.callbacks.pop()()
        f.app.remove_extra_js_url.assert_called_with(f.hass, f.url)
    paths = f.hass.http.async_register_static_paths
    paths.assert_awaited_once()
    [(url, filename, cache)] = paths.call_args.args[0]
    assert url == ui.ROUTE and not cache
    assert Path(filename) == ROOT / "custom_components/robam_roki/w76g2-panel.js"
    assert "w76g2-panel" in Path(filename).read_text(encoding="utf8")


@pytest.mark.asyncio
async def test_module_failure_never_removes_other_resources(frontend):
    f = frontend
    f.app.add_extra_js_url.side_effect = ValueError("not available")
    with pytest.raises(ValueError):
        await ui.register(f.hass, f.entry)
    assert not f.callbacks
    f.app.remove_extra_js_url.assert_not_called()
    f.app.add_extra_js_url.side_effect = None
    await ui.register(f.hass, f.entry)
    f.hass.http.async_register_static_paths.assert_awaited_once()
    f.callbacks.pop()()
    f.app.remove_extra_js_url.assert_called_once_with(f.hass, f.url)


def test_auto_readings_match_only_selected_device():
    c = _make_coordinator()
    states = []
    c.hass.states = NS(async_set=lambda *args: states.append(args[2]))
    panel = m.Control(c.hass, c, GUID, None)
    panel.stats = Passive(panel, None, None)
    keys = json.loads((ROOT / "card.example.json").read_text())["entities"]
    props = dict.fromkeys(keys, "0")
    props.update(additionalFunction=[14], automaticReleaseSwitch="4", user_id="private", alarm=False)
    c.data = {GUID: props, OTHER_GUID: {"powerState": 2}}
    panel.stats.update(publish=False)
    assert not states
    panel.publish_state()
    first = states[-1]["readings"]
    assert len(first) == 21 and first.keys() == keys.keys()
    assert first["powerState"] == 0 and first["automaticReleaseSwitch"] == 4
    assert first["additionalFunction"] == 14 and first["alarm"] is None
    c.data[GUID] = dict(props)
    panel.stats.update()
    assert len(states) == 1
    c.data[GUID] = dict(props, automaticReleaseSwitch=3, additionalFunction=[1, 2])
    panel.stats.update()
    assert len(states) == 2 and states[-1]["readings"]["automaticReleaseSwitch"] == 3
    assert states[-1]["readings"]["additionalFunction"] is None
    c.last_update_success = False
    panel.stats.update()
    panel.stats.update()
    assert len(states) == 3 and states[-1]["readings"] == {}
    c.last_update_success = True
    c.data[GUID] = dict(props)
    panel.stats.update()
    assert len(states) == 4 and states[-1]["readings"] == first
