"""Tests for MCP transport security controls."""

import asyncio

import pytest

from toa.utils import URIHelper

pytest.importorskip("mcp")


@pytest.fixture()
def mcp_module():
    import importlib

    return importlib.import_module("toa.__mcp__")


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("http://127.0.0.1:8000/doc.md", True),
        ("http://[::1]/doc.md", True),
        ("https://10.0.0.5/x.pdf", True),
        ("http://192.168.1.10/x", True),
        ("http://169.254.169.254/latest/meta-data/", True),
        ("ws://localhost:9000/ws", True),
        ("ftp://172.16.0.9/file.txt", True),
        ("https://8.8.8.8/doc.md", False),
        ("report.pdf", False),
        ("# just a string", False),
    ],
)
def test_is_private_network_uri(uri, expected):
    assert URIHelper.is_private_network_uri(uri) is expected


def test_local_paths_denied_when_disabled(mcp_module, monkeypatch):
    monkeypatch.setattr(mcp_module, "_ALLOW_LOCAL_PATHS", False)
    for uri in ("/etc/passwd", "report.pdf", "file:///etc/passwd"):
        with pytest.raises(PermissionError):
            asyncio.run(mcp_module._check_uri_allowed(uri))


def test_private_network_denied_when_disabled(mcp_module, monkeypatch):
    monkeypatch.setattr(mcp_module, "_ALLOW_PRIVATE_NETWORK", False)
    with pytest.raises(PermissionError):
        asyncio.run(mcp_module._check_uri_allowed("http://127.0.0.1:8000/x.md"))
    # Public addresses remain allowed (the check itself must not raise).
    asyncio.run(mcp_module._check_uri_allowed("https://8.8.8.8/x.md"))


def test_convert_tool_enforces_policy(mcp_module, monkeypatch):
    monkeypatch.setattr(mcp_module, "_ALLOW_LOCAL_PATHS", False)
    with pytest.raises(PermissionError):
        asyncio.run(mcp_module.convert_to_html("report.pdf"))


def test_allowed_by_default(mcp_module):
    # Import-time defaults stay permissive for trusted stdio use.
    assert mcp_module._ALLOW_LOCAL_PATHS is True
    assert mcp_module._ALLOW_PRIVATE_NETWORK is True


def test_token_middleware(mcp_module):
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    async def ok(request):
        return PlainTextResponse("ok")

    app = Starlette(
        routes=[Route("/mcp", ok), Route("/ping", lambda r: PlainTextResponse("pong"))]
    )
    protected = mcp_module._TokenAuthMiddleware(app, "s3cret")

    with TestClient(protected, raise_server_exceptions=False) as client:
        # No credentials -> 401
        assert client.get("/mcp").status_code == 401
        # Wrong bearer token -> 401
        assert client.get("/mcp", headers={"Authorization": "Bearer nope"}).status_code == 401
        # Correct bearer token -> 200
        assert client.get("/mcp", headers={"Authorization": "Bearer s3cret"}).status_code == 200
        # x-api-key header also accepted
        assert client.get("/mcp", headers={"x-api-key": "s3cret"}).status_code == 200
        # Health check stays open
        assert client.get("/ping").status_code == 200
