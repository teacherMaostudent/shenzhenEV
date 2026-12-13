from pathlib import Path
import re

root = Path(__file__).resolve().parents[3] / 'latex/shenzhen-audit-revision'

def edit(file, *pairs):
    path = root / file
    text = path.read_text(encoding='utf8')
    for old, new in pairs:
        if old not in text:
            raise ValueError((file, old))
        text = text.replace(old, new)
    path.write_text(text, encoding='utf8')

def line(file, prefix, new):
    path = root / file
    text = path.read_text(encoding='utf8')
    text, count = re.subn('^' + re.escape(prefix) + r'[^\n]*', lambda _: new, text, count=1, flags=re.M)
    assert count, (file, prefix)
    path.write_text(text, encoding='utf8')

intro = 'chapters/introduction.tex'
line(intro, '本文以 UrbanEV 深圳数据为基础', '本文以 UrbanEV 深圳数据为基础，研究如何利用动态需求信息规划公共充电站布局。新版分别用邻接和距离衰减图聚合历史需求，以冻结图-GRU 预测，再与 14 天同小时 WMA 融合。预测结果汇总为周需求，驱动站点搜索、容量配置和三指标 TOPSIS 比选。本文沿用 ST-GNN+WMA 作为研究框架名称，第四章也介绍归档轻量预测器。')
edit(intro, ('主案例评价轻量实现，补充实验检验同小时 WMA 对训练后图-GRU 的影响。','新版主案例采用图-GRU 与同小时 WMA 的融合预测，归档轻量实现提供历史参照。'), ('轻量预测与 WMA 修正为规划提供未来需求','图-GRU 与同小时 WMA 融合为规划提供未来需求'), ('在轻量计算框架中结合空间关系、周期特征和近期趋势，并以 WMA 修正需求','以图-GRU 表示空间和时间关系，并以同小时 WMA 表示近期日内规律'), ('数据条件和轻量实现方式','数据条件和简化规划假设'))

case = 'chapters/urbanev-stwma-system.tex'
line(case,'为便于追溯输入版本','新版脚本读取小时需求、空间矩阵、模型检查点和候选点档案，并输出 CSV、运行清单和输入哈希。归档系统曾将 39 份 CSV 与两份站点文件中的规范化样本导入 MySQL，便于管理和追溯。站点运营样本按站点编号和 5 分钟时间戳组织，分区需求样本按分区编号和时间戳组织。')
edit(case,
    ('帕累托方案 & 30 组 & 新版案例导出的可行非支配方案','帕累托方案 & 30 组 & 新版排名表的导出上限'),
    ('点的颜色越深，表示需求缺口越大，可据此初步识别需要补充站点的区域。缺口大小仍取决于供给统计方式和需求尺度。','双对数坐标展示全体 275 个分区，三角形标记缺口代理最大的七区。缺口代理用于初步筛查，其计算尺度见图注。'),
    ('轻量 ST-GNN 与 ST-GNN+WMA 的指标相同，因此快速设置下尚未观察到融合收益。','快速设置中的 ST-GNN 与 ST-GNN+WMA 调用同一实现，未独立运行 WMA 分支，且部分配置拟合时读入末段。表格用于流程核对。合成数据 MAPE 为百分数，Peak-MAE 比较各时点的跨区最大值。'),
    ('MAPE=5.8493',r'MAPE=5.8493（比例值，约 584.93\%）'),
    (r'38.88\%',r'38.89\%'),(r'20.49\%',r'20.48\%'),
    ('两组数值不可直接比较。','快速选址按各自合成需求评价，沿用旧周需求与日容量口径，供运行流程核对。'),
    ('充电供给（充电站、汽车服务）','充电供给代理（汽车服务）'), ('交通设施（公交、地铁）','交通代理（村级地名）'),
    ('POI 总计 & 45,304',r'未归类 & 68 & 0.24 & 0.15\% \\'+'\nPOI 总计 & 45,304'),
    ('原始响应缓存为 302 个 JSON 文件','留档缓存对应 283 处有效点'),
    (r'商业服务类约占有效计数的 78\%。',r'商业服务类占全部 45,304 条记录的约 78.0\%，占六类已归类 45,236 条记录的约 78.1\%。搜索范围重叠，记录可能重复。'),
    ('公交和地铁计数反映设施密度，实际驾车可达性仍需结合路网和出入口核查。','归档交通类和充电供给类为编码代理，现场可达性与既有充电供给需依据路网、出入口及站点资料核查。'),
    ('分布呈右偏','矩偏度为 $-0.361$，呈左偏'),
    ('其计算基准为归档覆盖率','预算系数乘以归档方案实际成本 78.761 百万元。需求增长、节假日及配电收紧各行沿用固定系数。其计算基准为归档覆盖率'),
    ('保留预算增加、预算减少、电网收紧和需求增长等多情景方案，用于政策调整后的快速重排','随预算、需求或接入条件变化更新模型输入并重新求解'),
    ('快速设置、独立空间对照与此案例使用不同数据或约束，应分别解释。','快速运行和独立空间对照各按其数据和约束解读。'))

edit('figures/fig-urbanev-08-dataset-scale.tex',('GB','GiB'))
edit('figures/fig-urbanev-13-candidate-cost-demand.tex',('151 组不同坐标','151 组不同成本—需求取值'))
for file, changes in {
    'intro-technical-route': [('清洗聚合','发布数据'),('ST-GNN 兼容预测','冻结图-GRU'),('空间—时间依赖','三个检查点'),('WMA 趋势修正','同小时 WMA'),('短期平滑','14 天、权重 0.60'),('AHP-TOPSIS','三指标 TOPSIS')],
    'literature-process-flow': [('多源数据清洗','发布数据读取'),('多关系时空图','独立图通道'),('邻接、距离、功能','邻接、距离衰减'),('轻量时空预测','图-GRU 预测'),('WMA 趋势修正','同小时 WMA'),('覆盖、成本、绕行、稳健性','成本、模型覆盖率和距离')],
    'stgnn-wma-architecture': [('外生特征','滞后特征'),('需求、时段、POI','历史日、周需求'),('多关系图','双图通道'),('邻接、距离、功能','邻接、距离衰减'),('时间特征提取','GRU 编码'),('周期画像与趋势','历史窗口与滞后'),('轻量预测输出','图-GRU 输出'),('近期窗口加权与平滑','14 天同小时加权'),('线性加权 / 误差反比加权','三个检查点取均值'),('融合参数扩展',r'图-GRU 40\%、WMA 60\%'),('覆盖、成本、绕行与稳健性','成本、模型覆盖率和距离')],
    'urbanev-01-system-architecture': [('清洗、对齐与特征整理','发布文件、编号与尺度'),('邻接、距离与功能关系','邻接与距离衰减'),('ST-GNN 与 WMA 融合','图-GRU 与同小时 WMA'),('AHP-TOPSIS 综合评价','三指标 TOPSIS')],
    'urbanev-02-data-lineage': [('MySQL 存储','文件读取'),('初始、中间与最终数据','需求与空间数据'),('脚本 01—04','分区编号与尺度核对'),('脚本 05—07','冻结图-GRU 与 WMA'),('脚本 08—12','固定候选集与 TOPSIS')],
    'urbanev-17-evidence-chain': [('脚本 00','输入文件及哈希'),('脚本 01—04','分区与候选档案'),('脚本 05—07','逐小时和分区周预测'),('脚本 08—10','候选方案与约束'),('脚本 11—12','三指标 TOPSIS'),('MySQL 与数据产品','CSV 与运行清单'),('版本、误差与触发条件','模型检查点和权重')],
    'literature-taxonomy': [('充电需求多关系图','充电需求邻接及距离图'),('ST-GNN 时空预测 → WMA 趋势修正','图-GRU 与同小时 WMA 融合')],
}.items():
    edit('figures/fig-' + file + '.tex', *changes)

edit('references.bib',('author = {张涛},','author = {张涛},\n\tyear = {2008},'))
with (root / 'references.bib').open('a',encoding='utf8') as stream:
    stream.write('''
@article{liUrbanEV2025,
  author = {Li, Han and Qu, Haohao and Tan, Xiaojun and You, Linlin and Zhu, Rui and Fan, Wenqi},
  title = {{UrbanEV}: An Open Benchmark Dataset for Urban Electric Vehicle Charging Demand Prediction},
  journal = {Scientific Data},
  volume = {12},
  eid = {523},
  year = {2025},
  doi = {10.1038/s41597-025-04874-4}
}
@misc{liUrbanEVDataset2025,
  author = {Li, Han and Qu, Haohao and Tan, Xiaojun and You, Linlin and Zhu, Rui and Fan, Wenqi},
  title = {{UrbanEV}: An Open Benchmark Dataset for Urban Electric Vehicle Charging Demand Prediction},
  howpublished = {Dryad 数据集},
  year = {2025},
  doi = {10.5061/dryad.np5hqc04z}
}
''')

edit('chapters/appendix.tex',
    ('AHP-TOPSIS 综合排序结果','三指标 TOPSIS 排名及各方案贴近度'),
    (r'在代码工程中，运行 \codepath{python run\_full\_system.py} 即可启动流程。',r'归档入口为 \codepath{run_full_system.py}。该程序省略数据目录时会加载合成数据。'),
    ('以下伪代码给出各阶段的调用顺序。',r'''以下 PowerShell 命令从论文项目目录执行，使用含 NumPy、pandas 和 PyTorch 的 Python 环境。将第一行设为本机 UrbanEV 分区数据目录，其中应包含 \codepath{charge_1hour/volume.csv}、\codepath{adj.csv} 和 \codepath{distance.csv}。上一级目录提供求解器源码及固定的候选点档案。

{\footnotesize
\begin{verbatim}
$Data = "<UrbanEV 分区数据目录>"
$Run = "experiments/shenzhen-reproduction"
python -I scripts/forecasting/issue_phase_wma_forecast.py `
  --data $Data --neural-run experiments/direct-fusion-20261202 `
  --phase-run experiments/phase-wma-20261202 --out "$Run/forecast"
python -I scripts/siting/rerun_phase_wma_siting.py `
  --source ../src --data $Data --archive ../outputs_full_system `
  --forecast "$Run/forecast" --out "$Run/planning"
\end{verbatim}}

预测目录中的 \codepath{manifest.json} 记录数据、检查点与权重的 SHA-256。各逐小时 CSV 以 \texttt{time} 为时间列，其余列为分区编号。\codepath{weekly_totals.csv} 以 \texttt{tazid} 对齐分区，列出两路及融合周总量。规划目录的 \codepath{summary.json} 记录候选、预测和求解器哈希。\codepath{recommended_sites.csv} 记录点位与容量，\codepath{plan_ranking.csv} 提供成本、覆盖、距离及 \texttt{topsis} 得分，\codepath{comparison.csv} 提供共同需求下的对照结果。

以下保留归档流程的示意伪代码。'''))
