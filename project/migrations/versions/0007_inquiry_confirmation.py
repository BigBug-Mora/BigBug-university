"""Link confirmed offers and install Property's inquiry transaction operations."""

from pathlib import Path

from alembic import context, op


revision = "0007_inquiry_confirmation"
down_revision = "0006_seller_proposals"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE engagement.inquiries
        ADD COLUMN offer_message_id uuid,
        ADD CONSTRAINT inquiry_offer_in_original_chat FOREIGN KEY (buyer_conversation_id, offer_message_id)
            REFERENCES engagement.messages(conversation_id, id),
        ADD CONSTRAINT inquiry_offer_once UNIQUE (buyer_conversation_id, offer_message_id)
    """)
    ddl = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    if context.is_offline_mode():
        context.get_context().impl.static_output(ddl)
    else:
        op.get_bind().exec_driver_sql(ddl, execution_options={"no_parameters": True})


def downgrade():
    raise NotImplementedError("Confirmed inquiries require their original offer links. Restore a backup to roll back.")
