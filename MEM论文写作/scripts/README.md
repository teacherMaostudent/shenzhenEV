# 脚本目录与运行入口

Windows 用户可双击根目录的 [一键运行脚本.cmd](../一键运行脚本.cmd)，查看 [按功能分类的一键入口](../commands/windows/README.md)。需要路径的入口会逐项提示填写。以下终端命令从 `MEM论文写作` 根目录执行，Python 示例使用 `.venv-spatial-validation`。运行实验时请使用新的输出目录。PyCharm 环境和训练参数见 [模型训练与调参说明](../模型训练与调参说明.md)。

| 目录 | 用途 | 主要入口或模块 |
| --- | --- | --- |
| [data/](data/) | 核查 UrbanEV 数据、定位异常坐标、计算单桩日吞吐量 | `validate_urbanev_data.py`、`audit-urbanev-distances.py`、`derive_pile_throughput.py` |
| [forecasting/](forecasting/) | 需求预测、模型训练与回测、WMA 融合权重校准、预测结果复核 | `train_direct_fusion.py`、`validate_forecasting.py`、`calibrate_phase_wma.py`、`issue_phase_wma_forecast.py` |
| [siting/](siting/) | 空间基准、WMA 选址、容量分配、TOPSIS 排序、空间指标复算 | `validate_spatial_baselines.py`、`rerun_phase_wma_siting.py`、`replay_observed_wma_siting.py`、`planning_core.py` |
| [pipeline/](pipeline/) | 串联预测、选址和方案评价，比较及复核完整实验 | `run_reconstructed_pipeline.py`、`run_defect_fixes.py`、`verify_reconstructed_pipeline.py` |
| [figures/](figures/) | 生成论文图表、POI 图及流程图预览 | `render-thesis-figures.py`、`render-thesis-poi.py`、`render_full_main_case_figures.py`、`preview-diagrams.mjs` |
| [references/](references/) | Zotero 同步、BibTeX 修复与核验、文献知识库管理 | `sync-kb.ps1`、`kb.mjs`、`refresh-references.mjs` |
| [thesis/](thesis/) | 导出正式 LaTeX 快照，统一编译正式论文 | `build-thesis.ps1`、`export-latex.mjs`、`build-pdf.ps1` |
| [thesis/revisions/](thesis/revisions/) | 指定版本的正文修订与稿件组装 | 部分旧稿一次性脚本已归档；不可用于更新现行论文 |
| [defense/](defense/) | 答辩 PPT、演讲稿 Word 导出、演示文稿核查 | `template/` 保存模板衍生版工具，`main-case/` 保存主案例答辩工具 |
| [validation/](validation/) | 正式稿推荐站点和桩数核验、附录复现及空间实验依赖清单 | `validate_thesis_numbers.py`、`test-revision-appendix.ps1`、`requirements-spatial-validation-lock.txt` |

## 数据、选址与图件

```powershell
$Python = '.\.venv-spatial-validation\Scripts\python.exe'
$Data = '<UrbanEV 的 20220901-20230228_zone-cleaned-aggregated 目录>'
& $Python -I scripts/data/audit-urbanev-distances.py --data $Data --output experiments/distance-audit-next.json
& $Python -I scripts/siting/validate_spatial_baselines.py --data-dir $Data --output experiments/spatial-validation-next
& $Python -I scripts/figures/render-thesis-figures.py --check
& $Python -I scripts/figures/render-thesis-poi.py --check
```

空间基准中的坐标清洗和分区编号对齐位于 [validate_spatial_baselines.py](siting/validate_spatial_baselines.py)。独立复算使用 [verify-spatial-results.py](siting/verify-spatial-results.py)。图件命令加 `--check` 时只核对现有图源，去掉后会更新对应图源。深圳案例的预测与选址命令见[正式版附录](../latex/shenzhen-audit-revision/chapters/appendix.tex)和[实验复现说明](../experiments/main-case-phase-wma-20261202/README.md)。

## 论文、文献与答辩

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\thesis\build-thesis.ps1 -JobName Review-01 -OutputPdf tmp/Review-01.pdf
node scripts/references/kb.mjs query '充电站' --limit 5
```

正式版从 `latex/shenzhen-audit-revision/main.tex` 构建，成品写入 `output/`，也可以双击根目录的[一键编译论文.cmd](../一键编译论文.cmd)。知识库同步和正式主稿导出互相独立，见[项目说明](../README.md)。当前答辩成品位于 [defense/](../defense/)，部分脚本读取 `tmp/ppt-template/` 和 `tmp/ppt-shenzhen-main-case/` 中的素材。PowerShell 答辩工具依赖本机 Office，部分版本还依赖对应版本的论文 PDF 和渲染工具。

## 实验记录与历史快照

- `experiments/` 保存复现说明和结果，`logs/` 保存运行记录，`archive/previous-files/` 保存历史成品。旧记录中的命令和哈希反映当时的文件布局。
- `experiments/full-validation-20261117/document-workflow/`、`logs/` 中的版本备份以及 `tmp/*-manuscript/` 保留各自的快照脚本和相对路径。
- 上级目录是独立的 UrbanEV 原型工程。部分实验读取 `../src` 和 `../outputs_full_system`，具体参数以对应实验的复现说明为准。
