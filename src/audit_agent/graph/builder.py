"""Build the supervisor/worker LangGraph.

START -> supervisor -(LLM handoff)-> {scraper | performance | analyst | report}
scraper, performance, analyst -> supervisor
report -> END
"""

from langchain_core.language_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from audit_agent.agents import (
    make_analyst_node,
    make_performance_node,
    make_report_node,
    make_scraper_node,
    make_supervisor_node,
)
from audit_agent.config import Settings, get_settings
from audit_agent.graph.state import AuditState
from audit_agent.models import AuditRequest
from audit_agent.rag.retriever import ChromaRetriever, Retriever
from audit_agent.tools import Toolkit, build_toolkit


def _route(state: AuditState) -> str:
    if state.next_agent in (None, "finish"):
        return END
    return state.next_agent


def build_graph(
    llm: BaseChatModel,
    *,
    settings: Settings | None = None,
    retriever: Retriever | None = None,
    toolkit: Toolkit | None = None,
) -> CompiledStateGraph:
    """Compile the audit graph. `toolkit`/`retriever` can be injected for tests."""
    settings = settings or get_settings()
    if toolkit is None:
        toolkit = build_toolkit(settings, retriever or ChromaRetriever(settings))
    iters = settings.max_agent_iterations

    graph = StateGraph(AuditState)
    graph.add_node(
        "supervisor",
        make_supervisor_node(
            llm,
            max_steps=settings.max_supervisor_steps,
            max_visits=settings.max_agent_visits,
        ),
    )
    graph.add_node("scraper", make_scraper_node(llm, toolkit.scraper, max_iterations=iters))
    graph.add_node(
        "performance", make_performance_node(llm, toolkit.performance, max_iterations=iters)
    )
    graph.add_node("analyst", make_analyst_node(llm, toolkit.analyst, max_iterations=iters))
    graph.add_node("report", make_report_node(llm))

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        _route,
        ["scraper", "performance", "analyst", "report", END],
    )
    for worker in ("scraper", "performance", "analyst"):
        graph.add_edge(worker, "supervisor")
    graph.add_edge("report", END)
    return graph.compile()


class AuditRunError(RuntimeError):
    """The graph failed mid-run. `state` holds everything collected up to the failure."""

    def __init__(self, message: str, state: AuditState) -> None:
        super().__init__(message)
        self.state = state


async def run_audit(graph: CompiledStateGraph, request: AuditRequest) -> AuditState:
    initial = AuditState(request=request)
    last: dict | None = None
    try:
        # Each supervisor round trip costs 2 supersteps; leave headroom over the step cap.
        async for snapshot in graph.astream(initial, {"recursion_limit": 50}, stream_mode="values"):
            last = snapshot
    except Exception as exc:
        partial = AuditState.model_validate(last) if last else initial
        raise AuditRunError(f"{type(exc).__name__}: {exc}", partial) from exc
    return AuditState.model_validate(last)
