# ShenzhenEV 模型训练

本仓库只发布 UrbanEV 深圳案例的需求预测训练代码，以及训练所需的数据读取、调参、校准和评估工具。

| 路径 | 内容 |
| --- | --- |
| `MEM论文写作/scripts/forecasting/` | PyTorch 图-GRU 训练、同小时 WMA 校准、预测发布、误差复核和历史训练对照 |
| `src/urbanev_stwma/` | 历史基线所需的数据读取、空间特征和轻量预测器 |
| `requirements.txt` | Python 依赖 |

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

本仓库不分发 UrbanEV 数据、模型权重和运行结果，也不包含选址优化、Web 工作台、数据库、论文或答辩工程。
