"""Grant fund entity with fixed exact USD allocation."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.enums import utc_now

if TYPE_CHECKING:
    from app.models.assistance_request import AssistanceRequest
    from app.models.nonprofit import Nonprofit
    from app.models.payment import Payment


class Fund(Base):
    """Fixed-allocation grant fund owned by a nonprofit (amounts stored in exact USD)."""

    __tablename__ = "funds"
    __table_args__ = (CheckConstraint("allocated_usd > 0", name="ck_fund_allocated_positive"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nonprofit_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("nonprofits.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    allocated_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    nonprofit: Mapped[Nonprofit] = relationship(back_populates="funds")
    requests: Mapped[list[AssistanceRequest]] = relationship(back_populates="fund")
    payments: Mapped[list[Payment]] = relationship(back_populates="fund")
