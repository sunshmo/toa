#!/usr/bin/env python3
import argparse
import asyncio
import contextlib
import sys
from collections.abc import AsyncIterator

try:
    import uvicorn
    from mcp.server import FastMCP
    from mcp.server.sse import SseServerTransport
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from mcp.server.websocket import websocket_server
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Mount, Route, WebSocketRoute
    from starlette.websockets import WebSocket
except ImportError as e:
    raise SystemExit(
        "toa-mcp requires the 'mcp' extra dependencies. "
        "Install them with: pip install 'toa[mcp]'"
    ) from e

from toa import Toa

_converter = Toa()
mcp = FastMCP("toa-mcp")

@mcp.tool()
async def convert_to_html(uri: str) -> str:
    # Conversion is synchronous and CPU/IO blocking; keep it off the
    # event loop so concurrent MCP clients are not stalled by one call.
    result = await asyncio.to_thread(_converter.convert, uri)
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

  # stdio
  %(prog)s
            """,
    )

    parser.add_argument("--transport", default="stdio", choices=("http", "sse", "ws", "stdio"), help="The transport to use to run the service")
    parser.add_argument("--host", default="0.0.0.0", help="Which host to bind to - default is 0.0.0.0")
    parser.add_argument("--port", default=56156, help="Port to listen on")

    args = parser.parse_args()

    if str(args.transport).lower() in ("http", "sse", "ws"):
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
                print(f"{'':=^60}", file=sys.stderr)
                yield
                print("MCP Server is closing...", file=sys.stderr)

        app = Starlette(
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
