"""Agent tests (offline): loop bounds and guards, the graph's relevance gate, the MCP server.

Run: python -m pytest tests/agent   (not part of the app's start-up selfcheck)
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("SUBAGENT_EMBEDDER", "hashing")

from agent import loop  # noqa: E402
from agent.case import Case  # noqa: E402
from agent.graph import TermsGraph  # noqa: E402
from agent.policy import RulePolicy  # noqa: E402
from agent.retrieval import HashingEmbedder, TermsIndex  # noqa: E402
from agent.schemas import Decision  # noqa: E402
from agent.toolbox import LocalToolbox  # noqa: E402
from agent.tracing import Tracer  # noqa: E402


@pytest.fixture(scope="module")
def toolbox() -> LocalToolbox:
    case = Case.from_file()
    return LocalToolbox(case, TermsIndex(case.terms, HashingEmbedder()))


def quiet() -> Tracer:
    return Tracer("test", enabled=False)


class Scripted:
    """A policy that replays fixed decisions - stands in for the model."""

    name = "scripted"

    def __init__(self, *decisions: Decision):
        self.decisions = list(decisions)
        self.seen: list = []

    def decide(self, question, history, steps_left):
        self.seen.append(list(history))
        return (self.decisions.pop(0) if self.decisions else Decision(tool="list_subscriptions")), {}


def test_loop_stops_at_the_step_budget(toolbox):
    endless = Scripted(*[Decision(tool="find_overlaps")] * 20)
    result = loop.run("anything", toolbox, endless, max_steps=4, tracer=quiet())
    assert result.status == "budget_exhausted" and result.steps == 4


def test_invalid_arguments_are_not_executed_and_come_back_as_an_observation(toolbox):
    policy = Scripted(Decision(tool="get_subscription", args={"nme": "TuneBox"}),
                      Decision(tool="get_subscription", args={"name": "TuneBox"}),
                      Decision(tool="refuse", args={"reason": "test over"}))
    loop.run("q", toolbox, policy, tracer=quiet())
    first = policy.seen[1][0][1]
    assert not first.ok and "Invalid arguments" in first.error
    second = policy.seen[2][1][1]
    assert second.ok and second.content["name"] == "TuneBox"


def test_duplicate_call_is_not_repeated(toolbox):
    policy = Scripted(Decision(tool="find_overlaps"), Decision(tool="find_overlaps"),
                      Decision(tool="refuse", args={"reason": "test over"}))
    loop.run("q", toolbox, policy, tracer=quiet())
    assert "Duplicate call" in policy.seen[2][1][1].error


def test_answer_with_an_invented_number_is_rejected(toolbox):
    policy = Scripted(Decision(tool="cost_summary", args={"names": ["CloudVault"]}),
                      Decision(tool="answer", args={"text": "You pay 120.00 PLN a year.", "citations": ["obs-1"]}),
                      Decision(tool="answer", args={"text": "You pay 99.00 PLN a year.", "citations": ["obs-1"]}))
    result = loop.run("How much is CloudVault?", toolbox, policy, tracer=quiet())
    assert result.status == "answered" and "99.00" in result.answer
    assert "120" in policy.seen[2][1][1].error


def test_tool_result_changes_the_next_step(toolbox):
    """An empty search makes the offline policy reformulate once and then refuse instead of answering."""
    result = loop.run("Does CloudVault charge a penalty for early cancellation?", toolbox, RulePolicy(), tracer=quiet())
    assert result.status == "refused"
    assert result.tools_used == ["list_subscriptions", "search_terms", "search_terms", "refuse"]


def test_graph_gate_refuses_instead_of_quoting_another_service(toolbox):
    question = "Does CloudVault charge a penalty for early cancellation?"
    naive = TermsGraph(toolbox, gate=False).ask(question)
    fixed = TermsGraph(toolbox, gate=True).ask(question)
    assert naive.status == "answered" and "CloudVault" not in naive.answer  # the documented failure
    assert fixed.status == "refused" and "rewrite" in fixed.tools_used


def test_graph_answers_from_the_right_service(toolbox):
    result = TermsGraph(toolbox).ask("How do I cancel CloudVault?")
    assert result.status == "answered" and "Settings > Plan > Cancel plan" in result.answer
    assert result.citations[0].startswith("terms:CloudVault")


def test_mcp_server_exposes_only_read_only_tools():
    from agent.mcp_client import McpToolbox

    with McpToolbox() as remote:
        assert sorted(remote.tools) == sorted(["list_subscriptions", "get_subscription", "cost_summary",
                                               "find_overlaps", "search_terms"])
        assert remote.call("get_subscription", {"name": "Disney+"})["found"] is False
        result = loop.run("How much do I spend per year on CloudVault?", remote, RulePolicy(), tracer=quiet())
    assert result.status == "answered" and "99.00" in result.answer
