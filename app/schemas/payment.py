"""Schemas for simulated full-amount payment recording."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import EntityId, StrictInput


class RecordPaymentInput(StrictInput):
    request_id: EntityId
    reference_code: str | None = Field(default=None, min_length=1, max_length=64)


class PaymentOut(BaseModel):
    id: int
    nonprofit_id: int
    request_id: int
    fund_id: int
    amount_usd: str
    recorded_by_staff_id: int
    reference_code: str
    paid_at: datetime
