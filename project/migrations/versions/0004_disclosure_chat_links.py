"""Link disclosure_status chat messages to specific disclosure requests and decisions."""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE engagement.disclosure_decisions
            ADD UNIQUE (request_id, id)
    """)
    op.execute("""
        ALTER TABLE engagement.messages
            ADD COLUMN disclosure_request_id uuid REFERENCES engagement.disclosure_requests(id),
            ADD COLUMN disclosure_decision_id uuid,
            ADD FOREIGN KEY (disclosure_request_id, disclosure_decision_id)
                REFERENCES engagement.disclosure_decisions(request_id, id),
            ADD CHECK (
                (message_kind = 'disclosure_status' AND disclosure_request_id IS NOT NULL)
                OR
                (message_kind <> 'disclosure_status'
                    AND disclosure_request_id IS NULL
                    AND disclosure_decision_id IS NULL)
            )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_messages_disclosure_pending
            ON engagement.messages (conversation_id, disclosure_request_id)
            WHERE message_kind = 'disclosure_status' AND disclosure_decision_id IS NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_messages_disclosure_decision
            ON engagement.messages (conversation_id, disclosure_decision_id)
            WHERE message_kind = 'disclosure_status' AND disclosure_decision_id IS NOT NULL
    """)


def downgrade():
    raise NotImplementedError("Disclosure notice links are durable application data; restore a backup to roll back.")
