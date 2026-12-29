"""Exercise the public read path with real HTTPX response decoding."""

import httpx
import pytest

from truenas_aiops.config import TargetConfig
from truenas_aiops.connection import TrueNASApiError, TrueNASConnection

PATH = "/pool"


def _connection(monkeypatch, response):
    def handler(request):
        assert request.method == "GET" and request.url.path.endswith(PATH)
        return response

    target = TargetConfig(name="lab", host="api.test")
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.test")
    return TrueNASConnection(target, client=client)


@pytest.mark.parametrize(
    "status, body",
    [
        (200, b""),
        (204, b""),
        (200, b"   "),
        (200, b"null"),
        (200, b"<html>private-marker</html>"),
        (200, b'{"items":['),
        (200, b"\xff"),
    ],
)
def test_invalid_read_is_not_an_empty_inventory(monkeypatch, status, body):
    conn = _connection(monkeypatch, httpx.Response(status, content=body))
    with pytest.raises(TrueNASApiError) as raised:
        conn.get(PATH)
    assert raised.value.status_code == status
    assert raised.value.path == PATH
    assert "private-marker" not in str(raised.value)


def test_valid_json_still_passes_through(monkeypatch):
    payload = []
    conn = _connection(monkeypatch, httpx.Response(200, json=payload))
    assert conn.get(PATH) == payload
