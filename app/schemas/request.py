"""Schemas for emergency assistance request creation, queries, approval, and rejection."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.models import AssistanceCategory, RequestStatus
from app.schemas.common import EntityId, StrictInput, parse_usd_amount


class CreateRequestExternalInput(StrictInput):
    """External USD input schema shown in Swagger UI / API callers.

    Accepts an exact decimal USD string (e.g. ``"300.00"``) and validates it as a
    quantized ``Decimal`` via ``parse_usd_amount``.
    """

    participant_id: EntityId = Field(examples=[1])
    fund_id: EntityId = Field(examples=[1])
    category: AssistanceCategory = Field(examples=[AssistanceCategory.RENT])
    purpose: str = Field(
        min_length=3,
        max_length=300,
        examples=["Emergency rent assistance"],
    )
    amount_usd: str = Field(
        min_length=1,
        max_length=20,
        examples=["300.00"],
        description="Positive USD amount as a decimal string (up to 2 decimal places). Stored as exact NUMERIC(12, 2) USD.",
    )

    @field_validator("purpose")
    @classmethod
    def _validate_purpose(cls, purpose_text: str) -> str:
        cleaned_purpose = purpose_text.strip()
        if len(cleaned_purpose) < 3:
            raise ValueError("purpose must be at least 3 non-whitespace characters.")
        return cleaned_purpose

    @field_validator("amount_usd")
    @classmethod
    def _validate_amount_usd(cls, amount_text: str) -> str:
        parse_usd_amount(amount_text)
        return amount_text.strip()

    def to_internal_input(self) -> CreateRequestInput:
        return CreateRequestInput(
            participant_id=self.participant_id,
            fund_id=self.fund_id,
            category=self.category,
            purpose=self.purpose,
            amount_usd=parse_usd_amount(self.amount_usd),
        )


class CreateRequestInput(StrictInput):
    participant_id: EntityId
    fund_id: EntityId
    category: AssistanceCategory
    purpose: str = Field(min_length=3, max_length=300)
    amount_usd: Decimal = Field(
        description="Positive exact USD amount as Decimal (e.g. Decimal('300.00'))."
    )

    @field_validator("amount_usd", mode="before")
    @classmethod
    def _validate_amount_usd(cls, raw_amount: object) -> Decimal:
        if not isinstance(raw_amount, Decimal):
            raise ValueError("amount_usd must be an exact Decimal value (e.g. Decimal('300.00')).")
        return parse_usd_amount(raw_amount)

    @field_validator("purpose")
    @classmethod
    def _validate_purpose(cls, purpose_text: str) -> str:
        cleaned_purpose = purpose_text.strip()
        if len(cleaned_purpose) < 3:
            raise ValueError("purpose must be at least 3 non-whitespace characters.")
        return cleaned_purpose


class GetRequestInput(StrictInput):
    request_id: EntityId


class ApproveRequestInput(StrictInput):
    request_id: EntityId


class RejectRequestInput(StrictInput):
    request_id: EntityId
    reason: str | None = Field(default=None, max_length=300)


class ListRequestsInput(StrictInput):
    status: RequestStatus | None = None
    fund_id: EntityId | None = None
    participant_id: EntityId | None = None


class RequestOut(BaseModel):
    id: int
    nonprofit_id: int
    participant_id: int
    fund_id: int
    idempotency_key: str
    category: AssistanceCategory
    purpose: str
    amount_usd: str
    status: RequestStatus
    created_by_staff_id: int
    created_at: datetime
    decided_by_staff_id: int | None = None
    decided_at: datetime | None = None
    rejection_reason: str | None = None
