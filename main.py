"""SubscriptionAgent - entry point.

main() starts the mechanisms in order:
    1. selfcheck (a test of every tool),
    2. Ollama and models - check them and, if missing, download them ("Preparing" screen with a progress bar),
    3. the Start / Demo screen, then the conversation.
pipeline() is the whole conversation. Up to the goal it is a fixed PIPELINE (history -> files -> manual -> summary ->
two goal suggestions) run by the fast pipeline model inside tools. From the goal on the AGENT loop takes over
(agent/planner.py): the agent model plans, the tools run through the MCP server (mcp_server/session_server.py). The demo version ("Demo" button) only swaps
the data sources - history, files and manual entries (demo/data.py); later stages are the same.

The NiceGUI native window starts with the "spawn" method and executes this file as __mp_main__ -
then only the window and taskbar icon is set (Windows).
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.paths import paths

if __name__ == "__mp_main__":
    from ui.window_icon import fix_window_icon_in_this_process

    fix_window_icon_in_this_process()

if TYPE_CHECKING:
    from core.storage import Storage
    from llm.runtime import LocalRuntime
    from ui.chat import Chat


@dataclass
class AppContext:
    runtime: LocalRuntime
    storage: Storage
    title: str
    disabled: dict[str, str] = field(default_factory=dict)


def visits_text(count: int) -> str:
    """1 visit, 3 visits, 1 234 visits."""
    number = f"{count:,}".replace(",", " ")
    return "1 visit" if count == 1 else f"{number} visits"


async def collect_history(chat: Chat, ctx: AppContext) -> list:
    """Browser history. First a list of browsers that export through an extension (Brave, Edge,
    Vivaldi; the default one is labelled and preselected). Reading the database files is the fallback - on request
    or when none of these browsers is installed."""
    from core.registry import tools
    from tools.scripts.history_export import installed_browsers

    options = installed_browsers() if tools.enabled("history_export") else []
    if options:
        chat.say("First I'll look through your browser history to find the services you pay for.")
        visits = await export_history(chat, options)
        if visits is not None:
            return (await tools.acall("usage_stats", visits=visits)).domains if visits else []
    return await read_history_files(chat, ask_first=not options)


async def export_history(chat: Chat, options: list) -> list | None:
    """Export through the extension. Returns visits, [] (skipped) or None (the user chose reading files)."""
    from core.registry import tools
    from core.settings import get_settings
    from tools.scripts.history_export import cancel, running_pids

    while True:
        action, name = await chat.choose_browser(options)
        if action == "skip":
            return []
        if action == "files":
            return None
        option = next(o for o in options if o.name == name)
        if running_pids(option.process):
            if await chat.choose(
                f"{name} is running. To load the exporter I need to close it and open it again. "
                "Open tabs will come back if your browser settings have \"Continue where you left off\" enabled.",
                {"close": f"Close {name} and continue", "back": "Back to the list"},
            ) == "back":
                continue
            await tools.acall("close_browsers", pids=running_pids(option.process))
            if running_pids(option.process):
                chat.notice(f"Could not close {name}. Close it manually and try again.", "warning")
                continue
        try:
            result, cancelled = await chat.wait_or_cancel(
                f"Opening {name}. In the new tab click **Allow and send** - the history will come back to the app.",
                tools.acall("history_export", browser=name, exe=option.exe), cancel)
        except Exception as error:
            chat.notice(f"Export from {name} failed: {error}", "error")
            continue
        if cancelled:
            continue
        if result.received:
            chat.say(f"I read the history:\n\n- {name}: {visits_text(len(result.visits))}")
            if not result.visits:
                chat.notice(f"The history was read, but there are no visits in the last {get_settings().history.since_days} days"
                            ".", "warning")
            return result.visits
        chat.notice(result.error or f"Could not get the history from {name}.", "warning")


async def read_history_files(chat: Chat, ask_first: bool = True) -> list:
    """Fallback: read the database files (also works while the browser is open). If a file is locked,
    the owning process is found through the Restart Manager and closed with consent. Report in logs/history_report.txt."""
    from core.registry import tools
    from tools.scripts.browser_history import outcome, report_text

    if ask_first and await chat.choose(
        "First I'll look through your browser history to find the services you pay for. I can read the history "
        "even while the browser is open. Closing it is only needed if the file is locked.",
        {"read": "Read history", "skip": "Skip history"},
    ) == "skip":
        return []

    attempt = 0
    while True:
        attempt += 1
        history = await tools.acall("browser_history")
        result = outcome(history)
        shown = [s for s in result.good if s.visits or not s.foreign]
        if shown:
            chat.say("I read the history:\n\n" + "\n".join(
                f"- {s.browser}: {visits_text(s.visits)}" + (f" (skipped damaged: {s.skipped})" if s.skipped else "")
                for s in shown))

        if result.locked and attempt <= 3:
            locked = result.locked
            pids = sorted({pid for s in locked for pid in s.locked_pids})
            from tools.scripts.running_browsers import PROCESSES

            owners = sorted({PROCESSES.get(name.lower().removesuffix(".exe"), name.removesuffix(".exe"))
                             for s in locked for name in s.locked_by})
            running = [] if pids else (await tools.acall("running_browsers")).running
            who = ", ".join(owners or running) or "browser"
            action = await chat.choose(
                f"I can't read the history of **{', '.join(s.browser for s in locked)}**. The file is held open by "
                f"**{who}** (it also runs in the background after its windows are closed). I can close it - the browser "
                "will restore open tabs on its next start.",
                {"close": f"Close {who} and try again", "continue": "Continue without them"},
            )
            if action == "close":
                closed = await tools.acall("close_browsers", pids=pids, browsers=None if pids else (running or None))
                if closed.still_running:
                    chat.notice("Still running: " + ", ".join(closed.still_running) + ". I'll try anyway.", "warning")
                continue

        if result.state == "none":
            chat.say("No browser history was found on this computer.")
        elif result.state in ("failed", "partial"):
            running = (await tools.acall("running_browsers")).running if tools.enabled("running_browsers") else None
            names = ", ".join(s.browser for s in result.failed)
            summary = (f"Could not read part of the history: {names}." if result.state == "partial" else
                       "Could not read the browser history.")
            chat.details(summary, "Details (you can copy and send them)", report_text(history, running))
            if result.state == "failed" and attempt <= 3:
                if await chat.choose("What should we do?", {"retry": "Try again",
                                                    "skip": "Continue without history"}) == "retry":
                    continue
        if result.good and not history.visits:
            chat.notice(f"The databases were read, but there are no visits in the last {history.since_days} days.", "warning")
        break

    if not history.visits:
        return []
    return (await tools.acall("usage_stats", visits=history.visits)).domains


async def demo_history(chat: Chat) -> list:
    """Demo version: sample visits (mock) instead of the browser history. The same tools are used afterwards."""
    import asyncio

    from core.registry import tools
    from demo import data

    await chat.choose(
        "First I'll look through your browser history to find the services you pay for. In the demo I'll load "
        "sample data - your browser is neither closed nor read.",
        {"mock": "Yes, load the data (mock)"},
    )
    chat.status("Loading sample history data…")
    visits = await asyncio.to_thread(data.history_visits)
    await asyncio.sleep(1)
    chat.status(None)
    chat.say(f"I read the history:\n\n- {data.BROWSER}: {visits_text(len(visits))}")
    return (await tools.acall("usage_stats", visits=visits)).domains


async def demo_files(chat: Chat) -> tuple[list, list[str]]:
    """Demo version: a sample bank statement (PDF scan) and a ready-made result of reading it (mock)."""
    import asyncio

    from demo import data

    await chat.choose(
        "Do you have PDF invoices, photos or screenshots (e.g. from your phone or Messenger) with subscription payments?",
        {"upload": "Yes, upload files (mock)"},
    )
    pages = await asyncio.to_thread(data.statement_pages)
    files = await chat.demo_upload(data.STATEMENT.name, pages)
    for page in range(1, data.STATEMENT_PAGES + 1):
        chat.status(f"Reading file 1/{len(files)}: {files[0]} - page {page}/{data.STATEMENT_PAGES}",
                    page / data.STATEMENT_PAGES)
        await asyncio.sleep(0.8)
    chat.status(None)
    found, warnings = data.statement_subscriptions()
    chat.say(f"Subscriptions read from the files: **{len(found)}**.")
    return found, warnings


async def collect_subscriptions(chat: Chat, ctx: AppContext, session: str, demo: bool = False) -> list:
    """Collecting: history -> files (PDF/images) -> manual (separate dialog) -> editable summary.
    demo: history and files are samples (mock) and the manual dialog has prefilled rows."""
    from core.registry import tools

    subscriptions = []

    usage = await (demo_history(chat) if demo else collect_history(chat, ctx))
    if usage:
        detection = await tools.acall("detect_subscriptions", usage=usage)
        subscriptions = list(detection.confirmed)
        chat.say("In your history I see: **" + ", ".join(s.name for s in subscriptions) + "**." if subscriptions
                 else "I found no services in your history that always require a subscription.")
        if detection.uncertain:
            subscriptions += await chat.checklist(detection.uncertain)
        for note in detection.notes:
            chat.notice(note)

    async def merge(new: list, origin: str, warnings: list[str] | None = None) -> None:
        nonlocal subscriptions
        if not new and not warnings:
            return
        merged = await tools.acall("merge_subscriptions", current=subscriptions, new=new) if new else None
        if merged is not None:
            subscriptions = merged.subscriptions
        changes = merged.changes if merged else []
        parts = []
        if merged and merged.merged:
            parts.append(f"completed {len(merged.merged)}")
        if merged and merged.added:
            parts.append(f"nowe: {len(merged.added)}")
        if warnings:
            parts.append(f"notes: {len(warnings)}")
        chat.changes_bar(f"{origin}: " + (", ".join(parts) or "no changes") + " - show details", changes, warnings)

    if demo:
        found, warnings = await demo_files(chat)
        await merge(found, "Changes from files", warnings)
    elif tools.enabled("invoice_reader") and await chat.choose(
        "Do you have PDF invoices, photos or screenshots (e.g. from your phone or Messenger) with subscription payments?",
        {"upload": "Yes, upload files", "skip": "No, skip"},
    ) == "upload":
        files = await chat.upload_files(ctx.storage.save_upload)
        found, warnings = [], []
        for number, path in enumerate(files, start=1):
            name = path.name.split("_", 2)[-1]
            chat.status(f"Reading file {number}/{len(files)}: {name}", number / len(files))
            read = await tools.acall("invoice_reader", path=str(path))
            found += read.subscriptions
            warnings += [w if name in w else f"{name}: {w}" for w in read.warnings]
        chat.status(None)
        if files:
            chat.say(f"Subscriptions read from the files: **{len(found)}**." if found
                     else "Could not read subscriptions from the files - you can add them manually.")
        await merge(found, "Changes from files", warnings)

    if demo:
        from demo import data

        await chat.choose("Do you want to add any subscriptions manually?", {"manual": "Yes, I'll add them manually"})
        await merge(await chat.manual_dialog(
            data.manual_rows(),
            note="Demo version: I prefilled sample subscriptions paid once a year - they are not on the statement "
                 "from the last 3 months. You can change them, remove them or add more."), "Added manually")
    elif await chat.choose("Do you want to add any subscriptions manually?",
                           {"manual": "Yes, I'll add them manually", "skip": "No, go to the summary"}) == "manual":
        await merge(await chat.manual_dialog(), "Added manually")

    chat.say("Here is the summary. Fill in missing amounts and correct anything that needs it.")
    while True:
        result = await chat.subscription_list(subscriptions)
        subscriptions = result.subscriptions
        if result.action == "next":
            break
        fixed = await tools.acall("apply_corrections", subscriptions=subscriptions, text=result.text)
        for warning in fixed.warnings:
            chat.notice(warning, "warning")
        subscriptions = fixed.subscriptions
    ctx.storage.checkpoint(session, "subscriptions", subscriptions)
    return subscriptions


GOAL_QUESTION = ("What do you want to achieve? Pick a suggestion or write it in your own words, e.g. \"get rid of "
                 "what overlaps, but without penalties\" or simply \"clean up\".")
TOOL_LABELS = {"list_subscriptions": "reading your list", "group_services": "grouping services by need",
               "compare_value": "comparing value", "search_terms": "searching the terms (RAG)",
               "web_search": "looking it up in allowed sources", "evaluate_scenario": "checking a scenario",
               "ask_user": "preparing questions", "finish": "proposing scenarios",
               "shortlist": "updating the shortlist", "draft_cancellation": "preparing a cancellation reminder"}


TOOL_ICONS = {"shortlist": "bookmark_add", "draft_cancellation": "edit_note", "list_subscriptions": "list", "group_services": "category", "compare_value": "balance",
              "search_terms": "manage_search", "web_search": "travel_explore", "evaluate_scenario": "calculate",
              "ask_user": "tune", "finish": "flag"}


class ChatAgentUI:
    """What the agent loop may do in the window: ask its variables (sliders) and report every step in ONE
    expandable panel (the header says what the agent is doing now)."""

    def __init__(self, chat: Chat, panel):
        self.chat = chat
        self.panel = panel
        self.entries: dict[int, object] = {}

    async def ask_variables(self, variables) -> dict[str, float]:
        from agent.planner import LEVELS
        from tools.scripts.preference_questions import Question

        self.panel.title(f"Agent · waiting for your answers ({len(variables)} questions)")
        return await self.chat.sliders([Question(key=v.key, question=v.question, help=v.help) for v in variables],
                                       LEVELS, title="The agent needs a few details (\"neutral\" changes nothing)")

    async def confirm_action(self, text: str) -> bool:
        self.panel.title("Agent · waiting for your confirmation")
        return await self.chat.confirm(text, yes="Allow", no="Don't allow")

    def step(self, number: int, decision) -> None:
        label = TOOL_LABELS.get(decision.tool, decision.tool)
        self.panel.title(f"Agent · step {number}: {label}…")
        self.entries[number] = self.panel.add(TOOL_ICONS.get(decision.tool, "bolt"),
                                              f"{number}. {label[:1].upper() + label[1:]}", decision.thought, "run")

    def observed(self, number: int, decision, observation, summary: str) -> None:
        entry = self.entries.get(number)
        if entry is None:
            return
        text = (decision.thought + " → " if decision.thought else "") + summary if summary else decision.thought
        entry.done(text, "ok" if observation.ok else "warn", None if observation.ok else "report")


def open_toolbox(folder):
    """The agent's tools through the MCP session server; the fast pipeline model serves their reasoning.
    If the server cannot start, the same tools run in-process (with a note in the log)."""
    from agent.app_tools import SessionToolbox
    from agent.mcp_client import McpToolbox
    from core.tracing import log_event
    from llm.client import get_client

    client = get_client()
    env = {"SUBAGENT_SESSION": str(folder),
           "SUBAGENT_LLM_BASE_URL": getattr(client, "base_url", "") if client else "",
           "SUBAGENT_PIPELINE_MODEL": client.model if client else "",
           "SUBAGENT_EMBED_MODEL": client.embed_model if client else ""}
    try:
        return McpToolbox(module="mcp_server.session_server", env=env)
    except Exception as error:  # noqa: BLE001
        log_event("mcp_session_failed", error=str(error))
        return SessionToolbox(folder)


class AgentSession:
    """Lives for the whole conversation: the RAG index being built, ONE MCP server process and the earlier runs
    (another goal after "Back to the goal" - the agent gets them as context)."""

    def __init__(self, folder, prepared):
        self.folder = folder
        self.prepared = prepared
        self.toolbox = None
        self.previous: list[dict] = []

    async def close(self) -> None:
        import asyncio

        if self.toolbox is not None:
            await asyncio.to_thread(self.toolbox.close)
            self.toolbox = None


async def run_agent(chat: Chat, agent: AgentSession, subscriptions: list, tiles: list):
    """From the goal on: goal (tile or own words) -> hard constraints (pipeline model) -> RAG ready -> agent loop
    with tools through MCP -> 1-3 scenarios checked by Python and reviewed against the goal."""
    import asyncio

    from agent import planner
    from agent.session import Constraints, set_goal
    from agent.tracing import Tracer
    from core.models import Preferences
    from core.registry import tools
    from core.settings import get_settings
    from llm.client import get_client

    reply = await chat.ask(GOAL_QUESTION, placeholder="Your goal…", tiles=[(t.title, t.goal) for t in tiles or []])
    panel = chat.agent_panel("Agent · understanding the goal…")
    names = [s.name for s in subscriptions]
    parsed = (await tools.acall("parse_preferences", text=reply.text, subscriptions=names,
                                defaults=Preferences(keep=[s.name for s in subscriptions if s.keep]))).preferences
    constraints = Constraints(keep=sorted(set(parsed.keep) | {s.name for s in subscriptions if s.keep}),
                              avoid_penalties=parsed.avoid_penalties)
    panel.add("flag", "Goal", f"{reply.text} - keep: {', '.join(constraints.keep) or 'nothing fixed'}; "
                              f"avoid penalties: {'yes' if constraints.avoid_penalties else 'no'}", "ok")
    entry = panel.add("database", "Knowledge base (RAG)", "building…", "run")
    panel.title("Agent · preparing the knowledge base (RAG)…")
    session = await agent.prepared
    session = set_goal(agent.folder, reply.text, constraints)
    entry.done(f"your {len(subscriptions)} subscriptions, their catalog entries and the terms of "
               f"{len(session.terms_found)} services ({session.embedder})")
    if agent.toolbox is None:
        entry = panel.add("hub", "MCP server", "starting…", "run")
        panel.title("Agent · starting the MCP server…")
        agent.toolbox = await asyncio.to_thread(open_toolbox, agent.folder)
        tools_list = getattr(agent.toolbox, "tools", None) or list(agent.toolbox.TOOLS)
        entry.done(f"{agent.toolbox.name}: {', '.join(tools_list)}")

    client = get_client()
    settings = get_settings().agent
    policy = (planner.AgentLLMPolicy(client, session, planner.RulePolicy(session), agent.previous)
              if client is not None and getattr(client, "agent_model", "") else planner.RulePolicy(session))
    panel.add("psychology", "Agent", f"{'model ' + client.agent_model if client else 'rules (no model)'}; tools' "
              f"reasoning: {'model ' + client.model if client else 'rules'}; up to {settings.max_steps} steps", "ok")
    result = await planner.run(session, agent.toolbox, policy, ChatAgentUI(chat, panel),
                               max_steps=settings.max_steps, tracer=Tracer("app"),
                               max_similarity=settings.max_similarity, review_rounds=settings.review_rounds,
                               session_folder=agent.folder)
    count = len(result.variants)
    panel.title(f"Agent · done in {result.steps} steps · {count} scenario{'s' if count > 1 else ''}"
                + (" · fallback" if result.status == "fallback" else ""))
    usage = result.usage
    panel.add("speed", "Usage", f"{usage.get('wall_ms', 0) / 1000:.1f} s; model calls: {usage.get('calls', 0)}, "
              f"tokens in/out: {usage.get('input_tokens', 0)}/{usage.get('output_tokens', 0)}; cost: "
              f"{usage.get('cost_usd', 0):.2f} USD (local model)", "ok")
    if result.note:
        panel.add("info", "Note", result.note, "warn")
    agent.previous.append({"goal": reply.text, "scenarios": [
        {"title": v.selection.title, "cancel": v.selection.cancel} for v in result.variants]})
    chat.variants(result.variants)
    chat.notice("The agent only recommends - it cancels nothing. Check the terms on the service before cancelling.")
    return result


async def pipeline(chat: Chat, ctx: AppContext) -> None:
    """Preparing -> Start/Demo screen -> conversation. From the demo you can restart the demo or switch
    to the full version without reloading the window."""
    await chat.preparing(ctx.runtime)
    mode = await chat.start_screen(ctx.title)
    while mode:
        mode = await conversation(chat, ctx, demo=mode == "demo")


async def conversation(chat: Chat, ctx: AppContext, demo: bool = False) -> str | None:
    """One conversation from greeting to result. Returns the mode of the next conversation in the same window ('demo' or
    'start') or None when the page is reloaded (full version: 'Start from scratch')."""
    from dataclasses import replace

    from nicegui import ui

    from core import tracing
    from core.registry import tools

    chat.set_demo(demo)
    if demo:
        from core.storage import Storage

        ctx = replace(ctx, storage=Storage(paths.cache_dir("demo") / "demo.db"))  # the demo does not write to data/
    session = ctx.storage.new_session()
    tracing.start_run(session)
    if demo:
        chat.say("Hi! This is the **demo version** - I'll show the whole flow on sample data (mock). The browser "
                 "history and the bank statement are made up; nothing is read from your computer. "
                 "The summary, the goal and the agent work the same as in the full version.")
    else:
        chat.say("Hi! I'll help you find your subscriptions and see where you can save. "
                 "Everything happens locally - your data never leaves this computer.")
    for name, reason in ctx.disabled.items():
        chat.notice(f"The \"{tools.get(name).label}\" feature is disabled - it failed the startup test ({reason}).",
                    "warning")
    for warning in ctx.runtime.warnings:
        chat.notice(warning, "warning")

    import asyncio

    from agent.session import prepare

    subscriptions = await collect_subscriptions(chat, ctx, session, demo)
    chat.table(await tools.acall("report", subscriptions=subscriptions))
    # RAG before the agent: the session index (subscriptions, catalog, terms) is built in the background
    folder = paths.cache_dir("demo" if demo else "sessions") / str(session)
    agent = AgentSession(folder, asyncio.ensure_future(asyncio.to_thread(prepare, subscriptions, folder, demo=demo)))
    tiles = []
    if tools.enabled("goal_suggestions"):
        chat.status("Preparing goal suggestions…")
        tiles = (await tools.acall("goal_suggestions", subscriptions=subscriptions)).tiles

    while True:
        result = await run_agent(chat, agent, subscriptions, tiles)
        ctx.storage.checkpoint(session, "result", [v.model_dump(mode="json") for v in result.variants])
        ctx.storage.finish(session)
        choice = await chat.restart_choice(demo)
        if choice == "restart":
            await agent.close()
            ui.navigate.reload()
            return None
        if choice in ("demo", "real"):
            await agent.close()
            chat.reset()
            return "demo" if choice == "demo" else "start"
        chat.say("Going back to the goal - the subscription list and the knowledge base stay unchanged.")


def diag_history() -> int:
    """History read diagnostics without a window: python main.py --diag-history"""
    from core.registry import tools
    from tools.scripts.browser_history import discover_sources, report_text

    sources, searched = discover_sources()
    print(f"History databases found: {len(sources)}")
    for source in sources:
        print(f"  {source.browser:30} {source.path}")
    running = tools.call("running_browsers")
    out = tools.call("browser_history")
    print()
    print(report_text(out, running.running))
    if out.visits:
        top = tools.call("usage_stats", visits=out.visits).domains[:15]
        print("Most visited:", ", ".join(f"{d.key} ({d.visits})" for d in top))
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SubscriptionAgent")
    parser.add_argument("--selfcheck-only", action="store_true", help="tool tests only, no window")
    parser.add_argument("--skip-selfcheck", action="store_true", help="skip the tool tests (developer mode)")
    parser.add_argument("--diag-history", action="store_true", help="browser history read diagnostics")
    parser.add_argument("--no-llm", action="store_true", help="without the language model (rules only)")
    parser.add_argument("--browser", action="store_true", help="browser instead of the native window")
    parser.add_argument("--headless", action="store_true", help="browser, without opening it automatically")
    parser.add_argument("--port", type=int, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.no_llm:
        os.environ["SUBAGENT_LLM_MODE"] = "off"
    paths.ensure()

    from core.selfcheck import run_selfcheck

    if args.selfcheck_only or args.diag_history:
        report = run_selfcheck()
        print(report.summary(), flush=True)
        if not report.ok:
            print("A critical tool failed its test - details in logs/selfcheck.log", file=sys.stderr)
            return 2
        return diag_history() if args.diag_history else 0

    from core.settings import get_settings
    from core.storage import Storage
    from llm.runtime import LocalRuntime

    settings = get_settings()
    runtime = LocalRuntime(settings.llm, with_selfcheck=not args.skip_selfcheck)
    ctx = AppContext(runtime=runtime, storage=Storage(), title=settings.app.title)

    def selfcheck(rt: LocalRuntime) -> bool:
        if args.skip_selfcheck:
            return True
        rt.set_step("selfcheck", "active", "checking…")
        report = run_selfcheck()
        print(report.summary(), flush=True)
        ctx.disabled = report.disabled
        if not report.ok:
            rt.fatal = "Critical tool test error: " + ", ".join(report.critical_failed)
            rt.set_step("selfcheck", "failed", "critical error")
            return False
        rt.set_step("selfcheck", "done", f"{len(report.passed)} tools OK"
                    + (f", disabled: {len(report.disabled)}" if report.disabled else ""))
        return True

    runtime.start_background(before=selfcheck)

    from core.system_stats import SystemMonitor

    monitor = SystemMonitor(lambda: runtime.base_url if runtime.state.value == "ready" else "")
    monitor.start()

    from ui.app import run_app

    run_app(
        lambda chat: pipeline(chat, ctx),
        title=settings.app.title,
        settings=settings.ui,
        browser=args.browser or args.headless,
        open_browser=not args.headless,
        port=args.port,
        on_ready=lambda chat: chat.attach_runtime(runtime, monitor),
        on_shutdown=runtime.stop,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
