"""create companies table and seed the two pilot tenants

Revision ID: 0001
Revises:
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.UniqueConstraint("code", name="uq_companies_code"),
    )
    companies = sa.table(
        "companies",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
    )
    op.bulk_insert(
        companies,
        [
            {"code": "alder", "name": "Alder"},
            {"code": "birch", "name": "Birch"},
        ],
    )


def downgrade() -> None:
    op.drop_table("companies")
