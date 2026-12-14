"""Create t_knowledge_run_trace for search/QA evidence chains.

Revision ID: 20261206_0100_run_trace
Revises: 20261122_0100_event_review

R-KN-14 的检索/问答 run trace 已在模型、服务、API 与测试中实现，但从未
落进迁移链与 01_schema.sql。这里补上真实建表，并保持幂等：01_schema.sql
先建库的安装路径与纯 Alembic 安装路径都能安全执行。
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20261206_0100_run_trace"
down_revision: str | None = "20261122_0100_event_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS t_knowledge_run_trace (
            id              BIGSERIAL PRIMARY KEY,
            run_id          VARCHAR(64) NOT NULL,
            kind            VARCHAR(16) NOT NULL,
            question        TEXT NOT NULL,
            status          VARCHAR(16) NOT NULL DEFAULT 'completed',
            retrieval_mode  VARCHAR(32),
            as_of           TIMESTAMPTZ,
            channel         VARCHAR(16),
            model           VARCHAR(128),
            skill_version   VARCHAR(64),
            steps_json      JSONB NOT NULL DEFAULT '[]'::jsonb,
            chain_hash      VARCHAR(64),
            answer          TEXT,
            created_by      VARCHAR(64),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_knowledge_run_trace_run_id UNIQUE (run_id),
            CONSTRAINT chk_knowledge_run_trace_kind
                CHECK (kind IN ('search', 'qa')),
            CONSTRAINT chk_knowledge_run_trace_status
                CHECK (status IN ('completed', 'failed'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_run_trace_created "
        "ON t_knowledge_run_trace (created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS t_knowledge_run_trace")