# Feedback — Designing AI Agents with LLMs and VLMs

Reviewed commit: `9bf84d2`

- Meeting 1: the program runs a fixed pipeline. Add a bounded loop where the model chooses the next tool and a tool result changes its next step.
- Meetings 2–4: add a local MCP server, a LangGraph workflow with FastEmbed retrieval, and a visual path where the model proposes a Pydantic-validated next action.
- Commit traces, fixed evaluation cases with results (at least 10 questions, 3 unanswerable) and one failure before and after a fix; your logs are currently not in the repository.
- Meeting 5: add an architecture and trust-boundary diagram, a report of at most two pages and a per-meeting deliverables index.
- Base the project on the course template and write the README, prompts and code in English; all project work must be in English.
- Add your full name and album number to the README.
