import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Read-only audit of TeX and BibTeX inputs. Historical reports are not overwritten.
const root = fileURLToPath(new URL('../../', import.meta.url));
const config = JSON.parse(fs.readFileSync(path.join(root, 'project-paths.json'), 'utf8'));
const manuscript = path.resolve(root, config.manuscript);
const relative = file => path.relative(root, file).split(path.sep).join('/');

function readEntries(file) {
  return fs.readFileSync(file, 'utf8').replace(/^﻿/, '').split(/(?=^@)/m).flatMap(text => {
    const header = text.match(/^@(\w+)\s*\{\s*([^,\n]+),/);
    if (!header || ['comment', 'string', 'preamble'].includes(header[1].toLowerCase())) return [];
    const fields = {};
    for (const match of text.matchAll(/^\s*(\w+)\s*=\s*\{/gm)) {
      let depth = 1, end = match.index + match[0].length;
      const start = end;
      for (; end < text.length && depth; end++) {
        if (text[end] === '\\') { end++; continue; }
        if (text[end] === '{') depth++;
        if (text[end] === '}') depth--;
      }
      fields[match[1].toLowerCase()] = text.slice(start, end - 1);
    }
    return [{ type: header[1].toLowerCase(), key: header[2].trim(), fields }];
  });
}

const visited = new Set();
const bibPaths = new Set();
const cited = new Set();
function manuscriptFile(name, extension) {
  const file = path.resolve(manuscript, path.extname(name) ? name : name + extension);
  const local = path.relative(manuscript, file);
  if (local === '..' || local.startsWith('..' + path.sep) || path.isAbsolute(local)) {
    throw new Error(`Source include escapes the configured manuscript: ${name}`);
  }
  return file;
}
function visit(file) {
  if (visited.has(file)) return;
  visited.add(file);
  const text = fs.readFileSync(file, 'utf8').replace(/(?<!\\)%.*$/gm, '');
  for (const m of text.matchAll(/\\(?:input|include)\s*\{([^{}]+)\}/g)) {
    const name = m[1].trim();
    if (!/[\\#$]/.test(name)) visit(manuscriptFile(name, '.tex'));
  }
  const resources = [
    ...text.matchAll(/\\addbibresource\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}/g),
    ...text.matchAll(/\\njusetup\s*\[\s*bib\s*\]\s*\{\s*resource\s*=\s*\{([^{}]+)\}/g),
  ];
  for (const match of resources) {
    for (const name of match[1].split(',')) bibPaths.add(manuscriptFile(name.trim(), '.bib'));
  }
  for (const m of text.matchAll(/\\(?:[A-Za-z]*cite[A-Za-z]*|nocite)\*?(?:\s*\[[^\]]*\])*\s*\{([^}]+)\}/gi)) {
    m[1].split(',').forEach(key => cited.add(key.trim()));
  }
}
visit(manuscriptFile('main.tex', '.tex'));
if (!bibPaths.size) throw new Error('No bibliography resource found in the configured manuscript');
const official = [...bibPaths].flatMap(readEntries);
const keysFor = entry => [entry.key, ...(entry.fields.ids || '').split(',').map(key => key.trim()).filter(Boolean)];
const defined = new Set(official.flatMap(keysFor));
const missingKeys = [...cited].filter(key => key && key !== '*' && !defined.has(key));

const issues = [];
for (const entry of official.filter(item => keysFor(item).some(key => cited.has(key)) || cited.has('*'))) {
  const f = entry.fields;
  const missing = ['author', 'title', 'year'].filter(field => !f[field] && !(field === 'year' && f.date));
  if (entry.type === 'article') {
    if (!f.journal && !f.journaltitle) missing.push('journal');
    if (!f.pages && !f.eid && f.entrysubtype !== 'online') missing.push('pages/eid');
  }
  if (entry.type === 'inproceedings' && !f.booktitle) missing.push('booktitle');
  if (/thesis/.test(entry.type) && !f.school && !f.institution) missing.push('school/institution');
  if (missing.length) issues.push({key: entry.key, detail: missing.join(', ')});
}

const rawSource = path.join(root, 'raw/notes/references.bib');
const raw = readEntries(rawSource);
const normalize = s => (s || '').toLowerCase().replace(/[{}\s\p{P}\p{S}]/gu, '');
const groups = new Map();
for (const entry of raw) {
  const identity = normalize(entry.fields.doi) || normalize(entry.fields.title);
  if (identity) groups.set(identity, [...(groups.get(identity) || []), entry.key]);
}
const duplicateGroups = [...groups.values()].filter(group => group.length > 1);
const result = {
  manuscript: relative(manuscript), scannedFiles: [...visited].map(relative), bibliography: [...bibPaths].map(relative),
  citedKeys: cited.size, missingKeys, issues, rawSource: relative(rawSource), rawEntries: raw.length, duplicateGroups,
};
const logs = path.join(root, 'logs');
fs.mkdirSync(logs, {recursive: true});
const report = fs.mkdtempSync(path.join(logs, 'reference-audit-official-'));
fs.writeFileSync(path.join(report, 'reference-audit.json'), JSON.stringify(result, null, 2) + '\n');
const escape = value => String(value).replace(/`/g, "'");
const lines = ['# 正式主稿文献核验', '',
  `- 核验基线：\`${relative(manuscript)}\`，追踪主文件实际纳入的 ${visited.size} 份文件。`,
  `- 正式引用库：${[...bibPaths].map(file => `\`${relative(file)}\``).join('、')}；未定义引用：${missingKeys.length}${missingKeys.length ? `（${missingKeys.join('、')}）` : ''}。`,
  `- 原始 Zotero 导出中疑似重复组：${duplicateGroups.length} 组，仅供复核，不自动合并。`,
  '', '## 正文引用条目的缺失字段', '',
  ...(issues.length ? issues.map(issue => `- \`${escape(issue.key)}\`：${escape(issue.detail)}`) : ['无。']),
  '', '此处只检查源文件，含 BibLaTeX 的 ids 别名；不修改正文或引用库，也不代替编译验收。', ''];
fs.writeFileSync(path.join(report, 'reference-audit.md'), lines.join('\n'));
console.log(JSON.stringify({report: relative(report), cited: cited.size, missingKeys, duplicateGroups: duplicateGroups.length, issues: issues.length}, null, 2));
