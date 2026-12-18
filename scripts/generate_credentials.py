"""Generate demo credentials.json for the pilot.

Creates one feed identity per company and an operations + finance reader per
company. Keys are random and stay on this machine (the file is gitignored);
only the identity/company/role mapping is printed, never the keys.

Usage:
    python scripts/generate_credentials.py [--output credentials.json] [--force]
"""

import argparse
import json
import secrets
from pathlib import Path

IDENTITIES = [
    # identity, company code, role
    ("alder_feed", "alder", "feed"),
    ("birch_feed", "birch", "feed"),
    ("alder_operations", "alder", "operations"),
    ("alder_finance", "alder", "finance"),
    ("birch_operations", "birch", "operations"),
    ("birch_finance", "birch", "finance"),
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="credentials.json")
    parser.add_argument("--force", action="store_true", help="overwrite an existing file")
    args = parser.parse_args()

    output = Path(args.output)
    if output.exists() and not args.force:
        raise SystemExit(
            f"{output} already exists; pass --force to regenerate (old keys stop working)."
        )

    records = [
        {
            "api_key": secrets.token_urlsafe(32),
            "identity": identity,
            "company": company,
            "role": role,
        }
        for identity, company, role in IDENTITIES
    ]
    output.write_text(json.dumps(records, indent=2), encoding="utf-8")

    print(f"Wrote {len(records)} demo credentials to {output} (never commit this file).")
    print("Identities (look up the matching api_key in the file when you need it):")
    for record in records:
        print(
            f"  {record['identity']:<20} company={record['company']:<6} role={record['role']}"
        )


if __name__ == "__main__":
    main()
