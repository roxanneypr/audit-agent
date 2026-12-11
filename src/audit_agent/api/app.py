import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from audit_agent import __version__
from audit_agent.api.routes import router
from audit_agent.api.store import AuditStore
from audit_agent.config import get_settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.store = AuditStore()
    if getattr(app.state, "graph", None) is None:  # tests may inject a graph
        app.state.startup_error = None
        try:
            from audit_agent.graph.builder import build_graph
            from audit_agent.llm import get_chat_model

            settings = get_settings()
            app.state.graph = build_graph(get_chat_model(settings), settings=settings)
        except Exception as exc:
            # Start anyway so /health can explain what is missing.
            logger.warning("Audit graph unavailable: %s", exc)
            app.state.graph = None
            app.state.startup_error = str(exc)
    yield


def create_app() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    app = FastAPI(
        title="audit-agent",
        version=__version__,
        description="Multi-agent marketing audits powered by LangGraph.",
        lifespan=lifespan,
    )
    app.include_router(router)
    return app


app = create_app()
