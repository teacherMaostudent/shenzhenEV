#!/usr/bin/env python
# Build defense PPT from NJU 120th anniversary template + latest thesis content.
# Strategy: edit slide XML text runs in-place inside the extracted OOXML tree,
# then rezip. Avoids python-pptx (lxml DLL broken on this Python 3.14).
import re, os, io, sys, shutil, zipfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'tmp', 'ppt-template'))
SLIDES = os.path.join(ROOT, 'extracted', 'ppt', 'slides')

def get_xml(n):
    return open(os.path.join(SLIDES, 'slide%d.xml' % n), encoding='utf-8').read()

def put_xml(n, xml):
    open(os.path.join(SLIDES, 'slide%d.xml' % n, 'w'), encoding='utf-8') if False else open(os.path.join(SLIDES, 'slide%d.xml' % n), 'w', encoding='utf-8').write(xml)

def replace_runs(xml, mapping):
    """Replace <a:t> run texts by exact old->new mapping, sequentially per occurrence.
    mapping: list of (old, new) applied in order; each old must match the next
    unused occurrence in document order."""
    out = xml
    for old, new in mapping:
        idx = out.find('<a:t>%s</a:t>' % old)
        if idx < 0:
            raise SystemExit('NOT FOUND: %r' % old[:40])
        out = out[:idx] + '<a:t>%s</a:t>' % new + out[idx + len('<a:t>%s</a:t>' % old):]
    return out

def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

# ---------------------------------------------------------------
# Slide 1: cover
s = get_xml(1)
s = replace_runs(s, [
    ('南京大学', '南京大学'),
    ('120', '硕士学位论文答辩'),
    ('周年校庆模板', '动态需求预测驱动的电动汽车充电站选址优化研究'),
    ('NANJING UNIVERSITY 120', 'RESEARCH ON EV CHARGING STATION LOCATION OPTIMIZATION'),
    ('ANNIVERSARY TEMPLATE', 'BASED ON ST-GNN+WMA FUSION MODEL'),
    ('1902    2022', '答辩人：示例作者    导师：示例导师 教授    专业：工程管理'),
])
put_xml(1, s)

# Slide 2: TOC
s = get_xml(2)
s = replace_runs(s, [
    ('CONTENT', 'CONTENTS'),
    ('目录', '目录'),
    ('01', '01'),
    ('请在这里添加标题', '绪论与研究设计'),
    ('02', '02'),
    ('请在这里添加标题', '数据与多关系图构建'),
    ('03', '03'),
    ('请在这里添加标题', 'ST-GNN+WMA 融合预测'),
    ('04', '04'),
    ('请在这里添加标题', '选址优化与实验结论'),
])
put_xml(2, s)

# Section dividers: slide3 (01), and copies of slide3 will be used for 02-04.
# We first fill slide3, then duplicate the file as slide20/21/22 with new ids.
def divider(num, title):
    s = get_xml(3)
    s = replace_runs(s, [('01', num), ('单击此处添加标题', title)])
    return s

# content slides
s = get_xml(4)  # 4-card layout (grouped pairs)
s = replace_runs(s, [
    # card 1
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '固定需求输入难以反映充电需求的时段与区域差异，选址需要动态需求信息'),
    ('请在这里添加标题', '研究背景'),
    # card 2
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '基于 UrbanEV 深圳数据，将分区级需求预测接入充电站增量布局决策'),
    ('请在这里添加标题', '研究问题'),
    # card 3
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '预测评价（误差指标）与规划评价（覆盖率、距离、成本）相结合'),
    ('请在这里添加标题', '研究思路'),
    # slide title
    ('请在这里添加标题', '研究背景与问题提出'),
])
put_xml(4, s)

s = get_xml(5)  # 4-item numbered list
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '整理 UrbanEV 多源数据，统一时间与空间尺度'),
    ('01', '01'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '构建邻接、距离衰减、属性相似三类分区关系'),
    ('02', '02'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '周期画像 + 图聚合 + 近期趋势估计 168 小时需求'),
    ('03', '03'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '多目标搜索生成方案，TOPSIS 比选并输出推荐'),
    ('04', '04'),
    ('请在这里添加标题', '研究内容：四项主要工作'),
])
put_xml(5, s)

s = get_xml(6)  # 4-card with icons (dataset scale)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字', '275 个交通分区，小时级需求矩阵'),
    ('请在这里添加标题', '交通分区'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字', '1362 个公共充电站，5 分钟级运营记录'),
    ('请在这里添加标题', '既有站点'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字', '302 个候选站点，含成本与容量属性'),
    ('请在这里添加标题', '候选站点'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字', '预测窗口 168 小时，另有事后高德 POI 画像'),
    ('请在这里添加标题', '预测与补充'),
    ('请在这里添加标题', '研究数据：UrbanEV 深圳数据'),
])
put_xml(6, s)

s = get_xml(7)  # 2-card layout (graph construction)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '空间邻接、距离衰减、分区属性相似三类关系加权融合，形成多关系图，作为预测的基础结构'),
    ('请在这里添加标题', '多关系图构建'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '缺失与异常值处理、尺度统一；TAZID=348 零坐标缺陷分区被剔除，274 个有效分区进入空间评价'),
    ('请在这里添加标题', '数据治理要点'),
    ('请在这里添加标题', '数据处理与时空图构建'),
])
put_xml(7, s)

# Slide 8 -> section 03 content: model (4-card)
s = get_xml(8)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '以图聚合捕捉分区间空间关联，输出基础需求估计'),
    ('请在这里添加标题', '轻量 ST-GNN'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '窗口内线性递减加权，构造平滑基准，提取近期趋势'),
    ('请在这里添加标题', 'WMA 趋势修正'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '图预测与 WMA 平滑基准融合，兼顾空间关联与近期变化'),
    ('请在这里添加标题', '融合策略'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '完整神经网络权重训练与残差监测列为后续扩展'),
    ('请在这里添加标题', '边界说明'),
    ('请在这里添加标题', 'ST-GNN+WMA 融合预测模型'),
])
put_xml(8, s)

# Slide 9 -> backtest metrics (2-card)
s = get_xml(9)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     'MAE 194.73、RMSE 556.63、MAPE 5.85、R² 0.5965、Peak-MAE 685.98（24 小时回测）'),
    ('请在这里添加标题', '主案例回测指标'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '与历史均值、单独 WMA、轻量 ST-GNN 对照；历史均值误差最低，图预测与融合结果相同'),
    ('请在这里添加标题', '快速对照结论'),
    ('请在这里添加标题', '预测回测与基线对比'),
])
put_xml(9, s)

# Slide 10 -> siting model (3-card)
s = get_xml(10)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '预测需求转为分区权重与容量参数，决定覆盖收益与桩数配置'),
    ('请在这里添加标题', '需求接入'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '预算、容量、土地约束下多目标启发式搜索，得到 13 个非支配方案'),
    ('请在这里添加标题', '多目标搜索'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '成本 0.34 / 覆盖率 0.42 / 距离 0.24 三指标 TOPSIS 综合排序'),
    ('请在这里添加标题', 'TOPSIS 比选'),
    ('请在这里添加标题', '选址优化模型与求解'),
])
put_xml(10, s)

# Slide 11 -> final plan (2-card)
s = get_xml(11)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '推荐 12 个站点，总成本 78.76 百万元，覆盖率 12.79%，平均服务距离 4.43 km'),
    ('请在这里添加标题', '推荐方案'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '容量违反量 0.00 kW，TOPSIS 得分 0.85872；分三期建设，每期 4 站，桩数 320/301/255'),
    ('请在这里添加标题', '方案指标'),
    ('请在这里添加标题', '最终推荐方案'),
])
put_xml(11, s)

# Slide 12 -> timeline layout: reuse as experiment comparison milestones
s = get_xml(12)
s = replace_runs(s, [
    ('添加标题', '预测基线'),
    ('1902', '04'),
    ('添加标题', '消融对照'),
    ('2022', '05'),
    ('添加标题', '空间重跑'),
    ('1902', '06'),
    ('添加标题', '情景分析'),
    ('2022', '07'),
    ('添加标题', 'POI 解释'),
    ('1902', '08'),
    ('您的内容请在这里输入，或者复制', '历史均值、单独 WMA、'),
    ('您的文本后', 'ST-GNN 及融合四类对照'),
    ('您的内容请在这里输入，或者复制', '图结构消融：无图 / 仅距离 /'),
    ('您的文本后', '多视角图三配置比较'),
    ('您的内容请在这里输入，或者复制', '统一空间基准：贪心 73.48%、'),
    ('您的文本后', 'NSGA-II 70.19%±0.80'),
    ('您的内容请在这里输入，或者复制', '预算+20% 覆盖 15.10%；需求'),
    ('您的文本后', '+30% 覆盖 10.49%'),
    ('您的内容请在这里输入，或者复制', '推荐点功能画像优于'),
    ('您的文本后', '其他候选点（描述性）'),
    ('请在这里添加标题', '实验设计与对照分析'),
])
put_xml(12, s)

# Slide 13 -> conclusions (3-card)
s = get_xml(13)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '形成"预测—选址—评价"完整技术链路，动态需求可进入站点比选'),
    ('请在这里添加标题', '结论一'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '结果受实验设置影响，尚不足以认定融合模型全面优于各类基线'),
    ('请在这里添加标题', '结论二'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '方案可支撑建设次序讨论；完整深度基线与长期运营验证留待后续'),
    ('请在这里添加标题', '结论三'),
    ('请在这里添加标题', '研究结论'),
])
put_xml(13, s)

# Slide 14 -> big numbers: key results
s = get_xml(14)
s = replace_runs(s, [
    ('30', '12'),
    ('%', '站'),
    ('40', '12.79'),
    ('%', '%'),
    ('80', '78.76'),
    ('%', 'M'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '模型平均服务距离 4.43 km，TOPSIS 0.85872'),
    ('请在这里添加标题', '推荐方案概览'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '回测 MAPE 5.85，高峰误差 Peak-MAE 685.98'),
    ('请在这里添加标题', '预测精度'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '275 分区、1362 站点、302 候选点、168 小时窗口'),
    ('请在这里添加标题', '数据规模'),
    ('请在这里添加标题', '关键结果一览'),
])
put_xml(14, s)

# Slide 15 -> limitations (3 paragraphs)
s = get_xml(15)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴',
     '球面距离非路网行程；容量与用地为简化参数，需电网校核'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴',
     '深度基线与 MILP 精确求解未完成，缺多种子与显著性检验'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴',
     'POI 有缺失；缺运营数据，滚动更新机制待验证'),
    ('请在这里添加标题', '研究不足'),
])
put_xml(15, s)

# Slide 16 -> future work (3 items)
s = get_xml(16)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '接入路网、电网与运营数据，统一对照口径'),
    ('添加标题', '数据完善'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '训练完整 GNN 与深度时序基线，多种子检验'),
    ('添加标题', '模型深化'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '验证误差监测与方案滚动更新机制'),
    ('添加标题', '动态更新'),
    ('请在这里添加标题', '研究展望'),
])
put_xml(16, s)

# Slide 17 -> closing contact style page repurposed as 致谢要点/请指正
s = get_xml(17)
s = replace_runs(s, [
    ('CONTACT', 'THANKS'),
    ('您的内容请在这里输入，或者复制您的文本后', '恳请各位专家批评指正'),
    ('添加标题', '答辩致谢'),
    ('您的内容请在这里输入，或者复制您的文本后', '论文与程序均已归档，可现场复现'),
    ('添加标题', '支撑材料'),
    ('请在这里添加标题', '答辩人：示例作者'),
])
put_xml(17, s)

# Slide 18 -> thank you
s = get_xml(18)
s = replace_runs(s, [('谢谢观看', '谢谢各位专家，请批评指正')])
put_xml(18, s)

print('slides 1-18 filled')
