// Focused browser check for the data-cleaning page: selectable sources + version page is query-only.
import {spawn} from 'node:child_process';
import {mkdtemp, readFile, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
const origin = `http://127.0.0.1:${process.env.WORKBENCH_PORT || 8000}`;
const chrome = process.env.WORKBENCH_BROWSER || join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe');
const profile = await mkdtemp(join(tmpdir(), 'mem-e2e-clean-'));
const edge = spawn(chrome, ['--headless=new', '--disable-background-networking', '--disable-extensions', '--no-first-run', '--remote-debugging-port=0', `--user-data-dir=${profile}`, origin], {stdio: 'ignore'});
let socket;
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function wait(check, ms = 20000) {
  const until = Date.now() + ms;
  while (Date.now() < until) { const value = await check(); if (value) return value; await sleep(250); }
  throw new Error('timeout');
}
try {
  const port = await wait(async () => (await readFile(join(profile, 'DevToolsActivePort'), 'utf8').catch(() => '')).split('\n')[0]);
  const tab = await wait(async () => (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(p => p.type === 'page' && p.url.startsWith(origin)));
  socket = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { socket.addEventListener('open', ok, {once: true}); socket.addEventListener('error', fail, {once: true}); });
  let sequence = 0; const pending = new Map();
  socket.addEventListener('message', event => { const data = JSON.parse(event.data); if (pending.has(data.id)) { pending.get(data.id)(data); pending.delete(data.id); } });
  async function call(method, params = {}) {
    const id = ++sequence;
    const response = await new Promise(resolve => { pending.set(id, resolve); socket.send(JSON.stringify({id, method, params})); });
    if (response.error) throw new Error(JSON.stringify(response.error));
    return response.result;
  }
  const evaluate = async expression => {
    const result = await call('Runtime.evaluate', {expression, returnByValue: true});
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  };
  await wait(() => evaluate(`document.querySelector('#dashboard h2')?.textContent.includes('从数据到论文')`));
  const screenshots = await mkdtemp(fileURLToPath(new URL('../tmp/cleaning-picker-', import.meta.url)));
  async function screenshot(name) {
    const shot = await call('Page.captureScreenshot', {format: 'png'});
    await writeFile(join(screenshots, name), Buffer.from(shot.data, 'base64'));
  }
  await call('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
  await evaluate(`document.querySelector('nav a[href="#data-cleaning"]').click()`);
  await wait(() => evaluate(`location.hash==='#data-cleaning' && document.querySelector('#cleaning-source')?.disabled===false`));
  const selected = await evaluate(`document.querySelector('#cleaning-source').value`);
  const choose = value => evaluate(`(() => {
    const select = document.querySelector('#cleaning-source');
    select.value = ${JSON.stringify(value)};
    select.dispatchEvent(new Event('change', {bubbles:true}));
  })()`);
  const scanButton = '#data-cleaning .cleaning-card:nth-child(2) button';
  const hasSavedSource = await evaluate(`!!document.querySelector('#data-cleaning .cleaning-card:first-child details')`);
  if (hasSavedSource) {
    assert.equal(await evaluate(`document.querySelector('#data-cleaning .cleaning-card:first-child form')`), null);
    assert.equal(await evaluate(`document.querySelector('#data-cleaning .cleaning-card:first-child details').open`), false);
    const defaultPath = await evaluate(`document.querySelector('#data-cleaning .cleaning-card:first-child .file-path').textContent`);
    assert.equal(await evaluate(`document.querySelector('#data-cleaning .cleaning-card:first-child').innerText.includes(${JSON.stringify(defaultPath)})`), false);
    assert.match(await evaluate(`document.querySelector('#data-cleaning .cleaning-card:nth-child(3)').innerText`), /Spark 环境/);
    await screenshot('default.png');
    await evaluate(`document.querySelector(${JSON.stringify(scanButton)}).click()`);
    await wait(() => evaluate(`!!document.querySelector('#data-cleaning .metric-list')`), 60000);
  } else {
    assert.equal(selected, 'new-upload');
  }
  const sources = await (await fetch(origin + '/api/data-cleaning')).json();
  assert(sources.sources.every(row => row.key === 'default' || row.key.startsWith('upload:')));
  const removedSourceRoute = await fetch(origin + '/api/data-cleaning/sources', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({path: 'relative-test-directory'}),
  });
  assert([404, 405].includes(removedSourceRoute.status));
  assert.equal(await evaluate(`document.querySelector('#cleaning-source option[value="new-local"]')`), null);
  assert.equal(await evaluate(`document.querySelector('.sidebar').getBoundingClientRect().width`), 248);
  const navSizes = await evaluate(`Array.from(document.querySelectorAll('.nav-group'), group => ({
    title: group.querySelector('p').textContent,
    heading: parseFloat(getComputedStyle(group.querySelector('p')).fontSize),
    link: parseFloat(getComputedStyle(group.querySelector('a')).fontSize),
  }))`);
  assert.deepEqual(navSizes.map(group => group.title), ['总览', '实验', '数据', '成果']);
  assert(navSizes.every(group => group.heading > group.link && group.link < 16));
  await choose('new-upload');
  assert.equal(await evaluate(`document.querySelector('#cleaning-source-path')`), null);
  assert.equal(await evaluate(`document.querySelector('#data-cleaning .metric-list')`), null);
  assert.equal(await evaluate(`document.querySelectorAll('#data-cleaning input[type=file]:required').length`), 3);
  assert.equal(await evaluate(`document.querySelector('#data-cleaning .cleaning-source-form details').open`), false);
  assert.equal(await evaluate(`document.querySelector(${JSON.stringify(scanButton)}).disabled`), true);
  await screenshot('upload.png');
  await call('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 1, mobile: false});
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('.cleaning-grid')).gridTemplateColumns.split(' ').length`), 1);
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= innerWidth`), true);
  await evaluate(`document.querySelector('#cleaning-source').scrollIntoView({block:'start'})`);
  await screenshot('upload-narrow.png');
  await call('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
  await choose(selected);
  if (hasSavedSource) {
    await wait(() => evaluate(`!document.querySelector(${JSON.stringify(scanButton)}).disabled`));
  }
  assert.equal(await evaluate(`document.querySelector('#data-cleaning .metric-list')`), null);
  console.log('Screenshots: ' + screenshots);
  // Version page: no registration form, still lists versions and shows a quality report.
  await evaluate(`document.querySelector('nav a[href="#data-versions"]').click()`);
  await wait(() => evaluate(`location.hash==='#data-versions'`));
  assert.equal(await evaluate(`document.querySelector('#data-versions form')`), null);
  assert.doesNotMatch(await evaluate(`document.querySelector('#data-versions').textContent`), /本页只做查询|登记新版本请前往/);
  const versions = await (await fetch(origin + '/api/data-versions')).json();
  if (versions.length) {
    await wait(() => evaluate(`document.querySelector('#data-versions > label select')?.options.length===${versions.length + 1}`));
    await evaluate(`(() => {const s=document.querySelector('#data-versions > label select');s.selectedIndex=1;s.dispatchEvent(new Event('change'));})()`);
    await wait(() => evaluate(`!!document.querySelector('#data-versions h3')`));
  }
  const {items: sitingRuns} = await (await fetch(origin + '/api/runs/page?kind=siting&status=SUCCEEDED')).json();
  if (sitingRuns.length >= 2) {
    const [current, baseline] = sitingRuns;
    await evaluate(`document.querySelector('nav a[href="#run-history"]').click()`);
    await evaluate(`(() => {
      const filter = document.querySelector('#run-history select');
      filter.value = 'siting';
      filter.dispatchEvent(new Event('change', {bubbles:true}));
    })()`);
    const card = `#run-history [data-run-id="${current.id}"]`;
    await wait(() => evaluate(`!!document.querySelector(${JSON.stringify(card)})`));
    await evaluate(`document.querySelector(${JSON.stringify(`${card} .row-actions button`)}).click()`);
    await wait(() => evaluate(`!!document.querySelector('#run-details[open] [aria-label="最终指标"] tbody td')`));
    assert.match(await evaluate(`document.querySelector('#run-details [aria-label="最终指标"]').innerText`), /充电桩数|覆盖率/);
    assert.equal(await evaluate(`document.querySelector('#run-details [aria-label="最终指标"] thead th').textContent`), '指标');
    assert.equal(await evaluate(`!!document.querySelector('#run-details .run-result-files a[href*="comparison.csv"]')`), true);
    await screenshot('run-final-results.png');
    await evaluate(`document.querySelector('#run-details details.run-result-panel summary').click()`);
    await wait(() => evaluate(`!!document.querySelector('#run-details details.run-result-panel option[value="${baseline.id}"]')`));
    const ids = await evaluate(`Array.from(document.querySelector('#run-details details.run-result-panel select').options, option => option.value).filter(Boolean)`);
    assert(ids.every(id => id !== current.id && sitingRuns.some(row => row.id === id)));
    await evaluate(`(() => {
      const select = document.querySelector('#run-details details.run-result-panel select');
      select.value = ${JSON.stringify(baseline.id)};
      select.dispatchEvent(new Event('change', {bubbles:true}));
    })()`);
    await wait(() => evaluate(`!!document.querySelector('#run-details [aria-label="最终指标对比"] tbody tr')`));
    assert.match(await evaluate(`document.querySelector('#run-details [aria-label="运行参数对比"]').innerText`), /预算/);
    assert.match(await evaluate(`document.querySelector('#run-details [aria-label="最终指标对比"]').innerText`), /覆盖率/);
    await evaluate(`document.querySelector('#run-details [aria-label="运行参数对比"]').scrollIntoView({block:'start'})`);
    await screenshot('run-comparison.png');
    console.log('Verified final siting outputs and a comparison between two completed runs');
  }
  console.log('Verified source switching, scan reset, responsive layout and query-only version page');
} finally {
  socket?.close(); edge.kill(); await sleep(500);
  await rm(profile, {recursive: true, force: true, maxRetries: 4, retryDelay: 300}).catch(() => {});
  setTimeout(() => process.exit(process.exitCode ?? 0), 500);
}
