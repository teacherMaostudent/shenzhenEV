package local.mem;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.format.DateTimeParseException;
import java.util.*;
import java.util.stream.Collectors;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/result-analysis")
class ResultAnalysisApi {
    private final ResultAnalysis analysis;
    ResultAnalysisApi(ResultAnalysis analysis) { this.analysis = analysis; }
    @PostMapping Map<String,Object> generate(@RequestBody ResultAnalysis.Request request) { return analysis.generate(request, false); }
    @GetMapping("/{id}") Map<String,Object> read(@PathVariable String id) { return analysis.read(id); }
    @GetMapping("/{id}/{section}.csv") ResponseEntity<String> csv(@PathVariable String id, @PathVariable String section) {
        if (!Set.of("summary", "details").contains(section)) throw ResultAnalysis.bad("未知的报告版块");
        var rows = (List<?>)analysis.read(id).get(section);
        var keys = new LinkedHashSet<String>();
        for (Object row : rows) ((Map<?,?>)row).keySet().forEach(k -> keys.add(k.toString()));
        var export = new StringBuilder("﻿");
        export.append(keys.stream().map(ResultAnalysisApi::cell).collect(Collectors.joining(","))).append("\r\n");
        for (Object row : rows) export.append(keys.stream().map(k -> cell(((Map<?,?>)row).get(k)))
            .collect(Collectors.joining(","))).append("\r\n");
        return ResponseEntity.ok().header(HttpHeaders.CONTENT_DISPOSITION,"attachment; filename=urbanev-analysis-"+id+"-"+section+".csv")
            .contentType(new MediaType("text","csv",StandardCharsets.UTF_8)).body(export.toString());
    }
    private static String cell(Object value) {
        if (value == null) return "";
        String text = value.toString();
        if (value instanceof String && !text.isEmpty() && "=+-@\t\r".indexOf(text.charAt(0)) >= 0) text = "'" + text;
        return '"' + text.replace("\"", "\"\"") + '"';
    }
}

@Service
class ResultAnalysis {
    private static final Map<String,String> METRICS = new LinkedHashMap<>();
    static {
        METRICS.put("mae", "MAE"); METRICS.put("peak_mae", "Peak MAE");
        METRICS.put("rmse", "RMSE"); METRICS.put("wape", "WAPE (%)");
    }
    static final String COMPARISON_COLUMNS = """
        NULLIF(JSON_UNQUOTE(JSON_EXTRACT(parameters,'$.kind')), 'null') AS kind,
        NULLIF(JSON_UNQUOTE(JSON_EXTRACT(parameters,'$.dataFingerprint')), 'null') AS data_fingerprint,
        NULLIF(JSON_UNQUOTE(JSON_EXTRACT(parameters,'$.batchId')), 'null') AS batch_id
        """;

    record Request(String resultId, String baselineId, String candidateModel, String baselineModel) {}
    record Pair(String split, String week, int seed) {}
    private final JdbcTemplate db;
    private final ObjectMapper json;
    private final AnalysisTemplates templates;

    ResultAnalysis(JdbcTemplate db, ObjectMapper json, @org.springframework.context.annotation.Lazy AnalysisTemplates templates) {
        this.db=db; this.json=json; this.templates=templates;
    }

    void automatic(String result) { generate(new Request(result,null,null,null), true); }

    Map<String,Object> generic(String template,String result) {
        var saved=db.queryForList("SELECT name,config FROM wb_analysis_template WHERE id=?",template).stream().findFirst()
            .orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND));
        var config=json.convertValue(node(saved.get("config")),AnalysisTemplates.Config.class);
        var revisionValue=db.queryForList("SELECT revision,relative_path FROM wb_experiment_result WHERE id=?",result).stream().findFirst()
            .orElseThrow(()->bad("未找到已入库的实验"));
        String identity=String.join("|","generic-v3",template,result,revisionValue.get("revision").toString(),saved.get("config").toString());
        String id=UUID.nameUUIDFromBytes(identity.getBytes(StandardCharsets.UTF_8)).toString();
        var existing=db.queryForList("SELECT report FROM wb_result_analysis WHERE id=?",String.class,id);
        if (!existing.isEmpty()) {
            db.update("UPDATE wb_analysis_template_run SET analysis_id=?,status='DONE' WHERE template_id=? AND result_id=?",id,template,result);
            return decode(existing.get(0));
        }
        var summary=new ArrayList<Map<String,Object>>(); var details=new ArrayList<Map<String,Object>>(); var notes=new ArrayList<String>();
        var rows=db.queryForList("SELECT details FROM wb_experiment_metric WHERE result_id=? AND table_name=? ORDER BY row_index",result,config.table());
        var groupColumns=AnalysisTemplates.split(config.groupBy());
        var baselineValues=config.baseline()==null?List.<String>of():AnalysisTemplates.split(config.baseline());
        var pairColumns=config.pairBy()==null?List.<String>of():AnalysisTemplates.split(config.pairBy());
        var weightColumns=config.weight()==null?List.<String>of():List.of(config.weight());
        // Each row is keyed by group value plus optional pair columns; baseline matches group value only.
        var values=new LinkedHashMap<String,List<Row>>();
        var pairsByGroup=new LinkedHashMap<String,Set<String>>();
        int skipped=0;
        for (var row : rows) {
            var fields=node(row.get("details")); var key=new ArrayList<String>(); boolean valid=true;
            for (String column : groupColumns) { String value=text(fields,column); if (value==null) {valid=false; break;} key.add(value); }
            if (!valid) { skipped++; continue; }
            var pair=new ArrayList<String>(); for (String column : pairColumns) { String value=text(fields,column); if (value==null) {valid=false; break;} pair.add(value); }
            if (!valid) { skipped++; continue; }
            String group=String.join("\u001f",key), pairKey=String.join("\u001f",pair);
            values.computeIfAbsent(group+"\u001e"+pairKey,k->new ArrayList<>()).add(new Row(key,fields));
            pairsByGroup.computeIfAbsent(group,k->new LinkedHashSet<>()).add(pairKey);
        }
        String baselineKey=null;
        if (!baselineValues.isEmpty())
            for (String group : pairsByGroup.keySet()) if (Arrays.asList(group.split("\u001f")).equals(baselineValues)) { baselineKey=group; break; }
        // Build per-pair aggregates separately so baseline pairing remains exact.
        var perPair=new LinkedHashMap<String,Map<String,Double>>();
        for (var entry : values.entrySet()) {
            var aggregates=new LinkedHashMap<String,Double>();
            for (String metric : config.metrics()) {
                var numbers=entry.getValue().stream().map(row->number(row.fields,metric)).filter(Objects::nonNull).toList();
                if (!numbers.isEmpty()) aggregates.put(metric,numbers.stream().mapToDouble(Double::doubleValue).average().orElseThrow());
            }
            perPair.put(entry.getKey(),aggregates);
        }
        var weightsByPair=new LinkedHashMap<String,Double>();
        for (var entry : values.entrySet()) {
            double weight=1;
            if (!weightColumns.isEmpty()) {
                var numbers=entry.getValue().stream().map(row->number(row.fields,weightColumns.get(0))).filter(Objects::nonNull).toList();
                if (numbers.isEmpty()) { skipped++; continue; }
                weight=numbers.stream().mapToDouble(Double::doubleValue).average().orElseThrow();
            }
            weightsByPair.put(entry.getKey(),weight);
        }
        for (var entry : values.entrySet()) {
            int separator=entry.getKey().indexOf('\u001e'); String group=entry.getKey().substring(0,separator), pair=entry.getKey().substring(separator+1);
            if (group.equals(baselineKey)) continue;
            Double weight=weightsByPair.get(entry.getKey()); if (weight==null) continue;
            var baseKey=baselineKey==null?null:baselineKey+"\u001e"+pair;
            for (int i=0;i<config.metrics().size();i++) {
                String metric=config.metrics().get(i); boolean lower=config.directions().get(i).equals("lower");
                Double value=perPair.get(entry.getKey()).get(metric); if (value==null) continue;
                Double base=baseKey==null?null:perPair.getOrDefault(baseKey,Map.of()).get(metric);
                if (baselineKey!=null && base==null) continue;
                double tolerance=Math.max(0,config.absoluteTolerance()==null?0:config.absoluteTolerance())
                    +(config.relativeTolerance()==null?0:config.relativeTolerance())*Math.abs(base==null?value:base);
                boolean improved=base!=null && (lower?value<base-tolerance:value>base+tolerance);
                var label=new StringBuilder(String.join(" / ",Arrays.asList(group.split("\u001f"))));
                if (!pairColumns.isEmpty()) label.append(" · ").append(String.join(" / ",Arrays.asList(pair.split("\u001f"))));
                details.add(item("group",label.toString(),"metric",metric,"baseline",base,"value",value,"weight",weight,
                    "change",base==null?null:value-base,"improved",base==null?null:improved));
            }
        }
        if (baselineKey==null) notes.add("未找到与「"+(config.baseline()==null?"（未设置）":config.baseline())+"」匹配的基线组，仅输出描述统计。");
        for (int i=0;i<config.metrics().size();i++) {
            String metric=config.metrics().get(i); boolean lower=config.directions().get(i).equals("lower");
            var list=details.stream().filter(d->d.get("metric").equals(metric)&&d.get("value") instanceof Number).toList();
            if (list.isEmpty()) continue;
            double sum=0,baseSum=0,totalWeight=0;
            for (var d : list) { double w=(double)d.get("weight"); sum+=((Number)d.get("value")).doubleValue()*w; totalWeight+=w;
                if (d.get("baseline") instanceof Number b) baseSum+=b.doubleValue()*w; }
            int improved=(int)list.stream().filter(d->Boolean.TRUE.equals(d.get("improved"))).map(d->d.get("group")).distinct().count();
            int groups=(int)list.stream().map(d->d.get("group")).distinct().count();
            var row=item("metric",metric,"direction",lower?"越低越好":"越高越好","groups",groups,
                "value",totalWeight==0?null:sum/totalWeight,"baseline",baselineKey==null||totalWeight==0?null:baseSum/totalWeight,
                "improved_groups",baselineKey==null?null:improved,"skipped_rows",skipped);
            if (row.get("baseline") instanceof Number b && row.get("value") instanceof Number v) {
                row.put("change",v.doubleValue()-b.doubleValue());
                row.put("change_pct",Math.abs(b.doubleValue())>1e-12?100*(v.doubleValue()/b.doubleValue()-1):null);
                var worst=list.stream().filter(d->d.get("change") instanceof Number)
                    .max(Comparator.comparingDouble(d->((Number)d.get("change")).doubleValue()*(lower?1:-1))).orElse(null);
                if (worst!=null) { row.put("worst_group",worst.get("group")); row.put("worst_change",worst.get("change")); }
            }
            summary.add(row);
        }
        notes.add("通用模板按分组列配对；权重缺失则跳过该组。容差内的变化计为未改善。");
        var output=item("id",id,"template_id",template,"template_name",saved.get("name"),"result_id",result,
            "result_path",revisionValue.get("relative_path"),"summary",summary,"details",details,"notes",notes);
        if (summary.isEmpty()) notes.add("没有可用的分组数据，请检查表名、分组列和指标列。");
        db.update("INSERT INTO wb_result_analysis(id,result_id,report) VALUES(?,?,?) ON DUPLICATE KEY UPDATE id=wb_result_analysis.id",
            id,result,encode(output));
        db.update("UPDATE wb_analysis_template_run SET analysis_id=?,status='DONE' WHERE template_id=? AND result_id=?",id,template,result);
        return output;
    }
    private record Row(List<String> key,JsonNode fields) {}
    private static String text(JsonNode fields,String key) {
        String value=fields.path(key).asText("").strip();
        return value.isEmpty()?null:value;
    }
    private static Double number(JsonNode fields,String key) {
        String value=text(fields,key);
        if (value==null) return null;
        try { double parsed=Double.parseDouble(value); return Double.isFinite(parsed)?parsed:null; }
        catch(NumberFormatException e) { return null; }
    }

    Map<String,Object> generate(Request req, boolean automatic) {
        var candidate = result(req.resultId());
        boolean external = req.baselineId() != null && !req.baselineId().isBlank() && !req.baselineId().equals(req.resultId());
        var reference = external ? result(req.baselineId()) : candidate;
        if (external && (!Set.of("graph-gru", "phase-wma").contains(Objects.toString(candidate.get("kind"), ""))
            || !Objects.equals(candidate.get("kind"), reference.get("kind"))))
            throw bad("\u8bf7\u9009\u62e9\u540c\u7c7b\u578b\u7684\u56fe-GRU \u6216\u540c\u5c0f\u65f6 WMA \u8fd0\u884c\u5bf9\u7167");
        String identity = String.join("|", external ? "v3" : "v1", req.resultId(), candidate.get("revision").toString(),
            external ? req.baselineId() : "", reference.get("revision").toString(),
            Objects.toString(req.candidateModel(), "").strip(), Objects.toString(req.baselineModel(), "").strip());
        String id = UUID.nameUUIDFromBytes(identity.getBytes(StandardCharsets.UTF_8)).toString();
        var existing = db.queryForList("SELECT report FROM wb_result_analysis WHERE id=?", String.class, id);
        if (!existing.isEmpty()) return decode(existing.get(0));
        var summary = new ArrayList<Map<String,Object>>();
        var details = new ArrayList<Map<String,Object>>();
        var notes = new ArrayList<String>();
        var tuning = node(candidate.get("tuning_report"));
        var manifest = node(candidate.get("manifest"));
        var refManifest = node(reference.get("manifest"));
        var rows = metrics(req.resultId());
        String model = clean(req.candidateModel()), refModel = clean(req.baselineModel());
        if (rows.stream().anyMatch(row -> "capacity_stations".equals(row.get("table_name")))) {
            if (external) throw bad("容量报告按本次运行的分位数汇总，请清空对照实验");
            capacity(node(candidate.get("rolling_summary")), rows, summary, details);
            notes.add("使用报告中的有效站点样本与原始分位数。日吞吐量以 kWh 计，反映实测服务量。");
        } else if (rows.stream().anyMatch(row -> "spatial_metrics".equals(row.get("table_name")))) {
            if (external) throw bad("空间基准报告在本次运行内比较方法，请清空对照实验");
            spatial(rows, summary, details);
            notes.add("汇总展示独立测试期，明细同时保留规划期。按相同覆盖半径比较各方法，并保留各随机种子的结果。");
        } else if (rows.stream().anyMatch(row -> "siting".equals(row.get("split_name")))) {
            if (external) notes.add("选址报告使用本次共同需求情景与同一方案集；不会直接比较不同运行的 TOPSIS 分数。");
            siting(rows, summary, details);
            notes.add("覆盖率是模型代理指标；可行方案数只统计通过最终约束检查的方案。");
            notes.add("候选点由模型生成，模型入选点数、模型配桩数和模型成本用于方案比选，不代表已通过用地、接入或现场核查。");
            notes.add("各方案集内部的 TOPSIS 得分不可横比；六周历史布局回放在事后固定候选池内进行，属条件性比较，不是事前规划验证。");
        } else if (rows.stream().anyMatch(row -> "weekly_totals.csv".equals(row.get("metric_set")))) {
            publication(rows, summary, details);
            notes.add("发布期没有实测结果。本报告只比较预测情景，不计算预测误差。");
        } else {
            boolean rolling = rows.stream().anyMatch(row -> "rolling".equals(row.get("split_name")));
            boolean fusion = rows.stream().anyMatch(row -> "day14_wma_global".equals(row.get("model")));
            if (model == null) model = rolling ? "candidate" : fusion ? "day14_wma_global" : "graph_gru";
            if (refModel == null) refModel = external ? model : rolling ? "baseline" : "graph_gru";
            boolean peaksComparable = !external || (manifest.path("peak_quantile").isNumber()
                && refManifest.path("peak_quantile").isNumber() && peak(manifest) == peak(refManifest));
            String scope = external ? comparisonScope(manifest, refManifest) : null;
            if ("跨数据版本".equals(scope)) notes.add("两次运行的需求数据哈希不同。以下数值按相同评估起点、数据划分和种子对齐，差异可能来自数据与配置共同变化。");
            if ("数据一致性未核验".equals(scope)) notes.add("至少一次运行缺少需求数据哈希。以下数值仅反映已对齐记录的描述性差异。");
            if (!peaksComparable) notes.add("高需求分位数不同或缺少记录，已略去 Peak MAE 对照。");
            if (!external && !tuning.isMissingNode()) tuning(tuning, summary, details, notes);
            if (external || !model.equals(refModel)) {
                var target = weekly(rows, model);
                var other = weekly(external ? metrics(req.baselineId()) : rows, refModel);
                compare(model, refModel, target, other, false, peaksComparable, scope, summary, details, notes);
                if (!external && fusion && model.matches(".+_(global|three_band)$")) {
                    String pure = model.replaceFirst("_same_weights_(global|three_band)$", "").replaceFirst("_(global|three_band)$", "");
                    var pureRows = weekly(rows, pure);
                    compare(model, pure, target, pureRows, true, peaksComparable, null, summary, details, notes);
                    fusionChecks(model, target, other, pureRows, rows, summary);
                }
            } else if (!external && model.equals(refModel) && tuning.isMissingNode()) {
                for (var row : rows) if (model.equals(row.get("model")) && "pooled_metrics.csv".equals(row.get("metric_set"))) {
                    for (var metric : METRICS.entrySet()) if (row.get(metric.getKey()) != null)
                        summary.add(item("candidate",model,"split",row.get("split_name"),"seed",row.get("seed"),"metric",metric.getValue(),"value",row.get(metric.getKey())));
                }
                notes.add("本次报告列出单次运行指标；选择另一条运行可生成配对变化。");
            }
        }
        if (!external && model != null) learning(model, rows, summary);
        if (summary.isEmpty()) notes.add(external ? "没有可配对的最终指标。请核对所选模型和两次运行的逐周评估窗口。"
            : "没有可比较的明细，请检查模型名称、日期与入库文件。");
        var output = item("id",id,"result_id",req.resultId(),"baseline_id",external ? req.baselineId() : null,
            "result_path",candidate.get("relative_path"),"baseline_path",external ? reference.get("relative_path") : null,
            "summary",summary,"details",details,"notes",notes);
        if (automatic && summary.isEmpty()) return output;
        db.update("INSERT INTO wb_result_analysis(id,result_id,baseline_id,report) VALUES(?,?,?,?) ON DUPLICATE KEY UPDATE id=wb_result_analysis.id",
            id, req.resultId(), external ? req.baselineId() : null, encode(output));
        return output;
    }

    private void capacity(JsonNode source, List<Map<String,Object>> rows,
                          List<Map<String,Object>> summary, List<Map<String,Object>> details) {
        for (JsonNode percentile : source.path("reported_percentiles")) {
            int value = percentile.asInt();
            String key = "p" + value;
            summary.add(item("percentile", value,
                "valid_stations", source.path("valid_stations_for_throughput").asInt(),
                "daily_per_pile_kwh", source.path("per_pile_daily_throughput_kwh").path(key).numberValue(),
                "daily_per_station_kwh", source.path("per_station_daily_throughput_kwh").path(key).numberValue()));
        }
        for (var row : rows) if ("capacity_stations".equals(row.get("table_name"))) {
            details.add(decode(row.get("details").toString()));
        }
    }

    private void spatial(List<Map<String,Object>> rows, List<Map<String,Object>> summary,
                         List<Map<String,Object>> details) {
        for (var row : rows) if ("spatial_metrics".equals(row.get("table_name"))) {
            var fields = node(row.get("details"));
            var entry = item("method", row.get("model"), "seed", row.get("seed"), "split", row.get("split_name"),
                "radius_km", number(fields,"radius_km"), "coverage_rate", number(fields,"coverage_rate"),
                "global_weighted_distance_km", number(fields,"global_weighted_distance_km"),
                "covered_weighted_distance_km", number(fields,"covered_weighted_distance_km"),
                "max_distance_km", number(fields,"max_distance_km"));
            details.add(entry);
            if ("test".equals(row.get("split_name"))) summary.add(entry);
        }
    }

    private void tuning(JsonNode tuning, List<Map<String,Object>> summary, List<Map<String,Object>> details, List<String> notes) {
        JsonNode base=tuning.path("confirmation").path(0), winner=tuning.path("winner");
        if (base.isMissingNode() || winner.isMissingNode()) return;
        for (var metric : Map.of("mae", "MAE", "peak_mae", "Peak MAE").entrySet()) {
            var a=base.path(metric.getKey()); var b=winner.path(metric.getKey());
            if (a.isNumber() && b.isNumber()) summary.add(delta("复评胜出配置", "复评基线", "val", metric.getValue(), a.asDouble(), b.asDouble()));
        }
        for (String stage : List.of("screening","confirmation")) for (JsonNode trial : tuning.path(stage)) {
            for (JsonNode seed : trial.path("seeds")) details.add(item("stage",stage,"trial",trial.path("trial").asText(),
                "seed",seed.path("seed").asInt(),"best_epoch",seed.path("epoch").asInt(),"MAE",seed.path("MAE").asDouble(),
                "Peak MAE",seed.path("Peak_MAE").asDouble(),"winning_trial",winner.path("trial").asText()));
        }
        notes.add("调参变化来自多种子验证复评；胜出配置的测试结果不用于选参。");
    }

    private static void compare(String model, String refModel, Map<Pair,Map<String,Object>> candidate, Map<Pair,Map<String,Object>> baseline,
        boolean sharedBaseline, boolean peakOk, String scope, List<Map<String,Object>> summary, List<Map<String,Object>> details, List<String> notes) {
        boolean descriptive = scope != null && !"同需求数据".equals(scope);
        var keys = candidate.keySet().stream().filter(k -> baseline.containsKey(sharedBaseline ? new Pair(k.split(),k.week(),-1) : k)).toList();
        if (keys.size()!=candidate.size() || (!sharedBaseline && keys.size()!=baseline.size()))
            notes.add(model+" 对 "+refModel+"：只纳入日期、划分与种子可配对的记录（"+keys.size()+" 条）。");
        if (keys.isEmpty()) { notes.add(model+" 对 "+refModel+"：无可配对周记录。"); return; }
        for (String split : keys.stream().map(Pair::split).distinct().toList()) for (var metric : METRICS.entrySet()) {
            if (metric.getKey().equals("peak_mae") && !peakOk) continue;
            var diffs = new LinkedHashMap<Pair,Double>();
            double b=0,c=0;
            for (Pair key : keys) {
                if (!key.split().equals(split)) continue;
                Object cv=candidate.get(key).get(metric.getKey());
                Object bv=baseline.get(sharedBaseline ? new Pair(split,key.week(),-1) : key).get(metric.getKey());
                if (!(cv instanceof Number cn) || !(bv instanceof Number bn)) continue;
                double change=cn.doubleValue()-bn.doubleValue(); c+=cn.doubleValue(); b+=bn.doubleValue(); diffs.put(key,change);
                var detail=delta(model,refModel,split,metric.getValue(),bn.doubleValue(),cn.doubleValue());
                detail.put("week",key.week()); detail.put("seed",key.seed());
                if (scope != null) detail.put("comparison_scope",scope);
                details.add(detail);
            }
            int n=diffs.size(); if (n==0) continue;
            var row=delta(model,refModel,split,metric.getValue(),b/n,c/n);
            if (scope != null) row.put("comparison_scope",scope);
            row.put("pairs",n);
            row.put("weeks_total",diffs.keySet().stream().map(Pair::week).distinct().count());
            row.put("seeds_total",diffs.keySet().stream().map(Pair::seed).distinct().count());
            if (!descriptive) {
                row.put("weeks_improved",wins(diffs,true)); row.put("seeds_improved",wins(diffs,false));
                var weekly=diffs.entrySet().stream().collect(Collectors.groupingBy(e->e.getKey().week(),TreeMap::new,Collectors.averagingDouble(Map.Entry::getValue)));
                var worst=weekly.entrySet().stream().max(Map.Entry.comparingByValue()).orElseThrow();
                row.put("worst_week",worst.getKey()); row.put("worst_week_change",worst.getValue());
            }
            summary.add(row);
        }
        notes.add("预测对照按配对周及种子取均值；它不一定等于原文件中的全期汇总值。");
    }
    private void learning(String model,List<Map<String,Object>> rows,List<Map<String,Object>> summary) {
        var curves=new HashMap<Integer,List<JsonNode>>();
        for (var row : rows) if ("learning_curves.csv".equals(row.get("metric_set")) && model.equals(row.get("model")) && row.get("seed") instanceof Number seed)
            curves.computeIfAbsent(seed.intValue(), k->new ArrayList<>()).add(node(row.get("details")));
        long atLimit=curves.values().stream().filter(points-> {
            var valid=points.stream().filter(p->p.path("epoch").asInt()>0).toList();
            var best=valid.stream().min(Comparator.comparingDouble(p->p.path("MAE").asDouble(Double.POSITIVE_INFINITY)));
            return best.isPresent() && best.get().path("epoch").asInt()==valid.stream().mapToInt(p->p.path("epoch").asInt()).max().orElse(0);
        }).count();
        if (!curves.isEmpty()) summary.add(item("candidate",model,"metric","最佳轮次触及上限（%）","value",100.0*atLimit/curves.size(),"seeds_total",curves.size()));
    }
    private void fusionChecks(String model,Map<Pair,Map<String,Object>> fusion,Map<Pair,Map<String,Object>> gru,
        Map<Pair,Map<String,Object>> pure,List<Map<String,Object>> rows,List<Map<String,Object>> summary) {
        var margins=new TreeMap<String,List<double[]>>();
        fusion.forEach((k,r)-> {
            var g=gru.get(k); var w=pure.get(new Pair(k.split(),k.week(),-1));
            if (g==null || w==null || !(r.get("mae") instanceof Number m) || !(g.get("mae") instanceof Number gm) || !(w.get("mae") instanceof Number wm)) return;
            margins.computeIfAbsent(k.split()+"|"+k.week(),ignored->new ArrayList<>()).add(new double[]{m.doubleValue()-gm.doubleValue(),m.doubleValue()-wm.doubleValue()});
        });
        for (String split : fusion.keySet().stream().map(Pair::split).distinct().toList()) {
            var weeks=margins.entrySet().stream().filter(e->e.getKey().startsWith(split+"|")).map(Map.Entry::getValue).toList();
            long wins=weeks.stream().filter(m->m.stream().mapToDouble(a->a[0]).average().orElse(0)<-1e-9
                && m.stream().mapToDouble(a->a[1]).average().orElse(0)<-1e-9).count();
            if (!weeks.isEmpty()) summary.add(item("candidate",model,"split",split,"metric","整体 MAE 同时优于纯 GRU 和纯 WMA 的周数","value",wins,"weeks_total",weeks.size()));
        }
        var bands=new TreeMap<String,List<JsonNode>>();
        for (var row : rows) if ("validation_grid.csv".equals(row.get("metric_set")) && model.equals(row.get("model"))) {
            var d=node(row.get("details")); bands.computeIfAbsent(d.path("first_lead").asText()+"–"+d.path("last_lead").asText(),k->new ArrayList<>()).add(d);
        }
        bands.forEach((band,grid)->{
            double best=grid.stream().mapToDouble(r->r.path("val_MAE").asDouble(Double.POSITIVE_INFINITY)).min().orElse(Double.POSITIVE_INFINITY);
            if (!Double.isFinite(best)) return;
            var near=grid.stream().filter(r->r.path("val_MAE").asDouble(Double.POSITIVE_INFINITY)<=best*1.001+1e-9).toList();
            summary.add(item("candidate",model,"split","val","metric","距最小 MAE 不超过 0.1% 的候选权重数","band",band,
                "value",near.size(),"weights_pct",near.stream().map(r->r.path("wma_share").asDouble()*100).map(v->String.format(Locale.ROOT,"%.2f",v)).collect(Collectors.joining(" / "))));
        });
    }
    private static long wins(Map<Pair,Double> diffs, boolean week) {
        return diffs.entrySet().stream().collect(Collectors.groupingBy(e->week ? e.getKey().week() : Integer.toString(e.getKey().seed()),
            Collectors.averagingDouble(Map.Entry::getValue))).values().stream().filter(v->v < -1e-9).count();
    }
    private static Map<String,Object> delta(String model,String ref,String split,String metric,double baseline,double cand) {
        return item("candidate",model,"reference",ref,"split",split,"metric",metric,"baseline",baseline,"value",cand,
            "change",cand-baseline,"change_pct",Math.abs(baseline)>1e-12 ? (cand/baseline-1)*100 : null);
    }
    private void publication(List<Map<String,Object>> rows,List<Map<String,Object>> summary,List<Map<String,Object>> details) {
        double graph=0,fused=0;
        var ranked=new ArrayList<Map.Entry<String,Double>>();
        for (var row : rows) if ("weekly_totals.csv".equals(row.get("metric_set"))) {
            var d=node(row.get("details"));
            double g=d.path("graph_gru").asDouble(Double.NaN), f=d.path("phase_fusion").asDouble(Double.NaN);
            if (!Double.isFinite(g) || !Double.isFinite(f)) continue;
            graph+=g; fused+=f;
            String zone=d.path("tazid").asText(); ranked.add(Map.entry(zone,f-g));
            var detail=delta("phase_fusion","graph_gru","发布","分区周电量 (kWh)",g,f);
            detail.put("zone",zone); details.add(detail);
        }
        if (!ranked.isEmpty()) {
            var totals=delta("phase_fusion","graph_gru","发布","全域周电量 (kWh)",graph,fused);
            totals.put("zones_increased",ranked.stream().filter(z->z.getValue()>1e-9).count());
            totals.put("zones_decreased",ranked.stream().filter(z->z.getValue()<-1e-9).count());
            totals.put("largest_change_zone",ranked.stream().max(Comparator.comparingDouble(z->Math.abs(z.getValue()))).orElseThrow().getKey());
            summary.add(totals);
        }
    }
    private void siting(List<Map<String,Object>> rows,List<Map<String,Object>> summary,List<Map<String,Object>> details) {
        var first = new TreeMap<String,Map<String,Set<String>>>();
        var feasible = new TreeMap<String,Long>();
        for (var row : rows) {
            String type=row.get("metric_set").toString(), model=Objects.toString(row.get("model"), "");
            if (!type.endsWith("topsis_preferences.csv") && !type.endsWith("plan_ranking.csv") && !type.equals("comparison.csv")) continue;
            var d=node(row.get("details"));
            if (type.equals("comparison.csv")) {
                // The legacy branch uses the archived weekly-demand/daily-capacity units and only reproduces the archive.
                if ("legacy".equals(model)) continue;
                var s=item("scenario",model,"metric","共同需求情景评价");
                for (String field : List.of("cost","common_coverage","common_distance_km","budget_violation","grid_violation_kw","minimum_spacing_km"))
                    if (!d.path(field).asText().isBlank()) s.put(field,Double.valueOf(d.path(field).asText()));
                summary.add(s);
            } else if (type.endsWith("plan_ranking.csv") && "true".equalsIgnoreCase(d.path("feasible").asText())) {
                feasible.merge(model,1L,Long::sum);
            } else if (type.endsWith("topsis_preferences.csv") && d.path("rank").asText().equals("1")) {
                String profile=d.path("profile").asText(), sites=d.path("site_ids").asText();
                first.computeIfAbsent(model,k->new TreeMap<>()).put(profile,new TreeSet<>(Arrays.asList(sites.split(";"))));
                details.add(item("scenario",model,"profile",profile,"first_sites",sites));
            }
        }
        var graph=summary.stream().filter(r->"graph_gru".equals(r.get("scenario"))).findFirst();
        var fused=summary.stream().filter(r->"phase_fusion".equals(r.get("scenario"))).findFirst();
        if (graph.isPresent() && fused.isPresent()) for (var metric : Map.of(
                "cost","成本变化（元）","common_coverage","覆盖代理变化（百分点）","common_distance_km","加权服务距离变化（km）").entrySet()) {
            if (graph.get().get(metric.getKey()) instanceof Number b && fused.get().get(metric.getKey()) instanceof Number c) {
                double scale=metric.getKey().equals("common_coverage") ? 100 : 1;
                summary.add(delta("phase_fusion","graph_gru","共同需求情景",metric.getValue(),b.doubleValue()*scale,c.doubleValue()*scale));
            }
        }
        feasible.forEach((model,count)->summary.add(item("scenario",model,"metric","可行方案数","value",count)));
        first.forEach((model,profiles)-> {
            var counts=new TreeMap<String,Integer>();
            profiles.values().forEach(sites->sites.forEach(site->counts.merge(site,1,Integer::sum)));
            counts.forEach((site,count)->details.add(item("scenario",model,"site",site,"first_choice_frequency",count,"profiles",profiles.size())));
            var entries=new ArrayList<>(profiles.entrySet());
            for (int i=0;i<entries.size();i++) for (int j=i+1;j<entries.size();j++) {
                var a=entries.get(i); var b=entries.get(j);
                var common=new HashSet<>(a.getValue()); common.retainAll(b.getValue());
                var union=new HashSet<>(a.getValue()); union.addAll(b.getValue());
                summary.add(item("scenario",model,"metric","首选站点重合率 Jaccard","profile",a.getKey(),"reference",b.getKey(),
                    "value",union.isEmpty() ? null : 100.0*common.size()/union.size(),"common_sites",common.size(),"union_sites",union.size()));
            }
        });
    }
    private static String comparisonScope(JsonNode a, JsonNode b) {
        String ah=a.path("data_hashes").path("volume").asText(a.path("volume_sha256").asText(""));
        String bh=b.path("data_hashes").path("volume").asText(b.path("volume_sha256").asText(""));
        if (!ah.matches("(?i)[a-f0-9]{64}") || !bh.matches("(?i)[a-f0-9]{64}")) return "数据一致性未核验";
        return ah.equalsIgnoreCase(bh) ? "同需求数据" : "跨数据版本";
    }
    private static double peak(JsonNode a) { return a.path("peak_quantile").asDouble(.90); }
    private static String evaluationStart(Object value) {
        String window=Objects.toString(value, "").strip();
        try {
            if (window.matches("\\d{4}-\\d{2}-\\d{2}")) return LocalDate.parse(window).toString();
            return LocalDateTime.parse(window.replace(' ','T')).toString();
        } catch (DateTimeParseException e) { return null; }
    }
    private static Map<Pair,Map<String,Object>> weekly(List<Map<String,Object>> rows,String model) {
        var indexed=new LinkedHashMap<Pair,Map<String,Object>>();
        var duplicates=new HashSet<Pair>();
        for (var row : rows) if ("weekly_metrics.csv".equals(row.get("metric_set")) && model.equals(row.get("model")) && row.get("seed") instanceof Number seed) {
            String window=evaluationStart(row.get("window_label"));
            String split=Objects.toString(row.get("split_name"), "");
            if (window == null || split.isBlank()) continue;
            var key=new Pair(split,window,seed.intValue());
            if (indexed.putIfAbsent(key,row)!=null) duplicates.add(key);
        }
        duplicates.forEach(indexed::remove);
        return indexed;
    }
    private Map<String,Object> result(String id) {
        if (id == null || !id.matches("[a-f0-9]{64}")) throw bad("请选择已入库的实验");
        return db.queryForList("SELECT id,revision,relative_path,manifest,tuning_report,rolling_summary, " + COMPARISON_COLUMNS + " FROM wb_experiment_result WHERE id=?",id)
            .stream().findFirst().orElseThrow(()->bad("未找到已入库的实验"));
    }
    private List<Map<String,Object>> metrics(String id) {
        return db.queryForList("SELECT * FROM wb_experiment_metric WHERE result_id=? ORDER BY metric_set,row_index",id);
    }
    Map<String,Object> read(String id) {
        return db.queryForList("SELECT report FROM wb_result_analysis WHERE id=?",String.class,id).stream().findFirst()
            .map(this::decode).orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND));
    }
    static ResponseStatusException bad(String message) { return new ResponseStatusException(HttpStatus.BAD_REQUEST,message); }
    private static String clean(String value) { return value==null || value.isBlank() ? null : value.strip(); }
    private JsonNode node(Object value) {
        if (value==null) return json.missingNode();
        try { return json.readTree(value.toString()); } catch(JsonProcessingException e) { throw new IllegalStateException(e); }
    }
    private String encode(Map<String,Object> value) {
        try { return json.writeValueAsString(value); } catch(JsonProcessingException e) { throw new IllegalStateException(e); }
    }
    private Map<String,Object> decode(String value) { return json.convertValue(node(value),new com.fasterxml.jackson.core.type.TypeReference<>() {}); }
    private static Map<String,Object> item(Object... pairs) {
        var result=new LinkedHashMap<String,Object>();
        for(int i=0;i<pairs.length;i+=2) result.put((String)pairs[i],pairs[i+1]);
        return result;
    }
}
