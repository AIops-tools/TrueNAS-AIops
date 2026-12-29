"""Connection-layer coverage: central non-2xx→TrueNASApiError translation with
teaching messages, transport-error wrapping, body parsing, and the
per-target ConnectionManager session reuse.
"""

from __future__ import annotations

import httpx
import pytest

from truenas_aiops.config import AppConfig, TargetConfig
from truenas_aiops.connection import (
    ConnectionManager,
    NonJsonResponse,
    TrueNASApiError,
    TrueNASConnection,
    UnsupportedServerVersion,
    _close_all_managers,
    _seg,
)


class _Resp:
    def __init__(self, status: int, *, payload=None, content: bytes = b"{}", text: str = "body"):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.content = content
        self.text = text

    def json(self):
        return self._payload


class _Client:
    """Injectable stand-in for httpx.Client: scripts one response, or raises."""

    def __init__(self, resp=None, raise_exc: Exception | None = None):
        self._resp = resp
        self._raise = raise_exc
        self.closed = False
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, path: str, **kw):
        self.calls.append((method, path))
        if self._raise is not None:
            raise self._raise
        return self._resp

    def close(self):
        self.closed = True


def _conn(resp=None, raise_exc=None) -> TrueNASConnection:
    target = TargetConfig(name="nas1", host="nas.local", verify_ssl=False)
    return TrueNASConnection(target, client=_Client(resp=resp, raise_exc=raise_exc))


@pytest.mark.unit
def test_seg_encodes_path_separators_and_at():
    assert _seg("tank/data@snap1") == "tank%2Fdata%40snap1"
    assert _seg("../etc") == "..%2Fetc"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("status", "needle"),
    [
        (401, "authentication/authorization failed"),
        (403, "authentication/authorization failed"),
        (404, "resource not found"),
        (422, "validation error"),
        (500, "truenas server error"),
        (503, "truenas server error"),
        (418, "truenas api error"),  # generic fallback branch
    ],
)
def test_teaching_message_per_status(status, needle):
    conn = _conn(resp=_Resp(status, content=b"x", text="detail-snippet"))
    with pytest.raises(TrueNASApiError) as ei:
        conn.get("/anything")
    assert needle in str(ei.value).lower()
    assert ei.value.status_code == status
    assert ei.value.path == "/anything"


# --------------------------------------------------------------------------- #
# TrueNAS 26 removed REST: a 404 on an always-present endpoint must explain
# itself instead of reading like a stale id.
# --------------------------------------------------------------------------- #
@pytest.mark.unit
@pytest.mark.parametrize(
    "path",
    ["/system/info", "/pool", "/pool/dataset", "/zfs/snapshot", "/alert/list", "/pool/"],
)
def test_404_on_always_present_endpoint_explains_rest_removal(path):
    conn = _conn(resp=_Resp(404, content=b"x", text="Not Found"))
    with pytest.raises(UnsupportedServerVersion) as ei:
        conn.get(path)
    msg = str(ei.value)
    assert "REMOVED the REST API" in msg
    assert "/api/current" in msg  # names the replacement transport
    assert "api_path" in msg  # ...and the benign alternative explanation
    assert ei.value.status_code == 404
    assert ei.value.path == path


@pytest.mark.unit
def test_rest_removed_error_is_caught_by_existing_handlers():
    """Subclassing TrueNASApiError keeps every existing except-clause working."""
    assert issubclass(UnsupportedServerVersion, TrueNASApiError)
    conn = _conn(resp=_Resp(404, content=b"x", text="Not Found"))
    with pytest.raises(TrueNASApiError):
        conn.get("/system/info")


@pytest.mark.unit
@pytest.mark.parametrize("path", ["/pool/id/tank", "/zfs/snapshot/id/tank%2Fdata%40s1", "/x"])
def test_404_on_an_id_path_keeps_the_stale_id_message(path):
    """Only id-free root endpoints imply REST is gone; a real 404 stays a real 404."""
    conn = _conn(resp=_Resp(404, content=b"x", text="Not Found"))
    with pytest.raises(TrueNASApiError) as ei:
        conn.get(path)
    assert not isinstance(ei.value, UnsupportedServerVersion)
    assert "the id may be stale" in str(ei.value).lower()


@pytest.mark.unit
def test_query_string_does_not_hide_the_rest_removal_verdict():
    conn = _conn(resp=_Resp(404, content=b"x", text="Not Found"))
    with pytest.raises(UnsupportedServerVersion):
        conn.get("/pool?limit=50")


@pytest.mark.unit
def test_transport_error_is_wrapped_with_reachability_hint():
    conn = _conn(raise_exc=httpx.ConnectError("no route"))
    with pytest.raises(TrueNASApiError) as ei:
        conn.get("/system/info")
    msg = str(ei.value).lower()
    assert "could not reach truenas" in msg
    assert ei.value.status_code is None  # transport error carries no HTTP status


@pytest.mark.unit
def test_empty_content_raises():
    conn = _conn(resp=_Resp(200, content=b""))
    with pytest.raises(TrueNASApiError):
        conn.get("/x")


class _BadJson(_Resp):
    def json(self):
        raise ValueError("not json")


@pytest.mark.unit
def test_invalid_json_body_raises_rather_than_returning_empty():
    """A 2xx with an unparseable body is a wrong endpoint, not an empty result.

    This used to return ``{}``, so a base_url pointing at the web UI made every
    read succeed with nothing in it — a misconfigured target rendered as a
    healthy, empty appliance.
    """
    conn = _conn(resp=_BadJson(200, content=b"<html>", text="<html><body>login</body></html>"))
    with pytest.raises(NonJsonResponse) as excinfo:
        conn.get("/pool")
    assert isinstance(excinfo.value, TrueNASApiError)  # CLI translator still catches it


@pytest.mark.unit
def test_non_json_html_body_names_the_web_ui_as_the_likely_cause():
    conn = _conn(resp=_BadJson(200, content=b"<html>", text="<!DOCTYPE html>\n<html>hi</html>"))
    with pytest.raises(NonJsonResponse) as excinfo:
        conn.get("/pool")
    message = str(excinfo.value)
    assert "HTML" in message
    assert "web UI" in message
    assert "/api/v2.0" in message


@pytest.mark.unit
def test_non_json_non_html_body_does_not_claim_html():
    conn = _conn(resp=_BadJson(200, content=b"oops", text="plain text failure"))
    with pytest.raises(NonJsonResponse) as excinfo:
        conn.get("/pool")
    assert "not JSON" in str(excinfo.value)


@pytest.mark.unit
def test_empty_body_still_returns_empty_dict():
    """204/empty-body is a genuine 'the server reported nothing' — it must stay."""
    conn = _conn(resp=_Resp(200, content=b""))
    assert conn.delete("/x") == {}


@pytest.mark.unit
def test_post_and_delete_verbs_and_close():
    client = _Client(resp=_Resp(200, payload={"ok": True}, content=b"{}"))
    conn = TrueNASConnection(
        TargetConfig(name="nas1", host="h", verify_ssl=False), client=client
    )
    assert conn.post("/p", json={"a": 1}) == {"ok": True}
    assert conn.delete("/d") == {"ok": True}
    assert [m for m, _ in client.calls] == ["POST", "DELETE"]
    conn.close()
    assert client.closed is True
    assert conn.target.name == "nas1"


# --------------------------------------------------------------------------- #
# ConnectionManager
# --------------------------------------------------------------------------- #
@pytest.mark.unit
def test_manager_connect_caches_and_reuses_session(monkeypatch):
    monkeypatch.setenv("TRUENAS_NAS1_APIKEY", "k")
    cfg = AppConfig(targets=(TargetConfig(name="nas1", host="h"),))
    mgr = ConnectionManager(cfg)
    c1 = mgr.connect()  # default target
    c2 = mgr.connect("nas1")  # by name -> same cached object
    assert c1 is c2
    assert mgr.list_connected() == ["nas1"]
    assert mgr.list_targets() == ["nas1"]


@pytest.mark.unit
def test_manager_disconnect_all_closes_and_clears(monkeypatch):
    monkeypatch.setenv("TRUENAS_NAS1_APIKEY", "k")
    cfg = AppConfig(targets=(TargetConfig(name="nas1", host="h"),))
    mgr = ConnectionManager(cfg)

    closed = {"n": 0}

    class _C:
        def close(self):
            closed["n"] += 1

    mgr._connections["nas1"] = _C()
    mgr.disconnect_all()
    assert closed["n"] == 1
    assert mgr.list_connected() == []


@pytest.mark.unit
def test_from_config_builds_manager():
    mgr = ConnectionManager.from_config(AppConfig(targets=()))
    assert mgr.list_targets() == []


@pytest.mark.unit
def test_close_all_managers_swallows_disconnect_errors():
    """Exit-time cleanup must never raise even if a manager blows up."""
    cfg = AppConfig(targets=())
    mgr = ConnectionManager(cfg)

    def _boom():
        raise RuntimeError("cleanup boom")

    mgr.disconnect_all = _boom  # type: ignore[method-assign]
    _close_all_managers()  # must not raise
