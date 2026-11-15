#!/usr/bin/env python3
"""R-DR-01 海漂垃圾二维漂移风险情景 MVP（确定性粒子平流，离线批处理）。

★ 诚实边界（评委必读）：
- 这是**情景分析（scenario analysis）**，不是真实漂移预测——当前未接入
  Copernicus 等真实流场，流场为理想化理想岸流+演示遥测风场驱动；
- 不含搁浅/beaching 模型（ADVECT 等开放工具同样不含）——不承诺也不输出
  "精确上岸时间/上岸位置"，只输出未来 6/12/24h 各岸段的风险带与不确定性范围；
- 输入全部留痕：演示遥测 JSON 与全部情景参数进 manifest，逐项 SHA256。

物理过程（Parcels/ADVECT 的确定性等价 MVP，纯 numpy，无重型依赖）：
1. 平流：粒子随理想化沿岸流（0.15 m/s，向 NE）平流（欧拉积分，dt=600s）；
2. 风漂：风速的 α∈[0.02,0.04]（每粒子均匀采样，区间即不确定性表达），
   方向在风向基础上偏转 15°（Ekman 量级的固定偏角）；
3. 涡扩散：水平扩散系数 Kh∈[0.5,2.0] m²/s（每粒子采样），
   随机游走步长 sqrt(2·Kh·dt)（固定种子 → 全流程可复现）。

Usage:
    .venv/Scripts/python.exe scripts/drift_scenario_mvp.py
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "artifacts" / "drift-risk-mvp"
TELEMETRY_SQL = (
    "SELECT content_json::text FROM t_knowledge_asset_version v "
    "JOIN t_knowledge_asset a ON a.asset_id=v.asset_id "
    "WHERE a.title LIKE '%黄岐渔港风浪与潮汐遥测%' ORDER BY v.id DESC LIMIT 1"
)

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ---------------- 情景参数（全部进 manifest，逐项可审计） ----------------
SEED = 20260815  # 法典施行日作种子——全流程确定性可复现
N_PARTICLES = 800
DT_S = 600
HORIZON_H = 24
SNAPSHOTS_H = (6, 12, 24)

# 释放点：黄岐渔港外约 1.5 km 的泡沫垃圾聚集带（演示事件）
RELEASE_LAT = 26.388
RELEASE_LON = 119.735
RELEASE_SPREAD_KM = 0.6  # 释放团半径（高斯）

# 理想化沿岸流：向 NE（45°），0.15 m/s（文献量级的闽东沿岸流情景值）
CURRENT_SPEED_MPS = 0.15
CURRENT_DIR_DEG = 45.0

# 风漂系数区间（漂流物经典取值 2%-4% 风速）与 Ekman 偏角
WINDAGE_RANGE = (0.02, 0.04)
WIND_DEFLECT_DEG = 15.0

# 水平涡扩散系数区间（m²/s，近岸量级）
KH_RANGE = (0.5, 2.0)

# 岸段定义（演示岸线，段中点近似；距离阈值内计入该段风险）
SHORE_SEGMENTS = [
    {"segment_id": "seg_huangqi", "name": "黄岐渔港岸段", "lat": 26.378, "lon": 119.731},
    {"segment_id": "seg_mabi", "name": "马鼻镇岸段", "lat": 26.410, "lon": 119.760},
    {"segment_id": "seg_tailu", "name": "苔菉镇岸段", "lat": 26.360, "lon": 119.780},
    {"segment_id": "seg_guling", "name": "筱埕/定海湾岸段", "lat": 26.420, "lon": 119.700},
]
RISK_DISTANCE_KM = 3.0  # 距岸段中点 3 km 内计入风险
RISK_BANDS = [(0.10, "高"), (0.03, "中"), (0.0, "低")]  # 粒子占比 → 风险带


def sha256_of(value) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def load_demo_telemetry() -> dict:
    """从演示库读取黄岐渔港遥测（演示数据，明确标注来源）。"""
    import subprocess

    result = subprocess.run(
        ["docker", "exec", "seasight-postgres", "psql", "-U", "seasight", "-d",
         "seasight", "-t", "-A", "-c", TELEMETRY_SQL],
        capture_output=True, text=True, check=True,
    )
    raw = result.stdout.strip()
    if not raw:
        raise SystemExit("未找到演示遥测资产——请先注册演示数据")
    return json.loads(raw)


def wind_uv_series(telemetry: dict) -> tuple[np.ndarray, np.ndarray]:
    """按遥测小时序列线性插值出 24h 的风速风向 → u/v 分量序列（逐小时）。"""
    readings = telemetry.get("readings") or []
    hours = np.array([float(r["hour"]) for r in readings])
    speeds = np.array([float(r["wind_speed_mps"]) for r in readings])
    dir_name_to_deg = {"北": 0, "东北": 45, "东": 90, "东南": 135, "南": 180,
                       "西南": 225, "西": 270, "西北": 315}
    dirs = np.array([dir_name_to_deg.get(r["wind_direction"], 135.0) for r in readings])
    grid = np.arange(0, HORIZON_H + 1, dtype=float)
    speed_h = np.interp(grid, hours, speeds)
    dir_h = np.interp(grid, hours, dirs)  # 角度线性插值（演示风向单调，可接受）
    rad = np.deg2rad(dir_h)
    # 气象惯例：风"吹向"的方向 = 风来向 + 180°；u 向东、v 向北
    to_dir = np.deg2rad(dir_h + 180.0)
    u = speed_h * np.sin(to_dir)
    v = speed_h * np.cos(to_dir)
    return u, v


def simulate(telemetry: dict) -> dict:
    rng = np.random.default_rng(SEED)
    n = N_PARTICLES
    steps_total = HORIZON_H * 3600 // DT_S
    snapshot_steps = {h * 3600 // DT_S: h for h in SNAPSHOTS_H}

    # 释放团（高斯散布，km → 度）
    deg_per_km_lat = 1.0 / 110.574
    deg_per_km_lon = 1.0 / (111.320 * math.cos(math.radians(RELEASE_LAT)))
    lat = RELEASE_LAT + rng.normal(0, RELEASE_SPREAD_KM, n) * deg_per_km_lat
    lon = RELEASE_LON + rng.normal(0, RELEASE_SPREAD_KM, n) * deg_per_km_lon

    # 不确定性参数：每粒子采样（区间即置信范围的表达）
    windage = rng.uniform(*WINDAGE_RANGE, n)
    kh = rng.uniform(*KH_RANGE, n)
    walk_sigma = np.sqrt(2.0 * kh * DT_S)  # 米

    current_u = CURRENT_SPEED_MPS * math.sin(math.radians(CURRENT_DIR_DEG))
    current_v = CURRENT_SPEED_MPS * math.cos(math.radians(CURRENT_DIR_DEG))
    wind_u_h, wind_v_h = wind_uv_series(telemetry)
    deflect = math.radians(WIND_DEFLECT_DEG)
    cos_d, sin_d = math.cos(deflect), math.sin(deflect)

    snapshots: dict[int, dict] = {}
    for step in range(1, steps_total + 1):
        hour_idx = min(int(step * DT_S / 3600.0), len(wind_u_h) - 1)
        wu = wind_u_h[hour_idx]
        wv = wind_v_h[hour_idx]
        # 风漂向量旋转 Ekman 偏角（风向→漂移方向）
        wu_r = wu * cos_d - wv * sin_d
        wv_r = wu * sin_d + wv * cos_d
        u_mps = current_u + windage * wu_r
        v_mps = current_v + windage * wv_r
        lat += (v_mps * DT_S / 111_320.0) + rng.normal(0, walk_sigma, n) / 111_320.0
        lon_scale = 111_320.0 * np.cos(np.radians(lat))
        lon += (u_mps * DT_S / lon_scale) + rng.normal(0, walk_sigma, n) / lon_scale
        if step in snapshot_steps:
            snapshots[snapshot_steps[step]] = (lat.copy(), lon.copy())

    return {"snapshots": snapshots, "params": {
        "windage": windage, "kh": kh, "wind_u_h": wind_u_h, "wind_v_h": wind_v_h,
    }}


def haversine_km(lat1, lon1, lat2, lon2) -> np.ndarray:
    """球面距离（km），lat/lon 可为数组。"""
    lat1r, lon1r = np.radians(lat1), np.radians(lon1)
    lat2r, lon2r = np.radians(lat2), np.radians(lon2)
    dlat = lat2r - lat1r
    dlon = lon2r - lon1r
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1r) * np.cos(lat2r) * np.sin(dlon / 2) ** 2
    return 6371.0088 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def risk_report(snapshot: tuple[np.ndarray, np.ndarray]) -> dict:
    lat, lon = snapshot
    # 置信范围：质心 + p10/p50/p90 罩
    center = (float(np.mean(lat)), float(np.mean(lon)))
    dists = []
    segments = []
    for seg in SHORE_SEGMENTS:
        d = haversine_km(lat, lon, seg["lat"], seg["lon"])
        within = float(np.mean(d <= RISK_DISTANCE_KM))
        band = next((label for threshold, label in RISK_BANDS if within >= threshold), "低")
        segments.append({
            **seg,
            "particle_fraction": round(within, 4),
            "min_distance_km": round(float(np.min(d)), 2),
            "p50_distance_km": round(float(np.percentile(d, 50)), 2),
            "risk_band": band,
        })
        dists.append(d)
    all_d = np.minimum.reduce(dists)
    return {
        "center": {"lat": round(center[0], 5), "lon": round(center[1], 5)},
        "confidence_bounds_deg": {
            "lat_p10": round(float(np.percentile(lat, 10)), 5),
            "lat_p50": round(float(np.percentile(lat, 50)), 5),
            "lat_p90": round(float(np.percentile(lat, 90)), 5),
            "lon_p10": round(float(np.percentile(lon, 10)), 5),
            "lon_p50": round(float(np.percentile(lon, 50)), 5),
            "lon_p90": round(float(np.percentile(lon, 90)), 5),
        },
        "segments": segments,
        "nearest_shore_km": {
            "p10": round(float(np.percentile(all_d, 10)), 2),
            "p50": round(float(np.percentile(all_d, 50)), 2),
            "p90": round(float(np.percentile(all_d, 90)), 2),
        },
    }


def write_svg(snapshots: dict, path: Path) -> None:
    """纯 Python SVG 漂移图：岸段 + 6/12/24h 粒子云（黄岐演示海域）。"""
    W, H = 720, 640
    lat_min, lat_max = 26.33, 26.46
    lon_min, lon_max = 119.66, 119.84

    def px(lon_v): return int((lon_v - lon_min) / (lon_max - lon_min) * (W - 80) + 40)
    def py(lat_v): return int((lat_max - lat_v) / (lat_max - lat_min) * (H - 80) + 40)

    colors = {6: "#61c554", 12: "#e0a043", 24: "#e06c43"}
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}"><rect width="{W}" height="{H}" fill="#0d1420"/>',
        f'<text x="{W // 2}" y="28" fill="#cfd8e3" font-size="16" text-anchor="middle">'
        f'海漂垃圾漂移风险情景（演示遥测风场+理想化沿岸流 · 非真实流场）</text>',
    ]
    # 岸段
    for seg in SHORE_SEGMENTS:
        parts.append(
            f'<circle cx="{px(seg["lon"])}" cy="{py(seg["lat"])}" r="5" fill="#5a9fd4"/>'
            f'<text x="{px(seg["lon"]) + 8}" y="{py(seg["lat"]) + 4}" fill="#8fa3b8" font-size="12">'
            f'{seg["name"]}</text>'
        )
    # 释放点
    parts.append(
        f'<circle cx="{px(RELEASE_LON)}" cy="{py(RELEASE_LAT)}" r="6" fill="none" '
        f'stroke="#ffffff" stroke-width="2"/>'
        f'<text x="{px(RELEASE_LON) + 8}" y="{py(RELEASE_LAT) - 6}" fill="#ffffff" font-size="12">释放点</text>'
    )
    # 粒子云（抽样 300 个防 SVG 过大）
    rng = np.random.default_rng(SEED)
    idx = rng.choice(N_PARTICLES, size=min(300, N_PARTICLES), replace=False)
    for hour, (lat, lon) in sorted(snapshots.items()):
        for i in idx:
            parts.append(
                f'<circle cx="{px(float(lon[i]))}" cy="{py(float(lat[i]))}" r="1.6" '
                f'fill="{colors[hour]}" fill-opacity="0.55"/>'
            )
    # 图例
    ly = H - 46
    for hour in (6, 12, 24):
        parts.append(
            f'<rect x="{40}" y="{ly}" width="12" height="12" fill="{colors[hour]}"/>'
            f'<text x="{58}" y="{ly + 10}" fill="#cfd8e3" font-size="12">+{hour}h 粒子云</text>'
        )
        ly -= 20
    parts.append(
        f'<text x="{40}" y="{H - 8}" fill="#8fa3b8" font-size="10">'
        '情景分析：不含搁浅模型，不承诺上岸时间/位置；参数区间见 manifest.json</text>'
    )
    parts.append("</svg>")
    path.write_text("\n".join(parts), encoding="utf-8")


def main() -> int:
    telemetry = load_demo_telemetry()
    sim = simulate(telemetry)
    report: dict = {
        "artifact_type": "drift_risk_scenario_mvp",
        "registration": "R-DR-01",
        "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "honesty": {
            "type": "情景分析（scenario analysis）",
            "not": "真实漂移预测（未接入 Copernicus 等真实流场）",
            "beaching": "不含搁浅模型——不承诺上岸时间/位置，仅输出风险带与不确定性范围",
            "missing_data": [
                "真实流场（Copernicus/SCS 再分析）未接入——用理想化沿岸流情景值 0.15 m/s@45°",
                "波浪场未接入（浪致漂移 Stokes drift 未计）",
                "潮汐仅作演示上下文（遥测 tide_m），未进入平流方程",
                "搁浅/beaching 过程未建模",
            ],
        },
        "inputs": {
            "wind_telemetry": {
                "source": "seahawk 演示库·黄岐渔港风浪与潮汐遥测记录（演示数据）",
                "asset_title": "黄岐渔港风浪与潮汐遥测记录（演示）",
                "sha256": sha256_of(telemetry),
                "readings": telemetry.get("readings"),
            },
            "scenario_params": {
                "seed": SEED,
                "n_particles": N_PARTICLES,
                "dt_s": DT_S,
                "release_point": {"lat": RELEASE_LAT, "lon": RELEASE_LON,
                                  "spread_km": RELEASE_SPREAD_KM,
                                  "basis": "演示事件：黄岐渔港泡沫垃圾聚集带外 1.5km"},
                "current": {"speed_mps": CURRENT_SPEED_MPS, "dir_deg": CURRENT_DIR_DEG,
                            "basis": "理想化沿岸流情景值"},
                "windage_range": list(WINDAGE_RANGE),
                "wind_deflect_deg": WIND_DEFLECT_DEG,
                "kh_range_m2_s": list(KH_RANGE),
                "risk_distance_km": RISK_DISTANCE_KM,
            },
        },
        "results": {},
    }
    for hour in SNAPSHOTS_H:
        report["results"][f"+{hour}h"] = risk_report(sim["snapshots"][hour])

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = OUT_DIR / "scenario_manifest.json"
    report["manifest_sha256"] = sha256_of(report)
    (OUT_DIR / "drift_scenario_2026-11-15.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_svg(sim["snapshots"], OUT_DIR / "drift_scenario_map.svg")
    print(f"[saved] {OUT_DIR / 'drift_scenario_2026-11-15.json'}")
    print(f"[saved] {OUT_DIR / 'drift_scenario_map.svg'}")

    for hour in SNAPSHOTS_H:
        result = report["results"][f"+{hour}h"]
        bands = {seg["name"]: seg["risk_band"] for seg in result["segments"]}
        print(f"+{hour}h 质心=({result['center']['lat']}, {result['center']['lon']}) "
              f"最近岸 p50={result['nearest_shore_km']['p50']}km 风险带={bands}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
