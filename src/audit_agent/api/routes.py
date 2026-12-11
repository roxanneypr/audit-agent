import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request
from langgraph.graph.state import CompiledStateGraph

from audit_agent import __version__
from audit_agent.api.store import AuditRecord, AuditStatus, AuditStore
from audit_agent.graph.builder import AuditRunError, run_audit
from audit_agent.models import AuditRequest

logger = logging.getLogger(__name__)
router = APIRouter()


def _graph(request: Request) -> CompiledStateGraph:
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        detail = getattr(request.app.state, "startup_error", None) or "Graph not initialized"
        raise HTTPException(status_code=503, detail=detail)
    return graph


def _store(request: Request) -> AuditStore:
    return request.app.state.store


@router.get("/health")
async def health(request: Request) -> dict:
    ready = getattr(request.app.state, "graph", None) is not None
    return {
        "status": "ok" if ready else "degraded",
        "version": __version__,
        "llm_ready": ready,
        "detail": getattr(request.app.state, "startup_error", None),
    }


@router.post("/audits", response_model=AuditRecord)
async def create_audit(body: AuditRequest, request: Request) -> AuditRecord:
    graph, store = _graph(request), _store(request)
    record = AuditRecord(request=body)
    await store.save(record)
    try:
        state = await run_audit(graph, body)
    except AuditRunError as exc:
        logger.exception("Audit %s failed", record.id)
        record.status = AuditStatus.failed
        record.trace = exc.state.trace
        record.errors = [*exc.state.errors, str(exc)]
    except Exception as exc:
        logger.exception("Audit %s failed", record.id)
        record.status = AuditStatus.failed
        record.errors.append(f"{type(exc).__name__}: {exc}")
    else:
        record.status = AuditStatus.completed if state.report else AuditStatus.failed
        record.report = state.report
        record.trace = state.trace
        record.errors = state.errors
    record.completed_at = datetime.now(UTC)
    await store.save(record)
    return record


@router.get("/audits/{audit_id}", response_model=AuditRecord)
async def get_audit(audit_id: str, request: Request) -> AuditRecord:
    record = await _store(request).get(audit_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Audit not found")
    return record
