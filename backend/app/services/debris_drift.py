"""海漂垃圾位置不确定性传播（情景模型，非真实流场预测）。

物理参数与 ``scripts/drift_scenario_mvp.py`` 同源（理想化沿岸流 + 风漂 +
涡扩散），此处提供两个用途：
1. ``propagate``：解析高斯近似，供决策门控在毫秒级判断"观测是否还够用"；
2. ``simulate_cloud``：粒子平流，供基准构造执行时刻的真值位置。

★ 诚实边界：未接入 Copernicus 等真实流场，不含搁浅/beaching 与波浪
Stokes 漂移；输出是情景不确定性，不是漂移预报。解析近似与粒子云的偏差
由 ``scripts/run_evidence_gate_eval.py`` 的 ``drift_approximation_check()``
实测并登记为 ``drift_approximation_check.json``。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

M_PER_DEG_LAT = 111_320.0

CURRENT_SPEED_MPS = 0.15
CURRENT_DIR_DEG = 45.0
WINDAGE_RANGE = (0.02, 0.04)
WIND_DEFLECT_DEG = 15.0
KH_RANGE = (0.5, 2.0)


def m_per_deg_lon(lat: float) -> float:
    return M_PER_DEG_LAT * math.cos(math.radians(lat))


@dataclass(frozen=True)
class DriftScenario:
    """情景参数；区间即不确定性表达，全部可进 manifest 审计。"""

    current_speed_mps: float = CURRENT_SPEED_MPS
    current_dir_deg: float = CURRENT_DIR_DEG
    wind_speed_mps: float = 5.0
    wind_from_deg: float = 135.0
    windage_range: tuple[float, float] = WINDAGE_RANGE
    kh_range: tuple[float, float] = KH_RANGE
    wind_deflect_deg: float = WIND_DEFLECT_DEG
    label: str = "idealized_coastal_scenario"

    def mean_velocity(self) -> tuple[float, float]:
        """平均漂移速度 (u 东, v 北)，m/s。"""
        cu = self.current_speed_mps * math.sin(math.radians(self.current_dir_deg))
        cv = self.current_speed_mps * math.cos(math.radians(self.current_dir_deg))
        alpha = sum(self.windage_range) / 2.0
        to_dir = math.radians(self.wind_from_deg + 180.0 + self.wind_deflect_deg)
        wu = self.wind_speed_mps * math.sin(to_dir)
        wv = self.wind_speed_mps * math.cos(to_dir)
        return cu + alpha * wu, cv + alpha * wv

    def velocity_spread(self) -> tuple[float, float]:
        """风漂系数区间导致的速度标准差（均匀分布 std = 区间/√12）。"""
        half = (self.windage_range[1] - self.windage_range[0]) / math.sqrt(12.0)
        to_dir = math.radians(self.wind_from_deg + 180.0 + self.wind_deflect_deg)
        return (
            half * self.wind_speed_mps * abs(math.sin(to_dir)),
            half * self.wind_speed_mps * abs(math.cos(to_dir)),
        )


@dataclass(frozen=True)
class PositionBelief:
    """执行时刻的位置信念：预测均值 + 各向同性标准差（米）。"""

    lat: float
    lon: float
    sigma_m: float
    age_s: float
    displacement_m: float


def propagate(
    lat: float,
    lon: float,
    sigma0_m: float,
    age_s: float,
    scenario: DriftScenario | None = None,
) -> PositionBelief:
    """把一次观测传播到 age_s 秒后的位置信念。

    sigma 三项独立叠加：观测误差、涡扩散 sqrt(2·Kh·t)、风漂系数区间。
    """
    sc = scenario or DriftScenario()
    age_s = max(0.0, float(age_s))
    u, v = sc.mean_velocity()
    du, dv = sc.velocity_spread()
    kh_mean = sum(sc.kh_range) / 2.0
    east = u * age_s
    north = v * age_s
    sigma_diff = math.sqrt(2.0 * kh_mean * age_s)
    sigma_param = math.hypot(du * age_s, dv * age_s)
    sigma = math.sqrt(sigma0_m**2 + sigma_diff**2 + sigma_param**2)
    return PositionBelief(
        lat=lat + north / M_PER_DEG_LAT,
        lon=lon + east / m_per_deg_lon(lat),
        sigma_m=sigma,
        age_s=age_s,
        displacement_m=math.hypot(east, north),
    )


def signed_margin_m(belief: PositionBelief, zone_center: tuple[float, float], radius_m: float) -> float:
    """到圆形作业区边界的有符号距离：正=区内，负=区外。"""
    dlat = (belief.lat - zone_center[0]) * M_PER_DEG_LAT
    dlon = (belief.lon - zone_center[1]) * m_per_deg_lon(zone_center[0])
    return radius_m - math.hypot(dlat, dlon)


def prob_inside(margin_m: float, sigma_m: float) -> float:
    """真值仍在区内的概率，沿边界法向的一维高斯近似。

    对凸区这是保守近似（忽略切向不确定性不会把区外点算成区内）；
    非凸/狭长区需改用粒子云统计，基准中两者都会给出。
    """
    if sigma_m <= 1e-9:
        return 1.0 if margin_m >= 0.0 else 0.0
    return 0.5 * math.erfc(-margin_m / (sigma_m * math.sqrt(2.0)))


def simulate_cloud(
    lat: float,
    lon: float,
    sigma0_m: float,
    age_s: float,
    *,
    n_particles: int = 2000,
    dt_s: float = 60.0,
    seed: int = 20260815,
    scenario: DriftScenario | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """粒子平流真值云（与 drift_scenario_mvp 同一积分方案）。"""
    sc = scenario or DriftScenario()
    rng = np.random.default_rng(seed)
    lat_arr = lat + rng.normal(0.0, sigma0_m, n_particles) / M_PER_DEG_LAT
    lon_arr = lon + rng.normal(0.0, sigma0_m, n_particles) / m_per_deg_lon(lat)
    windage = rng.uniform(*sc.windage_range, n_particles)
    kh = rng.uniform(*sc.kh_range, n_particles)
    walk_sigma = np.sqrt(2.0 * kh * dt_s)
    cu = sc.current_speed_mps * math.sin(math.radians(sc.current_dir_deg))
    cv = sc.current_speed_mps * math.cos(math.radians(sc.current_dir_deg))
    to_dir = math.radians(sc.wind_from_deg + 180.0 + sc.wind_deflect_deg)
    wu = sc.wind_speed_mps * math.sin(to_dir)
    wv = sc.wind_speed_mps * math.cos(to_dir)
    steps = max(1, int(round(age_s / dt_s)))
    for _ in range(steps):
        u = cu + windage * wu
        v = cv + windage * wv
        lat_arr += (v * dt_s + rng.normal(0.0, walk_sigma, n_particles)) / M_PER_DEG_LAT
        lon_scale = M_PER_DEG_LAT * np.cos(np.radians(lat_arr))
        lon_arr += (u * dt_s + rng.normal(0.0, walk_sigma, n_particles)) / lon_scale
    return lat_arr, lon_arr


def cloud_inside_fraction(
    cloud: tuple[np.ndarray, np.ndarray],
    zone_center: tuple[float, float],
    radius_m: float,
) -> float:
    lat_arr, lon_arr = cloud
    dlat = (lat_arr - zone_center[0]) * M_PER_DEG_LAT
    dlon = (lon_arr - zone_center[1]) * m_per_deg_lon(zone_center[0])
    return float(np.mean(np.hypot(dlat, dlon) <= radius_m))


def summarize_cloud(cloud: tuple[np.ndarray, np.ndarray]) -> dict[str, float]:
    lat_arr, lon_arr = cloud
    return {
        "lat_mean": float(np.mean(lat_arr)),
        "lon_mean": float(np.mean(lon_arr)),
        "sigma_m": float(
            math.hypot(
                float(np.std(lat_arr)) * M_PER_DEG_LAT,
                float(np.std(lon_arr)) * m_per_deg_lon(float(np.mean(lat_arr))),
            )
            / math.sqrt(2.0)
        ),
    }


def scenario_manifest(scenarios: Sequence[DriftScenario]) -> list[dict]:
    return [
        {
            "label": sc.label,
            "current_speed_mps": sc.current_speed_mps,
            "current_dir_deg": sc.current_dir_deg,
            "wind_speed_mps": sc.wind_speed_mps,
            "wind_from_deg": sc.wind_from_deg,
            "windage_range": list(sc.windage_range),
            "kh_range_m2_s": list(sc.kh_range),
            "wind_deflect_deg": sc.wind_deflect_deg,
        }
        for sc in scenarios
    ]