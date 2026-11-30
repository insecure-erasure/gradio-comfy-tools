"""The suite must be unable to reach a real ComfyUI (generation is expensive).

`conftest.py` blocks socket connections for every test; these tests pin that
behaviour so it cannot silently regress. All addresses used here are in
TEST-NET-1 (192.0.2.0/24, RFC 5737): reserved and non-routable, so even if the
guard were removed nothing real would be contacted.
"""

import socket

import httpx
import pytest


def test_socket_connections_are_blocked():
    with pytest.raises(RuntimeError, match="network access is blocked"):
        socket.create_connection(("192.0.2.1", 80), timeout=0.1)


def test_raw_socket_connect_is_blocked():
    sock = socket.socket()
    try:
        with pytest.raises(RuntimeError, match="network access is blocked"):
            sock.connect(("192.0.2.1", 80))
    finally:
        sock.close()


def test_httpx_requests_are_blocked():
    with pytest.raises((RuntimeError, httpx.TransportError)) as exc:
        httpx.get("http://192.0.2.1/prompt", timeout=0.1)
    assert "network access is blocked" in str(exc.value)


def test_mocked_transports_still_work():
    """Mocking is the supported path: no socket, no block."""
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True}))
    with httpx.Client(transport=transport) as client:
        assert client.get("http://192.0.2.1/").json() == {"ok": True}
