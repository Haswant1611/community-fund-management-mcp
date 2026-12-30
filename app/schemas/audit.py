"""Schemas for querying immutable append-only audit events."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models import StaffRole
from app.schemas.common import EntityId, StrictInput


class ListAuditEventsInput(StrictInput):
    request_id: EntityId | None = None
    action: str | None = Field(default=None, max_length=64)
    limit: int = Field(default=50, ge=1, le=200)


class AuditEventOut(BaseModel):
    id: int
    nonprofit_id: int
    actor_staff_id: int
    actor_role: StaffRole
    action: str
    entity_type: str
    entity_id: int
    request_id: int | None = None
    details: dict[str, object]
    created_at: datetime
