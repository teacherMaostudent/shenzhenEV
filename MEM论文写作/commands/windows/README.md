# Windows 一键运行脚本

双击论文根目录的 **`一键运行脚本.cmd`** 打开本目录，再按类别双击相应的 `.cmd`。执行目标仍是项目中 `scripts/` 下的原脚本，无需切换工作目录。

| 类别 | 常用入口 |
| --- | --- |
| [data](data/) 数据核查与处理 | `validate_urbanev_data.cmd`、`audit-urbanev-distances.cmd`、`derive_pile_throughput.cmd` |
| [forecasting](forecasting/) 预测与模型训练 | `train_direct_fusion.cmd`、`calibrate_phase_wma.cmd`、`issue_phase_wma_forecast.cmd` |
| [siting](siting/) 选址与排序 | `rerun_phase_wma_siting.cmd`、`validate_spatial_baselines.cmd`、`test_planning_core.cmd` |
| [pipeline](pipeline/) 实验串联与复现 | `run_reconstructed_pipeline.cmd`、`verify_reconstructed_pipeline.cmd` |
| [figures](figures/) 论文图源与预览 | `render-thesis-figures.cmd`、`render-thesis-poi.cmd` 默认只检查，不改图源 |
| [references](references/) 文献与知识库 | `kb.cmd`、`sync-kb.cmd`，同步前确认是否要更新本机 Zotero |
| [thesis](thesis/) 编译与修订 | `build-thesis.cmd` 默认用新名称构建正式版 PDF；`revisions/` 是一次性修订工具，执行前备份 |
| [defense](defense/) 答辩材料 | `template/` 与 `main-case/` 分版；部分入口需要 Office 或解压素材 |
| [validation](validation/) 论文核验 | `test-revision-appendix.cmd`、`validate_thesis_numbers.cmd` |

## 第一次运行：训练图-GRU

1. 双击 [train_direct_fusion.cmd](forecasting/train_direct_fusion.cmd)。
2. `--data` 填写 UrbanEV 的 `20220901-20230228_zone-cleaned-aggregated` 目录，即包含 `charge_1hour/volume.csv`、`adj.csv`、`distance.csv` 的目录。
3. `--out` 直接按回车即可使用 `tmp/one-click-runs/` 下的新目录。额外参数填 `--smoke` 先跑少量数据确认环境，留空则完整训练。计算线程可另填 `--threads 6`。
4. 确认显示的输出位置无误后，输入 `RUN` 开始。训练、校准与参数说明见 [模型训练与调参说明](../../模型训练与调参说明.md)。

常见路径：`--volume` 指向分区的 `charge_1hour/volume.csv` 文件，`--raw` 指向包含 `charge_5min/` 的 `20220901-20230228_station-raw` 目录，`--source` 指向上一级原型的 `../src`，`--archive` 通常指向 `../outputs_full_system`。复核类 `--results`、`--original-run` 等参数指向已有结果目录；不要把它们当成新输出。具体输入口径见 [脚本索引](../../scripts/README.md) 和各实验的 `README.md`。

## 从终端运行

以下 PowerShell 示例从论文根目录执行；双击模式不需要写这些命令。

```powershell
# 只看目标和参数，不执行原脚本
.\commands\windows\forecasting\train_direct_fusion.cmd --launcher-plan
# 无人值守的只读自检
.\commands\windows\siting\validate_spatial_baselines.cmd --launcher-no-pause --self-test-only
# 批量运行：路径有空格时要加引号；--launcher-yes 明确确认写入新目录
.\commands\windows\forecasting\train_direct_fusion.cmd --launcher-no-pause --launcher-yes --data 'D:\UrbanEV\20220901-20230228_zone-cleaned-aggregated' --out 'tmp\run next' --smoke
```

- `--launcher-help` 只显示入口说明，`--launcher-plan` 只显示执行计划，`--launcher-no-pause` 禁止提示和停留，`--launcher-yes` 确认执行可能写入的任务。其余选项传给原脚本。双击时可用双引号括住额外参数中的含空格路径；逐项填写路径时不必加引号。
- 有明确输出字段的入口默认用新位置，并拒绝使用已存在的输出路径。旧实验、答辩和一次性修订工具可能仍在原脚本内固定输入或输出；启动前会要求确认，但 `.cmd` 不会改写这些原脚本的路径，也不会自动备份。缺少原素材时，要先准备素材或修改原脚本的路径。
- 公共模块（如 `planning_core.py`、`slide_layout.py` 和 `__init__.py`）的入口显示用途，不把它们当成独立任务。不同语言的文件同名时，入口保留扩展名（如 `repair-zotero-pdf-parents.ps1.cmd` 和 `repair-zotero-pdf-parents.mjs.cmd`）。
- Python 入口使用 `.venv-spatial-validation` 中的解释器；PowerShell/Node 入口启动系统中的对应程序。原任务的外部依赖（Zotero、Office、TeX 等）仍须由本机提供。`archive/`、`tmp/` 和 `experiments/` 中的历史副本不重复生成入口。

## 新增脚本后刷新入口

在项目根目录执行：

```powershell
.\.venv-spatial-validation\Scripts\python.exe -I .\commands\windows\_generate.py
.\.venv-spatial-validation\Scripts\python.exe -I .\commands\windows\_generate.py --check
```

新增需交互输入的脚本，先在 `profiles.json` 配置参数字段和默认行为。不要手改生成的 `.cmd`；若移除源码，`--check` 会报告对应的旧入口供人工确认。
