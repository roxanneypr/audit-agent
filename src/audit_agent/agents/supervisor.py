"""Supervisor: an LLM that routes work by calling one of several handoff tools."""

import logging
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from audit_agent.agents import prompts
from audit_agent.graph.state import WORKER_AGENTS, AgentStep, AuditState

HANDOFF_PREFIX = "transfer_to_"
logger = logging.getLogger(__name__)


def available_agents(state: AuditState, max_visits: int) -> list[str]:
    """Agents the supervisor may still route to. The report agent is always available."""
    return [a for a in WORKER_AGENTS if a == "report" or state.visits.get(a, 0) < max_visits]


def handoff_tools(agents: tuple[str, ...] | list[str] = WORKER_AGENTS) -> list[dict[str, Any]]:
    descriptions = {
        "scraper": "Fetch the website and the Google Business Profile.",
        "performance": "Run PageSpeed Insights / Core Web Vitals checks.",
        "analyst": "Analyze collected data against best practices and produce findings.",
        "report": "Write the final audit report. Use once findings exist (or data is final).",
    }
    return [
        {
            "type": "function",
            "function": {
                "name": f"{HANDOFF_PREFIX}{agent}",
                "description": descriptions[agent],
                "parameters": {
                    "type": "object",
                    "properties": {
                        "reason": {"type": "string", "description": "Why this agent is next."}
                    },
                    "required": ["reason"],
                },
            },
        }
        for agent in agents
    ]


def describe_progress(state: AuditState) -> str:
    req = state.request
    perf = (
        ", ".join(f"{s}={r.performance_score}" for s, r in state.performance.items())
        or "not collected"
    )
    lines = [
        f"Target URL: {req.url}",
        f"Business name: {req.business_name or 'not provided'}",
        f"Location: {req.location or 'not provided'}",
        "",
        "Progress:",
        f"- Website page data: {'collected' if state.page else 'not collected'}",
        "- Business profile: "
        + (
            f"collected (source={state.business_profile.source})"
            if state.business_profile
            else "not collected"
        ),
        f"- PageSpeed results: {perf}",
        "- Findings: "
        + ("not analyzed" if state.findings is None else f"{len(state.findings)} findings"),
        f"- Agent visits so far: {state.visits or 'none'}",
    ]
    if state.errors:
        lines += ["", "Errors so far:", *[f"- {e}" for e in state.errors[-5:]]]
    return "\n".join(lines)


def make_supervisor_node(llm: BaseChatModel, *, max_steps: int, max_visits: int = 2):
    async def supervisor(state: AuditState) -> dict[str, Any]:
        step = state.supervisor_steps + 1

        # Guardrail: bound the number of routing decisions so the graph always terminates.
        if state.supervisor_steps >= max_steps:
            nxt = "finish" if state.report else "report"
            return {
                "next_agent": nxt,
                "supervisor_steps": step,
                "trace": [AgentStep(agent="supervisor", action=f"route:{nxt}", detail="step cap")],
            }

        allowed = available_agents(state, max_visits)
        bound = llm.bind_tools(handoff_tools(allowed), tool_choice="any")
        ai = await bound.ainvoke(
            [
                SystemMessage(content=prompts.SUPERVISOR),
                HumanMessage(content=describe_progress(state)),
            ]
        )
        call = next((c for c in ai.tool_calls if c["name"].startswith(HANDOFF_PREFIX)), None)
        agent = call["name"].removeprefix(HANDOFF_PREFIX) if call else None
        if agent not in allowed:
            # The model did not pick a valid route; fall back to finishing with a report.
            agent = "report"
            reason = "no valid handoff returned; defaulting to report"
        else:
            reason = (call or {}).get("args", {}).get("reason", "")
        logger.info("[supervisor] step %d -> %s (%s)", step, agent, reason)
        return {
            "next_agent": agent,
            "supervisor_steps": step,
            "trace": [AgentStep(agent="supervisor", action=f"route:{agent}", detail=reason)],
        }

    return supervisor
