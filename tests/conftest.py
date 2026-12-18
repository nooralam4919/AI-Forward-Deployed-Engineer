"""Shared pytest fixtures.

Tests run against a REAL PostgreSQL server (default: the docker-compose
container on localhost:5432). Each test gets a freshly created
``synq_test`` database upgraded to head via Alembic, so the migrations
themselves are exercised on every test run.

Point at another server with TEST_POSTGRES_HOST/PORT/USER/PASSWORD.
"""

import json
import os
import secrets
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

DB_USER = os.environ.get("TEST_POSTGRES_USER", "synq")
DB_PASSWORD = os.environ.get("TEST_POSTGRES_PASSWORD", "synq")
DB_HOST = os.environ.get("TEST_POSTGRES_HOST", "localhost")
DB_PORT = os.environ.get("TEST_POSTGRES_PORT", "5432")
ADMIN_DB = os.environ.get("TEST_POSTGRES_ADMIN_DB", "synq")
TEST_DB_NAME = "synq_test"

BASE_URL = f"postgresql+psycopg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}"

# Must be set before any app module creates its engine.
os.environ["DATABASE_URL"] = f"{BASE_URL}/{TEST_DB_NAME}"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

IDENTITIES = [
    ("alder_feed", "alder", "feed"),
    ("birch_feed", "birch", "feed"),
    ("alder_operations", "alder", "operations"),
    ("alder_finance", "alder", "finance"),
    ("birch_operations", "birch", "operations"),
    ("birch_finance", "birch", "finance"),
]


def _recreate_test_database() -> None:
    admin = create_engine(
        f"{BASE_URL}/{ADMIN_DB}",
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME}"))
        connection.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    admin.dispose()


def _run_migrations() -> None:
    alembic_config = Config()
    alembic_config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    alembic_config.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(alembic_config, "head")


@pytest.fixture()
def database():
    # Close any pooled connections from a previous test before dropping the
    # database; PostgreSQL refuses DROP DATABASE while sessions are open.
    try:
        from app.database import engine

        engine.dispose()
    except ImportError:
        pass
    _recreate_test_database()
    _run_migrations()
    yield
    from app.database import engine

    engine.dispose()


@pytest.fixture()
def db_session(database):
    # Imported lazily so DATABASE_URL is already final.
    from app.database import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def companies(db_session):
    from sqlalchemy import select

    from app.models import Company

    rows = db_session.execute(select(Company)).scalars().all()
    return {company.code: company.id for company in rows}


@pytest.fixture()
def keys(database, tmp_path):
    """Per-test demo credentials: identity -> api key."""
    from app import auth, config

    records = [
        {
            "api_key": secrets.token_urlsafe(24),
            "identity": identity,
            "company": company,
            "role": role,
        }
        for identity, company, role in IDENTITIES
    ]
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(records), encoding="utf-8")
    # Point the app at the temporary file so its startup reload keeps the
    # test keys valid inside TestClient.
    config.CREDENTIALS_FILE = str(path)
    auth.load_credentials(config.CREDENTIALS_FILE)
    return {record["identity"]: record["api_key"] for record in records}


@pytest.fixture()
def client(keys):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
