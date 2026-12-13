from pathlib import Path
import json, subprocess, tempfile
root=Path(__file__).resolve().parents[3]
paths=json.loads((root/'project-paths.json').read_text(encoding='utf-8'))
defense_pdf=root/paths['defenseThesisPdf']
if not defense_pdf.is_file():
 raise FileNotFoundError(f'Missing pinned defense PDF: {defense_pdf}')
base=Path('scripts/defense/template/build_walkthrough.py').read_text(encoding='utf8')
base=base.replace("stem='MEM-Defense-Shenzhen-Walkthrough-15min'","stem='MEM-Defense-Shenzhen-Calculation-Visual'")
base=base.replace("'答辩演讲稿-回测与选址串讲.md'","'答辩演讲稿-计算图解版.md'")
base=base.replace('12 分 40 秒','13 分 20 秒').replace('2 分 20 秒','1 分 40 秒').replace('total==760','total==800').replace('(9,85,','(9,100,').replace('(17,60,','(17,70,').replace('(23,65,','(23,80,')
base=base.replace('z_unused','')
extra=r'''
import struct
pdf=paths['defenseThesisPdf']
images={22:(40,(145,532,535,286),'论文图 4-2｜全市逐小时预测电量'),23:(56,(145,557,525,355),'论文图 6-4｜成本与模型覆盖率'),26:(50,(145,160,520,370),'论文图 5-5｜候选点与推荐站点')}
with tempfile.TemporaryDirectory() as td:
 for slide,(page,box,label) in images.items():
  x,y,w,h=[round(v*2) for v in box]; out=Path(td)/str(slide)
  subprocess.run(['pdftoppm','-f',str(page),'-l',str(page),'-r','200','-x',str(x),'-y',str(y),'-W',str(w),'-H',str(h),'-singlefile','-png',pdf,str(out)],cwd=root,check=True)
  data=out.with_suffix('.png').read_bytes(); iw,ih=struct.unpack('>II',data[16:24]); images[slide]=(data,iw,ih,label)
calc={
9: (['演示数据：同一历史小时 A、B、C 的缩放值 = 1.2、0.8、2.0','① 本区：A = 1.2　　② 邻接：A 只邻接 B → (1.2 + 0.8) ÷ 2 = 1.00','③ 距离：距 A 为 0、5、10 km → 原权重 1、0.368、0.135','距离聚合：(1×1.2 + 0.368×0.8 + 0.135×2.0) ÷ 1.503 ≈ 1.17','④ 上周同期：A 向前查 168 小时；若为 0.9 → 输入 [1.2, 1.00, 1.17, 0.9]'], '用三分区演示：先把 A、B、C 这个小时的量缩放成一点二、零点八和二。A 的第一项直接取一点二；只和 B 相邻时，加入自身后两者平均得一点零。距离图允许 C 也参与。假设三者距 A 分别零、五、十公里，指数权重是 1、0.368、0.135。用三项加权求和，再除以权重和，得约一点一七。第四项查 A 上周同期，比如零点九。四个数就是一个节点在一个小时的特征；对 275 区、过去 24 小时重复构建。'),
17: (['第 1 至第 14 个同小时历史值：由旧到新加权 1 至 14','WMA = (1×最早观测 + … + 14×最近观测) ÷ 105','演示：该区该小时图-GRU 预计 120 kWh，WMA 预计 100 kWh','融合值 = 0.40×120 + 0.60×100 = 108 kWh'], '每个目标小时都找到对应的钟点，取预测起点前十四天同一钟点的实测值。权重由一加到十四，分母是一百零五。举例，如果某区某小时的图-GRU 输出是一百二十，WMA 输出一百，按验证期选出的四比六融合，最后是一百零八千瓦时。这一步是在输出端做的，不是给 GRU 加第五个特征。'),
18: (['逐种子：77.498 → 74.883；(74.883−77.498) ÷ 77.498 ≈ −3.37%','先集成：小时 77.35 → 74.86（−3.22%）；周量 7,754.92 → 8,183.12 kWh（+5.52%）','小时 MAE：先逐小时取绝对误差；周 MAE：先累计 168 小时，再取绝对误差','两小时示例：实测 [100,100]；基线 [70,130]，小时误差 30、总量误差 0','融合 [120,110]，小时误差 15、总量误差 30（示例，不是实测结果）'], '用第一行示范下降百分比怎么算：新旧误差之差除以旧误差。先集成再计分时，小时误差降三点二二，但周需求误差升五点五二。两种尺度为什么可能相反？简化成两小时：实测都一百，基线七十、一百三十，小时平均误差是三十，但两次偏差完全抵消。另一套预测一百二十、一百一十，小时平均误差十五，却把总量高估三十。这只是演示，说明周总量要先加总再取绝对值；小时改善不能替代周口径。'),
22: (['每区：168 个小时预测值求和 → 分区周需求','候选点按所属分区映射周需求','单桩周能力：720×7 = 5,040 kWh','演示：周需求 100,000 kWh、上限 80 桩 → 向下取整得 19 桩','入选后按规则设最低 4 桩并受站点上限约束'], '左图是每小时汇总所有分区后的全市预测，用来展示日内起伏；右边是选址真正使用的另一个加总方向：对每个分区，把一百六十八个小时相加。候选点继承所属区的周需求。假设十万千瓦时，除以每桩周能力五千零四十，向下取整得十九；再核对最低四桩和点位上限，未入选则为零。这是配桩规则演示，不是站点实测。'),
23: (['302 位 0/1 编码：选哪些站；规则决定配置多少桩','36 组初始组合 → 45 轮搜索 → 30 组可行非支配方案','成本、覆盖代理、距离逐列归一化后加权：0.34 / 0.42 / 0.24','TOPSIS 贴近度 = 到负理想点距离 ÷ 两距离之和'], '先按站点是否入选编码，再用上一页规则配桩，核对预算和最小站距等条件。左图每个点是一组布局，不是一个站。虚线是预算上限，三角是平衡首选；图只投影成本和覆盖，排序还用距离。TOPSIS 对每列除以向量范数，再加权，计算到正、负理想点的距离，最后按贴近度排序。'),
26: (['12 站、856 桩｜模型总成本 8,057.99 万元','经纬度散点：三角是推荐站点，灰点是未选候选点','模型覆盖代理 35.58%；模型服务距离 2.70 km','模型约束通过不等于用地审批或接电验收'], '看图时请分清：灰点是未选候选点，三角是十二处推荐站点。这些不是已建位置。模型覆盖代理不能解释为实际服务率，模型服务距离也不是驾车距离。这张图的作用是把模型结果落到可现场核查的点位。')}
rows=[(i,t,h,title,*calc[i]) if i in calc else (i,t,h,title,items,note) for i,t,h,title,items,note in rows]
'''
base=base.replace("pres='ppt/presentation.xml'",extra+"\npres='ppt/presentation.xml'")
a=base.index('  for k,text in enumerate(items):'); z=base.index('  b.shape(.78,6.97',a)
base=base[:a]+'''  if i in images:
   data,iw,ih,label=images[i]; assert b'Extension="png"' in pkg['[Content_Types].xml']; fn=f'calculation-{i}.png'; pkg['ppt/media/'+fn]=data
   rp=f'ppt/slides/_rels/slide{i}.xml.rels'; rx=E.fromstring(pkg[rp]); rid='rId900'; assert not any(x.get('Id')==rid for x in rx); E.SubElement(rx,rx.tag.replace('Relationships','Relationship'),Id=rid,Type=R+'/image',Target='../media/'+fn); pkg[rp]=E.tostring(rx,encoding='utf-8')
   ww=min(7.2,4.48*iw/ih); hh=ww*ih/iw; b.pic(.78+(7.2-ww)/2,1.88+(4.48-hh)/2,ww,hh,rid,label); b.text(.8,6.42,7.15,.29,label,12,MUTED,align='ctr')
   for k,text in enumerate(items):
    y=1.88+k*.88; b.shape(8.13,y,4.42,.80,fill=SOFT); b.text(8.28,y+.06,4.1,.68,text,15,DARK)
  else:
   for k,text in enumerate(items):
    y=1.88+.90*k; b.shape(.78,y,11.77,.78,fill=SOFT); b.text(.98,y+.08,.55,.62,f'{k+1:02d}',14,PUR,True); b.text(1.66,y+.065,10.62,.65,text,18,DARK)
'''+base[z:]
exec(compile(base,'visual_walkthrough_generated','exec'))
