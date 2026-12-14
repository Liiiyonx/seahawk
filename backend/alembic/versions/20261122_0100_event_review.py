"""Event review state and private evidence object keys.

Revision ID: 20261122_0100_event_review
Revises: 20260905_0100_servo_telemetry
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261122_0100_event_review"
down_revision: str | None = "20260905_0100_servo_telemetry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE t_event ADD COLUMN IF NOT EXISTS evidence_key TEXT")
    op.execute(
        "ALTER TABLE t_event ADD COLUMN IF NOT EXISTS model_class VARCHAR(64)"
    )
    op.execute(
        "ALTER TABLE t_event ADD COLUMN IF NOT EXISTS class_mapping_rule VARCHAR(64)"
    )
    op.execute(
        "ALTER TABLE t_event ADD COLUMN IF NOT EXISTS class_mapping_version VARCHAR(32)"
    )
    op.execute(
        "ALTER TABLE t_event ADD COLUMN IF NOT EXISTS review_required "
        "BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute("ALTER TABLE t_event ADD COLUMN IF NOT EXISTS reviewed_by VARCHAR(64)")
    op.execute(
        "ALTER TABLE t_event ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ"
    )
    op.execute("ALTER TABLE t_event ADD COLUMN IF NOT EXISTS review_note TEXT")
    op.execute(
        "ALTER TABLE t_event ADD COLUMN IF NOT EXISTS review_decision VARCHAR(16)"
    )

    # Existing installations stored a public MinIO URL. Preserve only the
    # object path and strip the host/bucket so evidence stays behind the API.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 't_event' AND column_name = 'evidence_url'
            ) THEN
                UPDATE t_event
                SET evidence_key = CASE
                    WHEN evidence_url ~ '^https?://[^/]+/[^/]+/'
                        THEN regexp_replace(evidence_url, '^https?://[^/]+/[^/]+/', '')
                    ELSE evidence_url
                END
                WHERE evidence_key IS NULL AND evidence_url IS NOT NULL;
                ALTER TABLE t_event DROP COLUMN evidence_url;
            END IF;
        END
        $$;
        """
    )

    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_event_review_queue "
        "ON t_event (event_time ASC) "
        "WHERE review_required = true AND status = 'new'"
    )
    # 历史演示库可能已经存在"同一机器人多个活跃任务"的脏数据。迁移不能
    # 擅自改业务任务状态，也不能因此卡死后续所有迁移：有重复时跳过索引并
    # 留下 NOTICE，待数据治理后再补建；干净库/新装库照常建立唯一约束。
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.uq_task_active_robot') IS NOT NULL THEN
                RETURN;
            END IF;
            IF EXISTS (
                SELECT 1
                FROM t_task
                WHERE status NOT IN ('done', 'cancelled') AND robot_id IS NOT NULL
                GROUP BY robot_id
                HAVING count(*) > 1
            ) THEN
                RAISE NOTICE 'skip uq_task_active_robot: legacy duplicate active tasks exist';
                RETURN;
            END IF;
            CREATE UNIQUE INDEX uq_task_active_robot
                ON t_task (robot_id)
                WHERE status NOT IN ('done', 'cancelled') AND robot_id IS NOT NULL;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_task_active_robot")
    op.execute("DROP INDEX IF EXISTS idx_event_review_queue")
    op.execute("ALTER TABLE t_event ADD COLUMN IF NOT EXISTS evidence_url TEXT")
    op.execute(
        "UPDATE t_event SET evidence_url = evidence_key "
        "WHERE evidence_url IS NULL AND evidence_key IS NOT NULL"
    )
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS review_note")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS review_decision")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS reviewed_at")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS reviewed_by")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS review_required")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS class_mapping_version")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS class_mapping_rule")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS model_class")
    op.execute("ALTER TABLE t_event DROP COLUMN IF EXISTS evidence_key")
