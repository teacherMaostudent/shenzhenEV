import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dataDir = path.join(root, "outputs_full_system", "intermediate");
const reportDir = path.join(root, "outputs_full_system");
const outDir = path.join(root, "figures", "poi");

const categories = [
  ["poi_commercial", "商业服务", "#2F5597"],
  ["poi_residential", "居住生活", "#10B981"],
  ["poi_transport", "交通设施", "#64748B"],
  ["poi_public", "公共服务", "#8B5CF6"],
  ["poi_industry", "产业办公", "#475569"],
  ["poi_charging", "充电供给", "#F28E2B"],
];

function parseCsv(text) {
  const rows = [];
  let cell = "";
  let row = [];
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    const next = text[i + 1];
    if (ch === '"' && quoted && next === '"') {
      cell += '"';
      i += 1;
    } else if (ch === '"') {
      quoted = !quoted;
    } else if (ch === "," && !quoted) {
      row.push(cell);
      cell = "";
    } else if ((ch === "\n" || ch === "\r") && !quoted) {
      if (ch === "\r" && next === "\n") i += 1;
      row.push(cell);
      if (row.some((value) => value.length > 0)) rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  if (cell.length || row.length) {
    row.push(cell);
    rows.push(row);
  }
  const header = rows.shift();
  return rows.map((values) => Object.fromEntries(header.map((key, index) => [key, values[index] ?? ""])));
}

function readCsv(file) {
  return parseCsv(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
}

function num(row, key) {
  const value = Number(row?.[key] ?? 0);
  return Number.isFinite(value) ? value : 0;
}

function escapeXml(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" }[ch]));
}

function fmt(value) {
  return Math.round(value).toLocaleString("en-US");
}

function blue(v) {
  const t = Math.max(0, Math.min(1, v));
  const a = [239, 246, 255];
  const b = [29, 78, 216];
  const r = Math.round(a[0] + (b[0] - a[0]) * t);
  const g = Math.round(a[1] + (b[1] - a[1]) * t);
  const c = Math.round(a[2] + (b[2] - a[2]) * t);
  return `rgb(${r},${g},${c})`;
}

function percentText(value, total) {
  const pct = value / total * 100;
  return pct > 0 && pct < 0.1 ? "<0.1%" : `${pct.toFixed(1)}%`;
}

function svgShell(width, height, title, body) {
  return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeXml(title)}">
<defs>
  <linearGradient id="bluebar" x1="0" x2="0" y1="1" y2="0">
    <stop offset="0%" stop-color="#EFF6FF"/>
    <stop offset="50%" stop-color="#60A5FA"/>
    <stop offset="100%" stop-color="#1D4ED8"/>
  </linearGradient>
</defs>
<rect width="${width}" height="${height}" fill="#ffffff"/>
<style>
  * { stroke-width: 0.67px; }
  text { font-family: "Times New Roman", "FangSong", "SimSun", serif; font-size: 14px; font-weight: 400; fill: #1F2937; }
  .title { font-size: 14px; font-weight: 400; }
  .label { font-size: 14px; fill: #475569; }
  .small { font-size: 14px; fill: #4B5563; }
  .tick { font-size: 14px; fill: #64748B; }
</style>
${body}
</svg>`;
}

function wrapHtml(svg, width, height) {
  return `<!doctype html><html><head><meta charset="utf-8">
<style>@page{size:${width}px ${height}px;margin:0}html,body{margin:0;width:${width}px;height:${height}px}svg{display:block}</style>
</head><body>${svg}</body></html>`;
}

function writeFigure(name, width, height, svg) {
  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(path.join(outDir, `${name}.svg`), svg, "utf8");
  fs.writeFileSync(path.join(outDir, `${name}.html`), wrapHtml(svg, width, height), "utf8");
}

function convexHull(points) {
  const unique = [...new Map(points.map((p) => [`${p[0]},${p[1]}`, p])).values()].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (unique.length <= 2) return unique;
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [];
  for (const p of unique) {
    while (lower.length >= 2 && cross(lower.at(-2), lower.at(-1), p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper = [];
  for (const p of unique.slice().reverse()) {
    while (upper.length >= 2 && cross(upper.at(-2), upper.at(-1), p) <= 0) upper.pop();
    upper.push(p);
  }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

const candidates = readCsv(path.join(dataDir, "08_candidate_sites_and_constraints.csv"));
const poiRows = readCsv(path.join(dataDir, "08b_amap_poi_features.csv"));
const recommended = readCsv(path.join(reportDir, "recommended_sites.csv"));
const poiById = new Map(poiRows.map((row) => [Math.round(num(row, "candidate_id")), row]));
const recIds = new Set(recommended.map((row) => Math.round(num(row, "site_id"))));
const rows = candidates.map((candidate) => {
  const siteId = Math.round(num(candidate, "site_id"));
  const poi = poiById.get(siteId);
  const item = {
    site_id: siteId,
    lon: num(candidate, "lon"),
    lat: num(candidate, "lat"),
    has_poi: Boolean(poi),
    is_recommended: recIds.has(siteId),
    poi_total: num(poi, "poi_total"),
    poi_mix_index: num(poi, "poi_mix_index"),
  };
  for (const [key] of categories) item[key] = num(poi, key);
  return item;
});
const hasPoi = rows.filter((row) => row.has_poi);
const rec = rows.filter((row) => row.is_recommended).sort((a, b) => a.site_id - b.site_id);

function categoryDistribution() {
  const width = 1200;
  const height = 720;
  const left = 180;
  const right = 1070;
  const top = 118;
  const rowH = 78;
  const totals = categories.map(([key]) => hasPoi.reduce((sum, row) => sum + row[key], 0));
  const total = totals.reduce((a, b) => a + b, 0) || 1;
  const logMin = Math.log10(3);
  const logMax = Math.log10(Math.max(...totals) * 1.6);
  const x = (value) => left + ((Math.log10(Math.max(value, 3)) - logMin) / (logMax - logMin)) * (right - left);
  let body = `<text x="${left}" y="54" class="title">候选站点 1000 m 半径 POI 类别构成</text>`;
  body += `<text x="${left}" y="86" class="small">横轴采用对数坐标，同时展示商业服务主导与小类 POI 差异</text>`;
  for (const tick of [10, 100, 1000, 10000]) {
    const tx = x(tick);
    body += `<line x1="${tx}" y1="${top - 18}" x2="${tx}" y2="${top + rowH * 6 - 22}" stroke="#E2E8F0"/>`;
    body += `<text x="${tx}" y="${top + rowH * 6 + 4}" class="tick" text-anchor="middle">${fmt(tick)}</text>`;
  }
  categories.forEach(([, label, color], index) => {
    const value = totals[index];
    const y = top + index * rowH;
    const bx = x(value);
    body += `<text x="${left - 20}" y="${y + 26}" class="label" text-anchor="end">${label}</text>`;
    body += `<rect x="${left}" y="${y + 4}" width="${Math.max(3, bx - left)}" height="38" rx="3" fill="${color}"/>`;
    body += `<text x="${bx + 12}" y="${y + 30}" class="label">${fmt(value)}（${percentText(value, total)}）</text>`;
  });
  body += `<line x1="${left}" y1="${top + rowH * 6 - 18}" x2="${right}" y2="${top + rowH * 6 - 18}" stroke="#94A3B8"/>`;
  body += `<text x="${(left + right) / 2}" y="${height - 36}" class="label" text-anchor="middle">POI 数量/个（对数坐标）</text>`;
  writeFigure("fig_poi_category_distribution", width, height, svgShell(width, height, "POI 类别构成", body));
}

function spatialDistribution() {
  const width = 1200;
  const height = 820;
  const left = 95;
  const right = 1010;
  const top = 105;
  const bottom = 735;
  const lonMin = Math.min(...rows.map((r) => r.lon));
  const lonMax = Math.max(...rows.map((r) => r.lon));
  const latMin = Math.min(...rows.map((r) => r.lat));
  const latMax = Math.max(...rows.map((r) => r.lat));
  const lonPad = (lonMax - lonMin) * 0.06;
  const latPad = (latMax - latMin) * 0.06;
  const x = (lon) => left + ((lon - lonMin + lonPad) / (lonMax - lonMin + lonPad * 2)) * (right - left);
  const y = (lat) => bottom - ((lat - latMin + latPad) / (latMax - latMin + latPad * 2)) * (bottom - top);
  const maxCommercial = Math.max(...hasPoi.map((r) => r.poi_commercial)) || 1;
  const hull = convexHull(rows.map((r) => [x(r.lon), y(r.lat)]));
  let body = `<text x="${left}" y="56" class="title">候选站点商业 POI 强度与推荐站点空间分布</text>`;
  body += `<text x="${left}" y="86" class="small">颜色表示商业 POI 归一化强度，橙色空心圆表示最终推荐站点</text>`;
  body += `<rect x="${left}" y="${top}" width="${right - left}" height="${bottom - top}" fill="#F8FAFC" stroke="#94A3B8"/>`;
  for (let i = 0; i <= 5; i += 1) {
    const gx = left + (right - left) * i / 5;
    const gy = top + (bottom - top) * i / 5;
    body += `<line x1="${gx}" y1="${top}" x2="${gx}" y2="${bottom}" stroke="#E2E8F0"/>`;
    body += `<line x1="${left}" y1="${gy}" x2="${right}" y2="${gy}" stroke="#E2E8F0"/>`;
  }
  body += `<polygon points="${hull.map((p) => p.join(",")).join(" ")}" fill="#EAF3F8" opacity="0.55" stroke="#CBD5E1" stroke-width="2"/>`;
  for (const row of hasPoi.filter((r) => !r.is_recommended)) {
    const v = row.poi_commercial / maxCommercial;
    const radius = 4 + Math.sqrt(row.poi_total) * 0.58;
    body += `<circle cx="${x(row.lon).toFixed(2)}" cy="${y(row.lat).toFixed(2)}" r="${radius.toFixed(2)}" fill="${blue(v)}" opacity="0.62"/>`;
  }
  const offsets = [[18, -16], [22, 4], [18, 18], [-22, -14], [-24, 6], [-22, 18], [0, -24], [0, 24], [30, -8], [30, 12], [-32, -6], [-32, 14]];
  rec.forEach((row, index) => {
    const cx = x(row.lon);
    const cy = y(row.lat);
    const [dx, dy] = offsets[index % offsets.length];
    body += `<circle cx="${cx.toFixed(2)}" cy="${cy.toFixed(2)}" r="10" fill="#FFFFFF" fill-opacity="0.55" stroke="#F28E2B" stroke-width="4"/>`;
    body += `<line x1="${cx.toFixed(2)}" y1="${cy.toFixed(2)}" x2="${(cx + dx).toFixed(2)}" y2="${(cy + dy).toFixed(2)}" stroke="#F28E2B" stroke-width="1"/>`;
    body += `<rect x="${(cx + dx - 20).toFixed(2)}" y="${(cy + dy - 13).toFixed(2)}" width="40" height="22" rx="4" fill="#FFFFFF" stroke="#F28E2B" stroke-width="1.4"/>`;
    body += `<text x="${(cx + dx).toFixed(2)}" y="${(cy + dy + 4).toFixed(2)}" class="small" text-anchor="middle" fill="#9A3412">C${String(row.site_id).padStart(3, "0")}</text>`;
  });
  body += `<text x="${(left + right) / 2}" y="${height - 28}" class="label" text-anchor="middle">经度</text>`;
  body += `<text x="28" y="${(top + bottom) / 2}" class="label" transform="rotate(-90 28 ${(top + bottom) / 2})" text-anchor="middle">纬度</text>`;
  body += `<rect x="1060" y="170" width="28" height="430" fill="url(#bluebar)" stroke="#94A3B8"/>`;
  body += `<text x="1108" y="176" class="tick">1.0</text><text x="1108" y="604" class="tick">0.0</text>`;
  body += `<text x="1145" y="385" class="label" transform="rotate(-90 1145 385)" text-anchor="middle">商业 POI 强度（归一化）</text>`;
  body += `<circle cx="943" cy="67" r="10" fill="#FFFFFF" fill-opacity="0.55" stroke="#F28E2B" stroke-width="4"/><text x="965" y="73" class="label">推荐站点</text>`;
  body += `<text x="${left + 10}" y="${bottom - 12}" class="small">底图：候选点经纬度外包络与坐标参考网</text>`;
  writeFigure("fig_poi_spatial_distribution", width, height, svgShell(width, height, "POI 空间分布", body));
}

function siteProfileHeatmap() {
  const width = 1200;
  const height = 860;
  const left = 155;
  const top = 145;
  const cellW = 128;
  const cellH = 52;
  const maxByKey = categories.map(([key]) => Math.max(...rows.map((r) => r[key])) || 1);
  let body = `<text x="${left}" y="54" class="title">最终推荐站点 POI 功能画像热力图</text>`;
  body += `<text x="${left}" y="84" class="small">数字为 1000 m 半径原始 POI 计数，颜色为按指标归一化后的强度。</text>`;
  body += `<text x="${left}" y="106" class="small">灰色行表示该站点无有效 POI 返回。</text>`;
  categories.forEach(([, label], col) => {
    body += `<text x="${left + col * cellW + cellW / 2}" y="${top - 22}" class="label" text-anchor="middle">${label}</text>`;
  });
  rec.forEach((row, rowIndex) => {
    const y0 = top + rowIndex * cellH;
    body += `<text x="${left - 18}" y="${y0 + 32}" class="label" text-anchor="end">C${String(row.site_id).padStart(3, "0")}</text>`;
    if (!row.has_poi) {
      body += `<rect x="${left}" y="${y0}" width="${cellW * categories.length}" height="${cellH}" fill="#E5E7EB" stroke="#FFFFFF"/>`;
      body += `<rect x="${left + cellW * 2 - 10}" y="${y0 + 12}" width="${cellW * 2 + 20}" height="28" rx="5" fill="#F8FAFC" stroke="#CBD5E1"/>`;
      body += `<text x="${left + cellW * 3}" y="${y0 + 32}" class="small" text-anchor="middle">无 POI 数据</text>`;
      return;
    }
    categories.forEach(([key], col) => {
      const value = row[key];
      const v = value / maxByKey[col];
      const x0 = left + col * cellW;
      body += `<rect x="${x0}" y="${y0}" width="${cellW}" height="${cellH}" fill="${blue(v)}" stroke="#FFFFFF"/>`;
      body += `<text x="${x0 + cellW / 2}" y="${y0 + 32}" class="label" text-anchor="middle" style="fill:${v > 0.72 ? "#FFFFFF" : "#111827"}">${fmt(value)}</text>`;
    });
  });
  const barX = left + cellW * categories.length + 45;
  body += `<rect x="${barX}" y="${top}" width="28" height="${cellH * rec.length}" fill="url(#bluebar)" stroke="#94A3B8"/>`;
  body += `<text x="${barX + 45}" y="${top + 5}" class="tick">1.0</text><text x="${barX + 45}" y="${top + cellH * rec.length}" class="tick">0.0</text>`;
  body += `<text x="${barX + 78}" y="${top + cellH * rec.length / 2}" class="label" transform="rotate(-90 ${barX + 78} ${top + cellH * rec.length / 2})" text-anchor="middle">归一化强度</text>`;
  writeFigure("fig_poi_site_profile_heatmap", width, height, svgShell(width, height, "POI 热力图", body));
}

categoryDistribution();
spatialDistribution();
siteProfileHeatmap();
console.log("Rendered POI SVG/HTML figures to", outDir);
