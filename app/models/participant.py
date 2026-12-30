"""Participant entity eligible for emergency assistance within a nonprofit."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.enums import utc_now

if TYPE_CHECKING:
    from app.models.assistance_request import AssistanceRequest
    from app.models.nonprofit import Nonprofit


class Participant(Base):
    """Existing nonprofit participant eligible to receive emergency assistance."""

    __tablename__ = "participants"
    __table_args__ = (
        UniqueConstraint("nonprofit_id", "external_ref", name="uq_participant_nonprofit_ref"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nonprofit_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("nonprofits.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    external_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    nonprofit: Mapped[Nonprofit] = relationship(back_populates="participants")
    requests: Mapped[list[AssistanceRequest]] = relationship(back_populates="participant")
