"""Focused read-only service for identity, participants, funds, and funding summaries."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.auth.errors import NotFoundError
from app.auth.identity import AuthenticatedStaff
from app.config import configure_logging
from app.repositories.funding import FundingRepository
from app.schemas import (
    ZERO_USD,
    FundingSummaryOut,
    FundingTotalsOut,
    FundSummaryOut,
    GetFundInput,
    GetParticipantInput,
    ListParticipantsInput,
    ParticipantOut,
    StaffIdentityOut,
    format_usd,
)
from app.services.mappers import build_fund_summary, to_participant_output

logger = configure_logging()


class DirectoryService:
    """Tenant-scoped lookup and funding summary queries for all staff roles."""

    def __init__(self, db_session: Session) -> None:
        self.repository = FundingRepository(db_session)

    def whoami(self, current_staff: AuthenticatedStaff) -> StaffIdentityOut:
        return StaffIdentityOut(
            staff_id=current_staff.staff_id,
            staff_code=current_staff.staff_code,
            name=current_staff.name,
            email=current_staff.email,
            role=current_staff.role,
            nonprofit_id=current_staff.nonprofit_id,
            nonprofit_name=current_staff.nonprofit_name,
        )

    def get_participant(
        self, current_staff: AuthenticatedStaff, lookup_input: GetParticipantInput
    ) -> ParticipantOut:
        participant = self.repository.get_participant(
            current_staff.nonprofit_id, lookup_input.participant_id
        )
        if participant is None:
            logger.warning(
                "participant_not_found_or_cross_tenant staff_id=%s nonprofit_id=%s participant_id=%s",
                current_staff.staff_id,
                current_staff.nonprofit_id,
                lookup_input.participant_id,
            )
            raise NotFoundError(
                f"Participant '{lookup_input.participant_id}' was not found in your nonprofit.",
                details={"participant_id": lookup_input.participant_id},
            )
        return to_participant_output(participant)

    def list_participants(
        self, current_staff: AuthenticatedStaff, search_input: ListParticipantsInput
    ) -> list[ParticipantOut]:
        participants = self.repository.list_participants(
            current_staff.nonprofit_id, search_input.query
        )
        return [to_participant_output(participant) for participant in participants]

    def get_fund(
        self, current_staff: AuthenticatedStaff, lookup_input: GetFundInput
    ) -> FundSummaryOut:
        fund = self.repository.get_fund(current_staff.nonprofit_id, lookup_input.fund_id)
        if fund is None:
            logger.warning(
                "fund_not_found_or_cross_tenant staff_id=%s nonprofit_id=%s fund_id=%s",
                current_staff.staff_id,
                current_staff.nonprofit_id,
                lookup_input.fund_id,
            )
            raise NotFoundError(
                f"Fund '{lookup_input.fund_id}' was not found in your nonprofit.",
                details={"fund_id": lookup_input.fund_id},
            )
        committed_usd, paid_usd = self.repository.get_fund_balances(
            current_staff.nonprofit_id, fund.id
        )
        return build_fund_summary(fund, committed_usd, paid_usd)

    def list_funds(self, current_staff: AuthenticatedStaff) -> list[FundSummaryOut]:
        funds = self.repository.list_funds(current_staff.nonprofit_id)
        # Single batched lookup avoids N+1 balance queries across all funds.
        balances_by_fund = self.repository.get_all_fund_balances(current_staff.nonprofit_id)
        return [
            build_fund_summary(
                fund,
                balances_by_fund.get(fund.id, (ZERO_USD, ZERO_USD))[0],
                balances_by_fund.get(fund.id, (ZERO_USD, ZERO_USD))[1],
            )
            for fund in funds
        ]

    def get_funding_summary(
        self, current_staff: AuthenticatedStaff, fund_id: int | None = None
    ) -> FundingSummaryOut:
        if fund_id is not None:
            fund = self.repository.get_fund(current_staff.nonprofit_id, fund_id)
            if fund is None:
                logger.warning(
                    "fund_not_found_or_cross_tenant staff_id=%s nonprofit_id=%s fund_id=%s",
                    current_staff.staff_id,
                    current_staff.nonprofit_id,
                    fund_id,
                )
                raise NotFoundError(
                    f"Fund '{fund_id}' was not found in your nonprofit.",
                    details={"fund_id": fund_id},
                )
            committed_usd, paid_usd = self.repository.get_fund_balances(
                current_staff.nonprofit_id, fund.id
            )
            fund_rows = [(fund, committed_usd, paid_usd)]
        else:
            funds = self.repository.list_funds(current_staff.nonprofit_id)
            balances_by_fund = self.repository.get_all_fund_balances(current_staff.nonprofit_id)
            fund_rows = [
                (
                    fund,
                    balances_by_fund.get(fund.id, (ZERO_USD, ZERO_USD))[0],
                    balances_by_fund.get(fund.id, (ZERO_USD, ZERO_USD))[1],
                )
                for fund in funds
            ]

        total_allocated_usd = sum((fund.allocated_usd for fund, _, _ in fund_rows), ZERO_USD)
        total_committed_usd = sum((committed for _, committed, _ in fund_rows), ZERO_USD)
        total_paid_usd = sum((paid for _, _, paid in fund_rows), ZERO_USD)
        total_available_usd = total_allocated_usd - total_committed_usd - total_paid_usd
        fund_summaries = [
            build_fund_summary(fund, committed, paid) for fund, committed, paid in fund_rows
        ]

        return FundingSummaryOut(
            nonprofit_id=current_staff.nonprofit_id,
            totals=FundingTotalsOut(
                allocated_usd=format_usd(total_allocated_usd),
                committed_usd=format_usd(total_committed_usd),
                paid_usd=format_usd(total_paid_usd),
                available_usd=format_usd(total_available_usd),
            ),
            funds=fund_summaries,
        )
