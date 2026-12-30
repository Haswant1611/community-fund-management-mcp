"""Focused service for append-only audit trail recording and queries."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.auth.identity import AuthenticatedStaff
from app.models import AuditEvent, utc_now
from app.repositories.funding import FundingRepository
from app.schemas import AuditEventOut, ListAuditEventsInput
from app.services.mappers import to_audit_event_output


class AuditService:
    """Append-only audit trail service scoped by nonprofit."""

    def __init__(self, db_session: Session) -> None:
        self.repository = FundingRepository(db_session)

    def record_event(
        self,
        *,
        current_staff: AuthenticatedStaff,
        action: str,
        entity_type: str,
        entity_id: int,
        request_id: int | None,
        details: dict[str, Any],
    ) -> None:
        audit_event = AuditEvent(
            nonprofit_id=current_staff.nonprofit_id,
            actor_staff_id=current_staff.staff_id,
            actor_role=current_staff.role.value,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_id=request_id,
            details_json=json.dumps(details, sort_keys=True),
            created_at=utc_now(),
        )
        self.repository.add_audit_event(audit_event)

    def list_audit_events(
        self, current_staff: AuthenticatedStaff, filter_input: ListAuditEventsInput
    ) -> list[AuditEventOut]:
        audit_events = self.repository.list_audit_events(
            current_staff.nonprofit_id,
            request_id=filter_input.request_id,
            action=filter_input.action,
            limit=filter_input.limit,
        )
        return [to_audit_event_output(event) for event in audit_events]
