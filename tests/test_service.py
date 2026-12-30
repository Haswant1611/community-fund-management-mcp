"""Service-layer tests: lifecycle math, RBAC, isolation, retries, validation, concurrency."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.errors import (
    ForbiddenRoleError,
    IdentityMissingError,
    IdentityUnknownError,
    InsufficientFundsError,
    InvalidStateTransitionError,
    NotFoundError,
    PaymentAlreadyRecordedError,
    RequestAlreadyExistsError,
)
from app.auth.identity import AuthenticatedStaff, resolve_staff_identity
from app.models import AssistanceCategory, AssistanceRequest, AuditEvent, Payment, RequestStatus
from app.schemas import (
    ApproveRequestInput,
    CreateRequestInput,
    GetFundInput,
    GetParticipantInput,
    GetRequestInput,
    ListAuditEventsInput,
    ListParticipantsInput,
    RecordPaymentInput,
    RejectRequestInput,
)
from app.services.funding_service import FundingService


def load_staff_actor(session_factory: sessionmaker[Session], staff_code: str) -> AuthenticatedStaff:
    with session_factory() as db_session:
        return resolve_staff_identity(db_session, staff_code)


def test_full_lifecycle_and_exact_usd_math(
    session_factory: sessionmaker[Session],
) -> None:
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    program_manager = load_staff_actor(session_factory, "program_manager_1")
    finance_staff = load_staff_actor(session_factory, "finance_staff_1")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        created_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=1,
                fund_id=1,
                category=AssistanceCategory.RENT,
                purpose="Emergency April rent support",
                amount_usd=Decimal("300.00"),
            ),
        )
        assert isinstance(created_request.id, int)
        assert created_request.id == 2  # Seeded HFA request occupies ID 1.
        assert created_request.idempotency_key.startswith("req-")
        assert created_request.status == RequestStatus.PENDING
        assert created_request.amount_usd == "$300.00"
        assert "amount_cents" not in created_request.model_dump()

        # Submitting a request must NOT reserve funds.
        initial_summary = funding_service.get_funding_summary(case_worker, 1)
        assert initial_summary.totals.allocated_usd == "$10,000.00"
        assert initial_summary.totals.committed_usd == "$0.00"
        assert initial_summary.totals.paid_usd == "$0.00"
        assert initial_summary.totals.available_usd == "$10,000.00"
        assert "available_cents" not in initial_summary.totals.model_dump()

        # Approving reserves full amount: $10,000 -> $9,700 available, $300 committed.
        approved_request, fund_after_approval = funding_service.approve_request(
            program_manager, ApproveRequestInput(request_id=created_request.id)
        )
        assert approved_request.status == RequestStatus.APPROVED
        assert approved_request.decided_by_staff_id == 2
        assert fund_after_approval.committed_usd == "$300.00"
        assert fund_after_approval.paid_usd == "$0.00"
        assert fund_after_approval.available_usd == "$9,700.00"

        # Paying moves $300 from committed -> paid without reducing available again.
        paid_request, recorded_payment, fund_after_payment = funding_service.record_payment(
            finance_staff,
            RecordPaymentInput(request_id=created_request.id, reference_code="SIM-TEST-01"),
        )
        assert paid_request.status == RequestStatus.PAID
        assert isinstance(recorded_payment.id, int)
        assert recorded_payment.amount_usd == "$300.00"
        assert recorded_payment.reference_code == "SIM-TEST-01"
        assert fund_after_payment.committed_usd == "$0.00"
        assert fund_after_payment.paid_usd == "$300.00"
        assert fund_after_payment.available_usd == "$9,700.00"


def test_reject_pending_leaves_funding_unchanged(
    session_factory: sessionmaker[Session],
) -> None:
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    program_manager = load_staff_actor(session_factory, "program_manager_1")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        created_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=2,
                fund_id=2,
                category=AssistanceCategory.TRANSPORTATION,
                purpose="Monthly transit pass",
                amount_usd=Decimal("150.00"),
            ),
        )
        rejected_request = funding_service.reject_request(
            program_manager,
            RejectRequestInput(request_id=created_request.id, reason="Duplicate submission"),
        )
        assert rejected_request.status == RequestStatus.REJECTED
        assert rejected_request.rejection_reason == "Duplicate submission"

        fund_summary = funding_service.get_funding_summary(program_manager, 2)
        assert fund_summary.totals.committed_usd == "$0.00"
        assert fund_summary.totals.paid_usd == "$0.00"
        assert fund_summary.totals.available_usd == "$2,500.00"


def test_insufficient_funding_leaves_state_unchanged(
    session_factory: sessionmaker[Session],
) -> None:
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    program_manager = load_staff_actor(session_factory, "program_manager_1")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        created_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=1,
                fund_id=2,
                category=AssistanceCategory.UTILITIES,
                purpose="Large electric bill arrears",
                amount_usd=Decimal("3000.00"),  # $3,000 > $2,500 available
            ),
        )
        with pytest.raises(InsufficientFundsError):
            funding_service.approve_request(
                program_manager, ApproveRequestInput(request_id=created_request.id)
            )

        reloaded_request, payment_record = funding_service.get_request(
            program_manager, GetRequestInput(request_id=created_request.id)
        )
        assert reloaded_request.status == RequestStatus.PENDING
        assert payment_record is None

        fund_summary = funding_service.get_funding_summary(program_manager, 2)
        assert fund_summary.totals.available_usd == "$2,500.00"
        assert fund_summary.totals.committed_usd == "$0.00"


def test_request_for_9800_after_300_reserved_cannot_be_approved(
    session_factory: sessionmaker[Session],
) -> None:
    """On a $10,000 fund with $300 approved ($9,700 available):
    - raising $9,800 succeeds as Pending (create does not reserve money)
    - approving $9,800 fails with INSUFFICIENT_FUNDS and leaves balances unchanged
    """
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    program_manager = load_staff_actor(session_factory, "program_manager_1")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)

        # First request ($300.00) is approved -> $9,700.00 remains available.
        first_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=1,
                fund_id=1,
                category=AssistanceCategory.RENT,
                purpose="Initial rent help",
                amount_usd=Decimal("300.00"),
            ),
        )
        funding_service.approve_request(
            program_manager, ApproveRequestInput(request_id=first_request.id)
        )

        # Raising $9,800.00 succeeds as Pending because creation does not reserve funds.
        large_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=2,
                fund_id=1,
                category=AssistanceCategory.RENT,
                purpose="Large housing deposit",
                amount_usd=Decimal("9800.00"),
            ),
        )
        assert large_request.status == RequestStatus.PENDING

        # Approving $9,800.00 is blocked because only $9,700.00 is available.
        with pytest.raises(InsufficientFundsError) as exc_info:
            funding_service.approve_request(
                program_manager, ApproveRequestInput(request_id=large_request.id)
            )
        assert (
            exc_info.value.message
            == "Fund 'Housing Stability Grant' has $9,700.00 available; request requires $9,800.00."
        )

        # Request stays Pending and available balance stays $9,700.00.
        reloaded, _ = funding_service.get_request(
            program_manager, GetRequestInput(request_id=large_request.id)
        )
        assert reloaded.status == RequestStatus.PENDING
        summary = funding_service.get_funding_summary(program_manager, 1)
        assert summary.totals.committed_usd == "$300.00"
        assert summary.totals.available_usd == "$9,700.00"


def test_invalid_transitions_and_retry_protection(
    session_factory: sessionmaker[Session],
) -> None:
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    program_manager = load_staff_actor(session_factory, "program_manager_1")
    finance_staff = load_staff_actor(session_factory, "finance_staff_1")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        created_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=1,
                fund_id=1,
                category=AssistanceCategory.RENT,
                purpose="Rent deposit",
                amount_usd=Decimal("500.00"),
            ),
        )

        # Cannot pay a Pending request.
        with pytest.raises(InvalidStateTransitionError):
            funding_service.record_payment(
                finance_staff, RecordPaymentInput(request_id=created_request.id)
            )

        # Approve once succeeds; re-approving an Approved request is idempotent
        # (returns same approved state, zero double-commit, zero extra audit event).
        first_approval, first_fund_summary = funding_service.approve_request(
            program_manager, ApproveRequestInput(request_id=created_request.id)
        )
        second_approval, second_fund_summary = funding_service.approve_request(
            program_manager, ApproveRequestInput(request_id=created_request.id)
        )
        assert second_approval.id == first_approval.id
        assert second_approval.status == RequestStatus.APPROVED
        assert second_approval.decided_at == first_approval.decided_at
        assert second_fund_summary.committed_usd == first_fund_summary.committed_usd == "$500.00"
        assert second_fund_summary.available_usd == first_fund_summary.available_usd == "$9,500.00"

        approval_audit_count = db_session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.request_id == created_request.id,
                AuditEvent.action == "request_approved",
            )
        )
        assert approval_audit_count == 1

        with pytest.raises(InvalidStateTransitionError):
            funding_service.reject_request(
                program_manager, RejectRequestInput(request_id=created_request.id)
            )

        after_approval_summary = funding_service.get_funding_summary(program_manager, 1)
        assert after_approval_summary.totals.committed_usd == "$500.00"

        # Pay once succeeds; retry raises PAYMENT_ALREADY_RECORDED with only 1 payment row.
        funding_service.record_payment(
            finance_staff, RecordPaymentInput(request_id=created_request.id)
        )
        with pytest.raises(PaymentAlreadyRecordedError):
            funding_service.record_payment(
                finance_staff, RecordPaymentInput(request_id=created_request.id)
            )
        with pytest.raises(InvalidStateTransitionError):
            funding_service.approve_request(
                program_manager, ApproveRequestInput(request_id=created_request.id)
            )

        payment_row_count = db_session.scalar(
            select(func.count(Payment.id)).where(Payment.request_id == created_request.id)
        )
        assert payment_row_count == 1
        final_summary = funding_service.get_funding_summary(finance_staff, 1)
        assert final_summary.totals.paid_usd == "$500.00"
        assert final_summary.totals.committed_usd == "$0.00"
        assert final_summary.totals.available_usd == "$9,500.00"


def test_role_restrictions_enforced(
    session_factory: sessionmaker[Session],
) -> None:
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    program_manager = load_staff_actor(session_factory, "program_manager_1")
    finance_staff = load_staff_actor(session_factory, "finance_staff_1")

    create_request_input = CreateRequestInput(
        participant_id=1,
        fund_id=1,
        category=AssistanceCategory.RENT,
        purpose="Role check request",
        amount_usd=Decimal("100.00"),
    )

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        # Only case_worker can create.
        with pytest.raises(ForbiddenRoleError):
            funding_service.create_request(program_manager, create_request_input)
        with pytest.raises(ForbiddenRoleError):
            funding_service.create_request(finance_staff, create_request_input)

        created_request = funding_service.create_request(case_worker, create_request_input)

        # Only program_manager can approve or reject.
        with pytest.raises(ForbiddenRoleError):
            funding_service.approve_request(
                case_worker, ApproveRequestInput(request_id=created_request.id)
            )
        with pytest.raises(ForbiddenRoleError):
            funding_service.approve_request(
                finance_staff, ApproveRequestInput(request_id=created_request.id)
            )
        with pytest.raises(ForbiddenRoleError):
            funding_service.reject_request(
                case_worker, RejectRequestInput(request_id=created_request.id)
            )
        with pytest.raises(ForbiddenRoleError):
            funding_service.reject_request(
                finance_staff, RejectRequestInput(request_id=created_request.id)
            )

        funding_service.approve_request(
            program_manager, ApproveRequestInput(request_id=created_request.id)
        )

        # Only finance_staff can record payments.
        with pytest.raises(ForbiddenRoleError):
            funding_service.record_payment(
                case_worker, RecordPaymentInput(request_id=created_request.id)
            )
        with pytest.raises(ForbiddenRoleError):
            funding_service.record_payment(
                program_manager, RecordPaymentInput(request_id=created_request.id)
            )


def test_cross_nonprofit_isolation(
    session_factory: sessionmaker[Session],
) -> None:
    cb_case_worker = load_staff_actor(session_factory, "case_worker_1")
    cb_program_manager = load_staff_actor(session_factory, "program_manager_1")
    cb_finance_staff = load_staff_actor(session_factory, "finance_staff_1")
    hfa_finance_staff = load_staff_actor(session_factory, "finance_staff_2")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)

        # Lists only return caller's nonprofit records.
        cb_participants = funding_service.list_participants(cb_case_worker, ListParticipantsInput())
        assert all(participant.nonprofit_id == 1 for participant in cb_participants)
        assert {participant.id for participant in cb_participants} == {1, 2, 3}

        cb_funds = funding_service.list_funds(cb_case_worker)
        assert {fund.id for fund in cb_funds} == {1, 2}

        # Cross-tenant read/approve/reject/pay on seeded nonprofit 2 records fail as NOT_FOUND.
        with pytest.raises(NotFoundError):
            funding_service.get_participant(cb_case_worker, GetParticipantInput(participant_id=4))
        with pytest.raises(NotFoundError):
            funding_service.get_fund(cb_case_worker, GetFundInput(fund_id=3))
        with pytest.raises(NotFoundError):
            funding_service.get_request(cb_program_manager, GetRequestInput(request_id=1))

        # Own-nonprofit get_participant and get_fund succeed.
        own_participant = funding_service.get_participant(
            cb_case_worker, GetParticipantInput(participant_id=1)
        )
        assert own_participant.nonprofit_id == 1
        own_fund = funding_service.get_fund(cb_case_worker, GetFundInput(fund_id=1))
        assert own_fund.allocated_usd == "$10,000.00"

        with pytest.raises(NotFoundError):
            funding_service.approve_request(cb_program_manager, ApproveRequestInput(request_id=1))
        with pytest.raises(NotFoundError):
            funding_service.reject_request(cb_program_manager, RejectRequestInput(request_id=1))
        with pytest.raises(NotFoundError):
            funding_service.record_payment(cb_finance_staff, RecordPaymentInput(request_id=1))

        # Cannot create a request referencing another nonprofit's participant or fund.
        with pytest.raises(NotFoundError):
            funding_service.create_request(
                cb_case_worker,
                CreateRequestInput(
                    participant_id=4,
                    fund_id=1,
                    category=AssistanceCategory.RENT,
                    purpose="Cross-tenant participant test",
                    amount_usd=Decimal("100.00"),
                ),
            )
        with pytest.raises(NotFoundError):
            funding_service.create_request(
                cb_case_worker,
                CreateRequestInput(
                    participant_id=1,
                    fund_id=3,
                    category=AssistanceCategory.RENT,
                    purpose="Cross-tenant fund test",
                    amount_usd=Decimal("100.00"),
                ),
            )

        # Own nonprofit finance staff can still read the untouched seed request.
        hfa_request, _ = funding_service.get_request(
            hfa_finance_staff, GetRequestInput(request_id=1)
        )
        assert hfa_request.status == RequestStatus.APPROVED


def test_missing_and_unknown_identity_rejected(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as db_session:
        with pytest.raises(IdentityMissingError):
            resolve_staff_identity(db_session, None)
        with pytest.raises(IdentityMissingError):
            resolve_staff_identity(db_session, "   ")
        with pytest.raises(IdentityUnknownError):
            resolve_staff_identity(db_session, "1")
        with pytest.raises(IdentityUnknownError):
            resolve_staff_identity(db_session, "program_manager_999")
        with pytest.raises(IdentityUnknownError):
            resolve_staff_identity(db_session, "staff-does-not-exist")


@pytest.mark.parametrize(
    "invalid_amount",
    [
        Decimal("0.00"),
        Decimal("-1.00"),
        Decimal("12.345"),
        Decimal("1000000.01"),
        12.34,
        "300.00",
        100,
        True,
    ],
)
def test_invalid_monetary_inputs_rejected(invalid_amount: object) -> None:
    with pytest.raises(ValidationError):
        CreateRequestInput(
            participant_id=1,
            fund_id=1,
            category=AssistanceCategory.RENT,
            purpose="Bad amount test",
            amount_usd=invalid_amount,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    ("amount_usd", "expected_decimal"),
    [
        ("300.00", Decimal("300.00")),
        ("12.5", Decimal("12.50")),
        ("300", Decimal("300.00")),
        ("$1,250.75", Decimal("1250.75")),
        ("0.01", Decimal("0.01")),
    ],
)
def test_usd_string_parses_to_exact_decimal(amount_usd: str, expected_decimal: Decimal) -> None:
    from app.schemas import parse_usd_amount

    assert parse_usd_amount(amount_usd) == expected_decimal


@pytest.mark.parametrize(
    "bad_usd",
    ["", "   ", "0", "0.00", "-10.00", "12.345", "abc", "1000000.01", 12.34, True],
)
def test_invalid_usd_strings_rejected(bad_usd: object) -> None:
    from app.schemas import parse_usd_amount

    with pytest.raises(ValueError):
        parse_usd_amount(bad_usd)  # type: ignore[arg-type]


def test_extra_permission_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        CreateRequestInput.model_validate(
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Injection test",
                "amount_usd": Decimal("10.00"),
                "role": "program_manager",
            }
        )


def test_competing_concurrent_approvals_cannot_overspend(
    session_factory: sessionmaker[Session],
) -> None:
    """Two simultaneous $2,000 approvals on a $2,500 fund: exactly one succeeds."""
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    program_manager = load_staff_actor(session_factory, "program_manager_1")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        first_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=1,
                fund_id=2,
                category=AssistanceCategory.UTILITIES,
                purpose="Concurrent request A",
                amount_usd=Decimal("2000.00"),
            ),
        )
        second_request = funding_service.create_request(
            case_worker,
            CreateRequestInput(
                participant_id=2,
                fund_id=2,
                category=AssistanceCategory.TRANSPORTATION,
                purpose="Concurrent request B",
                amount_usd=Decimal("2000.00"),
            ),
        )
        assert second_request.id == first_request.id + 1

    sync_barrier = threading.Barrier(2)

    def attempt_concurrent_approval(request_id: int) -> str:
        with session_factory() as thread_session:
            thread_service = FundingService(thread_session)
            sync_barrier.wait(timeout=5)
            try:
                thread_service.approve_request(
                    program_manager, ApproveRequestInput(request_id=request_id)
                )
                return "approved"
            except InsufficientFundsError:
                return "insufficient_funds"

    with ThreadPoolExecutor(max_workers=2) as thread_pool:
        approval_outcomes = sorted(
            thread_pool.map(attempt_concurrent_approval, [first_request.id, second_request.id])
        )

    assert approval_outcomes == ["approved", "insufficient_funds"]

    with session_factory() as db_session:
        fund_summary = FundingService(db_session).get_funding_summary(program_manager, 2)
        assert fund_summary.totals.committed_usd == "$2,000.00"
        assert fund_summary.totals.available_usd == "$500.00"


def test_create_request_auto_idempotency_key_and_duplicate_block(
    session_factory: sessionmaker[Session],
) -> None:
    cb_case_worker = load_staff_actor(session_factory, "case_worker_1")
    hfa_case_worker = load_staff_actor(session_factory, "case_worker_2")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        request_input = CreateRequestInput(
            participant_id=1,
            fund_id=1,
            category=AssistanceCategory.RENT,
            purpose="Idempotent rent assistance",
            amount_usd=Decimal("250.00"),
        )
        first_created = funding_service.create_request(cb_case_worker, request_input)
        assert first_created.idempotency_key.startswith("req-")

        with pytest.raises(RequestAlreadyExistsError) as duplicate_exc:
            funding_service.create_request(cb_case_worker, request_input)
        assert duplicate_exc.value.message == "Request already exists."
        assert duplicate_exc.value.details["existing_request_id"] == first_created.id

        # Same participant + fund with different amount succeeds with a distinct key.
        different_input = request_input.model_copy(update={"amount_usd": Decimal("300.00")})
        different_created = funding_service.create_request(cb_case_worker, different_input)
        assert different_created.id != first_created.id
        assert different_created.idempotency_key != first_created.idempotency_key

        # Only 1 audit event was recorded for the deduplicated creation.
        create_audit_count = db_session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.request_id == first_created.id,
                AuditEvent.action == "request_created",
            )
        )
        assert create_audit_count == 1

        # Same payload in a different nonprofit does NOT collide.
        other_nonprofit_created = funding_service.create_request(
            hfa_case_worker,
            CreateRequestInput(
                participant_id=4,
                fund_id=3,
                category=AssistanceCategory.RENT,
                purpose="Idempotent rent assistance",
                amount_usd=Decimal("250.00"),
            ),
        )
        assert other_nonprofit_created.id != first_created.id


def test_client_supplied_idempotency_key_rejected() -> None:
    from app.schemas import CreateRequestExternalInput

    with pytest.raises(ValidationError):
        CreateRequestInput.model_validate(
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Client key internal test",
                "amount_usd": Decimal("100.00"),
                "idempotency_key": "manual-key",
            }
        )
    with pytest.raises(ValidationError):
        CreateRequestExternalInput.model_validate(
            {
                "participant_id": 1,
                "fund_id": 1,
                "category": "rent",
                "purpose": "Client key external test",
                "amount_usd": "100.00",
                "idempotency_key": "manual-key",
            }
        )


def test_concurrent_create_request_with_same_payload_creates_single_row(
    session_factory: sessionmaker[Session],
) -> None:
    """Two simultaneous identical create_request calls must create exactly 1 row."""
    case_worker = load_staff_actor(session_factory, "case_worker_1")
    request_input = CreateRequestInput(
        participant_id=1,
        fund_id=1,
        category=AssistanceCategory.RENT,
        purpose="Concurrent idempotency test",
        amount_usd=Decimal("125.00"),
    )
    sync_barrier = threading.Barrier(2)

    def submit_concurrently(_: int) -> tuple[str, int | None]:
        with session_factory() as thread_session:
            thread_service = FundingService(thread_session)
            sync_barrier.wait(timeout=5)
            try:
                created = thread_service.create_request(case_worker, request_input)
                return "ok", created.id
            except RequestAlreadyExistsError:
                return "duplicate", None

    with ThreadPoolExecutor(max_workers=2) as thread_pool:
        outcomes = list(thread_pool.map(submit_concurrently, [1, 2]))

    assert sorted(status for status, _ in outcomes) == ["duplicate", "ok"]
    returned_ids = {req_id for status, req_id in outcomes if status == "ok"}
    assert len(returned_ids) == 1

    with session_factory() as db_session:
        matching_rows = db_session.scalar(
            select(func.count(AssistanceRequest.id)).where(
                AssistanceRequest.nonprofit_id == 1,
                AssistanceRequest.purpose == "Concurrent idempotency test",
            )
        )
        assert matching_rows == 1
        matching_audits = db_session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.nonprofit_id == 1,
                AuditEvent.action == "request_created",
            )
        )
        assert matching_audits == 1


def test_append_only_audit_events_and_tenant_isolation(
    session_factory: sessionmaker[Session],
) -> None:
    cb_case_worker = load_staff_actor(session_factory, "case_worker_1")
    cb_program_manager = load_staff_actor(session_factory, "program_manager_1")
    cb_finance_staff = load_staff_actor(session_factory, "finance_staff_1")
    hfa_program_manager = load_staff_actor(session_factory, "program_manager_2")

    with session_factory() as db_session:
        funding_service = FundingService(db_session)
        created_request = funding_service.create_request(
            cb_case_worker,
            CreateRequestInput(
                participant_id=1,
                fund_id=2,
                category=AssistanceCategory.TRANSPORTATION,
                purpose="Bus pass audit check",
                amount_usd=Decimal("100.00"),
            ),
        )
        funding_service.approve_request(
            cb_program_manager, ApproveRequestInput(request_id=created_request.id)
        )
        funding_service.record_payment(
            cb_finance_staff, RecordPaymentInput(request_id=created_request.id)
        )

        # Failed approval (insufficient funds) must NOT emit an audit event.
        oversized_request = funding_service.create_request(
            cb_case_worker,
            CreateRequestInput(
                participant_id=2,
                fund_id=2,
                category=AssistanceCategory.UTILITIES,
                purpose="Too large request",
                amount_usd=Decimal("3000.00"),
            ),
        )
        with pytest.raises(InsufficientFundsError):
            funding_service.approve_request(
                cb_program_manager, ApproveRequestInput(request_id=oversized_request.id)
            )

        lifecycle_events = funding_service.list_audit_events(
            cb_finance_staff, ListAuditEventsInput(request_id=created_request.id)
        )
        assert {event.action for event in lifecycle_events} == {
            "request_created",
            "request_approved",
            "payment_recorded",
        }
        assert len(lifecycle_events) == 3
        assert all(isinstance(event.id, int) for event in lifecycle_events)

        oversized_events = funding_service.list_audit_events(
            cb_program_manager, ListAuditEventsInput(request_id=oversized_request.id)
        )
        assert [event.action for event in oversized_events] == ["request_created"]

        # Another nonprofit sees zero events from Community Bridge.
        cross_tenant_events = funding_service.list_audit_events(
            hfa_program_manager, ListAuditEventsInput(request_id=created_request.id)
        )
        assert cross_tenant_events == []
