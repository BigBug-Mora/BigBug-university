"""Persist immutable job inputs and index the scoped scheduling paths."""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE agent.jobs ADD COLUMN input_snapshot jsonb NOT NULL DEFAULT '{}'
                  CHECK (jsonb_typeof(input_snapshot) = 'object')""")
    op.execute("CREATE INDEX jobs_scope_schedule ON agent.jobs (execution_scope,status,available_at)")
    op.execute("CREATE INDEX dispatches_due ON agent.dispatches (available_at) WHERE sent_at IS NULL")
    op.execute("CREATE INDEX attempts_expiry ON agent.job_attempts (lease_expires_at) WHERE status='running'")


def downgrade():
    raise NotImplementedError("Job inputs are durable application data; restore a backup to roll back.")
