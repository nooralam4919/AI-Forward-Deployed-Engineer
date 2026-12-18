"""Ingestion logic for POST /events.

Every incoming event goes through apply_event() inside a single database
transaction, so the event record and the document update are atomic: either
both happen or neither does.

Concurrency safety does not depend on session state (no advisory locks, no
SET statements). It relies on row locks and unique constraints:

* SELECT ... FOR UPDATE on the document row serializes writers per document.
* UNIQUE (company_id, event_id) catches concurrent retries of one event.
* UNIQUE (company_id, document_id, revision) catches concurrent duplicates
  of one document revision.
When a concurrent writer wins such a race, the loser gets an IntegrityError,
rolls back, and retries once - after which the winning row is visible and
the normal retry / duplicate_revision / 409 classification applies.
"""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Document, Event
from app.schemas import EventIn


class EventConflict(Exception):
    """The incoming event contradicts an event we already recorded (HTTP 409)."""


def _payload_hash(event: EventIn) -> str:
    """Hash of the business fields (operation, supplier, visibility, excerpt).

    Sorting the JSON keys makes the hash independent of key order, which is
    exactly how the spec defines a retry: same values, any order.
    """
    payload = {
        "operation": event.operation,
        "supplier": event.supplier,
        "visibility": event.visibility,
        "excerpt": event.excerpt,
    }
    canonical = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def apply_event(session: Session, company_id: int, event: EventIn) -> str:
    """Apply one event and return its machine-readable status:
    applied | stale | retry | duplicate_revision.
    """
    payload_hash = _payload_hash(event)

    # Rule: same event_id already recorded.
    same_id = session.execute(
        select(Event).where(Event.company_id == company_id, Event.event_id == event.event_id)
    ).scalar_one_or_none()
    if same_id is not None:
        same_values = (
            same_id.document_id == event.document_id
            and same_id.revision == event.revision
            and same_id.payload_hash == payload_hash
        )
        if same_values:
            return "retry"  # successful response, nothing reapplied
        raise EventConflict(
            f"event_id {event.event_id!r} was already recorded with different contents"
        )

    # Rule: same document + revision already recorded under another event_id.
    same_revision = session.execute(
        select(Event).where(
            Event.company_id == company_id,
            Event.document_id == event.document_id,
            Event.revision == event.revision,
        )
    ).scalar_one_or_none()
    if same_revision is not None:
        if same_revision.payload_hash == payload_hash:
            # If that recorded row carries THIS event_id, the caller is
            # retrying its own event (a concurrent request may have committed
            # it between our two SELECTs); otherwise it is a new event that
            # duplicates a revision we already stored.
            return "retry" if same_revision.event_id == event.event_id else "duplicate_revision"
        raise EventConflict(
            f"document {event.document_id!r} revision {event.revision} "
            "was already recorded with different contents"
        )

    # Lock the document row so concurrent writers to the same document are
    # serialized and the highest revision always wins.
    document = session.execute(
        select(Document)
        .where(Document.company_id == company_id, Document.document_id == event.document_id)
        .with_for_update()
    ).scalar_one_or_none()

    if document is None:
        # First event ever for this document. A concurrent insert of the same
        # document violates uq_documents_company_document; submit_event()
        # retries and lands in the branch above or here on the second pass.
        document = Document(
            company_id=company_id,
            document_id=event.document_id,
            revision=event.revision,
            withdrawn=event.operation == "withdraw",
            supplier=event.supplier,
            visibility=event.visibility,
            excerpt=event.excerpt,
        )
        session.add(document)
        session.flush()
        status = "applied"
    elif event.revision < document.revision:
        # Older revision: record it as stale and leave current state alone.
        # (If the current state is a withdrawal tombstone, this also means a
        # delayed record cannot resurrect the document.)
        status = "stale"
    else:
        # Strictly higher revision (equal is impossible here - it would have
        # matched the same_revision check above).
        status = "applied"
        document.revision = event.revision
        document.withdrawn = event.operation == "withdraw"
        document.supplier = event.supplier
        document.visibility = event.visibility
        document.excerpt = event.excerpt

    session.add(
        Event(
            company_id=company_id,
            event_id=event.event_id,
            document_id=event.document_id,
            revision=event.revision,
            operation=event.operation,
            payload_hash=payload_hash,
            status=status,
        )
    )
    return status


def submit_event(session_factory, company_id: int, event: EventIn) -> str:
    """Run apply_event in its own transaction, retrying bounded times.

    A concurrent request may commit the same unique rows between our SELECTs
    and our INSERT, which surfaces as an IntegrityError. Rolling back and
    restarting re-runs the classification against the now-visible rows, so the
    caller gets a proper retry / duplicate_revision / conflict answer. Used by
    the HTTP endpoint and by the concurrency tests (which call it with real,
    separate PostgreSQL connections).
    """
    last_error: IntegrityError | None = None
    for _ in range(5):
        try:
            with session_factory() as session:
                with session.begin():
                    return apply_event(session, company_id, event)
        except IntegrityError as error:  # a concurrent request won the insert
            last_error = error
    raise last_error  # pragma: no cover - caller may retry the same event safely
