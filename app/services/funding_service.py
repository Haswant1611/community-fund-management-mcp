"""Thin facade composing focused domain services (no business logic here)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.auth.identity import AuthenticatedStaff
from app.schemas import (
    ApproveRequestInput,
    AuditEventOut,
    CreateRequestInput,
    FundingSummaryOut,
    FundSummaryOut,
    GetFundInput,
    GetParticipantInput,
    GetRequestInput,
    ListAuditEventsInput,
    ListParticipantsInput,
    ListRequestsInput,
    ParticipantOut,
    PaymentOut,
    RecordPaymentInput,
    RejectRequestInput,
    RequestOut,
    StaffIdentityOut,
)
from app.services.audit_service import AuditService
from app.services.directory_service import DirectoryService
from app.services.payment_service import PaymentService
from app.services.request_service import RequestService


class FundingService:
    """Facade delegating to focused Directory, Request, Payment, and Audit services."""

    def __init__(self, db_session: Session) -> None:
        self.directory = DirectoryService(db_session)
        self.requests = RequestService(db_session)
        self.payments = PaymentService(db_session)
        self.audit = AuditService(db_session)

    def whoami(self, current_staff: AuthenticatedStaff) -> StaffIdentityOut:
        return self.directory.whoami(current_staff)

    def get_participant(
        self, current_staff: AuthenticatedStaff, lookup_input: GetParticipantInput
    ) -> ParticipantOut:
        return self.directory.get_participant(current_staff, lookup_input)

    def list_participants(
        self, current_staff: AuthenticatedStaff, search_input: ListParticipantsInput
    ) -> list[ParticipantOut]:
        return self.directory.list_participants(current_staff, search_input)

    def get_fund(
        self, current_staff: AuthenticatedStaff, lookup_input: GetFundInput
    ) -> FundSummaryOut:
        return self.directory.get_fund(current_staff, lookup_input)

    def list_funds(self, current_staff: AuthenticatedStaff) -> list[FundSummaryOut]:
        return self.directory.list_funds(current_staff)

    def get_funding_summary(
        self, current_staff: AuthenticatedStaff, fund_id: int | None = None
    ) -> FundingSummaryOut:
        return self.directory.get_funding_summary(current_staff, fund_id=fund_id)

    def create_request(
        self, current_staff: AuthenticatedStaff, request_input: CreateRequestInput
    ) -> RequestOut:
        return self.requests.create_request(current_staff, request_input)

    def get_request(
        self, current_staff: AuthenticatedStaff, lookup_input: GetRequestInput
    ) -> tuple[RequestOut, PaymentOut | None]:
        return self.requests.get_request(current_staff, lookup_input)

    def list_requests(
        self, current_staff: AuthenticatedStaff, filter_input: ListRequestsInput
    ) -> list[RequestOut]:
        return self.requests.list_requests(current_staff, filter_input)

    def approve_request(
        self, current_staff: AuthenticatedStaff, approve_input: ApproveRequestInput
    ) -> tuple[RequestOut, FundSummaryOut]:
        return self.requests.approve_request(current_staff, approve_input)

    def reject_request(
        self, current_staff: AuthenticatedStaff, reject_input: RejectRequestInput
    ) -> RequestOut:
        return self.requests.reject_request(current_staff, reject_input)

    def record_payment(
        self, current_staff: AuthenticatedStaff, payment_input: RecordPaymentInput
    ) -> tuple[RequestOut, PaymentOut, FundSummaryOut]:
        return self.payments.record_payment(current_staff, payment_input)

    def list_audit_events(
        self, current_staff: AuthenticatedStaff, filter_input: ListAuditEventsInput
    ) -> list[AuditEventOut]:
        return self.audit.list_audit_events(current_staff, filter_input)
