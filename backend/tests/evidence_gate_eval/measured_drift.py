"""实测漂流场：从 NOAA GDP 拉格朗日浮标观测拟合粒子运动所需的统计量。

用途是为 E2 的"实测漂流压力分裂"提供**与门控情景假设无关**的真值运动模型：
金标准的粒子不再按 ``debris_drift.DriftScenario`` 声明的流速/扩散系数运动，
而是按浮标实测的平均流、速度波动与拉格朗日积分时间尺度运动。

模型（数据驱动，不含自由参数）：
    v(t) = U + w(t)，w 为 Ornstein–Uhlenbeck 过程，波动强度 σ_v、相关时间 T
    σ_v、T 来自实测 6 小时速度的去均值样本与拉格朗日自相关；
    U 为该海域实测平均流。
一维 OU 的单粒子色散有闭式解
    Var[x(t+τ)-x(t)] = 2 σ_v² T² (τ/T - 1 + exp(-τ/T))
τ≪T 时为弹道区（∝σ_v²τ²），τ≫T 时为扩散区（等价 K_h=σ_v²T）。
实测弥散（去趋势位移的均方根）用于**检验**该式，不参与拟合。

★ 数据质量处置（相对 scripts/validate_drift_drifters.py 的两处更正）：
1. ``ve/vn`` 含缺测填充值 -999999（本文件 20 个点），旧脚本只用经纬度未受影响，
   本模块凡用速度处一律剔除 |v|>50 m/s；
2. 旧脚本按**索引**取滞后，缺测会造成 42–738 小时的间隔被当成 6 小时位移，
   系统性高估实测弥散；本模块按**时间戳严格匹配**取滞后，并同时报告旧口径。
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import numpy as np

M_PER_DEG_LAT = 111_320.0
DATA_STEP_S = 6 * 3600.0
MIN_POINTS = 60
VELOCITY_FILL_ABS_MPS = 50.0
VALIDATION_LAGS_STEPS = (1, 2, 4, 8, 16, 32)  # x6h = 6h..8d


@dataclass(frozen=True)
class MeasuredDrift:
    """实测漂移参数；全部字段可进 manifest 审计。"""

    mean_u_mps: float          # 东向平均流
    mean_v_mps: float          # 北向平均流
    sigma_v_mps: float         # 去均值速度波动的标准差（两轴平均）
    integral_time_s: float     # 拉格朗日积分时间尺度 T
    kh_ou_m2s: float           # 渐近扩散系数 σ_v²·T
    n_trajectories: int
    n_points: int
    region: str
    source: str
    velocity_pool: tuple[float, ...] = field(default_factory=tuple, repr=False)
    autocorr: dict[str, float] = field(default_factory=dict)
    validation: dict[str, Any] = field(default_factory=dict)
    validation_index_lag: dict[str, Any] = field(default_factory=dict)
    n_fill_velocity_points: int = 0
    n_gap_steps: int = 0

    @property
    def mean_speed_mps(self) -> float:
        return math.hypot(self.mean_u_mps, self.mean_v_mps)

    @property
    def mean_dir_deg(self) -> float:
        return math.degrees(math.atan2(self.mean_u_mps, self.mean_v_mps)) % 360.0

    def sigma_ou_m(self, tau_s: float) -> float:
        """OU 单粒子二维位移均方根（不含观测初始不确定度）。"""
        if tau_s <= 0.0:
            return 0.0
        x = tau_s / self.integral_time_s
        per_axis = 2.0 * self.sigma_v_mps**2 * self.integral_time_s**2 * (
            x - 1.0 + math.exp(-min(x, 500.0))
        )
        return math.sqrt(max(0.0, 2.0 * per_axis))

    def sigma_ou_axis_m(self, tau_s: float) -> float:
        """单轴标准差：门控的 ``prob_inside`` 按边界法向一维高斯处理，须用轴方差。"""
        return self.sigma_ou_m(tau_s) / math.sqrt(2.0)


def m_per_deg_lon(lat: float) -> float:
    return M_PER_DEG_LAT * math.cos(math.radians(lat))


def load_trajectories(csv_path: Path) -> dict[str, dict[str, np.ndarray]]:
    """按浮标 id 分组读取 (time, lat, lon, ve, vn)，时间升序。"""
    traj: dict[str, dict[str, list[float]]] = {}
    with csv_path.open(encoding="utf-8") as handle:
        reader = csv.reader(handle)
        next(reader, None)
        next(reader, None)  # 单位行
        for row in reader:
            if len(row) < 6 or not row[0]:
                continue
            try:
                t = datetime.strptime(row[1], "%Y-%m-%dT%H:%M:%SZ").timestamp()
                entry = traj.setdefault(row[0], {"t": [], "lat": [], "lon": [], "ve": [], "vn": []})
                entry["t"].append(t)
                entry["lat"].append(float(row[2]))
                entry["lon"].append(float(row[3]))
                entry["ve"].append(float(row[4]))
                entry["vn"].append(float(row[5]))
            except ValueError:
                continue
    out = {}
    for key, arrays in traj.items():
        packed = {name: np.asarray(values, dtype=float) for name, values in arrays.items()}
        packed["t"] = packed["t"] - packed["t"][0]
        order = np.argsort(packed["t"], kind="stable")
        out[key] = {name: values[order] for name, values in packed.items()}
    return out


def _xy(arrays: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    lat = arrays["lat"]
    mx = m_per_deg_lon(float(np.mean(lat)))
    return arrays["lon"] * mx, lat * M_PER_DEG_LAT


def _detrend(t: np.ndarray, vals: np.ndarray) -> np.ndarray:
    mt = float(np.mean(t))
    mv = float(np.mean(vals))
    stt = float(np.sum((t - mt) ** 2)) or 1.0
    b = float(np.sum((t - mt) * (vals - mv))) / stt
    a = mv - b * mt
    return vals - (a + b * t)


def _velocities(arrays: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """返回该航迹的 (有效速度 Nx2, 缺测点数)。"""
    vel = np.stack([arrays["ve"], arrays["vn"]], axis=1)
    ok = np.all(np.abs(vel) < VELOCITY_FILL_ABS_MPS, axis=1)
    return vel[ok], int(np.sum(~ok))


def _lag_pairs(t: np.ndarray, lag_s: float, tol_s: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """时间戳严格匹配 (t_j - t_i == lag_s ± tol) 的指标对，避免缺测污染滞后。"""
    n = len(t)
    ii, jj = [], []
    for i in range(n):
        target = t[i] + lag_s
        k = int(np.searchsorted(t, target))
        while k < n and t[k] < target - tol_s:
            k += 1
        j = k
        while j < n and abs(t[j] - target) <= tol_s:
            ii.append(i)
            jj.append(j)
            j += 1
    return np.asarray(ii, dtype=int), np.asarray(jj, dtype=int)


def _dispersion(arrays: dict[str, np.ndarray], lag_s: float, *, strict: bool) -> float | None:
    t = arrays["t"]
    x, y = _xy(arrays)
    tt = t - t[0]
    rx = _detrend(tt, x)
    ry = _detrend(tt, y)
    if strict:
        ii, jj = _lag_pairs(t, lag_s)
        if ii.size == 0:
            return None
        dx = rx[jj] - rx[ii]
        dy = ry[jj] - ry[ii]
    else:  # 旧脚本口径：按索引取滞后
        steps = int(round(lag_s / DATA_STEP_S))
        if len(t) <= steps:
            return None
        dx = rx[steps:] - rx[:-steps]
        dy = ry[steps:] - ry[:-steps]
    if dx.size == 0:
        return None
    return float(np.mean(dx * dx + dy * dy))


def _autocorr_at(arrays: dict[str, np.ndarray], mu: tuple[float, float], lag_s: float) -> float | None:
    """拉格朗日速度自相关：按该航迹自身均值去趋势，避免空间平均流污染相关时间。"""
    ii, jj = _lag_pairs(arrays["t"], lag_s)
    if ii.size == 0:
        return None
    vel = np.stack([arrays["ve"], arrays["vn"]], axis=1)
    ok = np.all(np.abs(vel) < VELOCITY_FILL_ABS_MPS, axis=1)
    keep = ok[ii] & ok[jj]
    ii = ii[keep]
    jj = jj[keep]
    if ii.size == 0:
        return None
    local_mu = np.mean(vel[ok], axis=0)
    a = vel[ii] - local_mu
    b = vel[jj] - local_mu
    denom = float(np.mean(np.sum(vel[ok] - local_mu, axis=1) ** 2))
    if denom <= 0:
        return None
    return float(np.mean(np.sum(a * b, axis=1)) / denom)


def estimate(
    csv_path: Path,
    *,
    region: str = "NOAA GDP drifter_6hour_qc (ERDDAP aoml)",
    n_lags: int = 12,
) -> MeasuredDrift:
    """拟合平均流、波动强度、积分时间尺度，并用实测位移检验 OU 色散。"""
    traj = load_trajectories(csv_path)
    used = {k: v for k, v in traj.items() if len(v["t"]) >= MIN_POINTS}
    per_vel = {k: _velocities(a) for k, a in used.items()}

    vel_all = np.concatenate([pv[0] for pv in per_vel.values()])
    n_fill = int(sum(pv[1] for pv in per_vel.values()))
    mu = (float(np.mean(vel_all[:, 0])), float(np.mean(vel_all[:, 1])))

    # 逐航迹去均值 → 涡动方差（去掉空间上不同的平均流）
    resid = np.concatenate([pv[0] - np.mean(pv[0], axis=0) for pv in per_vel.values()])
    sigma_v = float(math.sqrt(0.5 * (float(np.var(resid[:, 0])) + float(np.var(resid[:, 1])))))

    # 拉格朗日速度自相关（时间严格匹配）→ 积分时间尺度
    corr: dict[str, float] = {}
    values_by_lag: dict[int, list[float]] = {}
    for lag_index in range(1, n_lags + 1):
        lag_s = lag_index * DATA_STEP_S
        vals = [v for v in (_autocorr_at(a, mu, lag_s) for a in used.values()) if v is not None]
        values_by_lag[lag_index] = vals
        corr[f"{lag_index * 6}h"] = round(float(np.mean(vals)), 4) if vals else float("nan")
    total = 0.5
    for lag_index in range(1, n_lags + 1):
        vals = values_by_lag[lag_index]
        if not vals:
            break
        value = float(np.mean(vals))
        if not np.isfinite(value) or value <= 0.0:
            break
        total += value
    integral_time = total * DATA_STEP_S

    theory = MeasuredDrift(
        mean_u_mps=mu[0], mean_v_mps=mu[1], sigma_v_mps=sigma_v,
        integral_time_s=integral_time, kh_ou_m2s=sigma_v**2 * integral_time,
        n_trajectories=len(used), n_points=int(vel_all.shape[0]), region=region, source=str(csv_path),
    )
    validation: dict[str, Any] = {}
    validation_index: dict[str, Any] = {}
    for lag_index in VALIDATION_LAGS_STEPS:
        lag_s = lag_index * DATA_STEP_S
        strict = [v for v in (_dispersion(a, lag_s, strict=True) for a in used.values()) if v is not None]
        loose = [v for v in (_dispersion(a, lag_s, strict=False) for a in used.values()) if v is not None]
        key = f"{lag_index * 6}h"
        predicted = theory.sigma_ou_m(lag_s)
        if strict:
            obs = math.sqrt(float(np.mean(strict)))
            validation[key] = {
                "lag_h": lag_s / 3600.0,
                "n_pairs": int(sum(1 for a in used.values() if _lag_pairs(a["t"], lag_s)[0].size)),
                "observed_rms_m": round(obs, 1),
                "ou_predicted_rms_m": round(predicted, 1),
                "ratio_obs_over_ou": round(obs / predicted, 3) if predicted > 0 else None,
            }
        if loose:
            obs_loose = math.sqrt(float(np.mean(loose)))
            validation_index[key] = {
                "lag_h": lag_s / 3600.0,
                "observed_rms_m_index_lag_legacy": round(obs_loose, 1),
                "inflation_vs_strict": round(obs_loose / obs, 3) if strict else None,
            }
    n_gap = int(sum(np.sum(np.diff(a["t"]) > DATA_STEP_S * 1.5) for a in used.values()))
    return MeasuredDrift(
        mean_u_mps=mu[0],
        mean_v_mps=mu[1],
        sigma_v_mps=sigma_v,
        integral_time_s=integral_time,
        kh_ou_m2s=sigma_v**2 * integral_time,
        n_trajectories=len(used),
        n_points=int(vel_all.shape[0]),
        region=region,
        source=str(csv_path),
        velocity_pool=tuple(map(float, np.round(resid.reshape(-1), 5))),
        autocorr=corr,
        validation=validation,
        validation_index_lag=validation_index,
        n_fill_velocity_points=n_fill,
        n_gap_steps=n_gap,
    )


def simulate_cloud_measured(
    params: MeasuredDrift,
    lat: float,
    lon: float,
    sigma0_m: float,
    age_s: float,
    *,
    n_particles: int = 2000,
    dt_s: float = 600.0,
    seed: int = 20260815,
    scenario: Any = None,
    stress_scale: float = 1.0,
) -> tuple[np.ndarray, np.ndarray]:
    """按实测漂移推进粒子云；签名与 ``simulate_cloud`` 兼容，忽略声明情景。

    涡动速度服从 OU 过程（σ_v、T 来自实测），增量从**实测去均值速度池**中有放回
    抽样，保留实测的非高斯与各向异性；``stress_scale`` 只缩放涡动（1.0 为实测）。
    """
    rng = np.random.default_rng(seed)
    pool = np.asarray(params.velocity_pool, dtype=float).reshape(-1, 2) * stress_scale

    lat_arr = lat + rng.normal(0.0, sigma0_m, n_particles) / M_PER_DEG_LAT
    lon_arr = lon + rng.normal(0.0, sigma0_m, n_particles) / m_per_deg_lon(lat)

    idx = rng.integers(0, len(pool), n_particles)
    wu = pool[idx, 0]
    wv = pool[idx, 1]

    age_s = max(0.0, float(age_s))
    steps = max(1, int(round(age_s / dt_s)))
    dt = age_s / steps
    decay = math.exp(-dt / max(1.0, params.integral_time_s))
    jitter = math.sqrt(max(0.0, 1.0 - decay**2))
    cu, cv = params.mean_u_mps, params.mean_v_mps
    for _ in range(steps):
        wu_prev, wv_prev = wu, wv
        idx = rng.integers(0, len(pool), n_particles)
        wu = decay * wu_prev + jitter * pool[idx, 0]
        wv = decay * wv_prev + jitter * pool[idx, 1]
        # 梯形积分：位移用步首末速度的平均，否则每步会把速度计两次
        east = (cu + 0.5 * (wu_prev + wu)) * dt
        north = (cv + 0.5 * (wv_prev + wv)) * dt
        lat_arr += north / M_PER_DEG_LAT
        lon_arr += east / (M_PER_DEG_LAT * np.cos(np.radians(lat_arr)))
    return lat_arr, lon_arr


def simulation_sigma_check(
    params: MeasuredDrift,
    ages_h: Sequence[float] = (0.25, 0.5, 1.0, 2.0, 4.5, 9.0),
    *,
    lat: float = 26.388,
    lon: float = 119.735,
    sigma0_m: float = 0.0,
    n_particles: int = 8000,
    dt_s: float = 60.0,
    seed: int = 20260815,
) -> list[dict[str, Any]]:
    """离散粒子积分 vs OU 闭式解：真值云与信念模型必须同色散，否则臂间差异是伪影。"""
    rows: list[dict[str, Any]] = []
    for age_h in ages_h:
        age_s = age_h * 3600.0
        clat, clon = simulate_cloud_measured(
            params, lat, lon, sigma0_m, age_s, n_particles=n_particles, dt_s=dt_s, seed=seed
        )
        x = (clon - lon) * m_per_deg_lon(float(np.mean(clat)))
        y = (clat - lat) * M_PER_DEG_LAT
        rms = float(np.sqrt(np.mean((x - np.mean(x)) ** 2 + (y - np.mean(y)) ** 2)))
        predicted = params.sigma_ou_m(age_s)
        rows.append(
            {
                "age_h": float(age_h),
                "cloud_rms_dispersion_m": round(rms, 1),
                "ou_closed_form_m": round(predicted, 1),
                "ratio_cloud_over_formula": round(rms / predicted, 3) if predicted > 0 else None,
                "drift_along_mean_flow_m": round(math.hypot(float(np.mean(x)), float(np.mean(y))), 1),
                "expected_mean_flow_m": round(params.mean_speed_mps * age_s, 1),
            }
        )
    return rows


def dispersion_ladder(params: MeasuredDrift, declared_sigma_fn, ages_h: Sequence[float]) -> list[dict[str, Any]]:
    """实测 OU 色散 vs 门控声明情景色散：信念错设程度逐龄期登记。"""
    rows = []
    for age_h in ages_h:
        age_s = age_h * 3600.0
        measured = params.sigma_ou_m(age_s)
        declared = declared_sigma_fn(age_s)
        rows.append(
            {
                "age_h": float(age_h),
                "measured_ou_sigma_m": round(measured, 1),
                "declared_sigma_m": round(declared, 1),
                "ratio_measured_over_declared": round(measured / declared, 2) if declared > 0 else None,
            }
        )
    return rows


def manifest_of(params: MeasuredDrift, csv_path: Path | None = None) -> dict[str, Any]:
    path = csv_path or Path(params.source)
    return {
        "source": str(path),
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None,
        "region": params.region,
        "n_trajectories_used": params.n_trajectories,
        "n_velocity_points": params.n_points,
        "n_velocity_fill_points_dropped": params.n_fill_velocity_points,
        "n_steps_with_time_gap": params.n_gap_steps,
        "mean_flow": {
            "u_east_mps": round(params.mean_u_mps, 5),
            "v_north_mps": round(params.mean_v_mps, 5),
            "speed_mps": round(params.mean_speed_mps, 5),
            "direction_deg_from_north": round(params.mean_dir_deg, 2),
        },
        "eddy_sigma_v_mps": round(params.sigma_v_mps, 5),
        "lagrangian_integral_time_h": round(params.integral_time_s / 3600.0, 3),
        "kh_ou_m2s": round(params.kh_ou_m2s, 3),
        "velocity_pool_size": len(params.velocity_pool) // 2,
        "velocity_autocorrelation": params.autocorr,
        "dispersion_validation_time_matched": params.validation,
        "dispersion_validation_legacy_index_lag": params.validation_index_lag,
        "honest_boundary": (
            "浮标来自区域性海域（15–26.6°N，含黑潮边缘），非养殖筏区现场；6 小时采样，"
            "亚 6 小时结构由 OU 外推；单粒子绝对弥散大于 2 km 尺度上的相对弥散，偏保守。"
            "本分裂不构成现场漂移验证，只用于检验结论对漂移信念错设的敏感性。"
        ),
    }


if __name__ == "__main__":
    import sys

    ROOT = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(ROOT / "backend"))
    from app.services.debris_drift import DriftScenario, propagate

    csv_path = ROOT / "artifacts/drift-drifter-validation/drifter_cn_2023.csv"
    params = estimate(csv_path)
    moderate = DriftScenario(current_speed_mps=0.15, wind_speed_mps=5.0)
    calm = DriftScenario(current_speed_mps=0.05, wind_speed_mps=2.0)

    def declared(age_s: float, sc=moderate) -> float:
        return propagate(26.388, 119.735, 25.0, age_s, sc).sigma_m

    out = manifest_of(params, csv_path)
    out["declared_vs_measured_sigma"] = [
        {
            "age_h": age,
            "measured_ou_sigma_m": round(params.sigma_ou_m(age * 3600.0), 1),
            "declared_calm_sigma_m": round(declared(age * 3600.0, calm), 1),
            "declared_moderate_sigma_m": round(declared(age * 3600.0, moderate), 1),
            "ratio_vs_moderate": round(params.sigma_ou_m(age * 3600.0) / declared(age * 3600.0, moderate), 2),
        }
        for age in (0.5, 1.0, 2.0, 3.0, 4.5, 6.0, 12.0, 24.0, 48.0)
    ]
    print(json.dumps(out, ensure_ascii=False, indent=2))
