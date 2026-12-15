#!/usr/bin/env python3
import argparse
import asyncio
import contextlib
import importlib.util
import os
import secrets
import sys
from collections.abc import AsyncIterator
from typing import Any

try:
    import uvicorn
    from mcp.server import FastMCP
    from mcp.server.sse import SseServerTransport
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from mcp.server.websocket import websocket_server
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse, Response
    from starlette.routing import Mount, Route, WebSocketRoute
    from starlette.websockets import WebSocket
except ImportError as e:
    # Only claim "missing extra" when a top-level package really is
    # absent; otherwise surface the real failure (e.g. an incompatible
    # dependency version whose submodule moved).
    if any(
        importlib.util.find_spec(name) is None
        for name in ("mcp", "uvicorn", "starlette")
    ):
        raise SystemExit(
            "toa-mcp requires the 'mcp' extra dependencies. "
            "Install them with: pip install 'toa[mcp]'"
        ) from e
    raise

from toa import Toa
from toa.utils import URIHelper

_converter = Toa()
mcp = FastMCP("toa-mcp")

# Access policy for convert_to_html. Defaults permissive (trusted local
# stdio use); main() restricts both for network transports unless the
# corresponding --allow-* flags are given.
_ALLOW_LOCAL_PATHS = True
_ALLOW_PRIVATE_NETWORK = True


async def _check_uri_allowed(uri: str) -> None:
    """Enforce local-path / private-network policy for one tool call."""
    if not _ALLOW_LOCAL_PATHS and URIHelper.is_local(uri):
        raise PermissionError(
            f"Local file access is disabled for this transport: {uri!r} "
            "(restart with --allow-local-paths to enable)"
        )
    if not _ALLOW_PRIVATE_NETWORK and await asyncio.to_thread(
        URIHelper.is_private_network_uri, uri
    ):
        raise PermissionError(
            "Access to loopback/private/link-local network addresses is "
            f"disabled for this transport: {uri!r} "
            "(restart with --allow-private-network to enable)"
        )


class _TokenAuthMiddleware:
    """ASGI middleware requiring a bearer token / x-api-key header.

    ``/ping`` stays open for health checks. Applies to HTTP and
    WebSocket scopes, so SSE/streamable HTTP/WebSocket handshakes are
    all covered.
    """

    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket") and not str(
            scope.get("path", "")
        ).endswith("/ping"):
            headers = {
                key.decode("latin-1").lower(): value.decode("latin-1")
                for key, value in scope.get("headers", [])
            }
            provided = None
            auth = headers.get("authorization", "")
            if auth.lower().startswith("bearer "):
                provided = auth[7:].strip()
            if provided is None:
                provided = headers.get("x-api-key")
            if not provided or not secrets.compare_digest(provided, self.token):
                response = JSONResponse({"error": "unauthorized"}, status_code=401)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

@mcp.tool()
async def convert_to_html(uri: str) -> str:
    await _check_uri_allowed(uri)
    # aconvert fetches network transports natively async and runs the
    # CPU-bound converters in a worker thread, off the event loop.
    result = await _converter.aconvert(uri)
    return result.content

@mcp.tool()
async def convert_html2md(html_content: str) -> str:
    return Toa.html2md(html_content)


def main() -> None:
    """Start HTTP/SSE/STDIO server"""
    parser = argparse.ArgumentParser(
        prog="toa-mcp",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # web
  %(prog)s --transport http

  # web with token auth (or set TOA_MCP_TOKEN)
  %(prog)s --transport http --auth-token SECRET

  # stdio
  %(prog)s
            """,
    )

    parser.add_argument("--transport", default="stdio", choices=("http", "sse", "ws", "stdio"), help="The transport to use to run the service")
    parser.add_argument("--host", default="0.0.0.0", help="Which host to bind to - default is 0.0.0.0")
    parser.add_argument("--port", default=56156, help="Port to listen on")
    parser.add_argument("--auth-token", default=None, help="Bearer token required by HTTP/SSE/WS transports (or set TOA_MCP_TOKEN); /ping stays open")
    parser.add_argument("--allow-local-paths", action="store_true", help="Allow converting local file paths over network transports (default: denied)")
    parser.add_argument("--allow-private-network", action="store_true", help="Allow converting loopback/private/link-local network URIs over network transports (default: denied)")

    args = parser.parse_args()

    if str(args.transport).lower() in ("http", "sse", "ws"):
        global _ALLOW_LOCAL_PATHS, _ALLOW_PRIVATE_NETWORK
        _ALLOW_LOCAL_PATHS = args.allow_local_paths
        _ALLOW_PRIVATE_NETWORK = args.allow_private_network
        auth_token = args.auth_token or os.environ.get("TOA_MCP_TOKEN") or None

        mcp_server = mcp._mcp_server

        sse = SseServerTransport("/messages/")
        async def handle_sse(request: Request):
            async with sse.connect_sse(
                request.scope, request.receive, request._send
            ) as (read_stream, write_stream):
                await mcp_server.run(
                    read_stream, write_stream, mcp_server.create_initialization_options()
                )
            return Response()

        async def handle_ws(websocket: WebSocket):
            async with websocket_server(
                    websocket.scope, websocket.receive, websocket.send
            ) as (read_stream, write_stream):
                await mcp_server.run(
                    read_stream, write_stream, mcp_server.create_initialization_options()
                )

        session_manager = StreamableHTTPSessionManager(
            app=mcp_server,
            event_store=None,
            json_response=True,
            stateless=True,
        )

        @contextlib.asynccontextmanager
        async def lifespan(app: Starlette) -> AsyncIterator[None]:
            """Manage the lifecycle of the session manager; each request has a corresponding session."""
            async with session_manager.run():
                origin = get_origin(args.host, args.port)
                # stderr, never stdout: stdout is the MCP stdio channel.
                print(f"{'':=^60}", file=sys.stderr)
                print("   MCP Server is running", file=sys.stderr)
                print(file=sys.stderr)
                print(f"   - Streamable HTTP endpoint: {origin}/mcp", file=sys.stderr)
                print(f"   - Message endpoint: {origin}/messages/", file=sys.stderr)
                print(f"   - SSE endpoint: {origin}/sse", file=sys.stderr)
                print(f"   - WebSocket endpoint: {origin}/ws", file=sys.stderr)
                if auth_token:
                    print("   - Auth: bearer token required (except /ping)", file=sys.stderr)
                print(f"{'':=^60}", file=sys.stderr)
                yield
                print("MCP Server is closing...", file=sys.stderr)

        app: Any = Starlette(
            routes=[
                Route("/sse", endpoint=handle_sse, methods=["GET", "POST"]),
                Mount("/messages/", app=sse.handle_post_message),
                Mount("/mcp", app=session_manager.handle_request),
                WebSocketRoute("/ws", endpoint=handle_ws),
                Route(
                    "/ping",
                    endpoint=lambda request: Response("pong"),
                    methods=["GET", "POST"],
                ),
            ],
            lifespan=lifespan,
        )
        if auth_token:
            app = _TokenAuthMiddleware(app, auth_token)

        uvicorn.run(app, host=args.host, port=args.port)
    else:
        mcp.run()


def get_origin(host: str, port: int) -> str:
    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(host)

    if parsed.scheme:
        scheme = parsed.scheme
        netloc = parsed.netloc if parsed.netloc else parsed.path
    else:
        scheme = "https" if port == 443 else "http"
        netloc = host

    netloc = netloc.split(":")[0]

    return urlunparse((scheme, f"{netloc}:{port}", "", "", "", ""))


if __name__ == "__main__":
    main()
