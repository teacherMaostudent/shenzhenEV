from __future__ import annotations

import csv
import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from .config import CandidateConfig, EvaluationConfig, ForecastConfig, WMAConfig
from .pipeline import PipelineConfig, run_pipeline


@dataclass(frozen=True)
class DynamicUpdateConfig:
    data_dir: Optional[str] = None
    state_dir: str = "dynamic_state"
    output_root: str = "outputs_dynamic"
    horizon: int = 168
    population_size: int = 36
    iterations: int = 45
    budget: float = 85_000_000.0
    random_seed: int = 42


@dataclass(frozen=True)
class DynamicUpdateResult:
    run_id: str
    trigger: str
    output_dir: str
    model_version: str
    model_card: str
    registry: str
    error_history: str
    optimization_history: str
    update_report: str
    schedule_policy: str


def run_dynamic_update(config: DynamicUpdateConfig, trigger: str = "manual") -> DynamicUpdateResult:
    """Run one closed-loop update and persist model/optimization history.

    The current lightweight ST-GNN forecaster has no binary weight file, so the
    saved "model version" is a reproducible model card: data window, graph inputs,
    hyperparameters, prediction metrics, and all output artifact paths. A future
    PyTorch implementation can add a weight file path to the same registry schema.
    """
    timestamp = datetime.now(timezone.utc)
    run_id = timestamp.strftime("%Y%m%dT%H%M%SZ")
    state_dir = Path(config.state_dir)
    output_dir = Path(config.output_root) / run_id
    model_dir = state_dir / "model_versions" / run_id
    state_dir.mkdir(parents=True, exist_ok=True)
    model_dir.mkdir(parents=True, exist_ok=True)

    pipeline_config = PipelineConfig(
        data_dir=config.data_dir,
        output_dir=str(output_dir),
        random_seed=config.random_seed,
        forecast=ForecastConfig(horizon=config.horizon),
        candidate=CandidateConfig(),
        wma=WMAConfig(
            population_size=config.population_size,
            iterations=config.iterations,
            budget=config.budget,
            random_seed=config.random_seed,
        ),
        evaluation=EvaluationConfig(),
    )
    result = run_pipeline(pipeline_config)
    ranked = result["ranked"]
    forecast = result["forecast"]
    dataset = result["dataset"]
    files = result["files"]
    best = ranked[0] if ranked else None

    model_version = f"stgat-bigru-{run_id}"
    model_card_path = model_dir / "model_card.json"
    model_card = {
        "model_version": model_version,
        "run_id": run_id,
        "trigger": trigger,
        "created_at_utc": timestamp.isoformat(),
        "data_dir": config.data_dir,
        "time_range": {
            "start": dataset.times[0].isoformat() if dataset.times else None,
            "end": dataset.times[-1].isoformat() if dataset.times else None,
            "observations": len(dataset.times),
        },
        "spatial_units": len(dataset.zones),
        "stations": len(dataset.stations),
        "forecast_horizon_hours": config.horizon,
        "forecast_metrics": forecast.metrics,
        "wma": {
            "population_size": config.population_size,
            "iterations": config.iterations,
            "budget": config.budget,
        },
        "best_plan": _best_plan_payload(best),
        "artifacts": files,
        "note": "Current model card stores reproducible ST-GNN-compatible model state and metrics. Add a weights_path field when replacing the forecaster with a PyTorch checkpoint.",
    }
    model_card_path.write_text(json.dumps(model_card, ensure_ascii=False, indent=2), encoding="utf-8")

    registry_path = state_dir / "model_registry.jsonl"
    _append_jsonl(registry_path, model_card)
    error_history_path = state_dir / "error_history.csv"
    _append_csv(
        error_history_path,
        _error_history_row(run_id, model_version, trigger, timestamp.isoformat(), forecast.metrics),
        ["run_id", "model_version", "trigger", "created_at_utc", "MAE", "RMSE", "MAPE", "R2", "Peak-MAE"],
    )
    optimization_history_path = state_dir / "optimization_history.csv"
    _append_csv(
        optimization_history_path,
        _optimization_history_row(run_id, model_version, trigger, timestamp.isoformat(), best),
        [
            "run_id",
            "model_version",
            "trigger",
            "created_at_utc",
            "selected_sites",
            "total_cost",
            "demand_coverage",
            "average_service_distance_km",
            "grid_violation_kw",
            "budget_violation",
            "topsis_score",
        ],
    )
    latest_path = state_dir / "latest_run.json"
    latest_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "model_version": model_version,
                "output_dir": str(output_dir),
                "model_card": str(model_card_path),
                "created_at_utc": timestamp.isoformat(),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    update_report_path = model_dir / "dynamic_update_report.md"
    update_report_path.write_text(
        _dynamic_update_report(config, run_id, trigger, model_version, model_card, best),
        encoding="utf-8",
    )
    schedule_policy_path = state_dir / "schedule_policy.md"
    schedule_policy_path.write_text(_schedule_policy_report(), encoding="utf-8")
    return DynamicUpdateResult(
        run_id=run_id,
        trigger=trigger,
        output_dir=str(output_dir),
        model_version=model_version,
        model_card=str(model_card_path),
        registry=str(registry_path),
        error_history=str(error_history_path),
        optimization_history=str(optimization_history_path),
        update_report=str(update_report_path),
        schedule_policy=str(schedule_policy_path),
    )


def run_scheduler(config: DynamicUpdateConfig, trigger: str, interval_seconds: int, max_runs: Optional[int] = None) -> None:
    """Simple foreground scheduler for repeated closed-loop updates."""
    runs = 0
    while max_runs is None or runs < max_runs:
        run_dynamic_update(config, trigger=trigger)
        runs += 1
        if max_runs is not None and runs >= max_runs:
            break
        time.sleep(interval_seconds)


def _best_plan_payload(best) -> Dict[str, object]:
    if not best:
        return {}
    return {
        "label": best.label,
        "selected_sites": len(best.plan.selected_site_ids),
        "selected_site_ids": best.plan.selected_site_ids,
        "chargers": best.plan.chargers,
        "total_cost": best.plan.total_cost,
        "demand_coverage": best.plan.demand_coverage,
        "average_service_distance_km": best.plan.average_service_distance_km,
        "grid_violation_kw": best.plan.grid_violation_kw,
        "budget_violation": best.plan.budget_violation,
        "topsis_score": best.topsis_score,
    }


def _error_history_row(
    run_id: str,
    model_version: str,
    trigger: str,
    created_at: str,
    metrics: Dict[str, float],
) -> Dict[str, object]:
    return {
        "run_id": run_id,
        "model_version": model_version,
        "trigger": trigger,
        "created_at_utc": created_at,
        "MAE": metrics.get("MAE", ""),
        "RMSE": metrics.get("RMSE", ""),
        "MAPE": metrics.get("MAPE", ""),
        "R2": metrics.get("R2", ""),
        "Peak-MAE": metrics.get("Peak-MAE", ""),
    }


def _optimization_history_row(
    run_id: str,
    model_version: str,
    trigger: str,
    created_at: str,
    best,
) -> Dict[str, object]:
    if not best:
        return {
            "run_id": run_id,
            "model_version": model_version,
            "trigger": trigger,
            "created_at_utc": created_at,
            "selected_sites": 0,
            "total_cost": "",
            "demand_coverage": "",
            "average_service_distance_km": "",
            "grid_violation_kw": "",
            "budget_violation": "",
            "topsis_score": "",
        }
    return {
        "run_id": run_id,
        "model_version": model_version,
        "trigger": trigger,
        "created_at_utc": created_at,
        "selected_sites": len(best.plan.selected_site_ids),
        "total_cost": best.plan.total_cost,
        "demand_coverage": best.plan.demand_coverage,
        "average_service_distance_km": best.plan.average_service_distance_km,
        "grid_violation_kw": best.plan.grid_violation_kw,
        "budget_violation": best.plan.budget_violation,
        "topsis_score": best.topsis_score,
    }


def _append_jsonl(path: Path, payload: Dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _append_csv(path: Path, row: Dict[str, object], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists()
    with path.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        writer.writerow(row)


def _dynamic_update_report(
    config: DynamicUpdateConfig,
    run_id: str,
    trigger: str,
    model_version: str,
    model_card: Dict[str, object],
    best,
) -> str:
    metrics = model_card.get("forecast_metrics", {})
    best_payload = _best_plan_payload(best)
    lines = [
        "# UrbanEV-STWMA 动态更新报告",
        "",
        "## 运行身份",
        "",
        f"- 运行编号：`{run_id}`",
        f"- 模型版本：`{model_version}`",
        f"- 触发方式：`{trigger}`",
        f"- 预测窗口：{config.horizon} 小时",
        f"- WMA 种群规模：{config.population_size}",
        f"- WMA 迭代次数：{config.iterations}",
        f"- 预算约束：{config.budget:,.2f}",
        "",
        "## 持续训练如何体现",
        "",
        "本次动态更新会重新读取最新数据，重建治理特征和图结构，执行 ST-GNN 回测与未来需求预测，并把误差指标写入 `error_history.csv`。持续训练依赖的是触发机制，而不是只能依赖定时任务。定时任务适合形成稳定版本序列；数据到达、误差阈值和重大事件触发适合提高响应速度。如果后续替换为 PyTorch 版 ST-GNN，可在本版本目录中同时保存 `.pt` 权重文件；注册表结构已经预留 `model_card.json` 作为版本索引。",
        "",
        "## 误差记录",
        "",
    ]
    for key, value in metrics.items():
        lines.append(f"- {key}：{value}")
    lines.extend(
        [
            "",
            "## 自动刷新选址方案如何体现",
            "",
            "ST-GNN 预测完成后，系统会立刻使用新的分区需求重新生成候选点并运行 WMA。WMA 的帕累托方案、TOPSIS 排序和最终推荐点会写入本次运行输出目录，同时将最优方案摘要追加到 `optimization_history.csv`。",
            "",
        ]
    )
    if best_payload:
        lines.extend(
            [
                f"- 推荐站点数：{best_payload['selected_sites']}",
                f"- 总成本：{best_payload['total_cost']:,.2f}",
                f"- 需求覆盖率：{best_payload['demand_coverage']:.2%}",
                f"- 平均服务距离：{best_payload['average_service_distance_km']:.2f} km",
                f"- TOPSIS 分数：{best_payload['topsis_score']}",
            ]
        )
    lines.extend(
        [
            "",
            "## 建议调度策略",
            "",
            "- 每日：追加最新充电需求和运营状态，运行轻量预测检查。",
            "- 每周：重新生成未来 7 天 ST-GNN 需求预测。",
            "- 每月：增量重训或再拟合 ST-GNN，并重新运行 WMA 选址优化。",
            "- 每季度：完整重训 ST-GNN，更新候选地块、电网容量、土地价格和规划约束。",
            "- 重大事件：新能源车增长异常、新政策、新交通规划或大型活动出现时立即触发一次 `event` 更新。",
        ]
    )
    return "\n".join(lines)


def _schedule_policy_report() -> str:
    return "\n".join(
        [
            "# UrbanEV-STWMA 持续训练触发策略",
            "",
            "## 结论",
            "",
            "持续训练不必然依赖定时任务。它需要一个明确、可审计、可复现的触发机制。定时任务是最简单、最稳定的触发方式，但不是唯一方式。",
            "",
            "## 触发机制类型",
            "",
            "| 触发类型 | 适用场景 | 科学作用 | 工程实现 |",
            "| --- | --- | --- | --- |",
            "| 定时触发 | 每日、每周、每月、每季度例行更新 | 保证模型版本连续，便于论文比较不同时间窗结果 | Windows Task Scheduler、cron、`run_scheduler` |",
            "| 数据到达触发 | 新需求、天气、运营数据入库 | 减少数据滞后，使模型反映最新运营状态 | 数据管道完成后调用 `run_dynamic_update` |",
            "| 误差阈值触发 | MAE、MAPE、Peak-MAE 超过阈值 | 防止模型漂移，保证预测可靠性 | 读取 `error_history.csv` 后触发重训 |",
            "| 事件触发 | 政策、规划、重大活动、车辆增长异常 | 响应外生冲击，避免旧模型失效 | 人工或事件系统调用 `--trigger event` |",
            "",
            "## 推荐策略",
            "",
            "博士论文中建议表述为“混合触发的持续学习闭环”：定时触发负责稳定更新，误差阈值触发负责模型漂移控制，事件触发负责外部冲击响应。这样比单纯写定时任务更严谨。",
            "",
            "## 本项目对应实现",
            "",
            "- `run_dynamic_update.py --trigger weekly`：执行一次周度更新。",
            "- `run_dynamic_update.py --interval-seconds 604800 --max-runs 0`：前台循环调度。",
            "- `dynamic_state/model_registry.jsonl`：模型版本注册表。",
            "- `dynamic_state/error_history.csv`：误差历史，用于判断是否需要阈值触发。",
            "- `dynamic_state/optimization_history.csv`：方案历史，用于比较每次 WMA 刷新结果。",
        ]
    )
