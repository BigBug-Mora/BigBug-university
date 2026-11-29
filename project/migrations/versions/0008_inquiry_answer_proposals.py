"""Persist seller inquiry reviews and Property's private staging operation."""

from pathlib import Path

from alembic import context, op


revision = "0008_inquiry_answer_proposals"
down_revision = "0007_inquiry_confirmation"
branch_labels = None
depends_on = None


def upgrade():
    ddl = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    if context.is_offline_mode():
        context.get_context().impl.static_output(ddl)
    else:
        op.get_bind().exec_driver_sql(ddl, execution_options={"no_parameters": True})


def downgrade():
    raise NotImplementedError("Answer proposal reviews require their saved evidence. Restore a backup to roll back.")
