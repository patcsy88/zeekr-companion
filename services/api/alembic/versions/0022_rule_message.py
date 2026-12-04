"""notification rule message choice (ADR-015 amendment, owner approved 2026-12-04)

Adds notification_rules.message: what a rule's push says, either the Central locking text (the
default, so every existing rule is unchanged) or the rule's own name. Only the choice is stored.
Downgrade drops the column, so every rule goes back to the Central locking text.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "notification_rules",
        sa.Column("message", sa.Text(), server_default="central_locking", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_notification_rules_message_valid"),
        "notification_rules",
        "message IN ('central_locking', 'rule_name')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_notification_rules_message_valid"), "notification_rules", type_="check"
    )
    op.drop_column("notification_rules", "message")
