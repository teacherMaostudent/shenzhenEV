from pathlib import Path
import re

root = Path(__file__).resolve().parents[3] / 'latex/shenzhen-audit-revision'

def edit(file, *pairs):
    path = root / file
    text = path.read_text(encoding='utf-8')
    for old, new in pairs:
        if not old in text:
            print('Missing', file, old)
            continue
        text = text.replace(old, new)
    path.write_text(text, encoding='utf-8')

def paras(file, *pairs):
    path = root / 'chapters' / (file + '.tex')
    text = path.read_text(encoding='utf-8')
    for old, new in pairs:
        text, count = re.subn('^' + re.escape(old) + r'[^\n]*', lambda _: new, text, count=1, flags=re.M)
        assert count, (file, old)
    path.write_text(text, encoding='utf-8')

edit('njuthesis-setup.def', ('2026-11-30','2026-05-20'), ('defend-date = {2026-05-20}','defend-date = {2026-06-06}'), ('secret-level = {保密}','secret-level = {}'))
edit('main.tex', ('冻结的图-GRU 同小时融合使总体 MAE','分别对三个种子计分再取均值，同小时融合使总体 MAE'), ('The framework represents spatial relationships through adjacency, distance decay, and POI similarity.','The forecaster uses separate adjacency and distance-decay graph channels. POI observations describe candidate sites.'), ('finds that overall MAE','averages metrics computed separately for the three seeds and finds that overall MAE'))
paras('introduction',
 ('第一，整理多源','第一，整理多源充电需求与空间数据。新版直接使用 UrbanEV 发布的分区小时充电量。站点与供给资料用于候选点及规划约束，高德 POI 用于推荐点画像。天气、分时电价和精细配电网数据不属于主实验输入。'),
 ('第二，建立交通分区','第二，建立分区图。新版用带自环的邻接图和指数距离衰减图分别聚合历史需求。第三章保留功能相似图的扩展计算。选址另以候选点到分区的距离建立覆盖关系。'),
 ('第三，采用轻量','第三，预测分区需求。新版对三个冻结图-GRU 检查点的 168 步预测取均值。周期画像、图聚合和近期趋势构成归档轻量预测器，历史指标单列说明。'),
 ('第五，构建','第五，构建需求驱动的选址与容量配置模型。新版搜索站点组合并配置充电桩，以距离衰减代理评价覆盖，按成本、模型覆盖率和模型距离进行三指标 TOPSIS 比选。显式需求分配和七指标 AHP-TOPSIS 作为扩展方法。'))
edit('chapters/introduction.tex', ('轻量预测与 WMA 修正用于','图-GRU 与同小时 WMA 融合用于'), ('将区域空间关系、周期特征和近期趋势纳入轻量计算框架，并将 WMA 作为需求修正环节','将区域空间关系纳入图-GRU，并用同小时 WMA 表达近期日内规律'), ('数据条件及轻量实现方式','数据条件及简化规划假设'), ('启发式搜索、AHP-TOPSIS 排序','启发式搜索、三指标 TOPSIS 排序及 AHP-TOPSIS 扩展'))
edit('chapters/literature-review.tex', ('本文采用轻量实现分析需求与规划的联系，其相对完整深度模型的表现缺乏实验支持。','归档轻量实现和新版图-GRU 分别提供历史参照与主案例输入。'), ('图关系构建、轻量预测','图关系构建、图-GRU 预测'), ('用邻接、距离衰减和 POI 相似关系表示区域联系','分别使用邻接与距离衰减通道，POI 相似关系作为扩展'), ('本文采用周期画像、图聚合与趋势项构成的轻量实现，其输入输出关系与时空图模型保持一致。已完成的对照涉及历史均值、WMA 和轻量图预测。补充预测实验训练了图-GRU 和无图 GRU。','归档轻量实现采用周期画像、图聚合与趋势项。新版使用训练后的图-GRU，预测实验另与无图 GRU 比较。'), ('轻量预测与 WMA 形成需求输入','图-GRU 与同小时 WMA 形成需求输入'), ('建立邻接、距离和功能相似三类关系','使用邻接和距离关系，保留功能相似的扩展方法'), ('与轻量图预测融合','与图-GRU 预测融合'))
edit('chapters/data-processing.tex',
 ('研究采用 UrbanEV 深圳数据',r'研究采用 UrbanEV 深圳数据\cite{liUrbanEV2025,liUrbanEVDataset2025}'),
 ('本文还使用高德 POI 数据描述候选点周边的城市功能。','数据覆盖 2022 年 9 月 1 日至 2023 年 2 月 28 日。原始站点级目录含 1682 个文件，1362 为清洗后的公共充电站口径。已发生的充电量作为需求代理。高德 POI 描述候选点周边功能。'),
 ('本文先统一时间戳','以下插补、异常识别和标准化为备选预处理方法。新版直接读取发布方清洗的小时需求矩阵，按训练期各分区均值缩放（下限为 1）。发布方清洗是否跨回测切点尚未核实。实施下述备选方法时，先统一时间戳'),
 ('本文在各分区内用稳健','可在各分区内用稳健'),('本文将观测值截尾','可将观测值截尾'),('本文用训练集统计量','可用训练集统计量'),('模型输入主要包括','上述备选特征包括'),
 ('原始数据记录了 275 个分区。','新版主案例为匹配归档保留 275 区。TAZ 348 在规划评价中无半径内服务，按 6 km 替代距离计算。'),
 ('本文分别构建空间邻接图','扩展设计分别构建空间邻接图'),('本文按下式将三类图合并','扩展示例按下式将三类图合并'),('归一化后，矩阵元素表示','新版图-GRU 使用带自环的邻接图及无距离截断的指数衰减图，分别按行归一化并作为独立聚合通道。上文截断公式是备选图形式，三图合并示例的指数项采用无截断形式。归一化后，矩阵元素表示'),
 ('在 302 个候选站点周边分别按 500 m 和 1000 m 半径采集 POI','以 1000 m 为半径查询 302 个候选点，留存 283 处有效特征'),
 (r'本文分别在半径 $r\in\{500,1000\}$（单位 m）内统计','本文在半径 $r=1000$ m 内统计'),
 ('为保持实验输入一致，本文按搜索位置和半径将采集响应保存为 JSON 缓存，并记录采集时点、分类方式和配额条件。','有效缓存以搜索位置和半径标识，对应 283 个有数据的候选点。'),
 ('本文还用实采 POI 计数构建功能相似图。','扩展方案可用 POI 计数构建功能相似图。'),
 ('POI 类别构成反映分区功能的相似程度，补充了距离和邻接关系。','新版 POI 用于选址后的画像。分类以具体编码规则优先，归档交通类 6 条实为 190108 村级地名，充电供给类 21 条属于 01 汽车服务大类。'),
 ('本文为候选点 $j$ 记录',r'302 个候选点由模型在周需求较高的分区质心附近扰动生成，两类来源标签各 151 个，平均建设成本均为 581.29 万元。规划和用地标记默认为真，分区电网容量按 $\max(480,90c_i+900)$ kW 估算，其中 $c_i$ 为现有桩数。坐标与成本属于模型输入，实施需另行核实地块与接电条件。本文为候选点 $j$ 记录'),
 (r'$\sim$302$\times$2 组 & 候选站点 500 m 和 1000 m 半径六类真实 POI 统计','283 处有效 & 1000 m 半径 POI 画像（302 处查询）'), (r'$302\times275$',r'$275\times302$'))
edit('chapters/stgnn-wma-model.tex', ('500 m / 1000 m','1000 m（归档实采）'),
 (r'\hat{y}^{\mathrm{st}}_{i,t+h}=W_oh_{i,t}+b_o,\quad h=1,2,\ldots,H.',r'\hat{y}^{\mathrm{st}}_{i,t+h}=\operatorname{softplus}\!\left((W_oh_{i,t}+b_o)_h+\alpha_h d_{i,h}+\beta_h u_{i,h}-0.5\right),\quad h=1,\ldots,H.'),
 ('将各节点在各预测步长上的输出汇总','这里 $W_o$ 和 $b_o$ 将隐藏状态映射为 $H=168$ 维向量，$d_{i,h}$ 和 $u_{i,h}$ 是起点前已观测的日、周滞后特征，系数按步学习。上式给出归一化尺度上的输出，再乘以对应分区的尺度恢复电量。新版一次输出整个窗口。将各节点在各预测步长上的输出汇总'),
 (r'\operatorname{Tr}(\hat{Y}^{\top}L\hat{Y})',r'\operatorname{Tr}(\hat{Y}L\hat{Y}^{\top})'),
 ('MAPE=5.8493',r'MAPE=5.8493（比例值，约 584.93\%）'),
 ('RMSE 和 Peak-MAE 均高于 MAE',r'归档 Peak-MAE 依据合并样本第 85 百分位，新版按各分区起点前历史的第 90 百分位标记高峰。新版训练的图正则系数 $\gamma=0$。归档 RMSE 和 Peak-MAE 均高于 MAE'),
 (r'，，预测误差由第 \ref{sec:phase-wma} 节的六周回测另行评价。','。'))
edit('chapters/location-optimization.tex',
 (r'  &a_{ij}\le b_{ij}x_j,\quad \forall i\in V,j\in C,\\',r'''  &a_{ij}\le b_{ij}x_j,\quad \forall i\in V,j\in C,\\
  &\sum_{i=1}^{N}w_i a_{ij}\le Tc\,p_j,\quad \forall j\in C,\\'''),
 ('最后两个约束','新增的容量约束以每桩每日服务量 $c$ 及周期天数 $T$ 限制站点总分配量。最后两个约束'),
 ('本次实现按固定尺度',r'''新版覆盖代理按分区累计，可能重复计入同一站容量，也未扣除既有供给已服务的需求。对超限候选，先以 $\rho=B_r^{\mathrm{exc}}/B+E_r/10^4$ 修正覆盖与距离，覆盖减 $\rho$ 后限于 $[0,1]$，距离加 $20\rho$。修复操作用于减少超限，最终可行性由约束复核确认。

本次实现按固定尺度'''),
 ('所用判断矩阵满足 $CR<0.10$，说明矩阵内部的比较具有可接受的一致性。本文尚未取得专家组多轮打分数据，因此将这些权重作为案例设定的规划偏好。','这些数值是用于展示计算和敏感性的预设权重，按总和归一化。若采用 AHP 确定权重，需另行构建两两比较判断矩阵并检验一致性。'))
edit('chapters/conclusion.tex', ('首先，本文以交通分区为单位整理需求序列、既有供给和空间关系，作为预测输入。','首先，本文按交通分区整理历史需求及滞后特征，以邻接和距离关系组织空间聚合。既有供给用于候选点构建和规划约束。'), ('总体 MAE 从','对三个种子分别计算指标后取均值，总体 MAE 从'))
