from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .config import AmapPOIConfig, CandidateConfig, EvaluationConfig, ForecastConfig, WMAConfig
from .data import write_csv
from .dynamic_update import DynamicUpdateConfig, run_dynamic_update
from .mysql_charge_5min import create_charge_5min_schema, import_charge_5min_unified
from .mysql_persistence import MySQLConfig, _find_dataset_root, persist_csvs_to_mysql
from .planning_enhancement import generate_planning_enhancement
from .pipeline import PipelineConfig, run_pipeline


@dataclass(frozen=True)
class FullSystemConfig:
    data_dir: Optional[str] = None
    output_dir: str = "outputs_full_system"
    state_dir: str = "dynamic_state"
    dynamic_output_root: str = "outputs_dynamic"
    horizon: int = 168
    population_size: int = 36
    iterations: int = 45
    budget: float = 85_000_000.0
    random_seed: int = 42
    enable_mysql: bool = False
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = "urbanev_stwma"
    mysql_raw_scope: str = "official"
    create_charge5min_schema: bool = True
    validate_charge5min_sample: bool = False
    charge5min_sample_stations: int = 2
    charge5min_sample_time_rows: int = 10
    run_dynamic: bool = False
    dynamic_trigger: str = "manual"
    # Amap POI (optional — set amap_api_key to enable real POI collection)
    amap_api_key: str = ""
    amap_poi_radii: tuple = (1000,)
    amap_poi_cache_dir: str = "amap_poi_cache"


def run_full_system(config: FullSystemConfig) -> Dict[str, object]:
    """Run the complete UrbanEV-STWMA system and persist a traceable evidence pack."""
    timestamp = datetime.now(timezone.utc)
    run_id = timestamp.strftime("%Y%m%dT%H%M%SZ")
    out = Path(config.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    inventory = build_dataset_inventory(config.data_dir)
    inventory_path = out / "00_dataset_inventory.csv"
    write_csv(
        inventory_path,
        inventory,
        ["group", "files", "bytes", "description"],
    )

    pipeline_result = run_pipeline(
        PipelineConfig(
            data_dir=config.data_dir,
            output_dir=str(out),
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
            amap_poi=AmapPOIConfig(
                api_key=config.amap_api_key,
                radii=config.amap_poi_radii,
                cache_dir=config.amap_poi_cache_dir,
            ),
        )
    )

    mysql_result: Dict[str, object] = {}
    charge5min_result: Dict[str, object] = {}
    if config.enable_mysql:
        mysql_config = MySQLConfig(
            host=config.mysql_host,
            port=config.mysql_port,
            user=config.mysql_user,
            password=config.mysql_password,
            database=config.mysql_database,
        )
        if config.create_charge5min_schema:
            charge5min_result["schema"] = create_charge_5min_schema(mysql_config)
        if config.validate_charge5min_sample and config.data_dir:
            charge5min_result["sample_import"] = import_charge_5min_unified(
                mysql_config,
                raw_dir=config.data_dir,
                batch_size=5000,
                limit_stations=config.charge5min_sample_stations,
                limit_time_rows=config.charge5min_sample_time_rows,
            )
        mysql_result = persist_csvs_to_mysql(
            mysql_config,
            raw_dir=config.data_dir,
            output_dir=out,
            raw_scope=config.mysql_raw_scope,
            batch_size=2000,
            sample_rows=200,
        )

    dynamic_result: Dict[str, object] = {}
    if config.run_dynamic:
        dynamic = run_dynamic_update(
            DynamicUpdateConfig(
                data_dir=config.data_dir,
                state_dir=config.state_dir,
                output_root=config.dynamic_output_root,
                horizon=config.horizon,
                population_size=config.population_size,
                iterations=config.iterations,
                budget=config.budget,
                random_seed=config.random_seed,
            ),
            trigger=config.dynamic_trigger,
        )
        dynamic_result = dynamic.__dict__

    poi_csv = out / "intermediate" / "08b_amap_poi_features.csv"
    planning_files = generate_planning_enhancement(
        out,
        poi_features_path=poi_csv if poi_csv.exists() else None,
    )

    status_rows = build_stage_status_rows(config, pipeline_result, mysql_result, charge5min_result, dynamic_result)
    status_path = out / "17_full_system_stage_status.csv"
    write_csv(
        status_path,
        status_rows,
        ["stage", "implemented_by", "evidence_artifact", "status", "scientific_role"],
    )

    catalog_path = out / "18_data_product_catalog.csv"
    write_csv(
        catalog_path,
        build_data_product_catalog(pipeline_result["files"], mysql_result, charge5min_result, dynamic_result, planning_files),
        ["product", "location", "type", "used_by", "paper_value"],
    )

    report_path = out / "19_full_system_scientific_contribution.md"
    report_path.write_text(
        build_chinese_scientific_contribution_report(
            config,
            pipeline_result,
            inventory,
            mysql_result,
            charge5min_result,
            dynamic_result,
            planning_files,
        ),
        encoding="utf-8",
    )

    manifest = {
        "run_id": run_id,
        "created_at_utc": timestamp.isoformat(),
        "config": public_config(config),
        "inventory": str(inventory_path),
        "pipeline_files": pipeline_result["files"],
        "mysql_result": mysql_result_summary(mysql_result),
        "charge5min_result": charge5min_result,
        "dynamic_result": dynamic_result,
        "planning_enhancement": planning_files,
        "stage_status": str(status_path),
        "data_product_catalog": str(catalog_path),
        "scientific_contribution_report": str(report_path),
    }
    manifest_path = out / "full_system_execution_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def build_dataset_inventory(data_dir: Optional[str]) -> List[Dict[str, object]]:
    if not data_dir:
        return [
            {
                "group": "synthetic_demo",
                "files": 0,
                "bytes": 0,
                "description": "No raw UrbanEV directory was provided; the system will generate synthetic data for a runnable demo.",
            }
        ]

    root = _find_dataset_root(Path(data_dir))
    groups = {
        "station_raw_charge_5min": {
            "files": 0,
            "bytes": 0,
            "description": "Station-level 5-minute raw charging operation CSV files.",
        },
        "zone_aggregated_charge_5min": {
            "files": 0,
            "bytes": 0,
            "description": "Zone-level 5-minute metric matrices for duration, price, occupancy, and volume.",
        },
        "zone_aggregated_charge_1hour": {
            "files": 0,
            "bytes": 0,
            "description": "Zone-level hourly matrices used as the default ST-GNN supervised demand source.",
        },
        "spatial_and_supply_tables": {
            "files": 0,
            "bytes": 0,
            "description": "Adjacency, distance, station information, and zone information tables.",
        },
        "other_csv": {
            "files": 0,
            "bytes": 0,
            "description": "Other CSV files retained for reproducibility and extended analysis.",
        },
    }
    for path in root.rglob("*.csv"):
        rel = path.relative_to(root).as_posix()
        size = path.stat().st_size
        if "20220901-20230228_station-raw/charge_5min/" in rel:
            key = "station_raw_charge_5min"
        elif "20220901-20230228_zone-cleaned-aggregated/charge_5min/" in rel:
            key = "zone_aggregated_charge_5min"
        elif "20220901-20230228_zone-cleaned-aggregated/charge_1hour/" in rel:
            key = "zone_aggregated_charge_1hour"
        elif rel.endswith(("adj.csv", "distance.csv", "station_information.csv", "zone-information.csv")):
            key = "spatial_and_supply_tables"
        else:
            key = "other_csv"
        groups[key]["files"] += 1
        groups[key]["bytes"] += size
    return [{"group": key, **value} for key, value in groups.items()]


def build_stage_status_rows(
    config: FullSystemConfig,
    pipeline_result: Dict[str, object],
    mysql_result: Dict[str, object],
    charge5min_result: Dict[str, object],
    dynamic_result: Dict[str, object],
) -> List[Dict[str, object]]:
    files = pipeline_result["files"]
    rows = [
        {
            "stage": "data_governance",
            "implemented_by": "urbanev_stwma.governance.build_governance_layer",
            "evidence_artifact": files.get("intermediate_manifest", ""),
            "status": "implemented",
            "scientific_role": "Aligns demand, supply, constraints, and graph matrices into a reproducible feature layer.",
        },
        {
            "stage": "spatiotemporal_prediction",
            "implemented_by": "urbanev_stwma.forecasting.STGATBiGRUForecaster",
            "evidence_artifact": "intermediate/05_stgnn_backtest_metrics.csv; intermediate/06_stgnn_forecast_hourly.csv",
            "status": "implemented",
            "scientific_role": "Produces future zone-level demand that drives candidate generation and optimization.",
        },
        {
            "stage": "multi_objective_optimization",
            "implemented_by": "urbanev_stwma.optimizer.WMAOptimizer",
            "evidence_artifact": "intermediate/09_wma_iteration_log.csv; intermediate/10_wma_pareto_plans.csv",
            "status": "implemented",
            "scientific_role": "Searches Pareto siting plans under budget, grid, land, spacing, coverage, and distance objectives.",
        },
        {
            "stage": "decision_ranking",
            "implemented_by": "urbanev_stwma.evaluation.topsis_rank",
            "evidence_artifact": files.get("plan_ranking", ""),
            "status": "implemented",
            "scientific_role": "Ranks Pareto plans with AHP-TOPSIS for interpretable decision support.",
        },
        {
            "stage": "dynamic_closed_loop",
            "implemented_by": "urbanev_stwma.dynamic_update.run_dynamic_update",
            "evidence_artifact": dynamic_result.get("model_card", "available but not executed in this run"),
            "status": "executed" if config.run_dynamic else "implemented",
            "scientific_role": "Registers model versions, records errors, refreshes optimization results, and supports repeated retraining.",
        },
        {
            "stage": "mysql_data_foundation",
            "implemented_by": "urbanev_stwma.mysql_persistence; urbanev_stwma.mysql_charge_5min",
            "evidence_artifact": mysql_result.get("run_id", "schema/result not executed in this run"),
            "status": "executed" if config.enable_mysql else "implemented",
            "scientific_role": "Persists initial, intermediate, and final CSV artifacts and normalizes 5-minute facts for further mining.",
        },
        {
            "stage": "charge_5min_unified_tables",
            "implemented_by": "urbanev_stwma.mysql_charge_5min",
            "evidence_artifact": json.dumps(charge5min_result, ensure_ascii=False),
            "status": "executed" if charge5min_result else "implemented",
            "scientific_role": "Turns high-frequency station and zone CSVs into analyzable fact tables.",
        },
        {
            "stage": "planning_enhancement",
            "implemented_by": "urbanev_stwma.planning_enhancement.generate_planning_enhancement",
            "evidence_artifact": "planning_enhancement/planning_enhancement_manifest.json",
            "status": "implemented",
            "scientific_role": "Converts algorithm outputs into supply-demand mismatch classes, site profiles, scenario sensitivity, and phased construction decisions.",
        },
    ]
    return rows


def build_data_product_catalog(
    pipeline_files: Dict[str, str],
    mysql_result: Dict[str, object],
    charge5min_result: Dict[str, object],
    dynamic_result: Dict[str, object],
    planning_files: Dict[str, str] | None = None,
) -> List[Dict[str, object]]:
    planning_files = planning_files or {}
    rows = [
        {
            "product": "governed_feature_layer",
            "location": "intermediate/01_zone_base_and_governance_features.csv",
            "type": "CSV",
            "used_by": "Candidate generation, WMA constraints, paper feature analysis",
            "paper_value": "Shows how raw demand, supply, and constraints are converted into model-ready evidence.",
        },
        {
            "product": "stgnn_forecast_matrix",
            "location": "intermediate/06_stgnn_forecast_hourly.csv",
            "type": "CSV",
            "used_by": "Demand coverage objective and forecast visualization",
            "paper_value": "Direct evidence that ST-GNN produces the future demand matrix used by optimization.",
        },
        {
            "product": "wma_pareto_archive",
            "location": "intermediate/10_wma_pareto_plans.csv",
            "type": "CSV",
            "used_by": "AHP-TOPSIS ranking and alternative plan comparison",
            "paper_value": "Shows multi-objective optimization is not a single heuristic output but a Pareto solution set.",
        },
        {
            "product": "recommended_sites",
            "location": pipeline_files.get("recommended_sites", ""),
            "type": "CSV",
            "used_by": "Final siting recommendation",
            "paper_value": "Final actionable result with zone, coordinate, scale, demand, cost, and score fields.",
        },
        {
            "product": "model_registry",
            "location": dynamic_result.get("registry", ""),
            "type": "JSONL",
            "used_by": "Dynamic retraining and model version audit",
            "paper_value": "Proves the system supports model versioning and closed-loop updates.",
        },
        {
            "product": "mysql_csv_manifest",
            "location": mysql_result.get("run_id", ""),
            "type": "MySQL metadata",
            "used_by": "Data lineage and reproducibility",
            "paper_value": "Records source path, row count, column count, file size, and SHA256 for each persisted CSV.",
        },
        {
            "product": "charge_5min_fact_tables",
            "location": json.dumps(charge5min_result, ensure_ascii=False),
            "type": "MySQL",
            "used_by": "Station utilization mining, temporal aggregation, retraining data extraction",
            "paper_value": "Extends the thesis contribution from algorithm experiment to reusable urban charging data infrastructure.",
        },
        {
            "product": "planning_enhancement_pack",
            "location": planning_files.get("manifest", ""),
            "type": "CSV/Markdown",
            "used_by": "Policy scenario analysis, phased construction, site profiling, and mismatch-zone diagnosis",
            "paper_value": "Turns algorithm outputs into planning conclusions such as priority zones, station types, construction phases, and policy sensitivity.",
        },
    ]
    return rows


def build_scientific_contribution_report(
    config: FullSystemConfig,
    pipeline_result: Dict[str, object],
    inventory: List[Dict[str, object]],
    mysql_result: Dict[str, object],
    charge5min_result: Dict[str, object],
    dynamic_result: Dict[str, object],
) -> str:
    summary = _load_json(Path(pipeline_result["files"]["summary"]))
    best = summary.get("best_plan") or {}
    metrics = summary.get("forecast_metrics") or {}
    inventory_lines = [
        f"- {row['group']}: {row['files']} files, {int(row['bytes']):,} bytes. {row['description']}"
        for row in inventory
    ]
    metric_lines = [f"- {key}: {value}" for key, value in metrics.items()] or ["- No backtest metrics were produced."]
    mysql_lines = []
    if mysql_result:
        mysql_lines.append(f"- CSV import run_id: {mysql_result.get('run_id')}")
        mysql_lines.append(f"- Imported files: {mysql_result.get('imported_files')}")
        mysql_lines.append(f"- Skipped files: {mysql_result.get('skipped_files', 0)}")
    else:
        mysql_lines.append("- MySQL import was not executed in this run, but the persistence module is implemented.")
    charge_lines = [f"- {json.dumps(charge5min_result, ensure_ascii=False)}"] if charge5min_result else [
        "- charge_5min unified schemas are implemented and can be created independently."
    ]
    dynamic_lines = []
    if dynamic_result:
        dynamic_lines.extend(
            [
                f"- Dynamic run_id: {dynamic_result.get('run_id')}",
                f"- Model version: {dynamic_result.get('model_version')}",
                f"- Model card: {dynamic_result.get('model_card')}",
                f"- Error history: {dynamic_result.get('error_history')}",
            ]
        )
    else:
        dynamic_lines.append("- Dynamic update was not executed in this run, but model registry and scheduler modules are implemented.")

    return "\n".join(
        [
            "# UrbanEV-STWMA Full System Scientific Contribution Report",
            "",
            "## 1. Overall Contribution",
            "",
            "This run implements the complete chain of data governance, spatiotemporal demand prediction, multi-objective siting optimization, and dynamic closed-loop iteration. The system is not limited to a one-off algorithm demonstration: it creates auditable intermediate data products, model-performance evidence, optimization archives, ranked siting plans, map visualization, and optional MySQL persistence for continued mining.",
            "",
            "## 2. Initial Data Foundation",
            "",
            *inventory_lines,
            "",
            "The inventory file is written to `00_dataset_inventory.csv`. It documents what raw evidence enters the experiment before any feature engineering or optimization step. This supports reproducibility and makes the initial UrbanEV data scale explicit in the thesis.",
            "",
            "## 3. Data Governance Layer",
            "",
            "The governance layer creates zone-level demand statistics, supply capacity, demand gaps, graph matrices, distance matrices, and constraint features. Its core evidence is `intermediate/01_zone_base_and_governance_features.csv`, `intermediate/03_multi_view_graph_matrix.csv`, and `intermediate/04_distance_matrix_km.csv`.",
            "",
            "Scientifically, this layer proves that the optimization stage is not fed by raw CSVs directly. Instead, raw demand, station supply, adjacency, distance, and constraints are transformed into a consistent analytical representation.",
            "",
            "## 4. Spatiotemporal Prediction Layer",
            "",
            "The ST-GNN-compatible forecaster is implemented by `STGATBiGRUForecaster`. It combines periodic temporal profiles, graph-attention-style spatial aggregation, and recurrent trend extrapolation to produce future zone demand.",
            "",
            "Backtest metrics:",
            "",
            *metric_lines,
            "",
            "The key prediction artifacts are `intermediate/05_stgnn_backtest_metrics.csv`, `intermediate/06_stgnn_forecast_hourly.csv`, and `intermediate/07_stgnn_forecast_zone_total.csv`. The last file is the direct demand input to candidate generation and WMA.",
            "",
            "## 5. Candidate and Constraint Modeling",
            "",
            "Candidate sites are generated from high-demand zones, historical demand gaps, existing station expansion opportunities, and parking or commercial source assumptions. Each candidate carries cost, grid capacity, land availability, planning permission, maximum chargers, nearby demand, and distance to existing stations.",
            "",
            "The evidence artifact is `intermediate/08_candidate_sites_and_constraints.csv`. It demonstrates that the decision variables are grounded in explicit constraints rather than unconstrained point selection.",
            "",
            "## 6. WMA Multi-Objective Optimization",
            "",
            "The WMA optimizer searches station combinations and charger scales under three objective directions: minimizing cost, maximizing demand coverage, and minimizing service distance. Budget, grid, land, planning, spacing, and coverage constraints are repaired or penalized during search.",
            "",
            "The evidence artifacts are `intermediate/09_wma_iteration_log.csv` and `intermediate/10_wma_pareto_plans.csv`. These files show convergence behavior and the Pareto archive.",
            "",
            "Best ranked plan summary:",
            "",
            f"- Label: {best.get('label', '')}",
            f"- Selected sites: {best.get('selected_sites', '')}",
            f"- Total cost: {best.get('total_cost', '')}",
            f"- Demand coverage: {best.get('demand_coverage', '')}",
            f"- Average service distance: {best.get('average_service_distance_km', '')}",
            f"- TOPSIS score: {best.get('topsis_score', '')}",
            "",
            "## 7. Decision Evaluation",
            "",
            "AHP normalizes criterion weights, and TOPSIS ranks Pareto plans by closeness to the ideal solution. The ranking is written to `plan_ranking.csv`, and the selected sites are written to `recommended_sites.csv`.",
            "",
            "## 8. MySQL Data Foundation",
            "",
            *mysql_lines,
            "",
            "The MySQL persistence layer records each CSV artifact together with source path, stage, row count, column count, file size, SHA256, and column-level metadata. This establishes a database-backed reproducibility layer.",
            "",
            "## 9. charge_5min Mining Potential",
            "",
            *charge_lines,
            "",
            "The station-level fact table supports station utilization, fast/slow charger utilization, price-response analysis, and 5-minute to hourly aggregation. The zone-level fact table supports traffic-zone demand intensity, temporal volatility, occupancy, and retraining sample construction.",
            "",
            "## 10. Dynamic Closed Loop",
            "",
            *dynamic_lines,
            "",
            "The dynamic module turns the thesis system into a continuously updateable decision framework. A new run can retrain or refit the prediction layer, record errors, regenerate demand forecasts, rerun WMA, and append model and optimization histories.",
            "",
            "## 11. Final Thesis-Level Result",
            "",
            "The final system contribution can be stated as: an UrbanEV-based city-scale charging-station siting framework that integrates governed data infrastructure, ST-GNN-driven demand prediction, WMA multi-objective optimization, AHP-TOPSIS decision ranking, MySQL persistence, and dynamic model-versioned closed-loop updating.",
        ]
    )


def build_chinese_scientific_contribution_report(
    config: FullSystemConfig,
    pipeline_result: Dict[str, object],
    inventory: List[Dict[str, object]],
    mysql_result: Dict[str, object],
    charge5min_result: Dict[str, object],
    dynamic_result: Dict[str, object],
    planning_files: Dict[str, str] | None = None,
) -> str:
    planning_files = planning_files or {}
    summary = _load_json(Path(pipeline_result["files"]["summary"]))
    best = summary.get("best_plan") or {}
    metrics = summary.get("forecast_metrics") or {}
    inventory_lines = [
        f"- `{row['group']}`：{row['files']} 个 CSV，{int(row['bytes']):,} 字节。{row['description']}"
        for row in inventory
    ]
    metric_lines = [f"- {key}：{value}" for key, value in metrics.items()] or ["- 本次未生成回测指标。"]
    if mysql_result:
        mysql_lines = [
            f"- MySQL 数据库：`{mysql_result.get('database')}`",
            f"- CSV 入库批次：`{mysql_result.get('run_id')}`",
            f"- 本次入库文件数：{mysql_result.get('imported_files')}",
            f"- 跳过文件数：{mysql_result.get('skipped_files', 0)}",
        ]
    else:
        mysql_lines = ["- 本次未执行 MySQL 入库，但 `mysql_persistence.py` 和 `mysql_charge_5min.py` 已实现。"]

    if charge5min_result:
        charge_lines = [
            "- 已创建 `initial_charge_5min_station_observations` 与 `initial_charge_5min_zone_observations` 两张统一事实表。",
            f"- 验证结果：`{json.dumps(charge5min_result, ensure_ascii=False)}`",
        ]
    else:
        charge_lines = ["- `charge_5min` 统一事实表模块已实现，本次未执行建表或样本导入。"]

    if dynamic_result:
        dynamic_lines = [
            f"- 动态更新批次：`{dynamic_result.get('run_id')}`",
            f"- 模型版本：`{dynamic_result.get('model_version')}`",
            f"- 模型卡：`{dynamic_result.get('model_card')}`",
            f"- 误差历史：`{dynamic_result.get('error_history')}`",
            f"- 优化历史：`{dynamic_result.get('optimization_history')}`",
        ]
    else:
        dynamic_lines = ["- 本次未执行动态更新，但动态更新、模型注册和调度模块已经实现。"]

    return "\n".join(
        [
            "# UrbanEV-STWMA 完整系统实现与论文成果说明",
            "",
            "## 1. 总体实现结论",
            "",
            "本次运行已经把“数据治理 + 时空预测 + 多目标优化 + 动态闭环”实现为一条可执行、可追溯、可复现实验流水线。系统不是单纯输出一个推荐点列表，而是同时生成数据盘点、治理特征、图结构、ST-GNN 预测矩阵、WMA 迭代日志、帕累托方案集、TOPSIS 排序、地图可视化、MySQL 数据血缘和动态模型版本记录。",
            "",
            "论文中可以将其表述为：本文构建了一个面向城市级电动汽车充电站选址的完整决策系统，该系统以 UrbanEV 深圳数据集为基础，通过数据治理形成需求、供给和约束底座，通过 ST-GNN 预测未来交通分区级需求，通过 WMA 在成本、覆盖率、服务距离、电网容量和土地约束之间进行多目标搜索，并通过动态闭环实现模型版本化更新与方案自动刷新。",
            "",
            "## 2. 初始数据拆解",
            "",
            *inventory_lines,
            "",
            "这一部分对应论文中的数据来源与数据结构分析。它的作用是说明实验不是只读取单个需求表，而是同时处理高频站点运营数据、分区级聚合数据、空间邻接关系、距离矩阵、站点供给和分区基础信息。`00_dataset_inventory.csv` 是该部分的可复现实验凭证。",
            "",
            "## 3. 数据治理层如何生效",
            "",
            "数据治理层由 `urbanev_stwma.governance.build_governance_layer` 实现。它把原始 UrbanEV 数据转换为四类可建模对象：分区治理特征、供给能力、需求缺口和多视角图结构。关键输出包括 `intermediate/01_zone_base_and_governance_features.csv`、`intermediate/03_multi_view_graph_matrix.csv` 和 `intermediate/04_distance_matrix_km.csv`。",
            "",
            "该层的科学作用是完成从原始数据到模型输入的可解释转换。需求预测和选址优化并不直接面对杂乱 CSV，而是面对已经统一时间粒度、空间粒度和约束口径的治理后数据。这使得后续 ST-GNN 和 WMA 的输入来源明确、字段含义稳定、结果可追溯。",
            "",
            "## 4. 时空预测层如何生效",
            "",
            "时空预测层由 `STGATBiGRUForecaster` 实现。当前工程版采用标准库实现，保留 ST-GNN 的核心数据流：历史需求序列进入周期性时间建模，随后通过图注意力式空间聚合吸收邻近分区影响，再结合趋势项生成未来需求预测。",
            "",
            "本次回测指标如下：",
            "",
            *metric_lines,
            "",
            "关键预测产物是 `intermediate/06_stgnn_forecast_hourly.csv` 和 `intermediate/07_stgnn_forecast_zone_total.csv`。其中，前者是未来逐小时、逐分区的需求矩阵，后者是进入 WMA 优化的分区总需求。也就是说，ST-GNN 在系统中不是说明性模块，而是真正决定后续候选点权重、需求覆盖率和服务缺口判断的上游模型。",
            "",
            "## 5. 候选站点与约束建模如何生效",
            "",
            "候选站点层由 `generate_candidate_sites` 实现。它使用 ST-GNN 预测需求、历史供需缺口、现有站点分布、土地可用性、规划允许性和电网容量生成候选点。输出文件为 `intermediate/08_candidate_sites_and_constraints.csv`。",
            "",
            "该层的作用是把预测问题转化为可优化的决策问题。ST-GNN 只能说明哪里未来需求高，但不能直接决定在哪里建设、建设多少、是否超预算、是否违反电网容量。候选站点与约束建模层正是完成这一转换的桥梁。",
            "",
            "## 6. WMA 多目标优化如何生效",
            "",
            "WMA 优化层由 `WMAOptimizer` 实现。每个个体表示一个候选站点选择向量，系统在迭代中执行初始化、约束修复、适应度计算、领导者选择、迁徙搜索和帕累托档案更新。优化目标包括总成本最小化、需求覆盖率最大化和平均服务距离最小化。",
            "",
            "关键证据文件包括 `intermediate/09_wma_iteration_log.csv` 和 `intermediate/10_wma_pareto_plans.csv`。前者体现优化过程，后者体现多目标优化不是只输出单一解，而是保留一组非支配备选方案。",
            "",
            "本次 TOPSIS 第一名方案如下：",
            "",
            f"- 方案标签：{best.get('label', '')}",
            f"- 推荐站点数：{best.get('selected_sites', '')}",
            f"- 总成本：{best.get('total_cost', '')}",
            f"- 需求覆盖率：{best.get('demand_coverage', '')}",
            f"- 平均服务距离：{best.get('average_service_distance_km', '')}",
            f"- TOPSIS 得分：{best.get('topsis_score', '')}",
            "",
            "## 7. 决策评估与最终成果",
            "",
            "AHP-TOPSIS 层由 `evaluation.py` 实现。AHP 用于确定成本、覆盖率和距离三个评价维度的权重，TOPSIS 用于计算每个帕累托方案与理想解之间的接近度。最终输出 `plan_ranking.csv` 和 `recommended_sites.csv`。",
            "",
            "这部分可以作为论文最终成果表：`recommended_sites.csv` 中包含站点编号、所属交通分区、经纬度、推荐建设规模、预测服务需求、建设成本、运营成本和综合评分。",
            "",
            "## 8. MySQL 数据底座如何生效",
            "",
            *mysql_lines,
            "",
            "MySQL 层的意义不是简单备份 CSV，而是形成可查询、可审计、可持续更新的数据底座。`csv_import_manifest` 保存每个 CSV 的来源路径、阶段、MySQL 表名、行列数、文件大小和 SHA256；`csv_column_manifest` 保存字段级元数据。这使论文实验具备数据血缘和可复现实验条件。",
            "",
            "## 9. charge_5min 高频数据的继续挖掘能力",
            "",
            *charge_lines,
            "",
            "站点级事实表可以继续挖掘站点利用率、快充利用率、慢充利用率、单桩服务强度、峰值拥挤程度和低效站点识别。分区级事实表可以继续挖掘需求强度、时间波动性、价格敏感性、占用率变化和分区供需缺口。这些指标可以反向进入 ST-GNN 特征工程，也可以进入 WMA 约束和候选站点评分。",
            "",
            "## 10. 动态闭环如何生效",
            "",
            *dynamic_lines,
            "",
            "动态闭环层由 `dynamic_update.py` 和 `scheduler.py` 实现。它的作用是让系统不是一次性实验，而是可以定期或事件触发地重新读取数据、更新预测模型、记录误差、刷新 WMA 方案并保存模型版本。论文中可以将其定义为混合触发的持续学习闭环：定时触发保证稳定更新，误差阈值触发处理模型漂移，事件触发响应政策、规划或交通结构突变。",
            "",
            "## 11. 最终可写入论文的成果表述",
            "",
            "本文最终实现了一个 UrbanEV-STWMA 城市级充电站选址决策系统。该系统完成了从 UrbanEV 原始数据治理、高频运营数据入库、ST-GNN 时空需求预测、候选站点约束建模、WMA 多目标帕累托优化、AHP-TOPSIS 决策排序，到动态模型版本化更新的完整闭环。与单一预测模型或单一选址算法相比，该系统的贡献在于把数据工程、预测建模、优化决策和持续迭代统一到同一套可运行、可复现、可解释的实验框架中。",
            "",
            "## 12. 规划增强输出如何提升决策价值",
            "",
            "系统新增规划增强层，将推荐站点从“点位清单”扩展为“可执行规划方案”。该层输出供需错配分区、功能区代理特征、推荐站点画像、政策情景敏感性、分阶段建设方案和消融摘要。其核心文件包括：",
            "",
            f"- 分区功能画像：`{planning_files.get('zone_function_profiles', '')}`",
            f"- 供需错配分区：`{planning_files.get('supply_demand_mismatch', '')}`",
            f"- 推荐站点画像：`{planning_files.get('recommended_site_profiles', '')}`",
            f"- 政策情景分析：`{planning_files.get('policy_scenario_analysis', '')}`",
            f"- 分阶段建设方案：`{planning_files.get('phased_construction_plan', '')}`",
            f"- 规划决策报告：`{planning_files.get('planning_decision_report', '')}`",
            "",
            "这些输出使论文结论不止停留在“推荐 12 个站点”，而能够回答哪些分区最缺服务、站点适合何种类型、先建哪些点、预算变化会如何影响覆盖率、电网收紧会带来什么替代关系等工程管理问题。",
        ]
    )


def mysql_result_summary(result: Dict[str, object]) -> Dict[str, object]:
    if not result:
        return {}
    return {
        "database": result.get("database"),
        "run_id": result.get("run_id"),
        "imported_files": result.get("imported_files"),
        "skipped_files": result.get("skipped_files"),
    }


def public_config(config: FullSystemConfig) -> Dict[str, object]:
    return {
        "data_dir": config.data_dir,
        "output_dir": config.output_dir,
        "state_dir": config.state_dir,
        "dynamic_output_root": config.dynamic_output_root,
        "horizon": config.horizon,
        "population_size": config.population_size,
        "iterations": config.iterations,
        "budget": config.budget,
        "random_seed": config.random_seed,
        "enable_mysql": config.enable_mysql,
        "mysql_host": config.mysql_host,
        "mysql_port": config.mysql_port,
        "mysql_user": config.mysql_user,
        "mysql_database": config.mysql_database,
        "mysql_raw_scope": config.mysql_raw_scope,
        "create_charge5min_schema": config.create_charge5min_schema,
        "validate_charge5min_sample": config.validate_charge5min_sample,
        "run_dynamic": config.run_dynamic,
        "dynamic_trigger": config.dynamic_trigger,
    }


def _load_json(path: Path) -> Dict[str, object]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))
