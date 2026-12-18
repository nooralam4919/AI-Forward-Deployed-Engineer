"""Small helpers shared by the tests."""


def auth_header(keys: dict, identity: str) -> dict:
    return {"Authorization": f"Bearer {keys[identity]}"}


def post_event(client, keys: dict, identity: str, payload: dict):
    return client.post("/events", json=payload, headers=auth_header(keys, identity))


def post_answer(client, keys: dict, identity: str, supplier: str, question: str = "What are the payment terms?"):
    return client.post(
        "/answers",
        json={"supplier": supplier, "question": question},
        headers=auth_header(keys, identity),
    )


def upsert(
    event_id: str,
    document_id: str,
    revision: int,
    supplier: str = "Kite Bearings",
    visibility: str = "operations",
    excerpt: str = "Payment terms: net 30 days.",
) -> dict:
    return {
        "event_id": event_id,
        "document_id": document_id,
        "revision": revision,
        "operation": "upsert",
        "supplier": supplier,
        "visibility": visibility,
        "excerpt": excerpt,
    }


def withdraw(event_id: str, document_id: str, revision: int) -> dict:
    return {
        "event_id": event_id,
        "document_id": document_id,
        "revision": revision,
        "operation": "withdraw",
    }
