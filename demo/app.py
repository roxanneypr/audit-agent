"""Streamlit demo for audit-agent.

Runs the LangGraph graph in-process and streams each agent step as it happens.

    uv run --group demo streamlit run demo/app.py
"""

import asyncio
import json
import time

import streamlit as st

from audit_agent.config import DEFAULT_MODELS, get_settings
from audit_agent.graph.state import AgentStep, AuditState
from audit_agent.models import AuditRequest

st.set_page_config(page_title="audit-agent", page_icon="🔎", layout="wide")

SEVERITY_COLORS = {"critical": "red", "high": "orange", "medium": "blue", "low": "gray"}
AGENT_ICONS = {
    "supervisor": "🧭",
    "scraper": "🕷️",
    "performance": "⚡",
    "analyst": "🧠",
    "report": "📝",
}
TOOL_LABELS = {
    "fetch_page": "Fetching page",
    "get_business_profile": "Looking up Google Business Profile",
    "check_page_speed": "Running PageSpeed Insights",
    "search_best_practices": "Searching best-practices knowledge base",
    "write_report": "Writing report",
}


# --- setup ------------------------------------------------------------------------


@st.cache_resource(show_spinner="Loading agents and knowledge base...")
def load_graph():
    from audit_agent.graph.builder import build_graph
    from audit_agent.llm import get_chat_model

    settings = get_settings()
    return build_graph(get_chat_model(settings), settings=settings)


def describe_step(step: AgentStep) -> str:
    icon = AGENT_ICONS.get(step.agent, "•")
    if step.action.startswith("route:"):
        target = step.action.removeprefix("route:")
        reason = f": _{step.detail}_" if step.detail else ""
        return f"{icon} **Supervisor** → {AGENT_ICONS.get(target, '')} **{target}**{reason}"
    label = TOOL_LABELS.get(step.action, step.action)
    if not step.ok:
        return f"{icon} **{step.agent}** · {label} ❌ `{step.detail[:160]}`"
    detail = ""
    try:
        args = json.loads(step.detail)
        detail = " · " + ", ".join(f"{k}=`{v}`" for k, v in args.items() if v)
    except (json.JSONDecodeError, AttributeError):
        detail = f" · {step.detail}" if step.detail else ""
    return f"{icon} **{step.agent}** · {label}{detail}"


async def stream_audit(request: AuditRequest, on_step) -> AuditState:
    graph = load_graph()
    last = None
    seen = 0
    async for snapshot in graph.astream(
        AuditState(request=request), {"recursion_limit": 50}, stream_mode="values"
    ):
        last = snapshot
        trace = snapshot.get("trace", [])
        for step in trace[seen:]:
            on_step(step if isinstance(step, AgentStep) else AgentStep.model_validate(step))
        seen = len(trace)
    return AuditState.model_validate(last)


# --- sidebar ------------------------------------------------------------------------

settings = get_settings()
with st.sidebar:
    st.header("Configuration")
    model = settings.llm_model or DEFAULT_MODELS[settings.llm_provider]
    st.markdown(f"**LLM:** `{settings.llm_provider}` / `{model}`")
    llm_key = (
        settings.openai_api_key if settings.llm_provider == "openai" else settings.anthropic_api_key
    )
    for name, configured in [
        (f"{settings.llm_provider.title()} API key", llm_key is not None),
        ("PageSpeed API key", settings.pagespeed_api_key is not None),
        ("Google Places API key", settings.google_places_api_key is not None),
    ]:
        st.markdown(f"{'✅' if configured else '⚠️'} {name}")
    if settings.google_places_api_key is None:
        st.caption("Without a Places key the business profile is not checked.")
    st.divider()
    st.markdown(
        "**How it works**\n\n"
        "A supervisor LLM routes work between four agents by calling handoff tools. "
        "Each agent decides which of its tools to call:\n\n"
        "- 🕷️ **Scraper**: page + business profile\n"
        "- ⚡ **Performance**: PageSpeed / Core Web Vitals\n"
        "- 🧠 **Analyst**: RAG over best practices\n"
        "- 📝 **Report**: summary + action plan\n\n"
        "Scores are computed in code, not by the LLM."
    )

# --- input ------------------------------------------------------------------------

st.title("🔎 Marketing Audit Agent")
st.caption("A team of LLM agents audits a local business website against marketing best practices.")

with st.form("audit"):
    url = st.text_input("Website URL", placeholder="https://example.com")
    c1, c2 = st.columns(2)
    business_name = c1.text_input("Business name (optional)")
    location = c2.text_input("Location (optional)", placeholder="Austin, TX")
    submitted = st.form_submit_button("Run audit", type="primary", disabled=llm_key is None)
if llm_key is None:
    st.error(f"Set the {settings.llm_provider} API key in .env to run audits.")

if submitted:
    try:
        request = AuditRequest(
            url=url.strip(),
            business_name=business_name.strip() or None,
            location=location.strip() or None,
        )
    except ValueError:
        st.error("Enter a full URL, including https://")
        st.stop()

    started = time.time()
    with st.status("Agents at work...", expanded=True) as status:

        def on_step(step: AgentStep) -> None:
            st.markdown(describe_step(step))

        try:
            state = asyncio.run(stream_audit(request, on_step))
        except Exception as exc:
            status.update(label="Audit failed", state="error")
            st.exception(exc)
            st.stop()
        status.update(
            label=f"Audit complete in {time.time() - started:.0f}s",
            state="complete",
            expanded=False,
        )
    st.session_state["state"] = state

# --- results ------------------------------------------------------------------------

state: AuditState | None = st.session_state.get("state")
if state is None:
    st.info("Enter a URL and run an audit. A full audit takes about a minute.")
    st.stop()

report = state.report
if report is None:
    st.error("The agents finished without producing a report.")
    st.stop()

st.subheader(report.business_name or report.url)
cols = st.columns(6)
cols[0].metric(
    "Overall", f"{report.overall_score}/100" if report.overall_score is not None else "n/a"
)
for col, (name, value) in zip(cols[1:], report.scores.model_dump().items(), strict=True):
    col.metric(name.title(), value if value is not None else "—")
    if value is None:
        col.caption("not assessed")

st.markdown(report.executive_summary)

if report.limitations:
    with st.expander(f"⚠️ What this audit could not check ({len(report.limitations)})"):
        for item in report.limitations:
            st.markdown(f"- {item}")

tab_findings, tab_plan, tab_report, tab_data, tab_trace = st.tabs(
    ["Findings", "Action plan", "Full report", "Collected data", "Agent trace"]
)

with tab_findings:
    if not report.findings:
        st.success("No issues found in the areas that could be assessed.")
    for f in report.findings:
        with st.container(border=True):
            st.badge(f.severity.value.upper(), color=SEVERITY_COLORS[f.severity.value])
            st.markdown(f"**{f.title}** · _{f.category.value}_")
            st.markdown(f"**Evidence:** {f.evidence}")
            st.markdown(f"**Fix:** {f.recommendation}")
            if f.kb_sources:
                st.caption("Sources: " + ", ".join(f.kb_sources))
    if report.strengths:
        st.markdown("#### ✅ What is working well")
        for s in report.strengths:
            st.markdown(f"- {s}")

with tab_plan:
    for r in sorted(report.recommendations, key=lambda r: r.priority):
        with st.container(border=True):
            st.markdown(f"**{r.priority}. {r.action}**")
            st.caption(f"Impact: {r.expected_impact} · Effort: {r.effort}")

with tab_report:
    d1, d2 = st.columns(2)
    slug = (report.business_name or "audit").lower().replace(" ", "-").replace("'", "")
    d1.download_button("Download Markdown", report.markdown, f"{slug}.md", "text/markdown")
    d2.download_button(
        "Download JSON", report.model_dump_json(indent=2), f"{slug}.json", "application/json"
    )
    st.markdown(report.markdown)

with tab_data:
    if state.page:
        st.markdown("**Page data** (`fetch_page`)")
        st.json(state.page.model_dump(mode="json", exclude_none=True), expanded=False)
    for strategy, result in state.performance.items():
        st.markdown(f"**PageSpeed: {strategy}** (`check_page_speed`)")
        st.json(result.model_dump(mode="json", exclude_none=True), expanded=False)
    if state.business_profile and state.business_profile.source != "mock":
        st.markdown("**Business profile** (`get_business_profile`)")
        st.json(state.business_profile.model_dump(mode="json", exclude_none=True), expanded=False)
    if state.errors:
        st.markdown("**Tool errors**")
        for e in state.errors:
            st.code(e, language=None)

with tab_trace:
    st.dataframe(
        [s.model_dump() for s in state.trace],
        column_config={"ok": st.column_config.CheckboxColumn("ok")},
        width="stretch",
        hide_index=True,
    )
    st.caption(f"Agent visits: {state.visits}")
