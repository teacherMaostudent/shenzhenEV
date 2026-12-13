const {createApp, ref, computed, onMounted, onUnmounted} = Vue;
async function request(path, options) {
  const response = await fetch(`/api${path}`, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.message || `请求失败：${response.status}`);
  }
  return response;
}
const parameters = row => (typeof row.parameters === 'string' ? JSON.parse(row.parameters) : row.parameters) || {};
const statusNames = {QUEUED:'排队中', RUNNING:'运行中', SUCCEEDED:'已完成', FAILED:'失败', INTERRUPTED:'已中断', CANCELLED:'已取消'};
const dateLabel = value => value ? String(value).replace('T',' ').slice(0,19) : '时间未知';
const resultNames = {
  'direct-fusion':'直接融合预测', 'direct-weekly-siting':'直接周预测选址', 'distance-audit':'站距核查',
  'full-validation':'完整验证', 'graph-gru-auto12':'图-GRU 自动调参（12 组）', 'graph-gru-rolling':'图-GRU 滚动复评',
  'layout-calibrated-wma':'布局校准 WMA', 'lead-band-wma':'分预测步长 WMA', 'main-case-phase-wma':'主案例同相位 WMA',
  'observed-wma-siting':'实测数据 WMA 选址', 'reconstruction':'结果重建', 'spatial-validation':'空间验证',
  'validation-wma-fine':'验证集 WMA 精调', 'validation-wma-siting':'验证集 WMA 选址',
  'weekly-residual-wma':'周残差 WMA', 'weekly-residual-wma-decay':'周残差 WMA（衰减）',
  'weekly-residual-wma-grouped':'周残差 WMA（分组）', 'weekly-residual-wma-sensitivity':'周残差 WMA（敏感性分析）',
  'weekly-total-wma':'周总量 WMA', 'wma-demand-scenarios':'WMA 需求情景'
};
const fileNames = {
  'manifest.json':'实验清单', 'summary.json':'实验摘要', 'parameters.json':'参数快照', 'tuning_report.json':'调参报告',
  'weekly_metrics.csv':'逐周指标', 'pooled_metrics.csv':'汇总指标', 'weekly_totals.csv':'周电量',
  'comparison.csv':'方案对照', 'plan_ranking.csv':'方案排行', 'topsis_preferences.csv':'TOPSIS 偏好对照',
  'recommended_sites.csv':'推荐站点', 'selected_sites.csv':'入选站点', 'metrics.csv':'空间基准指标',
  'fold_metrics.csv':'分折指标', 'paired_contrasts.csv':'配对指标对照', 'per-station-throughput.csv':'逐站吞吐量',
  'thesis.pdf':'编译后的论文 PDF', 'thesis-figures-and-tables.zip':'全部图表源文件包',
  'thesis-chart-catalog.json':'图表来源清单', 'thesis-delivery-preview.pdf':'交付预览 PDF',
  'thesis-delivery.zip':'交付源文件包', 'thesis-delivery-source.json':'交付来源清单', 'thesis-impact.json':'稿件影响清单',
  'reviewed-thesis.pdf':'纳入后的论文 PDF', 'adoption-audit.json':'主稿纳入审核记录',
  'previous.tex':'修改前备份', 'updated.tex':'写入版本', 'rollback-audit.json':'主稿回滚记录'
};
const fileLabel = file => {
  const name = file.split('/').at(-1);
  return fileNames[name] ? `${fileNames[name]}（${file}）` : file;
};
createApp({setup() {
  const navigation=[
    {title:'总览',items:[['dashboard','工作台首页']]},
    {title:'实验',items:[['workflow','实验流程'],['new-run','新建实验'],['run-history','运行历史'],['batches','实验批次']]},
    {title:'数据',items:[['data-cleaning','数据导入与清洗'],['data-versions','数据版本'],['imported-history','导入记录']]},
    {title:'成果',items:[['reports','结果分析'],['templates','分析模板'],['thesis-figures','论文与图表']]}
  ];
  const routes=new Set([...navigation.flatMap(group=>group.items.map(([id])=>id)), 'main-case-csv']);
  const route=()=>routes.has(location.hash.slice(1)) ? location.hash.slice(1) : 'dashboard';
  const view=ref(route());
  const thesisStage=ref('reproduce');
  async function activateView(){
    view.value=route();
    await Vue.nextTick();
    const heading=document.querySelector(`#${view.value} h2`);
    heading?.setAttribute('tabindex','-1');
    heading?.focus({preventScroll:true});
    window.scrollTo(0,0);
  }
  function navigate(id){
    if(location.hash!==`#${id}`)window.history.pushState(null,'',`#${id}`);
    return activateView();
  }
  function versionName(version){
    if(version.label?.trim() && !/^[?\uFF1F\uFFFD\s]+$/.test(version.label))return version.label;
    const profile=version.profile || version.quality?.profile || 'hourly';
    return `${profileNames[profile] || '数据版本'}（历史版本）`;
  }

  const tasks=ref({}), runs=ref([]), kind=ref('graph-gru'), parent=ref(''), values=ref({}), error=ref(''), busy=ref(false);
  const detailsDialog=ref(null), selected=ref(null), files=ref([]), log=ref(''), selectedFile=ref(''), detailsError=ref('');
  let detailsId='', detailsVersion=0;
  const task=computed(()=>tasks.value[kind.value]);
  const kindLabel = type => type === 'thesis-figures' ? '论文绘图' : tasks.value[type]?.title || type;
  const figureInputs=ref([]), figureInputError=ref(''), figureBusy=ref(''), figureErrors=ref({});
  const batchId=ref(''), batchName=ref(''), batchInfo=ref(null), batchBusy=ref(false), batchError=ref('');
  const batchQuery=ref(''), batchCatalog=ref(null), batchRunKind=ref(''), batchRunStatus=ref(''), batchRunQuery=ref('');
  const batches=computed(()=>batchCatalog.value?.items||[]);
  const knownBatches=new Map();
  const pageCount=page=>Math.max(1,Math.ceil(page.total/page.size));
  const queryString=(page,filters={})=>new URLSearchParams({page,...filters});
  let batchListRequest=0, batchRunRequest=0, requestedBatchRunPage=1;
  const actionBusy=ref(false);
  const dashboardRuns=computed(()=>runs.value.slice(0,5));
  const workflowSteps=[
    {kind:'graph-gru',title:'图-GRU 训练',description:'选择通过质量检查的小时或规划数据。正式校准不接受冒烟训练。',action:'配置训练'},
    {kind:'phase-wma',title:'同小时 WMA 校准',description:'选择成功的完整图-GRU 训练，读取预测数组和训练清单。',action:'配置校准'},
    {kind:'publish',title:'168 小时预测发布',description:'主链使用成功的校准结果及训练检查点；独立运行可使用归档输入。',action:'配置预测'},
    {kind:'siting',title:'深圳候选点选址',description:'在 302 个模型生成的候选点上搜索布局并配置模型桩数；结果用于方案比选，点位仍需现场核查。',action:'配置选址'}
  ];
  const standaloneTasks=[
    {kind:'capacity',title:'单桩容量情景分析',description:'按站点 5 分钟实测充电量估算单桩日吞吐量。'},
    {kind:'spatial',title:'空间基准对照',description:'用历史周构造规划需求，与最后一周独立评估对照。'},
    {kind:'residual-wma',title:'残差 WMA 评估',description:'独立评估残差 WMA 的调参和测试周表现。'}
  ];
  const selectedBatch=computed(()=>selected.value ? parameters(selected.value).batchId||'' : '');
  const retryOf=computed(()=>selected.value ? parameters(selected.value).retryOf||'' : '');
  const canRetry=computed(()=>selected.value && ['FAILED','INTERRUPTED','CANCELLED'].includes(selected.value.status) &&
    (tasks.value[selected.value.kind] || selected.value.kind==='thesis-figures'));
  const batchLabel=id=>knownBatches.get(id)||id.slice(0,8);
  async function loadBatches(page=1){
    const version=++batchListRequest;
    try{
      const result=await (await request(`/batches/page?${queryString(page,{q:batchQuery.value})}`)).json();
      if(version!==batchListRequest)return;
      for(const row of result.items)knownBatches.set(row.id,row.label);
      batchCatalog.value=result;
    }catch(e){if(version===batchListRequest)batchError.value=e.message;}
  }
  async function loadBatch(page=requestedBatchRunPage){
    requestedBatchRunPage=page;
    const version=++batchRunRequest;
    const id=batchId.value;
    if(!id){batchInfo.value=null;return;}
    const filters={kind:batchRunKind.value,status:batchRunStatus.value,q:batchRunQuery.value};
    try{
      const report=await (await request(`/batches/${id}/runs?${queryString(page,filters)}`)).json();
      if(version===batchRunRequest){batchInfo.value=report;requestedBatchRunPage=report.runs.page;}
    }catch(e){if(version===batchRunRequest)batchError.value=e.message;}
  }
  function selectBatch(id){
    batchId.value=id;batchInfo.value=null;batchError.value='';
    batchRunKind.value='';batchRunStatus.value='';batchRunQuery.value='';return loadBatch(1);
  }
  async function createBatch(){
    batchBusy.value=true;batchError.value='';
    try{
      const row=await (await request('/batches',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({label:batchName.value})})).json();
      knownBatches.set(row.id,row.label);batchName.value='';batchQuery.value='';
      await Promise.all([loadBatches(1),selectBatch(row.id)]);
    }catch(e){batchError.value=e.message;}finally{batchBusy.value=false;}
  }
  async function changeRun(action){
    if(!selected.value || actionBusy.value)return;
    const id=selected.value.id;
    if(action==='cancel' && !window.confirm('取消此任务？已写入的日志和文件会保留。'))return;
    actionBusy.value=true;detailsError.value='';
    try{
      const result=await (await request(`/runs/${id}/${action}`,{method:'POST'})).json();
      if(action==='retry' && detailsId===id && detailsDialog.value?.open)openDetails(result.id);
      await Promise.all([load(),loadBatch(),loadRunHistory(),details()]);
    }catch(e){if(detailsId===id)detailsError.value=e.message;else handle(e);}
    finally{actionBusy.value=false;}
  }
  async function loadFigureInputs(){
    try { figureInputs.value=await (await request('/thesis-figures/inputs')).json(); }
    catch(e){figureInputError.value=e.message;}
  }
  function submitFigures(event){
    const body=new FormData(event.currentTarget);
    if(batchId.value)body.set('batchId',batchId.value);
    return startFigures('csv','/thesis-figures',body);
  }
  function submitFullThesis(){
    return startFigures('full','/thesis-figures/full',JSON.stringify({batchId:batchId.value||null}),{'Content-Type':'application/json'});
  }
  async function startFigures(mode, path, body, headers){
    if(figureBusy.value)return;
    figureBusy.value=mode;
    figureErrors.value[mode]='';
    try {
      const {id}=await (await request(path,{method:'POST',body,headers})).json();
      openDetails(id);
      await Promise.all([load(),showRecentRun(id)]);
    } catch(e){figureErrors.value[mode]=e.message;} finally{figureBusy.value='';}
  }
  const statusLabel = status => statusNames[status] || status;
  const thesisRunTitles={full:'生成完整论文',delivery:'论文图表交付预览',adoption:'论文图表纳入主稿',rollback:'论文主稿回滚'};
  const runTitle=run=>run.kind==='thesis-figures' ?
    (thesisRunTitles[parameters(run).mode] || '重绘主案例图') : kindLabel(run.kind);
  const runLabel=run=>`${runTitle(run)} · ${dateLabel(run.created_at)} · ${statusLabel(run.status)} · ${run.id.slice(0,8)}`;
  const runsById = computed(()=>new Map(runs.value.map(run=>[run.id,run])));
  function resultLabel(row, source) {
    const path=row.relative_path;
    const [folder]=path.split('/');
    const parts=folder.match(/^(.+?)-(\d{4})(\d{2})(\d{2})(?:-(\d{2})(\d{2})(\d{2}))?(?:-|$)/);
    const run=folder==='workbench' ? path.split('/').map(part=>runsById.value.get(part)).find(Boolean) : null;
    if(run)return `${source} · ${runLabel(run)}`;
    const type=parts?.[1];
    const title=type ? resultNames[type] || tasks.value[type]?.title || '实验结果' : '实验结果';
    const time=parts ? `${parts[2]}-${parts[3]}-${parts[4]}${parts[5] ? ` ${parts[5]}:${parts[6]}:${parts[7]}` : ''}` : dateLabel(row.imported_at);
    return `${source} · ${title} · ${time}（${path}）`;
  }
  const analysisResultLabel = row => resultLabel(row,row.origin==='web' ? '网页' : row.origin==='script' ? '脚本' : '已入库');
  const archiveLabel = row => resultLabel(row,'归档');
  const historyKind=ref(''), historyStatus=ref(''), historyBatch=ref(''), historyQuery=ref('');
  const historyRunId=ref(''), historyPage=ref(null), historyError=ref('');
  let historyRequest=0, requestedHistoryPage=1;
  const historyKinds=computed(()=>[...new Set([...Object.keys(tasks.value),'thesis-figures',...runs.value.map(run=>run.kind)])]);
  const historyStatuses=Object.keys(statusNames);
  const filteredRuns=computed(()=>historyPage.value?.items||[]);
  async function loadRunHistory(page=requestedHistoryPage){
    requestedHistoryPage=page;
    const version=++historyRequest;
    const filters={kind:historyKind.value,status:historyStatus.value,batchId:historyBatch.value,q:historyQuery.value};
    try{
      const result=await (await request(`/runs/page?${queryString(page,filters)}`)).json();
      if(version!==historyRequest)return;
      historyPage.value=result;requestedHistoryPage=result.page;historyError.value='';
      if(!result.items.some(run=>run.id===historyRunId.value))historyRunId.value='';
    }catch(e){if(version===historyRequest)historyError.value=e.message;}
  }
  function changeHistoryKind(){historyRunId.value='';return loadRunHistory(1);}
  function showRecentRun(id){
    historyKind.value='';historyStatus.value='';historyBatch.value='';historyQuery.value='';
    historyRunId.value=id;return loadRunHistory(1);
  }
  function reuseHistory(run){reuse(run);navigate('new-run');}
  const pinnedParent=ref(null), downstream=ref([]);
  const dataVersions=ref([]), versionId=ref(''), qualityReport=ref(null), versionError=ref('');
  const profileNames={hourly:'小时需求与图矩阵',planning:'空间基准与选址',capacity:'站点 5 分钟容量'};
  const supportsVersion=computed(()=>Boolean(tasks.value[kind.value]));
  const matchesProfile=profile=>kind.value==='capacity' ? profile==='capacity' : ['spatial','siting'].includes(kind.value) ? profile==='planning' : profile!=='capacity';
  const inheritedVersion=computed(()=>{
    const saved=parameters(eligibleParents.value.find(run=>run.id===parent.value)||{});
    return saved.dataVersion && matchesProfile(saved.dataProfile||'hourly') ? saved.dataVersion : '';
  });
  const validVersions=computed(()=>dataVersions.value.filter(version=>version.valid && matchesProfile(version.profile)));
  const visibleVersion=computed({get:()=>{
    const known=dataVersions.value.find(version=>version.id===versionId.value);
    return known && !matchesProfile(known.profile) ? '' : versionId.value;
  },set:value=>{versionId.value=value;}});
  const selectedVersion=computed(()=>selected.value ? parameters(selected.value).dataVersion : '');
  async function loadVersions(){
    try {dataVersions.value=await (await request('/data-versions')).json();} catch(e){versionError.value=e.message;}
  }
  async function inspectVersion(id, fromDialog=false, fromForm=false){
    try {
      qualityReport.value=await (await request(`/data-versions/${encodeURIComponent(id)}`)).json();
      if(fromDialog)detailsDialog.value.close();
      if(fromDialog || fromForm)await navigate('data-versions');
    }catch(e){if(fromDialog)detailsError.value=e.message;else if(fromForm)error.value=e.message;else versionError.value=e.message;}
  }
  const eligibleParents=computed(()=>{
    const candidates=runs.value.filter(r=>r.kind===task.value?.parentKind && r.status==='SUCCEEDED' && (r.kind!=='graph-gru'||parameters(r)?.values?.smoke===0));
    const pinned=pinnedParent.value;
    return pinned && pinned.kind===task.value?.parentKind && !candidates.some(run=>run.id===pinned.id) ? [pinned,...candidates] : candidates;
  });
  const nextKind=computed(()=>{
    const run=selected.value;
    if(run?.status!=='SUCCEEDED' || (run.kind==='graph-gru' && parameters(run).values?.smoke!==0))return '';
    return Object.keys(tasks.value).find(type=>tasks.value[type].parentKind===run.kind)||'';
  });
  const selectedUpstream=computed(()=>selected.value ? parameters(selected.value).upstreamArtifacts||[] : []);
  const upstreamFingerprints=computed(()=>Object.entries(selected.value ? parameters(selected.value).upstreamFingerprints||{} : {}));
  async function prepareNext(){
    const run=selected.value, type=nextKind.value;
    if(!type || !run)return;
    kind.value=type;defaults();pinnedParent.value=run;parent.value=run.id;error.value='';
    if(parameters(run).batchId)selectBatch(parameters(run).batchId);
    detailsDialog.value.close();
    await navigate('new-run');
    document.querySelector('#new-run select')?.focus({preventScroll:true});
  }
  const choices={
    autoTune:{title:'训练方式',options:['运行当前配置','自动调参并训练最终模型']},
    optimizer:{title:'优化器',options:['Adam','AdamW','RMSprop']},
    ensembleMode:{title:'检查点集成方式',options:['全部检查点等权','手动设置三个检查点权重（按种子顺序）']},
    comparePreferences:{title:'同一方案集比较 TOPSIS 偏好',options:['只用当前表单权重','比较基准、覆盖优先、距离优先和成本优先']},
    branch:{title:'历史分支（窗口取自校准任务）',options:['日同钟点 WMA','周同相位 WMA','近期水平 WMA','日同钟点 SMA','周同相位 SMA']},
    scheme:{title:'权重方案',options:['全程统一','按预测时段分段']},
    demand:{title:'选址需求口径',options:['分别用两种预测做对照','融合预测','纯图-GRU 预测']}
  };
  const capacityRun=ref(''), capacityPercentile=ref(''), capacityOptions=ref({});
  const capacityRuns=computed(()=>runs.value.filter(r=>r.kind==='capacity' && r.status==='SUCCEEDED'));
  async function loadCapacity(preselected='') {
    const source=capacityRun.value;
    capacityPercentile.value='';capacityOptions.value={};
    if(!source)return;
    try {
      const options=await (await request(`/capacity/${source}/percentiles`)).json();
      if(source!==capacityRun.value)return;
      capacityOptions.value=options;
      if(Object.hasOwn(options,preselected))capacityPercentile.value=preselected;
    } catch(e){if(source===capacityRun.value)handle(e);}
  }
  function prepareTask(type){
    if(!tasks.value[type])return;
    kind.value=type;parent.value='';pinnedParent.value=null;defaults();
    error.value='';return navigate('new-run');
  }
  function defaults(){parent.value='';pinnedParent.value=null;capacityRun.value='';capacityPercentile.value='';capacityOptions.value={};values.value=Object.fromEntries(Object.entries(task.value?.fields||{}).map(([k,f])=>[k,f.initial]));}
  function reuse(run){kind.value=run.kind;defaults();const saved=parameters(run);Object.assign(values.value,saved.values);parent.value=run.parent_id||'';if(saved.dataVersion)versionId.value=saved.dataVersion;
    if(saved.capacityInput){capacityRun.value=saved.capacityInput.runId;loadCapacity(saved.capacityInput.percentile);}}
  async function load(){runs.value=await (await request('/runs')).json();}
  const acceptance=ref(null), reviewName=ref(''), reviewNotes=ref(''), acceptanceBusy=ref(false), acceptanceError=ref('');
  async function acceptRun(){
    if(acceptanceBusy.value || !selected.value)return;
    const form=detailsDialog.value?.querySelector('.acceptance-controls form');
    if(!form || !form.reportValidity())return;
    const id=selected.value.id;
    if(!window.confirm('确认验收并保存本次运行的归档 ZIP？验收记录提交后不可修改。'))return;
    acceptanceBusy.value=true;acceptanceError.value='';
    try{
      const decision=await (await request(`/runs/${id}/acceptance`,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({reviewer:reviewName.value,notes:reviewNotes.value})})).json();
      if(detailsId===id){
        acceptance.value=decision;
        await Vue.nextTick();
        if(detailsId===id && detailsDialog.value?.open)detailsDialog.value.querySelector('#run-archive-title')?.focus();
      }
    }catch(e){if(detailsId===id)acceptanceError.value=e.message;}
    finally{acceptanceBusy.value=false;}
  }
  async function submitDelivery(label){
    if(acceptanceBusy.value || !selected.value)return;
    const runId=selected.value.id;
    acceptanceBusy.value=true;acceptanceError.value='';
    try{
      const {id}=await (await request('/thesis-delivery',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({runId,label,batchId:parameters(selected.value).batchId||null})})).json();
      if(detailsId===runId)openDetails(id);
    }catch(e){if(detailsId===runId)acceptanceError.value=e.message;}
    finally{acceptanceBusy.value=false;}
  }
  const thesisPreview=computed(()=>selected.value?.status==='SUCCEEDED' && parameters(selected.value).mode==='delivery');
  const impactChecklist=ref(null), impactError=ref(''), impactLoading=ref(false);
  const impactFile='artifacts/thesis-impact.json';
  let impactRun='';
  async function loadImpact(id){
    if(impactRun===id)return;
    impactRun=id;impactLoading.value=true;
    try{
      const checklist=await (await request(`/runs/${encodeURIComponent(id)}/file?name=${encodeURIComponent(impactFile)}`)).json();
      if(detailsId===id && impactRun===id)impactChecklist.value=checklist;
    }catch(e){if(detailsId===id && impactRun===id)impactError.value=e.message;}
    finally{if(detailsId===id && impactRun===id)impactLoading.value=false;}
  }
  const thesisAdoption=computed(()=>selected.value?.status==='SUCCEEDED' && parameters(selected.value).mode==='adoption');
  async function changeThesis(){
    if(acceptanceBusy.value || !(thesisPreview.value || thesisAdoption.value))return;
    const form=detailsDialog.value?.querySelector('.acceptance-controls form');
    if(!form || !form.reportValidity())return;
    const id=selected.value.id;
    const rollback=thesisAdoption.value;
    const message=rollback ? '确认回滚？编译通过后将恢复本次纳入前的主稿文件，并备份当前版本。' :
      '确认审核通过？编译通过后将更新正式主稿中的对应图表，并保留修改前备份。';
    if(!window.confirm(message))return;
    acceptanceBusy.value=true;acceptanceError.value='';
    try{
      const action=rollback ? 'rollback-thesis' : 'adopt-thesis';
      const result=await (await request(`/runs/${id}/${action}`,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({reviewer:reviewName.value,notes:reviewNotes.value})})).json();
      if(detailsId===id)openDetails(result.id);
    }catch(e){if(detailsId===id)acceptanceError.value=e.message;}
    finally{acceptanceBusy.value=false;}
  }
  const runResult=ref(null), runResultLoading=ref(false);
  const peerPage=ref(null), peerLoading=ref(false), peerError=ref(''), peerId=ref('');
  const peerRun=ref(null), peerResult=ref(null), comparisonLoading=ref(false), comparisonError=ref('');
  let resultRun='', peerPageRequest=0, comparisonRequest=0;
  const peerOptions=computed(()=>peerPage.value?.items.filter(row=>row.id!==selected.value?.id)||[]);
  const canCompareRun=computed(()=>selected.value?.status==='SUCCEEDED' && Boolean(runResultSpecs[selected.value.kind]?.metrics));
  const comparisonResults=computed(()=>compareRunResults(runResult.value,peerResult.value));
  const comparisonNotes=computed(()=>runComparisonNotes(runResult.value,peerResult.value));
  function parameterLabel(row,key){return choices[key]?.title || tasks.value[row.kind]?.fields?.[key]?.title || key;}
  function parameterValue(key,value){return choices[key]?.options[value] ?? value;}
  const comparisonParameters=computed(()=>{
    if(!selected.value || !peerRun.value)return [];
    const [current,baseline]=[selected.value,peerRun.value];
    const [left,right]=[parameters(current),parameters(baseline)];
    const row=(label,current,baseline)=>({label,current:resultValue(current),baseline:resultValue(baseline),changed:JSON.stringify(current??null)!==JSON.stringify(baseline??null)});
    const inputs=[row('数据版本',left.dataVersion,right.dataVersion),row('上游运行',current.parent_id,baseline.parent_id),row('容量来源',left.capacityInput,right.capacityInput)];
    const [a,b]=[runResult.value?.context||{},peerResult.value?.context||{}];
    for(const key of new Set([...Object.keys(a),...Object.keys(b)]))inputs.push(row(resultColumn(key),a[key],b[key]));
    const [x,y]=[left.values||{},right.values||{}];
    return [...inputs.filter(item=>item.current!=='—'||item.baseline!=='—'),
      ...[...new Set([...Object.keys(x),...Object.keys(y)])].map(key=>row(parameterLabel(current,key),parameterValue(key,x[key]),parameterValue(key,y[key])))];
  });
  async function readCurrentResult(run,list){
    if(run.status!=='SUCCEEDED' || resultRun===run.id || !runResultSpecs[run.kind])return;
    resultRun=run.id;runResultLoading.value=true;
    const report=await loadRunResult(run,list);
    if(detailsId===run.id && resultRun===run.id && detailsDialog.value?.open){
      runResult.value=report;runResultLoading.value=false;
    }
  }
  async function loadPeers(page=1){
    if(!canCompareRun.value)return;
    const {id,kind}=selected.value;
    const version=++peerPageRequest;
    peerLoading.value=true;peerError.value='';
    try{
      const result=await (await request(`/runs/page?${queryString(page,{kind,status:'SUCCEEDED'})}`)).json();
      if(version===peerPageRequest && detailsId===id)peerPage.value=result;
    }catch(e){if(version===peerPageRequest)peerError.value=e.message;}
    finally{if(version===peerPageRequest)peerLoading.value=false;}
  }
  async function selectPeer(){
    const version=++comparisonRequest;
    const id=peerId.value;
    peerRun.value=null;peerResult.value=null;comparisonError.value='';comparisonLoading.value=Boolean(id);
    if(!id)return;
    try{
      const path=`/runs/${encodeURIComponent(id)}`;
      const [row,list]=await Promise.all([request(path).then(r=>r.json()),request(path+'/files').then(r=>r.json())]);
      if(row.id===detailsId || row.kind!==selected.value?.kind || row.status!=='SUCCEEDED')throw new Error('请选择另一条同类型的已完成运行');
      const report=await loadRunResult(row,list);
      if(version===comparisonRequest){peerRun.value=row;peerResult.value=report;}
    }catch(e){if(version===comparisonRequest)comparisonError.value=e.message;}
    finally{if(version===comparisonRequest)comparisonLoading.value=false;}
  }
  async function details(){
    if(!detailsDialog.value?.open)return;
    const version=++detailsVersion;
    const path=`/runs/${encodeURIComponent(detailsId)}`;
    try {
      const [row, list, text, children, review]=await Promise.all([request(path).then(r=>r.json()), request(path+'/files').then(r=>r.json()),request(path+'/log').then(r=>r.text()),request(path+'/children').then(r=>r.json()),request(path+'/acceptance').then(r=>r.json())]);
      if(version!==detailsVersion || !detailsDialog.value?.open)return;
      selected.value=row;files.value=list;log.value=text;downstream.value=children;detailsError.value='';
      if(!acceptance.value?.accepted)acceptance.value=review;
      if(!list.includes(selectedFile.value))selectedFile.value='';
      if(thesisPreview.value && list.includes(impactFile))loadImpact(row.id);
      readCurrentResult(row,list);
    } catch(e){if(version===detailsVersion && detailsDialog.value?.open)detailsError.value=e.message;}
  }
  const handle=e=>{error.value=e.message;};
  function openDetails(value){
    if(!value)return;
    detailsId=value;selected.value=null;files.value=[];downstream.value=[];log.value='';selectedFile.value='';detailsError.value='';
    resultRun='';runResult.value=null;runResultLoading.value=false;
    peerPageRequest++;comparisonRequest++;
    peerPage.value=null;peerId.value='';peerLoading.value=false;peerError.value='';
    peerRun.value=null;peerResult.value=null;comparisonLoading.value=false;comparisonError.value='';
    impactRun='';impactChecklist.value=null;impactError.value='';impactLoading.value=false;
    acceptance.value=null;reviewName.value='';reviewNotes.value='';acceptanceError.value='';
    if(!detailsDialog.value.open)detailsDialog.value.showModal();
    details();
  }
  async function submit(){
    busy.value=true;error.value='';
    try{
      const evidence=kind.value==='siting' && capacityRun.value ? {capacityRun:capacityRun.value,capacityPercentile:capacityPercentile.value} : {};
      const dataVersion=supportsVersion.value ? inheritedVersion.value||visibleVersion.value : null;
      if(supportsVersion.value && !dataVersion)throw new Error('请先登记并选择通过质量检查的数据版本');
      const response=await request('/runs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:kind.value,values:values.value,parent:parent.value||null,dataVersion,batchId:batchId.value||null,...evidence})});
      const {id}=await response.json();
      await Promise.all([load(),showRecentRun(id)]);
      if(detailsDialog.value?.open)openDetails(id);
      else if(view.value==='new-run')await navigate('run-history');
    }catch(e){handle(e);}finally{busy.value=false;}
  }
  async function continueTuning(run){
    busy.value=true;error.value='';
    try{
      const file=encodeURIComponent('artifacts/tuning_report.json');
      const report=await (await request(`/runs/${run.id}/file?name=${file}`)).json();
      reuse(run);
      Object.assign(values.value,report.winner.values,{autoTune:1,smoke:0});
      await submit();
    }catch(e){handle(e);}finally{busy.value=false;}
  }
  const analysisResults=ref([]), analysisReport=ref(null), analysisBusy=ref(false), analysisError=ref('');
  const analysisForm=ref({resultId:'',baselineId:'',candidateModel:'',baselineModel:''});
  const baselineOptions=computed(()=>{
    const current=analysisResults.value.find(row=>row.id===analysisForm.value.resultId);
    if(!['graph-gru','phase-wma'].includes(current?.kind))return [];
    return analysisResults.value.filter(row=>row.id!==current.id && row.kind===current.kind);
  });
  const thesisSources=ref(null), thesisSourceError=ref('');
  async function loadThesisSources(){
    try{thesisSources.value=await (await request('/thesis-figures/sources')).json();}
    catch(e){thesisSourceError.value=e.message;}
  }
  const cleaning=ref({overview:{sources:[],scratch:{},records:[]},source:null,
    mode:'hourly',capacityPath:'',sourceError:'',busy:'',error:'',
    scan:null,clean:null,last:null,log:'',versionLabel:'',versionProfile:'hourly',registerBusy:false,registerError:'',registered:null,
    uploadBusy:false});
  const cleaningSource=computed(()=>
    (cleaning.value.overview.sources||[]).find(item=>item.key===cleaning.value.source)||null);
  const cleaningCanScan=computed(()=>Boolean(cleaningSource.value?.ready));
  const cleaningLocked=computed(()=>Boolean(cleaning.value.busy || cleaning.value.registerBusy || cleaning.value.uploadBusy));
  function resetCleaning(){
    Object.assign(cleaning.value,{scan:null,clean:null,registered:null,last:null,log:'',error:'',sourceError:'',registerError:'',versionLabel:''});
  }
  const cleaningProfileNames={hourly:'小时需求与图矩阵',planning:'空间基准与选址'};
  async function loadCleaning(){
    const value=cleaning.value;
    try{
      value.overview=await (await request('/data-cleaning')).json();
      if(value.source===null){
        const sources=value.overview.sources;
        value.source=sources.find(item=>item.default && item.ready)?.key||sources.find(item=>item.ready)?.key||'new-upload';
      }
    }catch(e){
      if(value.source===null)value.source='new-upload';
      value.error=e.message;
    }
  }
  function useAddedCleaningSource(row){
    const value=cleaning.value;
    value.overview.sources=[...value.overview.sources.filter(item=>item.key!==row.key),row];
    value.source=row.key;
    resetCleaning();
  }
  async function uploadCleaningData(form){
    const value=cleaning.value;
    if(cleaningLocked.value || value.source!=='new-upload')return;
    const body=new FormData(form);
    for(const key of ['zoneInformation','stationInformation'])if(!body.get(key)?.name)body.delete(key);
    value.uploadBusy=true;value.sourceError='';
    try{
      const saved=await (await request('/data-cleaning/uploads',{method:'POST',body})).json();
      useAddedCleaningSource({key:`upload:${saved.id}`,label:`上传的数据 ${saved.id.slice(0,8)}`,path:saved.path,ready:true});
      await loadCleaning();
    }catch(e){value.sourceError=e.message;}finally{value.uploadBusy=false;}
  }
  async function startCleaning(action){
    const value=cleaning.value;
    if(cleaningLocked.value || !cleaningCanScan.value)return;
    if(action==='clean' && (!value.scan?.id || !value.overview.scratch.ready))return;
    value.busy=action;value.error='';value.log='';
    value.clean=null;value.registered=null;value.registerError='';
    if(action==='scan')value.scan=null;
    try{
      const row=await (await request(`/data-cleaning/${action}`,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({source:value.source,scanId:value.scan?.id})})).json();
      value.last=row;
      if(row.status!=='SUCCEEDED')throw new Error(row.message||'处理失败');
      if(action==='scan'){value.scan=row;value.clean=null;}
      else{
        value.clean=row;
        if(!value.versionLabel)value.versionLabel=`深圳小时数据 · Spark 清洗 ${new Date().toISOString().slice(0,10)}`;
      }
      await loadCleaningLog(row.id);
      await loadCleaning();
    }catch(e){value.error=e.message;}finally{value.busy='';}
  }
  async function loadCleaningLog(id){
    try{cleaning.value.log=await (await request(`/data-cleaning/${id}/log`)).text();}catch{cleaning.value.log='';}
  }
  function downloadCleaning(name){
    const id=cleaning.value.clean?.id;
    if(!id)return;
    const target=name==='volume.csv' ? name : `cleaned/${name}`;
    location.href=`/api/data-cleaning/${id}/file?name=${encodeURIComponent(target)}`;
  }
  async function registerCleanedVersion(){
    const value=cleaning.value;
    const capacity=value.mode==='capacity';
    if(cleaningLocked.value || (!capacity && !value.clean?.id) || !value.versionLabel)return;
    value.registerBusy=true;value.registerError='';value.registered=null;
    try{
      const path=capacity ? '/data-cleaning/capacity/register' : `/data-cleaning/${value.clean.id}/register`;
      const row=await (await request(path,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({label:value.versionLabel,profile:value.versionProfile,source:capacity?value.capacityPath:undefined})})).json();
      value.registered=row;await loadVersions();
    }catch(e){value.registerError=e.message;}finally{value.registerBusy=false;}
  }
  function useVersion(row){
    const profile=row.quality?.profile;
    prepareTask(profile==='capacity'?'capacity':profile==='planning'?'spatial':'graph-gru');
    versionId.value=row.id;
  }

  const analysisColumns=computed(()=>[...new Set((analysisReport.value?.summary||[]).flatMap(row=>Object.keys(row)))]);
  const analysisLabels={candidate:'候选',reference:'对照',metric:'指标',split:'数据集',baseline:'基线值',value:'本次值',change:'变化量',change_pct:'变化 (%)',comparison_scope:'对照口径',pairs:'配对数',
    weeks_improved:'改善周数',weeks_total:'配对周数',seeds_improved:'改善种子数',seeds_total:'种子数',pairs:'配对数',worst_week:'退步最大周',worst_week_change:'该周变化',
    scenario:'情景',profile:'偏好',common_coverage:'共同情景覆盖代理',direction:'方向',groups:'组数',improved_groups:'改善组数',worst_group:'退步最大组',
    skipped_rows:'跳过行数',weight:'权重',group:'分组',improved:'是否改善',template_name:'模板',common_distance_km:'共同情景距离 (km)',grid_violation_kw:'电网超限 (kW)',
    budget_violation:'预算超额',minimum_spacing_km:'最小站距 (km)',cost:'成本',common_sites:'重合站点',union_sites:'站点并集',band:'预测步区间',weights_pct:'候选权重 (%)',
    percentile:'分位数',valid_stations:'有效站点数',daily_per_pile_kwh:'单桩日吞吐量 (kWh)',daily_per_station_kwh:'单站日吞吐量 (kWh)',
    method:'方法',seed:'随机种子',radius_km:'覆盖半径 (km)',coverage_rate:'覆盖率（比例）',global_weighted_distance_km:'全区加权距离 (km)',
    covered_weighted_distance_km:'已覆盖分区加权距离 (km)',max_distance_km:'最大距离 (km)'};
  const analysisCell=value=>value==null?'—':typeof value==='number'?Number(value.toFixed(5)).toString():value;
  const observedSiting=ref(null), observedSitingBusy=ref(false), observedSitingError=ref('');
  const percent=value=>value==null?'—':resultPercentFormat.format(Number(value));
  const number=value=>value==null?'—':resultNumberFormat.format(Number(value));
  // 万元金额保留两位小数，百分点变化保留两位小数，避免回放表出现无意义的小数位。
  const moneyFormat=new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  const pointFormat=new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  const money=value=>value==null?'—':moneyFormat.format(Number(value));
  const points=value=>value==null?'—':pointFormat.format(Number(value));
  async function loadObservedSiting(){
    observedSitingBusy.value=true;observedSitingError.value='';observedSiting.value=null;
    try{observedSiting.value=await (await request('/thesis-evidence/observed-siting')).json();}
    catch(e){observedSitingError.value=e.message;}finally{observedSitingBusy.value=false;}
  }
  async function loadAnalysisResults(){
    try{analysisResults.value=await (await request('/experiment-results')).json();}
    catch(e){analysisError.value=e.message;}
  }
  async function runAnalysis(){
    analysisBusy.value=true;analysisError.value='';analysisReport.value=null;
    try{
      const response=await request('/result-analysis',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(analysisForm.value)});
      analysisReport.value=await response.json();
    }catch(e){analysisError.value=e.message;}finally{analysisBusy.value=false;}
  }
  const templates=ref([]), templateForm=ref({name:'',resultId:'',table:'',groupBy:'',pairBy:'',baseline:'',weight:'',metrics:'',absoluteTolerance:'',relativeTolerance:''}), templateColumns=ref([]), templateTables=ref([]), templateMessage=ref('');
  const standards=ref([]), standardCode=ref(''), templateBusy=ref(false);
  const standard=computed(()=>standards.value.find(item=>item.code===standardCode.value));
  async function loadTemplates(){try{
    [templates.value,standards.value]=await Promise.all(['/analysis-templates','/analysis-templates/standards'].map(async path=>(await request(path)).json()));
  }catch(e){analysisError.value=e.message;}}
  function applyStandard(){
    const item=standard.value;
    const config=item?(typeof item.config==='string'?JSON.parse(item.config):item.config):{};
    const resultId=templateForm.value.resultId;
    templateForm.value={name:item?.name||'',resultId,table:config.table||'',groupBy:config.groupBy||'',pairBy:config.pairBy||'',baseline:config.baseline||'',weight:config.weight||'',metrics:(config.metrics||[]).map((m,i)=>`${m},${config.directions[i]}`).join('\n'),absoluteTolerance:config.absoluteTolerance??'',relativeTolerance:config.relativeTolerance??''};
    templateMessage.value='';
    loadTemplateColumns();
  }
  async function loadTemplateTables(){
    templateTables.value=[];templateColumns.value=[];
    const resultId=templateForm.value.resultId;
    if(!resultId)return;
    try{
      const {tables}=await (await request(`/analysis-templates/${encodeURIComponent(resultId)}/columns`)).json();
      if(resultId!==templateForm.value.resultId)return;
      templateTables.value=tables;
      await loadTemplateColumns();
    }catch(e){analysisError.value=e.message;}
  }
  async function loadTemplateColumns(){
    templateColumns.value=[];
    if(!templateForm.value.resultId||!templateForm.value.table)return;
    const {resultId,table}=templateForm.value;
    try{
      const {columns}=await (await request(`/analysis-templates/columns?resultId=${encodeURIComponent(resultId)}&table=${encodeURIComponent(table)}`)).json();
      if(resultId===templateForm.value.resultId&&table===templateForm.value.table)templateColumns.value=columns;
    }catch(e){analysisError.value=e.message;}
  }
  function fillTemplateMetrics(){
    templateForm.value.metrics=templateColumns.value.filter(c=>!['model','split','seed','trial','stage','profile'].includes(c)).slice(0,4).map(c=>`${c},lower`).join('\n');
  }
  async function saveTemplate(){
    templateMessage.value='';analysisError.value='';
    const resultId=templateForm.value.resultId;
    const lines=templateForm.value.metrics.split('\n').map(line=>line.split(',')).filter(pair=>pair[0]?.trim());
    const body={name:templateForm.value.name||'通用模板',config:{table:templateForm.value.table,groupBy:templateForm.value.groupBy,
      baseline:templateForm.value.baseline||null,weight:templateForm.value.weight||null,pairBy:templateForm.value.pairBy||null,
      metrics:lines.map(pair=>pair[0].trim()),directions:lines.map(pair=>(pair[1]||'lower').trim()),
      absoluteTolerance:templateForm.value.absoluteTolerance===''?null:Number(templateForm.value.absoluteTolerance),
      relativeTolerance:templateForm.value.relativeTolerance===''?null:Number(templateForm.value.relativeTolerance)}};
    if(resultId){
      const required=[...body.config.groupBy.split('+'),...(body.config.pairBy||'').split('+'),body.config.weight,...body.config.metrics].map(key=>key?.trim()).filter(Boolean);
      const missing=required.filter(key=>!templateColumns.value.includes(key));
      if(missing.length){templateMessage.value=`示例结果缺少列：${missing.join('、')}。请选择兼容结果或调整模板。`;return;}
    }
    templateBusy.value=true;
    try{
      const response=await request('/analysis-templates',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      const created=await response.json();
      templateMessage.value='模板已保存到 MySQL；匹配结果将自动分析。';
      await loadTemplates();
      if(resultId){
        analysisReport.value=await (await request(`/analysis-templates/${created.id}/run`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({resultId})})).json();
        templateMessage.value='模板已保存，示例报告见「结果分析」。';
      }
    }catch(e){analysisError.value=e.message;}finally{templateBusy.value=false;}
  }
  async function runTemplate(template){
    if(!analysisForm.value.resultId){analysisError.value='请先在「结果分析」选择本次实验';return;}
    try{analysisReport.value=await (await request(`/analysis-templates/${template.id}/run`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({resultId:analysisForm.value.resultId})})).json();}
    catch(e){analysisError.value=e.message;}
  }
  const history=ref({archives:[],datasets:[]}), archivePath=ref(''), datasetId=ref(''), templateId=ref('');
  const savedTemplate=computed(()=>templates.value.find(template=>template.id===templateId.value));
  const detailParameters=computed(()=>{
    if(!selected.value)return [];
    return Object.entries(parameters(selected.value).values || {}).map(([key,value])=>[
      parameterLabel(selected.value,key),parameterValue(key,value)
    ]);
  });
  async function loadHistory(){try{history.value=await (await request('/history')).json();}catch(e){handle(e);}}
  let timer, polling=false;
  onMounted(async()=>{window.addEventListener('hashchange',activateView);loadFigureInputs();loadThesisSources();loadVersions();loadBatches();loadCleaning();try{tasks.value=await (await request('/tasks')).json();defaults();await Promise.all([load(),loadRunHistory()]);await loadHistory();await loadAnalysisResults();await loadTemplates();}catch(e){handle(e);}
    timer=setInterval(async()=>{if(polling)return;polling=true;try{await Promise.all([load(),details(),loadBatch(),loadRunHistory()]);}catch(e){handle(e);}finally{polling=false;}},2500);
  });
  onUnmounted(()=>{clearInterval(timer);window.removeEventListener('hashchange',activateView);});
  return {navigation,view,navigate,thesisStage,workflowSteps,standaloneTasks,prepareTask,dashboardRuns,versionName,batches,batchId,batchName,batchInfo,batchBusy,batchError,selectBatch,createBatch,batchLabel,selectedBatch,retryOf,canRetry,changeRun,actionBusy,statusLabel,dataVersions,versionId,visibleVersion,profileNames,qualityReport,versionError,supportsVersion,inheritedVersion,validVersions,selectedVersion,inspectVersion,figureInputs,figureInputError,figureBusy,figureErrors,submitFigures,submitFullThesis,historyKind,historyKinds,filteredRuns,historyRunId,changeHistoryKind,reuseHistory,tasks,runs,kind,parent,values,error,busy,selected,files,log,task,eligibleParents,choices,defaults,submit,continueTuning,history,loadHistory,
    batchQuery,batchCatalog,batchRunKind,batchRunStatus,batchRunQuery,loadBatches,loadBatch,pageCount,
    historyStatus,historyBatch,historyQuery,historyPage,historyError,historyStatuses,loadRunHistory,
    nextKind,prepareNext,selectedUpstream,upstreamFingerprints,downstream,detailsDialog,openDetails,detailsError,detailParameters,selectedFile,fileLabel,kindLabel,runTitle,runLabel,dateLabel,analysisResultLabel,archiveLabel,archivePath,datasetId,templateId,savedTemplate,
    runResult,runResultLoading,resultColumn,resultValue,artifactUrl,canCompareRun,loadPeers,peerPage,peerOptions,peerLoading,peerError,peerId,
    selectPeer,peerRun,peerResult,comparisonLoading,comparisonError,comparisonParameters,comparisonResults,comparisonNotes,
    acceptance,reviewName,reviewNotes,acceptanceBusy,acceptanceError,acceptRun,submitDelivery,thesisPreview,thesisAdoption,changeThesis,impactChecklist,impactError,impactLoading,
    analysisResults,analysisReport,analysisBusy,analysisError,analysisForm,baselineOptions,thesisSources,thesisSourceError,analysisColumns,analysisLabels,analysisCell,loadAnalysisResults,runAnalysis,
    observedSiting,observedSitingBusy,observedSitingError,loadObservedSiting,percent,number,money,points,
    standards,standardCode,standard,applyStandard,templateBusy,templates,templateForm,templateColumns,templateTables,templateMessage,loadTemplates,loadTemplateTables,loadTemplateColumns,fillTemplateMetrics,saveTemplate,runTemplate,
    capacityRun,capacityRuns,capacityPercentile,capacityOptions,loadCapacity,selectedCapacity:computed(()=>selected.value ? parameters(selected.value)?.capacityInput : null),
    cleaning,cleaningSource,cleaningCanScan,cleaningLocked,resetCleaning,cleaningProfileNames,loadCleaning,uploadCleaningData,startCleaning,downloadCleaning,registerCleanedVersion,useVersion};
}}).mount('#app');
