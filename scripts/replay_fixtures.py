"""Replay the fixture feed against a running service.

Each line of the fixture file wraps {"feed": <identity>, "event": {...}}.
The script posts only the inner event to POST /events using the API key of
the matching feed identity. Expected errors (for example the intentional
409 on the last Alder event) are reported and the replay continues.

Usage:
    python scripts/replay_fixtures.py \
        --base-url http://127.0.0.1:8000 \
        --events fixtures/events.jsonl \
        --credentials credentials.json
"""

import argparse
import json
from collections import Counter

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--events", default="fixtures/events.jsonl")
    parser.add_argument("--credentials", default="credentials.json")
    args = parser.parse_args()

    with open(args.credentials, encoding="utf-8") as handle:
        credentials = json.load(handle)
    feed_keys = {
        record["identity"]: record["api_key"]
        for record in credentials
        if record["role"] == "feed"
    }

    counts: Counter[str] = Counter()
    with open(args.events, encoding="utf-8") as handle, httpx.Client(timeout=30) as client:
        for line_number, raw_line in enumerate(handle, start=1):
            raw_line = raw_line.strip()
            if not raw_line:
                continue
            record = json.loads(raw_line)
            feed = record["feed"]
            event = record["event"]
            api_key = feed_keys.get(feed)
            if api_key is None:
                print(f"line {line_number}: no feed credential for {feed!r}, skipped")
                continue
            response = client.post(
                f"{args.base_url}/events",
                json=event,
                headers={"Authorization": f"Bearer {api_key}"},
            )
            try:
                body = response.json()
            except ValueError:
                body = {}
            if response.is_success:
                label = body.get("status", "unknown")
            else:
                label = f"http_{response.status_code}"
            counts[label] += 1
            print(
                f"line {line_number:>2}: feed={feed:<11} event={event.get('event_id')} "
                f"doc={event.get('document_id')} rev={event.get('revision')} "
                f"-> HTTP {response.status_code} {label}"
            )

    print("\nReplay summary:")
    for label, count in sorted(counts.items()):
        print(f"  {label}: {count}")
    print(f"  total: {sum(counts.values())}")


if __name__ == "__main__":
    main()
