"""Exercise the real HTTP retry and polling paths with in-memory replies."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from test_learn_mode import (
    APP_GUID, GUID, api,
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
