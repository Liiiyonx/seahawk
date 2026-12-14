-- ============================================================================
-- Oceanus 决策环指标导出（只读）
--
-- 用途：为论文 §IV 的 "Decision-loop behaviour" 表提供真实数字。
--       全部为 SELECT / 聚合，不写库、不改表。
--
-- 运行（在部署机的仓库根目录）：
--   docker compose exec -T postgres \
--     psql -U seasight -d seasight -f - < scripts/export_decision_loop_metrics.sql
--
-- 若库名/账号不同，替换 -U / -d 两个参数（默认见 backend/app/core/config.py：
--   POSTGRES_DB=seasight, POSTGRES_USER=seasight，品牌改名时刻意保留了 seasight）。
--
-- 输出是一列 (metric, value)。直接对着下面这张表填数字即可：
--
--   \begin{tabular}{lr}
--   \toprule
--   Quantity & Value \\
--   \midrule
--   Decisions logged                         & <runs_logged> \\
--   Blocked by policy guard                  & <runs_policy_denied> (<pct_policy_denied>\%) \\
--   Routed to human approval                 & <approvals_requested> \\
--   Approved / rejected / pending            & <approvals_approved> / <approvals_rejected> / <approvals_pending> \\
--   Median approval latency                  & <median_approval_latency_s>\,s \\
--   Median decision-to-dispatch latency      & <median_run_duration_s>\,s \\
--   Traces with full version binding         & <traces_fully_versioned> / <decision_traces> (<pct_traces_fully_versioned>\%) \\
--   Citations stored per decision (mean)     & <mean_citations_per_trace> \\
--   \bottomrule
--   \end{tabular}
--
-- 口径说明（写进论文脚注，避免审稿人追问）：
--   * "Decisions logged" = t_agent_run 行数，一次触发到终止记一条。
--   * "Blocked" = termination_reason = 'policy_denied'，即 guard 拒绝后 run 终止，
--     未产生任何设备指令。
--   * "Routed to approval" = t_agent_approval 行数；pending 指 decision 为空。
--   * 时延用中位数（percentile_cont 0.5），不用均值——样本少时均值会被单条长尾带偏。
--   * "Traces with full version binding" = t_decision_trace 中 ontology_version_id
--     与 policy_version 同时非空的比例，这是"可重放"的结构性前提。
-- ============================================================================

WITH r AS (
    SELECT run_id, status, termination_reason, started_at, finished_at
    FROM t_agent_run
),
a AS (
    SELECT decision, requested_at, decided_at
    FROM t_agent_approval
),
tr AS (
    SELECT trace_id, ontology_version_id, policy_version
    FROM t_decision_trace
),
ev AS (
    SELECT trace_id, count(*) AS n
    FROM t_decision_evidence
    GROUP BY trace_id
)
SELECT 'runs_logged' AS metric,
       count(*)::text AS value
FROM r

UNION ALL
SELECT 'runs_terminal',
       count(*)::text
FROM r
WHERE status IN ('succeeded', 'failed', 'cancelled', 'expired')

UNION ALL
SELECT 'runs_policy_denied',
       count(*)::text
FROM r
WHERE termination_reason = 'policy_denied'

UNION ALL
SELECT 'pct_policy_denied',
       coalesce(round(100.0 * count(*) FILTER (WHERE termination_reason = 'policy_denied')
                      / nullif(count(*), 0), 1)::text, 'n/a')
FROM r

UNION ALL
SELECT 'approvals_requested',
       count(*)::text
FROM a

UNION ALL
SELECT 'approvals_approved',
       count(*)::text
FROM a
WHERE decision = 'approved'

UNION ALL
SELECT 'approvals_rejected',
       count(*)::text
FROM a
WHERE decision = 'rejected'

UNION ALL
SELECT 'approvals_cancelled',
       count(*)::text
FROM a
WHERE decision = 'cancelled'

UNION ALL
SELECT 'approvals_pending',
       count(*)::text
FROM a
WHERE decision IS NULL

UNION ALL
SELECT 'median_approval_latency_s',
       coalesce(round((percentile_cont(0.5) WITHIN GROUP (
                           ORDER BY EXTRACT(EPOCH FROM (decided_at - requested_at))
                       ))::numeric, 0)::text, 'n/a')
FROM a
WHERE decided_at IS NOT NULL
  AND decided_at >= requested_at

UNION ALL
SELECT 'median_run_duration_s',
       coalesce(round((percentile_cont(0.5) WITHIN GROUP (
                           ORDER BY EXTRACT(EPOCH FROM (finished_at - started_at))
                       ))::numeric, 0)::text, 'n/a')
FROM r
WHERE finished_at IS NOT NULL
  AND started_at IS NOT NULL

UNION ALL
SELECT 'decision_traces',
       count(*)::text
FROM tr

UNION ALL
SELECT 'traces_fully_versioned',
       count(*)::text
FROM tr
WHERE ontology_version_id IS NOT NULL
  AND policy_version IS NOT NULL

UNION ALL
SELECT 'pct_traces_fully_versioned',
       coalesce(round(100.0 * count(*) FILTER (
                          WHERE ontology_version_id IS NOT NULL
                            AND policy_version IS NOT NULL)
                      / nullif(count(*), 0), 1)::text, 'n/a')
FROM tr

UNION ALL
SELECT 'mean_citations_per_trace',
       coalesce(round(avg(coalesce(ev.n, 0))::numeric, 2)::text, 'n/a')
FROM tr
LEFT JOIN ev USING (trace_id)

ORDER BY 1;
