"""The app's agent loop (agent/planner.py) over a session (agent/session.py) with tools through MCP.

Run: python -m pytest tests/agent/test_app_agent.py   (offline: hashing embedder, no model)
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import date
from decimal import Decimal

import pytest

os.environ.setdefault("SUBAGENT_EMBEDDER", "hashing")

from agent import planner  # noqa: E402
from agent.tracing import Tracer  # noqa: E402,F401
from agent.app_tools import SessionToolbox, ToolInputError  # noqa: E402
from agent.session import Constraints, prepare, set_goal  # noqa: E402
from core.models import Subscription, UsageSummary  # noqa: E402
from llm.client import set_client  # noqa: E402


def sub(name, price, active=None, last=None, sid=None, keep=False, contract="monthly", period="monthly"):
    usage = UsageSummary(last_used=date(2026, 12, 1), active_days_90=active, days_since_last_use=last) \
        if active is not None else None
    return Subscription(name=name, price=Decimal(price), service_id=sid, usage=usage, keep=keep, contract=contract,
                        period=period, source="history")


SUBS = [
    sub("Netflix", "67.00", 58, 1, "netflix"),
    sub("HBO Max", "44.99", 24, 4, "hbo_max"),
    sub("Disney+", "37.99", 2, 41, "disney_plus"),
    sub("Spotify", "37.99", 80, 0, "spotify"),
    sub("Tidal", "29.99", 3, 63, "tidal"),
    sub("NordVPN", "199.00", None, None, "nordvpn", period="yearly"),
]


@pytest.fixture()
def folder(tmp_path):
    set_client(None)
    folder = tmp_path / "session"
    prepare(SUBS, folder, fetch_online=False)
    set_goal(folder, "Cut the services I do not use", Constraints(keep=[], avoid_penalties=True))
    return folder


class FakeUI:
    def __init__(self, value: float = 0.5):
        self.asked = []
        self.value = value

    async def ask_variables(self, variables):
        self.asked.append(variables)
        return {v.key: self.value for v in variables}

    def step(self, number, decision):
        pass

    def observed(self, number, decision, observation, summary):
        self.summaries = getattr(self, "summaries", []) + [summary]

    allow = True
    confirmations = 0

    async def confirm_action(self, text):
        self.confirmations += 1
        return self.allow


def test_session_index_has_subscriptions_and_catalog(folder):
    box = SessionToolbox(folder)
    kinds = {d.kind for d in box.index.docs}
    assert {"subscription", "catalog"} <= kinds
    hits = box.search_terms("music streaming", service="Spotify")["hits"]
    assert hits and all(h["service"] == "Spotify" for h in hits)


def test_compare_value_ranks_by_cost_per_active_day(folder):
    out = SessionToolbox(folder).compare_value(["Netflix", "HBO Max", "Disney+"])
    rows = {r["name"]: r for r in out["services"]}
    assert rows["Netflix"]["cost_per_active_day_pln"] == "3.47"   # 67.00 * 3 / 58
    assert rows["Disney+"]["cost_per_active_day_pln"] == "56.99"  # 37.99 * 3 / 2
    assert out["lowest_coefficient"] == "Netflix" and out["highest_coefficient"] == "Disney+"
    assert any(p["plan"] == "Standard" for p in rows["Netflix"]["offer"]["cheaper_plans"])


def test_group_services_without_model_uses_catalog_categories(folder):
    groups = SessionToolbox(folder).group_services()
    assert groups["source"] == "catalog-categories"
    needs = {g["need"]: set(g["members"]) for g in groups["groups"]}
    assert needs["video"] == {"Netflix", "HBO Max", "Disney+"} and needs["music"] == {"Spotify", "Tidal"}


def test_evaluate_scenario_money_and_rules(folder):
    box = SessionToolbox(folder)
    out = box.evaluate_scenario(["disney+", "Tidal"])
    assert out["cancel"] == ["Disney+", "Tidal"] and out["monthly_savings_pln"] == "67.98" and out["ok"]
    assert {o["need"] for o in out["overlaps_left"]} == {"video"}
    assert not box.evaluate_scenario([])["ok"]
    with pytest.raises(ToolInputError):
        box.evaluate_scenario(["Disney Plus Ultra"])


def test_protected_service_is_a_violation(tmp_path):
    folder = tmp_path / "s"
    prepare(SUBS, folder, fetch_online=False)
    set_goal(folder, "x", Constraints(keep=["Netflix"]))
    out = SessionToolbox(folder).evaluate_scenario(["Netflix"])
    assert not out["ok"] and "Netflix cannot be cancelled" in out["violations"][0]


def _history_with(folder, *cancels):
    box = SessionToolbox(folder)
    history = []
    for number, cancel in enumerate(cancels, start=1):
        decision = planner.PlanDecision(tool="evaluate_scenario", args={"cancel": cancel})
        history.append((decision, planner.Observation(id=f"obs-{number}", tool="evaluate_scenario", ok=True,
                                                      content=box.evaluate_scenario(cancel))))
    return history


def finish(*scenarios):
    return planner.FinishArgs(scenarios=[planner.ScenarioProposal(**s) for s in scenarios])


NAMES = [s.name for s in SUBS]


def scenario(title, cancel, reason="Reaches the goal.", why=True):
    return {"title": title, "cancel": cancel, "keep": [n for n in NAMES if n not in cancel], "reason": reason,
            "why": {n: f"{n} is not needed for the goal." for n in cancel} if why else {}}


def test_finish_rejects_scenarios_that_cancel_the_same(folder):
    history = _history_with(folder, ["Disney+"])
    problems, _ = planner.validate_finish(finish(scenario("Plan A", ["Disney+"]), scenario("Plan B", ["Disney+"])),
                                          NAMES, history, "goal")
    assert any("exactly the same services" in p for p in problems)


def test_finish_requires_full_coverage_evaluation_and_grounded_numbers(folder):
    history = _history_with(folder, ["Disney+"])
    bad_cover = {"title": "Plan A", "cancel": ["Disney+"], "keep": ["Netflix"], "reason": "Short reason here.",
                 "why": {"Disney+": "Rarely used."}}
    problems, _ = planner.validate_finish(finish(bad_cover), NAMES, history, "goal")
    assert any("every subscription must be in cancel or keep" in p for p in problems)
    problems, _ = planner.validate_finish(finish(scenario("Plan B", ["Tidal"])), NAMES, history, "goal")
    assert any("call evaluate_scenario" in p for p in problems)
    problems, _ = planner.validate_finish(finish(scenario("Plan C", ["Disney+"], "Saves 999 PLN a month.")), NAMES,
                                          history, "goal")
    assert any("numbers not found" in p for p in problems)


def test_finish_accepts_distinct_evaluated_scenarios(folder):
    history = _history_with(folder, ["Disney+"], ["Disney+", "Tidal"])
    problems, accepted = planner.validate_finish(
        finish(scenario("Careful", ["Disney+"], "Saves 37.99 PLN per month."),
               scenario("Bolder", ["Disney+", "Tidal"], "Saves 67.98 PLN per month.")), NAMES, history, "goal")
    assert problems == [] and len(accepted) == 2


def test_rule_agent_end_to_end_in_process(folder):
    from agent.session import SessionData

    session = SessionData.load(folder)
    ui = FakeUI()
    run = asyncio.run(planner.run(session, SessionToolbox(folder), planner.RulePolicy(session), ui))
    assert run.status == "finished" and 1 <= len(run.variants) <= 3
    cancels = [frozenset(v.selection.cancel) for v in run.variants]
    assert len(set(cancels)) == len(cancels)
    assert ui.asked and 1 <= len(ui.asked[0]) <= 5
    for variant in run.variants:
        assert set(variant.selection.cancel) | set(variant.selection.keep) == set(NAMES)
        assert variant.selection.monthly_savings > 0


def test_rule_agent_through_the_mcp_session_server(folder):
    from agent.mcp_client import McpToolbox
    from agent.session import SessionData

    session = SessionData.load(folder)
    with McpToolbox(module="mcp_server.session_server",
                    env={"SUBAGENT_SESSION": str(folder), "SUBAGENT_EMBEDDER": "hashing"}) as box:
        assert set(SessionToolbox.TOOLS) <= set(box.tools)
        run = asyncio.run(planner.run(session, box, planner.RulePolicy(session), FakeUI()))
    assert run.status == "finished" and run.variants


class ScriptedClient:
    """Plays a fixed list of agent decisions (as the agent model would return them)."""

    agent_model = "scripted-agent"
    model = "scripted-pipeline"
    embed_model = ""

    def __init__(self, decisions):
        self.decisions = list(decisions)
        self.seen = []

    def chat(self, messages, *, schema=None, model=None, task="", max_tokens=None, images=None):
        self.seen.append((model, json.loads(messages[-1]["content"]) if messages[-1]["role"] == "user" else None))
        return json.dumps(self.decisions.pop(0))


def test_llm_agent_defines_its_own_variables_and_fixes_a_rejected_finish(folder):
    from agent.session import SessionData

    session = SessionData.load(folder)
    duplicate = [scenario("Plan A", ["Disney+"]), scenario("Plan B", ["Disney+"])]
    client = ScriptedClient([
        {"thought": "start", "tool": "list_subscriptions", "args": {}},
        {"thought": "goal is vague", "tool": "ask_user", "args": {"questions": [
            {"key": "keep_one_video", "question": "Keep only one video platform?", "help": "High: one stays."},
            {"key": "music_matters", "question": "Is music important to you?", "help": "High: keep music."}]}},
        {"thought": "check", "tool": "evaluate_scenario", "args": {"cancel": ["Disney+"]}},
        {"thought": "done", "tool": "finish", "args": {"scenarios": duplicate}},
        {"thought": "second option", "tool": "evaluate_scenario", "args": {"cancel": ["Disney+", "HBO Max"]}},
        {"thought": "done", "tool": "finish", "args": {"scenarios": [
            scenario("Careful", ["Disney+"]), scenario("One video service", ["Disney+", "HBO Max"])]}},
    ])
    ui = FakeUI(1.0)
    run = asyncio.run(planner.run(session, SessionToolbox(folder),
                                  planner.AgentLLMPolicy(client, session, planner.RulePolicy(session)), ui))
    assert [v.key for v in ui.asked[0]] == ["keep_one_video", "music_matters"]
    assert run.answers["keep_one_video"]["label"] == "mostly"
    assert run.status == "finished" and [v.selection.title for v in run.variants] == ["Careful", "One video service"]
    assert any("rejected" in line for line in run.log)
    assert all(model == "scripted-agent" for model, _ in client.seen)


def test_agent_may_ask_only_once(folder):
    from agent.session import SessionData

    session = SessionData.load(folder)
    ask = {"thought": "ask", "tool": "ask_user", "args": {"questions": [
        {"key": "focus", "question": "Should I focus on unused services?", "help": "High: yes."}]}}
    client = ScriptedClient([ask, ask, {"thought": "check", "tool": "evaluate_scenario", "args": {"cancel": ["Tidal"]}},
                             {"thought": "done", "tool": "finish", "args": {"scenarios": [scenario("Tidal", ["Tidal"])]}}])
    ui = FakeUI()
    run = asyncio.run(planner.run(session, SessionToolbox(folder),
                                  planner.AgentLLMPolicy(client, session, planner.RulePolicy(session)), ui))
    assert len(ui.asked) == 1 and any("already asked" in line for line in run.log)


def test_model_roles_resolve_to_a_fast_pipeline_model():
    from core.settings import LLMSettings
    from llm.models import Hardware, resolve

    big = resolve(LLMSettings(), Hardware(ram_gb=32, vram_gb=12))
    assert (big.agent_model, big.model, big.vision_model) == ("qwen3.5:9b", "qwen3.5:4b", "qwen3.5:9b")
    small = resolve(LLMSettings(), Hardware(ram_gb=8, vram_gb=0))
    assert small.agent_model == small.model == "qwen3.5:2b"


def test_finish_rejects_too_similar_scenarios_and_missing_why(folder):
    history = _history_with(folder, ["Disney+", "Tidal", "HBO Max", "Spotify"], ["Disney+", "Tidal", "HBO Max"])
    problems, _ = planner.validate_finish(
        finish(scenario("Plan A", ["Disney+", "Tidal", "HBO Max", "Spotify"]),
               scenario("Plan B", ["Disney+", "Tidal", "HBO Max"])), NAMES, history, "goal", max_similarity=0.75)
    assert any("too similar" in p for p in problems)
    problems, _ = planner.validate_finish(finish(scenario("Plan C", ["Disney+", "Tidal", "HBO Max"], why=False)),
                                          NAMES, history, "goal")
    assert any("give a short 'why'" in p for p in problems)


def test_ask_user_allows_up_to_eight_variables():
    questions = [{"key": f"v{i}", "question": f"Question number {i}?", "help": "High: yes."} for i in range(8)]
    assert len(planner.AskUserArgs(questions=questions).questions) == 8
    with pytest.raises(Exception):
        planner.AskUserArgs(questions=questions + [{"key": "v9", "question": "One more question?", "help": "x"}])


def test_review_sends_the_answer_back_and_the_agent_fixes_it(tmp_path):
    from agent.session import SessionData

    folder = tmp_path / "s"
    prepare(SUBS, folder, fetch_online=False)
    set_goal(folder, "I want to keep only one platform for each purpose", Constraints())
    session = SessionData.load(folder)
    client = ScriptedClient([
        {"thought": "check", "tool": "evaluate_scenario", "args": {"cancel": ["Disney+"]}},
        {"thought": "done", "tool": "finish", "args": {"scenarios": [scenario("Careful", ["Disney+"])]}},
        {"thought": "fix overlaps", "tool": "evaluate_scenario", "args": {"cancel": ["Disney+", "HBO Max", "Tidal"]}},
        {"thought": "done", "tool": "finish", "args": {"scenarios": [
            scenario("One per need", ["Disney+", "HBO Max", "Tidal"])]}},
    ])
    ui = FakeUI()
    run = asyncio.run(planner.run(session, SessionToolbox(folder),
                                  planner.AgentLLMPolicy(client, session, planner.RulePolicy(session)), ui))
    assert any("Review 1/2" in line for line in run.log)
    assert [v.selection.title for v in run.variants] == ["One per need"]
    assert run.variants[0].verification.ok and "Netflix" in run.variants[0].selection.keep
    assert run.variants[0].selection.decisions[2].reason.startswith("Disney+ is not needed")


def test_previous_runs_are_passed_to_the_agent(folder):
    from agent.session import SessionData

    session = SessionData.load(folder)
    previous = [{"goal": "earlier goal", "scenarios": [{"title": "X", "cancel": ["Tidal"]}]}]
    client = ScriptedClient([{"thought": "check", "tool": "evaluate_scenario", "args": {"cancel": ["Tidal"]}},
                             {"thought": "done", "tool": "finish", "args": {"scenarios": [scenario("Tidal out", ["Tidal"])]}}])
    asyncio.run(planner.run(session, SessionToolbox(folder),
                            planner.AgentLLMPolicy(client, session, planner.RulePolicy(session), previous), FakeUI()))
    assert client.seen[0][1]["previous_runs"] == previous


def test_shortlist_is_a_reversible_write_with_statuses(folder):
    box = SessionToolbox(folder)
    assert box.shortlist("Tidal")["status"] == "added"
    assert box.shortlist("tidal")["status"] == "already_exists"
    assert box.shortlist("Netflux")["status"] == "not_found"
    assert box.list_subscriptions()["subscriptions"][4]["shortlisted"] is True
    assert box.shortlist("Tidal", "remove")["status"] == "removed"
    assert box.shortlist("Tidal", "remove")["status"] == "not_found"


def test_sensitive_tool_needs_the_apps_confirmation(folder):
    box = SessionToolbox(folder)
    assert box.draft_cancellation("Tidal")["status"] == "confirmation_required"
    assert box.draft_cancellation("Tidal", confirmation="made-up-by-the-model")["status"] == "confirmation_required"
    with pytest.raises(Exception):
        planner.DraftArgs(name="Tidal", confirmation="x")   # the model cannot even pass a confirmation


def _drafting_client():
    return ScriptedClient([
        {"thought": "the goal asks for help", "tool": "draft_cancellation", "args": {"name": "Tidal"}},
        {"thought": "check", "tool": "evaluate_scenario", "args": {"cancel": ["Tidal"]}},
        {"thought": "done", "tool": "finish", "args": {"scenarios": [scenario("Tidal out", ["Tidal"])]}},
    ])


def test_sensitive_action_runs_only_after_the_user_allows_it(folder):
    from agent.session import SessionData

    session = SessionData.load(folder)
    ui = FakeUI()
    ui.allow = True
    tracer = Tracer("test", enabled=False)
    run = asyncio.run(planner.run(session, SessionToolbox(folder),
                                  planner.AgentLLMPolicy(_drafting_client(), session, planner.RulePolicy(session)), ui,
                                  tracer=tracer, session_folder=folder))
    assert ui.confirmations == 1 and any("drafted: Tidal" in x for x in ui.summaries)
    drafts = json.loads((folder / "drafts.json").read_text())
    assert drafts[0]["name"] == "Tidal" and "nothing was cancelled" in drafts[0]["note"]
    assert json.loads((folder / "confirmations.json").read_text()) == {}  # one-time token consumed
    assert run.usage["input_tokens"] == 0 and run.usage["cost_usd"] == 0.0 and "wall_ms" in run.usage
    end = [e for e in tracer.events if e["event"] == "run_end"][0]
    assert "usage_total" in end


def test_declined_sensitive_action_is_not_executed(folder):
    from agent.session import SessionData

    session = SessionData.load(folder)
    ui = FakeUI()
    ui.allow = False
    asyncio.run(planner.run(session, SessionToolbox(folder),
                            planner.AgentLLMPolicy(_drafting_client(), session, planner.RulePolicy(session)), ui,
                            session_folder=folder))
    assert any("declined_by_user" in x for x in ui.summaries) and not (folder / "drafts.json").exists()


def test_graph_asks_when_the_question_names_no_subscription():
    from agent.case import Case
    from agent.graph import TermsGraph
    from agent.retrieval import HashingEmbedder, TermsIndex
    from agent.toolbox import LocalToolbox

    case = Case.from_file()
    result = TermsGraph(LocalToolbox(case, TermsIndex(case.terms, HashingEmbedder()))).ask(
        "Is there a penalty for cancelling early?")
    assert result.status == "needs_clarification" and "Which subscription" in result.answer
    assert result.tools_used == ["classify", "clarify"]
