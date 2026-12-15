"""Command line for the agent.

    python -m agent ask "Does TuneBox renew automatically?"                 # bounded loop, in-process tools
    python -m agent ask "How do I cancel CloudVault?" --tools mcp           # the same loop through the MCP server
    python -m agent ask "Does CloudVault charge a penalty?" --mode graph    # LangGraph + FastEmbed workflow
    python -m agent vision tests/eval/data/email_xbox.png                  # visual path: one validated next action

--offline skips the model (deterministic policy / OCR); --case points to another case JSON. Every run writes a
trace to traces/cli/ (or traces/vision/).
"""

from __future__ import annotations

import argparse
import json
import sys

from agent.llm import connect


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="answer a question about the subscriptions")
    ask.add_argument("question")
    ask.add_argument("--mode", choices=["loop", "graph"], default="loop")
    ask.add_argument("--tools", choices=["local", "mcp"], default="local")
    ask.add_argument("--max-steps", type=int, default=6)
    ask.add_argument("--case", default=None)
    vision = sub.add_parser("vision", help="propose the next action for an image")
    vision.add_argument("image")
    for p in (ask, vision):
        p.add_argument("--offline", action="store_true", help="no model: deterministic policy / OCR")
        p.add_argument("--base-url", default=None)
        p.add_argument("--model", default=None)
    args = parser.parse_args(argv)

    client = None if args.offline else connect(args.base_url, args.model)
    from agent.tracing import Tracer

    if args.command == "vision":
        from agent.vision import propose

        result = propose(args.image, client, Tracer("vision"))
        print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0

    from agent import loop
    from agent.case import Case
    from agent.toolbox import LocalToolbox

    case = Case.from_file(args.case)
    tracer = Tracer("cli")
    if args.mode == "graph":
        from agent.graph import TermsGraph

        result = TermsGraph(LocalToolbox(case), client, tracer).ask(args.question)
    elif args.tools == "mcp":
        from agent.mcp_client import McpToolbox

        with McpToolbox(args.case) as toolbox:
            result = loop.run(args.question, toolbox, loop.make_policy(client), max_steps=args.max_steps, tracer=tracer)
    else:
        result = loop.run(args.question, LocalToolbox(case), loop.make_policy(client), max_steps=args.max_steps,
                          tracer=tracer)
    print(json.dumps(result.model_dump(), indent=2, ensure_ascii=False))
    print(f"trace: {tracer.file.relative_to(tracer.file.parents[2])}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
