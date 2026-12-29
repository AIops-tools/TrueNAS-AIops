"""Connection management for the TrueNAS SCALE REST API v2.0.

Thin httpx wrapper with per-target session reuse and static Bearer auth:

  * TrueNAS issues a long-lived **API key** (created in the web UI under
    Credentials → API Keys). Every request carries
    ``Authorization: Bearer <api_key>`` — there is no token-exchange handshake
    (unlike OAuth2 systems), so the key is sent directly.
  * ``base_url`` already includes the API base path (``/api/v2.0``), so callers
    pass resource paths like ``/pool`` or ``/system/info``.

All non-2xx responses are translated centrally into ``TrueNASApiError`` with a
teaching message — REST-wrapper skills translate HTTP errors at the connection
layer from the first version rather than leaking raw tracebacks. One case gets
its own class: a 404 on an endpoint that exists on every REST-capable TrueNAS
means the REST base path is not being served at all (TrueNAS 26 removed REST),
which raises :class:`UnsupportedServerVersion` rather than a misleading
"resource not found — the id may be stale". See :mod:`truenas_aiops.version_support`.
A 2xx whose body is not JSON gets its own class too (:class:`NonJsonResponse`):
it means the URL is not the REST API at all, and it must not degrade to an empty
result that reads as a healthy, empty appliance.

The httpx client is injectable for tests: pass ``client=`` to
``TrueNASConnection`` to substitute a mock that implements ``request`` / ``close``.
"""

from __future__ import annotations

import atexit
import logging
import socket
import ssl
from typing import Any
from urllib.parse import quote

import httpx

from truenas_aiops.config import AppConfig, TargetConfig, load_config
from truenas_aiops.version_support import REST_REMOVED_MAJOR, WEBSOCKET_API_PATH

_log = logging.getLogger("truenas-aiops.connection")

_TIMEOUT = 30.0

# Endpoints that exist on *every* REST-capable TrueNAS build — collection roots
# and singletons, no caller-supplied id in the path. A 404 on one of these is
# not a stale id; it means the REST base path itself is not being served, which
# is exactly how a TrueNAS 26 appliance (REST removed) answers.
_ALWAYS_PRESENT_PATHS = frozenset(
    {
        "/system/info",
        "/pool",
        "/pool/dataset",
        "/zfs/snapshot",
        "/disk",
        "/service",
        "/alert/list",
        "/replication",
        "/cloudsync",
        "/smart/test/results",
    }
)


def _seg(value: Any) -> str:
    """URL-encode one path segment (agent-supplied id) for safe interpolation.

    TrueNAS ids (datasets like ``tank/data``, snapshots like ``tank/data@snap1``)
    must be percent-encoded when placed in a URL path — this also prevents an
    id containing ``../`` or ``?`` from rewriting the request path.
    """
    return quote(str(value), safe="")


class TrueNASApiError(Exception):
    """A TrueNAS REST API call failed; carries a teaching message + status code."""

    def __init__(self, message: str, *, status_code: int | None = None, path: str = "") -> None:
        self.status_code = status_code
        self.path = path
        super().__init__(message)


class UnsupportedServerVersion(TrueNASApiError):  # noqa: N818 — teaching error, reads as a statement
    """This TrueNAS server cannot serve the REST API that truenas-aiops speaks.

    Subclasses :class:`TrueNASApiError` so every existing ``except
    TrueNASApiError`` handler (and the CLI's error translator) keeps working,
    while staying distinguishable — a bare 404 here was reported as "resource
    not found … the id may be stale", sending the operator to hunt a stale-id
    problem that does not exist when the real cause is that TrueNAS 26 removed
    the REST API wholesale.
    """


class NonJsonResponse(TrueNASApiError):  # noqa: N818 — teaching error, reads as a statement
    """A 2xx response whose body is not JSON — almost never the real API.

    Subclasses :class:`TrueNASApiError` so the CLI's error translator and every
    existing handler keep working. It exists because the alternative was worse:
    this used to be swallowed into an empty ``{}``, so a base_url pointing at
    the TrueNAS **web UI** (or a reverse proxy / captive portal / SSO login page
    answering 200 with HTML) made every single read return nothing — no pools,
    no disks, no alerts, no error. A completely misconfigured target rendered as
    a perfectly healthy, perfectly empty appliance. An empty answer must never
    be the way a wrong endpoint announces itself.
    """


def _non_json_message(base_url: str, path: str, body: str) -> str:
    """Explain a 2xx whose body is not JSON: usually a wrong base_url."""
    snippet = body[:120].strip().replace("\n", " ")
    looks_html = snippet[:200].lstrip().lower().startswith(("<!doctype", "<html"))
    hint = (
        "The body is HTML, which means this URL is serving a web page rather than the "
        "REST API — most often the TrueNAS web UI itself, or a reverse proxy / SSO "
        "login page in front of it. "
        if looks_html
        else "The body is not JSON, so this URL is not answering as the REST API. "
    )
    return (
        f"TrueNAS returned a success status for {path} but the body could not be parsed as "
        f"JSON. {hint}Check 'base_url' and 'api_path' in ~/.truenas-aiops/config.yaml — the "
        f"base URL must include the API base path (expected {base_url.rstrip('/')} to end in "
        f"/api/v2.0). This is reported rather than treated as an empty result on purpose: "
        f"silently returning nothing here would make a misconfigured target look like a "
        "healthy appliance with no pools, no disks and no alerts."
    )


def _looks_like_rest_removed(path: str) -> bool:
    """True when a 404 on ``path`` means the REST base path is gone, not the id."""
    return path.split("?", 1)[0].rstrip("/") in _ALWAYS_PRESENT_PATHS


def _rest_removed_message(base_url: str, path: str) -> str:
    """Explain a 404 on an endpoint that exists on every REST-capable TrueNAS."""
    return (
        f"The REST API at {base_url} returned 404 for {path} — an endpoint that exists on "
        f"every TrueNAS build still serving REST. The likely cause is that this server is "
        f"TrueNAS {REST_REMOVED_MAJOR} or newer, which REMOVED the REST API in favour of "
        f"JSON-RPC 2.0 over a WebSocket at {WEBSOCKET_API_PATH}; truenas-aiops speaks REST "
        f"only and cannot manage such a server. Check the version in the TrueNAS UI (System "
        f"→ Update). If it is 25.10.x or older, then REST is still there and the base path is "
        f"wrong instead — check 'api_path' in ~/.truenas-aiops/config.yaml (expected "
        f"/api/v2.0)."
    )


def _teaching_message(status: int, path: str, body: str) -> str:
    """Map a non-2xx status to an actionable, teaching error message."""
    snippet = body[:200].strip()
    if status in (401, 403):
        return (
            f"Authentication/authorization failed ({status}) on {path}. "
            f"Check the API key (Credentials → API Keys in the TrueNAS UI) and "
            f"that the account has permission for this resource. {snippet}"
        )
    if status == 404:
        return (
            f"Resource not found (404) on {path}. The id may be stale — list the "
            f"parent collection first to get a current id. {snippet}"
        )
    if status == 422:
        return (
            f"Validation error (422) on {path}. TrueNAS rejected the request body "
            f"— check required fields and value formats. {snippet}"
        )
    if status in (500, 502, 503, 504):
        return (
            f"TrueNAS server error ({status}) on {path}. The middleware may be "
            f"busy or restarting; retry shortly. {snippet}"
        )
    return f"TrueNAS API error ({status}) on {path}. {snippet}"


class TrueNASConnection:
    """A single authenticated session against one TrueNAS SCALE REST API target."""

    def __init__(self, target: TargetConfig, client: Any | None = None) -> None:
        self._target = target
        self._client = client or httpx.Client(
            base_url=target.base_url,
            verify=target.verify_ssl,
            timeout=_TIMEOUT,
            headers={
                "Authorization": f"Bearer {target.api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )

    @property
    def target(self) -> TargetConfig:
        return self._target

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Issue a request and return parsed JSON, translating errors centrally."""
        try:
            resp = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise TrueNASApiError(
                f"Could not reach TrueNAS at {self._target.base_url} "
                f"({method} {path}): {exc}. Check the host/port and that the "
                f"TrueNAS REST API is reachable.",
                path=path,
            ) from exc
        if resp.status_code == 404 and _looks_like_rest_removed(path):
            raise UnsupportedServerVersion(
                _rest_removed_message(self._target.base_url, path),
                status_code=404,
                path=path,
            )
        if not (200 <= resp.status_code < 300):
            raise TrueNASApiError(
                _teaching_message(resp.status_code, path, resp.text),
                status_code=resp.status_code,
                path=path,
            )
        read = method.upper() == "GET"
        if not resp.content and not read:
            return {}
        try:
            data = resp.json() if resp.content else None
        except (ValueError, RecursionError):
            if not read:
                raise httpx.RemoteProtocolError(
                    "Invalid write response. Verify the operation before retrying."
                ) from None
            raise NonJsonResponse(
                _non_json_message(self._target.base_url, path, resp.text),
                status_code=resp.status_code, path=path,
            ) from None
        if data is None and read:
            raise TrueNASApiError(
                "Expected JSON data, received an empty or null response.",
                status_code=resp.status_code, path=path,
            )
        return data

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Any:
        return self.request("DELETE", path, **kwargs)

    def close(self) -> None:
        self._client.close()


WS_PROBE_PATH = "/api/current"


def websocket_available(target: TargetConfig, timeout: float = 6.0) -> bool:
    """True when the appliance serves the JSON-RPC WebSocket at ``/api/current``.

    A cheap HTTP upgrade probe, not a login: it answers "does this appliance
    speak the API that survives TrueNAS 26" without spending a credential. Any
    failure is reported as *not available* rather than raised — the caller's
    fallback is REST, which is still correct on 25.10 and older.
    """
    import base64
    import os

    scheme = getattr(target, "scheme", "https")
    try:
        raw = socket.create_connection((target.host, target.port), timeout=timeout)
        if scheme == "https":
            ctx = ssl.create_default_context()
            if not target.verify_ssl:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            raw = ctx.wrap_socket(raw, server_hostname=target.host)
        key = base64.b64encode(os.urandom(16)).decode()
        raw.sendall(
            f"GET {WS_PROBE_PATH} HTTP/1.1\r\nHost: {target.host}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            .encode()
        )
        status = raw.recv(256).decode(errors="replace").splitlines()[0]
        raw.close()
        return "101" in status
    except Exception:  # noqa: BLE001 — a failed probe means "use REST", not a crash
        _log.debug("WebSocket probe against %s failed", target.host, exc_info=True)
        return False


def _open(target: TargetConfig) -> Any:
    """Build the connection this target's ``transport`` setting asks for."""
    from truenas_aiops.wsconnection import TrueNASWsConnection

    transport = getattr(target, "transport", "auto")
    if transport == "websocket":
        return TrueNASWsConnection(target)
    if transport == "rest":
        return TrueNASConnection(target)

    # auto: prefer the API that still exists on TrueNAS 26.
    #
    # The probe is retried once, and a fall-back to REST is WARNED about rather
    # than taken silently. Falling back is right for 25.10 and older, but on a
    # TrueNAS 26 appliance REST is gone entirely — so a single flaky probe (seen
    # against an appliance still warming up right after boot) would silently
    # turn a working target into "the REST API returned 404 for /system/info".
    # The operator needs to know a downgrade happened, and that pinning
    # `transport: websocket` is the fix.
    if websocket_available(target) or websocket_available(target):
        return TrueNASWsConnection(target)
    _log.warning(
        "No JSON-RPC WebSocket at %s on target %r, so REST is used. That is "
        "correct for TrueNAS 25.10 and older. If this appliance is 26 or newer "
        "the probe failed spuriously — REST is REMOVED there — so pin "
        "'transport: websocket' in config.yaml.",
        WS_PROBE_PATH, target.name,
    )
    return TrueNASConnection(target)


class ConnectionManager:
    """Manages connections to multiple TrueNAS targets with session reuse."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._connections: dict[str, TrueNASConnection] = {}
        _MANAGERS.add(self)

    @classmethod
    def from_config(cls, config: AppConfig | None = None) -> ConnectionManager:
        cfg = config or load_config()
        return cls(cfg)

    def connect(self, target_name: str | None = None) -> Any:
        """Connect to a target by name, or the default target.

        Returns whichever transport the target asks for. Both expose the same
        ``get``/``post``/``delete`` surface, so callers never branch on it.
        """
        target = (
            self._config.get_target(target_name)
            if target_name
            else self._config.default_target
        )
        cached = self._connections.get(target.name)
        if cached is not None:
            return cached
        conn = _open(target)
        self._connections[target.name] = conn
        return conn

    def disconnect(self, target_name: str) -> None:
        conn = self._connections.pop(target_name, None)
        if conn is not None:
            conn.close()

    def disconnect_all(self) -> None:
        for name in list(self._connections):
            self.disconnect(name)

    def list_targets(self) -> list[str]:
        return [t.name for t in self._config.targets]

    def list_connected(self) -> list[str]:
        return list(self._connections.keys())


# Every live ConnectionManager registers here so the atexit hook can close any
# cached httpx clients when the interpreter shuts down. The reference is strong
# on purpose: the CLI builds a manager, returns only the connection and drops the
# manager (cli/_common.get_connection), so a weak registry would collect it and
# leave the hook nothing to close. Today that only skips a local socket close —
# but it is the same silence that hides a missing server-side teardown.
_MANAGERS: set[ConnectionManager] = set()


def _close_all_managers() -> None:
    for mgr in list(_MANAGERS):
        try:
            mgr.disconnect_all()
        except Exception:  # noqa: BLE001 — exit-time cleanup must never raise
            pass


atexit.register(_close_all_managers)
