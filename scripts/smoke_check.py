"""Quick check of POST /answers after replaying fixtures.

Prints one PASS/FAIL line per case and exits with an error if any check fails.

Usage:
    python scripts/smoke_check.py
"""

import json

import httpx

# (reader identity, supplier, expected status)
CASES = [
    ("alder_operations", "Alder Fasteners", "answered"),
    ("alder_operations", "Alder Valves", "insufficient_evidence"),
    ("alder_operations", "Kite Bearings", "conflicting_evidence"),
    ("birch_operations", "Kite Bearings", "answered"),
    ("birch_finance", "Kite Bearings", "conflicting_evidence"),
]

BASE_URL = "http://127.0.0.1:8000"
QUESTION = "What are the payment terms?"


def main() -> None:
    with open("credentials.json", encoding="utf-8") as handle:
        keys = {record["identity"]: record["api_key"] for record in json.load(handle)}

    failures = 0
    with httpx.Client(timeout=30) as client:
        for identity, supplier, expected in CASES:
            response = client.post(
                f"{BASE_URL}/answers",
                json={"supplier": supplier, "question": QUESTION},
                headers={"Authorization": f"Bearer {keys[identity]}"},
            )
            body = response.json()
            ok = response.status_code == 200 and body["status"] == expected
            failures += 0 if ok else 1
            print(
                f"{'PASS' if ok else 'FAIL'} {identity:<18} {supplier:<18} "
                f"{body['status']:<22} net_days={body['net_days']}"
            )

    if failures:
        raise SystemExit(f"{failures} check(s) failed")


if __name__ == "__main__":
    main()
