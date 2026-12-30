"""Schemas for grant fund lookups and derived balance summaries (USD outputs only)."""

from __future__ import annotations

from pydantic import BaseModel

from app.schemas.common import EntityId, StrictInput


class GetFundInput(StrictInput):
    fund_id: EntityId


class GetFundSummaryInput(StrictInput):
    fund_id: EntityId | None = None


class FundSummaryOut(BaseModel):
    id: int
    nonprofit_id: int
    name: str
    allocated_usd: str
    committed_usd: str
    paid_usd: str
    available_usd: str


class FundingTotalsOut(BaseModel):
    allocated_usd: str
    committed_usd: str
    paid_usd: str
    available_usd: str


class FundingSummaryOut(BaseModel):
    nonprofit_id: int
    totals: FundingTotalsOut
    funds: list[FundSummaryOut]
