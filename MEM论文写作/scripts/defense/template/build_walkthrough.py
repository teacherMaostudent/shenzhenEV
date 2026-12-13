from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as E
import re
import sys
from xml.sax.saxutils import escape as e

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scripts.defense.template.slide_layout import DARK, DEEP, H, LINE, MUTED, PUR, SOFT, W, WHITE, Layer

D=Path('defense'); src=D/'MEM-Defense-Shenzhen-Methods-Focused.pptx'; stem='MEM-Defense-Shenzhen-Walkthrough-15min'
rows=[
(1,35,'开场','研究问题',['动态需求如何改变深圳公共充电站的增量布局？'],'各位老师好，我是示例作者。本研究不是只比较哪个预测模型误差更小，还要看预测变化会怎样影响选址和配桩。接下来分两部分：先用六个有实测的历史周检验预测，再用三月首周的预测情景比较布局。两部分使用同一预测流程，但证据的含义不同。'),
(8,45,'预测准备','按交通分区对齐三份数据',['小时充电量：4,344 小时 × 275 区','邻接表：哪些区相邻；距离表：两个区相距多少','需求与两张图按同一分区编号对齐；缩放只用训练期均值'],'首先把深圳 UrbanEV 的小时充电量整理成时间乘分区的矩阵。需求列和两张空间矩阵的行列都按分区编号对齐。之后每个分区用本区训练期的小时均值缩放，分母下限为一。例如本区均值是一百千瓦时，某小时是一百二十，输入就是一点二。这样既避免验证和回测数据参与缩放，也避免极小分母把数值放大。'),
(9,85,'预测准备','一个历史小时，构造四个输入值',['本区：读取该小时缩放后的充电量','邻接聚合：给本区加自环，对本区及邻区等权平均','距离聚合：按 exp(−距离／5 km) 赋权，按行归一化后加权','上周同期：同分区往前取 168 小时的观测'],'以分区甲为例，第一项是甲在这个历史小时的充电量，缩放后直接使用。第二项只看邻接关系，本区也参与。如果甲只与乙相邻，两区缩放值是一点二和零点八，邻接聚合就是一点零。第三项不要求接壤，按分区间距离赋权，越近权重越大；五公里是衰减尺度，不是服务半径。两个空间通道都汇总同一历史小时的观测，区别在于谁参与、各占多少权重。第四项只回到甲自己，取一周前同一个小时的值，不是上周总量。对过去二十四小时逐个重复，得到二百七十五区乘二十四小时乘四个通道的输入。'),
(14,55,'预测方法','图-GRU：24 小时输入，168 小时输出',['输入：275 区 × 24 小时 × 4 通道','GRU 编码历史序列，一次输出未来一周','三个随机种子训练；各自按验证 MAE 选检查点'],'图-GRU 读取每个分区的四路历史序列，用 GRU 编码时间变化，再直接输出未来一百六十八个小时，而不是先预测一小时、把预测写回去，再预测下一小时。三个随机种子分别训练，各自在验证期按平均绝对误差选择检查点。最后恢复到充电量的原始尺度，为后续融合和周累计做准备。'),
(17,60,'预测方法','同小时 WMA：在输出端融合',['如预测上午 10 点：取起点前 14 天的上午 10 点','由旧到新权重为 1 至 14；只使用已观测值','验证期选定：40% 图-GRU + 60% 同小时 WMA'],'另一条预测支路是同小时加权移动平均。比如要预测某个区上午十点的需求，就取预测起点前十四天上午十点的观测，越近的一天权重越高。融合权重用验证期来选，最终图-GRU 占四成，WMA 占六成。两路结果在同一分区、同一目标小时对齐后才相加。所以 WMA 不属于刚才的四个输入通道。'),
(13,60,'六周回测','每周先预测，事后才和实测比较',['验证期：2022.12.07–2023.01.17，选检查点和融合权重','回测期：2023.01.18–02.28，六个连续 168 小时窗口','固定模型和融合权重；比较同一图-GRU 有无 WMA'],'回测的顺序是：到每个周起点，只用此前能够获得的观测，发出接下来一周的预测。随后用该周实测计分。六周中模型和融合权重保持固定，但每个新起点可以使用当时已经出现的历史观测。高需求样本按各区起点前的历史第九十分位标记。这些历史周此前已用于分析，因此这里是探索性回放，不是独立外部验证。'),
(18,75,'六周回测','两种计分顺序，结论都要看尺度',['逐种子计分再平均：小时 MAE −3.37%；高需求小时 MAE +8.08%','先集成再计分：小时 MAE −3.22%；高需求小时 MAE +8.24%','发布配置的分区周需求 MAE +5.52%','15% 周残差变体：周 MAE −1.66%，未约束高需求误差不升'],'三点三七和三点二二不是两套融合权重。前者是三个种子各自算误差后取平均，后者是先平均预测，再融合、再算误差，与三月的发布流程一致。先平均预测会抵消一部分方向不同的偏差，所以两者不必相等。更关键的是，按发布流程，小时误差下降，但每个区把一周电量加总后，周需求误差反而上升百分之五点五二。另一个周残差变体的周误差有所下降，但它不是三月采用的配置，也没有要求高需求误差不升。'),
(22,65,'三月选址','先把小时预测变成周需求与配桩输入',['3 月 1–7 日：先平均三个图-GRU 预测，再按 40%／60% 融合','分区逐小时预测累加 168 步；全市周预测约 1,219.36 万 kWh','候选点按所属区匹配周需求；单桩周服务能力 5,040 kWh'],'三月这条线不再算预测误差，因为三月一号到七号没有同期实测。我们先发出各区各小时的融合预测，再把每个区的一百六十八个小时加起来。候选点按所属区匹配这个周需求，用于规则配桩。单桩服务能力也从日尺度统一到周尺度，即七百二十乘七。这样分区周需求与单桩周服务能力才是同一时间口径。'),
(23,65,'三月选址','先搜索站点，再按三指标选首选',['固定 302 个候选点、8,500 万元预算、3 km 服务半径、0.8 km 最小站距','用 0／1 表示站点入选；桩数由周需求与容量规则确定','36 组初始组合，45 轮搜索；本次输出 30 组可行非支配方案','三指标 TOPSIS：成本 0.34／覆盖代理 0.42／模型距离 0.24'],'候选点不重新生成。搜索变量是站点是否入选，不是把每个站的桩数作为独立搜索变量。每组组合按规则配桩，再核验预算、站距和简化接入约束。搜索从三十六组组合开始，迭代四十五轮。本次从三十组可行非支配方案中，以预设权重和列向量归一化做 TOPSIS 排序。这里的首选是给定候选集和偏好下的折中，不代表全局最优。'),
(26,55,'三月选址','平衡首选：12 站、856 桩',['模型总成本：8,057.99 万元；模型平均服务距离：2.70 km','模型覆盖率：35.58%（距离衰减代理，非实际服务率）','预算及简化配电容量约束违反量均为 0；不等于工程审批通过'],'平衡方案推荐十二站、八百五十六桩，模型总成本是八千零五十七点九九万元。这里有两个口径要注意：覆盖是距离衰减代理，同一站的容量可能计入多个分区，不能当成实际服务比例；距离是模型距离，半径内无站的分区按六公里计入，不是路网驾车距离。约束通过只说明通过了模型校核。'),
(25,70,'三月选址','固定两套布局，用同一份需求评价',['无 WMA 布局：878 桩；覆盖代理 36.509%；模型距离 2.79737 km','融合布局：856 桩；覆盖代理 35.578%；模型距离 2.70161 km','模型成本相同：少 22 桩，短约 0.096 km，覆盖代理低 0.931 个百分点'],'为了公平比较，先分别用无 WMA 的图-GRU 需求和融合需求搜索布局。搜索完成后，把两套布局各自的站点和桩数固定，统一放在同一份三月融合需求下评价，不让两个方案各用各的需求打分。在模型成本相同的条件下，融合方案少二十二个桩，模型距离短约九十六米，但覆盖代理低零点九三一个百分点。这说明融合改变了布局取舍，并没有让所有指标同时变好。也要注意，共同需求仍是预测情景，不是真实需求。'),
(31,80,'结论','小时预测、周配桩、工程落地要分别判断',['回测：小时总体误差改善；发布配置周需求误差上升','选址：同情景下距离更短、桩数更少，但覆盖代理较低','实施：分三批核查用地、接电、路网和高峰服务；条件改变则重算'],'总结三点。第一，小时误差小，不等于周需求更准。第二，三月案例展示的是同一需求情景下，距离、覆盖和桩数之间的取舍，不是运营效果。第三，推荐点可按三批安排现场核查。先核实用地、接电、路网及高峰服务条件，再决定是否推进；如果候选点或约束实质改变，就应更新输入、重新求解。'),
(33,10,'致谢','感谢各位老师',[],'以上是我的汇报，谢谢各位老师，敬请批评指正。')]
P='http://schemas.openxmlformats.org/presentationml/2006/main'; A='http://schemas.openxmlformats.org/drawingml/2006/main'; R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
with ZipFile(src) as z: pkg={n:z.read(n) for n in z.namelist()}
pres='ppt/presentation.xml'; raw=pkg[pres].decode(); ids=re.findall(r'<p:sldId\s[^>]*/>',raw); assert len(ids)==33
order=[i for i,*_ in rows]; raw=re.sub(r'(<p:sldIdLst>).*?(</p:sldIdLst>)',lambda m:m[1]+''.join(ids[i-1] for i in order)+m[2],raw,flags=re.S); raw=re.sub(r'<p:extLst>.*?</p:extLst>','',raw,flags=re.S); pkg[pres]=raw.encode()
pr={x.attrib['Id']:x.attrib['Target'] for x in E.fromstring(pkg['ppt/_rels/presentation.xml.rels'])}; total=0; md=['# 答辩逐页演讲稿｜预测回测与三月选址','',f'配套：`{stem}.pptx`。按页切换、建议用时合计 **12 分 40 秒**，距 15 分钟留 2 分 20 秒。时长为排练目标，不含问答。','']
for j,(i,sec,section,title,items,note) in enumerate(rows,1):
 total+=sec; md += [f'## {j:02d}｜{title}（{sec} 秒，累计 {total//60}:{total%60:02d}）','',note,'']
 elem=E.fromstring(ids[i-1].replace('<p:sldId ',f'<p:sldId xmlns:p="{P}" xmlns:r="{R}" ',1)); target=pr[elem.get('{'+R+'}id')]; assert target==f'slides/slide{i}.xml',target
 sn=f'ppt/{target}'; slide=pkg[sn].decode(); b=Layer()
 if i not in (1,33):
  b.shape(0,0,W,H,fill=WHITE); b.shape(0,0,W,.09,fill=PUR); b.text(.78,.34,8,.38,section,14,PUR,True); b.text(.78,.92,11.77,.73,title,32,DEEP,True)
  for k,text in enumerate(items):
   y=2.03+1.02*k; b.shape(.78,y,11.77,.83,fill=SOFT); b.text(.98,y+.08,.55,.66,f'{k+1:02d}',14,PUR,True); b.text(1.66,y+.065,10.62,.70,text,19,DARK)
  b.shape(.78,6.97,11.77,.012,fill=LINE); b.text(.78,7.05,9,.28,'南京大学｜工程管理硕士论文答辩',11,MUTED); b.text(11.52,7.03,1.02,.30,f'{j:02d} / {len(rows)}',12,PUR,True,'r')
  slide=re.sub(r'(<p:spTree>.*?</p:grpSpPr>).*?(</p:spTree>)',lambda m:m[1]+''.join(b.parts)+m[2],slide,count=1,flags=re.S); pkg[sn]=slide.encode()
 rels=E.fromstring(pkg[f'ppt/slides/_rels/slide{i}.xml.rels']); nt=next(x.get('Target') for x in rels if x.get('Type').endswith('/notesSlide')); np='ppt/'+nt.removeprefix('../'); nx=pkg[np].decode()
 def notes(m):
  x=m[0]; body=re.search(r'<p:ph\b[^>]*type="body"',x)
  if not body:return re.sub(r'(<a:t>)\d+(</a:t>)',lambda v:v[1]+str(j)+v[2],x)
  matches=list(re.finditer(r'<a:t(?:\s[^>]*)?>.*?</a:t>',x,re.S)); assert matches
  for idx,v in reversed(list(enumerate(matches))): x=x[:v.start()]+'<a:t>'+ (e(note) if idx==0 else '')+'</a:t>'+x[v.end():]
  return x
 new=re.sub(r'<p:sp>.*?</p:sp>',notes,nx,flags=re.S); assert e(note) in new; pkg[np]=new.encode()
assert total==760,total
out=D/(stem+'.pptx'); assert not out.exists();
for n,v in pkg.items():
 if n.endswith(('.xml','.rels')): E.fromstring(v)
with ZipFile(out,'x',ZIP_DEFLATED) as z:
 for n,v in pkg.items(): z.writestr(n,v)
(D/'答辩演讲稿-回测与选址串讲.md').write_text('\n'.join(md),encoding='utf-8-sig')
with ZipFile(out) as z: assert z.testzip() is None; assert len(E.fromstring(z.read(pres)).find('{'+P+'}sldIdLst'))==len(rows)
print(len(rows),total)
