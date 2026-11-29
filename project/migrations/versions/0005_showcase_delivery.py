"""Allow additional delivery attempts once showcase output has been checkpointed."""
from alembic import op

revision = "0005_showcase_delivery"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE agent.job_attempts DROP CONSTRAINT job_attempts_attempt_no_check")
    op.execute("ALTER TABLE agent.job_attempts ALTER COLUMN attempt_no TYPE integer")
    op.execute("""ALTER TABLE agent.job_attempts ADD CONSTRAINT job_attempts_attempt_no_check
                  CHECK (attempt_no > 0)""")


def downgrade():
    raise NotImplementedError("Delivery attempt history is durable; restore a backup to roll back.")
