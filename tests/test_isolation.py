"""Company isolation tests: shared document IDs and supplier names."""

from tests.helpers import post_answer, post_event, upsert


def test_same_document_id_in_two_companies_stays_independent(client, keys):
    # Both companies ingest a document called DOC-100 for the same supplier
    # name, with different revisions and terms.
    post_event(client, keys, "alder_feed", upsert("a1", "DOC-100", 1, supplier="Kite Bearings", excerpt="Payment terms: net 30 days."))
    post_event(client, keys, "birch_feed", upsert("b1", "DOC-100", 2, supplier="Kite Bearings", excerpt="Payment terms: net 60 days."))

    alder = post_answer(client, keys, "alder_finance", "Kite Bearings").json()
    birch = post_answer(client, keys, "birch_finance", "Kite Bearings").json()

    assert alder["status"] == "answered" and alder["net_days"] == 30
    assert alder["citations"][0]["revision"] == 1

    assert birch["status"] == "answered" and birch["net_days"] == 60
    assert birch["citations"][0]["revision"] == 2


def test_reader_never_sees_another_companys_supplier_records(client, keys):
    post_event(client, keys, "birch_feed", upsert("b1", "DOC-B", 1, supplier="Kite Bearings", excerpt="Payment terms: net 60 days."))

    body = post_answer(client, keys, "alder_finance", "Kite Bearings").json()

    assert body["status"] == "insufficient_evidence"
    assert body["citations"] == []


def test_feed_events_only_affect_their_own_company(client, keys, db_session, companies):
    from sqlalchemy import select

    from app.models import Document, Event

    post_event(client, keys, "alder_feed", upsert("a1", "DOC-100", 1, supplier="Kite Bearings", excerpt="Payment terms: net 30 days."))
    post_event(client, keys, "birch_feed", upsert("b1", "DOC-100", 1, supplier="Kite Bearings", excerpt="Payment terms: net 60 days."))

    events = db_session.execute(select(Event).where(Event.document_id == "DOC-100")).scalars().all()
    documents = db_session.execute(select(Document).where(Document.document_id == "DOC-100")).scalars().all()

    company_ids = {companies["alder"], companies["birch"]}
    assert {event.company_id for event in events} == company_ids
    assert {document.company_id for document in documents} == company_ids
    # One current-state row per company, never shared.
    assert len(documents) == 2
