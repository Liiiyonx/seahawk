"""区域总数自动求和:从 artifacts/multimodal-loop/regions_*.json 统计,
产出 region_totals.json(材料/证据引用此文件,不再手工维护数字)。
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "artifacts" / "multimodal-loop"
OUT = SRC / "region_totals.json"

docs = {}
total = 0
counts_total: dict[str, int] = {}
for f in sorted(SRC.glob("regions_*.json")):
    d = json.loads(f.read_text(encoding="utf-8"))
    n = len(d["regions"])
    per = d["region_counts"]
    docs[f.stem.replace("regions_", "")] = {
        "regions": n,
        "counts": per,
        "pages": d["page_count"],
        "source_file": f.name,
        "file_sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
    }
    total += n
    for k, v in per.items():
        counts_total[k] = counts_total.get(k, 0) + v

out = {
    "artifact_type": "multimodal_region_totals",
    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
    "method": "由 regions_*.json 逐文件 len(regions) 自动求和,禁止手工维护",
    "generator": "scripts/sum_region_counts.py",
    "total_regions": total,
    "counts": counts_total,
    "documents": docs,
}
OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"total={total} counts={counts_total} -> {OUT.name}")
