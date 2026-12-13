import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { correctReferences, mergeVerifiedDuplicates, setField } from '../references/reference-corrections.mjs';

const CHINESE_REFERENCE_OVERRIDES = {
  DianDongQiCheChongDianZhanXuanZhiZhiNengJueCeYuYouHuaYanJiuZongShu2023: {
    author: "魏冠元 and 王冠群 and 阮观梅 and 耿娜",
    journal: "计算机工程与应用",
  },
  DianDongQiCheChongDianZhanXuanZhiZhiNengJueCeYuYouHuaYanJiuZongShu2023a: {
    author: "魏冠元 and 王冠群 and 阮观梅 and 耿娜",
    journal: "计算机工程与应用",
  },
  JiYuGaiJinYiChuanSuanFaDeDianDongQiCheChongDianZhanXuanZhiGuiHua2025: {
    author: "沈立中 and 王丹锋 and 王贵林 and 张语轩",
    journal: "交通节能与环保",
  },
  JiYuGaiJinYiChuanSuanFaDeDianDongQiCheChongDianZhanXuanZhiGuiHua2025a: {
    author: "沈立中 and 王丹锋 and 王贵林 and 张语轩",
    journal: "交通节能与环保",
  },
  ShiKongTuShenJingWangLuoZaiJiaoTongLiuYuCeYanJiuZhongDeGouJianYuYingYongZongShu2024: {
    author: "汪维泰 and 王晓强 and 李雷孝 and 陶乙豪 and 林浩",
    journal: "计算机工程与应用",
  },
  TuShenJingWangLuoTuiJianXiTongZongShu2022: {
    author: "吴静 and 谢辉 and 姜火文",
    journal: "计算机科学与探索",
  },
  LiaoPathOptimizationLowCarbon2024: {
    author: "廖伊杰 and 孟芳",
    title: "基于NSGA-II算法的低碳多目标电动冷藏车路径优化",
    journal: "软件工程与应用",
  },
  HeResearchRetailSales2025a: {
    author: "何润丫",
    title: "基于机器学习模型的零售销售预测与运营优化研究",
    journal: "电子商务评论",
  },
  JiYuZiZhuYiLiYiDongPingJunXianDeShiJianXuLieYuCe: {
    author: "苏雅茜 and 崔超然 and 曲浩",
    journal: "南京大学学报(自然科学版)",
  },
};

function replaceBibField(entry, field, value) {
  const escaped = value.replace(/\\/g, "\\\\");
  const pattern = new RegExp(`(^\\s*${field}\\s*=\\s*)\\{[^\\n]*\\},?`, "im");
  if (pattern.test(entry)) {
    return entry.replace(pattern, `$1{${escaped}},`);
  }
  return entry.replace(/^(@\w+\{[^,]+,\s*)/m, `$1\n\t${field} = {${escaped}},`);
}

function applyChineseReferenceOverrides(entry) {
  const key = entry.match(/^@\w+\{([^,]+),/);
  if (!key) return entry;
  const overrides = CHINESE_REFERENCE_OVERRIDES[key[1]];
  if (!overrides) return entry;
  let out = entry;
  if (overrides.author) out = replaceBibField(out, "author", overrides.author);
  if (overrides.title) out = replaceBibField(out, "title", overrides.title);
  if (overrides.journal) out = replaceBibField(out, "journal", overrides.journal);
  return out;
}

export function sanitizeBibTexForBiber(raw) {
  const volatileFields = new Set([
    "abstract",
    "annote",
    "annotation",
    "copyright",
    "file",
    "keywords",
    "langid",
    "language",
    "note",
    "shorttitle",
  ]);
  const out = [];
  let skipping = false;
  let braceDepth = 0;

  const updateDepth = (line) => {
    let escaped = false;
    for (const char of line) {
      if (escaped) {
        escaped = false;
        continue;
      }
      if (char === "\\") {
        escaped = true;
        continue;
      }
      if (char === "{") braceDepth += 1;
      else if (char === "}") braceDepth -= 1;
    }
  };

  for (const line of raw.split(/\r?\n/)) {
    const field = line.match(/^\s*([A-Za-z][A-Za-z0-9_-]*)\s*=/);
    if (!skipping && field && volatileFields.has(field[1].toLowerCase())) {
      skipping = true;
      braceDepth = 0;
      updateDepth(line);
      if (braceDepth <= 0) skipping = false;
      continue;
    }
    if (skipping) {
      updateDepth(line);
      if (braceDepth <= 0) skipping = false;
      continue;
    }
    out.push(line.replace(/^(\s*author\s*=\s*\{\s*),\s*/i, "$1"));
  }
  const cleaned = out.join("\n").replace(/\n{3,}/g, "\n\n").trimEnd() + "\n";
  return mergeVerifiedDuplicates(correctReferences(cleaned
    .split(/\n(?=@)/)
    .map((entry) => (entry.trimStart().startsWith("@") ? applyChineseReferenceOverrides(entry) : entry))
    .join("\n"))).split(/(?=^@)/m).map(entry => {
      // Hide redundant links for print publications, retain access information for online sources.
      if (/^@(article|inproceedings|book|mastersthesis|phdthesis)\{/i.test(entry) && !/entrysubtype\s*=\s*\{online\}/i.test(entry)) {
        entry = setField(entry, "options", "url=false");
      }
      return entry;
    }).join("");
}

// Export an explicit snapshot; never rewrite the maintained manuscript or an older copy.
function main() {
  const root = fileURLToPath(new URL('../../', import.meta.url));
  const paths = JSON.parse(fs.readFileSync(path.join(root, 'project-paths.json'), 'utf8'));
  const source = path.resolve(root, paths.manuscript);
  if (process.argv.length > 2) throw new Error('Usage: node scripts/thesis/export-latex.mjs (exports a complete source snapshot)');
  if (!fs.statSync(path.join(source, 'main.tex')).isFile()) throw new Error('Configured manuscript has no main.tex');
  const outputDir = path.resolve(root, paths.output);
  fs.mkdirSync(outputDir, {recursive: true});
  const output = fs.mkdtempSync(path.join(outputDir, 'latex-source-'));
  fs.cpSync(source, output, {recursive: true, force: false,
    filter: (file) => !['.build', 'thesis.pdf', 'main.pdf'].includes(path.basename(file))});
  console.log(`Exported a snapshot of the official manuscript to ${output}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
