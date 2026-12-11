"""Report Agent: LLM writes the narrative; code computes scores and renders Markdown."""

import json
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from audit_agent.agents import prompts
from audit_agent.agents.base import structured_output
from audit_agent.agents.workers import collection_limitations
from audit_agent.graph.state import AgentStep, AuditState
from audit_agent.models import AuditReport, ReportNarrative
from audit_agent.reporting import (
    assessed_categories,
    compute_scores,
    render_markdown,
    sort_findings,
)


def data_sources(state: AuditState) -> list[str]:
    sources = []
    if state.page:
        sources.append(f"Website HTML ({state.page.final_url})")
    if state.business_profile and state.business_profile.source == "google_places":
        sources.append("Google Places API")  # mock profiles are never a data source
    sources += [f"Google PageSpeed Insights ({s})" for s in state.performance]
    sources += [f"Knowledge base: {s}" for s in state.kb_sources]
    return sources


def make_report_node(llm: BaseChatModel):
    async def report(state: AuditState) -> dict[str, Any]:
        findings = sort_findings(state.findings or [])
        profile = state.business_profile
        assessed = assessed_categories(
            has_page=state.page is not None,
            has_real_profile=profile is not None and profile.source != "mock" and profile.found,
            has_pagespeed=bool(state.performance),
            findings=findings,
        )
        overall, scores = compute_scores(findings, state.performance, assessed)
        limitations = collection_limitations(state)
        context = {
            "business": state.request.business_name,
            "url": str(state.request.url),
            "overall_score": overall,
            "scores": scores.model_dump(),
            "findings": [f.model_dump(mode="json") for f in findings],
            "strengths": state.strengths,
            "limitations": limitations,
            "analysis_ran": state.findings is not None,
        }
        narrative = await structured_output(
            llm,
            ReportNarrative,
            [
                SystemMessage(content=prompts.REPORT),
                HumanMessage(content=json.dumps(context, indent=1)),
            ],
        )
        audit = AuditReport(
            url=str(state.request.url),
            business_name=state.request.business_name,
            executive_summary=narrative.executive_summary,
            overall_score=overall,
            scores=scores,
            findings=findings,
            recommendations=narrative.recommendations,
            strengths=state.strengths,
            limitations=limitations,
            data_sources=data_sources(state),
        )
        audit.markdown = render_markdown(audit)
        return {
            "report": audit,
            "visits": {**state.visits, "report": state.visits.get("report", 0) + 1},
            "trace": [AgentStep(agent="report", action="write_report", detail=f"score={overall}")],
        }

    return report
