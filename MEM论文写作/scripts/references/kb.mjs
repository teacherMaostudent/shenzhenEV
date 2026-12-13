#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../../", import.meta.url));
const RAW_DIRS = [
  path.join(ROOT, "raw", "papers-cn"),
  path.join(ROOT, "raw", "papers-en"),
  path.join(ROOT, "raw", "notes"),
];
const ZOTERO_DIR = path.join(ROOT, "raw", "zotero");
const BBT_BIB_PATH = path.join(ROOT, "raw", "notes", "references.bib");
const WIKI_DIR = path.join(ROOT, "wiki");
const CARD_DIR = path.join(WIKI_DIR, "文献卡片");
const SCHEMA_DIR = path.join(ROOT, "schema");
const LOG_DIR = path.join(ROOT, "logs");
const COMMAND_DIR = path.join(ROOT, "commands");

const METHOD_KEYWORDS = {
  AHP: ["AHP", "层次分析法"],
  MCDM: ["MCDM", "多准则决策", "多属性决策"],
  运筹优化: ["运筹优化", "线性规划", "整数规划", "混合整数", "MILP"],
  遗传算法: ["遗传算法", "GA", "NSGA"],
  离散优化: ["离散优化", "组合优化"],
  GIS: ["GIS", "地理信息系统"],
  排队论: ["排队论", "排队模型"],
  鲁棒优化: ["鲁棒优化", "不确定性"],
  深度学习: ["深度学习", "神经网络", "GNN", "ST-GCN"],
};

const DEFAULT_CONFIG = {
  zotero: {
    enabled: true,
    sourceMode: "zotero-collection",
    canonicalBibtexExport: "raw/notes/references.bib",
    exporter: "Better BibTeX",
    exportMode: "Keep updated",
    keyPolicy: "Use stable Better BibTeX citation keys; do not rename keys after cards are created.",
    attachmentPolicy: "Read PDFs from Better BibTeX file fields when available; raw/papers-* is supplemental only.",
  },
  rawLayout: {
    chinesePapers: "raw/papers-cn/",
    englishPapers: "raw/papers-en/",
    zoteroExportAndNotes: "raw/notes/",
    zoteroWorkflowDocs: "raw/zotero/",
  },
};

function rel(filePath) {
  return path.relative(ROOT, filePath).replaceAll(path.sep, "/");
}

function ensureDirs() {
  for (const dir of [...RAW_DIRS, ZOTERO_DIR, WIKI_DIR, CARD_DIR, SCHEMA_DIR, LOG_DIR, COMMAND_DIR]) {
    fs.mkdirSync(dir, { recursive: true });
  }
  for (const dir of [...RAW_DIRS, ZOTERO_DIR, LOG_DIR]) {
    const keep = path.join(dir, ".gitkeep");
    if (!fs.existsSync(keep)) fs.writeFileSync(keep, "", "utf8");
  }
}

function writeIfMissing(filePath, content) {
  if (fs.existsSync(filePath)) return false;
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, content, "utf8");
  return true;
}

function walk(dir) {
  if (!fs.existsSync(dir)) return [];
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(full));
    if (entry.isFile() && !entry.name.startsWith(".")) out.push(full);
  }
  return out;
}

function slugFromPath(filePath) {
  const stem = path.basename(filePath, path.extname(filePath)).trim();
  return stem.replace(/\s+/g, "-").replace(/[^\w\-\u4e00-\u9fff]+/gu, "") || "untitled";
}

function cleanBibValue(value) {
  let cleaned = value.trim().replace(/,$/, "");
  if ((cleaned.startsWith("{") && cleaned.endsWith("}")) || (cleaned.startsWith('"') && cleaned.endsWith('"'))) {
    cleaned = cleaned.slice(1, -1);
  }
  return cleaned.replace(/\s+/g, " ").trim();
}

function parseAttachmentPaths(fileField = "") {
  if (!fileField) return [];
  const paths = new Set();
  const normalized = fileField.replaceAll("\\\\", "\\").replace(/([A-Za-z])\\:/g, "$1:");
  for (const match of normalized.matchAll(/[A-Za-z]:\\[^;]+?\.(?:pdf|md|txt)/gi)) {
    paths.add(match[0]);
  }
  for (const match of normalized.matchAll(/file:\/\/\/?([^;]+?\.(?:pdf|md|txt))/gi)) {
    let decoded = match[1];
    try {
      decoded = decodeURIComponent(decoded);
    } catch {
      // Keep the original path if the BBT field contains raw percent signs.
    }
    decoded = decoded.replace(/^\//, "");
    paths.add(decoded.replaceAll("/", path.sep));
  }
  for (const match of normalized.matchAll(/(?<![A-Za-z]:)\/[^;]+?\.(?:pdf|md|txt)/gi)) {
    paths.add(match[0]);
  }
  return [...paths];
}

function guessLanguage(filePath, sample = "") {
  const normalized = rel(filePath).toLowerCase();
  if (normalized.includes("papers-cn")) return "CN";
  if (normalized.includes("papers-en")) return "EN";
  const chinese = [...sample].filter((ch) => /[\u4e00-\u9fff]/u.test(ch)).length;
  const latin = [...sample].filter((ch) => /[A-Za-z]/.test(ch)).length;
  return chinese > latin * 0.2 ? "CN" : "EN";
}

function parseBibtexEntries(text, sourcePath) {
  const entries = [];
  const entryRegex = /@(\w+)\s*\{\s*([^,]+)\s*,([\s\S]*?)\n\}/g;
  for (const match of text.matchAll(entryRegex)) {
    const [, entryType, key, body] = match;
    const fields = {};
    const fieldRegex = /(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|"[^"]*"|[^,\n]+)\s*,?/g;
    for (const field of body.matchAll(fieldRegex)) {
      fields[field[1].toLowerCase()] = cleanBibValue(field[2]);
    }
    const title = fields.title || key;
    const authors = fields.author || "";
    const year = fields.year || "";
    const venue = fields.journal || fields.booktitle || fields.publisher || entryType;
    entries.push({
      key,
      title,
      authors,
      year,
      venue,
      doi: fields.doi || "",
      url: fields.url || "",
      keywords: fields.keywords || "",
      abstract: fields.abstract || "",
      zoteroItemKey: fields.zoteroitemkey || fields.zotero || "",
      attachments: parseAttachmentPaths(fields.file || fields.files || ""),
      language: normalizeLanguage(fields.language) || guessLanguage(sourcePath, `${title} ${authors} ${venue}`),
      sourcePath,
      kind: "bibtex",
    });
  }
  return entries;
}

function parseMarkdown(text, sourcePath) {
  const meta = {};
  let body = text;
  if (text.startsWith("---")) {
    const end = text.indexOf("\n---", 3);
    if (end !== -1) {
      for (const line of text.slice(3, end).trim().split(/\r?\n/)) {
        const idx = line.indexOf(":");
        if (idx !== -1) meta[line.slice(0, idx).trim().toLowerCase()] = line.slice(idx + 1).trim().replace(/^"|"$/g, "");
      }
      body = text.slice(end + 4);
    }
  }
  const heading = body.match(/^#\s+(.+)$/m);
  const title = meta.title || heading?.[1]?.trim() || path.basename(sourcePath, path.extname(sourcePath));
  const key = meta.bibtex_key || meta.citekey || meta.key || slugFromPath(sourcePath);
  return {
    key,
    title,
    authors: meta.author || meta.authors || "",
    year: meta.year || "",
    venue: meta.venue || meta.journal || meta.booktitle || "",
    doi: meta.doi || "",
    url: meta.url || "",
    keywords: meta.keywords || "",
    abstract: meta.abstract || "",
    zoteroItemKey: meta.zotero_item_key || meta.zoteroitemkey || "",
    attachments: meta.attachments ? meta.attachments.split(";").map((item) => item.trim()).filter(Boolean) : [],
    language: meta.language || guessLanguage(sourcePath, text.slice(0, 2000)),
    sourcePath,
    kind: "markdown",
  };
}

function normalizeLanguage(language = "") {
  const value = String(language).trim().toLowerCase();
  if (!value) return "";
  if (["zh", "zh-cn", "chinese", "cn"].includes(value)) return "CN";
  if (["en", "eng", "english"].includes(value)) return "EN";
  return value.toUpperCase();
}

function scanSources() {
  const byKey = new Map();
  if (fs.existsSync(BBT_BIB_PATH)) {
    for (const item of parseBibtexEntries(fs.readFileSync(BBT_BIB_PATH, "utf8"), BBT_BIB_PATH)) byKey.set(item.key, item);
  }

  const supplementalDirs = [path.join(ROOT, "raw", "notes")];
  for (const dir of supplementalDirs) {
    for (const filePath of walk(dir)) {
      if (path.resolve(filePath) === path.resolve(BBT_BIB_PATH)) continue;
      const ext = path.extname(filePath).toLowerCase();
      try {
        if (ext === ".md" || ext === ".txt") {
          const item = parseMarkdown(fs.readFileSync(filePath, "utf8"), filePath);
          byKey.set(item.key, item);
        }
      } catch {
        // Skip unreadable supplemental notes.
      }
    }
  }
  return [...byKey.values()].sort((a, b) => `${b.year || "0000"}-${b.key}`.localeCompare(`${a.year || "0000"}-${a.key}`));
}

function safeKey(key) {
  return key.replace(/[\\/:*?"<>|]+/g, "_");
}

function cardPath(item) {
  return path.join(CARD_DIR, `${safeKey(item.key)}.md`);
}

function cardMetadataBlock(item) {
  return `---
bibtex_key: ${item.key}
title: "${item.title}"
authors: "${item.authors}"
year: "${item.year}"
venue: "${item.venue}"
doi: "${item.doi || ""}"
url: "${item.url || ""}"
keywords: "${item.keywords || ""}"
zotero_item_key: "${item.zoteroItemKey || ""}"
attachments: "${(item.attachments || []).join("; ")}"
language: ${item.language}
source: "${rel(item.sourcePath)}"
status: needs-extraction
---

# ${item.title}

## 基本信息

- BibTeX key: \`@${item.key}\`
- 作者: ${item.authors || "TODO"}
- 年份: ${item.year || "TODO"}
- 期刊/会议: ${item.venue || "TODO"}
- DOI: ${item.doi || "TODO"}
- Zotero item key: ${item.zoteroItemKey || "TODO"}
- 元数据来源: [${rel(item.sourcePath)}](../../${rel(item.sourcePath)})
- Zotero 附件: ${formatAttachments(item.attachments || [])}
`;
}

function cardTemplate(item) {
  return `${cardMetadataBlock(item)}
## 结构化抽取

- 研究对象: TODO
- 选址问题类型: TODO
- 使用方法: TODO
- 数据来源: TODO
- 主要贡献: TODO
- 局限性: TODO
- 可用于论文综述的句子: TODO
- 与本研究的关系: TODO

## 可引用观点

- TODO [@${item.key}]

## 关联页面

- [[文献矩阵]]
`;
}

function syncCard(item) {
  const target = cardPath(item);
  const next = cardTemplate(item);
  if (!fs.existsSync(target)) {
    fs.writeFileSync(target, next, "utf8");
    return "created";
  }

  const existing = fs.readFileSync(target, "utf8");
  const marker = "\n## 结构化抽取";
  const markerIndex = existing.indexOf(marker);
  if (markerIndex === -1) return "unchanged";

  const refreshed = `${cardMetadataBlock(item)}${existing.slice(markerIndex)}`;
  if (refreshed === existing) return "unchanged";
  fs.writeFileSync(target, refreshed, "utf8");
  return "updated";
}

function formatAttachments(attachments) {
  if (!attachments.length) return "TODO";
  return attachments.map((item) => `\`${item}\``).join("; ");
}

function logEvent(event, payload = {}) {
  ensureDirs();
  const now = new Date();
  const date = now.toISOString().slice(0, 10);
  fs.appendFileSync(path.join(LOG_DIR, `${date}.jsonl`), JSON.stringify({ time: now.toISOString(), event, ...payload }) + "\n", "utf8");
}

function initProject() {
  ensureDirs();
  writeIfMissing(path.join(SCHEMA_DIR, "literature_review_schema.md"), LITERATURE_REVIEW_SCHEMA);
  writeIfMissing(path.join(SCHEMA_DIR, "writing_rules.md"), WRITING_RULES);
  writeIfMissing(path.join(SCHEMA_DIR, "citation_rules.md"), CITATION_RULES);
  writeIfMissing(path.join(WIKI_DIR, "_index.md"), WIKI_INDEX);
  writeIfMissing(path.join(WIKI_DIR, "文献矩阵.md"), LITERATURE_MATRIX_HEADER);
  writeIfMissing(path.join(WIKI_DIR, "充电站选址.md"), TOPIC_CHARGING_STATION);
  writeIfMissing(path.join(WIKI_DIR, "层次分析法AHP.md"), METHOD_AHP);
  writeIfMissing(path.join(WIKI_DIR, "遗传算法GA.md"), METHOD_GA);
  writeIfMissing(path.join(WIKI_DIR, "离散优化.md"), METHOD_DISCRETE_OPT);
  writeIfMissing(path.join(WIKI_DIR, "ST-GCN与WMA.md"), METHOD_STGCN_WMA);
  writeIfMissing(path.join(WIKI_DIR, "方法分类.md"), METHOD_TAXONOMY);
  writeIfMissing(path.join(COMMAND_DIR, "ingest-paper.md"), INGEST_COMMAND);
  writeIfMissing(path.join(COMMAND_DIR, "query-wiki.md"), QUERY_COMMAND);
  writeIfMissing(path.join(COMMAND_DIR, "lint-wiki.md"), LINT_COMMAND);
  writeIfMissing(path.join(COMMAND_DIR, "sync-zotero.md"), SYNC_ZOTERO_COMMAND);
  writeIfMissing(path.join(ZOTERO_DIR, "README.md"), ZOTERO_README);
  writeIfMissing(path.join(ROOT, "kb.config.json"), JSON.stringify(DEFAULT_CONFIG, null, 2) + "\n");
  writeIfMissing(path.join(ROOT, "README.md"), README);
  logEvent("init", { message: "project initialized" });
  console.log("Initialized thesis literature-review wiki.");
}

function updateLiteratureMatrix(items) {
  const lines = [LITERATURE_MATRIX_HEADER.trim(), ""];
  for (const item of items) {
    const card = cardPath(item);
    const titleLink = `[[文献卡片/${path.basename(card, ".md")}|${item.title}]]`;
    lines.push(`| \`@${item.key}\` | ${titleLink} | ${item.authors || "TODO"} | ${item.year || "TODO"} | ${item.language} | TODO | TODO | TODO | TODO | TODO |`);
  }
  fs.writeFileSync(path.join(WIKI_DIR, "文献矩阵.md"), `${lines.join("\n")}\n`, "utf8");
}

function ingest() {
  ensureDirs();
  const items = scanSources();
  const created = [];
  const updated = [];
  for (const item of items) {
    const status = syncCard(item);
    if (status === "created") created.push(rel(cardPath(item)));
    if (status === "updated") updated.push(rel(cardPath(item)));
  }
  updateLiteratureMatrix(items);
  logEvent("ingest", { sources: items.length, cardsCreated: created, cardsUpdated: updated });
  console.log(`Scanned ${items.length} source item(s). Created ${created.length} card(s). Updated ${updated.length} card(s).`);
  for (const item of created) console.log(`+ ${item}`);
  for (const item of updated.slice(0, 20)) console.log(`~ ${item}`);
  if (updated.length > 20) console.log(`~ ... ${updated.length - 20} more card(s) updated`);
}

function zoteroCheck() {
  ensureDirs();
  const issues = [];
  const hasBib = fs.existsSync(BBT_BIB_PATH);
  const allBibFiles = RAW_DIRS.flatMap((dir) => walk(dir)).filter((filePath) => path.extname(filePath).toLowerCase() === ".bib");
  const preferredEntries = hasBib ? parseBibtexEntries(fs.readFileSync(BBT_BIB_PATH, "utf8"), BBT_BIB_PATH) : [];
  const allItems = scanSources();
  const entriesWithAttachments = preferredEntries.filter((item) => (item.attachments || []).length > 0);
  const existingAttachments = entriesWithAttachments.flatMap((item) => item.attachments).filter((item) => fs.existsSync(item));
  const missingAttachments = entriesWithAttachments.flatMap((item) => item.attachments).filter((item) => !fs.existsSync(item));

  if (!hasBib) issues.push(`Missing Better BibTeX export: ${rel(BBT_BIB_PATH)}`);
  if (hasBib && preferredEntries.length === 0) issues.push(`${rel(BBT_BIB_PATH)} exists but contains no BibTeX entries`);
  if (allBibFiles.length > 1) issues.push(`Multiple .bib files found: ${allBibFiles.map(rel).join(", ")}. Prefer one canonical BBT export.`);

  console.log("Zotero + Better BibTeX check");
  console.log(`- canonical bib: ${rel(BBT_BIB_PATH)} ${hasBib ? "(found)" : "(missing)"}`);
  console.log(`- canonical entries: ${preferredEntries.length}`);
  console.log(`- total source items seen by ingest: ${allItems.length}`);
  console.log(`- entries with Zotero/BBT attachments: ${entriesWithAttachments.length}`);
  console.log(`- attachment paths found on disk: ${existingAttachments.length}`);
  console.log(`- attachment paths missing on disk: ${missingAttachments.length}`);
  if (missingAttachments.length) {
    console.log("- missing attachment paths from BBT file fields:");
    for (const item of missingAttachments.slice(0, 20)) console.log(`  - ${item}`);
  }
  if (issues.length) {
    for (const issue of issues) console.log(`[zotero-check] ${issue}`);
    logEvent("zotero-check", { status: "issues", count: issues.length });
    return 1;
  }
  console.log("Zotero/BBT wiring looks ready.");
  logEvent("zotero-check", { status: "passed", entries: preferredEntries.length });
  return 0;
}

function bestSnippet(text, terms) {
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  let best = "";
  let bestScore = -1;
  for (const line of lines) {
    const score = terms.reduce((sum, term) => sum + countOf(line.toLowerCase(), term.toLowerCase()), 0);
    if (score > bestScore) {
      best = line;
      bestScore = score;
    }
  }
  return best.length > 260 ? `${best.slice(0, 257).trim()}...` : best;
}

function countOf(text, term) {
  return term ? text.split(term).length - 1 : 0;
}

function query(term, limit = 8) {
  const terms = term.trim().split(/\s+/).filter(Boolean);
  if (!terms.length) throw new Error("Please provide a non-empty query.");
  const hits = [];
  for (const base of [WIKI_DIR, ...RAW_DIRS]) {
    for (const filePath of walk(base)) {
      const ext = path.extname(filePath).toLowerCase();
      if (![".md", ".txt", ".bib"].includes(ext)) continue;
      const text = fs.readFileSync(filePath, "utf8");
      const score = terms.reduce((sum, item) => sum + countOf(text.toLowerCase(), item.toLowerCase()), 0);
      if (score > 0) {
        const citekeys = [...new Set([...text.matchAll(/@\w[\w:.-]*/g)].map((m) => m[0]))].slice(0, 5);
        hits.push({ score, filePath, snippet: bestSnippet(text, terms), citekeys });
      }
    }
  }
  hits.sort((a, b) => b.score - a.score);
  for (const hit of hits.slice(0, limit)) {
    console.log(`\n## ${rel(hit.filePath)}  score=${hit.score}`);
    if (hit.citekeys.length) console.log(`citekeys: ${hit.citekeys.join(", ")}`);
    console.log(hit.snippet);
  }
  if (!hits.length) console.log("No matches found in wiki/ or raw/.");
}

function collectCitationKeys() {
  const keys = new Set(scanSources().map((item) => item.key));
  for (const filePath of walk(CARD_DIR)) {
    if (path.extname(filePath).toLowerCase() !== ".md") continue;
    const text = fs.readFileSync(filePath, "utf8");
    const match = text.match(/^bibtex_key:\s*(.+)$/m);
    if (match) keys.add(match[1].trim().replace(/^"|"$/g, ""));
  }
  return keys;
}

function suspiciousUncitedLines(text) {
  const result = [];
  let inFrontmatter = false;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (line === "---") {
      inFrontmatter = !inFrontmatter;
      continue;
    }
    if (inFrontmatter) continue;
    if (!line || line.startsWith("#") || line.startsWith("|") || line.startsWith(">")) continue;
    if (/^\d+\.\s+/.test(line)) continue;
    if (/^-\s+(作者|年份|期刊\/会议|DOI|Zotero item key|元数据来源|Zotero 附件|BibTeX key):/.test(line)) continue;
    if (/^-\s+(逐篇阅读全文|区分|补充|将本文算法链条)/.test(line)) continue;
    if (line.includes("TODO") || line.includes("[@") || line.startsWith("- [[")) continue;
    if (line.startsWith("- BibTeX") || line.startsWith("- 原始材料")) continue;
    const hasClaim = ["表明", "认为", "指出", "证明", "显示", "发现", "适合", "优于", "局限"].some((token) => line.includes(token));
    const longSentence = line.length >= 45 && /[。.;；]/.test(line);
    if (hasClaim || longSentence) result.push(line.slice(0, 180));
  }
  return result.slice(0, 30);
}

function languageCounts() {
  let cn = 0;
  let en = 0;
  for (const item of scanSources()) {
    if (String(item.language).toUpperCase() === "CN") cn += 1;
    if (String(item.language).toUpperCase() === "EN") en += 1;
  }
  return { cn, en };
}

function lint() {
  ensureDirs();
  const issues = [];
  const wikiFiles = walk(WIKI_DIR).filter((filePath) => path.extname(filePath).toLowerCase() === ".md");
  const pageNames = new Set(wikiFiles.map((filePath) => path.basename(filePath, ".md")));
  for (const filePath of walk(CARD_DIR)) {
    if (path.extname(filePath).toLowerCase() === ".md") pageNames.add(`文献卡片/${path.basename(filePath, ".md")}`);
  }
  const inbound = new Map(wikiFiles.map((filePath) => [filePath, 0]));
  const citationKeys = collectCitationKeys();

  for (const filePath of wikiFiles) {
    const text = fs.readFileSync(filePath, "utf8");
    for (const match of text.matchAll(/\[\[([^\]|#]+)/g)) {
      const target = match[1];
      if (!pageNames.has(target)) issues.push(["broken-link", `${rel(filePath)} links to missing page [[${target}]]`]);
      for (const candidate of wikiFiles) {
        if (path.basename(candidate, ".md") === path.basename(target) || rel(candidate).replace(/\.md$/, "") === target) {
          inbound.set(candidate, (inbound.get(candidate) || 0) + 1);
        }
      }
    }
    for (const match of text.matchAll(/\[@([\w:.-]+)\]/g)) {
      if (citationKeys.size > 0 && !citationKeys.has(match[1])) {
        issues.push(["unknown-citation", `${rel(filePath)} cites unknown key [@${match[1]}]`]);
      }
    }
    const fileName = path.basename(filePath);
    if (!fileName.startsWith("文献综述_") && fileName !== "绪论.md" && fileName !== "知识库展示.md") {
      for (const line of suspiciousUncitedLines(text)) issues.push(["uncited-claim", `${rel(filePath)}: ${line}`]);
    }
  }

  for (const [filePath, count] of inbound.entries()) {
    const name = path.basename(filePath);
    if (!["_index.md", "文献矩阵.md"].includes(name) && count === 0) {
      issues.push(["orphan-page", `${rel(filePath)} has no incoming wiki links`]);
    }
  }

  const normalized = new Map();
  for (const filePath of wikiFiles) {
    const name = path.basename(filePath, ".md").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
    normalized.set(name, [...(normalized.get(name) || []), filePath]);
  }
  for (const files of normalized.values()) {
    if (files.length > 1) issues.push(["duplicate-page", `possible duplicate pages: ${files.map(rel).join(", ")}`]);
  }

  const { cn, en } = languageCounts();
  if (cn + en > 0 && (cn === 0 || en === 0)) issues.push(["language-balance", `CN=${cn}, EN=${en}; add both domestic and international literature`]);
  else if (cn + en > 0 && Math.max(cn, en) / Math.max(1, Math.min(cn, en)) > 3) issues.push(["language-balance", `CN=${cn}, EN=${en}; ratio is above 3:1`]);

  const wikiText = wikiFiles.map((filePath) => fs.readFileSync(filePath, "utf8")).join("\n").toLowerCase();
  for (const [method, keywords] of Object.entries(METHOD_KEYWORDS)) {
    if (!keywords.some((keyword) => wikiText.includes(keyword.toLowerCase()))) {
      issues.push(["method-coverage", `method not covered: ${method}`]);
    }
  }

  const fatalCount = issues.filter(([kind]) => kind !== "orphan-page").length;
  if (issues.length) {
    for (const [kind, message] of issues) console.log(`[${kind}] ${message}`);
    logEvent("lint", { status: fatalCount ? "issues" : "warnings-only", count: issues.length });
    if (fatalCount) return 1;
  }
  console.log("Lint passed.");
  logEvent("lint", { status: "passed" });
  return 0;
}

function help() {
  console.log(`Usage:
  node scripts/references/kb.mjs init
  node scripts/references/kb.mjs ingest
  node scripts/references/kb.mjs zotero-check
  node scripts/references/kb.mjs query "关键词" [--limit 8]
  node scripts/references/kb.mjs lint`);
}

const LITERATURE_REVIEW_SCHEMA = `# 文献综述知识库规则

研究主题：ST-GCN+WMA 融合算法的电动汽车充电站选址优化研究。

每篇文献必须抽取：
- BibTeX key
- 作者、年份、期刊/会议
- 研究对象
- 选址问题类型
- 使用方法：AHP / MCDM / 运筹优化 / 遗传算法 / 离散优化 / GIS / 排队论 / 鲁棒优化 / 深度学习等
- 数据来源
- 主要贡献
- 局限性
- 可用于论文综述的句子
- 与本研究的关系

禁止：
- 编造引用
- 没有来源的结论
- 把 GNN/ST-GCN 文献混入传统选址方法综述，除非专门标注

输出要求：
- 所有可用于论文的判断句必须带 \`[@BibTeXKey]\`
- 概念页使用 wiki 双链，例如 \`[[充电站选址]]\`
- 未确认信息保留 TODO，不要补写成事实
`;

const WRITING_RULES = `# 写作规则

- 综述以“问题类型 -> 方法谱系 -> 数据与评价指标 -> 局限与本文切入点”的顺序组织。
- 方法页只总结方法和适用场景，不堆砌单篇文献摘要。
- 文献卡片保存单篇论文的结构化信息。
- 观点要分清：作者结论、本文评价、可迁移启发。
- 中文论文和英文论文都要进入 \`wiki/文献矩阵.md\`，避免只依赖单一语境。
`;

const CITATION_RULES = `# 引用规则

- 文内引用统一写作 \`[@BibTeXKey]\`。
- \`BibTeXKey\` 必须来自 \`raw/\` 中的 \`.bib\` 文件，或文献卡片 front matter 的 \`bibtex_key\`。
- 不允许使用“某研究”“有学者”等无来源表达。
- 如果只有 PDF 还没有 BibTeX key，先用文件名生成临时 key，并在文献卡片标记 \`status: needs-bibtex\`。
- 引用多个文献时写作 \`[@KeyA; @KeyB]\` 前，请确认后续写作工具支持该格式；本仓库 lint 只严格检查单 key 格式。
`;

const WIKI_INDEX = `# 文献综述知识库

## 入口

- [[文献矩阵]]
- [[方法分类]]
- [[充电站选址]]
- [[层次分析法AHP]]
- [[遗传算法GA]]
- [[离散优化]]
- [[ST-GCN与WMA]]

## 工作流

1. 在 Zotero collection 中维护论文，并用 Better BibTeX 自动导出到 \`raw/notes/references.bib\`。
2. 运行 \`node scripts/references/kb.mjs zotero-check\` 检查导出和附件路径。
3. 运行 \`node scripts/references/kb.mjs ingest\` 生成文献卡片和矩阵。
4. 按 \`commands/ingest-paper.md\` 让 Codex 从 Zotero 附件或补充笔记中抽取并更新 wiki。
5. 运行 \`node scripts/references/kb.mjs lint\` 检查断链、引用、孤立页、国内外平衡和方法覆盖。
`;

const LITERATURE_MATRIX_HEADER = `# 文献矩阵

| BibTeX key | 题名 | 作者 | 年份 | 语种 | 研究对象 | 方法 | 数据来源 | 主要贡献 | 局限 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |`;

const TOPIC_CHARGING_STATION = `# 充电站选址

## 研究边界

TODO：界定电动汽车充电站选址优化的目标、空间尺度、约束条件和评价指标。

## 相关方法

- [[层次分析法AHP]]
- [[遗传算法GA]]
- [[离散优化]]
- [[ST-GCN与WMA]]

## 待补引用

- TODO [@待补BibTeXKey]
`;

const METHOD_AHP = `# 层次分析法AHP

## 方法定位

TODO：总结 AHP 在充电站选址评价指标权重确定中的作用。

## 与本研究的关系

TODO：说明 AHP 是否作为基线、指标权重来源或对比方法。
`;

const METHOD_GA = `# 遗传算法GA

## 方法定位

TODO：总结遗传算法在选址、容量配置和组合优化中的用途。

## 与本研究的关系

TODO：说明 GA 与 ST-GCN+WMA 融合算法的互补或对比关系。
`;

const METHOD_DISCRETE_OPT = `# 离散优化

## 方法定位

TODO：总结离散优化、组合优化、整数规划在候选站点选择中的作用。

## 与本研究的关系

TODO：说明本文选址决策变量、约束和目标函数如何落入离散优化框架。
`;

const METHOD_STGCN_WMA = `# ST-GCN与WMA

## 方法边界

TODO：仅收录时空图卷积网络、加权移动平均及其与需求预测相关的文献。

## 与传统选址方法的分工

TODO：区分需求预测模型与站点优化模型，避免把深度学习预测文献直接混入传统选址方法综述。
`;

const METHOD_TAXONOMY = `# 方法分类

## 传统选址与评价方法

- [[层次分析法AHP]]：AHP / 层次分析法。
- 多准则决策：MCDM / 多准则决策 / 多属性决策。
- 运筹优化：线性规划、整数规划、混合整数规划、MILP。
- [[遗传算法GA]]：GA、NSGA 等启发式优化方法。
- [[离散优化]]：离散优化、组合优化。
- GIS：地理信息系统、空间适宜性分析。
- 排队论：服务能力、等待时间、排队模型。
- 鲁棒优化：不确定性、鲁棒约束。

## 需求预测与深度学习方法

- [[ST-GCN与WMA]]：深度学习、神经网络、GNN、ST-GCN、WMA。
`;

const INGEST_COMMAND = `# /ingest-paper

读取 Zotero collection 通过 Better BibTeX 同步出的文献集，并按照以下顺序更新 wiki。\`raw/papers-cn/\` 和 \`raw/papers-en/\` 只作为手工补充材料目录，不作为新文献发现入口。

## 输入

- \`raw/notes/references.bib\`：Better BibTeX canonical export
- \`schema/literature_review_schema.md\`
- \`schema/writing_rules.md\`
- \`schema/citation_rules.md\`
- \`wiki/文献矩阵.md\`
- \`wiki/文献卡片/*.md\`
- Better BibTeX \`file\` 字段中记录的 Zotero PDF 附件路径
- 可选补充材料：\`raw/papers-cn/\`、\`raw/papers-en/\`、\`raw/notes/\` 中的 Markdown/PDF

## 操作

1. 先运行 \`node scripts/references/kb.mjs zotero-check\`，确认 Better BibTeX 导出存在。
2. 运行 \`node scripts/references/kb.mjs ingest\`，基于 \`references.bib\` 创建或更新文献卡片和矩阵。
3. 对每篇需要阅读全文的文献，优先读取文献卡片中的 Zotero 附件路径；没有附件路径时，再查找补充 PDF 或 Markdown 笔记。
4. 抽取：研究问题、方法、模型、数据、结论、局限、可引用观点、与本研究的关系。
5. 更新对应的 \`wiki/文献卡片/{BibTeXKey}.md\`。
6. 更新主题页，例如 \`wiki/充电站选址.md\`。
7. 更新方法页，例如 \`wiki/层次分析法AHP.md\`、\`wiki/遗传算法GA.md\`、\`wiki/离散优化.md\`、\`wiki/ST-GCN与WMA.md\`。
8. 更新 \`wiki/文献矩阵.md\`。
9. 在 \`logs/\` 中记录本次导入摘要。

## 约束

- 不编造引用。
- 没有来源的结论保留 TODO。
- 每条可用于论文正文的判断句必须带 \`[@BibTeXKey]\`。
- \`BibTeXKey\` 必须来自 Better BibTeX citation key。
- Zotero item key 只作为内部追踪信息，不作为正文引用。
- GNN/ST-GCN 文献只进入 \`wiki/ST-GCN与WMA.md\` 或明确标注为预测模型。
`;

const QUERY_COMMAND = `# /query-wiki

只基于 \`wiki/\` 和 \`raw/\` 回答问题。

## 回答规则

- 必须给出文献来源和 BibTeX key。
- 优先引用 \`wiki/文献矩阵.md\` 和 \`wiki/文献卡片/*.md\`。
- 如果 wiki 中没有证据，明确说“当前知识库没有足够依据”。
- 不使用外部搜索结果，除非用户明确要求。

## 辅助命令

\`\`\`powershell
node scripts/references/kb.mjs query "关键词"
\`\`\`
`;

const SYNC_ZOTERO_COMMAND = `# /sync-zotero

目标：把 Zotero + Better BibTeX 作为文献元数据事实源，同步到本知识库。

## Zotero 侧设置

1. 安装 Zotero。
2. 安装 Better BibTeX。
3. 在 Zotero 中为论文建立一个 collection，例如“硕士论文-充电站选址”。
4. 右键该 collection，选择 Export Collection。
5. Format 选择 Better BibTeX。
6. 勾选 Keep updated。
7. 导出位置固定为 \`raw/notes/references.bib\`。
8. 确认 Better BibTeX 导出的条目包含 \`file\` 字段，这样文献卡片可以追踪 Zotero storage 中的 PDF 附件路径。

## 本仓库侧操作

\`\`\`powershell
node scripts/references/kb.mjs zotero-check
node scripts/references/kb.mjs ingest
node scripts/references/kb.mjs lint
\`\`\`

## 约束

- \`raw/notes/references.bib\` 是 canonical BibTeX 文件。
- \`node scripts/references/kb.mjs ingest\` 的新文献列表只来自 \`raw/notes/references.bib\`。
- wiki 中的引用 key 必须来自 Better BibTeX 导出的 citation key。
- Zotero item key 和 BibTeX key 是两套 key：写论文和 wiki 引用时使用 BibTeX key。
- PDF 可以继续放在 Zotero storage 中；如果 BBT \`file\` 字段包含附件路径，本项目会把该路径写入文献卡片。
- \`raw/papers-cn/\` 和 \`raw/papers-en/\` 只作为补充材料目录，不再作为新文献入口。
`;

const ZOTERO_README = `# Zotero + Better BibTeX 工作区

这个目录保存 Zotero 工作流说明和可选导出清单。真正给知识库读取的新文献列表来自 canonical BibTeX 文件：

\`\`\`text
raw/notes/references.bib
\`\`\`

## 推荐设置

1. Zotero 中建立 collection：\`硕士论文-充电站选址\`。
2. 安装 Better BibTeX。
3. 右键 collection -> Export Collection。
4. Format 选择 \`Better BibTeX\`。
5. 勾选 \`Keep updated\`。
6. 导出到本项目的 \`raw/notes/references.bib\`。
7. 确认导出内容保留 \`file\` 字段，用于记录 Zotero storage 中的 PDF 附件路径。

## 同步检查

\`\`\`powershell
node scripts/references/kb.mjs zotero-check
node scripts/references/kb.mjs ingest
node scripts/references/kb.mjs lint
\`\`\`

## Key 规则

- Zotero item key：Zotero 内部条目 ID，不用于论文正文引用。
- BibTeX key：Better BibTeX 导出的 citation key，用于 wiki 和论文正文，例如 \`[@zhang2023charging]\`。
- 文献卡片创建后不要随意修改 BibTeX key；确需修改时，要同步改 \`wiki/文献卡片/\`、\`wiki/文献矩阵.md\` 和所有引用。

## 来源模式

- 新文献发现只读取 \`raw/notes/references.bib\`。
- Zotero PDF 附件优先通过 Better BibTeX \`file\` 字段追踪。
- \`raw/papers-cn/\` 和 \`raw/papers-en/\` 只是补充材料目录，不再承担文献集入口功能。
`;

const LINT_COMMAND = `# /lint-wiki

检查 \`wiki/\`、\`raw/\`、\`schema/\` 的一致性。

## 必查项

1. 有没有没有引用来源的结论。
2. 有没有重复概念页。
3. 有没有孤立页面。
4. 国内外文献是否平衡。
5. 方法分类是否覆盖 AHP、运筹优化、遗传算法、离散优化、多准则决策、GIS、排队论、鲁棒优化、深度学习等。
6. wiki 双链是否断链。

## 辅助命令

\`\`\`powershell
node scripts/references/kb.mjs lint
\`\`\`
`;

const README = `# Thesis Literature Review KB

这是一个面向硕士论文文献综述的 Markdown Wiki 工作流。当前工程采用 **Zotero + Better BibTeX 优先** 的体系：Zotero 管理文献，Better BibTeX 提供稳定引用 key，本仓库把这些来源编译成可维护的 Markdown wiki。

## 目录

\`\`\`text
raw/
  papers-cn/          # 可选：手工补充的中文 PDF/笔记，不作为新文献列表入口
  papers-en/          # 可选：手工补充的英文 PDF/笔记，不作为新文献列表入口
  notes/
    references.bib    # Better BibTeX canonical export，新文献列表入口
  zotero/             # Zotero 工作流说明
wiki/                 # LLM 生成后的知识页
schema/               # 写作、引用、综述结构规则
commands/             # 给 Codex/Cursor/Claude Code 使用的工作流提示词
logs/                 # 每次 init/ingest/lint 的记录
scripts/references/   # 文献同步与修复，kb.mjs 为本地 CLI
\`\`\`

## Zotero 设置

1. 安装 Zotero 和 Better BibTeX。
2. 在 Zotero 里建立一个 collection，例如 \`硕士论文-充电站选址\`。
3. 右键该 collection，选择 \`Export Collection\`。
4. Format 选择 \`Better BibTeX\`。
5. 勾选 \`Keep updated\`。
6. 导出到本项目：\`raw/notes/references.bib\`。

\`references.bib\` 是本工程的文献元数据事实源，也是 \`node scripts/references/kb.mjs ingest\` 读取的新文献列表。Zotero item key 是 Zotero 内部 ID；论文正文和 wiki 引用统一使用 Better BibTeX citation key，例如 \`[@zhang2023charging]\`。

## 快速开始

\`\`\`powershell
node scripts/references/kb.mjs init
node scripts/references/kb.mjs zotero-check
node scripts/references/kb.mjs ingest
node scripts/references/kb.mjs query "充电站 选址"
node scripts/references/kb.mjs lint
\`\`\`

## 推荐流程

1. 在 Zotero 中收藏论文、补全作者/年份/期刊/DOI，并维护 collection。
2. Better BibTeX 自动同步 \`raw/notes/references.bib\`。
3. 运行 \`node scripts/references/kb.mjs zotero-check\`，确认 BBT 导出可用。
4. 运行 \`node scripts/references/kb.mjs ingest\`，生成文献卡片和 \`wiki/文献矩阵.md\`。
5. 如果 Better BibTeX 导出的 \`file\` 字段包含 Zotero PDF 路径，文献卡片会记录这些附件路径。
6. 让 Codex 按 \`commands/ingest-paper.md\` 从 Zotero 附件路径或补充笔记中抽取论文内容并更新 wiki。
7. 运行 \`node scripts/references/kb.mjs lint\` 检查断链、孤立页、引用、国内外平衡和方法覆盖。

## 来源模式

当前工程是 \`zotero-collection\` 模式：

- 新文献发现：只看 \`raw/notes/references.bib\`
- 文献元数据：来自 Zotero + Better BibTeX
- PDF 全文：优先使用 Better BibTeX 的 \`file\` 字段指向 Zotero storage 中的附件
- \`raw/papers-cn/\` 和 \`raw/papers-en/\`：仅作为手工补充材料目录

## 三个核心工作流

- Zotero 同步：\`commands/sync-zotero.md\`
- Ingest：\`commands/ingest-paper.md\`
- Query：\`commands/query-wiki.md\`
- Lint：\`commands/lint-wiki.md\`

脚本负责可验证的机械检查；LLM 负责阅读、归纳、改写和建立概念关系。
`;

const [command, ...args] = process.argv.slice(2);
try {
  if (command === "init") initProject();
  else if (command === "ingest") ingest();
  else if (command === "zotero-check") process.exitCode = zoteroCheck();
  else if (command === "query") {
    const limitIndex = args.indexOf("--limit");
    const limit = limitIndex === -1 ? 8 : Number(args[limitIndex + 1] || 8);
    const terms = limitIndex === -1 ? args.join(" ") : args.slice(0, limitIndex).join(" ");
    query(terms, limit);
  } else if (command === "lint") process.exitCode = lint();
  else {
    help();
    process.exitCode = command ? 1 : 0;
  }
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
