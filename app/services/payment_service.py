"""Focused service for recording simulated full-amount payments exactly once."""

from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.errors import (
    InvalidStateTransitionError,
    NotFoundError,
    PaymentAlreadyRecordedError,
)
from app.auth.identity import AuthenticatedStaff, require_roles
from app.config import configure_logging
from app.database.session import begin_transaction
from app.models import Payment, RequestStatus, StaffRole, utc_now
from app.repositories.funding import FundingRepository
from app.schemas import (
    FundSummaryOut,
    PaymentOut,
    RecordPaymentInput,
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


class PaymentService:
    """Business rules for single-execution simulated disbursements."""

    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session
        self.repository = FundingRepository(db_session)
        self.audit_service = AuditService(db_session)

    def record_payment(
        self, current_staff: AuthenticatedStaff, payment_input: RecordPaymentInput
    ) -> tuple[RequestOut, PaymentOut, FundSummaryOut]:
        require_roles(current_staff, StaffRole.FINANCE_STAFF)

        try:
            with begin_transaction(self.db_session):
                assistance_request = self.repository.get_request(
                    current_staff.nonprofit_id,
                    payment_input.request_id,
                    for_update=True,
                )
                if assistance_request is None:
                    raise NotFoundError(
                        f"Assistance request '{payment_input.request_id}' was not found in your nonprofit.",
                        details={"request_id": payment_input.request_id},
                    )

                existing_payment = self.repository.get_payment_for_request(
                    current_staff.nonprofit_id, assistance_request.id
                )
                if (
                    assistance_request.status == RequestStatus.PAID.value
                    or existing_payment is not None
                ):
                    raise PaymentAlreadyRecordedError(
                        f"Payment has already been recorded for request '{assistance_request.id}'.",
                        details={
                            "request_id": assistance_request.id,
                            "payment_id": existing_payment.id if existing_payment else None,
                        },
                    )

                if assistance_request.status != RequestStatus.APPROVED.value:
                    raise InvalidStateTransitionError(
                        f"Cannot record payment for request '{assistance_request.id}' in status "
                        f"'{assistance_request.status}'. Only 'Approved' requests can be paid.",
                        details={
                            "request_id": assistance_request.id,
                            "current_status": assistance_request.status,
                            "attempted_action": "record_payment",
                        },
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

                new_payment = Payment(
                    nonprofit_id=current_staff.nonprofit_id,
                    request_id=assistance_request.id,
                    fund_id=assistance_request.fund_id,
                    amount_usd=assistance_request.amount_usd,
                    recorded_by_staff_id=current_staff.staff_id,
                    reference_code=payment_input.reference_code
                    or f"SIM-{uuid.uuid4().hex[:8].upper()}",
                    paid_at=utc_now(),
                )
                self.repository.add_payment(new_payment)
                assistance_request.status = RequestStatus.PAID.value

                # Move full amount from committed -> paid; available stays unchanged.
                self.db_session.flush()
                committed_usd, paid_usd = self.repository.get_fund_balances(
                    current_staff.nonprofit_id, fund.id
                )
                available_usd = fund.allocated_usd - committed_usd - paid_usd
                updated_fund_summary = build_fund_summary(fund, committed_usd, paid_usd)
                self.audit_service.record_event(
                    current_staff=current_staff,
                    action="payment_recorded",
                    entity_type="payment",
                    entity_id=new_payment.id,
                    request_id=assistance_request.id,
                    details={
                        "fund_id": fund.id,
                        "amount_usd": format_usd(new_payment.amount_usd),
                        "reference_code": new_payment.reference_code,
                        "paid_after_usd": format_usd(paid_usd),
                        "available_after_usd": format_usd(available_usd),
                    },
                )
        except IntegrityError as integrity_error:
            raise PaymentAlreadyRecordedError(
                f"Payment has already been recorded for request '{payment_input.request_id}'.",
                details={"request_id": payment_input.request_id},
            ) from integrity_error

        logger.info(
            "payment_recorded outcome=success payment_id=%s request_id=%s nonprofit_id=%s staff_id=%s fund_id=%s amount_usd=%s available_after=%s",
            new_payment.id,
            assistance_request.id,
            current_staff.nonprofit_id,
            current_staff.staff_id,
            fund.id,
            format_usd(new_payment.amount_usd),
            format_usd(available_usd),
        )
        return (
            to_request_output(assistance_request),
            to_payment_output(new_payment),
            updated_fund_summary,
        )
