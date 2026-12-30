"""Assistance request entity with strict state and idempotency constraints."""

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
from app.models.enums import RequestStatus, utc_now

if TYPE_CHECKING:
    from app.models.fund import Fund
    from app.models.nonprofit import Nonprofit
    from app.models.participant import Participant
    from app.models.payment import Payment


class AssistanceRequest(Base):
    """Immutable emergency assistance request with strict lifecycle status."""

    __tablename__ = "assistance_requests"
    __table_args__ = (
        CheckConstraint("amount_usd > 0", name="ck_request_amount_positive"),
        CheckConstraint(
            "category IN ('rent', 'utilities', 'transportation', 'other')",
            name="ck_request_category",
        ),
        CheckConstraint(
            "status IN ('Pending', 'Approved', 'Rejected', 'Paid')",
            name="ck_request_status",
        ),
        UniqueConstraint(
            "nonprofit_id",
            "idempotency_key",
            name="uq_request_nonprofit_idempotency_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nonprofit_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("nonprofits.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    participant_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("participants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    fund_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("funds.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    purpose: Mapped[str] = mapped_column(String(300), nullable=False)
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=RequestStatus.PENDING.value
    )
    created_by_staff_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("staff.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    decided_by_staff_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("staff.id", ondelete="RESTRICT"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)

    nonprofit: Mapped[Nonprofit] = relationship(back_populates="requests")
    participant: Mapped[Participant] = relationship(back_populates="requests")
    fund: Mapped[Fund] = relationship(back_populates="requests")
    payment: Mapped[Payment | None] = relationship(back_populates="request", uselist=False)
