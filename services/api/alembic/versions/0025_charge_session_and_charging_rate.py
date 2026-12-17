"""home charger sessions and the charging rate (FR-13 Phase A, approved by the owner 2026-12-16)

Two new tables: charge_session (one row per imported session, unique on charger label and start
time) and charging_rate (the owner's flat rate from a date). Nothing existing changes. Downgrade
drops both tables and their rows.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "charge_session",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("charger_label", sa.String(length=40), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("energy_wh", sa.Integer(), nullable=False),
        sa.Column("odometer_km_at_start", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "energy_wh BETWEEN 1 AND 1000000", name=op.f("ck_charge_session_energy_range")
        ),
        sa.CheckConstraint(
            "ended_at >= started_at", name=op.f("ck_charge_session_end_not_before_start")
        ),
        sa.CheckConstraint(
            "started_at >= TIMESTAMPTZ '2000-01-01 00:00:00+00'",
            name=op.f("ck_charge_session_start_min"),
        ),
        sa.CheckConstraint(
            "odometer_km_at_start IS NULL OR odometer_km_at_start BETWEEN 0 AND 10000000",
            name=op.f("ck_charge_session_odometer_range"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_charge_session")),
        sa.UniqueConstraint(
            "charger_label",
            "started_at",
            name=op.f("uq_charge_session_charger_label_started_at"),
        ),
    )
    op.create_index(
        "ix_charge_session_history",
        "charge_session",
        [sa.text("started_at DESC"), sa.text("id DESC")],
    )
    op.create_table(
        "charging_rate",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("rate_centisen_per_kwh", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "rate_centisen_per_kwh BETWEEN 1 AND 100000", name=op.f("ck_charging_rate_rate_range")
        ),
        sa.CheckConstraint(
            "effective_from >= DATE '2000-01-01'", name=op.f("ck_charging_rate_effective_from_min")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_charging_rate")),
        sa.UniqueConstraint("effective_from", name=op.f("uq_charging_rate_effective_from")),
    )


def downgrade() -> None:
    op.drop_table("charging_rate")
    op.drop_index("ix_charge_session_history", table_name="charge_session")
    op.drop_table("charge_session")
