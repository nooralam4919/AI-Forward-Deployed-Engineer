"""Pydantic request schemas (strict validation)."""

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventIn(BaseModel):
    """Body of POST /events.

    Unknown fields are rejected (extra="forbid") so a malformed payload can
    never silently change document state.
    """

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    operation: Literal["upsert", "withdraw"]
    supplier: Optional[str] = None
    visibility: Optional[Literal["operations", "finance"]] = None
    excerpt: Optional[str] = None

    @model_validator(mode="after")
    def check_operation_fields(self) -> "EventIn":
        if self.operation == "upsert":
            missing = [
                name
                for name in ("supplier", "visibility", "excerpt")
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError(
                    "upsert requires supplier, visibility and excerpt; "
                    f"missing: {', '.join(missing)}"
                )
        else:  # withdraw
            present = [
                name
                for name in ("supplier", "visibility", "excerpt")
                if getattr(self, name) is not None
            ]
            if present:
                raise ValueError(
                    "withdraw must omit supplier, visibility and excerpt; "
                    f"unexpected: {', '.join(present)}"
                )
        return self


class AnswerRequest(BaseModel):
    """Body of POST /answers."""

    model_config = ConfigDict(extra="forbid")

    supplier: str = Field(min_length=1)
    question: str
