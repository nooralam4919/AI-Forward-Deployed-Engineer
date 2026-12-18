"""Tests for POST /answers: statuses, citations and visibility rules."""

from tests.helpers import post_answer, post_event, upsert, withdraw


def test_answered_with_net_days_and_citation(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1, supplier="Kite Bearings", excerpt="Intro line.\nPayment terms: net 30 days.\nFooter."))

    response = post_answer(client, keys, "alder_operations", "Kite Bearings")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert body["net_days"] == 30
    assert body["citations"] == [
        {"document_id": "DOC-1", "revision": 1, "line": "Payment terms: net 30 days."}
    ]


def test_supplier_match_is_case_insensitive_and_trimmed(client, keys):
    post_event(client, keys, "birch_feed", upsert("e1", "DOC-B", 1, supplier="Kite Bearings", excerpt="Payment terms: net 60 days."))

    body = post_answer(client, keys, "birch_operations", "  kite BEARINGS ").json()

    assert body["status"] == "answered"
    assert body["net_days"] == 60


def test_question_case_and_surrounding_whitespace_are_ignored(client, keys):
    post_event(client, keys, "birch_feed", upsert("e1", "DOC-B", 1, supplier="Kite Bearings", excerpt="Payment terms: net 60 days."))

    response = post_answer(client, keys, "birch_operations", "Kite Bearings", question="  WHAT ARE THE PAYMENT TERMS? ")

    assert response.status_code == 200
    assert response.json()["status"] == "answered"


def test_out_of_scope_question_returns_documented_4xx(client, keys):
    response = post_answer(client, keys, "alder_operations", "Kite Bearings", question="What is the delivery lead time?")

    assert response.status_code == 400


def test_absent_supplier_returns_insufficient_evidence_same_shape(client, keys):
    response = post_answer(client, keys, "alder_operations", "No Such Supplier")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "insufficient_evidence"
    assert body["net_days"] is None
    assert body["citations"] == []


def test_conflicting_visible_lines_return_conflicting_evidence(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1, supplier="Kite Bearings", excerpt="Payment terms: net 30 days."))
    post_event(client, keys, "alder_feed", upsert("e2", "DOC-2", 1, supplier="Kite Bearings", excerpt="Payment terms: net 45 days."))

    body = post_answer(client, keys, "alder_operations", "Kite Bearings").json()

    assert body["status"] == "conflicting_evidence"
    assert body["net_days"] is None
    assert len(body["citations"]) == 2
    assert {citation["document_id"] for citation in body["citations"]} == {"DOC-1", "DOC-2"}


def test_newer_revision_replaces_only_its_own_document(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1, supplier="Kite Bearings", excerpt="Payment terms: net 30 days."))
    post_event(client, keys, "alder_feed", upsert("e2", "DOC-2", 1, supplier="Kite Bearings", excerpt="Payment terms: net 45 days."))
    post_event(client, keys, "alder_feed", upsert("e3", "DOC-1", 5, supplier="Kite Bearings", excerpt="Payment terms: net 30 days."))

    body = post_answer(client, keys, "alder_finance", "Kite Bearings").json()

    assert body["status"] == "conflicting_evidence"
    by_document = {citation["document_id"]: citation for citation in body["citations"]}
    assert by_document["DOC-1"]["revision"] == 5
    assert by_document["DOC-2"]["revision"] == 1


def test_operations_reader_cannot_see_finance_visibility(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-F", 1, supplier="Kite Bearings", visibility="finance", excerpt="Payment terms: net 30 days."))

    operations_body = post_answer(client, keys, "alder_operations", "Kite Bearings").json()
    finance_body = post_answer(client, keys, "alder_finance", "Kite Bearings").json()

    assert operations_body["status"] == "insufficient_evidence"
    assert finance_body["status"] == "answered"
    assert finance_body["net_days"] == 30


def test_inaccessible_latest_revision_never_falls_back_to_older_revision(client, keys):
    # Revision 1 is visible to operations, revision 2 only to finance.
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1, supplier="Kite Bearings", visibility="operations", excerpt="Payment terms: net 30 days."))
    post_event(client, keys, "alder_feed", upsert("e2", "DOC-1", 2, supplier="Kite Bearings", visibility="finance", excerpt="Payment terms: net 40 days."))

    operations_body = post_answer(client, keys, "alder_operations", "Kite Bearings").json()
    finance_body = post_answer(client, keys, "alder_finance", "Kite Bearings").json()

    assert operations_body["status"] == "insufficient_evidence"
    assert operations_body["citations"] == []
    assert finance_body["status"] == "answered"
    assert finance_body["net_days"] == 40
    assert finance_body["citations"][0]["revision"] == 2


def test_withdrawn_document_contributes_no_evidence(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1, supplier="Kite Bearings", excerpt="Payment terms: net 30 days."))
    post_event(client, keys, "alder_feed", withdraw("e2", "DOC-1", 2))

    body = post_answer(client, keys, "alder_finance", "Kite Bearings").json()

    assert body["status"] == "insufficient_evidence"


def test_excerpt_without_supported_line_is_insufficient_evidence(client, keys):
    post_event(client, keys, "alder_feed", upsert("e1", "DOC-1", 1, supplier="Kite Bearings", excerpt="Net 30 after invoice."))

    body = post_answer(client, keys, "alder_finance", "Kite Bearings").json()

    assert body["status"] == "insufficient_evidence"


def test_feed_identity_cannot_request_answers(client, keys):
    response = post_answer(client, keys, "alder_feed", "Kite Bearings")

    assert response.status_code == 403
