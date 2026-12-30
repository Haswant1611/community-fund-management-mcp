"""Simulated payment entity enforcing at most one payment per request."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.enums import utc_now

if TYPE_CHECKING:
    from app.models.assistance_request import AssistanceRequest
    from app.models.fund import Fund


class Payment(Base):
    """Simulated full-amount payment record; UNIQUE(request_id) prevents double payment."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount_usd > 0", name="ck_payment_amount_positive"),
        UniqueConstraint("request_id", name="uq_payment_request_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nonprofit_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("nonprofits.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    request_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("assistance_requests.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    fund_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("funds.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    recorded_by_staff_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("staff.id", ondelete="RESTRICT"), nullable=False
    )
    reference_code: Mapped[str] = mapped_column(String(64), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    request: Mapped[AssistanceRequest] = relationship(back_populates="payment")
    fund: Mapped[Fund] = relationship(back_populates="payments")
