import fs from 'node:fs';
const R=String.raw;
const style=R`font=\njufigfont,
box/.style={draw=blue!45!black,fill=blue!5,rounded corners=3pt,text width=3.55cm,minimum height=1.25cm,align=center,inner sep=5pt},
warm/.style={box,draw=orange!65!black,fill=orange!9},
green/.style={box,draw=green!40!black,fill=green!6},
note/.style={align=left,text width=12.8cm,inner sep=6pt,draw=black!25,fill=black!2,rounded corners=2pt},
arr/.style={njuarrow,draw=black!60,rounded corners=3pt}`;
function node(id,x,y,t,s='box'){t=t.replace(/\\(?!textbf)/g,R`\\`);return R`\node[${s}] (${id}) at (${x},${y}) {${t}};`+'\n';}
function edge(a,b){return R`\draw[arr] (${a}) -- (${b});`+'\n';}
function save(file,body){const p='figures/'+file;const old=fs.readFileSync(p,'utf8');const tail=old.slice(old.indexOf('\\caption'));fs.writeFileSync(p,R`\begin{figure}[htbp]
\centering
\njufigfont
\resizebox{0.98\textwidth}{!}{%
\begin{tikzpicture}[${style}]
${body}\end{tikzpicture}}
`+tail);}
function rows(file,groups,labels,feedback=false){let b='';groups.forEach((g,r)=>{const y=-r*2.65;b+=node('label'+r,6.8,y+.99,labels[r], 'align=center,text=black!70');g.forEach((t,c)=>{const id='n'+r+c;b+=node(id,2.1+c*4.7,y,t,r===1?'warm':r===2?'green':'box');if(c)b+=edge('n'+r+(c-1)+'.east',id+'.west');});if(r)b+=R`\draw[arr] (n${r-1}2.south) -- (11.5,${y+1.35}) -- (2.1,${y+1.35}) -- (n${r}0.north);`+'\n';});if(feedback){const y=-(groups.length-1)*2.65;b+=R`\draw[arr,dashed] (n${groups.length-1}2.east) -- (14,${y}) -- (14,0) -- (n02.east);`+'\n';b+=node('foot',6.8,y-1.7,'虚线表示管理反馈：根据运行结果更新数据与模型。','note');}save(file,b);}
rows('fig-intro-technical-route.tex',[
['UrbanEV 数据与高德 POI','清洗聚合\\尺度统一','多关系图\\候选站点集'],
['ST-GNN 兼容预测\\空间—时间依赖','WMA 趋势修正\\短期平滑','168 小时分区需求\\预测矩阵'],
['需求权重\\覆盖矩阵','多目标搜索\\帕累托方案','AHP-TOPSIS\\推荐清单'],
['地图可视化\\站点画像','政策情景\\分阶段建设','风险控制\\动态闭环']],['数据治理','预测融合','选址优化','管理决策'],true);
rows('fig-literature-process-flow.tex',[
['多源数据清洗\\时间与空间对齐','候选站点与需求点\\空间单元划分','多关系时空图\\邻接、距离、功能'],
['轻量时空预测\\图聚合与时间特征','WMA 趋势修正\\窗口与权重选择','融合需求生成\\点位—时段矩阵'],
['选址定容建模\\目标函数与约束','算法求解\\多目标启发式搜索','方案评价\\覆盖、成本、绕行、稳健性']],['数据与图构建','预测与融合','选址与评价'],true);
function snake(file,texts,loop=false,footer=''){let b='';const positions=[[2.1,0],[6.8,0],[11.5,0],[11.5,-2.4],[6.8,-2.4],[2.1,-2.4],[2.1,-4.8],[6.8,-4.8]];texts.forEach((t,i)=>{b+=node('n'+i,...positions[i],t,i>2&&i<6?'warm':i>=6?'green':'box');if(i)b+=edge('n'+(i-1),'n'+i);});if(loop){const [x,y]=positions[texts.length-1];b+=R`\draw[arr,dashed] (n${texts.length-1}.south) -- (${x},${y-1.15}) -- (-.4,${y-1.15}) -- (-.4,0) -- (n0.west);`+'\n';}if(footer)b+=node('foot',6.8,-(texts.length>6?6.55:4.15),footer,'note');save(file,b);}
snake('fig-urbanev-01-system-architecture.tex',['数据治理\\清洗、对齐与特征整理','图构建\\邻接、距离与功能关系','需求预测\\ST-GNN 与 WMA 融合','选址优化\\多目标搜索与方案生成','方案排序\\AHP-TOPSIS 综合评价','地图展示\\站点分布与服务范围','报告输出\\指标、清单与结果归档','版本管理\\数据与模型版本追踪'],true);
snake('fig-urbanev-02-data-lineage.tex',['原始数据\\5 分钟、1 小时及空间表','MySQL 存储\\初始、中间与最终数据','数据治理\\脚本 01—04','需求预测\\脚本 05—07','选址与评价\\脚本 08—12','可视化产品\\SVG、CSV 与报告','论文写作\\方法、结果与讨论'],false,'数据治理形成统一空间底表，与预测和优化结果共同支撑图表及论文证据。');
snake('fig-urbanev-07-dynamic-loop.tex',['更新输入数据\\天气、充电与约束','误差监测\\MAE / RMSE / Peak-MAE','增量或周期重训\\模型版本注册','需求预测刷新\\168 小时矩阵','组合方案重优化\\候选方案更新','报告与地图更新\\推荐清单归档'],true);
snake('fig-urbanev-17-evidence-chain.tex',['数据盘点\\脚本 00','治理与特征\\脚本 01—04','预测证据\\脚本 05—07','优化证据\\脚本 08—10','排序结果\\脚本 11—12','MySQL 与数据产品\\可复现存储','模型注册\\版本、误差与触发条件','论文图表\\结果可视化'],true);
let b=node('root',6.8,0,'复杂时空数据\\挖掘方法谱系');
b+=node('left',3,-1.9,'时空融合架构');b+=node('right',10.6,-1.9,'时空大模型与新兴范式');
b+=R`\draw[arr] (root.south) -- (6.8,-.95) -| (left.north);\draw[arr] (6.8,-.95) -| (right.north);`+'\n';
[['动态图\\离散快照 / 连续事件','动态异质图\\关系类型 / 元路径','动态超图\\非谱域 / 谱域'],['时间序列模型\\趋势、季节、残差','图与时空图模型\\预训练、增强、预测']].forEach((g,c)=>g.forEach((t,r)=>{let id='s'+c+r,x=c?10.6:3,y=-3.65-r*1.75;b+=node(id,x,y,t);let bus=c?13.05:.55;b+=R`\draw[arr] (${c?'right':'left'}.${c?'east':'west'}) -- (${bus},-1.9) |- (${id}.${c?'east':'west'});`+'\n';if(!(c===0&&r===2)){const inner=c?8.2:5.4;b+=R`\draw[arr,dashed] (${id}.${c?'west':'east'}) -- (${inner},${y}) -- (${inner},-8.05) -- (${inner},-8.65);`+'\n';}}));
b+=node('focus',6.8,-9.3,'本文定位：充电需求多关系图\\ST-GNN 时空预测 → WMA 趋势修正 → 选址优化决策','warm,text width=11.8cm');save('fig-literature-taxonomy.tex',b);
b='';[['history',2.1,'历史需求\\$X_{t-L:t}$'],['feature',6.8,'外生特征\\需求、时段、POI'],['graph',11.5,'多关系图\\邻接、距离、功能']].forEach(([id,x,t])=>{b+=node(id,x,0,t);b+=R`\draw[arr] (${id}.south) -- (${x},-1.05) -- (6.8,-1.05) -- (6.8,-1.5);`+'\n';});b+=node('sample',6.8,-2.15,'样本组织：节点、边、特征与标签','box,text width=6cm');
[['time',2.1,'时间特征提取\\周期画像与趋势'],['space',6.8,'空间关系聚合\\邻接、距离、功能'],['output',11.5,'轻量预测输出\\节点需求预测']].forEach(([id,x,t])=>b+=node(id,x,-4.35,t,'warm'));
b+=R`\draw[arr] (sample.south) -- (6.8,-3.2) -- (2.1,-3.2) -- (time.north);`+'\n';b+=edge('time','space')+edge('space','output');b+=node('wma',2.1,-6.45,'WMA 趋势修正\\近期窗口加权与平滑','warm');b+=node('fusion',9.15,-6.45,'预测融合\\线性加权 / 误差反比加权\\融合参数扩展','warm,text width=4.3cm');b+=edge('wma.east','fusion.west');b+=R`\draw[arr] (output.south) |- (fusion.east);\draw[arr,dashed] (history.west) -- (-.35,0) |- (wma.west);`+'\n';
[['demand',2.1,'需求参数\\需求权重、容量与情景负荷'],['location',6.8,'选址定容\\目标函数与约束条件'],['result',11.5,'方案结果\\覆盖、成本、绕行与稳健性']].forEach(([id,x,t])=>b+=node(id,x,-8.85,t,'green'));b+=R`\draw[arr] (fusion.south) -- (9.15,-7.6) -- (2.1,-7.6) -- (demand.north);`+'\n';b+=edge('demand','location')+edge('location','result');b+=node('eval',6.8,-10.55,'评价与验证：对比实验、敏感性分析及方案稳健性检验。','note');save('fig-stgnn-wma-architecture.tex',b);
b='';const headers=['模型版本注册','误差指标记录','阈值判断','方案刷新'];const records=['\\textbf{V1 基准版}\\MAE 194.73\\RMSE 556.63\\Peak 685.98','\\textbf{V2 数据刷新}\\记录新样本\\复算误差\\生成日志','\\textbf{V3 阈值检查}\\若误差超阈值\\触发重训\\保留旧方案','\\textbf{V4 方案归档}\\输出新清单\\更新 TOPSIS\\写入版本库'];headers.forEach((t,i)=>{let x=1.65+i*3.65;b+=node('h'+i,x,0,t,'box,text width=2.75cm,minimum height=.9cm');b+=node('r'+i,x,-2,records[i],'warm,text width=2.75cm,minimum height=2.35cm');b+=edge('h'+i+'.south','r'+i+'.north');if(i)b+=edge('h'+(i-1)+'.east','h'+i+'.west');});b+=node('note',7.125,-4.45,'说明：本图展示动态闭环应保存的记录字段和判断顺序，并不表示四轮训练误差已经连续下降。真实运行时，每个版本均应对应数据版本、模型参数、误差指标、推荐站点清单和优化日志。','note');save('fig-urbanev-16-dynamic-error.tex',b);
console.log('Updated nine diagram sources.');
