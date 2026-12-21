"""add reading link tags

Adds `reading_link_tags`: tags on reading links, from the same per-user
vocabulary as notes and blog posts (see docs/architecture/reading.md).

Revision ID: b7d2e4f9a130
Revises: a4c8e1f3b672
Create Date: 2026-12-21 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2e4f9a130"
down_revision: str | Sequence[str] | None = "a4c8e1f3b672"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "reading_link_tags",
        sa.Column("link_id", sa.UUID(), nullable=False),
        sa.Column("tag_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["link_id"],
            ["assistant.reading_links.id"],
            name=op.f("fk_reading_link_tags_link_id_reading_links"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            ["assistant.tags.id"],
            name=op.f("fk_reading_link_tags_tag_id_tags"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("link_id", "tag_id", name=op.f("pk_reading_link_tags")),
        schema="assistant",
    )
    op.create_index(
        "ix_reading_link_tags_tag_id",
        "reading_link_tags",
        ["tag_id"],
        unique=False,
        schema="assistant",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ix_reading_link_tags_tag_id",
        table_name="reading_link_tags",
        schema="assistant",
    )
    op.drop_table("reading_link_tags", schema="assistant")
