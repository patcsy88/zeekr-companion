"""encrypt the owner's TOTP secret at rest (ADR-013 amendment, owner approved 2026-12-06)

Widens owner_mfa.secret and its length check, then encrypts an existing secret in place with
AES-GCM under a key derived from TOKEN_SECRET (app/secret_box.py). With no owner_mfa row nothing is
encrypted and TOKEN_SECRET is not needed. Downgrade decrypts the row back to the plain base32 text,
which needs the same TOKEN_SECRET, then restores the old width and check.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-06
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK = "ck_owner_mfa_secret_valid"


def _token_secret() -> str:
    value = os.environ.get("TOKEN_SECRET", "")
    if not value:
        raise RuntimeError("TOKEN_SECRET must be set to migrate the saved two-step sign-in secret")
    return value


def upgrade() -> None:
    from app import secret_box

    op.drop_constraint(op.f(_CHECK), "owner_mfa", type_="check")
    op.alter_column(
        "owner_mfa", "secret", existing_type=sa.String(length=64), type_=sa.String(length=256)
    )
    conn = op.get_bind()
    row = conn.execute(sa.text("SELECT secret FROM owner_mfa WHERE id = 1")).first()
    if row is not None and not secret_box.is_encrypted(row[0]):
        conn.execute(
            sa.text("UPDATE owner_mfa SET secret = :s WHERE id = 1"),
            {"s": secret_box.encrypt(row[0], _token_secret())},
        )
    op.create_check_constraint(op.f(_CHECK), "owner_mfa", "char_length(secret) BETWEEN 16 AND 256")


def downgrade() -> None:
    from app import secret_box

    conn = op.get_bind()
    row = conn.execute(sa.text("SELECT secret FROM owner_mfa WHERE id = 1")).first()
    if row is not None and secret_box.is_encrypted(row[0]):
        conn.execute(
            sa.text("UPDATE owner_mfa SET secret = :s WHERE id = 1"),
            {"s": secret_box.decrypt(row[0], _token_secret())},
        )
    op.drop_constraint(op.f(_CHECK), "owner_mfa", type_="check")
    op.alter_column(
        "owner_mfa", "secret", existing_type=sa.String(length=256), type_=sa.String(length=64)
    )
    op.create_check_constraint(op.f(_CHECK), "owner_mfa", "char_length(secret) BETWEEN 16 AND 64")
