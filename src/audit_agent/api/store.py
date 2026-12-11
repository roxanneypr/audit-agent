"""In-memory audit store. Swap for a database in a later phase."""

import asyncio
import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from audit_agent.graph.state import AgentStep
from audit_agent.models import AuditReport, AuditRequest


class AuditStatus(StrEnum):
    running = "running"
    completed = "completed"
    failed = "failed"


class AuditRecord(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    status: AuditStatus = AuditStatus.running
    request: AuditRequest
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    report: AuditReport | None = None
    trace: list[AgentStep] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class AuditStore:
    def __init__(self) -> None:
        self._records: dict[str, AuditRecord] = {}
        self._lock = asyncio.Lock()

    async def save(self, record: AuditRecord) -> None:
        async with self._lock:
            self._records[record.id] = record

    async def get(self, audit_id: str) -> AuditRecord | None:
        return self._records.get(audit_id)
