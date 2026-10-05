"""Right to erasure: DELETE ACCOUNT removes the cloud account, then the
local session is forgotten."""

from __future__ import annotations

import httpx

from pulse_hwm.cloud.rest import AuthResult, CloudClient
from tests.test_cloud_session import make_manager


def test_client_posts_with_the_bearer_token():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["method"] = request.method
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"deleted": True})

    client = CloudClient(
        "https://w.example", "key", transport=httpx.MockTransport(handler)
    )
    assert client.delete_account("acc").ok
    assert seen == {
        "path": "/auth/v1/delete_account",
        "method": "POST",
        "auth": "Bearer acc",
    }


def test_server_refusal_is_reported():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"msg": "invalid credentials"})

    client = CloudClient(
        "https://w.example", "key", transport=httpx.MockTransport(handler)
    )
    result = client.delete_account("stale")
    assert not result.ok and "invalid credentials" in result.error


def test_successful_delete_forgets_the_local_session():
    mgr, client, store = make_manager()
    mgr.sign_in("e@x.y", "pw")
    client.delete_account = lambda token: AuthResult(ok=True)

    assert mgr.delete_account().ok
    assert not mgr.is_signed_in()
    assert store.refresh == ""  # refresh token wiped from Credential Manager


def test_failed_delete_keeps_the_user_signed_in():
    mgr, client, store = make_manager()
    mgr.sign_in("e@x.y", "pw")
    client.delete_account = lambda token: AuthResult(error="network error")

    assert not mgr.delete_account().ok
    assert mgr.is_signed_in()
    assert store.refresh == "ref"


def test_delete_needs_a_session():
    mgr, _client, _store = make_manager()
    assert "sign in first" in mgr.delete_account().error


def test_expired_access_token_is_refreshed_and_the_delete_retried():
    mgr, client, store = make_manager()
    mgr.sign_in("e@x.y", "pw")
    calls = []

    def delete(token):
        calls.append(token)
        if len(calls) == 1:
            return AuthResult(error="invalid credentials", status=401)
        return AuthResult(ok=True)

    client.delete_account = delete
    assert mgr.delete_account().ok
    assert len(calls) == 2  # once with the stale token, once after refresh
    assert not mgr.is_signed_in()


def test_sign_in_again_refusal_is_not_retried():
    # 403 = the sign-in is too old; a token refresh keeps the same sign-in
    # time, so retrying can't help: the user must sign in again
    mgr, client, store = make_manager()
    mgr.sign_in("e@x.y", "pw")
    calls = []

    def delete(token):
        calls.append(token)
        return AuthResult(error="sign in again", status=403)

    client.delete_account = delete
    result = mgr.delete_account()
    assert not result.ok and "sign in again" in result.error
    assert len(calls) == 1
    assert mgr.is_signed_in()


def test_client_reports_the_refusal_status():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"msg": "sign in again"})

    client = CloudClient(
        "https://w.example", "key", transport=httpx.MockTransport(handler)
    )
    assert client.delete_account("acc").status == 403


def test_reset_request_carries_the_new_password_only_when_given():
    import json

    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={})

    client = CloudClient(
        "https://w.example", "key", transport=httpx.MockTransport(handler)
    )
    client.recover("e@x.y", code_challenge="c", new_password="newpass99")
    client.recover("e@x.y", code_challenge="c")
    assert bodies[0]["password"] == "newpass99"
    assert "password" not in bodies[1]
