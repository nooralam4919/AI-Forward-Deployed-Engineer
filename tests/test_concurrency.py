"""Concurrency tests against real, separate PostgreSQL connections.

These tests do NOT go through the TestClient. Each worker thread gets its
own SessionLocal() (its own real connection and transaction) and calls the
same submit_event() helper the HTTP endpoint uses, so races hit the same
unique constraints and row locks the live API relies on.
"""

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app.events import submit_event
from app.models import Document, Event
from app.schemas import EventIn
from tests.helpers import upsert
WORKERS = 8


def _run_concurrently(jobs):
    """Run (session_factory, company_id, EventIn) jobs in parallel threads."""
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(lambda job: submit_event(job[0], job[1], job[2]), jobs))


def _fresh_session_factory():
    # Imported lazily: the engine is bound to the per-test DATABASE_URL.
    from app.database import SessionLocal

    return SessionLocal


def test_concurrent_same_event_id_yields_one_applied_and_retries(db_session, companies):
    alder_id = companies["alder"]
    event = upsert("race-1", "DOC-RACE", 1, excerpt="Payment terms: net 30 days.")
    payload = EventIn(**event)

    session_factory = _fresh_session_factory()
    statuses = _run_concurrently(
        [(session_factory, alder_id, payload) for _ in range(WORKERS)]
    )

    # Exactly one concurrent caller applies the event; every other caller must
    # get a safe, successful retry classification - never a second apply.
    assert statuses.count("applied") == 1, statuses
    assert set(statuses) <= {"applied", "retry"}, statuses

    events = db_session.execute(
        select(Event).where(Event.company_id == alder_id, Event.document_id == "DOC-RACE")
    ).scalars().all()
    assert len(events) == 1
    assert events[0].event_id == "race-1"
    assert events[0].status == "applied"

    document = db_session.execute(
        select(Document).where(
            Document.company_id == alder_id, Document.document_id == "DOC-RACE"
        )
    ).scalar_one()
    assert document.revision == 1
    assert document.withdrawn is False


def test_concurrent_duplicate_revision_yields_one_applied(db_session, companies):
    alder_id = companies["alder"]
    shared_fields = dict(supplier="Kite Bearings", visibility="operations", excerpt="Payment terms: net 30 days.")
    session_factory = _fresh_session_factory()
    jobs = [
        (
            session_factory,
            alder_id,
            EventIn(**upsert(f"dup-{index}", "DOC-DUP", 4, **shared_fields)),
        )
        for index in range(WORKERS)
    ]

    statuses = _run_concurrently(jobs)

    assert statuses.count("applied") == 1
    assert set(statuses) <= {"applied", "duplicate_revision"}

    revision_rows = db_session.execute(
        select(Event).where(Event.company_id == alder_id, Event.document_id == "DOC-DUP", Event.revision == 4)
    ).scalars().all()
    assert len(revision_rows) == 1


def test_concurrent_revisions_highest_revision_wins(db_session, companies):
    alder_id = companies["alder"]
    shared_fields = dict(supplier="Kite Bearings", visibility="operations", excerpt="Payment terms: net 45 days.")

    session_factory = _fresh_session_factory()

    def job(event_id: str, revision: int):
        return (session_factory, alder_id, EventIn(**upsert(event_id, "DOC-HIGH", revision, **shared_fields)))

    # Mix high and low revisions, repeated, all fired at once.
    jobs = [job(f"high-{index}", 5) for index in range(4)] + [
        job(f"low-{index}", 3) for index in range(4)
    ]
    statuses = _run_concurrently(jobs)

    assert set(statuses) <= {"applied", "stale", "duplicate_revision"}
    assert "applied" in statuses

    document = db_session.execute(
        select(Document).where(
            Document.company_id == alder_id, Document.document_id == "DOC-HIGH"
        )
    ).scalar_one()
    assert document.revision == 5
    assert document.excerpt == shared_fields["excerpt"]

    # The low revision is recorded exactly once; it is "stale" when it
    # arrived after revision 5 was already current, and legitimately
    # "applied" when it briefly was the current state before revision 5
    # landed. Either way the final document state stays at revision 5.
    revision3_rows = db_session.execute(
        select(Event).where(
            Event.company_id == alder_id,
            Event.document_id == "DOC-HIGH",
            Event.revision == 3,
        )
    ).scalars().all()
    assert len(revision3_rows) == 1
    assert revision3_rows[0].status in {"applied", "stale"}
