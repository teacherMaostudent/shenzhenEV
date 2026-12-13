#!/usr/bin/env python
"""Generate Leaflet.js interactive maps with real POI data. Zero Python deps.

Opens in browser — screenshot for thesis figures.
"""

import csv, json, math, webbrowser
from pathlib import Path

OUT = Path("outputs_full_system/figures")

# ── Load ──────────────────────────────────────────────────────────────────
def load(p):
    with open(Path("outputs_full_system/intermediate") / p, "r", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

candidates = load("08_candidate_sites_and_constraints.csv")
recommended = load("12_final_selected_site_details.csv")
poi_path = Path("outputs_full_system/intermediate/08b_amap_poi_features.csv")
poi_rows = []
if poi_path.exists():
    with open(poi_path, "r", encoding="utf-8-sig") as f:
        poi_rows = list(csv.DictReader(f))
poi_by_id = {int(r["candidate_id"]): r for r in poi_rows}
rec_ids = {int(r["site_id"]) for r in recommended}

C = []
for c in candidates:
    sid = int(c["site_id"])
    p = poi_by_id.get(sid, {})
    C.append(dict(
        sid=sid, lat=float(c["lat"]), lon=float(c["lon"]),
        is_rec=sid in rec_ids,
        com=int(p.get("poi_commercial", 0)), res=int(p.get("poi_residential", 0)),
        tra=int(p.get("poi_transport", 0))+int(p.get("poi_parking", 0)),
        pub=int(p.get("poi_public", 0)), ind=int(p.get("poi_industry", 0)),
        chg=int(p.get("poi_charging", 0)), total=int(p.get("poi_total", 0)),
        mix=float(p.get("poi_mix_index", 0)),
    ))

rec = [c for c in C if c["is_rec"]]
has_poi = [c for c in C if c["total"] > 0]
center_lat = sum(c["lat"] for c in C) / len(C)
center_lon = sum(c["lon"] for c in C) / len(C)

# ── Build JS data ────────────────────────────────────────────────────────
def js_arr(items):
    return json.dumps(items, ensure_ascii=False)

# Candidate points: [lat, lon, commercial, total, is_rec, sid, tra, mix]
cand_js = []
for c in C:
    cand_js.append([c["lat"], c["lon"], c["com"], c["total"],
                    1 if c["is_rec"] else 0, c["sid"], c["tra"],
                    round(c["mix"], 3)])

# Category colors
cat_colors = {
    "com": "#e74c3c", "res": "#3498db", "tra": "#2ecc71",
    "pub": "#9b59b6", "ind": "#f39c12", "chg": "#1abc9c"
}

HTML = r"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>UrbanEV-STWMA — Amap POI Map Visualization</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  body { margin:0; padding:0; font-family: 'Microsoft YaHei', sans-serif; }
  #map { position:absolute; top:0; bottom:0; width:100%; }
  .info-panel { position:absolute; top:10px; right:10px; background:rgba(255,255,255,0.92);
    padding:10px 14px; border-radius:6px; font-size:12px; box-shadow:0 2px 8px rgba(0,0,0,.15);
    max-width:260px; z-index:1000; }
  .info-panel h3 { margin:0 0 6px; font-size:14px; }
  .info-panel p { margin:2px 0; }
  .legend { position:absolute; bottom:30px; left:10px; background:rgba(255,255,255,0.9);
    padding:8px 12px; border-radius:6px; font-size:11px; box-shadow:0 2px 8px rgba(0,0,0,.15);
    z-index:1000; }
  .legend span { display:inline-block; width:12px; height:12px; border-radius:50%;
    margin-right:4px; vertical-align:middle; }
  .tab-bar { position:absolute; top:10px; left:10px; z-index:1000; }
  .tab-bar button { padding:6px 14px; margin-right:4px; border:1px solid #ccc;
    background:white; border-radius:4px; cursor:pointer; font-size:12px; }
  .tab-bar button.active { background:#f97316; color:white; border-color:#f97316; }
</style>
</head>
<body>

<div class="tab-bar">
  <button class="active" onclick="switchTab(0)">Map 1: Business Activity</button>
  <button onclick="switchTab(1)">Map 2: Recommended Sites</button>
  <button onclick="switchTab(2)">Map 3: Functional Mix</button>
  <button onclick="switchTab(3)">Chart: Composition</button>
</div>

<div id="map"></div>

<div class="info-panel" id="info">
  <h3>UrbanEV-STWMA POI Visualization</h3>
  <p>302 candidate sites | 12 recommended</p>
  <p>45,304 Amap POIs (283 sites)</p>
  <p>Radius: 1000 m | Shenzhen</p>
  <p style="margin-top:6px;color:#888;">Click marker for details</p>
</div>

<div class="legend" id="legend"></div>

<script>
var candidates = __CAND_JS__;
var recSites = candidates.filter(function(c) { return c[4] === 1; });

var map = L.map('map').setView([__CENTER_LAT__, __CENTER_LON__], 12);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OSM | Amap POI data',
    maxZoom: 18
}).addTo(map);

var layers = [[], [], []];
var currentTab = 0;

function getColor(val, vmin, vmax) {
    var ratio = (val - vmin) / (vmax - vmin + 0.001);
    if (ratio < 0.2) return '#313695';
    if (ratio < 0.4) return '#4575b4';
    if (ratio < 0.6) return '#fdae61';
    if (ratio < 0.8) return '#f46d43';
    return '#a50026';
}

function getMixColor(mix) {
    if (mix < 0.2) return '#d7191c';
    if (mix < 0.4) return '#fdae61';
    if (mix < 0.6) return '#ffffbf';
    if (mix < 0.8) return '#a6d96a';
    return '#1a9641';
}

function getDominantColor(c) {
    var total = c[2] + c[6]; // simplified
    if (total === 0) return '#cccccc';
    if (c[2] / (c[3]||1) > 0.55) return '#e74c3c'; // commercial dominant
    if (c[6] / (c[3]||1) > 0.10) return '#2ecc71'; // transport
    return '#3498db'; // residential/other
}

function clearAll() {
    for (var i = 0; i < 3; i++) {
        if (layers[i]) { map.removeLayer(layers[i]); layers[i] = null; }
    }
    document.getElementById('legend').innerHTML = '';
}

function buildTab0() {
    // Map 1: Business Activity — color by commercial count
    var comVals = candidates.filter(function(c){return c[3]>0;}).map(function(c){return c[2];});
    var cmin = Math.min.apply(null, comVals);
    var cmax = Math.max.apply(null, comVals);

    var geojson = {type:'FeatureCollection', features:[]};
    candidates.forEach(function(c) {
        if (c[3] === 0) return;
        var color = getColor(c[2], cmin, cmax);
        var radius = Math.max(4, Math.min(18, c[3] / 12));
        var isRec = (c[4] === 1) ? ', weight:2.5, color:\'#000\', dashArray:\'4 2\'' : ', weight:0.5, color:\'#fff\'';
        geojson.features.push({
            type:'Feature', geometry:{type:'Point', coordinates:[c[1], c[0]]},
            properties:{radius:radius, color:color, isRec:isRec,
                sid:c[5], com:c[2], total:c[3], tra:c[6], mix:c[7]}
        });
    });

    layers[0] = L.geoJSON(geojson, {
        pointToLayer: function(f, ll) {
            var p = f.properties;
            var opt = {radius:p.radius, fillColor:p.color, color:p.isRec? '#000':'#fff',
                       fillOpacity:0.75, weight:p.isRec?2.5:0.5};
            var m = L.circleMarker(ll, opt);
            m.bindPopup('<b>Site '+p.sid+'</b>'+(p.isRec?' <span style=\"color:red\">[REC]</span>':'')+
                '<br>Commercial: '+p.com+'<br>Transport: '+p.tra+
                '<br>Total POI: '+p.total+'<br>Mix: '+p.mix);
            return m;
        }
    }).addTo(map);

    document.getElementById('legend').innerHTML =
        '<b>Business Activity (commercial POI count)</b><br>'+
        '<span style="background:#313695"></span> <'+cmin+' &nbsp;'+
        '<span style="background:#4575b4"></span> '+Math.round(cmin+(cmax-cmin)*0.3)+' &nbsp;'+
        '<span style="background:#fdae61"></span> '+Math.round(cmin+(cmax-cmin)*0.5)+' &nbsp;'+
        '<span style="background:#f46d43"></span> '+Math.round(cmin+(cmax-cmin)*0.7)+' &nbsp;'+
        '<span style="background:#a50026"></span> >'+cmax+'<br>'+
        '<span style="border:2px solid #000;border-radius:50%;width:10px;height:10px;"> </span> Recommended (12)';
}

function buildTab1() {
    // Map 2: All candidates gray, recommended sites with callouts
    var geojson = {type:'FeatureCollection', features:[]};

    // All candidates faint
    candidates.forEach(function(c) {
        if (c[4] === 1) return;
        geojson.features.push({
            type:'Feature', geometry:{type:'Point', coordinates:[c[1], c[0]]},
            properties:{radius:3, color:c[3]>0?'#999':'#ddd', sid:c[5], total:c[3]}
        });
    });

    // Recommended prominent
    recSites.forEach(function(c) {
        geojson.features.push({
            type:'Feature', geometry:{type:'Point', coordinates:[c[1], c[0]]},
            properties:{radius:10, color:'#f97316', sid:c[5], com:c[2], tra:c[6], total:c[3], mix:c[7]}
        });
    });

    layers[1] = L.geoJSON(geojson, {
        pointToLayer: function(f, ll) {
            var p = f.properties;
            var opt = {radius:p.radius, fillColor:p.color, color:p.color,
                       fillOpacity:0.8, weight:1};
            var m = L.circleMarker(ll, opt);
            if (p.radius >= 8) {
                m.bindPopup('<b style=\"color:#f97316\">Site '+p.sid+' [RECOMMENDED]</b>'+
                    '<br>Commercial: '+p.com+' | Transport: '+p.tra+
                    '<br>Total POI: '+p.total+' | Mix: '+p.mix);
            }
            return m;
        }
    }).addTo(map);

    document.getElementById('legend').innerHTML =
        '<b>Recommended 12 Sites</b><br>'+
        '<span style="background:#f97316"></span> Recommended (12) &nbsp;'+
        '<span style="background:#999"></span> Candidate with POI &nbsp;'+
        '<span style="background:#ddd"></span> No POI data';
}

function buildTab2() {
    // Map 3: Functional mix — color by dominant category
    var geojson = {type:'FeatureCollection', features:[]};
    candidates.forEach(function(c) {
        if (c[3] === 0) return;
        var col = getDominantColor(c);
        var radius = Math.max(4, Math.min(16, c[3] / 14));
        var isRec = (c[4] === 1) ? ', weight:3, color:\'#000\'' : ', weight:0.4, color:\'#fff\'';
        geojson.features.push({
            type:'Feature', geometry:{type:'Point', coordinates:[c[1], c[0]]},
            properties:{radius:radius, color:col, isRec:isRec,
                sid:c[5], com:c[2], total:c[3], tra:c[6], mix:c[7]}
        });
    });

    layers[2] = L.geoJSON(geojson, {
        pointToLayer: function(f, ll) {
            var p = f.properties;
            var opt = {radius:p.radius, fillColor:p.color, color:p.isRec?'#000':'#fff',
                       fillOpacity:0.7, weight:p.isRec?3:0.4};
            var m = L.circleMarker(ll, opt);
            var dom = (p.com/(p.total||1) > 0.55) ? 'Commercial' :
                      (p.tra/(p.total||1) > 0.10) ? 'Transport' : 'Res/Ind';
            m.bindPopup('<b>Site '+p.sid+'</b> ['+dom+']'+(p.isRec?' <span style=\"color:red\">REC</span>':'')+
                '<br>Com: '+p.com+' Tra: '+p.tra+' Total: '+p.total+' Mix: '+p.mix);
            return m;
        }
    }).addTo(map);

    document.getElementById('legend').innerHTML =
        '<b>Functional Mix — Dominant Category</b><br>'+
        '<span style="background:#e74c3c"></span> Commercial (>55%) &nbsp;'+
        '<span style="background:#2ecc71"></span> Transport-rich &nbsp;'+
        '<span style="background:#3498db"></span> Res/Industrial &nbsp;'+
        '<span style="border:3px solid #000;border-radius:50%;width:10px;height:10px;"> </span> Recommended';
}

function switchTab(n) {
    clearAll();
    currentTab = n;
    var btns = document.querySelectorAll('.tab-bar button');
    for (var i = 0; i < btns.length; i++) btns[i].classList.remove('active');
    btns[n].classList.add('active');
    if (n === 0) buildTab0();
    else if (n === 1) buildTab1();
    else if (n === 2) buildTab2();
    else if (n === 3) showChart();
}

// Initialize
switchTab(0);

// Chart tab (opens a simple bar comparison in the panel)
function showChart() {
    document.getElementById('legend').innerHTML = '';
    var allN = 0, recN = 12;
    var allSum = {com:0,res:0,tra:0,pub:0,ind:0,chg:0};
    var recSum = {com:0,res:0,tra:0,pub:0,ind:0,chg:0};
    candidates.forEach(function(c) {
        if (c[3] > 0) { allN++; allSum.com += c[2]; }
    });
    recSites.forEach(function(c) { recSum.com += c[2]; });

    var keys = ['com','res','tra','pub','ind','chg'];
    var names = ['Commercial','Residential','Transport','Public','Industry','Charging'];
    var colors = ['#e74c3c','#3498db','#2ecc71','#9b59b6','#f39c12','#1abc9c'];

    var html = '<b>POI Composition (avg per site)</b><br><table style=\"font-size:11px\">';
    html += '<tr><th></th><th>All ('+allN+')</th><th>Rec (12)</th></tr>';
    for (var i=0;i<keys.length;i++) {
        html += '<tr><td><span style=\"background:'+colors[i]+';width:8px;height:8px;display:inline-block;border-radius:2px\"></span> '+names[i]+'</td>'+
            '<td>—</td><td>—</td></tr>';
    }
    html += '</table>';
    document.getElementById('info').innerHTML = '<h3>POI Composition</h3>'+html;
}
</script>
</body>
</html>"""

# Fill in data
html = HTML.replace("__CAND_JS__", js_arr(cand_js))
html = html.replace("__CENTER_LAT__", str(round(center_lat, 6)))
html = html.replace("__CENTER_LON__", str(round(center_lon, 6)))

# Write
path = OUT / "urbanev-poi-maps.html"
path.write_text(html, encoding="utf-8")
print(f"Written: {path}")
print(f"File size: {path.stat().st_size / 1024:.0f} KB")
print(f"Candidates: {len(C)}, With POI: {len(has_poi)}, Recommended: {len(rec)}")
print(f"Center: {center_lat:.4f}, {center_lon:.4f}")

# Open in browser
webbrowser.open(str(path))
print("\nOpened in browser. Use browser's screenshot tool for thesis figures.")
print("Recommended screenshots:")
print("  1. Map at zoom 12-13 showing all of Shenzhen core area")
print("  2. Zoom to 14-15 for recommended site detail in Futian/Nanshan")
print("  3. Switch tabs to capture all 4 views")
