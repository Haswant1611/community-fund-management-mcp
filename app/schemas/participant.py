"""Schemas for nonprofit participant lookups."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.common import EntityId, StrictInput


class ListParticipantsInput(StrictInput):
    query: str | None = Field(default=None, max_length=120)


class GetParticipantInput(StrictInput):
    participant_id: EntityId


class ParticipantOut(BaseModel):
    id: int
    nonprofit_id: int
    full_name: str
    external_ref: str
