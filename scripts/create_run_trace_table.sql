-- R-KN-14 统一 run trace 表（2026-11-15）
-- 幂等：IF NOT EXISTS；类型对齐 backend/app/models/knowledge.py::KnowledgeRunTrace
CREATE TABLE IF NOT EXISTS t_knowledge_run_trace (
    id BIGSERIAL PRIMARY KEY,
    run_id VARCHAR(64) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    question TEXT NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'completed',
    retrieval_mode VARCHAR(32),
    as_of TIMESTAMPTZ,
    channel VARCHAR(16),
    model VARCHAR(128),
    skill_version VARCHAR(64),
    steps_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    chain_hash VARCHAR(64),
    answer TEXT,
    created_by VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_knowledge_run_trace_run_id UNIQUE (run_id),
    CONSTRAINT chk_knowledge_run_trace_kind CHECK (kind IN ('search','qa')),
    CONSTRAINT chk_knowledge_run_trace_status CHECK (status IN ('completed','failed'))
);
CREATE INDEX IF NOT EXISTS idx_knowledge_run_trace_created ON t_knowledge_run_trace (created_at DESC);
