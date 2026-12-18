# Synq AI pilot service

A small FastAPI service for the procurement pilot: it ingests a supplier
document feed with revision and deduplication rules, and answers the question
"What are the payment terms?" with citations.

Stack: Python, FastAPI, SQLAlchemy, PostgreSQL (psycopg 3), Alembic migrations,
Pytest, Docker.

## What the service does

* `POST /events` — feed identities only. One JSON event per request.
  Applies the newest revision, records older revisions as stale, keeps a
  tombstone for withdrawals, and returns a machine-readable status:
  `applied`, `stale`, `retry`, or `duplicate_revision` (all `2xx`).
  Contradicting already-recorded events return `409`. Malformed events
  return `4xx` and change nothing. If an extreme write race exhausts the
  internal retries, the endpoint returns `503` having recorded nothing, and
  the caller can safely resend the identical event.
* `POST /answers` — reader identities only. Supports the literal question
  above (case and surrounding whitespace ignored) and matches supplier names
  case-insensitively after trimming. Uses each document's latest revision,
  respects `finance`/`operations` visibility, never falls back to an older or
  withdrawn revision, and returns `answered` (with `net_days` and citations),
  `conflicting_evidence`, or `insufficient_evidence` — always the same shape.
* `GET /healthz` — proves the app can reach the database.

Company scope always comes from the credential, never from the request body.
Alder and Birch records stay fully isolated even though they share document
IDs and supplier names.

## Layout

```
app/           application code (config, db, models, schemas, auth, logic)
migrations/    two Alembic migrations (companies seed, events/documents)
scripts/       credential generation, fixture replay, answer smoke check
fixtures/      events.jsonl feed fixtures
tests/         pytest suite (events, answers, isolation, concurrency)
```

## Quick start (Docker, everything included)

```bash
python scripts/generate_credentials.py        # creates gitignored credentials.json
docker compose up --build -d                  # Postgres + app (runs migrations on boot)
curl http://127.0.0.1:8000/healthz            # {"status":"ok"}
python scripts/replay_fixtures.py             # replay events.jsonl
python scripts/smoke_check.py                 # check answers for every reader
docker compose down                           # stop (add -v to also drop the data volume)
```

## Quick start (local Python + container database)

```bash
python -m pip install -r requirements.txt

docker run -d --name synq-pg -p 5432:5432 \
  -e POSTGRES_USER=synq -e POSTGRES_PASSWORD=synq -e POSTGRES_DB=synq postgres:16-alpine

export DATABASE_URL=postgresql+psycopg://synq:synq@localhost:5432/synq
python scripts/generate_credentials.py
python -m alembic upgrade head                # apply migrations
python -m uvicorn app.main:app --port 8000    # start the API

python scripts/replay_fixtures.py
python scripts/smoke_check.py
python -m pytest                             # full test suite
```

Use a fresh database for a clean fixture run (drop and recreate `synq`, then
re-run `alembic upgrade head`). The replay continues past the intentional
`409` on the last Alder event and the expected Birch conflicts.

## Credentials and secrets

`scripts/generate_credentials.py` writes `credentials.json` with six random API
keys: `alder_feed`, `birch_feed`, and an operations plus finance reader per
company. The file is gitignored, and the script prints only the
identity/company/role mapping — never the keys. Read a key from the file when
you need it, e.g. to call the API by hand. Never put keys in the README, code,
logs, or screenshots.

The app and the migrations both read the same `DATABASE_URL` environment
variable (`app/config.py`, `migrations/env.py`), so the two can never drift.
Local defaults match the compose file; for Neon set it to your connection
string (see below).

## Tests

`python -m pytest` recreates a `synq_test` database on the server from
`TEST_POSTGRES_HOST/PORT/USER/PASSWORD` (defaults: localhost:5432, synq/synq,
i.e. the compose database), upgrades it with Alembic, and runs the suite
against real PostgreSQL:

* withdrawal at the highest revision followed by a stale lower upsert
  (tombstone blocks resurrection, document stays withdrawn),
* retries, duplicate revisions, and `409`s for changed contents — including
  when the conflicting revision is stale,
* company and role isolation (shared document IDs and supplier names,
  reader cannot ingest, feed cannot read, operations cannot see finance),
* one concurrency test using separate real PostgreSQL connections: parallel
  writers of the same event get exactly one `applied` and only `retry`
  afterwards; parallel writers of revisions 5 and 3 end at revision 5 with
  the low one recorded `stale` exactly once.

Each test gets a fresh database, so runs are repeatable.

## Migrations, connections, and rollback

Two versioned migrations: `0001` creates and seeds `companies` (Alder, Birch),
`0002` creates `documents` and `events` with the unique constraints that
implement deduplication. Rehearsal on a disposable database:

```bash
docker exec synq-pg psql -U synq -d synq -c "create database synq_rehearsal owner synq;"
DATABASE_URL=postgresql+psycopg://synq:synq@localhost:5432/synq_rehearsal \
  python -m alembic upgrade head      # -> 0002 (head)
DATABASE_URL=... python -m alembic downgrade base   # only alembic_version remains
DATABASE_URL=... python -m alembic upgrade head      # back to head
```

Neon: use the pooled connection string for the app (many short requests,
`pool_pre_ping` handles restarted pooled connections) and the direct
connection string for migrations (DDL should not go through PgBouncer).
Transactions rely only on row locks (`SELECT ... FOR UPDATE`) and unique
constraints — no session state such as advisory locks or `SET` statements —
so they work unchanged through a pooler.

Stopping a bad release: redeploy the previous image. Newly ingested records
are safe because migrations here are additive (new tables/columns only); a
bad code release never requires destructive schema changes. If a schema
change must be reversed, rehearse `alembic downgrade` on a branch database
first and take a snapshot — data loss is only possible through destructive
migrations, which this project avoids.

## Operations note

* Readiness: `GET /healthz` runs `SELECT 1` against the database; the
  container health check uses it, so "up" means "serving and connected".
* After a deploy, if errors repeat: check container/app logs first
  (`docker compose logs app`), then `/healthz` (database reachable?),
  then event ingestion (`replay_fixtures.py` output should show `2xx`
  statuses), then answers (`smoke_check.py` should print all `PASS`).
* Helping the customer verify an answer: replay the fixture feed, ask the
  same supplier through their reader identity, and compare `status`,
  `net_days`, and each citation's document ID, revision, and supporting
  line against the source document.

Known gaps / next priority: no pagination or metrics endpoint; excerpts are
stored whole; the answers API supports exactly one question. Next priority
would be structured error codes on `4xx` responses for feed monitoring.

One implementation decision: only the latest revision per document is stored
in `documents`; older revisions live in `events`. That single choice is what
makes "never fall back to an inaccessible older revision" automatic. One test
that caught a real mistake: the answers tests failed with unexpected `401`s
because the credential path was imported by value instead of read from config
at call time, so the app's startup reload silently replaced the test keys.

## AI assistance disclosure

A coding assistant helped scaffold the code, fixtures, and tests. All
behavior reported here was personally checked by running the migrations, the
API, the fixture replay, the smoke checks, and the full pytest suite against
real PostgreSQL, and by reading the final database state.
