"""Persist seller review and the Property save identity."""

from alembic import op


revision = "0006_seller_proposals"
down_revision = "0005_showcase_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE engagement.turns ADD COLUMN seller_follow_up varchar(32)")
    op.execute("""
        CREATE TABLE engagement.seller_proposals (
            id uuid PRIMARY KEY,
            conversation_id uuid NOT NULL,
            turn_id uuid NOT NULL,
            base_revision_id uuid NOT NULL,
            changes jsonb NOT NULL CHECK (
                jsonb_typeof(changes) = 'array' AND jsonb_array_length(changes) BETWEEN 1 AND 8
            ),
            status varchar(12) NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'applying', 'confirmed', 'rejected', 'stale')),
            applied_revision_id uuid,
            UNIQUE (conversation_id, turn_id),
            FOREIGN KEY (conversation_id, turn_id) REFERENCES engagement.turns (conversation_id, id),
            CHECK ((status = 'confirmed') = (applied_revision_id IS NOT NULL))
        )
    """)
    op.execute("ALTER TABLE property.listing_revisions ADD COLUMN seller_proposal_id uuid")
    op.execute("""
        CREATE UNIQUE INDEX listing_revision_seller_proposal
        ON property.listing_revisions (listing_id, seller_proposal_id) WHERE seller_proposal_id IS NOT NULL
    """)


def downgrade():
    raise NotImplementedError("Seller decisions are durable. Restore a backup to roll back.")
