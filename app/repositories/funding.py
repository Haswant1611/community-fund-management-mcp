"""Tenant-scoped data access for nonprofits, participants, funds, requests, payments, and audit events."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import (
    AssistanceRequest,
    AuditEvent,
    Fund,
    Participant,
    Payment,
    RequestStatus,
)
from app.schemas.common import USD_QUANTUM, ZERO_USD


class FundingRepository:
    """Repository ensuring every query is explicitly scoped by ``nonprofit_id``."""

    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def list_participants(
        self, nonprofit_id: int, search_query: str | None = None
    ) -> list[Participant]:
        participants_query = select(Participant).where(Participant.nonprofit_id == nonprofit_id)
        if search_query:
            search_pattern = f"%{search_query.strip()}%"
            participants_query = participants_query.where(
                or_(
                    Participant.full_name.ilike(search_pattern),
                    Participant.external_ref.ilike(search_pattern),
                )
            )
        participants_query = participants_query.order_by(Participant.full_name.asc())
        return list(self.db_session.scalars(participants_query).all())

    def get_participant(self, nonprofit_id: int, participant_id: int) -> Participant | None:
        participant_query = select(Participant).where(
            Participant.id == participant_id,
            Participant.nonprofit_id == nonprofit_id,
        )
        return self.db_session.scalar(participant_query)

    def list_funds(self, nonprofit_id: int) -> list[Fund]:
        funds_query = (
            select(Fund).where(Fund.nonprofit_id == nonprofit_id).order_by(Fund.name.asc())
        )
        return list(self.db_session.scalars(funds_query).all())

    def get_fund(
        self,
        nonprofit_id: int,
        fund_id: int,
        *,
        for_update: bool = False,
    ) -> Fund | None:
        fund_query = select(Fund).where(
            Fund.id == fund_id,
            Fund.nonprofit_id == nonprofit_id,
        )
        if for_update:
            fund_query = fund_query.with_for_update()
        return self.db_session.scalar(fund_query)

    def get_fund_balances(self, nonprofit_id: int, fund_id: int) -> tuple[Decimal, Decimal]:
        """Return ``(committed_usd, paid_usd)`` derived from authoritative rows."""
        committed_total_query = select(
            func.coalesce(func.sum(AssistanceRequest.amount_usd), ZERO_USD)
        ).where(
            AssistanceRequest.nonprofit_id == nonprofit_id,
            AssistanceRequest.fund_id == fund_id,
            AssistanceRequest.status == RequestStatus.APPROVED.value,
        )
        paid_total_query = select(func.coalesce(func.sum(Payment.amount_usd), ZERO_USD)).where(
            Payment.nonprofit_id == nonprofit_id,
            Payment.fund_id == fund_id,
        )
        committed_raw = self.db_session.scalar(committed_total_query)
        paid_raw = self.db_session.scalar(paid_total_query)
        committed_usd = Decimal(committed_raw if committed_raw is not None else ZERO_USD).quantize(
            USD_QUANTUM
        )
        paid_usd = Decimal(paid_raw if paid_raw is not None else ZERO_USD).quantize(USD_QUANTUM)
        return committed_usd, paid_usd

    def get_all_fund_balances(self, nonprofit_id: int) -> dict[int, tuple[Decimal, Decimal]]:
        """Batch-fetch ``{fund_id: (committed_usd, paid_usd)}`` in 2 GROUP BY queries (no N+1)."""
        committed_by_fund_query = (
            select(
                AssistanceRequest.fund_id,
                func.coalesce(func.sum(AssistanceRequest.amount_usd), ZERO_USD),
            )
            .where(
                AssistanceRequest.nonprofit_id == nonprofit_id,
                AssistanceRequest.status == RequestStatus.APPROVED.value,
            )
            .group_by(AssistanceRequest.fund_id)
        )
        paid_by_fund_query = (
            select(
                Payment.fund_id,
                func.coalesce(func.sum(Payment.amount_usd), ZERO_USD),
            )
            .where(Payment.nonprofit_id == nonprofit_id)
            .group_by(Payment.fund_id)
        )
        committed_map = {
            int(fund_id): Decimal(total).quantize(USD_QUANTUM)
            for fund_id, total in self.db_session.execute(committed_by_fund_query).all()
        }
        paid_map = {
            int(fund_id): Decimal(total).quantize(USD_QUANTUM)
            for fund_id, total in self.db_session.execute(paid_by_fund_query).all()
        }
        all_fund_ids = set(committed_map.keys()) | set(paid_map.keys())
        return {
            fund_id: (committed_map.get(fund_id, ZERO_USD), paid_map.get(fund_id, ZERO_USD))
            for fund_id in all_fund_ids
        }

    def get_request(
        self,
        nonprofit_id: int,
        request_id: int,
        *,
        for_update: bool = False,
    ) -> AssistanceRequest | None:
        request_query = select(AssistanceRequest).where(
            AssistanceRequest.id == request_id,
            AssistanceRequest.nonprofit_id == nonprofit_id,
        )
        if for_update:
            request_query = request_query.with_for_update()
        return self.db_session.scalar(request_query)

    def get_request_by_idempotency_key(
        self, nonprofit_id: int, idempotency_key: str
    ) -> AssistanceRequest | None:
        idempotency_query = select(AssistanceRequest).where(
            AssistanceRequest.nonprofit_id == nonprofit_id,
            AssistanceRequest.idempotency_key == idempotency_key,
        )
        return self.db_session.scalar(idempotency_query)

    def list_requests(
        self,
        nonprofit_id: int,
        *,
        status: RequestStatus | None = None,
        fund_id: int | None = None,
        participant_id: int | None = None,
    ) -> list[AssistanceRequest]:
        requests_query = select(AssistanceRequest).where(
            AssistanceRequest.nonprofit_id == nonprofit_id
        )
        if status is not None:
            requests_query = requests_query.where(AssistanceRequest.status == status.value)
        if fund_id is not None:
            requests_query = requests_query.where(AssistanceRequest.fund_id == fund_id)
        if participant_id is not None:
            requests_query = requests_query.where(
                AssistanceRequest.participant_id == participant_id
            )
        requests_query = requests_query.order_by(
            AssistanceRequest.created_at.desc(),
            AssistanceRequest.id.desc(),
        )
        return list(self.db_session.scalars(requests_query).all())

    def get_payment_for_request(self, nonprofit_id: int, request_id: int) -> Payment | None:
        payment_query = select(Payment).where(
            Payment.nonprofit_id == nonprofit_id,
            Payment.request_id == request_id,
        )
        return self.db_session.scalar(payment_query)

    def add_request(self, assistance_request: AssistanceRequest) -> AssistanceRequest:
        self.db_session.add(assistance_request)
        return assistance_request

    def add_payment(self, payment_record: Payment) -> Payment:
        self.db_session.add(payment_record)
        return payment_record

    def add_audit_event(self, audit_event: AuditEvent) -> AuditEvent:
        """Append an immutable audit event (repository intentionally omits update/delete)."""
        self.db_session.add(audit_event)
        return audit_event

    def list_audit_events(
        self,
        nonprofit_id: int,
        *,
        request_id: int | None = None,
        action: str | None = None,
        limit: int = 50,
    ) -> list[AuditEvent]:
        audit_query = select(AuditEvent).where(AuditEvent.nonprofit_id == nonprofit_id)
        if request_id is not None:
            audit_query = audit_query.where(AuditEvent.request_id == request_id)
        if action is not None:
            audit_query = audit_query.where(AuditEvent.action == action)
        audit_query = audit_query.order_by(
            AuditEvent.created_at.desc(),
            AuditEvent.id.desc(),
        ).limit(limit)
        return list(self.db_session.scalars(audit_query).all())
