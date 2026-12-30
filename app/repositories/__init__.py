"""Tenant-scoped SQLAlchemy repositories."""

from app.repositories.funding import FundingRepository
from app.repositories.staff import StaffRepository

__all__ = ["FundingRepository", "StaffRepository"]
