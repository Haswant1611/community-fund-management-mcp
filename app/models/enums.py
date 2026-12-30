"""Shared enums and UTC timestamp helper for ORM models."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class StaffRole(StrEnum):
    """Permitted staff roles within a single nonprofit."""

    CASE_WORKER = "case_worker"
    PROGRAM_MANAGER = "program_manager"
    FINANCE_STAFF = "finance_staff"


class RequestStatus(StrEnum):
    """Assistance request lifecycle states."""

    PENDING = "Pending"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    PAID = "Paid"


class AssistanceCategory(StrEnum):
    """Essential expense categories."""

    RENT = "rent"
    UTILITIES = "utilities"
    TRANSPORTATION = "transportation"
    OTHER = "other"
