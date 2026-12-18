"""Tests for POST /events: revisions, withdrawals, dedup and validation."""

from sqlalchemy import select

from app.models import Document, Event
from tests.helpers import post_event, upsert, withdraw


def _document(db_session, companies, company_code, document_id):
    return db_session.execute(
        select(Document).where(
            Document.company_id == companies[company_code],
            Document.document_id == document_id,
        )
    ).scalar_one()


def _event(db_session, companies, company_code, event_id):
    return db_session.execute(
        select(Event).where(
            Event.company_id == companies[company_code],
            Event.event_id == event_id,
        )
    ).scalar_one()


def test_higher_revision_replaces_current_state(client, keys, db_session, companies):
    first = post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1))
    second = post_event(client, keys, "alder_feed", upsert("e2", "DOC-1", 2, excerpt="Payment terms: net 45 days."))

    assert first.json()["status"] == "applied"
    assert second.json()["status"] == "applied"

    document = _document(db_session, companies, "alder", "DOC-1")
    assert document.revision == 2
    assert document.excerpt == "Payment terms: net 45 days."


def test_older_revision_is_recorded_stale_and_leaves_state_alone(client, keys, db_session, companies):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 3))
    response = post_event(client, keys, "alder_feed", upsert("e2", "DOC-1", 2))

    assert response.json()["status"] == "stale"

    document = _document(db_session, companies, "alder", "DOC-1")
    assert document.revision == 3
    event = _event(db_session, companies, "alder", "e2")
    assert event.status == "stale"


def test_withdrawal_tombstone_blocks_delayed_lower_revision(client, keys, db_session, companies):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1))
    withdrawn = post_event(client, keys, "alder_feed", withdraw("e2", "DOC-1", 3))
    delayed = post_event(client, keys, "alder_feed", upsert("e3", "DOC-1", 2))

    assert withdrawn.json()["status"] == "applied"
    assert delayed.json()["status"] == "stale"

    document = _document(db_session, companies, "alder", "DOC-1")
    assert document.withdrawn is True
    assert document.revision == 3


def test_higher_upsert_restores_a_withdrawn_document(client, keys, db_session, companies):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1))
    post_event(client, keys, "alder_feed", withdraw("e2", "DOC-1", 2))
    restored = post_event(client, keys, "alder_feed", upsert("e3", "DOC-1", 3))

    assert restored.json()["status"] == "applied"

    document = _document(db_session, companies, "alder", "DOC-1")
    assert document.withdrawn is False
    assert document.revision == 3


def test_retry_same_event_id_same_payload(client, keys):
    payload = upsert("e1", "DOC-1", 1)
    assert post_event(client, keys, "alder_feed", payload).json()["status"] == "applied"

    # Same values with keys in a different order must still be a retry.
    reordered = {
        "excerpt": payload["excerpt"],
        "visibility": payload["visibility"],
        "supplier": payload["supplier"],
        "revision": payload["revision"],
        "operation": payload["operation"],
        "document_id": payload["document_id"],
        "event_id": payload["event_id"],
    }
    response = post_event(client, keys, "alder_feed", reordered)

    assert response.status_code == 200
    assert response.json()["status"] == "retry"


def test_same_event_id_changed_contents_returns_409(client, keys, db_session, companies):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1))
    conflicting = post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1, excerpt="changed"))

    assert conflicting.status_code == 409
    # Document state is unchanged.
    assert _document(db_session, companies, "alder", "DOC-1").revision == 1


def test_duplicate_revision_same_business_fields(client, keys, db_session, companies):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1))
    response = post_event(client, keys, "alder_feed", upsert("e2", "DOC-1", 1))

    assert response.status_code == 200
    assert response.json()["status"] == "duplicate_revision"


def test_same_document_revision_different_business_fields_returns_409(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1))
    conflicting = post_event(client, keys, "alder_feed", upsert("e2", "DOC-1", 1, excerpt="different"))

    assert conflicting.status_code == 409


def test_conflicting_revision_returns_409_even_when_revision_is_stale(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 5))
    stale = post_event(client, keys, "alder_feed", upsert("e2", "DOC-1", 3))
    conflicting = post_event(client, keys, "alder_feed", upsert("e3", "DOC-1", 3, excerpt="different contents"))

    assert stale.json()["status"] == "stale"
    assert conflicting.status_code == 409


def test_malformed_events_are_rejected_without_changing_state(client, keys, db_session, companies):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 7))

    bad_payloads = [
        {**upsert("e9", "DOC-1", 8), "excerpt": None},          # upsert missing excerpt
        {**upsert("e9", "DOC-1", 8), "visibility": "board"},     # invalid visibility
        {**upsert("e9", "DOC-1", 8), "operation": "delete"},     # invalid operation
        {**upsert("e9", "DOC-1", 8), "revision": 0},             # non-positive revision
        {**upsert("", "DOC-1", 8)},                              # empty event_id
        {**withdraw("e9", "DOC-1", 8), "supplier": "Kite Bearings"},  # withdraw must omit fields
        {**upsert("e9", "DOC-1", 8), "unexpected": "field"},     # unknown field
        {k: v for k, v in upsert("e9", "DOC-1", 8).items() if k != "supplier"},  # missing supplier
    ]
    for payload in bad_payloads:
        response = post_event(client, keys, "alder_feed", payload)
        assert 400 <= response.status_code < 500, payload

    # None of the malformed events changed the document or recorded an event.
    document = _document(db_session, companies, "alder", "DOC-1")
    assert document.revision == 7
    assert db_session.execute(select(Event).where(Event.event_id == "e9")).scalar_one_or_none() is None


def test_reader_credentials_cannot_ingest_events(client, keys):
    response = post_event(client, keys, "alder_operations", upsert("e1", "DOC-1", 1))

    assert response.status_code == 403


def test_missing_or_unknown_credentials_are_rejected(client):
    response = client.post("/events", json=upsert("e1", "DOC-1", 1))
    assert response.status_code == 401

    response = client.post(
        "/events",
        json=upsert("e1", "DOC-1", 1),
        headers={"Authorization": "Bearer not-a-real-key"},
    )
    assert response.status_code == 401
