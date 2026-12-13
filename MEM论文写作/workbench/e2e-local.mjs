// Exercise the real local Vue page against Spring Boot and MySQL. Creates one smoke run.
import {spawn} from 'node:child_process';
import {mkdtemp, readFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const origin = `http://127.0.0.1:${process.env.WORKBENCH_PORT || 8000}`;
const chrome = process.env.WORKBENCH_BROWSER || join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe');
const profile = await mkdtemp(join(tmpdir(), 'mem-e2e-browser-'));
const edge = spawn(chrome, ['--headless=new', '--disable-background-networking', '--disable-extensions', '--no-first-run', '--remote-debugging-port=0', `--user-data-dir=${profile}`, origin], {stdio:'ignore'});
let socket;
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function wait(check, ms = 20000) {
  const until = Date.now() + ms;
  while (Date.now() < until) {
    const value = await check();
    if(value) return value;
    await sleep(300);
  }
  throw new Error('Timed out waiting for browser or run state');
}
async function api(path) { const r = await fetch(origin + '/api' + path); assert.equal(r.status, 200); return r; }
try {
  const known = new Set((await (await api('/runs')).json()).map(run => run.id));
  const port = await wait(async () => (await readFile(join(profile,'DevToolsActivePort'),'utf8').catch(()=>'')).split('\n')[0]);
  const tab = await wait(async () => (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(p=>p.type==='page'&&p.url.startsWith(origin)));
  socket = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((ok, fail) => {socket.addEventListener('open',ok,{once:true}); socket.addEventListener('error',fail,{once:true});});
  let sequence=0;
  const pending=new Map();
  socket.addEventListener('message',event=>{const data=JSON.parse(event.data); if(pending.has(data.id)){pending.get(data.id)(data);pending.delete(data.id);}});
  async function evaluate(expression) {
    const id=++sequence;
    const response=await new Promise(resolve=>{pending.set(id,resolve);socket.send(JSON.stringify({id,method:'Runtime.evaluate',params:{expression,returnByValue:true}}));});
    if(response.error || response.result.exceptionDetails) throw new Error(JSON.stringify(response.error || response.result.exceptionDetails));
    return response.result.result.value;
  }
  if(process.argv.includes('--narrow')){
    const id=++sequence;
    await new Promise(resolve=>{pending.set(id,resolve);socket.send(JSON.stringify({id,method:'Emulation.setDeviceMetricsOverride',params:{width:390,height:844,deviceScaleFactor:1,mobile:false}}));});
  }
  await wait(()=>evaluate(`document.querySelector('#dashboard h2')?.textContent.includes('从数据到论文')`));
  assert.match(await evaluate('document.body.innerText'), /深圳市充电站案例/);
  assert.match(await evaluate('document.body.innerText'), /南京大学MEM·实验成果管理平台/);
  assert.match(await evaluate('document.body.innerText'), /ShenzhenEV Workbench/);
  assert.equal(await evaluate(`document.querySelector('.brand-logo')?.getAttribute('src')`),'nju-crest.png');
  await evaluate(`document.querySelector('nav a[href="#data-cleaning"]').click()`);
  await wait(()=>evaluate(`location.hash==='#data-cleaning' && document.querySelectorAll('.cleaning-card').length===4`));
  await wait(()=>evaluate(`(()=>{const b=[...document.querySelectorAll('#data-cleaning button')].find(x=>x.textContent.includes('扫描数据'));return b&&!b.disabled})()`));
  assert.match(await evaluate(`document.querySelector('#data-cleaning').innerText`),/Spark 环境/);
  assert.match(await evaluate(`document.querySelector('#data-cleaning').innerText`),/运行 Spark SQL 清洗/);
  assert.equal(await evaluate(`document.querySelector('#cleaning-source-path')`),null);
  assert.equal(await evaluate(`document.querySelector('#cleaning-source').options.length`)>=1,true);
  assert.equal(await evaluate(`document.querySelector('#data-versions form')`),null);
  assert.doesNotMatch(await evaluate(`document.querySelector('#data-versions').textContent`),/本页只做查询/);
  await evaluate(`document.querySelector('nav a[href="#dashboard"]').click()`);
  assert.equal(await evaluate(`document.querySelector('nav a[aria-current="page"]').hash`),'#dashboard');
  if(process.argv.includes('--narrow'))assert.equal(await evaluate('innerWidth'),390);
  await evaluate(`document.querySelector('nav a[href="#data-versions"]').click()`);
  assert.equal(await evaluate(`document.querySelector('nav a[aria-current="page"]').hash`),'#data-versions');
  const versions=await (await api('/data-versions')).json();
  if(versions.length){
    await wait(()=>evaluate(`document.querySelector('#data-versions > label select')?.options.length===${versions.length+1}`));
    const labels=await evaluate(`Array.from(document.querySelector('#data-versions > label select').options).slice(1).map(option=>option.text)`);
    assert(labels.every(label=>!/^\s*[?？�]+\s*·/.test(label)));
    await evaluate(`(() => {const select=document.querySelector('#data-versions > label select');select.selectedIndex=1;select.dispatchEvent(new Event('change'));})()`);
    await wait(()=>evaluate(`Boolean(document.querySelector('#data-versions h3'))`));
    assert.equal(await evaluate(`document.querySelector('#data-versions h3').textContent`),labels[0].split(' · ').slice(0,-1).join(' · '));
  }
  const initialView=process.argv.includes('--analysis') ? 'reports' : 'new-run';
  await evaluate(`document.querySelector('nav a[href="#${initialView}"]').click()`);
  if(process.argv.includes('--narrow'))assert(await evaluate('document.documentElement.scrollWidth <= innerWidth'));
  if (!process.argv.includes('--standards')) for (const [type, expected] of [['publish','历史分支'],['siting','单桩每日服务量'],['capacity','最少有效观测天数'],['spatial','布局站点数'],['graph-gru','GRU 隐层宽度']]) {
    await evaluate(`(() => { const selector = document.querySelector('#new-run form select'); selector.value = ${JSON.stringify(type)}; selector.dispatchEvent(new Event('change',{bubbles:true})); })()`);
    await wait(()=>evaluate(`document.querySelector('#new-run form').innerText.includes(${JSON.stringify(expected)})`));
    if(type==='publish' || type==='siting') assert.match(await evaluate(`document.querySelector('#new-run form').innerText`), /使用已归档的深圳输入/);
  }
  if (!process.argv.includes('--standards')) console.log('Verified all main task forms in Vue');
  if (process.argv.includes('--standards')) {
    const standards=await (await api('/analysis-templates/standards')).json();
    assert.equal(standards.length,10);
    assert.equal(standards.find(item=>item.code==='ranking').name,'选址方案排行');
    assert.match(standards.find(item=>item.code==='ranking').description,/按预测模型和排名/);
    const runs=await (await api('/runs')).json();
    if(runs.length){
      await evaluate(`document.querySelector('nav a[href="#run-history"]').click()`);
      const kind=JSON.stringify(runs[0].kind);
      await evaluate(`(() => {const select=document.querySelector('#run-history select');select.value=${kind};select.dispatchEvent(new Event('change',{bubbles:true}));})()`);
      const page=await (await api(`/runs/page?kind=${encodeURIComponent(runs[0].kind)}`)).json();
      const historyOptions=`Array.from(document.querySelectorAll('#run-history [data-run-id]'),row=>row.dataset.runId)`;
      await wait(async()=>JSON.stringify(await evaluate(historyOptions))===JSON.stringify(page.items.map(run=>run.id)));
      assert.equal(await evaluate(`document.querySelector('#run-details').open`),false);
      const hash=await evaluate('location.hash');
      await evaluate(`document.querySelector('#run-history .row-actions button').click()`);
      await wait(()=>evaluate(`document.querySelector('#run-details[open] .file-path') !== null`));
      assert.equal(await evaluate('location.hash'),hash);
      await evaluate(`document.querySelector('#run-details form[method=dialog] button').click()`);
      assert.equal(await evaluate(`document.querySelector('#run-details').open`),false);
    }
    const history=await (await api('/history')).json();
    await wait(()=>evaluate(`document.querySelectorAll('#imported-history select')[1].options.length===${history.archives.length + 1}`));
    if(history.archives.length) assert.match(await evaluate(`document.querySelectorAll('#imported-history select')[1].options[1].text`), /^归档 · /);
    const results=await (await api('/experiment-results')).json();
    await wait(()=>evaluate(`document.querySelector('#reports select').options.length===${results.length + 1}`));
    if(results.length) assert.match(await evaluate(`document.querySelector('#reports select').options[1].text`), /^(网页|脚本|已入库) · /);
    await wait(()=>evaluate(`document.querySelector('#templates .preset select').options.length===11`));
    for(const item of standards){
      const config=typeof item.config==='string'?JSON.parse(item.config):item.config;
      await evaluate(`(() => {const select=document.querySelector('#templates .preset select');select.value=${JSON.stringify(item.code)};select.dispatchEvent(new Event('change',{bubbles:true}));})()`);
      assert.equal(await evaluate(`document.querySelector('#templates input[list=template-tables]').value`),config.table);
      assert.equal(await evaluate(`document.querySelector('#templates textarea').value`),config.metrics.map((m,i)=>`${m},${config.directions[i]}`).join('\n'));
    }
    assert.equal(await evaluate(`(() => {const field=document.querySelector('#templates input[list=template-tables]');field.value='custom_table';field.dispatchEvent(new Event('input',{bubbles:true}));return field.value;})()`),'custom_table');
    assert.equal(await evaluate(`getComputedStyle(document.querySelector('.template-grid')).display`),'grid');
    console.log('Verified 10 MySQL presets, editable defaults and styled template form in Edge');
  } else if (process.argv.includes('--analysis')) {
    const eligible=await wait(async()=> (await (await api('/experiment-results')).json()).find(r=>r.relative_path.startsWith('graph-gru-rolling-')));
    await evaluate(`(() => {
      const section=[...document.querySelectorAll('section')].find(s=>s.querySelector('h2')?.textContent==='结果分析');
      section.querySelector('button').click();
    })()`);
    await wait(()=>evaluate(`!!document.querySelector('#reports select option[value="${eligible.id}"]')`));
    await evaluate(`(() => {
      const select=document.querySelector('#reports select option[value="${eligible.id}"]').parentElement;
      select.value='${eligible.id}'; select.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
    await wait(()=>evaluate(`!document.querySelector('#reports select option[value="${eligible.id}"]').closest('form').querySelector('button').disabled`));
    await evaluate(`document.querySelector('#reports select option[value="${eligible.id}"]').closest('form').querySelector('button').click()`);
    const href=await wait(()=>evaluate(`document.querySelector('a[href*="/result-analysis/"][href$="summary.csv"]')?.getAttribute('href')`));
    const report=await (await api(href.replace('/api','').replace('/summary.csv',''))).json();
    const mae=report.summary.find(r=>r.metric==='MAE'&&r.split==='rolling');
    assert.equal(mae.weeks_improved,3); assert.equal(mae.weeks_total,12); assert.equal(mae.pairs,36);
    assert.ok(Math.abs(mae.change_pct-.376343874)<1e-6);
    assert.match(await (await fetch(origin+href)).text(),/weeks_improved/);
    console.log(`Verified report UI, paired metrics and CSV export: ${report.id}`);
    if (process.env.WORKBENCH_CROSS_DATA_RUNS) {
      const prefixes = process.env.WORKBENCH_CROSS_DATA_RUNS.split(',');
      assert.equal(prefixes.length, 2);
      const imported = await (await api('/experiment-results')).json();
      const pair = prefixes.map(prefix => imported.find(row => row.relative_path.split('/').some(part => part.startsWith(prefix))));
      assert(pair.every(row => row?.kind === 'graph-gru'));
      for (const [index, row] of pair.entries()) {
        await wait(() => evaluate(`!!document.querySelector('#reports select option[value="${row.id}"]')`));
        await evaluate(`(() => {
          const select = document.querySelectorAll('#reports form select')[${index}];
          select.value = '${row.id}';
          select.dispatchEvent(new Event('change', {bubbles:true}));
        })()`);
      }
      await evaluate(`document.querySelector('#reports form').requestSubmit()`);
      const crossHref = await wait(async () => {
        const link = await evaluate(`document.querySelector('#reports a[href$="summary.csv"]')?.getAttribute('href')`);
        return link && link !== href ? link : null;
      });
      const crossReport = await (await api(crossHref.replace('/api','').replace('/summary.csv',''))).json();
      assert.equal(crossReport.result_id, pair[0].id);
      assert.equal(crossReport.baseline_id, pair[1].id);
      const testMae = crossReport.summary.find(row => row.metric === 'MAE' && row.split === 'test');
      assert(testMae?.pairs > 0);
      assert.equal(testMae.comparison_scope, '跨数据版本');
      assert(!Object.hasOwn(testMae, 'weeks_improved'));
      assert.equal(crossReport.details.filter(row => row.metric === 'MAE' && row.split === 'test').length, testMae.pairs);
      assert.match(await (await fetch(origin + crossHref)).text(), /跨数据版本/);
      console.log(`Verified cross-data report: ${testMae.pairs} paired test weeks, MAE ${testMae.value} vs ${testMae.baseline}`);
    }
  } else if (process.argv.includes('--capacity-link')) {
    await evaluate(`(() => {
      const change = (element, value) => {element.value=value;element.dispatchEvent(new Event('change',{bubbles:true}));};
      change(document.querySelector('#new-run form select'),'siting');
    })()`);
    const planning=await wait(()=>evaluate(`document.querySelector('#run-data-version option:nth-child(2)')?.value`));
    await evaluate(`(() => { const select=document.getElementById('run-data-version'); select.value=${JSON.stringify(planning)}; select.dispatchEvent(new Event('change',{bubbles:true})); })()`);
    const source = await wait(()=>evaluate(`document.querySelector('#new-run form fieldset select option:nth-child(2)')?.value`));
    await evaluate(`(() => { const select=document.querySelector('#new-run form fieldset select'); select.value=${JSON.stringify(source)}; select.dispatchEvent(new Event('change',{bubbles:true})); })()`);
    const percentile=await wait(()=>evaluate(`Number(document.querySelector('#new-run form fieldset label:nth-of-type(2) select option:last-child')?.value) || null`));
    const expected=(await (await api('/capacity/'+source+'/percentiles')).json())[percentile];
    await evaluate(`(() => {
      const pick = (el, value) => {el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));};
      pick(document.querySelector('#new-run form fieldset label:nth-of-type(2) select'),${JSON.stringify(String(percentile))});
      const form=document.querySelector('#new-run form');
      const forecast=[...form.querySelectorAll(':scope > label')].find(x=>x.textContent.includes('上游运行')).querySelector('select');
      if(forecast.options.length>1)pick(forecast,forecast.options[1].value);
      pick([...form.querySelectorAll(':scope > label')].find(x=>x.textContent.includes('选址需求口径')).querySelector('select'),'1');
      form.requestSubmit();
    })()`);
    const run=await wait(async()=> (await (await api('/runs')).json()).find(r=>!known.has(r.id)&&r.kind==='siting'&&JSON.parse(r.parameters).capacityInput?.runId===source));
    const done=await wait(async()=>{
      const row=await (await api('/runs/'+run.id)).json();
      return ['SUCCEEDED','FAILED','INTERRUPTED'].includes(row.status)&&row;
    },180000);
    assert.equal(done.status,'SUCCEEDED',await(await api(`/runs/${run.id}/log`)).text());
    const summary=await(await api(`/runs/${run.id}/file?name=artifacts%2Fsummary.json`)).json();
    assert.equal(summary.capacity_daily_per_charger_kwh,expected);
    assert.equal(summary.capacity_weekly_per_charger_kwh,expected*7);
    assert.equal(summary.capacity_input.percentile,percentile);
    assert.deepEqual(summary.capacity_input,JSON.parse(done.parameters).capacityInput);
    assert.match(summary.capacity_input.reportSha256,/^[0-9a-f]{64}$/);
    await wait(()=>evaluate(`document.body.innerText.includes('容量来源：P'+${percentile})`));
    console.log(JSON.stringify({run:run.id,source,percentile,dailyKwh:expected,weeklyKwh:expected*7,forecast:done.parent_id}));
  } else if (!process.argv.includes('--forms-only')) {
  const autoTune = process.argv.includes('--auto-tune');
  if (!(await (await api('/data-versions')).json()).some(row=>row.valid && row.profile!=='capacity')) {
    await evaluate(`document.querySelector('nav a[href="#data-cleaning"]').click()`);
    const clickButton = text => evaluate(`(() => {const button=[...document.querySelectorAll('#data-cleaning .cleaning-card button')].find(item=>item.textContent.includes(${JSON.stringify(text)}));if(!button || button.disabled)return false;button.click();return true;})()`);
    await wait(()=>clickButton('扫描数据'));
    await wait(()=>clickButton('运行 Spark SQL 清洗'), 65000);
    await wait(()=>clickButton('登记清洗结果为数据版本'), 180000);
    await wait(()=>evaluate(`document.querySelector('#data-cleaning a[href="#new-run"]')?.textContent.includes('用于新实验')`), 65000);
    await evaluate(`document.querySelector('#data-cleaning a[href="#new-run"]').click()`);
  }
  const dataVersion=await wait(()=>evaluate(`document.querySelector('#run-data-version option:nth-child(2)')?.value`),65000);
  await evaluate(`(() => { const select=document.getElementById('run-data-version'); select.value=${JSON.stringify(dataVersion)}; select.dispatchEvent(new Event('change',{bubbles:true})); })()`);
  if (autoTune) await evaluate(`(() => {
    const mode = [...document.querySelectorAll('#new-run form label')].find(label=>label.textContent.includes('训练方式')).querySelector('select');
    mode.selectedIndex=1;
    mode.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  const values = [['GRU 隐层宽度',12],['批大小',4]];
  if (autoTune) values.push(['自动筛选组数',2],['训练轮数',1],['样本间隔',24],['连续种子数',2]);
  await evaluate(`(() => {
    const fields = [...document.querySelectorAll('#new-run form label')];
    for(const [label,value] of ${JSON.stringify(values)}) {
      const input=fields.find(x=>x.textContent.includes(label)).querySelector('input');
      input.value=String(value);input.dispatchEvent(new Event('input',{bubbles:true}));
    }
    document.querySelector('#new-run form button').click();
  })()`);
  const run=await wait(async()=> (await (await api('/runs')).json()).find(r=>!known.has(r.id)&&r.kind==='graph-gru'&&JSON.parse(r.parameters).values.hidden===12));
  assert.equal(JSON.parse(run.parameters).dataVersion,dataVersion);
  assert.match(JSON.parse(run.parameters).dataFingerprint,/^[0-9a-f]{64}$/);
  console.log('Submitted through Vue: '+run.id);
  const done=await wait(async()=>{
    const row=await (await api('/runs/'+run.id)).json();
    return ['SUCCEEDED','FAILED','INTERRUPTED'].includes(row.status)&&row;
  },180000);
  assert.equal(done.status,'SUCCEEDED', await (await api(`/runs/${run.id}/log`)).text());
  await wait(()=>evaluate(`document.querySelector('#run-history [data-run-id="${run.id}"] button')!==null`));
  await evaluate(`document.querySelector('#run-history [data-run-id="${run.id}"] button').click()`);
  await wait(()=>evaluate(`document.querySelector('dialog[open] select option[value="artifacts/manifest.json"]') !== null`));
  await evaluate(`(() => {const select=document.querySelector('dialog[open] .artifact-controls select');select.value='artifacts/manifest.json';select.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  await wait(()=>evaluate(`document.querySelector('dialog[open]').innerText.includes('已完成') && document.querySelector('dialog[open] a[href*="manifest.json"]') !== null`));
  const log=await (await api(`/runs/${run.id}/log`)).text();
  assert.match(log,/epoch=01/);
  const artifacts=await(await api(`/runs/${run.id}/files`)).json();
  assert(artifacts.includes('artifacts/manifest.json'));
  const manifest = await (await api(`/runs/${run.id}/file?name=artifacts%2Fmanifest.json`)).json();
  assert(manifest && Object.keys(manifest).length>0);
  const snapshot = await (await api(`/runs/${run.id}/file?name=parameters.json`)).json();
  assert.equal(snapshot.values.hidden,12); assert.equal(snapshot.values.batch,4);
  if (autoTune) {
    assert.equal(snapshot.values.autoTune,1);
    assert.equal(snapshot.values.smoke,0);
    const report = await (await api(`/runs/${run.id}/file?name=artifacts%2Ftuning_report.json`)).json();
    assert.equal(report.screening.length,2);
    assert.equal(report.confirmation[0].seeds.length,2);
    assert.ok(report.winner.peak_mae <= report.confirmation_peak_limit);
    await wait(()=>evaluate(`document.body.innerText.includes('用胜出配置继续自动调参')`));
  }
  await api('/history');
  const rejected=await fetch(origin+'/api/runs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'graph-gru',values:{hidden:999}})});
  assert.equal(rejected.status,400);
  console.log('Verified UI status, log, downloadable manifest, parameter snapshot, history API and invalid parameter rejection');
  console.log('Result directory: experiments/workbench/'+done.result_dir);
  }
} finally {
  socket?.close(); edge.kill(); await sleep(500);
  await rm(profile,{recursive:true,force:true,maxRetries:4,retryDelay:300}).catch(()=>{});
  // Exiting explicitly: a lingering Edge/CDP handle otherwise keeps Node alive after the checks finish.
  setTimeout(()=>process.exit(process.exitCode??0),500);
}
