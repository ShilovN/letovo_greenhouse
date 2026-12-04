"""Set requested greenhouse_01 thresholds for existing installations."""
from alembic import op
from sqlalchemy import text

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(text('''
        UPDATE thresholds
        SET temperature_min = 15, temperature_max = 35,
            humidity_min = 30, humidity_max = 90, updated_at = now()
        WHERE device_id IN (SELECT id FROM devices WHERE device_id = 'greenhouse_01')
    '''))


def downgrade():
    # Previous user-configured values are not recoverable from this migration.
    pass
