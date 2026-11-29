"""Add turn claim metadata, single active turn slot, and typed reply actions."""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE engagement.conversations
            ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now()
    """)
    op.execute("""
        ALTER TABLE engagement.turns
            ADD COLUMN claim_token uuid,
            ADD COLUMN claim_expires_at timestamptz,
            ADD COLUMN attempt_no integer NOT NULL DEFAULT 0 CHECK (attempt_no >= 0),
            ADD COLUMN failure_code text,
            ADD COLUMN active_slot boolean GENERATED ALWAYS AS
                (CASE WHEN status IN ('pending', 'running') THEN true END) STORED,
            ADD UNIQUE (conversation_id, active_slot),
            ADD CHECK (status <> 'running' OR (claim_token IS NOT NULL AND claim_expires_at IS NOT NULL)),
            ADD CHECK (status = 'running' OR (claim_token IS NULL AND claim_expires_at IS NULL)),
            ADD CHECK ((status IN ('completed', 'failed')) = (finished_at IS NOT NULL)),
            ADD CHECK (status = 'failed' OR failure_code IS NULL)
    """)
    op.execute("""
        ALTER TABLE engagement.messages
            ADD COLUMN reply_actions jsonb,
            ADD CHECK (reply_actions IS NULL OR (message_kind = 'agent_reply' AND jsonb_typeof(reply_actions) = 'object'))
    """)


def downgrade():
    raise NotImplementedError("Chat turn claims and actions are durable application data; restore a backup to roll back.")
