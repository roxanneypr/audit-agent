"""The shared, typed state that flows through the LangGraph graph."""

import operator
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from audit_agent.models import (
    AuditReport,
    AuditRequest,
    BusinessProfile,
    Finding,
    PageData,
    PageSpeedResult,
)

AgentName = Literal["scraper", "performance", "analyst", "report"]
WORKER_AGENTS: tuple[AgentName, ...] = ("scraper", "performance", "analyst", "report")


class AgentStep(BaseModel):
    """One entry in the execution trace (a routing decision or a tool call)."""

    agent: str
    action: str
    detail: str = ""
    ok: bool = True


class AuditState(BaseModel):
    request: AuditRequest

    # Collected data (written by worker agents)
    page: PageData | None = None
    business_profile: BusinessProfile | None = None
    performance: dict[str, PageSpeedResult] = Field(default_factory=dict)
    findings: list[Finding] | None = None  # None = analysis has not run yet
    strengths: list[str] = Field(default_factory=list)
    kb_sources: list[str] = Field(default_factory=list)
    report: AuditReport | None = None

    # Orchestration bookkeeping
    next_agent: AgentName | Literal["finish"] | None = None
    supervisor_steps: int = 0
    visits: dict[str, int] = Field(default_factory=dict)

    # Append-only logs (LangGraph merges these with operator.add)
    trace: Annotated[list[AgentStep], operator.add] = Field(default_factory=list)
    errors: Annotated[list[str], operator.add] = Field(default_factory=list)
