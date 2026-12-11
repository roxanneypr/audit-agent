"""End-to-end graph tests with a scripted LLM and fake tools (no network, no API keys)."""

import json

import pytest
from langchain_core.tools import tool

from audit_agent.graph.builder import AuditRunError, build_graph, run_audit
from audit_agent.models import AuditRequest, BusinessProfile, PageData, PageSpeedResult
from audit_agent.rag.retriever import KBChunk
from audit_agent.tools import Toolkit
from audit_agent.tools.business_profile import mock_business_profile
from tests.fakes import ScriptedChatModel, ai_calls, ai_text, tool_call

URL = "https://smith.example/"

FINDINGS = {
    "findings": [
        {
            "title": "No click-to-call link",
            "category": "conversion",
            "severity": "high",
            "evidence": "No tel: link found among 0 CTAs.",
            "recommendation": "Add a tappable phone number in the header.",
            "kb_sources": ["conversion_cta_best_practices.md"],
        },
        {
            "title": "Slow mobile LCP",
            "category": "performance",
            "severity": "medium",
            "evidence": "Mobile LCP is 4,100 ms (good is <= 2,500 ms).",
            "recommendation": "Compress and preload the hero image.",
            "kb_sources": ["page_speed_core_web_vitals.md"],
        },
    ]
}
NARRATIVE = {
    "executive_summary": "The site loads slowly on mobile and makes it hard to call.",
    "recommendations": [
        {
            "priority": 1,
            "action": "Add click-to-call",
            "expected_impact": "More calls",
            "effort": "low",
        },
        {
            "priority": 2,
            "action": "Optimize images",
            "expected_impact": "Faster LCP",
            "effort": "medium",
        },
    ],
}


class Recorder:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []


def make_toolkit(recorder: Recorder, *, fail_fetch: bool = False) -> Toolkit:
    @tool
    async def fetch_page(url: str) -> PageData:
        """Fetch a page."""
        recorder.calls.append(("fetch_page", {"url": url}))
        if fail_fetch:
            raise ConnectionError("connection refused")
        return PageData(url=url, final_url=url, status_code=200, is_https=True, title="Smith")

    @tool
    async def get_business_profile(name: str, location: str | None = None) -> BusinessProfile:
        """Look up a business."""
        recorder.calls.append(("get_business_profile", {"name": name, "location": location}))
        return mock_business_profile(name, location)

    @tool
    async def check_page_speed(url: str, strategy: str = "mobile") -> PageSpeedResult:
        """Run PageSpeed."""
        recorder.calls.append(("check_page_speed", {"url": url, "strategy": strategy}))
        return PageSpeedResult(
            url=url, strategy=strategy, performance_score=40 if strategy == "mobile" else 80
        )

    @tool
    async def search_best_practices(query: str) -> list[KBChunk]:
        """Search the knowledge base."""
        recorder.calls.append(("search_best_practices", {"query": query}))
        return [
            KBChunk(
                source="conversion_cta_best_practices.md",
                section="Click-to-call",
                content="Use tel: links.",
            )
        ]

    return Toolkit(
        scraper=[fetch_page, get_business_profile],
        performance=[check_page_speed],
        analyst=[search_best_practices],
    )


def full_run_script() -> list:
    return [
        # supervisor -> scraper
        ai_calls(tool_call("transfer_to_scraper", reason="need site data")),
        # scraper decides to call both tools in parallel, then summarizes
        ai_calls(
            tool_call("fetch_page", url=URL),
            tool_call("get_business_profile", name="Smith Plumbing", location="Austin, TX"),
        ),
        ai_text("Fetched the homepage and the business profile."),
        # supervisor -> performance
        ai_calls(tool_call("transfer_to_performance", reason="need speed data")),
        ai_calls(
            tool_call("check_page_speed", url=URL, strategy="mobile"),
            tool_call("check_page_speed", url=URL, strategy="desktop"),
        ),
        ai_text("Mobile 40, desktop 80."),
        # supervisor -> analyst
        ai_calls(tool_call("transfer_to_analyst", reason="data collected")),
        ai_calls(tool_call("search_best_practices", query="click to call")),
        ai_text("Found two issues."),
        ai_calls(tool_call("AnalysisResult", **FINDINGS)),  # forced structured output
        # supervisor -> report
        ai_calls(tool_call("transfer_to_report", reason="findings ready")),
        ai_calls(tool_call("ReportNarrative", **NARRATIVE)),
    ]


async def test_full_audit_flow(settings):
    llm = ScriptedChatModel(responses=full_run_script())
    recorder = Recorder()
    graph = build_graph(llm, settings=settings, toolkit=make_toolkit(recorder))

    state = await run_audit(
        graph, AuditRequest(url=URL, business_name="Smith Plumbing", location="Austin, TX")
    )

    assert llm.responses == [], "every scripted LLM turn should be consumed"

    # Tools ran with exactly the arguments the LLM chose
    assert recorder.calls == [
        ("fetch_page", {"url": URL}),
        ("get_business_profile", {"name": "Smith Plumbing", "location": "Austin, TX"}),
        ("check_page_speed", {"url": URL, "strategy": "mobile"}),
        ("check_page_speed", {"url": URL, "strategy": "desktop"}),
        ("search_best_practices", {"query": "click to call"}),
    ]

    # Tool outputs landed in the typed state
    assert state.page.title == "Smith"
    assert state.business_profile.source == "mock"
    assert set(state.performance) == {"mobile", "desktop"}
    assert len(state.findings) == 2
    assert state.kb_sources == ["conversion_cta_best_practices.md"]
    assert state.visits == {"scraper": 1, "performance": 1, "analyst": 1, "report": 1}
    assert state.errors == []

    routes = [s.action for s in state.trace if s.agent == "supervisor"]
    assert routes == ["route:scraper", "route:performance", "route:analyst", "route:report"]

    report = state.report
    assert report.findings[0].severity == "high"  # sorted by severity
    assert report.scores.conversion == 100 - 18
    assert report.scores.performance == round(0.7 * 40 + 0.3 * (100 - 10))  # mobile score blended
    assert report.recommendations[0].action == "Add click-to-call"
    assert "# Marketing Audit: Smith Plumbing" in report.markdown
    assert not any("ock" in s for s in report.data_sources)  # mock data is never a source

    # The supervisor was forced to pick a handoff tool; workers saw only their own tools
    supervisor_reqs = [r for r in llm.requests if r["tool_choice"] == "any"]
    assert len(supervisor_reqs) == 4
    assert all(r["tools"][0] == "transfer_to_scraper" for r in supervisor_reqs)
    assert llm.requests[1]["tools"] == ["fetch_page", "get_business_profile"]


async def test_tool_errors_are_reported_to_llm_and_state(settings):
    llm = ScriptedChatModel(
        responses=[
            ai_calls(tool_call("transfer_to_scraper", reason="start")),
            ai_calls(tool_call("fetch_page", url=URL)),
            ai_text("The site could not be fetched."),
            ai_calls(tool_call("transfer_to_report", reason="site unreachable")),
            ai_calls(tool_call("ReportNarrative", **NARRATIVE)),
        ]
    )
    recorder = Recorder()
    graph = build_graph(llm, settings=settings, toolkit=make_toolkit(recorder, fail_fetch=True))

    state = await run_audit(graph, AuditRequest(url=URL))

    assert state.page is None
    assert state.errors == ["fetch_page: ConnectionError: connection refused"]
    # The scraper's second LLM call saw the error as a ToolMessage
    tool_msg = llm.requests[2]["messages"][-1]
    assert tool_msg.type == "tool" and "connection refused" in tool_msg.content
    # The supervisor was told about the error
    assert "connection refused" in llm.requests[3]["messages"][-1].content
    assert state.report is not None
    assert state.report.findings == []


async def test_supervisor_step_cap_forces_report(settings):
    settings.max_supervisor_steps = 2
    llm = ScriptedChatModel(
        responses=[
            ai_calls(tool_call("transfer_to_performance", reason="speed")),
            ai_text("Skipping."),
            ai_calls(tool_call("transfer_to_performance", reason="again")),
            ai_text("Skipping again."),
            # third supervisor turn is not an LLM call: the cap routes straight to report
            ai_calls(tool_call("ReportNarrative", **NARRATIVE)),
        ]
    )
    graph = build_graph(llm, settings=settings, toolkit=make_toolkit(Recorder()))

    state = await run_audit(graph, AuditRequest(url=URL))

    assert llm.responses == []
    assert state.trace[-2].detail == "step cap"
    assert state.report is not None


@pytest.mark.parametrize(
    "bad_call",
    [ai_text("I think we're done"), ai_calls(tool_call("transfer_to_nobody", reason="?"))],
)
async def test_invalid_supervisor_choice_falls_back_to_report(settings, bad_call):
    llm = ScriptedChatModel(
        responses=[bad_call, ai_calls(tool_call("ReportNarrative", **NARRATIVE))]
    )
    graph = build_graph(llm, settings=settings, toolkit=make_toolkit(Recorder()))
    state = await run_audit(graph, AuditRequest(url=URL))
    assert state.report is not None
    assert state.trace[0].action == "route:report"


async def test_structured_output_retries_after_invalid_call(settings):
    llm = ScriptedChatModel(
        responses=[
            ai_calls(tool_call("transfer_to_report", reason="go")),
            ai_calls(tool_call("ReportNarrative", executive_summary="missing recommendations")),
            ai_calls(tool_call("ReportNarrative", **NARRATIVE)),
        ]
    )
    graph = build_graph(llm, settings=settings, toolkit=make_toolkit(Recorder()))
    state = await run_audit(graph, AuditRequest(url=URL))

    assert state.report.executive_summary == NARRATIVE["executive_summary"]
    # The validation error was fed back to the model before the retry
    assert "was invalid" in llm.requests[-1]["messages"][-1].content


async def test_failed_run_keeps_partial_state(settings):
    llm = ScriptedChatModel(
        responses=[
            ai_calls(tool_call("transfer_to_scraper", reason="start")),
            ai_calls(tool_call("fetch_page", url=URL)),
            ai_text("Done."),
            ai_calls(tool_call("transfer_to_report", reason="go")),
            ai_text("prose instead of a tool call"),
            ai_text("prose again"),
        ]
    )
    graph = build_graph(llm, settings=settings, toolkit=make_toolkit(Recorder()))
    with pytest.raises(AuditRunError, match="ReportNarrative") as exc_info:
        await run_audit(graph, AuditRequest(url=URL))

    partial = exc_info.value.state
    assert partial.page is not None  # data collected before the failure survives
    assert [s.action for s in partial.trace][:2] == ["route:scraper", "fetch_page"]


async def test_supervisor_cannot_exceed_agent_visit_cap(settings):
    settings.max_agent_visits = 1
    llm = ScriptedChatModel(
        responses=[
            ai_calls(tool_call("transfer_to_scraper", reason="first")),
            ai_calls(tool_call("fetch_page", url=URL)),
            ai_text("Done."),
            ai_calls(tool_call("transfer_to_scraper", reason="retry")),  # not offered anymore
            ai_calls(tool_call("ReportNarrative", **NARRATIVE)),
        ]
    )
    graph = build_graph(llm, settings=settings, toolkit=make_toolkit(Recorder()))
    state = await run_audit(graph, AuditRequest(url=URL))

    second_supervisor_turn = llm.requests[3]
    assert "transfer_to_scraper" not in second_supervisor_turn["tools"]
    assert state.visits["scraper"] == 1
    assert state.report is not None


def test_mock_business_profile_is_hidden_from_analyst():
    from audit_agent.agents.workers import collected_data_json
    from audit_agent.graph.state import AuditState

    state = AuditState(
        request=AuditRequest(url=URL, business_name="Smith"),
        business_profile=mock_business_profile("Smith", "Austin"),
    )
    data = json.loads(collected_data_json(state))
    assert data["business_profile"] is None
    assert "123 Main St" not in json.dumps(data)
    assert any(
        "Google Places API key not configured" in x
        for x in data["NOT_AVAILABLE_do_not_create_findings_about_these"]
    )


async def test_report_marks_unchecked_categories_not_assessed(settings):
    """Site blocked + mock profile: only performance is scored, limitations are listed."""
    llm = ScriptedChatModel(
        responses=[
            ai_calls(tool_call("transfer_to_scraper", reason="start")),
            ai_calls(
                tool_call("fetch_page", url=URL), tool_call("get_business_profile", name="Smith")
            ),
            ai_text("Site blocked."),
            ai_calls(tool_call("transfer_to_performance", reason="speed")),
            ai_calls(tool_call("check_page_speed", url=URL, strategy="mobile")),
            ai_text("Done."),
            ai_calls(tool_call("transfer_to_report", reason="write")),
            ai_calls(tool_call("ReportNarrative", **NARRATIVE)),
        ]
    )
    toolkit = make_toolkit(Recorder(), fail_fetch=True)
    graph = build_graph(llm, settings=settings, toolkit=toolkit)
    state = await run_audit(graph, AuditRequest(url=URL, business_name="Smith"))

    scores = state.report.scores
    assert scores.performance == round(0.7 * 40 + 0.3 * 100)
    assert scores.seo is None and scores.conversion is None and scores.local is None
    assert scores.technical == 100  # judged from PageSpeed
    assert state.report.overall_score is not None
    limits = " ".join(state.report.limitations)
    assert "On-page SEO" in limits and "connection refused" in limits
    assert "Google Places API key not configured" in limits
    assert "| Seo | not assessed |" in state.report.markdown
    assert "## What this audit could not check" in state.report.markdown
