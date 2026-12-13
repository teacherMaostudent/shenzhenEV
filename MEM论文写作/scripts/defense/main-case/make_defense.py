from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape as e, quoteattr as q
import xml.etree.ElementTree as ET
import re, json, posixpath, sys

D = Path(__file__).resolve().parents[3] / 'tmp/ppt-shenzhen-main-case'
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

W=13.33333333; H=7.5
PUR='4B7036'; DEEP='2B4623'; GOLD='B88F4D'; DARK='202820'; MUTED='535C51'; SOFT='F4F7F1'; LINE='DDE5D8'; WHITE='FFFFFF'
def u(inch): return round(inch*914400)
class Layer:
    def __init__(self): self.parts=[]; self.id=10000
    def frame(self,x,y,w,h): return f'<a:xfrm><a:off x="{u(x)}" y="{u(y)}"/><a:ext cx="{u(w)}" cy="{u(h)}"/></a:xfrm>'
    def shape(self,x,y,w,h,body=None,fill=None,border=None):
        self.id += 1
        f= f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else '<a:noFill/>'
        l= f'<a:ln w="11000"><a:solidFill><a:srgbClr val="{border}"/></a:solidFill></a:ln>' if border else '<a:ln><a:noFill/></a:ln>'
        self.parts.append(f'<p:sp><p:nvSpPr><p:cNvPr id="{self.id}" name="Text or shape {self.id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr>{self.frame(x,y,w,h)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{f}{l}</p:spPr>{body or ""}</p:sp>')
    def text(self,x,y,w,h,s,size=20,color=DARK,bold=False,align='l',vert='ctr'):
        ps=[]
        for v in s.split('\n'):
            ps.append(f'<a:p><a:pPr algn="{align}"><a:lnSpc><a:spcPct val="114000"/></a:lnSpc></a:pPr><a:r><a:rPr lang="zh-CN" sz="{round(size*100)}" b="{int(bold)}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/></a:rPr><a:t>{e(v)}</a:t></a:r></a:p>')
        self.shape(x,y,w,h,'<p:txBody><a:bodyPr wrap="square" lIns="0" rIns="0" tIns="0" bIns="0" anchor="'+vert+'"><a:noAutofit/></a:bodyPr><a:lstStyle/>'+''.join(ps)+'</p:txBody>')
    def pic(self,x,y,w,h,rel,desc):
        self.id+=1
        self.parts.append(f'<p:pic><p:nvPicPr><p:cNvPr id="{self.id}" name="Thesis Figure" descr={q(desc)}/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="{rel}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr>{self.frame(x,y,w,h)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')
    def card(self,x,y,w,h,k,heading,body,sz=19):
        self.shape(x,y,w,h,fill=SOFT,border=LINE)
        self.shape(x,y,.055,h,fill=PUR)
        self.text(x+.25,y+.17,w-.5,.28,k,13,PUR,True)
        self.text(x+.25,y+.55,w-.38,.45,heading,23,DEEP,True)
        self.text(x+.25,y+1.13,w-.37,h-1.29,body,sz-1,vert='t')
    def callout(self,s,y=6.15):
        self.shape(.78,y,11.77,.54,fill=SOFT)
        self.shape(.78,y,.05,.54,fill=GOLD)
        self.text(1.00,y+.035,11.35,.46,s,15,DEEP,True)
    def table(self,cols,rows,widths,y=2.08,rh=.66,highlight=(),size=16):
        x=.78; total=sum(widths)
        for i,row in enumerate([cols]+rows):
            self.shape(x,y+i*rh,total,rh,fill=PUR if i==0 else ('E6EEDF' if i in highlight else (SOFT if i%2 else WHITE)))
            if i: self.shape(x,y+(i+1)*rh-.012,total,.012,fill=LINE)
            for j,v in enumerate(row):
                a=x+sum(widths[:j]); align='l' if j==0 else 'ctr'
                self.text(a+.13,y+i*rh+.025,widths[j]-.26,rh-.05,v,size if i else 14,WHITE if not i else DARK,i==0 or i in highlight,align)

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
    b.card(.78,2.15,5.73,3.65,'归档参照','轻量预测','周期画像、图聚合与近期趋势。\n保留 24 小时历史回测作方法参照。',19)
    b.card(6.80,2.15,5.75,3.65,'新版主案例','图-GRU + 同小时 WMA','三个检查点均值占 40%。\n过去 14 天同小时 WMA 占 60%。\n输出 3 月 1–7 日 168 小时需求。',19)
    b.callout('新版用融合预测重算选址；UrbanEV 没有 3 月真实需求用于验证。')
body(S3,'预测怎样进入新版深圳主案例','历史观测截至 2023 年 2 月 28 日；预测覆盖 275 个交通分区。','来源：论文第 4 章、§6.4、§6.8.4',
'验证期选定 WMA 权重 0.60；三个冻结图-GRU 检查点取均值。汇总逐小时需求后，更新原候选点所属分区的需求字段，不重生成候选点。',forecast)

def backtest(b):
    b.table(['指标','归档模型 24 小时回测','指标含义'],[('MAE','194.7267','平均绝对误差'),('RMSE','556.6260','对大偏差更敏感'),('MAPE','5.8493','归档值，未改写为百分数'),('R²','0.5965','对真实需求波动的拟合程度'),('Peak-MAE','685.9798','高需求样本的平均绝对误差')],[2.55,3.05,6.17],y=2.00,rh=.59)
    b.callout('这组误差属于归档轻量模型，不能视为新版 3 月预测的误差。')
body(S3,'归档轻量模型：24 小时回测','归档 24 小时与新版六周回测的窗口、高需求阈值不同。','来源：论文 §4.7、§6.4',
'MAE 与 Peak-MAE 是在不同样本集合计算的。Peak-MAE 说明需要关注高需求情形。MAPE 按论文归档值原样报告，不自行读成 5.85 百分比。',backtest)

def baselines(b):
    b.table(['预测方法','MAE ↓','RMSE ↓','MAPE ↓','R² ↑','Peak-MAE ↓'],[('历史均值','1.6349','1.9994','5.8859','0.9394','1.3525'),('单独 WMA-24h','6.3841','7.4660','24.6209','0.1547','8.6611'),('轻量 ST-GNN','6.1174','7.1940','22.1096','0.2151','6.7726'),('ST-GNN+WMA','6.1174','7.1940','22.1096','0.2151','6.7726')],[3.17,1.60,1.62,1.65,1.40,2.33],y=2.09,rh=.65,highlight=(1,))
    b.text(.79,5.54,11.7,.40,'本表来自合成数据的快速运行，用于核对四种配置的评价流程。',15,MUTED)
    b.callout('历史均值的误差最低，轻量图预测和融合配置的五项精度指标相同。')
body(S3,'快速对照未观察到 WMA 融合收益','四种配置使用同一组快速试验数据。','来源：论文表 6-5、表 6-6',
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
'用每个预测起点之前 14 个日周期的同小时观测，按从旧到新的 1 至 14 加权。2022 年 12 月 7 日至 2023 年 1 月 17 日的验证期选权重 0.60，测试时网络参数和融合权重均冻结。验证 MAE 从 69.782 降到 66.476。原联合训练的 WMA-24h 仅带来约 0.13% 的边际 MAE 降幅，同小时方案较它下降 3.25%。固定同一网络、窗口与融合权重后，WMA 较等权 SMA 下降 3.94%。高需求样本按每个分区在预测起点前的历史 90% 分位数界定。复用已评估的六周，结论限于本次探索性回测。新版 12 站方案使用该融合模型发出的 3 月 1–7 日预测。',phase_wma)

def propagation(b):
    b.table(['需求输入','覆盖率','总成本／百万元','平均距离／km','站点数','TOPSIS'],[('历史均值','11.58%','84.28','5.0153','18','0.75778'),('单独 WMA-24h','10.49%','80.28','5.0773','17','0.77390'),('轻量 ST-GNN','10.92%','79.54','4.9942','17','0.93528'),('ST-GNN+WMA','10.92%','79.54','4.9942','17','0.93528')],[2.91,1.40,2.13,2.14,1.37,1.82],y=2.07,rh=.65)
    b.callout('图预测配置比单独 WMA 的平均距离更短；历史均值输入的覆盖率最高。')
body(S3,'换一个需求输入，选址结果也会变化','把四种预测结果接入同一快速选址流程，比较方案而不只比较误差。','来源：论文表 6-10（仅列快速设置）',
'从历史均值到图预测，站点数、成本与覆盖会变化，但不沿同一方向变化。本页只保留快速组四行，不把完整系统方案与快跑结果并列排序。',propagation)

divider(4)
def optim(b):
    cards([('需求输入','固定 302 个候选点','用 168 小时预测更新候选点需求。坐标、成本和用地条件沿用原档案。'),('搜索约束','预算 8,500 万元','站点最小间距 0.8 km。\n服务半径 3 km，周需求与周服务能力统一口径。'),('方案比选','三指标 TOPSIS','成本、覆盖率、距离的权重为 0.34、0.42、0.24。')],2.2,3.7)(b)
    b.callout('保留 30 组可行非支配方案；覆盖率与距离均为模型评价指标。')
body(S4,'同一候选集与约束下重算选址','单桩日服务能力 720 kWh，按每周 5,040 kWh 与周需求比较。','来源：论文第 5 章、§6.7',
'原版存在周需求与日容量单位混用。本次统一周容量，并让轻量预测、无 WMA 图-GRU、同小时融合分别进入同一个启发式求解器。',optim)

def frontier(b):
    b.table(['方案原使用的预测','桩数','模型覆盖率','模型距离／km'],[('原轻量预测（统一容量）', '376', '18.15%', '2.760'), ('图-GRU（无 WMA）', '878', '36.51%', '2.797'), ('图-GRU + 同小时 WMA', '856', '35.58%', '2.702')],[4.30,1.52,2.80,3.15],y=2.18,rh=.72,highlight=(3,))
    b.text(.80,5.33,11.72,.46,'同成本相比无 WMA：少配 22 桩，距离缩短 0.096 km，覆盖率减少 0.93 个百分点。',16,DARK,True)
    b.callout('三组站点与桩数均固定，用同一份融合需求评价；本周没有真实观测。')
body(S4,'同一需求情景下，融合方案以覆盖换距离','按 2023 年 3 月 1–7 日的同一份融合预测评价三个固定布局。','来源：论文 §6.7｜三方案交叉评价',
'表中冻结每组搜索得到的站点和桩数，统一用融合预测的需求分布。轻量方案本轮按统一容量口径重算。新版并非每项指标都占优：相对无 WMA 布局距离更短、少 22 桩、成本相同，但覆盖率低。TOPSIS 得分按各自前沿归一化，不能横向当作提升量。',frontier)

def plan(b):
    for i,(v,k) in enumerate([('12','推荐站点／处'),('80.58','总成本／百万元'),('35.58%','模型覆盖率'),('2.70','模型平均距离／km')]):
        x=.78+(i%2)*5.99; y=2.13+(i//2)*1.63
        b.shape(x,y,5.78,1.42,fill=SOFT,border=LINE)
        b.text(x+.26,y+.09,5.18,.67,v,33,DEEP,True)
        b.text(x+.28,y+.84,5.20,.34,k,17,MUTED)
    b.text(.80,5.55,11.72,.37,'856 桩；TOPSIS 0.69661；简化容量、预算违反量均为 0。',16,DARK,True)
    b.callout('覆盖代理不扣除既有网络服务，也不是容量守恒分配下的实际覆盖率。')
body(S4,'新版平衡方案：12 站、856 桩','推荐点位最小间距 1.216 km；仍需核查用地、接入容量和路网距离。','来源：论文第 5 章、§6.7',
'80.58 百万元来自固定的候选点建设和运营成本参数。覆盖率和距离是模型情景值，半径内没有站的分区按 6 km 计入模型距离。0 kW 表示通过简化容量校验，不等于实际工程验收。新版总周预测为约 1,219.36 万 kWh。',plan)

def benchmark(b):
    b.table(['方法','需求覆盖率','全域加权最近距离／km','已覆盖需求加权距离／km'],[('TOPSIS 单点评分','27.71%','10.354','1.317'),('贪心最大覆盖','73.48%','3.456','2.150'),('NSGA-II（5 个种子）','70.19% ± 0.80 pp','3.466 ± 0.162','1.974 ± 0.079')],[3.28,2.2,2.94,3.35],y=2.18,rh=.72,highlight=(2,))
    b.text(.80,5.34,11.72,.47,'统一设置：274 个有效需求分区，1,351 个既有站点位置；每种方法选 12 处，覆盖半径 3 km。',15,MUTED)
    b.callout('这是既有站点重配置基准，不是新增站点方案；覆盖率不能与新版主案例直接相比。')
body(S4,'修正坐标后，独立比较三种选址方法','统一距离公式、测试周和站点数；贪心覆盖率最高，NSGA-II 的已覆盖需求距离短于贪心。','来源：论文 §6.8.3、表 6-11；pp = 百分点',
'重跑起因是零坐标与旧距离实现都会导致异常值。各方法用同一评价函数，需求由测试周之前四周的同小时均值构造，测试周只用于评价。TOPSIS 在已覆盖需求上的距离虽短，但覆盖率低，不能判定整体最优。',benchmark)

def phases(b):
    b.table(['阶段','建议站点','配置桩数','核查重点'],[('一期', 'C000、C002、C005、C006', '320', '先核查高需求区'), ('二期', 'C010、C011、C013、C008', '320', '完善供给衔接'), ('三期', 'C014、C017、C021、C033', '216', '核查后续扩容')],[1.57,4.04,1.68,4.48],y=2.12,rh=.64)
    b.text(.81,5.02,11.72,.70,'按所属分区周预测需求分三组；最终开工顺序须结合用地、资金和电网接入。',17,DARK,True)
    b.callout('原版预算和增长情景未整体重算，不沿用旧情景结果。')
body(S4,'三期核查，各安排 4 站','把模型排序转成现场核查顺序，不把预测需求当作实际收益。','来源：论文表 5-2、表 6-14',
'三期的桩数来自本轮重新计算。以分区周需求从高到低分三组，不能替代工程进度计划；POI 只用于描述候选点功能。',phases)

def conclusions(b):
    cards([('预测','总体 MAE 下降 3.37%','六周回测中总体 MAE 下降，\nRMSE 和高需求误差上升。'),('选址','新版：12 站、856 桩','同一需求下，模型距离更短，\n但覆盖率较无 WMA 方案低。'),('后续验证','用实测核查规划','三月真实需求未观测。\n核查接入、用地和路网。')],2.13,3.72)(b)
    b.callout('新方案体现成本、覆盖、距离与配桩的取舍，不等于实际运营效果。')
body(S4,'结论：预测改进如何传导到选址','已完成同小时 WMA 的滚动回测和深圳主案例重算。','来源：论文第 7 章',
'同小时 WMA 在六周回测中的总体 MAE 下降 3.37%，RMSE 上升 1.68%，Peak-MAE 上升 8.08%。用三月融合预测重算，得到 12 站、856 桩、约 8,058 万元，并在同一需求情景下和无 WMA 布局对照。',conclusions)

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
