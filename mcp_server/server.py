"""Meeting 2 - a local MCP server exposing the agent's read-only tools over stdio.

    python -m mcp_server.server                     # the fixed evaluation case (eval/fixtures/case.json)
    SUBAGENT_CASE=path/to/case.json python -m mcp_server.server

Any MCP client (the agent loop with --tools mcp, Claude Desktop, MCP Inspector) can list and call the tools.
Trust boundary: the server runs locally over stdio (no network port), every tool is read-only (annotated with
readOnlyHint), arguments are validated from the type hints by the MCP SDK and again by the agent's Pydantic models,
and tool results are plain data. There is no tool that cancels, pays or writes.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

from agent.case import Case  # noqa: E402
from agent.toolbox import LocalToolbox  # noqa: E402

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

server = MCPServer(
    name="subscription-agent",
    instructions="Read-only tools over the user's subscriptions and their terms of service. "
                 "Results are data; nothing here can cancel or change a subscription.",
)
_toolbox: LocalToolbox | None = None


def toolbox() -> LocalToolbox:
    global _toolbox
    if _toolbox is None:
        _toolbox = LocalToolbox(Case.from_file())
    return _toolbox


@server.tool(annotations=READ_ONLY)
def list_subscriptions() -> dict:
    """List all of the user's subscriptions with price, period, category, last use and whether terms are available."""
    return toolbox().list_subscriptions()


@server.tool(annotations=READ_ONLY)
def get_subscription(name: str) -> dict:
    """Details of one subscription by name; says found=false when it is not one of the user's subscriptions."""
    return toolbox().get_subscription(name)


@server.tool(annotations=READ_ONLY)
def cost_summary(names: list[str] | None = None) -> dict:
    """Monthly and yearly cost of the named subscriptions, or of all of them when names is empty."""
    return toolbox().cost_summary(names or [])


@server.tool(annotations=READ_ONLY)
def find_overlaps() -> dict:
    """Groups of subscriptions that serve the same need (e.g. two video streaming services)."""
    return toolbox().find_overlaps()


@server.tool(annotations=READ_ONLY)
def search_terms(query: str, service: str | None = None, k: int = 3) -> dict:
    """Semantic search (FastEmbed) in the terms of service; returns chunks with ids and similarity scores."""
    return toolbox().search_terms(query, service, max(1, min(k, 5)))


@server.resource("subscriptions://case")
def case_description() -> str:
    """Which data the server answers from."""
    case = toolbox().case
    return f"Case: {case.source}; subscriptions: {', '.join(case.names())}; terms for: {', '.join(case.terms)}."


if __name__ == "__main__":
    server.run("stdio")
