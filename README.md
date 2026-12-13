# ShenzhenEV：充电需求预测与站点布局

本仓库包含深圳 UrbanEV 案例的研究原型、论文实验脚本和本地实验工作台的源码。沿用项目原有的两级目录，使脚本与原型之间的相对路径仍然有效。

| 层 | 路径 | 用途 |
| --- | --- | --- |
| 研究核心 | `src/urbanev_stwma/` | 数据加载、轻量预测原型、候选生成、选址优化、TOPSIS、持久化 |
| 原型入口与测试 | `run_*.py`、`tests/` | 命令行、合成案例和回归测试 |
| 论文实验 | `MEM论文写作/scripts/` | 数据校验、PyTorch 图-GRU、同小时 WMA、选址、复算、图件与 LaTeX 工具 |
| 工作台后端 | `MEM论文写作/workbench/src/` | Spring Boot API、MySQL 表结构和任务管理 |
| 工作台前端与适配层 | `MEM论文写作/workbench/ui/`、`MEM论文写作/workbench/python/` | Vue 源码、训练与清洗适配器 |

## 开始使用

- **原型**：在仓库根目录用 Python 3.10+ 执行 `python -m pip install -e .`，然后执行 `python -m unittest discover -s tests`。`python run_demo.py --help` 查看演示入口。
- **研究脚本**：在 `MEM论文写作/` 查看 `scripts/README.md`。主模型训练可用 `python scripts/forecasting/train_direct_fusion.py --help` 查看参数，需要 PyTorch、NumPy、pandas；规划回放另用 SciPy。旧版规则型轻量预测器不使用 PyTorch。保留的少数历史脚本默认从仓库根目录的 `data/UrbanEVDataset` 找数据，建议从仓库根目录调用这些脚本。
- **工作台**：需要 JDK 17、Maven、Node/npm、MySQL 8 和 Python。在 `MEM论文写作/workbench/` 依次运行 `npm ci`、`npm run build` 和 `mvn package`。默认数据库为 `mem_workbench`，密码由启动脚本提示或经 `WORKBENCH_DB_PASSWORD` 注入。Windows 启动入口为 `start.ps1`；训练和清洗前请在 `MEM论文写作/project-paths.json` 配置 Python 解释器及所需本地路径。Spark 清洗另需 PySpark。

## 不入库的材料

UrbanEV 原始数据、POI 缓存、冻结实验输出和模型权重、数据库及密码、私人文献库、正式论文书稿和答辩成品均未随源码分发。历史回放需要另行取得对应归档并接回 `project-paths.json`；LaTeX 编译工具需要另行提供稿件目录、模板素材和 XeLaTeX/Biber。仅克隆本仓库不能复现已冻结的历史论文产物。
