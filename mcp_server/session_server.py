"""MCP server of the app's agent loop: the tools over the user's session (stdio, read-only).

    SUBAGENT_SESSION=cache/sessions/<id> python -m mcp_server.session_server

The agent loop in the app (agent/planner.py) starts this process and calls every analysis tool through it.
The reasoning that the tools need (grouping services by need) is done here by the fast PIPELINE model - the
agent model only plans. The app passes the model server and model names through the environment:
SUBAGENT_LLM_BASE_URL, SUBAGENT_PIPELINE_MODEL, SUBAGENT_EMBED_MODEL (no URL = no model: rules and catalog only).

Trust boundary: no network port; read-only tools (readOnlyHint), one reversible write (shortlist) and one sensitive
mock action (draft_cancellation) that needs the app-recorded user confirmation; web_search reads only allowed hosts.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

from agent.app_tools import SessionToolbox  # noqa: E402

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
WEB = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

server = MCPServer(
    name="subscription-session",
    instructions="Read-only analysis tools over the user's subscriptions for one session. Results are data; "
                 "nothing here can cancel, pay or change a subscription.",
)
_toolbox: SessionToolbox | None = None


def connect_pipeline_model() -> None:
    """The fast pipeline model for the tools' reasoning (same Ollama server as the app)."""
    url = os.environ.get("SUBAGENT_LLM_BASE_URL", "")
    model = os.environ.get("SUBAGENT_PIPELINE_MODEL", "")
    if not url or not model:
        return
    from core.settings import get_settings
    from llm.client import OllamaClient, set_client

    settings = get_settings().llm.model_copy(update={
        "model": model, "agent_model": model, "vision_model": "",
        "embed_model": os.environ.get("SUBAGENT_EMBED_MODEL", "")})
    client = OllamaClient(url, settings)
    client._known.update({m if ":" in m else f"{m}:latest" for m in (model, settings.embed_model) if m})
    set_client(client)


def toolbox() -> SessionToolbox:
    global _toolbox
    if _toolbox is None:
        _toolbox = SessionToolbox(Path(os.environ["SUBAGENT_SESSION"]))
    return _toolbox


@server.tool(annotations=READ_ONLY)
def list_subscriptions() -> dict:
    """The user's subscriptions: monthly price in PLN, plan, contract, categories, usage, protected ones, the goal."""
    return toolbox().list_subscriptions()


@server.tool(annotations=READ_ONLY)
def group_services() -> dict:
    """Which subscriptions replace each other (the same need). Judged by the fast pipeline model;
    without it by the catalog categories."""
    return toolbox().group_services()


@server.tool(annotations=READ_ONLY)
def compare_value(names: list[str]) -> dict:
    """Compare up to 10 subscriptions: price, use, PLN per active day (lower = better value), cheaper plans and
    what the platform offers. Ranked from the best value."""
    return toolbox().compare_value(names)


@server.tool(annotations=READ_ONLY)
def search_terms(query: str, service: str | None = None, k: int = 3) -> dict:
    """Semantic search (RAG) in the session index: terms of service, catalog entries and the user's records."""
    return toolbox().search_terms(query, service, k)


@server.tool(annotations=WEB)
def web_search(query: str, service: str | None = None) -> dict:
    """Read-only lookup in allowed sources only: Wikipedia and the subscription's own website from the catalog."""
    return toolbox().web_search(query, service)


@server.tool(annotations=READ_ONLY)
def evaluate_scenario(cancel: list[str]) -> dict:
    """Check a proposed change: savings, what stays, violated rules (protected services, penalties) and
    remaining overlaps. Every scenario must pass this before it can be proposed."""
    return toolbox().evaluate_scenario(cancel)


@server.tool(annotations=WRITE)
def shortlist(name: str, action: str = "add") -> dict:
    """Reversible write: add / remove a subscription on the session's list of cancellation candidates.
    Statuses: added, removed, already_exists, not_found."""
    return toolbox().shortlist(name, action)


@server.tool(annotations=WRITE)
def draft_cancellation(name: str, confirmation: str | None = None) -> dict:
    """SENSITIVE (mock): prepare a cancellation reminder - nothing is sent or cancelled. Returns
    confirmation_required until the app has recorded the user's confirmation."""
    return toolbox().draft_cancellation(name, confirmation)


@server.tool(annotations=READ_ONLY)
def review_scenarios(scenarios: list[dict], answers: dict[str, str] | None = None) -> dict:
    """Called by the agent loop after Python accepted the answer: does each scenario reach the user's goal?
    Rules plus the fast pipeline model; returns problems for the agent to fix."""
    return toolbox().review_scenarios(scenarios, answers)


if __name__ == "__main__":
    connect_pipeline_model()
    server.run()
