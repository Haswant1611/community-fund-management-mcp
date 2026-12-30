"""Pure ORM-to-Pydantic output mappers and exact Decimal USD summary builders."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from app.models import (
    AssistanceCategory,
    AssistanceRequest,
    AuditEvent,
    Fund,
    Participant,
    Payment,
    RequestStatus,
    StaffRole,
)
from app.schemas import (
    AuditEventOut,
    FundSummaryOut,
    ParticipantOut,
    PaymentOut,
    RequestOut,
    format_usd,
)


def ensure_utc(timestamp: datetime | None) -> datetime | None:
    """Normalize timestamps to timezone-aware UTC."""
    if timestamp is None:
        return None
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


def to_participant_output(participant: Participant) -> ParticipantOut:
    return ParticipantOut(
        id=participant.id,
        nonprofit_id=participant.nonprofit_id,
        full_name=participant.full_name,
        external_ref=participant.external_ref,
    )


def to_request_output(assistance_request: AssistanceRequest) -> RequestOut:
    created_at_utc = ensure_utc(assistance_request.created_at)
    assert created_at_utc is not None
    return RequestOut(
        id=assistance_request.id,
        nonprofit_id=assistance_request.nonprofit_id,
        participant_id=assistance_request.participant_id,
        fund_id=assistance_request.fund_id,
        idempotency_key=assistance_request.idempotency_key,
        category=AssistanceCategory(assistance_request.category),
        purpose=assistance_request.purpose,
        amount_usd=format_usd(assistance_request.amount_usd),
        status=RequestStatus(assistance_request.status),
        created_by_staff_id=assistance_request.created_by_staff_id,
        created_at=created_at_utc,
        decided_by_staff_id=assistance_request.decided_by_staff_id,
        decided_at=ensure_utc(assistance_request.decided_at),
        rejection_reason=assistance_request.rejection_reason,
    )


def to_payment_output(payment_record: Payment) -> PaymentOut:
    paid_at_utc = ensure_utc(payment_record.paid_at)
    assert paid_at_utc is not None
    return PaymentOut(
        id=payment_record.id,
        nonprofit_id=payment_record.nonprofit_id,
        request_id=payment_record.request_id,
        fund_id=payment_record.fund_id,
        amount_usd=format_usd(payment_record.amount_usd),
        recorded_by_staff_id=payment_record.recorded_by_staff_id,
        reference_code=payment_record.reference_code,
        paid_at=paid_at_utc,
    )


def to_audit_event_output(audit_event: AuditEvent) -> AuditEventOut:
    created_at_utc = ensure_utc(audit_event.created_at)
    assert created_at_utc is not None
    return AuditEventOut(
        id=audit_event.id,
        nonprofit_id=audit_event.nonprofit_id,
        actor_staff_id=audit_event.actor_staff_id,
        actor_role=StaffRole(audit_event.actor_role),
        action=audit_event.action,
        entity_type=audit_event.entity_type,
        entity_id=audit_event.entity_id,
        request_id=audit_event.request_id,
        details=json.loads(audit_event.details_json),
        created_at=created_at_utc,
    )


def build_fund_summary(fund: Fund, committed_usd: Decimal, paid_usd: Decimal) -> FundSummaryOut:
    available_usd = fund.allocated_usd - committed_usd - paid_usd
    return FundSummaryOut(
        id=fund.id,
        nonprofit_id=fund.nonprofit_id,
        name=fund.name,
        allocated_usd=format_usd(fund.allocated_usd),
        committed_usd=format_usd(committed_usd),
        paid_usd=format_usd(paid_usd),
        available_usd=format_usd(available_usd),
    )
