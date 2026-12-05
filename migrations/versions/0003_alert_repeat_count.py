"""Persist progress through the alert repeat schedule."""
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    # The original migration creates tables from current model metadata, so a
    # fresh database may already contain this column when this revision runs.
    op.execute('ALTER TABLE alerts ADD COLUMN IF NOT EXISTS repeat_count INTEGER NOT NULL DEFAULT 0')


def downgrade():
    op.drop_column('alerts', 'repeat_count')
