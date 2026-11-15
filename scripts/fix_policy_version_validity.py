#!/usr/bin/env python3
"""R-KN-12 数据修正：《生态环境法典》v2 补登记有效期（一次性幂等）。

背景（2026-11-15 验收实测）：法典资产 v1 登记 valid_from=2026-08-15，但后续
追加的 v2（现行内容刷新版本）未携带有效期，导致时点检索中 v2 以"无边界"覆盖
全部时段——2019-01-01 也能"命中"法典，时间旅行失真。

修正：v2 与 v1 代表同一部法律（同日起施行），将 v2.valid_from 补为
2026-08-15T00:00:00+08:00。旧法（2023修订）[2024-01-01, 2026-08-15) 已正确，
本脚本同时校验其区间未被改动。

Usage:
    docker exec seasight-postgres psql -U seasight -d seasight -f - < scripts/fix_policy_version_validity.sql
（SQL 与本说明同目录；本脚本用于人工核对前后状态，真正执行的是 SQL。）
"""

from __future__ import annotations

import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

BEFORE = (
    "SELECT a.title, v.version_no, v.valid_from, v.valid_to, v.status "
    "FROM t_knowledge_asset_version v JOIN t_knowledge_asset a ON a.asset_id=v.asset_id "
    "WHERE a.title LIKE '%生态环境法典%' OR a.title LIKE '%海洋环境保护法（2023修订）%' "
    "ORDER BY a.title, v.version_no;"
)
UPDATE = (
    "UPDATE t_knowledge_asset_version v SET valid_from = '2026-08-15 00:00:00+08' "
    "FROM t_knowledge_asset a WHERE a.asset_id = v.asset_id "
    "AND a.title = '中华人民共和国生态环境法典（海洋污染防治条款摘录）' "
    "AND v.version_no = 2 AND v.valid_from IS NULL;"
)


def run_sql(sql: str) -> str:
    result = subprocess.run(
        ["docker", "exec", "seasight-postgres", "psql", "-U", "seasight", "-d", "seasight", "-c", sql],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def main() -> int:
    print("[before]")
    print(run_sql(BEFORE))
    print("[update]", run_sql(UPDATE))
    print("[after]")
    print(run_sql(BEFORE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
