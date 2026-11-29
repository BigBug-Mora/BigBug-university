"""Add recoverable attempt claims to Engagement turns."""

from alembic import op


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE engagement.turns
        ADD COLUMN claim_token uuid,
        ADD COLUMN lease_until timestamptz,
        ADD CONSTRAINT turns_claim_check CHECK (
            (claim_token IS NULL AND lease_until IS NULL) OR
            (status = 'running' AND claim_token IS NOT NULL AND lease_until IS NOT NULL)
        )
    """)


def downgrade():
    op.execute("""
        ALTER TABLE engagement.turns DROP CONSTRAINT turns_claim_check,
        DROP COLUMN claim_token, DROP COLUMN lease_until
    """)
