# ShenzhenEV：模型训练、POI 与实验工作台

本仓库发布 UrbanEV 深圳案例的需求预测训练、高德 POI 采集，以及实验工作台前后端源码。

| 路径 | 内容 |
| --- | --- |
| `MEM论文写作/scripts/forecasting/` | PyTorch 图-GRU 训练、同小时 WMA 校准、预测发布、误差复核和历史训练对照 |
| `src/urbanev_stwma/` | 历史基线所需的数据读取、空间特征和轻量预测器 |
| `run_amap_poi.py`、`src/urbanev_stwma/amap_poi.py` | 高德周边 POI 采集与特征汇总 |
| `MEM论文写作/workbench/` | Vue 前端、Spring Boot 后端、Python 任务适配器和 MySQL 表结构 |
| `requirements.txt` | 模型训练的 Python 依赖 |

## 运行主实验

使用 Python 3.10+。以下为 PowerShell 示例，从仓库根目录运行。`$Data` 指向 UrbanEV 发布的分区数据目录；其中应含 `charge_1hour/volume.csv`、`adj.csv`、`distance.csv`。主脚本针对发布数据的 4344 小时、275 分区设计。

```powershell
python -m pip install -r requirements.txt
$Data = 'data/UrbanEVDataset/20220901-20230228_zone-cleaned-aggregated'
$Scripts = 'MEM论文写作/scripts/forecasting'
python "$Scripts/train_direct_fusion.py" --data "$Data" --out runs/graph-gru --threads 4
python "$Scripts/calibrate_phase_wma.py" --volume "$Data/charge_1hour/volume.csv" --neural-run runs/graph-gru --out runs/phase-wma
python "$Scripts/report_direct_fusion.py" runs/graph-gru
```

训练和校准请使用尚不存在的输出目录。`--smoke` 仅用于检查训练流程，不能用该输出校准 WMA。历史训练和基线入口从仓库根目录运行，默认读取 `data/UrbanEVDataset`。

`run_training.py` 保留了从 JSON 运行训练和自动调参的入口，不依赖 Web 工作台。例如 `python "$Scripts/run_training.py" graph-gru "$Data" runs/configured-training`。运行前在该任务目录放置 `parameters.json`，最小示例：`{"values":{"hidden":16,"batch":8,"epochs":16,"stride":12,"threads":4,"smoke":0}}`。输出写入任务目录的 `artifacts/`；启用自动调参时还需提供 `autoTune`、`autoTrials`、`autoPeakTolerance` 和 `seedCount`。

## 高德 POI 与工作台

- **POI**：运行 `python run_amap_poi.py --help` 查看参数。在线采集需要候选点 CSV 和调用者自己的高德 Web 服务密钥；请勿把密钥或 API 响应缓存加入版本库。可通过 `--from-cache` 使用已有的 POI 特征 CSV，不调用 API。
- **工作台**：需要 JDK 17、Maven、Node/npm、MySQL 8 和 Python。在 `MEM论文写作/workbench/` 中依次运行 `npm ci`、`npm run build`、`mvn package`，然后按本机环境配置并运行 `start.ps1`。Python 路径由 `MEM论文写作/project-paths.json` 配置；数据库默认使用 `mem_workbench`，密码从启动提示或环境变量 `WORKBENCH_DB_PASSWORD` 注入。Python 导入器另需 PyMySQL，Spark 清洗另需 PySpark。
- **功能边界**：前后端源码保留原有界面。选址、容量分析及论文生成等任务仍依赖未随仓库同步的脚本、档案或稿件，不能仅由此仓库完成。

本仓库不分发原始数据、模型权重、运行结果、POI 缓存、数据库转储、凭据、正式论文或答辩工程。
