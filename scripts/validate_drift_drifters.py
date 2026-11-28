"""External ecological-validity probe of the drift scenario against real drifters.

NOAA GDP 6-hour QC drifters (coastal China, 2023). Per trajectory: linear detrend
(remove mean flow), then pooled RMS residual displacement at lags 1/2/4/8 days.
Compare with the declared scenario's TOTAL sigma(t)=sqrt(2*Kh_mean*t+|spread|^2*t^2).

Honest interpretation: K_h alone is NOT identifiable from 6-h sampling at <=8-day
lags (ballistic/shear regime), so we compare total uncertainty growth, not K_h.
Observed regional Lagrangian dispersion exceeds the idealized calm scenario by
~an order of magnitude; the benchmark is therefore a MILD-drift regime and the
scenario remains a scenario, not a forecast. Site-specific calibration belongs to
the pre-registered field pilot (R-FP-01). This probe does NOT validate the model.
"""
import csv
import math
import json
import statistics
import collections
from datetime import datetime
from pathlib import Path

from app.services.debris_drift import KH_RANGE, DriftScenario

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "artifacts/drift-drifter-validation/drifter_cn_2023.csv"
OUT = ROOT / "artifacts/drift-drifter-validation/drifter_sigma_comparison.json"
LAGS = [4, 8, 16, 32]  # x6h = 1,2,4,8 days


def load():
    traj = {}
    with CSV.open(encoding="utf-8") as f:
        r = csv.reader(f)
        next(r); next(r)
        for row in r:
            if len(row) < 6 or not row[0]:
                continue
            try:
                t = datetime.strptime(row[1], "%Y-%m-%dT%H:%M:%SZ").timestamp()
                traj.setdefault(row[0], []).append((t, float(row[2]), float(row[3])))
            except ValueError:
                continue
    return traj


def main():
    sc = DriftScenario()
    spread2 = sum(v * v for v in sc.velocity_spread())
    kh = statistics.mean(KH_RANGE)
    traj = load()
    lagD = collections.defaultdict(list)
    used = 0
    for pts in traj.values():
        pts.sort()
        if len(pts) < 60:
            continue
        used += 1
        lat0 = statistics.mean(p[1] for p in pts)
        mx = 111320.0 * math.cos(math.radians(lat0))
        xs = [(p[2] * mx, p[1] * 111320.0, p[0]) for p in pts]
        t0 = xs[0][2]; ts = [p[2] - t0 for p in xs]; n = len(xs)

        def det(v):
            mt = sum(ts) / n; mv = sum(v) / n
            stt = sum((t - mt) ** 2 for t in ts) or 1.0
            b = sum((t - mt) * (x - mv) for t, x in zip(ts, v)) / stt
            a = mv - b * mt
            return [x - (a + b * t) for t, x in zip(ts, v)]
        rx = det([p[0] for p in xs]); ry = det([p[1] for p in xs])
        for lag in LAGS:
            if n <= lag:
                continue
            dx = [rx[i + lag] - rx[i] for i in range(n - lag)]
            dy = [ry[i + lag] - ry[i] for i in range(n - lag)]
            lagD[lag].append((sum(v * v for v in dx) + sum(v * v for v in dy)) / len(dx))

    rec = {
        "source": "NOAA GDP drifter_6hour_qc (ERDDAP aoml), 105-125E/15-35N, 2023",
        "n_trajectories_total": len(traj), "n_trajectories_used": used,
        "n_points": sum(len(p) for p in traj.values()),
        "kh_mean_m2s": kh, "velocity_spread_mps": list(sc.velocity_spread()),
        "lags": {},
        "interpretation": ("observed regional dispersion >> declared calm scenario "
                           "(~order of magnitude); benchmark is a mild-drift regime; "
                           "scenario not a forecast; K_h not identifiable at these lags"),
    }
    for lag, vals in sorted(lagD.items()):
        tau = lag * 6 * 3600.0
        obs = math.sqrt(statistics.mean(vals))
        model = math.sqrt(2 * kh * tau + spread2 * tau * tau)
        rec["lags"][str(lag)] = {
            "lag_days": lag / 4, "observed_rms_m": round(obs, 1),
            "model_sigma_m": round(model, 1), "ratio_obs_model": round(obs / model, 2),
        }
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(rec, ensure_ascii=False))


if __name__ == "__main__":
    main()