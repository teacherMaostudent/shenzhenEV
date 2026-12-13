#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { correctReferences } from "./reference-corrections.mjs";

const ROOT = fileURLToPath(new URL("../../", import.meta.url));
process.chdir(ROOT);

const BIB_PATH = path.join(ROOT, "raw", "notes", "references.bib");
const LOG_DIR = path.join(ROOT, "logs");

function splitEntries(text) {
  const entries = [];
  const startRegex = /^\uFEFF?@\w+\s*\{/gm;
  const starts = [...text.matchAll(startRegex)].map((match) => match.index);
  for (let i = 0; i < starts.length; i += 1) {
    const start = starts[i];
    const end = i + 1 < starts.length ? starts[i + 1] : text.length;
    entries.push(text.slice(start, end).trimEnd());
  }
  return entries;
}

function bibKey(entry) {
  return entry.match(/^@\w+\s*\{\s*([^,]+),/m)?.[1]?.trim() || "";
}

function hasHan(text) {
  return /[\u4e00-\u9fff]/u.test(text || "");
}

function hasMojibake(text) {
  return /[σΣτΘµ╜╕╛╖╣╢╡╔╩╬╠╟₧┐┤└┴┬┼─│┌┐┘└┴┬┼Γ∩é]/u.test(text || "");
}

function getField(entry, field) {
  const regex = new RegExp(`^\\s*${field}\\s*=\\s*\\{(.+?)\\},?\\s*$`, "im");
  return entry.match(regex)?.[1] || "";
}

function replaceOrInsertField(entry, field, value) {
  const escaped = escapeBibValue(value);
  const line = `\t${field} = {${escaped}},`;
  const regex = new RegExp(`^\\s*${field}\\s*=\\s*\\{.*\\},?\\s*$`, "im");
  if (regex.test(entry)) return entry.replace(regex, line);
  return entry.replace(/\n\}\s*$/m, `\n${line}\n}`);
}

function escapeBibValue(value) {
  return String(value || "")
    .replace(/[{}]/g, (match) => `\\${match}`)
    .replace(/\r?\n/g, " ");
}

function normalizeBibPath(value) {
  return String(value || "")
    .replaceAll("\\\\", "\\")
    .replace(/([A-Za-z])\\:/g, "$1:");
}

function toBibPath(filePath) {
  return String(filePath || "")
    .replace(/\\/g, "\\\\")
    .replace(/^([A-Za-z]):/, "$1\\:");
}

function pdfPathsFromEntry(entry) {
  const normalized = normalizeBibPath(entry);
  return [...normalized.matchAll(/[A-Za-z]:\\[^;}]+?\.pdf/gi)].map((match) => match[0]);
}

function storageKeyFromPath(filePath) {
  return filePath.match(/\\Zotero\\storage\\([^\\]+)\\/i)?.[1] || "";
}

function pdfsInStorageDir(filePath) {
  const key = storageKeyFromPath(filePath);
  if (!key) return [];
  const storageRoot = filePath.slice(0, filePath.toLowerCase().indexOf(`\\storage\\${key.toLowerCase()}\\`) + "\\storage".length);
  const dir = path.join(storageRoot, key);
  if (!fs.existsSync(dir)) return [];
  return fs
    .readdirSync(dir, { withFileTypes: true })
    .filter((item) => item.isFile() && item.name.toLowerCase().endsWith(".pdf"))
    .map((item) => path.join(dir, item.name));
}

function cleanStem(filePath) {
  return path
    .basename(filePath, path.extname(filePath))
    .replace(/\s+-\s+\u526f\u672c$/u, "")
    .replace(/\s+/g, " ")
    .trim();
}

function inferMetadataFromFile(filePath) {
  const stem = cleanStem(filePath);
  let title = stem;
  let author = "";
  let year = "";

  const yearPrefix = title.match(/^(19\d{2}|20\d{2})\s*-\s*(.+)$/);
  if (yearPrefix) {
    year = yearPrefix[1];
    title = yearPrefix[2].trim();
  }

  const underscore = title.lastIndexOf("_");
  if (underscore > 0 && underscore < title.length - 1) {
    const tail = title.slice(underscore + 1).trim();
    if (tail.length <= 18 && hasHan(tail)) {
      author = tail;
      title = title.slice(0, underscore).trim();
    }
  }

  return {
    title,
    author,
    year,
    language: hasHan(`${title}${author}`) ? "zh" : "",
  };
}

function chooseReplacementPath(entry, filePath) {
  if (fs.existsSync(filePath)) return "";
  const candidates = pdfsInStorageDir(filePath);
  if (candidates.length === 1) return candidates[0];
  const oldStem = path.basename(filePath, ".pdf").toLowerCase();
  const scored = candidates
    .map((candidate) => ({
      candidate,
      score: oldStem && path.basename(candidate, ".pdf").toLowerCase().includes(oldStem) ? 2 : hasHan(candidate) ? 1 : 0,
    }))
    .sort((a, b) => b.score - a.score);
  if (scored.length > 0 && scored[0].score > 0) return scored[0].candidate;
  if (candidates.length > 0 && hasMojibake(entry)) return candidates[0];
  return "";
}

function repairEntry(entry) {
  let out = entry;
  let fixedPath = false;
  let fixedMetadata = false;
  let fixedLanguage = false;
  const replacements = [];

  for (const filePath of pdfPathsFromEntry(entry)) {
    const replacement = chooseReplacementPath(entry, filePath);
    if (!replacement) continue;
    replacements.push(replacement);
    fixedPath = true;
  }

  if (replacements.length > 0) {
    const fileField = replacements
      .map((filePath) => `PDF:${toBibPath(filePath)}:application/pdf`)
      .join(";");
    out = replaceOrInsertField(out, "file", fileField);
  }

  const bestFilePath = replacements[0] || pdfPathsFromEntry(out).find((filePath) => fs.existsSync(filePath)) || "";
  const metadata = bestFilePath ? inferMetadataFromFile(bestFilePath) : null;
  const currentTitle = getField(out, "title");
  const currentAuthor = getField(out, "author");
  const currentLanguage = getField(out, "language").toLowerCase();
  const shouldTrustFilename =
    metadata?.language === "zh" &&
    (hasMojibake(currentTitle) ||
      hasMojibake(currentAuthor) ||
      out.includes("auto-created-parent") ||
      currentLanguage === "zn");

  if (shouldTrustFilename && metadata.title) {
    out = replaceOrInsertField(out, "title", metadata.title);
    fixedMetadata = true;
  }
  if (shouldTrustFilename && metadata.author) {
    out = replaceOrInsertField(out, "author", metadata.author);
    fixedMetadata = true;
  }
  if (metadata?.year && !getField(out, "year")) {
    out = replaceOrInsertField(out, "year", metadata.year);
    fixedMetadata = true;
  }
  if (currentLanguage === "zn" || (shouldTrustFilename && metadata.language === "zh")) {
    out = replaceOrInsertField(out, "language", "zh");
    fixedLanguage = true;
  }
  if (hasHan(getField(out, "title")) && getField(out, "language").toLowerCase() !== "zh") {
    out = replaceOrInsertField(out, "language", "zh");
    fixedLanguage = true;
  }

  return {
    entry: out,
    fixedPath,
    fixedMetadata,
    fixedLanguage,
    unresolved: pdfPathsFromEntry(out).filter((filePath) => !fs.existsSync(filePath)),
  };
}

function timestamp() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
}

function main() {
  if (!fs.existsSync(BIB_PATH)) {
    throw new Error(`Missing ${path.relative(ROOT, BIB_PATH)}`);
  }

  const original = fs.readFileSync(BIB_PATH, "utf8");
  const firstEntryIndex = original.search(/^\uFEFF?@\w+\s*\{/m);
  const prefix = firstEntryIndex > 0 ? original.slice(0, firstEntryIndex).trim() : "";
  const entries = splitEntries(original);
  let fixedPaths = 0;
  let fixedMetadata = 0;
  let fixedLanguages = 0;
  const unresolved = [];

  const repairedEntries = entries.map((entry) => {
    const result = repairEntry(entry);
    if (result.fixedPath) fixedPaths += 1;
    if (result.fixedMetadata) fixedMetadata += 1;
    if (result.fixedLanguage) fixedLanguages += 1;
    for (const missing of result.unresolved) unresolved.push({ key: bibKey(result.entry), path: missing });
    return result.entry;
  });

  const repaired = correctReferences(`${prefix ? `${prefix}\n\n` : ""}${repairedEntries.join("\n\n")}\n`);
  if (repaired !== original) {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    const backup = path.join(LOG_DIR, `references.bib.${timestamp()}.bak`);
    fs.writeFileSync(backup, original, "utf8");
    fs.writeFileSync(BIB_PATH, repaired, "utf8");
    console.log(`Repaired ${path.relative(ROOT, BIB_PATH)}; backup: ${path.relative(ROOT, backup)}`);
  } else {
    console.log(`${path.relative(ROOT, BIB_PATH)} already looks repaired.`);
  }

  console.log(`- entries scanned: ${entries.length}`);
  console.log(`- file fields repaired: ${fixedPaths}`);
  console.log(`- metadata fields repaired: ${fixedMetadata}`);
  console.log(`- language fields repaired: ${fixedLanguages}`);
  console.log(`- unresolved missing paths: ${unresolved.length}`);
  for (const item of unresolved.slice(0, 20)) {
    console.log(`  - ${item.key}: ${item.path}`);
  }
}

main();
