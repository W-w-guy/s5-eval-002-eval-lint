# -*- coding: utf-8 -*-
"""EVAL-001 既有两表 + 本单同步落点

Revision ID: 0001_eval_tables
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_eval_tables"
down_revision = None
branch_labels = None
depends_on = None

U = postgresql.UUID(as_uuid=True)
J = postgresql.JSONB


def upgrade():
    op.create_table(
        "eval_suite",
        sa.Column("id", U, primary_key=True),
        sa.Column("org_id", U, nullable=False),
        sa.Column("site_id", U, nullable=True),
        sa.Column("suite_key", sa.String(120), nullable=False),
        sa.Column("tool", sa.String(120), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("pass_threshold", sa.Integer, nullable=False),
        sa.Column("scorer", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", U, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "suite_key", "version",
                            name="uq_eval_suite_org_key_version"),
    )
    op.create_table(
        "eval_case",
        sa.Column("id", U, primary_key=True),
        sa.Column("org_id", U, nullable=False),
        sa.Column("site_id", U, nullable=True),
        sa.Column("suite_id", U, sa.ForeignKey("eval_suite.id"), nullable=False),
        sa.Column("case_key", sa.String(120), nullable=False),
        sa.Column("input", J, nullable=False),
        sa.Column("context", J, nullable=False),
        sa.Column("expected_points", J, nullable=False),
        sa.Column("forbidden_points", J, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reference_output", J, nullable=True),
        sa.Column("tags", J, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("difficulty", sa.String(16), nullable=False),
        sa.Column("weight", sa.Integer, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", U, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("suite_id", "case_key", name="uq_eval_case_suite_key"),
    )
    # eval-sync 幂等的物理保证：软删除行不参与唯一性，用部分索引
    op.create_index("uq_eval_case_suite_key_active", "eval_case",
                    ["suite_id", "case_key"], unique=True,
                    postgresql_where=sa.text("deleted_at IS NULL"))


def downgrade():
    op.drop_index("uq_eval_case_suite_key_active", table_name="eval_case")
    op.drop_table("eval_case")
    op.drop_table("eval_suite")
