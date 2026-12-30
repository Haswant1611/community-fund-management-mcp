"""Focused service for assistance request creation, queries, approval, and rejection."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.errors import (
    InsufficientFundsError,
    InvalidStateTransitionError,
    NotFoundError,
    RequestAlreadyExistsError,
)
from app.auth.identity import AuthenticatedStaff, require_roles
from app.config import configure_logging
from app.database.session import begin_transaction
from app.models import AssistanceRequest, RequestStatus, StaffRole, utc_now
from app.repositories.funding import FundingRepository
from app.schemas import (
    USD_QUANTUM,
    ApproveRequestInput,
    CreateRequestInput,
    FundSummaryOut,
    GetRequestInput,
    ListRequestsInput,
    PaymentOut,
    RejectRequestInput,
    RequestOut,
    format_usd,
)
from app.services.audit_service import AuditService
from app.services.mappers import (
    build_fund_summary,
    to_payment_output,
    to_request_output,
)

logger = configure_logging()


def build_request_idempotency_key(
    *,
    nonprofit_id: int,
    participant_id: int,
    fund_id: int,
    category: str,
    purpose: str,
    amount_usd: Decimal,
) -> str:
    """Derive a deterministic idempotency key from the canonical request payload."""
    canonical_payload = json.dumps(
        {
            "nonprofit_id": nonprofit_id,
            "participant_id": participant_id,
            "fund_id": fund_id,
            "category": category.strip().lower(),
            "purpose": " ".join(purpose.split()).lower(),
            "amount_usd": f"{amount_usd.quantize(USD_QUANTUM):.2f}",
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()[:32]
    return f"req-{digest}"


class RequestService:
    """Business rules for assistance request lifecycle and atomic budget reservations."""

    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session
        self.repository = FundingRepository(db_session)
        self.audit_service = AuditService(db_session)

    def create_request(
        self, current_staff: AuthenticatedStaff, request_input: CreateRequestInput
    ) -> RequestOut:
        require_roles(current_staff, StaffRole.CASE_WORKER)

        # Server always derives the idempotency key from the canonical request fields.
        resolved_idempotency_key = build_request_idempotency_key(
            nonprofit_id=current_staff.nonprofit_id,
            participant_id=request_input.participant_id,
            fund_id=request_input.fund_id,
            category=request_input.category.value,
            purpose=request_input.purpose,
            amount_usd=request_input.amount_usd,
        )

        try:
            with begin_transaction(self.db_session):
                existing_request = self.repository.get_request_by_idempotency_key(
                    current_staff.nonprofit_id, resolved_idempotency_key
                )
                if existing_request is not None:
                    logger.info(
                        "request_create_duplicate_blocked existing_request_id=%s nonprofit_id=%s key=%s",
                        existing_request.id,
                        current_staff.nonprofit_id,
                        resolved_idempotency_key,
                    )
                    raise RequestAlreadyExistsError(
                        "Request already exists.",
                        details={
                            "existing_request_id": existing_request.id,
                            "idempotency_key": resolved_idempotency_key,
                        },
                    )

                participant = self.repository.get_participant(
                    current_staff.nonprofit_id, request_input.participant_id
                )
                if participant is None:
                    raise NotFoundError(
                        f"Participant '{request_input.participant_id}' was not found in your nonprofit.",
                        details={"participant_id": request_input.participant_id},
                    )

                fund = self.repository.get_fund(current_staff.nonprofit_id, request_input.fund_id)
                if fund is None:
                    raise NotFoundError(
                        f"Fund '{request_input.fund_id}' was not found in your nonprofit.",
                        details={"fund_id": request_input.fund_id},
                    )

                new_request = AssistanceRequest(
                    nonprofit_id=current_staff.nonprofit_id,
                    participant_id=participant.id,
                    fund_id=fund.id,
                    idempotency_key=resolved_idempotency_key,
                    category=request_input.category.value,
                    purpose=request_input.purpose,
                    amount_usd=request_input.amount_usd,
                    status=RequestStatus.PENDING.value,
                    created_by_staff_id=current_staff.staff_id,
                    created_at=utc_now(),
                )
                self.repository.add_request(new_request)
                # Flush so PostgreSQL assigns the auto-increment request ID before auditing.
                self.db_session.flush()
                self.audit_service.record_event(
                    current_staff=current_staff,
                    action="request_created",
                    entity_type="assistance_request",
                    entity_id=new_request.id,
                    request_id=new_request.id,
                    details={
                        "participant_id": participant.id,
                        "fund_id": fund.id,
                        "category": new_request.category,
                        "amount_usd": format_usd(new_request.amount_usd),
                        "idempotency_key": new_request.idempotency_key,
                    },
                )
        except IntegrityError as integrity_error:
            existing_request = self.repository.get_request_by_idempotency_key(
                current_staff.nonprofit_id, resolved_idempotency_key
            )
            details: dict[str, object] = {"idempotency_key": resolved_idempotency_key}
            if existing_request is not None:
                details["existing_request_id"] = existing_request.id
            raise RequestAlreadyExistsError(
                "Request already exists.",
                details=details,
            ) from integrity_error

        logger.info(
            "request_created outcome=success request_id=%s nonprofit_id=%s staff_id=%s fund_id=%s amount_usd=%s",
            new_request.id,
            current_staff.nonprofit_id,
            current_staff.staff_id,
            new_request.fund_id,
            format_usd(new_request.amount_usd),
        )
        return to_request_output(new_request)

    def get_request(
        self, current_staff: AuthenticatedStaff, lookup_input: GetRequestInput
    ) -> tuple[RequestOut, PaymentOut | None]:
        assistance_request = self.repository.get_request(
            current_staff.nonprofit_id, lookup_input.request_id
        )
        if assistance_request is None:
            raise NotFoundError(
                f"Assistance request '{lookup_input.request_id}' was not found in your nonprofit.",
                details={"request_id": lookup_input.request_id},
            )
        payment_record = self.repository.get_payment_for_request(
            current_staff.nonprofit_id, assistance_request.id
        )
        return (
            to_request_output(assistance_request),
            to_payment_output(payment_record) if payment_record else None,
        )

    def list_requests(
        self, current_staff: AuthenticatedStaff, filter_input: ListRequestsInput
    ) -> list[RequestOut]:
        matching_requests = self.repository.list_requests(
            current_staff.nonprofit_id,
            status=filter_input.status,
            fund_id=filter_input.fund_id,
            participant_id=filter_input.participant_id,
        )
        return [to_request_output(request) for request in matching_requests]

    def approve_request(
        self, current_staff: AuthenticatedStaff, approve_input: ApproveRequestInput
    ) -> tuple[RequestOut, FundSummaryOut]:
        """Approve a Pending request atomically; idempotent if already Approved."""
        require_roles(current_staff, StaffRole.PROGRAM_MANAGER)

        with begin_transaction(self.db_session):
            assistance_request = self.repository.get_request(
                current_staff.nonprofit_id,
                approve_input.request_id,
                for_update=True,
            )
            if assistance_request is None:
                raise NotFoundError(
                    f"Assistance request '{approve_input.request_id}' was not found in your nonprofit.",
                    details={"request_id": approve_input.request_id},
                )

            fund = self.repository.get_fund(
                current_staff.nonprofit_id,
                assistance_request.fund_id,
                for_update=True,
            )
            if fund is None:
                raise NotFoundError(
                    f"Fund '{assistance_request.fund_id}' was not found in your nonprofit.",
                    details={"fund_id": assistance_request.fund_id},
                )

            committed_usd, paid_usd = self.repository.get_fund_balances(
                current_staff.nonprofit_id, fund.id
            )

            if assistance_request.status == RequestStatus.APPROVED.value:
                logger.info(
                    "request_approve_idempotent_replay request_id=%s nonprofit_id=%s staff_id=%s",
                    assistance_request.id,
                    current_staff.nonprofit_id,
                    current_staff.staff_id,
                )
                return (
                    to_request_output(assistance_request),
                    build_fund_summary(fund, committed_usd, paid_usd),
                )

            if assistance_request.status != RequestStatus.PENDING.value:
                raise InvalidStateTransitionError(
                    f"Cannot approve request '{assistance_request.id}' in status "
                    f"'{assistance_request.status}'. Only 'Pending' requests can be approved.",
                    details={
                        "request_id": assistance_request.id,
                        "current_status": assistance_request.status,
                        "attempted_action": "approve",
                    },
                )

            available_usd = fund.allocated_usd - committed_usd - paid_usd
            if available_usd < assistance_request.amount_usd:
                logger.warning(
                    "approval_denied_insufficient_funds request_id=%s fund_id=%s available_usd=%s requested_usd=%s",
                    assistance_request.id,
                    fund.id,
                    format_usd(available_usd),
                    format_usd(assistance_request.amount_usd),
                )
                raise InsufficientFundsError(
                    f"Fund '{fund.name}' has {format_usd(available_usd)} available; "
                    f"request requires {format_usd(assistance_request.amount_usd)}.",
                    details={
                        "request_id": assistance_request.id,
                        "fund_id": fund.id,
                        "available_usd": format_usd(available_usd),
                        "requested_usd": format_usd(assistance_request.amount_usd),
                    },
                )

            assistance_request.status = RequestStatus.APPROVED.value
            assistance_request.decided_by_staff_id = current_staff.staff_id
            assistance_request.decided_at = utc_now()

            updated_committed_usd = committed_usd + assistance_request.amount_usd
            updated_available_usd = fund.allocated_usd - updated_committed_usd - paid_usd
            updated_fund_summary = build_fund_summary(fund, updated_committed_usd, paid_usd)
            self.audit_service.record_event(
                current_staff=current_staff,
                action="request_approved",
                entity_type="assistance_request",
                entity_id=assistance_request.id,
                request_id=assistance_request.id,
                details={
                    "fund_id": fund.id,
                    "amount_usd": format_usd(assistance_request.amount_usd),
                    "committed_after_usd": format_usd(updated_committed_usd),
                    "available_after_usd": format_usd(updated_available_usd),
                },
            )

        logger.info(
            "request_approved outcome=success request_id=%s nonprofit_id=%s staff_id=%s fund_id=%s amount_usd=%s available_after=%s",
            assistance_request.id,
            current_staff.nonprofit_id,
            current_staff.staff_id,
            fund.id,
            format_usd(assistance_request.amount_usd),
            format_usd(updated_available_usd),
        )
        return to_request_output(assistance_request), updated_fund_summary

    def reject_request(
        self, current_staff: AuthenticatedStaff, reject_input: RejectRequestInput
    ) -> RequestOut:
        require_roles(current_staff, StaffRole.PROGRAM_MANAGER)

        with begin_transaction(self.db_session):
            assistance_request = self.repository.get_request(
                current_staff.nonprofit_id,
                reject_input.request_id,
                for_update=True,
            )
            if assistance_request is None:
                raise NotFoundError(
                    f"Assistance request '{reject_input.request_id}' was not found in your nonprofit.",
                    details={"request_id": reject_input.request_id},
                )

            if assistance_request.status != RequestStatus.PENDING.value:
                raise InvalidStateTransitionError(
                    f"Cannot reject request '{assistance_request.id}' in status "
                    f"'{assistance_request.status}'. Only 'Pending' requests can be rejected.",
                    details={
                        "request_id": assistance_request.id,
                        "current_status": assistance_request.status,
                        "attempted_action": "reject",
                    },
                )

            assistance_request.status = RequestStatus.REJECTED.value
            assistance_request.decided_by_staff_id = current_staff.staff_id
            assistance_request.decided_at = utc_now()
            assistance_request.rejection_reason = reject_input.reason
            self.audit_service.record_event(
                current_staff=current_staff,
                action="request_rejected",
                entity_type="assistance_request",
                entity_id=assistance_request.id,
                request_id=assistance_request.id,
                details={
                    "fund_id": assistance_request.fund_id,
                    "rejection_reason": reject_input.reason,
                },
            )

        logger.info(
            "request_rejected outcome=success request_id=%s nonprofit_id=%s staff_id=%s fund_id=%s",
            assistance_request.id,
            current_staff.nonprofit_id,
            current_staff.staff_id,
            assistance_request.fund_id,
        )
        return to_request_output(assistance_request)
