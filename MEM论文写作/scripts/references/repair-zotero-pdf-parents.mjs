#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../../", import.meta.url));
process.chdir(ROOT);

const args = process.argv.slice(2);
const APPLY = args.includes("--apply") || args.includes("-Apply");
const ALLOW_SELECTED_COLLECTION = args.includes("--allow-selected-collection");
const limitIndex = args.findIndex((arg) => arg === "--limit" || arg === "-Limit");
const LIMIT = limitIndex >= 0 ? Number(args[limitIndex + 1] || 0) : 0;
const IMPORT_BIB = path.join("raw", "zotero", "orphan-pdf-parent-import.bib");

function step(message) {
  console.log(`\n==> ${message}`);
}

function readConfig() {
  return JSON.parse(fs.readFileSync("kb.config.json", "utf8"));
}

async function fetchText(url, options = {}) {
  const response = await fetch(url, options);
  const text = await response.text();
  if (!response.ok) {
    throw new Error(`${options.method || "GET"} ${url} failed: ${response.status} ${text}`);
  }
  if (text.includes("Local API is not enabled")) {
    throw new Error("Zotero Local API is not enabled.");
  }
  return text;
}

async function requestJson(url, options = {}) {
  const headers = {
    "Zotero-API-Version": "3",
    ...(options.headers || {}),
  };
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const text = await fetchText(url, { ...options, headers });
  if (!text.trim()) return null;
  return JSON.parse(text);
}

async function requestText(url) {
  return fetchText(url);
}

async function pagedJson(url) {
  const all = [];
  const limit = 100;
  for (let start = 0; ; start += limit) {
    const separator = url.includes("?") ? "&" : "?";
    const page = await requestJson(`${url}${separator}limit=${limit}&start=${start}`);
    if (!Array.isArray(page) || page.length === 0) break;
    all.push(...page);
    if (page.length < limit) break;
  }
  return all;
}

function childCollectionKeys(collections, parentKey) {
  const out = [];
  for (const collection of collections) {
    if (collection.data?.parentCollection === parentKey) {
      out.push(collection.key, ...childCollectionKeys(collections, collection.key));
    }
  }
  return out;
}

function cleanTitle(text) {
  return path
    .basename(text || "", path.extname(text || ""))
    .replace(/\s+-\s+\u526f\u672c$/u, "")
    .replace(/\s+/g, " ")
    .replace(/^[\s_\-]+|[\s_\-]+$/g, "");
}

function normalizeTitle(text) {
  return String(text || "")
    .normalize("NFKC")
    .replace(/[《》"'“”‘’()[\]{}]/g, "")
    .replace(/\s+/g, "")
    .toLowerCase();
}

function filePathFromHref(href = "") {
  if (!href.startsWith("file:///")) return "";
  try {
    return decodeURIComponent(href.replace(/^file:\/\/\//, "")).replace(/\//g, path.sep);
  } catch {
    return href.replace(/^file:\/\/\//, "").replace(/\//g, path.sep);
  }
}

function inferMetadata(attachment) {
  const filename = attachment.data?.filename || attachment.data?.title || "";
  const stem = cleanTitle(filename);
  let title = stem;
  let year = "";
  let authors = [];

  const english = stem.match(/^(.+?)\s+-\s+(19\d{2}|20\d{2})\s+-\s+(.+)$/);
  if (english) {
    const authorText = english[1].replace(/\s+et al\.$/i, "").trim();
    year = english[2];
    title = english[3].trim();
    if (authorText && !/^\d+$/.test(authorText)) authors = [authorText];
  } else {
    const underscore = stem.lastIndexOf("_");
    if (underscore > 0 && underscore < stem.length - 1) {
      title = stem.slice(0, underscore).trim();
      const authorText = stem.slice(underscore + 1).replace(/\s+-\s+\u526f\u672c$/u, "").trim();
      if (authorText && authorText.length <= 16 && !/^\d+$/.test(authorText)) authors = [authorText];
    }
    const yearMatch = stem.match(/(19\d{2}|20\d{2})/);
    if (yearMatch) {
      year = yearMatch[1];
      title = title.replace(/^(19\d{2}|20\d{2})\s*[-_ ]\s*/, "").trim();
    }
  }

  const hasHan = /[\u4e00-\u9fff]/u.test(`${title}${authors.join("")}`);
  const language = hasHan ? "zh" : "en";

  return {
    title: title || stem || filename || "Untitled PDF",
    year,
    language,
    authors,
    filename,
    filePath: filePathFromHref(attachment.links?.enclosure?.href),
  };
}

function loadExistingTitleSet(items, collectionKeys) {
  const titles = new Set();
  for (const item of items) {
    if (item.data?.itemType === "attachment") continue;
    const itemCollections = item.data?.collections || [];
    if (!itemCollections.some((key) => collectionKeys.has(key))) continue;
    const title = normalizeTitle(item.data?.title);
    if (title) titles.add(title);
  }
  return titles;
}

function printPlans(plans) {
  const rows = plans.map((plan) => ({
    status: plan.existingMatch ? "skip-existing-title" : "import",
    attachment: plan.attachment.key,
    lang: plan.metadata.language,
    year: plan.metadata.year || "",
    title: plan.metadata.title,
    authors: plan.metadata.authors.join("; "),
    file: plan.metadata.filename,
  }));
  console.table(rows);
}

function bibtexEscape(value) {
  return String(value || "")
    .replace(/[{}]/g, (match) => `\\${match}`)
    .replace(/\r?\n/g, " ");
}

function bibtexPath(filePath) {
  return String(filePath || "")
    .replace(/\\/g, "\\\\")
    .replace(/^([A-Za-z]):/, "$1\\:");
}

function bibtexEntry(plan) {
  const metadata = plan.metadata;
  const key = `auto${plan.attachment.key}`;
  const fields = [
    ["title", metadata.title],
    metadata.authors.length > 0 ? ["author", metadata.authors.join(" and ")] : null,
    metadata.year ? ["year", metadata.year] : null,
    ["language", metadata.language],
    ["keywords", "auto-created-parent, needs-metadata-review"],
    [
      "note",
      `Auto-created from top-level Zotero PDF attachment ${plan.attachment.key}. Verify item type, publication, authors, and date in Zotero.`,
    ],
    metadata.filePath ? ["file", `PDF:${bibtexPath(metadata.filePath)}:application/pdf`] : null,
  ].filter(Boolean);

  const body = fields.map(([name, value]) => `  ${name} = {${bibtexEscape(value)}},`).join("\n");
  return `@misc{${key},\n${body}\n}`;
}

function writeImportBib(plans) {
  fs.mkdirSync(path.dirname(IMPORT_BIB), { recursive: true });
  const text = plans.map(bibtexEntry).join("\n\n") + "\n";
  fs.writeFileSync(IMPORT_BIB, text, "utf8");
  return text;
}

async function getSelectedCollection(baseUrl) {
  return requestJson(`${baseUrl}/connector/getSelectedCollection`, {
    method: "POST",
    body: "{}",
  });
}

async function importBibtex(baseUrl, bibtex) {
  const session = `codex-orphan-pdf-parents-${Date.now()}`;
  const url = `${baseUrl}/connector/import?session=${encodeURIComponent(session)}`;
  const text = await fetchText(url, {
    method: "POST",
    headers: { "Content-Type": "text/plain; charset=utf-8" },
    body: bibtex,
  });
  return { session, text };
}

function selectedCollectionName(selected) {
  return selected?.name || selected?.libraryName || "";
}

async function main() {
  step("Reading config");
  const config = readConfig();
  const baseUrl = config.zotero.localApiBaseUrl || "http://127.0.0.1:23119";
  const libraryId = String(config.zotero.libraryId || "");
  const collectionName = String(config.zotero.collectionName || "");
  if (!libraryId) throw new Error("Missing zotero.libraryId in kb.config.json");
  if (!collectionName) throw new Error("Missing zotero.collectionName in kb.config.json");

  step("Checking Zotero local API");
  const ping = await requestText(`${baseUrl}/connector/ping`);
  if (!ping.includes("Zotero is running")) {
    throw new Error(`Zotero is not reachable at ${baseUrl}`);
  }

  step(`Finding Zotero collection: ${collectionName}`);
  const collections = await pagedJson(`${baseUrl}/api/users/${libraryId}/collections`);
  const root = collections.find((collection) => collection.data?.name === collectionName);
  if (!root) throw new Error(`Collection not found: ${collectionName}`);
  const collectionKeys = new Set([root.key]);
  if (config.zotero.includeChildCollections) {
    for (const key of childCollectionKeys(collections, root.key)) collectionKeys.add(key);
  }

  step("Scanning top-level PDF attachments");
  const attachments = await pagedJson(`${baseUrl}/api/users/${libraryId}/items?itemType=attachment`);
  let orphans = attachments.filter((item) => {
    if (item.data?.contentType !== "application/pdf") return false;
    if (item.data?.parentItem) return false;
    const itemCollections = item.data?.collections || [];
    return itemCollections.some((key) => collectionKeys.has(key));
  });
  if (LIMIT > 0) orphans = orphans.slice(0, LIMIT);

  if (orphans.length === 0) {
    console.log(`No top-level PDF attachments without parent items were found in ${collectionName}.`);
    return;
  }

  step("Checking for likely existing parent items");
  const topItems = await pagedJson(`${baseUrl}/api/users/${libraryId}/items/top`);
  const existingTitles = loadExistingTitleSet(topItems, collectionKeys);
  const plans = orphans.map((attachment) => {
    const metadata = inferMetadata(attachment);
    return {
      attachment,
      metadata,
      existingMatch: existingTitles.has(normalizeTitle(metadata.title)),
    };
  });
  const importPlans = plans.filter((plan) => !plan.existingMatch);

  console.log(`Found ${plans.length} top-level PDF attachment(s) without parent items.`);
  console.log(`${importPlans.length} will be imported as parent record(s); ${plans.length - importPlans.length} appear to already have a matching parent title.`);
  printPlans(plans);

  const missingFiles = importPlans.filter((plan) => !plan.metadata.filePath);
  if (missingFiles.length > 0) {
    console.log(`\nWarning: ${missingFiles.length} item(s) have no readable local PDF path and will import metadata only.`);
  }

  const bibtex = writeImportBib(importPlans);
  console.log(`\nPrepared import file: ${path.resolve(IMPORT_BIB)}`);

  if (importPlans.length === 0) {
    console.log("Nothing new to import.");
    return;
  }

  if (!APPLY) {
    console.log("\nDry run only. Re-run with --apply after selecting the target collection in Zotero.");
    console.log(`Recommended target collection: ${collectionName}`);
    console.log("PowerShell example:");
    console.log("powershell -ExecutionPolicy Bypass -File .\\repair-zotero-pdf-parents.ps1 -Apply");
    return;
  }

  step("Checking selected Zotero import target");
  const selected = await getSelectedCollection(baseUrl);
  const selectedName = selectedCollectionName(selected);
  console.log(`Current Zotero selection: ${selectedName || "(unknown)"}`);
  if (!ALLOW_SELECTED_COLLECTION && selectedName !== collectionName) {
    throw new Error(
      `Select "${collectionName}" in Zotero before applying. Current selection is "${selectedName}". ` +
        "This protects against importing all repaired parent records into the wrong collection. " +
        "Use --allow-selected-collection only if this target is intentional.",
    );
  }

  step("Importing inferred parent records through Zotero Connector");
  const result = await importBibtex(baseUrl, bibtex);
  console.log(`Connector import session: ${result.session}`);
  if (result.text.trim()) {
    console.log(result.text.trim().slice(0, 1000));
  }

  step("Done");
  console.log(`Imported ${importPlans.length} inferred parent record(s).`);
  console.log("The original top-level PDFs may still be visible in Zotero; the imported records include the PDF path and are tagged needs-metadata-review.");
  console.log("Next run:");
  console.log("powershell -ExecutionPolicy Bypass -File .\\scripts\\references\\sync-kb.ps1");
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
