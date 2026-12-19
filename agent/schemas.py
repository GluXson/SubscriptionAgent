"""Pydantic schemas shared by the agent loop, the LangGraph workflow, the MCP server and the visual path.

Everything the model proposes is parsed into one of these models before Python acts on it. A proposal that does not
validate is never executed: the validation error is fed back to the model as the next observation.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

ToolName = Literal["list_subscriptions", "get_subscription", "cost_summary", "find_overlaps", "search_terms",
                   "answer", "refuse"]
TERMINAL = ("answer", "refuse")


# --- tool arguments (one model per tool; the loop validates Decision.args against it) ---

class NoArgs(BaseModel):
    model_config = {"extra": "forbid"}


class GetSubscriptionArgs(BaseModel):
    model_config = {"extra": "forbid"}
    name: str = Field(min_length=1, max_length=60, description="Subscription name as shown by list_subscriptions")


class CostSummaryArgs(BaseModel):
    model_config = {"extra": "forbid"}
    names: list[str] = Field(default_factory=list, description="Subscription names; empty = all subscriptions")


class SearchTermsArgs(BaseModel):
    model_config = {"extra": "forbid"}
    query: str = Field(min_length=3, max_length=200, description="What to look for in the terms of service")
    service: str | None = Field(default=None, max_length=60, description="Limit the search to one subscription")
    k: int = Field(default=3, ge=1, le=5)


class AnswerArgs(BaseModel):
    model_config = {"extra": "forbid"}
    text: str = Field(min_length=3, max_length=800, description="The final answer for the user")
    citations: list[str] = Field(default_factory=list, description="Observation ids (obs-N) or chunk ids used")


class RefuseArgs(BaseModel):
    model_config = {"extra": "forbid"}
    reason: str = Field(min_length=3, max_length=300, description="Why the question cannot be answered from the data")


TOOL_ARGS: dict[str, type[BaseModel]] = {
    "list_subscriptions": NoArgs,
    "get_subscription": GetSubscriptionArgs,
    "cost_summary": CostSummaryArgs,
    "find_overlaps": NoArgs,
    "search_terms": SearchTermsArgs,
    "answer": AnswerArgs,
    "refuse": RefuseArgs,
}


class Decision(BaseModel):
    """One step of the agent loop as proposed by the policy (the model or the offline rules)."""

    thought: str = Field(default="", max_length=400, description="One short sentence: why this tool now")
    tool: ToolName
    args: dict[str, Any] = Field(default_factory=dict)


# --- tool results ---

class SubscriptionView(BaseModel):
    name: str
    price: Decimal | None
    currency: str
    period: Literal["monthly", "yearly"]
    monthly_price: Decimal | None
    category: str = ""
    plan: str | None = None
    contract: str = "unknown"
    last_used: str | None = None
    days_since_last_use: int | None = None
    has_terms: bool = False


class Chunk(BaseModel):
    id: str
    service: str
    text: str
    score: float = 0.0


class Observation(BaseModel):
    id: str
    tool: str
    ok: bool
    content: Any
    error: str | None = None


# --- final results ---

class AgentResult(BaseModel):
    question: str
    status: Literal["answered", "refused", "budget_exhausted", "needs_clarification"]
    answer: str
    citations: list[str] = Field(default_factory=list)
    steps: int = 0
    tools_used: list[str] = Field(default_factory=list)
    backend: str = ""
    run_id: str = ""


# --- visual path: the model proposes ONE next action for an image (Meeting 4) ---

class AddSubscription(BaseModel):
    action: Literal["add_subscription"]
    service: str = Field(min_length=1, max_length=60)
    amount: Decimal = Field(gt=0, lt=100_000)
    currency: Literal["PLN", "EUR", "USD", "GBP"]
    period: Literal["monthly", "yearly", "unknown"]
    evidence: str = Field(min_length=3, max_length=200, description="Text copied verbatim from the image with the amount")


class AskUser(BaseModel):
    action: Literal["ask_user"]
    question: str = Field(min_length=5, max_length=200)


class Ignore(BaseModel):
    action: Literal["ignore"]
    reason: str = Field(min_length=3, max_length=200)


class NextAction(BaseModel):
    """The whole action space of the visual path. There is deliberately no 'cancel' or 'pay' action."""

    proposal: Annotated[AddSubscription | AskUser | Ignore, Field(discriminator="action")]
    confidence: float = Field(default=0.5, ge=0, le=1)
