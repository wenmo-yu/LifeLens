"""S8 evidence levels, temporal scope and revalidation state."""

import sqlalchemy as sa
from alembic import op

revision = "c7e2f5a91b34"
down_revision = "b4d9e6f1a072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "chat_insights" not in sa.inspect(bind).get_table_names():
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_insights")}
    definitions = [
        ("level", sa.String(length=20), "self_report"),
        ("temporal_scope", sa.String(length=120), None),
        ("scene_scope", sa.String(length=120), None),
        ("observed_from", sa.DateTime(timezone=True), None),
        ("observed_to", sa.DateTime(timezone=True), None),
        ("last_supported_at", sa.DateTime(timezone=True), None),
        ("evidence_revision", sa.Integer(), 1),
        ("counter_evidence_count", sa.Integer(), 0),
    ]
    for name, column_type, default in definitions:
        if name in columns:
            continue
        if default is None:
            op.add_column("chat_insights", sa.Column(name, column_type, nullable=True))
        else:
            op.add_column(
                "chat_insights",
                sa.Column(name, column_type, nullable=False, server_default=str(default)),
            )
    if "chat_insight_citations" in sa.inspect(bind).get_table_names():
        citation_columns = {
            column["name"]
            for column in sa.inspect(bind).get_columns("chat_insight_citations")
        }
        if "role" not in citation_columns:
            op.add_column(
                "chat_insight_citations",
                sa.Column("role", sa.String(length=16), nullable=False, server_default="support"),
            )


def downgrade() -> None:
    pass
