"""McpToolbox - the agent loop's tools reached through the local MCP server (stdio) instead of in-process.

The MCP session lives in a background event loop thread, so the synchronous agent loop can call
`toolbox.call(name, args)` exactly like the local toolbox. Used by `python -m agent ask --tools mcp`.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


class McpToolbox:
    name = "mcp-stdio"

    def __init__(self, case_path: str | None = None, module: str = "mcp_server.server",
                 env: dict[str, str] | None = None):
        """module: the server to start (mcp_server.server - the course case, mcp_server.session_server - the
        app's agent loop); env: extra environment for it (e.g. SUBAGENT_SESSION)."""
        full_env = dict(os.environ) | (env or {})
        if case_path:
            full_env["SUBAGENT_CASE"] = str(case_path)
        self._params = StdioServerParameters(command=sys.executable, args=["-m", module],
                                             cwd=str(ROOT), env=full_env)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self.session: ClientSession | None = None
        self._closing: asyncio.Event | None = None
        ready = asyncio.run_coroutine_threadsafe(self._ready(), self._loop)
        self._task = asyncio.run_coroutine_threadsafe(self._main(), self._loop)
        self.tools: list[str] = ready.result(timeout=120)

    def _run(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(timeout=120)

    async def _ready(self) -> list[str]:
        self._ready_future = asyncio.get_running_loop().create_future()
        return await self._ready_future

    async def _main(self) -> None:
        """Opens and closes the stdio transport and the session in ONE task (anyio cancel scopes require it)."""
        while not hasattr(self, "_ready_future"):
            await asyncio.sleep(0)
        self._closing = asyncio.Event()
        try:
            async with stdio_client(self._params) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                self.session = session
                listed = await session.list_tools()
                self._ready_future.set_result([tool.name for tool in listed.tools])
                await self._closing.wait()
        except BaseException as error:  # noqa: BLE001
            if not self._ready_future.done():
                self._ready_future.set_exception(error)
            raise

    async def _call(self, tool: str, args: dict[str, Any]) -> Any:
        result = await self.session.call_tool(tool, args)
        if result.is_error if hasattr(result, "is_error") else getattr(result, "isError", False):
            raise RuntimeError(" ".join(getattr(c, "text", "") for c in result.content))
        structured = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
        if structured is not None:
            return structured.get("result", structured) if isinstance(structured, dict) and set(structured) == {"result"} else structured
        text = "".join(getattr(c, "text", "") for c in result.content)
        return json.loads(text) if text else None

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        if tool not in self.tools:
            raise ValueError(f"The MCP server has no tool {tool!r}.")
        return self._run(self._call(tool, args))

    def close(self) -> None:
        if self._closing is not None:
            self._loop.call_soon_threadsafe(self._closing.set)
            try:
                self._task.result(timeout=30)
            except Exception:  # noqa: BLE001 - the server process is gone either way
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)

    def __enter__(self) -> McpToolbox:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
