"""Deterministic synthetic seed data for two nonprofits.

Executed via ``scripts/seed_reset.py`` — intentionally separate from normal
MCP server and FastAPI startup. All primary keys are PostgreSQL auto-increment
integers; after ``reset=True`` the seeded IDs are deterministically:

Nonprofits:
    1 = Community Bridge
    2 = Harborview Family Aid

Staff (PK id / unique header staff_code):
    1 / case_worker_1     = Maya Patel (case_worker, nonprofit 1)
    2 / program_manager_1 = Jordan Lee (program_manager, nonprofit 1)
    3 / finance_staff_1   = Samira Chen (finance_staff, nonprofit 1)
    4 / case_worker_2     = Priya Nair (case_worker, nonprofit 2)
    5 / program_manager_2 = Carlos Diaz (program_manager, nonprofit 2)
    6 / finance_staff_2   = Hannah Kim (finance_staff, nonprofit 2)

Participants:
    1 = Elena Morales (CB-1001, nonprofit 1)
    2 = Marcus Wright (CB-1002, nonprofit 1)
    3 = Devon Brooks (CB-1003, nonprofit 1)
    4 = Noah Bennett (HFA-2001, nonprofit 2)
    5 = Aisha Omar (HFA-2002, nonprofit 2)

Funds:
    1 = Housing Stability Grant ($10,000.00, nonprofit 1)
    2 = Transit & Utilities Relief ($2,500.00, nonprofit 1)
    3 = Family Emergency Fund ($5,000.00, nonprofit 2)

Requests:
    1 = Emergency winter heating bill assistance ($400.00, Approved, nonprofit 2)
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.database.session import Base, get_engine, init_db
from app.models import (
    AssistanceCategory,
    AssistanceRequest,
    Fund,
    Nonprofit,
    Participant,
    RequestStatus,
    Staff,
    StaffRole,
)
from app.services.request_service import build_request_idempotency_key

SEED_TIMESTAMP = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


def seed_database(engine: Engine | None = None, *, reset: bool = True) -> dict[str, int]:
    """Drop/recreate tables (when ``reset=True``) and insert synthetic fixture data."""
    import app.models  # noqa: F401 - register metadata

    target_engine = engine or get_engine()
    if reset:
        Base.metadata.drop_all(bind=target_engine)
    init_db(target_engine)

    with Session(bind=target_engine) as session:
        cb_nonprofit = Nonprofit(name="Community Bridge", created_at=SEED_TIMESTAMP)
        hfa_nonprofit = Nonprofit(name="Harborview Family Aid", created_at=SEED_TIMESTAMP)
        nonprofits = [cb_nonprofit, hfa_nonprofit]
        session.add_all(nonprofits)
        session.flush()

        # Community Bridge staff (IDs 1, 2, 3 after reset)
        cb_case = Staff(
            staff_code=f"{StaffRole.CASE_WORKER.value}_{cb_nonprofit.id}",
            nonprofit_id=cb_nonprofit.id,
            name="Maya Patel",
            email="maya.patel@communitybridge.example",
            role=StaffRole.CASE_WORKER.value,
            created_at=SEED_TIMESTAMP,
        )
        cb_mgr = Staff(
            staff_code=f"{StaffRole.PROGRAM_MANAGER.value}_{cb_nonprofit.id}",
            nonprofit_id=cb_nonprofit.id,
            name="Jordan Lee",
            email="jordan.lee@communitybridge.example",
            role=StaffRole.PROGRAM_MANAGER.value,
            created_at=SEED_TIMESTAMP,
        )
        cb_fin = Staff(
            staff_code=f"{StaffRole.FINANCE_STAFF.value}_{cb_nonprofit.id}",
            nonprofit_id=cb_nonprofit.id,
            name="Samira Chen",
            email="samira.chen@communitybridge.example",
            role=StaffRole.FINANCE_STAFF.value,
            created_at=SEED_TIMESTAMP,
        )
        # Harborview Family Aid staff (IDs 4, 5, 6 after reset)
        hfa_case = Staff(
            staff_code=f"{StaffRole.CASE_WORKER.value}_{hfa_nonprofit.id}",
            nonprofit_id=hfa_nonprofit.id,
            name="Priya Nair",
            email="priya.nair@harborview.example",
            role=StaffRole.CASE_WORKER.value,
            created_at=SEED_TIMESTAMP,
        )
        hfa_mgr = Staff(
            staff_code=f"{StaffRole.PROGRAM_MANAGER.value}_{hfa_nonprofit.id}",
            nonprofit_id=hfa_nonprofit.id,
            name="Carlos Diaz",
            email="carlos.diaz@harborview.example",
            role=StaffRole.PROGRAM_MANAGER.value,
            created_at=SEED_TIMESTAMP,
        )
        hfa_fin = Staff(
            staff_code=f"{StaffRole.FINANCE_STAFF.value}_{hfa_nonprofit.id}",
            nonprofit_id=hfa_nonprofit.id,
            name="Hannah Kim",
            email="hannah.kim@harborview.example",
            role=StaffRole.FINANCE_STAFF.value,
            created_at=SEED_TIMESTAMP,
        )
        staff_members = [cb_case, cb_mgr, cb_fin, hfa_case, hfa_mgr, hfa_fin]
        session.add_all(staff_members)
        session.flush()

        participants = [
            # Community Bridge (IDs 1, 2, 3 after reset)
            Participant(
                nonprofit_id=cb_nonprofit.id,
                full_name="Elena Morales",
                external_ref="CB-1001",
                created_at=SEED_TIMESTAMP,
            ),
            Participant(
                nonprofit_id=cb_nonprofit.id,
                full_name="Marcus Wright",
                external_ref="CB-1002",
                created_at=SEED_TIMESTAMP,
            ),
            Participant(
                nonprofit_id=cb_nonprofit.id,
                full_name="Devon Brooks",
                external_ref="CB-1003",
                created_at=SEED_TIMESTAMP,
            ),
            # Harborview Family Aid (IDs 4, 5 after reset)
            Participant(
                nonprofit_id=hfa_nonprofit.id,
                full_name="Noah Bennett",
                external_ref="HFA-2001",
                created_at=SEED_TIMESTAMP,
            ),
            Participant(
                nonprofit_id=hfa_nonprofit.id,
                full_name="Aisha Omar",
                external_ref="HFA-2002",
                created_at=SEED_TIMESTAMP,
            ),
        ]
        session.add_all(participants)
        session.flush()
        hfa_participant_01 = participants[3]

        funds = [
            Fund(
                nonprofit_id=cb_nonprofit.id,
                name="Housing Stability Grant",
                allocated_usd=Decimal("10000.00"),  # ID 1 after reset
                created_at=SEED_TIMESTAMP,
            ),
            Fund(
                nonprofit_id=cb_nonprofit.id,
                name="Transit & Utilities Relief",
                allocated_usd=Decimal("2500.00"),  # ID 2 after reset
                created_at=SEED_TIMESTAMP,
            ),
            Fund(
                nonprofit_id=hfa_nonprofit.id,
                name="Family Emergency Fund",
                allocated_usd=Decimal("5000.00"),  # ID 3 after reset
                created_at=SEED_TIMESTAMP,
            ),
        ]
        session.add_all(funds)
        session.flush()
        hfa_emergency_fund = funds[2]

        requests = [
            # Pre-existing approved request in nonprofit 2 (ID 1 after reset)
            # so cross-tenant isolation can be tested immediately.
            AssistanceRequest(
                nonprofit_id=hfa_nonprofit.id,
                participant_id=hfa_participant_01.id,
                fund_id=hfa_emergency_fund.id,
                idempotency_key=build_request_idempotency_key(
                    nonprofit_id=hfa_nonprofit.id,
                    participant_id=hfa_participant_01.id,
                    fund_id=hfa_emergency_fund.id,
                    category=AssistanceCategory.UTILITIES.value,
                    purpose="Emergency winter heating bill assistance",
                    amount_usd=Decimal("400.00"),
                ),
                category=AssistanceCategory.UTILITIES.value,
                purpose="Emergency winter heating bill assistance",
                amount_usd=Decimal("400.00"),
                status=RequestStatus.APPROVED.value,
                created_by_staff_id=hfa_case.id,
                created_at=SEED_TIMESTAMP,
                decided_by_staff_id=hfa_mgr.id,
                decided_at=SEED_TIMESTAMP,
            ),
        ]
        session.add_all(requests)
        session.commit()

    return {
        "nonprofits": len(nonprofits),
        "staff": len(staff_members),
        "participants": len(participants),
        "funds": len(funds),
        "requests": len(requests),
    }
