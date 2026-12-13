#!/usr/bin/env python
# Rebuild-from-scratch fill: restore pristine template, then apply all edits in
# one pass (idempotent), including dividers and packaging.
import re, os, io, sys, shutil, zipfile, subprocess
from xml.sax.saxutils import escape

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'tmp', 'ppt-template'))
EX = os.path.join(ROOT, 'extracted')
SLIDES = os.path.join(EX, 'ppt', 'slides')

# ---- 0. reset extracted tree from pristine template ----
if os.path.exists(EX):
    shutil.rmtree(EX)
os.makedirs(EX)
subprocess.run(['unzip', '-o', '-q', os.path.join(ROOT, 'template.pptx'), '-d', EX], check=True)

def read(p):
    return open(p, encoding='utf-8').read()

def write(p, s):
    open(p, 'w', encoding='utf-8', newline='').write(s)

def get_xml(n):
    return read(os.path.join(SLIDES, 'slide%d.xml' % n))

def put_xml(n, s):
    write(os.path.join(SLIDES, 'slide%d.xml' % n), s)

def replace_runs(xml, mapping):
    out = xml
    for old, new in mapping:
        needle = '<a:t>%s</a:t>' % old
        idx = out.find(needle)
        if idx < 0:
            raise SystemExit('NOT FOUND: %r' % old[:50])
        out = out[:idx] + '<a:t>%s</a:t>' % escape(new) + out[idx + len(needle):]
    return out

def esc(s):
    return escape(s)

# ---- 1. cover ----
s = get_xml(1)
s = replace_runs(s, [
    ('120', '硕士学位论文答辩'),
    ('周年校庆模板', '动态需求预测驱动的电动汽车充电站选址优化研究'),
    ('NANJING UNIVERSITY 120', 'RESEARCH ON EV CHARGING STATION LOCATION OPTIMIZATION'),
    ('ANNIVERSARY TEMPLATE', 'BASED ON ST-GNN+WMA FUSION MODEL'),
    ('1902    2022', '答辩人：示例作者    导师：示例导师 教授    专业：工程管理'),
])
put_xml(1, s)

# ---- 2. TOC ----
s = get_xml(2)
s = replace_runs(s, [
    ('CONTENT', 'CONTENTS'),
    ('请在这里添加标题', '绪论与研究设计'),
    ('请在这里添加标题', '数据与多关系图构建'),
    ('请在这里添加标题', 'ST-GNN+WMA 融合预测'),
    ('请在这里添加标题', '选址优化与实验结论'),
])
put_xml(2, s)

# ---- 3. section divider 01 ----
s = get_xml(3)
s = replace_runs(s, [('单击此处添加标题', '绪论与研究设计')])
put_xml(3, s)

# ---- 4. content slides ----
s = get_xml(4)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '固定需求输入难以反映充电需求的时段与区域差异，选址需要动态需求信息'),
    ('请在这里添加标题', '研究背景'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '基于 UrbanEV 深圳数据，将分区级需求预测接入充电站增量布局决策'),
    ('请在这里添加标题', '研究问题'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '预测评价（误差指标）与规划评价（覆盖率、距离、成本）相结合'),
    ('请在这里添加标题', '研究思路'),
    ('请在这里添加标题', '研究背景与问题提出'),
])
put_xml(4, s)

s = get_xml(5)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '整理 UrbanEV 多源数据，统一时间与空间尺度'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '构建邻接、距离衰减、属性相似三类分区关系'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '周期画像 + 图聚合 + 近期趋势估计 168 小时需求'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '多目标搜索生成方案，TOPSIS 比选并输出推荐'),
    ('请在这里添加标题', '研究内容：四项主要工作'),
])
put_xml(5, s)

s = get_xml(6)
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

s = get_xml(7)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '空间邻接、距离衰减、属性相似三类关系加权融合，形成多关系图，作为预测的基础结构'),
    ('请在这里添加标题', '多关系图构建'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '缺失与异常值处理、尺度统一；零坐标缺陷分区剔除，274 个有效分区进入空间评价'),
    ('请在这里添加标题', '数据治理要点'),
    ('请在这里添加标题', '数据处理与时空图构建'),
])
put_xml(7, s)

# ---- 8. model 4-card ----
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

# ---- 9. backtest 2-card ----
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

# ---- 10. siting model 3-card ----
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

# ---- 11. final plan 2-card ----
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

# ---- 12. experiment timeline ----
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

# ---- 13. conclusions 3-card ----
s = get_xml(13)
s = replace_runs(s, [
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴，并选择只保留文字',
     '形成“预测—选址—评价”完整链路，动态需求可进入站点比选'),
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

# ---- 14. key numbers ----
s = get_xml(14)
s = replace_runs(s, [
    ('30', '12'),
    ('%', '站'),
    ('40', '12.79'),
    ('80', '78.76'),
    ('%', 'km'),
    ('%', 'M'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '模型平均服务距离 4.43 km，TOPSIS 0.85872'),
    ('请在这里添加标题', '推荐方案概览'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '回测 MAPE 5.85，Peak-MAE 685.98'),
    ('请在这里添加标题', '预测精度'),
    ('您的内容请在这里输入，或者复制您的文本后，在此处选择黏贴', '275 分区、1362 站点、302 候选点、168 小时窗口'),
    ('请在这里添加标题', '数据规模'),
    ('请在这里添加标题', '关键结果一览'),
])
put_xml(14, s)

# ---- 15. limitations ----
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

# ---- 16. future work ----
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

# ---- 17. thanks-info ----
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

# ---- 18. thank you ----
s = get_xml(18)
s = replace_runs(s, [('谢谢观看', '谢谢各位专家，请批评指正')])
put_xml(18, s)

print('slides 1-18 filled OK')

# ---- dividers 20-22 ----
s3 = get_xml(3)
s3_clean = re.sub(r'<p:custDataLst>.*?</p:custDataLst>', '', s3, flags=re.S)
DIVIDERS = [(20, '02', '数据与多关系图构建'),
            (21, '03', 'ST-GNN+WMA 融合预测'),
            (22, '04', '选址优化与实验结论')]
for n, num, title in DIVIDERS:
    s = s3_clean
    idx = s.find('<a:t>01</a:t>')
    s = s[:idx] + '<a:t>%s</a:t>' % num + s[idx + len('<a:t>01</a:t>'):]
    idx = s.find('<a:t>绪论与研究设计</a:t>')
    s = s[:idx] + '<a:t>%s</a:t>' % esc(title) + s[idx + len('<a:t>绪论与研究设计</a:t>'):]
    write(os.path.join(SLIDES, 'slide%d.xml' % n), s)
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout3.xml"/>'
            '</Relationships>')
    write(os.path.join(SLIDES, '_rels', 'slide%d.xml.rels' % n), rels)
print('dividers 20-22 created')

# ---- drop slide19 ----
for f in ['slide19.xml', os.path.join('_rels', 'slide19.xml.rels')]:
    p = os.path.join(SLIDES, f)
    if os.path.exists(p):
        os.remove(p)

# ---- presentation rels ----
prels_path = os.path.join(EX, 'ppt', '_rels', 'presentation.xml.rels')
prels = read(prels_path)
prels = re.sub(r'<Relationship Id="rId20" [^>]*slide19\.xml"/>', '', prels)
NS_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
add = ''.join('<Relationship Id="rId%d" Type="%s/slide" Target="slides/slide%d.xml"/>' % (rid, NS_R, n)
              for rid, n in [(26, 20), (27, 21), (28, 22)])
prels = prels.replace('</Relationships>', add + '</Relationships>')
write(prels_path, prels)

# ---- presentation.xml: ordered sldIdLst ----
pres_path = os.path.join(EX, 'ppt', 'presentation.xml')
pres = read(pres_path)
rid_of = dict(re.findall(r'<Relationship Id="(rId\d+)"[^>]*Target="slides/(slide\d+)\.xml"/>', prels))
file_rid = {v: k for k, v in rid_of.items()}

ORDER = ['slide1', 'slide2', 'slide3', 'slide4', 'slide5',
         'slide20', 'slide6', 'slide7',
         'slide21', 'slide8', 'slide9',
         'slide22', 'slide10', 'slide11', 'slide12', 'slide13', 'slide14', 'slide15', 'slide16',
         'slide17', 'slide18']
id_counter = 500
lst = ''.join('<p:sldId id="%d" r:id="%s"/>' % (id_counter + k, file_rid[f]) for k, f in enumerate(ORDER))
pres = re.sub(r'<p:sldIdLst>.*?</p:sldIdLst>', '<p:sldIdLst>' + lst + '</p:sldIdLst>', pres, flags=re.S)
write(pres_path, pres)

# ---- content types ----
ct_path = os.path.join(EX, '[Content_Types].xml')
ct = read(ct_path)
ct = ct.replace('<Override PartName="/ppt/slides/slide19.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>', '')
add_ct = ''.join('<Override PartName="/ppt/slides/slide%d.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>' % n
                 for n in (20, 21, 22))
ct = ct.replace('</Types>', add_ct + '</Types>')
write(ct_path, ct)

# ---- validate ----
import xml.dom.minidom
for n in list(range(1, 19)) + [20, 21, 22]:
    xml.dom.minidom.parse(os.path.join(SLIDES, 'slide%d.xml' % n))
xml.dom.minidom.parse(pres_path)
xml.dom.minidom.parse(ct_path)
xml.dom.minidom.parse(prels_path)
print('XML all well-formed')

# ---- zip ----
out = os.path.normpath(os.path.join(ROOT, '..', '..', '答辩PPT-示例作者-STGNN-WMA.pptx'))
if os.path.exists(out):
    os.remove(out)
zf = zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED)
zf.write(os.path.join(EX, '[Content_Types].xml'), '[Content_Types].xml')
for dirpath, dirnames, filenames in os.walk(EX):
    for fn in sorted(filenames):
        full = os.path.join(dirpath, fn)
        rel = os.path.relpath(full, EX).replace(os.sep, '/')
        if rel == '[Content_Types].xml':
            continue
        zf.write(full, rel)
zf.close()
print('written:', out, os.path.getsize(out), 'bytes')
