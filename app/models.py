"""SQLAlchemy models for the pilot database.

Three tables:

* companies  - the two pilot tenants (Alder, Birch), seeded by a migration.
* events     - an append-only record of every accepted feed event.
* documents  - the CURRENT state of each document (latest revision only).

Storing only the latest revision per document is what makes the answers
API unable to "fall back" to an older revision: an inaccessible latest
revision removes the document from the answer entirely.
"""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)


class Document(Base):
    """Current state of one document within one company."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("company_id", "document_id", name="uq_documents_company_document"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    # True when the highest revision of this document is a withdrawal
    # (a "tombstone": delayed lower revisions must not resurrect the document).
    withdrawn: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supplier: Mapped[str | None] = mapped_column(String(256), nullable=True)
    visibility: Mapped[str | None] = mapped_column(String(16), nullable=True)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Event(Base):
    """Audit record of one accepted feed event.

    Two unique constraints implement the deduplication rules under
    concurrency:

    * (company_id, event_id)                 -> retry / changed-contents 409
    * (company_id, document_id, revision)    -> duplicate_revision / conflicting-contents 409
    """

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("company_id", "event_id", name="uq_events_company_event"),
        UniqueConstraint(
            "company_id", "document_id", "revision", name="uq_events_company_document_revision"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    document_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    # SHA-256 of the canonical (sorted keys) JSON of the business fields:
    # operation, supplier, visibility, excerpt.
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # "applied" or "stale" - what this event did to document state.
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
