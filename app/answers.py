"""Answer logic for POST /answers.

Deterministic, no model involved: we only parse the literal line
"Payment terms: net N days." out of the latest revision of each document
the requesting reader is allowed to see.
"""

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Document

SUPPORTED_QUESTION = "what are the payment terms?"

# A line of the exact form "Payment terms: net N days." (case-insensitive,
# surrounding whitespace tolerated, N a positive integer).
PAYMENT_TERMS_LINE = re.compile(r"^\s*payment terms: net (\d+) days\.\s*$", re.IGNORECASE)


def answer_question(session: Session, company_id: int, role: str, supplier: str) -> dict:
    supplier_key = supplier.strip().lower()

    query = select(Document).where(
        Document.company_id == company_id,
        Document.withdrawn.is_(False),
        func.lower(Document.supplier) == supplier_key,
    )
    if role == "operations":
        # Finance readers see both visibilities; operations readers do not.
        query = query.where(Document.visibility == "operations")

    documents = sorted(
        session.execute(query).scalars().all(),
        key=lambda document: (document.document_id, document.revision),
    )

    citations: list[dict] = []
    net_days_values: set[int] = set()
    for document in documents:
        for raw_line in (document.excerpt or "").splitlines():
            match = PAYMENT_TERMS_LINE.match(raw_line)
            if match:
                net_days_values.add(int(match.group(1)))
                citations.append(
                    {
                        "document_id": document.document_id,
                        "revision": document.revision,
                        "line": raw_line.strip(),
                    }
                )
                break  # one supporting line per document is enough

    if not citations:
        return {
            "status": "insufficient_evidence",
            "supplier": supplier.strip(),
            "net_days": None,
            "citations": [],
        }
    if len(net_days_values) == 1:
        return {
            "status": "answered",
            "supplier": supplier.strip(),
            "net_days": next(iter(net_days_values)),
            "citations": citations,
        }
    return {
        "status": "conflicting_evidence",
        "supplier": supplier.strip(),
        "net_days": None,
        "citations": citations,
    }
