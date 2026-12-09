"""Store repeat notification preferences and identify queued repeats."""
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE users ADD COLUMN IF NOT EXISTS repeat_notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE')
    op.execute('ALTER TABLE notification_queue ADD COLUMN IF NOT EXISTS is_repeat BOOLEAN NOT NULL DEFAULT FALSE')


def downgrade():
    op.drop_column('notification_queue', 'is_repeat')
    op.drop_column('users', 'repeat_notifications_enabled')
