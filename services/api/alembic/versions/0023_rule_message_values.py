"""notification rule message: the matched readings (ADR-015 amendment, owner approved 2026-12-04)

Widens the notification_rules.message check to a third value, matched_values: the push shows the
matched battery, tyre, 12 V or central locking readings. Only the choice is stored, never a reading.
Downgrade sets those rules back to central_locking, then restores the two-value check.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_notification_rules_message_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(_NAME), "notification_rules", type_="check")
    op.create_check_constraint(
        op.f(_NAME),
        "notification_rules",
        "message IN ('central_locking', 'rule_name', 'matched_values')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE notification_rules SET message = 'central_locking' WHERE message = 'matched_values'"
    )
    op.drop_constraint(op.f(_NAME), "notification_rules", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "notification_rules", "message IN ('central_locking', 'rule_name')"
    )
