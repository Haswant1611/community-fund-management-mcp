"""Data access for staff and nonprofit identity records."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Nonprofit, Staff


class StaffRepository:
    """Repository encapsulating identity lookups outside the auth layer."""

    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def get_staff_with_nonprofit(self, staff_code: str) -> tuple[Staff, Nonprofit] | None:
        staff_lookup_query = (
            select(Staff, Nonprofit)
            .join(Nonprofit, Staff.nonprofit_id == Nonprofit.id)
            .where(Staff.staff_code == staff_code)
        )
        row = self.db_session.execute(staff_lookup_query).first()
        if row is None:
            return None
        staff_record, nonprofit_record = row
        return staff_record, nonprofit_record
