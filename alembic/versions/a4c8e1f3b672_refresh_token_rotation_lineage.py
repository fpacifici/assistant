"""refresh token rotation lineage

Rotating a refresh token now keeps the old row: `parent_id` links a token
to the one it replaced and `retired_at` records when its child was first
used. Indexes on `user_id` and `family_id` serve the purge and family
revocation queries.

Revision ID: a4c8e1f3b672
Revises: e3b7c9d2a518
Create Date: 2026-12-17 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4c8e1f3b672"
down_revision: str | Sequence[str] | None = "e3b7c9d2a518"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "refresh_tokens",
        sa.Column("parent_id", sa.UUID(), nullable=True),
        schema="assistant",
    )
    op.add_column(
        "refresh_tokens",
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        schema="assistant",
    )
    op.create_index(
        "ix_refresh_tokens_user_id",
        "refresh_tokens",
        ["user_id"],
        schema="assistant",
    )
    op.create_index(
        "ix_refresh_tokens_family_id",
        "refresh_tokens",
        ["family_id"],
        schema="assistant",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_refresh_tokens_family_id", table_name="refresh_tokens", schema="assistant"
    )
    op.drop_index(
        "ix_refresh_tokens_user_id", table_name="refresh_tokens", schema="assistant"
    )
    op.drop_column("refresh_tokens", "retired_at", schema="assistant")
    op.drop_column("refresh_tokens", "parent_id", schema="assistant")
