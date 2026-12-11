"""Scraper, Performance and Analyst agents: each runs its own LLM tool-calling loop."""

import json
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import BaseTool

from audit_agent.agents import prompts
from audit_agent.agents.base import run_tool_loop, structured_output
from audit_agent.graph.state import AuditState
from audit_agent.models import AnalysisResult


def _visit(state: AuditState, agent: str) -> dict[str, int]:
    return {**state.visits, agent: state.visits.get(agent, 0) + 1}


def make_scraper_node(llm: BaseChatModel, tools: list[BaseTool], *, max_iterations: int):
    async def scraper(state: AuditState) -> dict[str, Any]:
        req = state.request
        task = (
            f"Website: {req.url}\n"
            f"Business name: {req.business_name or 'unknown'}\n"
            f"Location: {req.location or 'unknown'}"
        )
        loop = await run_tool_loop(
            llm,
            tools,
            [SystemMessage(content=prompts.SCRAPER), HumanMessage(content=task)],
            agent_name="scraper",
            max_iterations=max_iterations,
        )
        update: dict[str, Any] = {
            "visits": _visit(state, "scraper"),
            "trace": loop.trace,
            "errors": loop.errors,
        }
        if pages := loop.outputs("fetch_page"):
            update["page"] = pages[0]  # the first page fetched is the target URL
        if profiles := loop.outputs("get_business_profile"):
            update["business_profile"] = profiles[-1]
        return update

    return scraper


def make_performance_node(llm: BaseChatModel, tools: list[BaseTool], *, max_iterations: int):
    async def performance(state: AuditState) -> dict[str, Any]:
        loop = await run_tool_loop(
            llm,
            tools,
            [
                SystemMessage(content=prompts.PERFORMANCE),
                HumanMessage(
                    content=f"Website: {state.page.final_url if state.page else state.request.url}"
                ),
            ],
            agent_name="performance",
            max_iterations=max_iterations,
        )
        results = dict(state.performance)
        for result in loop.outputs("check_page_speed"):
            results[result.strategy] = result
        return {
            "performance": results,
            "visits": _visit(state, "performance"),
            "trace": loop.trace,
            "errors": loop.errors,
        }

    return performance


def collection_limitations(state: AuditState) -> list[str]:
    """What could not be collected, derived from state (not from the LLM)."""
    limits: list[str] = []
    if state.page is None:
        reasons = [e for e in state.errors if e.startswith("fetch_page")]
        reason = reasons[0].split(": ", 2)[-1] if reasons else "the page was not fetched"
        limits.append(
            f"On-page SEO, contact details and calls to action were not checked: {reason}"
        )
    profile = state.business_profile
    if profile is None or profile.source == "mock":
        why = (
            "Google Places API key not configured"
            if profile is not None or state.request.business_name
            else "no business name was provided"
        )
        limits.append(f"Google Business Profile was not checked: {why}.")
    elif not profile.found:
        limits.append("No Google Business Profile matched the business name and location.")
    if not state.performance:
        limits.append("Page speed / Core Web Vitals were not measured.")
    return limits


def collected_data_json(state: AuditState) -> str:
    profile = state.business_profile
    real_profile = profile is not None and profile.source != "mock"
    data = {
        "request": state.request.model_dump(mode="json"),
        "page": state.page.model_dump(mode="json", exclude_none=True) if state.page else None,
        # Placeholder (mock) data is never shown to the analyst.
        "business_profile": profile.model_dump(mode="json", exclude_none=True)
        if real_profile
        else None,
        "pagespeed": {
            k: v.model_dump(mode="json", exclude_none=True) for k, v in state.performance.items()
        },
        "NOT_AVAILABLE_do_not_create_findings_about_these": collection_limitations(state),
    }
    return json.dumps(data, indent=1)


def make_analyst_node(llm: BaseChatModel, tools: list[BaseTool], *, max_iterations: int):
    async def analyst(state: AuditState) -> dict[str, Any]:
        loop = await run_tool_loop(
            llm,
            tools,
            [
                SystemMessage(content=prompts.ANALYST),
                HumanMessage(
                    content=f"Collected data:\n```json\n{collected_data_json(state)}\n```"
                ),
            ],
            agent_name="analyst",
            max_iterations=max_iterations,
        )
        result = await structured_output(
            llm, AnalysisResult, loop.messages, instruction=prompts.ANALYST_FINALIZE
        )
        sources = sorted(
            {chunk.source for chunks in loop.outputs("search_best_practices") for chunk in chunks}
        )
        return {
            "findings": result.findings,
            "strengths": result.strengths,
            "kb_sources": sources,
            "visits": _visit(state, "analyst"),
            "trace": loop.trace,
            "errors": loop.errors,
        }

    return analyst
