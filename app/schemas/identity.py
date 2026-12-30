"""Schemas for authenticated staff identity responses."""

from __future__ import annotations

from pydantic import BaseModel

from app.models import StaffRole


class StaffIdentityOut(BaseModel):
    staff_id: int
    staff_code: str
    name: str
    email: str
    role: StaffRole
    nonprofit_id: int
    nonprofit_name: str
