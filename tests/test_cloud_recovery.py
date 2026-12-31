"""Exercise the real HTTP retry and polling paths with in-memory replies."""

import asyncio
import json
import logging
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from test_learn_mode import (
    APP_GUID, GUID, OTHER_GUID, _make_coordinator, api, coordinator_module as coord,
)

pytestmark = pytest.mark.asyncio


class Reply:
    def __init__(self, status, payload):
        self.status, self.payload = status, payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def text(self):
        await asyncio.sleep(0)  # Let all original requests leave before any reply.
        return json.dumps(self.payload)


@pytest.fixture
def cloud(monkeypatch):
    return fake_cloud(monkeypatch, api)


def fake_cloud(monkeypatch, api):
    for key in ("rsa_secret_hex", "_signature", "encrypt_payload"):
        monkeypatch.setattr(api, key, lambda *args: "stub")
    monkeypatch.setattr(api, "decrypt_payload", json.loads)
    calls = []
    replies = {
        "token": (200, {"access_token": "new", "expires_in": 3600}),
        "oauth": (200, {"id": "123"}),
    }

    def request(method, url, *, headers, **kwargs):
        route = str(url).split("?")[0].rsplit("/", 1)[-1]
        auth = headers.get("authorization")
        calls.append((route, auth))
        if route == "latest" and auth == "bearer old":
            return Reply(401, {})
        return Reply(*replies.get(route, (200, {"rc": 0})))

    client = api.RokiClient(SimpleNamespace(request=request), "fixture", "fixture")
    client.restore(access_token="old", expires_at=time.time() + 3600, user_id="123", app_guid=APP_GUID)
    return client, replies, calls


@pytest.mark.parametrize("case", ["new", "restored", "expired", "offline", "denied", "poll_denied"])
async def test_entry_startup_and_recovery(monkeypatch, case):
    from custom_components import robam_roki as app
    from custom_components.robam_roki import w76g2_control

    client, replies, calls = fake_cloud(monkeypatch, app.api)
    device = dict(guid=GUID, dt="W76G2", dc="RXWJ", deviceSource=0)
    replies["get"] = (200, {"data": [device]})
    replies["latest"] = (200, {"data": {"powerState": 0}})
    data = {app.CONF_PHONE: "fixture", app.CONF_PASSWORD: "fixture", app.CONF_APP_GUID: APP_GUID}
    if case != "new":
        data.update({app.CONF_DEVICES: [device], app.CONF_USER_ID: "123",
                     app.CONF_ACCESS_TOKEN: "cached", app.CONF_TOKEN_EXPIRES_AT: time.time() + 60})
    if case in ("expired", "offline", "denied"):
        data[app.CONF_TOKEN_EXPIRES_AT] = 0
    entry = SimpleNamespace(data=data, options={}, entry_id="test", title="fixture",
                            async_on_unload=Mock(), add_update_listener=Mock())
    entries = SimpleNamespace(async_forward_entry_setups=AsyncMock(),
                              async_update_entry=lambda e, data: setattr(e, "data", data))
    hass = SimpleNamespace(config_entries=entries, async_add_executor_job=AsyncMock(return_value=[]),
                           async_create_task=asyncio.create_task, config=SimpleNamespace(path=lambda *a: "."))
    monkeypatch.setattr(app, "async_get_clientsession", lambda _: client._session)
    setup, push = AsyncMock(), Mock()
    monkeypatch.setattr(w76g2_control, "setup", setup)
    monkeypatch.setattr(app.RokiCoordinator, "async_start_push", push)

    async def first_refresh(c):
        c.hass = hass
        c.data = await c._async_update_data()

    monkeypatch.setattr(app.RokiCoordinator, "async_config_entry_first_refresh", first_refresh, raising=False)
    if case in ("offline", "denied", "poll_denied"):
        route = "latest" if case == "poll_denied" else "token"
        original = replies[route]
        replies[route] = (503 if case == "offline" else 401, {})
        with pytest.raises(app.ConfigEntryNotReady if case == "offline" else app.ConfigEntryAuthFailed):
            await app.async_setup_entry(hass, entry)
        setup.assert_not_awaited()
        push.assert_not_called()
        entries.async_forward_entry_setups.assert_not_awaited()
        replies[route] = original
        calls.clear()

    assert await app.async_setup_entry(hass, entry)
    await asyncio.sleep(0)
    assert entry.runtime_data.coordinator.data == {GUID: {"powerState": 0}}
    assert entry.data[app.CONF_DEVICES][0]["guid"] == GUID
    assert entry.data[app.CONF_USER_ID] == "123"
    assert calls.count(("token", None)) == int(case not in ("restored", "poll_denied"))
    setup.assert_awaited_once()
    push.assert_called_once()
    entries.async_forward_entry_setups.assert_awaited_once()


@pytest.mark.parametrize("ttl, margin", [(60, 6), (300, 30), (3600, 300)])
async def test_token_lifetime_and_restore(cloud, monkeypatch, ttl, margin):
    client, replies, calls = cloud
    now = 1_800_000_000
    monkeypatch.setattr(api, "time", SimpleNamespace(time=lambda: now))
    replies["token"][1]["expires_in"] = ttl
    client.expires_at = 0
    for _ in range(2):
        await client.async_get_properties(GUID)
    assert calls.count(("token", None)) == 1
    assert client.expires_at == now + ttl
    expiry = client.expires_at
    now = expiry - margin - 1
    assert client.token_valid
    now += 1
    assert not client.token_valid
    await asyncio.gather(*(client.async_get_properties(GUID) for _ in range(3)))
    assert calls.count(("token", None)) == 2
    client.restore(access_token="new", expires_at=expiry, user_id="123", app_guid=APP_GUID)
    assert client.token_valid
    now = expiry
    assert not client.token_valid


async def test_first_query_builds_uid_after_login(cloud, monkeypatch):
    client, _, calls = cloud
    client.user_id = None
    client.expires_at = 0
    payloads = []
    monkeypatch.setattr(api, "encrypt_payload", lambda obj: payloads.append(obj) or "stub")
    await client.async_get_properties(GUID)
    assert payloads[-1]["uid"] == "123"
    assert calls.count(("token", None)) == 1


@pytest.mark.parametrize("route", ["oauth", "get", "bind"])
@pytest.mark.parametrize("short", [False, True])
async def test_login_internal_requests_never_reenter_renewal(cloud, route, short):
    client, replies, calls = cloud
    client.user_id = None
    client.expires_at = 0
    if short:
        replies["token"][1]["expires_in"] = 60
    replies[route] = (403, {})
    await asyncio.wait_for(client.async_ensure_token(), 0.5)
    assert calls.count(("token", None)) == 1
    assert (route, "bearer new") in calls
    assert all(auth == "bearer new" for _, auth in calls[1:])


@pytest.mark.parametrize("expired", [False, True])
@pytest.mark.parametrize("status, error", [
    (200, None), (400, api.RokiAuthError), (503, api.RokiApiError),
])
async def test_parallel_renewal_shares_one_result(cloud, expired, status, error):
    client, replies, calls = cloud
    if expired:
        client.expires_at = 0
    if error:
        replies["token"] = (status, {"error": "simulated failure"})
    results = await asyncio.gather(
        *(client.async_get_properties(GUID) for _ in range(3)), return_exceptions=True
    )
    assert calls.count(("token", None)) == 1
    if error:
        assert all(isinstance(r, error) for r in results)
        replies["token"] = (200, {"access_token": "new"})
        assert await client.async_get_properties(GUID) == {}
        assert calls.count(("token", None)) == 2
    else:
        assert results == [{}, {}, {}]
        assert calls.count(("latest", "bearer new")) == 3
    assert calls.count(("bind", "bearer new")) == 1


async def test_business_denial_retries_once(cloud):
    client, replies, calls = cloud
    replies["latest"] = (200, {"rc": 403})
    with pytest.raises(api.RokiAuthError):
        await client.async_get_properties(GUID)
    assert calls.count(("token", None)) == 1
    assert calls.count(("latest", "bearer new")) == 1


async def test_timeout_preserves_session(cloud, monkeypatch):
    client, _, calls = cloud

    def timeout(*args, **kwargs):
        raise TimeoutError()

    with monkeypatch.context() as patch:
        patch.setattr(client._session, "request", timeout)
        with pytest.raises(api.RokiApiError):
            await client.async_get_properties(GUID)
    assert client.token_valid and client.access_token == "old"
    assert not calls


async def test_direct_login_without_profile(cloud):
    client, _, calls = cloud
    client.user_id = None
    await client.async_login()
    assert client.user_id == "123"
    assert calls == [
        ("token", None), ("oauth", "bearer new"), ("get", "bearer new"), ("bind", "bearer new")
    ]


async def test_cancelled_renewal_allows_next_call(cloud):
    client, _, calls = cloud
    client.expires_at = 0
    task = asyncio.create_task(client.async_ensure_token())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(client.async_ensure_token(), 0.5)
    assert client.token_valid and calls.count(("token", None)) == 2


@pytest.mark.parametrize("first, second, failure", [
    (api.RokiAuthError, api.RokiApiError, coord.UpdateFailed),
    (api.RokiApiError, api.RokiApiError, coord.UpdateFailed),
    (api.RokiAuthError, api.RokiAuthError, coord.ConfigEntryAuthFailed),
    (api.RokiApiError, None, None),
])
async def test_poll_failure_classification_and_privacy(caplog, first, second, failure):
    caplog.set_level(logging.DEBUG, logger=coord.__name__)
    c = _make_coordinator({GUID: {"old": 1}, OTHER_GUID: {"old": 2}})

    async def read(guid):
        error = first if guid == GUID else second
        if error:
            raise error("private server message")
        return {"new": 1}

    c.client.async_get_properties = read
    c._persist_session = lambda: None
    if failure:
        with pytest.raises(failure) as caught:
            await c._async_update_data()
        assert "private server message" not in str(caught.value)
    else:
        assert await c._async_update_data() == {GUID: {"old": 1}, OTHER_GUID: {"new": 1}}
        await c.hass.drain()
    assert not any(key in caplog.text for key in (GUID, OTHER_GUID, "private server message"))


async def test_mqtt_poll_and_rejection_logs_mask_ids(caplog):
    caplog.set_level(logging.DEBUG, logger=coord.__name__)
    c = _make_coordinator()
    c._last_seen = {}

    async def fail(topic, payload):
        raise coord.RokiMqttError("private server message")

    c._mqtt.async_publish = fail
    await c._async_mqtt_poll(c._mqtt)
    c._handle_mqtt_message(coord.topic_for(GUID), GUID.encode() + bytes([145, 1]))
    assert "Polling" in caplog.text and "refused (rc=1)" in caplog.text
    assert coord.mask_guid(GUID) in caplog.text
    assert not any(key in caplog.text for key in (GUID, OTHER_GUID, "private server message"))
