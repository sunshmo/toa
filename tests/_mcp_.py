async def with_sse():
    from mcp import ClientSession
    from mcp.client.sse import sse_client

    async with sse_client("http://localhost:56156/sse") as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            result = await session.initialize()

            result = await session.call_tool("convert_to_html", {"uri": "# hello \n world"})
            print(f"[sse] result: {result}")


async def with_http():
    import httpx

    async with httpx.AsyncClient(follow_redirects=True) as client:
        response = await client.post(
            "http://localhost:56156/mcp",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            json={
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {
                    "name": "convert_to_html",
                    "arguments": {
                        "uri": "/data/md.md"
                    }
                },
                "id": 2
            }
        )
        print("[http] result:", response.json())


async def with_stdio():
    from mcp import ClientSession, StdioServerParameters, stdio_client

    server_params = StdioServerParameters(
        command="docker",
        args=["run", "--rm", "-i", "-v", "./:/data", "sunshmo/toa:latest", "toa-mcp", "--transport", "stdio"],
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            result = await session.initialize()

            result = await session.call_tool("convert_to_html", {"uri": "/data/md.md"})
            print(f"[stdio] result: {result}")

            result = await session.call_tool("convert_html2md", {"html_content": "<h1>md.md</h1>"})
            print('[stdio] md result:', result)


if __name__ == "__main__":
    import asyncio

    asyncio.run(with_sse())
    asyncio.run(with_http())
    asyncio.run(with_stdio())
