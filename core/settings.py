"""Settings from config/settings.toml with default values.

The environment variables SUBAGENT_LLM_MODE, SUBAGENT_LLM_BASE_URL and SUBAGENT_UI_WINDOW override the file.
"""

from __future__ import annotations

import os
import platform
import tomllib
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field

from core.paths import paths


class AppSettings(BaseModel):
    title: str = "SubscriptionAgent"


class UISettings(BaseModel):
    window: Literal["auto", "native", "browser"] = "auto"
    width: int = 1100
    height: int = 820
    idle_shutdown_s: int = 20


class LLMSettings(BaseModel):
    """Two model roles:
    - model: the fast PIPELINE model - narrow tasks (classifying history, reading invoices, goal suggestions) and the
      reasoning inside the MCP tools the agent calls. "auto" = one size below the agent model.
    - agent_model: the AGENT model - plans the agent loop (which tool next, questions, final scenarios).
      "auto" = the largest Qwen 3.5 that fits the hardware.
    """

    mode: Literal["local", "external", "off"] = "local"
    base_url: str = ""
    model: str = "auto"
    agent_model: str = "auto"
    embed_model: str = "bge-m3"
    vision_model: str = "auto"
    num_ctx: int = 8192
    timeout_s: int = 300
    temperature: float = 0.0
    think: bool | None = False
    cache_responses: bool = True


class HistorySettings(BaseModel):
    since_days: int = 365
    rare_max_visits: int = 2
    billing_keywords: list[str] = Field(default_factory=lambda: [
        "account", "billing", "subscription", "membership", "manage", "payment", "plan",
        "my-account", "renew", "upgrade",
    ])


class DetectionSettings(BaseModel):
    max_llm_classifications: int = 25
    min_visits_unknown: int = 5
    max_questions: int = 15


class AnalysisSettings(BaseModel):
    cut_threshold: float = 0.35


class AgentSettings(BaseModel):
    """The agent loop that starts after the goal (agent/planner.py)."""

    max_steps: int = 12
    max_questions: int = 8        # ask_user: the agent defines 1..max_questions variables
    max_similarity: float = 0.75  # scenarios whose cancel lists overlap more (Jaccard) are "too similar"
    review_rounds: int = 2        # how many times a reviewed answer can go back to the agent for a fix
    web_search: bool = True
    # web_search may only read these hosts (plus the domains of the user's services from the catalog)
    allowed_sources: list[str] = Field(default_factory=lambda: ["pl.wikipedia.org", "en.wikipedia.org"])


class TermsSettings(BaseModel):
    fetch_online: bool = True
    chunk_chars: int = 900
    chunk_overlap: int = 150
    top_k: int = 3
    max_chunks: int = 8


class Settings(BaseModel):
    app: AppSettings = Field(default_factory=AppSettings)
    ui: UISettings = Field(default_factory=UISettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    history: HistorySettings = Field(default_factory=HistorySettings)
    detection: DetectionSettings = Field(default_factory=DetectionSettings)
    analysis: AnalysisSettings = Field(default_factory=AnalysisSettings)
    terms: TermsSettings = Field(default_factory=TermsSettings)
    agent: AgentSettings = Field(default_factory=AgentSettings)
    browsers: dict[str, dict[str, str]] = Field(default_factory=dict)

    def browsers_for_this_os(self) -> dict[str, str]:
        system = platform.system().lower()
        return self.browsers.get(system, {})


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    file = paths.config / "settings.toml"
    raw = tomllib.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    settings = Settings.model_validate(raw)

    if mode := os.environ.get("SUBAGENT_LLM_MODE"):
        settings.llm.mode = mode  # type: ignore[assignment]
    if base_url := os.environ.get("SUBAGENT_LLM_BASE_URL"):
        settings.llm.base_url = base_url
    if window := os.environ.get("SUBAGENT_UI_WINDOW"):
        settings.ui.window = window  # type: ignore[assignment]

    return settings
