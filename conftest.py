"""Root conftest: makes the repo root importable by pytest
(so `from comfy_client import ...` works from tests/) and blocks real network
access.

Tests must never reach a live ComfyUI: queueing a prompt there costs GPU time
and discards whatever the user is working on. Everything that needs ComfyUI is
mocked (``httpx.MockTransport`` in ``tests/test_comfy_client.py``, monkeypatched
``ComfyClient`` methods in ``tests/test_server.py``), so a test that tries to
open a socket is a bug and fails loudly instead of generating an image.
"""

import socket

import pytest


@pytest.fixture(autouse=True)
def _forbid_network(monkeypatch):
    """Make any attempt to open a real connection fail immediately."""

    def _blocked(*args, **kwargs):
        raise RuntimeError(
            "network access is blocked in tests: no test may reach a real "
            "ComfyUI/HTTP endpoint (image generation is expensive). Mock the "
            "call instead — see tests/test_comfy_client.py (MockTransport) and "
            "tests/test_server.py (monkeypatched ComfyClient methods)."
        )

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    yield
