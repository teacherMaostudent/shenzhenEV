from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape as e, quoteattr as q
import xml.etree.ElementTree as ET
import re, json, posixpath, sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.defense.template.slide_layout import DARK, DEEP, H, LINE, MUTED, PUR, SOFT, W, WHITE, Layer

D = Path(__file__).resolve().parents[3] / 'tmp/ppt-template'
OUT = D / 'defense-draft.pptx'
P = 'http://schemas.openxmlformats.org/presentationml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PR = 'http://schemas.openxmlformats.org/package/2006/relationships'
Z = ZipFile(D/'template.pptx')
pkg = {n: Z.read(n) for n in Z.namelist()}
Z.close()
original = pkg.copy()
def orig(n): return original[f'ppt/slides/slide{n}.xml'].decode('utf-8')
def orig_rel(n):
    r=ET.fromstring(original[f'ppt/slides/_rels/slide{n}.xml.rels'])
    return [x.attrib for x in r if x.get('Type').rsplit('/',1)[-1] in ('slideLayout','image','hdphoto')]
def rels(rows):
    return f'<Relationships xmlns="{PR}">'+''.join('<Relationship '+' '.join(f'{k}={q(v)}' for k,v in x.items())+'/>' for x in rows)+'</Relationships>'
def relation(id, kind, target): return {'Id':id,'Type':f'{R}/{kind}','Target':target}
def txtreplace(s, values):
    it=iter(values)
    s, count = re.subn(r'<a:t>.*?</a:t>', lambda m:'<a:t>'+e(next(it))+'</a:t>', s, flags=re.S)
    assert len(values)==count, (count, values)
    return s

def clean(s):
    s=re.sub(r'<p:custDataLst>.*?</p:custDataLst>','',s,flags=re.S)
    return s


slides=[]
def body(section,title,sub,source,notes,draw,assets=None):
    b=Layer(); num=len(slides)+1
    b.shape(0,0,W,H,fill=WHITE)
    b.shape(0,0,W,.09,fill=PUR)
    b.text(.78,.34,7.8,.34,section,13,PUR,True)
    b.text(9.9,.34,2.65,.34,'南京大学  /  工程管理',12,DEEP,False,'r')
    b.text(.78,.77,11.77,.63,title,30,DEEP,True)
    b.text(.79,1.48,11.73,.42,sub,15,MUTED)
    b.shape(.78,6.97,11.77,.012,fill=LINE)
    b.text(.78,7.06,8.7,.24,source,10,MUTED)
    b.text(11.73,7.03,.81,.28,f'{num:02d}',12,PUR,True,'r')
    draw(b)
    slides.append(('body',b,notes,assets or []))
def custom(xml,base,notes): slides.append(('template',xml,notes,base))

def remove_text_shapes(s):
    return re.sub(r'<p:sp>(?:(?!</p:sp>).)*?<a:t>.*?</p:sp>', '', s, flags=re.S)
def inject(s,layer): return s.replace('</p:spTree>',''.join(layer.parts)+'</p:spTree>',1)

c=Layer()
c.shape(2.23,1.40,8.88,2.80,fill=WHITE)
c.text(.95,1.32,11.43,.44,'硕士学位论文答辩',19,DEEP,True,'ctr')
c.text(.95,1.94,11.43,1.31,'动态需求预测驱动的\n电动汽车充电站选址优化研究',34,DEEP,True,'ctr')
c.text(.95,3.29,11.43,.49,'——基于 ST-GNN+WMA 融合模型',23,DEEP,False,'ctr')
c.text(.90,3.89,11.53,.39,'答辩人：示例作者   ｜   指导教师：示例导师 教授   ｜   专业：工程管理',15,DEEP,False,'ctr')
custom(inject(remove_text_shapes(orig(1)),c),1,'各位老师好，我是示例作者。本研究以 UrbanEV 深圳数据为例，关注如何把随时间和空间变化的需求纳入公共充电站布局。')
SECTIONS=['研究背景与设计','数据治理与图构建','需求预测与对照','选址决策与实施建议']
custom(txtreplace(orig(2),['CONTENTS','目录','01',SECTIONS[0],'02',SECTIONS[1],'03',SECTIONS[2],'04',SECTIONS[3]]),2,'汇报分四部分。先说明研究动机和数据，再比较预测设置，最后解释为什么推荐这一组点位，以及方案可以支持什么决策。')
def divider(i): custom(txtreplace(orig(3),[str(i).zfill(2),SECTIONS[i-1]]),3,SECTIONS[i-1]+'。')
S1='01  研究背景与设计'; S2='02  数据治理与图构建'; S3='03  需求预测与对照'; S4='04  选址决策与实施建议'

def cards(items,y=2.20,h=3.62):
    def draw(b):
        w=(11.77-.25*(len(items)-1))/len(items)
        for i,(k,t,d) in enumerate(items): b.card(.78+i*(w+.25),y,w,h,k,t,d,19 if len(items)<4 else 17)
    return draw

divider(1)
body(S1,'为什么选址需要动态需求？','深圳公共充电站增量布局：把“哪里缺、何时缺”纳入方案比较。','来源：论文第 1–2 章',
'静态均值是重要基线，但不能直接描述未来不同区域和时段的需求变化。本文重点是把预测、覆盖和容量放在同一决策流程中；不预设复杂模型一定更准。',
cards([('需求侧','需求有时空差异','同一区域在不同小时的充电量有变化；不同交通分区的需求强度也不同。'),('建设侧','服务与建设条件冲突','增加覆盖通常需要投入。站点位置和桩数还受预算、用地及接入容量限制。'),('研究问题','如何把预测用于选址？','先预测分区需求，再比较不同站点组合的覆盖、服务距离和投入。')]))

def route(b):
    cards([('01','对齐数据','把需求、供给与空间属性对齐到交通分区。'),('02','估计需求','结合周期画像、空间图聚合与近期趋势。'),('03','搜索布局','用预测需求评价候选站点组合与配置。'),('04','比选方案','综合排序并\n提出建设顺序。')],2.22,3.3)(b)
    b.callout('两层评价：预测误差回答“估得准不准”，规划指标回答“方案服务得怎样”。')
body(S1,'从分区需求预测到站点方案比选','技术路线按数据、预测、优化、管理决策四步展开。','来源：论文 §1.5、§2.7',
'分区需求经候选点和分区之间的距离与覆盖关系，转化成比较方案的参数。这两层评价不能相互替代：预测误差小也不必然意味着覆盖更高或成本更低。',route)

divider(2)
def scales(b):
    labels=[('275','个交通分区','小时级需求序列'),('1,362','个既有站点','5 分钟运营记录及站点表'),('302','个规划候选点','由预测需求和供给缺口筛选'),('168','小时预测窗口','输出未来一周逐小时需求')]
    for i,(v,l,d) in enumerate(labels):
        x=.78+i*3.00
        b.shape(x,2.3,2.77,3.01,fill=SOFT,border=LINE)
        b.text(x+.15,2.63,2.47,.78,v,39,DEEP,True,'ctr')
        b.text(x+.14,3.61,2.49,.4,l,18,DEEP,True,'ctr')
        b.text(x+.22,4.22,2.33,.64,d,15,MUTED,False,'ctr')
    b.callout('预测单元是交通分区；决策单元是候选站点，两者由距离和覆盖矩阵连接。')
body(S2,'UrbanEV 深圳案例：数据与研究单元','需求、既有供给、空间关系与候选站点按编号对齐。','来源：论文第 3 章、§6.1–6.3',
'275 是主案例数据规模，274 则是后续独立空间重配置对照的有效分区数。302 个规划候选点也不是独立空间对照里的既有站点集合。',scales)
body(S2,'三类空间关系构成分区图','分区作为节点，空间关系经加权融合与归一化，用于邻区信息聚合。','来源：论文 §3.2–3.4、§4.3',
'邻接、距离衰减与功能相似度描述不同性质的空间关联，不能从信息聚合推出因果关系。论文还在独立空间对照中专门按分区与站点编号校验坐标，剔除零坐标。',
cards([('关系 01','空间邻接','以相邻关系表示地理上直接相接的交通分区。'),('关系 02','距离衰减','分区距离越远，赋予的关联权重越低。'),('关系 03','分区属性相似','用分区功能或属性相似关系补充地理邻近。')]))

divider(3)
def forecast(b):
    b.card(.78,2.15,5.73,3.65,'归档主案例','轻量时空预测器','周期画像提供基准，图聚合利用邻区信息。近期趋势由两个相邻的 24 小时窗口的均值差估计。',19)
    b.card(6.80,2.15,5.75,3.65,'论文方法设计','WMA 与图预测融合','WMA 给近期观测更高权重。\n融合预测 = β × 图预测 + (1−β) × WMA\n主案例未训练完整神经网络。',19)
    b.callout('主案例的趋势项不等于独立验证过的 WMA 分支，不能据此声称 WMA 带来提升。')
body(S3,'轻量预测实现与 WMA 融合设计','答辩时区分“归档主运行用了什么”和“论文提出了什么”。','来源：论文 §4.3–4.6',
'归档预测器把周期画像、图聚合、近期趋势三项相加；论文提出可把图预测与 WMA 按权重融合，WMA 本身是有明确时间窗口的加权基准。主实验不等同于训练完整时空图网络，也不能据回测给 WMA 独立贡献定量。',forecast)

def backtest(b):
    b.table(['指标','主案例 24 小时回测','指标含义'],[('MAE','194.7267','平均绝对误差'),('RMSE','556.6260','对大偏差更敏感'),('MAPE','5.8493','归档值，未改写为百分数'),('R²','0.5965','对真实需求波动的拟合程度'),('Peak-MAE','685.9798','高需求样本的平均绝对误差')],[2.55,3.05,6.17],y=2.00,rh=.59)
    b.callout('归档主案例以 168 小时预测生成方案，按历史末尾 24 小时评价误差。')
body(S3,'主案例回测：高需求样本仍有较大误差','主案例的 24 小时回测与后续六周滚动回测采用各自的评价口径。','来源：论文 §4.7、§6.4',
'MAE 与 Peak-MAE 是在不同样本集合计算的。Peak-MAE 说明需要关注高需求情形。MAPE 按论文归档值原样报告，不自行读成 5.85 百分比。',backtest)

def baselines(b):
    b.table(['预测方法','MAE ↓','RMSE ↓','MAPE ↓','R² ↑','Peak-MAE ↓'],[('历史均值','1.6349','1.9994','5.8859','0.9394','1.3525'),('单独 WMA-24h','6.3841','7.4660','24.6209','0.1547','8.6611'),('轻量 ST-GNN','6.1174','7.1940','22.1096','0.2151','6.7726'),('ST-GNN+WMA','6.1174','7.1940','22.1096','0.2151','6.7726')],[3.17,1.60,1.62,1.65,1.40,2.33],y=2.09,rh=.65,highlight=(1,))
    b.text(.79,5.54,11.7,.40,'本表来自合成数据的快速运行，用于核对四种配置的评价流程。',15,MUTED)
    b.callout('历史均值的误差最低，轻量图预测和融合配置的五项精度指标相同。')
body(S3,'快速对照未观察到 WMA 融合收益','四种配置使用同一组快速试验数据。','来源：论文表 6-2、表 6-3',
'快速对照使用合成数据，历史均值的误差最低，两组轻量图模型的五项精度指标相同。接下来用真实 UrbanEV 小时数据和同一批训练完成的图-GRU 检查点，配对考察同小时 WMA 的贡献。',baselines)

def phase_wma(b):
    b.text(.79,1.96,11.72,.38,'固定三个已训练图-GRU，融合过去 14 天同小时的线性 WMA，验证期选定 WMA 权重 0.60。',15,DARK)
    b.table(['预测配置','MAE ↓','RMSE ↓','Peak-MAE ↓'],[
        ('图-GRU（无 WMA）','77.498','296.103','119.264'),
        ('原联合训练 WMA-24h 融合','77.400','295.373','119.614'),
        ('14 天同小时 SMA 融合（同权重）','77.955','316.466','138.228'),
        ('14 天同小时 WMA 融合','74.883','301.063','128.898'),
    ],[5.37,2.00,2.00,2.40],y=2.49,rh=.53,highlight=(4,),size=16)
    b.text(.79,5.34,11.72,.36,'较同权重 SMA，MAE 下降 3.94%。较无 WMA，按周比较 4 周下降、2 周上升。',15,DARK)
    b.callout('相对无 WMA 的图-GRU，RMSE 上升 1.68%，Peak-MAE 上升 8.08%。')
body(S3,'同小时 WMA 使总体 MAE 下降 3.37%','UrbanEV 深圳 275 区｜2023.01.18–02.28｜每周发布一次 168 小时预测｜三种子均值','来源：论文 §6.8.4｜同一批六周的探索性回测',
'用每个预测起点之前 14 个日周期的同小时观测，按从旧到新的 1 至 14 加权。2022 年 12 月 7 日至 2023 年 1 月 17 日的验证期选权重 0.60，测试时网络参数和融合权重均冻结。验证 MAE 从 69.782 降到 66.476。原联合训练的 WMA-24h 仅带来约 0.13% 的边际 MAE 降幅，同小时方案较它下降 3.25%。固定同一网络、窗口与融合权重后，WMA 较等权 SMA 下降 3.94%。高需求样本按每个分区在预测起点前的历史 90% 分位数界定。复用已评估的六周，结论限于本次探索性回测。12 站方案使用归档预测。',phase_wma)

def propagation(b):
    b.table(['需求输入','覆盖率','总成本／百万元','平均距离／km','站点数','TOPSIS'],[('历史均值','11.58%','84.28','5.0153','18','0.75778'),('单独 WMA-24h','10.49%','80.28','5.0773','17','0.77390'),('轻量 ST-GNN','10.92%','79.54','4.9942','17','0.93528'),('ST-GNN+WMA','10.92%','79.54','4.9942','17','0.93528')],[2.91,1.40,2.13,2.14,1.37,1.82],y=2.07,rh=.65)
    b.callout('图预测配置比单独 WMA 的平均距离更短；历史均值输入的覆盖率最高。')
body(S3,'换一个需求输入，选址结果也会变化','把四种预测结果接入同一快速选址流程，比较方案而不只比较误差。','来源：论文表 6-7（仅列快速设置）',
'从历史均值到图预测，站点数、成本与覆盖会变化，但不沿同一方向变化。本页只保留快速组四行，不把完整系统方案与快跑结果并列排序。',propagation)

divider(4)
def optim(b):
    cards([('输入','需求变为规划参数','汇总 168 小时预测形成需求权重；结合服务范围和需求估算桩数。'),('搜索','生成站点组合','约束：预算、用地、接入容量\n目标：成本、覆盖与距离'),('决策','对候选方案排序','保留 13 个非支配方案；以成本、覆盖率和服务距离为核心指标进行 TOPSIS 比选。')],2.2,3.7)(b)
    b.callout('非支配不等于全局最优；推荐方案代表给定规划偏好下的折中。')
body(S4,'选址模型：决定在哪里建、配置多少桩','多目标启发式搜索先找折中候选，再用 TOPSIS 选出平衡方案。','来源：论文第 5 章、§6.5–6.7',
'非支配方案是在候选搜索结果中没有被其他方案在所有目标上同时压过；不是最优性证明。论文讨论 AHP-TOPSIS 及七指标扩展，不能据描述性 POI 画像宣称已经验证其排序增益。',optim)

def frontier(b):
    b.pic(.83,2.20,7.25,3.65,'rId99','论文图 6-4：成本和新增站点边际需求覆盖率的二维投影，标记推荐方案。')
    b.text(.94,5.91,7.09,.31,'图：成本–覆盖率投影（论文图 6-4）',13,MUTED,False,'ctr')
    b.card(8.35,2.21,4.20,3.72,'如何读图','看成本与覆盖的取舍','推荐点对应 78.76 百万元、12.79% 覆盖率。图中未画服务距离，最终排序不是只按覆盖率选。',18)
body(S4,'13 个非支配方案中，如何选出推荐组合？','以成本与覆盖率的二维投影展示取舍，再综合考虑服务距离。','来源：论文图 6-4、§6.6–6.7',
'横轴是总成本，纵轴是新增站点边际需求覆盖率。橙色点标出平衡推荐，右侧有覆盖略高的方案但成本更高。第三个目标服务距离没有出现在这个投影上，不能只看这张图判断优劣。',frontier,[(99,'pareto-55.png')])

def plan(b):
    for i,(v,k) in enumerate([('12','推荐站点／处'),('78.76','总成本／百万元'),('12.79%','新增站点边际需求覆盖率'),('4.43','模型平均服务距离／km')]):
        x=.78+(i%2)*5.99; y=2.13+(i//2)*1.63
        b.shape(x,y,5.78,1.42,fill=SOFT,border=LINE)
        b.text(x+.26,y+.09,5.18,.67,v,33,DEEP,True)
        b.text(x+.28,y+.84,5.20,.34,k,17,MUTED)
    b.text(.80,5.55,11.72,.37,'TOPSIS 得分 0.85872；简化模型下接入容量约束违反量为 0.00 kW。',16,DARK,True)
    b.callout('12.79% 是新增站点的模型覆盖指标，不是全市现有充电网络的覆盖率。')
body(S4,'深圳主案例的平衡方案推荐 12 处','方案用于项目初选，不替代现场核查、审批或电网接入论证。','来源：论文 §5.6、§6.7',
'注意总成本单位是百万元，即 7,876 万元。4.43 公里是模型距离，不是路网行程；0 kW 意味着这一简化模型没有触发容量超限指标，不等同于工程接入验收。',plan)

def benchmark(b):
    b.table(['方法','需求覆盖率','全域加权最近距离／km','已覆盖需求加权距离／km'],[('TOPSIS 单点评分','27.71%','10.354','1.317'),('贪心最大覆盖','73.48%','3.456','2.150'),('NSGA-II（5 个种子）','70.19% ± 0.80 pp','3.466 ± 0.162','1.974 ± 0.079')],[3.28,2.2,2.94,3.35],y=2.18,rh=.72,highlight=(2,))
    b.text(.80,5.34,11.72,.47,'统一设置：274 个有效需求分区，1,351 个既有站点位置；每种方法选 12 处，覆盖半径 3 km。',15,MUTED)
    b.callout('这是既有站点重配置基准，不是新增站点方案；覆盖率不能和 12.79% 直接相比。')
body(S4,'修正坐标后，独立比较三种选址方法','统一距离公式、测试周和站点数；贪心覆盖率最高，NSGA-II 的已覆盖需求距离短于贪心。','来源：论文 §6.8.3、表 6-8；pp = 百分点',
'重跑起因是零坐标与旧距离实现都会导致异常值。各方法用同一评价函数，需求由测试周之前四周的同小时均值构造，测试周只用于评价。TOPSIS 在已覆盖需求上的距离虽短，但覆盖率低，不能判定整体最优。',benchmark)

def phases(b):
    b.table(['阶段','建议站点','配置桩数','实施重点'],[('一期','C003、C006、C011、C008','320','补足高需求区域供给'),('二期','C014、C019、C020、C024','301','拓展核心服务网络'),('三期','C032、C038、C050、C065','255','预留后续扩容空间')],[1.57,4.04,1.68,4.48],y=2.12,rh=.64)
    b.text(.81,5.02,11.72,.70,'情景估计：预算 +20% 时覆盖率约 15.10%；需求 +30% 且预算不变时约 10.49%。',17,DARK,True)
    b.callout('优先核验现场及供电条件；POI 画像用于辅助解释，不证明运营收益。')
body(S4,'工程实施建议：三期建设，每期 4 站','把模型推荐转为分阶段核查和投资安排，不把情景估计当作实际收益。','来源：论文表 5-3、§6.10–6.11',
'建设优先级需要和用地、电网接入、交通组织及运营数据复核。预算和需求变化中的数字是情景估计，不是独立预测或已建成项目的实测。',phases)

def conclusions(b):
    cards([('预测','总体 MAE 下降 3.37%','六周回测中总体 MAE 下降，\nRMSE 和高需求误差上升。'),('选址','主案例推荐 12 站','按归档需求预测比较成本、\n覆盖与距离，制定三期方案。'),('后续验证','评估高需求与可达性','用新时段验证预测，结合\n路网与电网数据核查方案。')],2.13,3.72)(b)
    b.callout('同小时 WMA 的证据来自六周预测回测。12 站方案的依据是归档主案例。')
body(S4,'结论：预测改进与规划结果','总体误差和高需求误差需同时评价。','来源：论文第 7 章',
'同小时 WMA 在本次六周配对回测中使总体 MAE 下降 3.37%，RMSE 上升 1.68%，Peak-MAE 上升 8.08%。补充预测尚未用于重算选址。推荐的 12 站和分三期建设安排来自归档主案例。',conclusions)
end=Layer()
end.text(1.30,1.90,10.73,.82,'感谢各位老师',46,DEEP,True,'ctr')
end.text(1.30,2.88,10.73,.55,'敬请批评指正',25,DEEP,False,'ctr')
custom(inject(remove_text_shapes(orig(18)),end),18,'我的汇报结束，谢谢各位老师，敬请批评指正。')

# Generate ordered slide parts from the pristine archive. Unused chart/workbook and notes parts are pruned below.
base4=orig(4)
base4=re.sub(r'(<p:spTree>.*?</p:grpSpPr>).*?(</p:spTree>)',r'\1\2',base4,count=1,flags=re.S)
for n,(kind,data,notes,option) in enumerate(slides,1):
    if kind=='template':
        s=clean(data); rr=orig_rel(option)
    else:
        s=inject(clean(base4),data); rr=[d for d in orig_rel(4) if d['Type'].endswith('/slideLayout')]
        for rid,fn in option:
            pkg[f'ppt/media/defense-{fn}']=(D/fn).read_bytes()
            rr.append(relation(f'rId{rid}','image',f'../media/defense-{fn}'))
    pkg[f'ppt/slides/slide{n}.xml']=s.encode('utf-8')
    pkg[f'ppt/slides/_rels/slide{n}.xml.rels']=rels(rr).encode('utf-8')

pres=pkg['ppt/presentation.xml'].decode()
pr=[x.attrib for x in ET.fromstring(pkg['ppt/_rels/presentation.xml.rels']) if not x.get('Type').endswith('/slide')]
pr += [relation(f'rId{100+i}','slide',f'slides/slide{i}.xml') for i in range(1,len(slides)+1)]
pkg['ppt/_rels/presentation.xml.rels']=rels(pr).encode()
pres=re.sub(r'<p:sldIdLst>.*?</p:sldIdLst>','<p:sldIdLst>'+''.join(f'<p:sldId id="{500+i}" r:id="rId{100+i}"/>' for i in range(1,len(slides)+1))+'</p:sldIdLst>',pres, flags=re.S)
pres=re.sub(r'<p:extLst>.*?</p:extLst>','',pres,flags=re.S)
pkg['ppt/presentation.xml']=pres.encode()

# Compute parts reachable from package relationships; remove originals no slide references.
def relname(name):
    if not name: return '_rels/.rels'
    folder,fn=posixpath.split(name)
    return posixpath.join(folder,'_rels',fn+'.rels')
seen=set(); todo=['']
while todo:
    part=todo.pop()
    if part in seen: continue
    if part: assert part in pkg, part
    seen.add(part)
    rp=relname(part)
    if rp in pkg:
        seen.add(rp)
        for x in ET.fromstring(pkg[rp]):
            assert x.get('TargetMode')!='External'
            t=x.get('Target')
            todo.append(t[1:] if t.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(part),t)))
ct=pkg['[Content_Types].xml'].decode()
ct=re.sub(r'<Override PartName="/ppt/slides/slide\d+\.xml"[^>]*/>','',ct)
ct=re.sub(r'<Override PartName="/([^\"]+)"[^>]*/>',lambda m:m[0] if m[1] in seen else '',ct)
ct=ct.replace('</Types>',''.join(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>' for i in range(1,len(slides)+1))+'</Types>')
pkg['[Content_Types].xml']=ct.encode(); seen.add('[Content_Types].xml'); seen.remove('')
assert not any('embeddings/' in k or 'activeX/' in k or 'vba' in k.lower() for k in seen)
for p in seen:
    if p.endswith(('.xml','.rels')): ET.fromstring(pkg[p])
for i in range(1,len(slides)+1):
    p=f'ppt/slides/slide{i}.xml'; x=ET.fromstring(pkg[p]); rr={z.get('Id') for z in ET.fromstring(pkg[relname(p)])}
    for el in x.iter():
        for k,v in el.attrib.items():
            if k.startswith('{'+R+'}'): assert v in rr,(i,k,v,rr)
with ZipFile(OUT,'w',ZIP_DEFLATED) as z:
    for k in ['[Content_Types].xml']+sorted(seen-{'[Content_Types].xml'}): z.writestr(k,pkg[k])
(D/'speaker-notes.json').write_text(json.dumps([x[2] for x in slides],ensure_ascii=False), encoding='utf-8-sig')
print(f'{len(slides)} slides; {OUT.stat().st_size:,} bytes')
