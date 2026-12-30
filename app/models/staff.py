"""Staff entity representing a nonprofit employee with a single role."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.enums import utc_now

if TYPE_CHECKING:
    from app.models.nonprofit import Nonprofit


class Staff(Base):
    """Staff member resolved server-side from trusted unique staff_code or JWT sub."""

    __tablename__ = "staff"
    __table_args__ = (
        CheckConstraint(
            "role IN ('case_worker', 'program_manager', 'finance_staff')",
            name="ck_staff_role",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    staff_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    nonprofit_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("nonprofits.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    nonprofit: Mapped[Nonprofit] = relationship(back_populates="staff")
