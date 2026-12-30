"""Nonprofit tenant entity."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.enums import utc_now

if TYPE_CHECKING:
    from app.models.assistance_request import AssistanceRequest
    from app.models.fund import Fund
    from app.models.participant import Participant
    from app.models.staff import Staff


class Nonprofit(Base):
    """Tenant organization owning staff, participants, funds, and requests."""

    __tablename__ = "nonprofits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    staff: Mapped[list[Staff]] = relationship(back_populates="nonprofit")
    participants: Mapped[list[Participant]] = relationship(back_populates="nonprofit")
    funds: Mapped[list[Fund]] = relationship(back_populates="nonprofit")
    requests: Mapped[list[AssistanceRequest]] = relationship(back_populates="nonprofit")
