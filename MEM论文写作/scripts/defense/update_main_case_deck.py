"""Prepare separate PPT sources for the recalculated Shenzhen main case."""
from pathlib import Path
import json
import shutil

root=Path(__file__).resolve().parents[2]
D=root/'tmp'
src=D/'ppt-template'
dst=D/'ppt-shenzhen-main-case'
case=json.loads((root/'experiments/main-case-phase-wma-20261202/planning/summary.json').read_text(encoding='utf8'))['results']
a,b,p=[case[key] for key in ('archived_corrected','graph_gru','phase_fusion')]
source_scripts=Path(__file__).resolve().with_name('template')
t=(source_scripts/'make_defense.py').read_text(encoding='utf8')
t=t.replace("Path(__file__).resolve().parents[3] / 'tmp/ppt-template'", "Path(__file__).resolve().parent", 1)
t=t.replace('sys.path.insert(0, str(Path(__file__).resolve().parents[3]))',
            'sys.path.insert(0, str(Path(__file__).resolve().parents[2]))', 1)


def segment(start,end,new):
    global t
    i=t.index(start); j=t.index(end,i+len(start))
    t=t[:i]+new+'\n\n'+t[j:]


def once(old,new):
    global t
    assert t.count(old)==1,old
    t=t.replace(old,new)


segment('def forecast(b):','def backtest(b):', '''def forecast(b):
    b.card(.78,2.15,5.73,3.65,'归档参照','轻量预测','周期画像、图聚合与近期趋势。\\n保留 24 小时历史回测作方法参照。',19)
    b.card(6.80,2.15,5.75,3.65,'新版主案例','图-GRU + 同小时 WMA','三个检查点均值占 40%。\\n过去 14 天同小时 WMA 占 60%。\\n输出 3 月 1–7 日 168 小时需求。',19)
    b.callout('新版用融合预测重算选址；UrbanEV 没有 3 月真实需求用于验证。')
body(S3,'预测怎样进入新版深圳主案例','历史观测截至 2023 年 2 月 28 日；预测覆盖 275 个交通分区。','来源：论文第 4 章、§6.4、§6.8.4',
'验证期选定 WMA 权重 0.60；三个冻结图-GRU 检查点取均值。汇总逐小时需求后，更新原候选点所属分区的需求字段，不重生成候选点。',forecast)''')
once('主案例 24 小时回测','归档模型 24 小时回测')
once('归档主案例以 168 小时预测生成方案，按历史末尾 24 小时评价误差。','这组误差属于归档轻量模型，不能视为新版 3 月预测的误差。')
once('主案例回测：高需求样本仍有较大误差','归档轻量模型：24 小时回测')
once('主案例的 24 小时回测与后续六周滚动回测采用各自的评价口径。','归档 24 小时与新版六周回测的窗口、高需求阈值不同。')
once('12 站方案使用归档预测。','新版 12 站方案使用该融合模型发出的 3 月 1–7 日预测。')
segment('def optim(b):','def benchmark(b):', '''def optim(b):
    cards([('需求输入','固定 302 个候选点','用 168 小时预测更新候选点需求。坐标、成本和用地条件沿用原档案。'),('搜索约束','预算 8,500 万元','站点最小间距 0.8 km。\\n服务半径 3 km，周需求与周服务能力统一口径。'),('方案比选','三指标 TOPSIS','成本、覆盖率、距离的权重为 0.34、0.42、0.24。')],2.2,3.7)(b)
    b.callout('保留 __FRONT__ 组可行非支配方案；覆盖率与距离均为模型评价指标。')
body(S4,'同一候选集与约束下重算选址','单桩日服务能力 720 kWh，按每周 5,040 kWh 与周需求比较。','来源：论文第 5 章、§6.7',
'原版存在周需求与日容量单位混用。本次统一周容量，并让轻量预测、无 WMA 图-GRU、同小时融合分别进入同一个启发式求解器。',optim)

def frontier(b):
    b.table(['方案原使用的预测','桩数','模型覆盖率','模型距离／km'],__COMMON__,[4.30,1.52,2.80,3.15],y=2.18,rh=.72,highlight=(3,))
    b.text(.80,5.33,11.72,.46,'同成本相比无 WMA：少配 22 桩，距离缩短 0.096 km，覆盖率减少 0.93 个百分点。',16,DARK,True)
    b.callout('三组站点与桩数均固定，用同一份融合需求评价；本周没有真实观测。')
body(S4,'同一需求情景下，融合方案以覆盖换距离','按 2023 年 3 月 1–7 日的同一份融合预测评价三个固定布局。','来源：论文 §6.7｜三方案交叉评价',
'表中冻结每组搜索得到的站点和桩数，统一用融合预测的需求分布。轻量方案本轮按统一容量口径重算。新版并非每项指标都占优：相对无 WMA 布局距离更短、少 22 桩、成本相同，但覆盖率低。TOPSIS 得分按各自前沿归一化，不能横向当作提升量。',frontier)

def plan(b):
    for i,(v,k) in enumerate([('__SITES__','推荐站点／处'),('__COST__','总成本／百万元'),('__COV__%','模型覆盖率'),('__KM__','模型平均距离／km')]):
        x=.78+(i%2)*5.99; y=2.13+(i//2)*1.63
        b.shape(x,y,5.78,1.42,fill=SOFT,border=LINE)
        b.text(x+.26,y+.09,5.18,.67,v,33,DEEP,True)
        b.text(x+.28,y+.84,5.20,.34,k,17,MUTED)
    b.text(.80,5.55,11.72,.37,'__PILES__ 桩；TOPSIS __SCORE__；简化容量、预算违反量均为 0。',16,DARK,True)
    b.callout('覆盖代理不扣除既有网络服务，也不是容量守恒分配下的实际覆盖率。')
body(S4,'新版平衡方案：__SITES__ 站、__PILES__ 桩','推荐点位最小间距 __SPACE__ km；仍需核查用地、接入容量和路网距离。','来源：论文第 5 章、§6.7',
'__COST__ 百万元来自固定的候选点建设和运营成本参数。覆盖率和距离是模型情景值，半径内没有站的分区按 6 km 计入模型距离。0 kW 表示通过简化容量校验，不等于实际工程验收。新版总周预测为约 1,219.36 万 kWh。',plan)'''.replace('__COMMON__',repr([(label,str(r['chargers']),f'{r["on_phase_fusion_demand"]["coverage"]*100:.2f}%',f'{r["on_phase_fusion_demand"]["distance_km"]:.3f}') for label,r in zip(('原轻量预测（统一容量）','图-GRU（无 WMA）','图-GRU + 同小时 WMA'),(a,b,p),strict=True)])).replace('__FRONT__',str(p['front'])).replace('__SITES__',str(p['sites'])).replace('__COST__',f'{p["cost"]/1e6:.2f}').replace('__COV__',f'{p["coverage"]*100:.2f}').replace('__KM__',f'{p["distance_km"]:.2f}').replace('__PILES__',str(p['chargers'])).replace('__SCORE__',f'{p["topsis"]:.5f}').replace('__SPACE__',f'{p["minimum_spacing_km"]:.3f}'))
once('覆盖率不能和 12.79% 直接相比。','覆盖率不能与新版主案例直接相比。')
segment('def phases(b):','end=Layer()', '''def phases(b):
    b.table(['阶段','建议站点','配置桩数','核查重点'],__PHASES__,[1.57,4.04,1.68,4.48],y=2.12,rh=.64)
    b.text(.81,5.02,11.72,.70,'按所属分区周预测需求分三组；最终开工顺序须结合用地、资金和电网接入。',17,DARK,True)
    b.callout('原版预算和增长情景未整体重算，不沿用旧情景结果。')
body(S4,'三期核查，各安排 4 站','把模型排序转成现场核查顺序，不把预测需求当作实际收益。','来源：论文表 5-1、§6.10',
'三期的桩数来自本轮重新计算。以分区周需求从高到低分三组，不能替代工程进度计划；POI 只用于描述候选点功能。',phases)

def conclusions(b):
    cards([('预测','总体 MAE 下降 3.37%','六周回测中总体 MAE 下降，\\nRMSE 和高需求误差上升。'),('选址','新版：12 站、856 桩','同一需求下，模型距离更短，\\n但覆盖率较无 WMA 方案低。'),('后续验证','用实测核查规划','三月真实需求未观测。\\n实施前核查接入、用地与路网。')],2.13,3.72)(b)
    b.callout('新方案体现成本、覆盖、距离与配桩的取舍，不等于实际运营效果。')
body(S4,'结论：预测改进如何传导到选址','已完成同小时 WMA 的滚动回测和深圳主案例重算。','来源：论文第 7 章',
'同小时 WMA 在六周回测中的总体 MAE 下降 3.37%，RMSE 上升 1.68%，Peak-MAE 上升 8.08%。用三月融合预测重算，得到 12 站、856 桩、约 8,058 万元，并在同一需求情景下和无 WMA 布局对照。',conclusions)'''.replace('__PHASES__',repr([(label,'、'.join(q['sites']),str(q['chargers']),action) for label,q,action in zip(('一期','二期','三期'),p['phases'],('先核查高需求区','完善供给衔接','核查后续扩容'),strict=True)])))
dst.mkdir(exist_ok=False)
shutil.copy2(src/'template.pptx',dst/'template.pptx')
checker=(source_scripts/'check_deck.ps1').read_text(encoding='utf-8-sig')
checker=checker.replace('../../../MEM-Defense.pptx','../../MEM-Defense.pptx')
checker=checker.replace("Join-Path $PSScriptRoot '../../../tmp/ppt-template'", '$PSScriptRoot')
(dst/'check_deck.ps1').write_text(checker,encoding='utf-8-sig')
(dst/'make_defense.py').write_text(t,encoding='utf8')
print('Prepared isolated PowerPoint build in',dst)
