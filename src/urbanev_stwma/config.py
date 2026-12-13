from dataclasses import dataclass


@dataclass(frozen=True)
class ForecastConfig:
    # 原型预测调参入口。窗口和预测长度单位为小时，alpha 控制空间与趋势成分。
    # 论文 PyTorch 图-GRU 的训练参数位于 MEM论文写作/scripts/forecasting/train_direct_fusion.py。
    history_window: int = 168
    horizon: int = 168
    spatial_alpha: float = 0.35
    trend_alpha: float = 0.18


@dataclass(frozen=True)
# 候选生成及容量口径：每区候选数、半径、功率(kW)、单桩日容量(kWh)。归档固定候选的回放不会重生成候选。
class CandidateConfig:
    candidates_per_zone: int = 2
    service_radius_km: float = 3.0
    charger_power_kw: float = 60.0
    charger_daily_capacity_kwh: float = 720.0


@dataclass(frozen=True)
# 多目标选址调参：种群、迭代、预算(元)、最小站距和服务半径(km)、随机种子。不是预测的移动平均。
class WMAConfig:
    population_size: int = 36
    iterations: int = 45
    budget: float = 85_000_000.0
    min_site_distance_km: float = 0.8
    coverage_radius_km: float = 3.0
    random_seed: int = 42
    decay_power: float = 1.0
    uncovered_multiplier: float = 2.0
    fitness_cost_scale: float = 100_000_000
    fitness_uncovered_weight: float = 2.2
    fitness_distance_scale: float = 8.0
    fitness_budget_scale: float = 100_000_000
    fitness_grid_scale: float = 10_000
    penalty_budget_weight: float = 1.0
    penalty_grid_scale: float = 10_000
    penalty_coverage_weight: float = 1.0
    penalty_distance_weight: float = 20.0
    init_base: float = 0.08
    init_demand: float = 0.42
    init_cap: float = 0.72
    leader_probability: float = 0.55
    explore_start: float = 0.47
    explore_end: float = 0.05

    def capacity_decay(self, distance_km: float) -> float:
        if distance_km > self.coverage_radius_km:
            return 0.0
        return max(0.0, 1 - distance_km / self.coverage_radius_km) ** self.decay_power


@dataclass(frozen=True)
# TOPSIS 偏好：成本、覆盖、距离和可选的 POI 权重。需要调整目标偏好时从这里或各实验显式配置入手。
class EvaluationConfig:
    cost_weight: float = 0.34
    coverage_weight: float = 0.42
    distance_weight: float = 0.24
    # POI-enhanced weights (used when real Amap POI data is available)
    poi_business_weight: float = 0.12
    poi_transport_weight: float = 0.10
    poi_saturation_weight: float = 0.05
    poi_mix_weight: float = 0.08


@dataclass(frozen=True)
class AmapPOIConfig:
    """Configuration for Amap POI data collection.

    Attributes:
        api_key: Amap Web-service API key (required to enable real POI collection).
        radii: Search radii in metres. Default ``[1000]``; ``[500, 1000]`` for dual-scale.
        cache_dir: Directory for caching per-location API responses.
        delay_seconds: Delay between API calls to stay within quota limits.
    """

    api_key: str = ""
    radii: tuple = (1000,)
    cache_dir: str = "amap_poi_cache"
    delay_seconds: float = 0.15

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)
