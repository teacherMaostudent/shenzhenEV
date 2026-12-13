package local.mem;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/analysis-templates")
class AnalysisTemplateApi {
    private final AnalysisTemplates templates;
    AnalysisTemplateApi(AnalysisTemplates templates) { this.templates = templates; }
    @GetMapping List<Map<String,Object>> list() { return templates.list(); }
    @GetMapping("/standards") List<Map<String,Object>> standards() { return templates.standards(); }
    @GetMapping("/{id}/columns") Map<String,Object> columns(@PathVariable String id) { return templates.columns(id); }
    @GetMapping("/columns") Map<String,Object> tableColumns(@RequestParam("resultId") String resultId, @RequestParam String table) {
        return templates.tableColumns(resultId, table);
    }
    @PostMapping @ResponseStatus(HttpStatus.CREATED) Map<String,Object> create(@RequestBody Map<String,Object> request) {
        return templates.create(request);
    }
    @PutMapping("/{id}") Map<String,Object> update(@PathVariable String id, @RequestBody Map<String,Object> request) {
        return templates.update(id, request);
    }
    @DeleteMapping("/{id}") void delete(@PathVariable String id) { templates.delete(id); }
    @PostMapping("/{id}/run") Map<String,Object> run(@PathVariable String id, @RequestBody Map<String,String> request) {
        return templates.run(id, request.get("resultId"));
    }
}

@Service
class AnalysisTemplates {
    private static final Pattern IDENTIFIER = Pattern.compile("[A-Za-z0-9_ .()/%-]{1,120}");
    record Config(String table, String groupBy, String pairBy, String baseline, String orderBy, List<String> metrics,
                  List<String> directions, String weight, Double absoluteTolerance, Double relativeTolerance) {}
    private final JdbcTemplate db;
    private final ObjectMapper json;
    private final ResultAnalysis analysis;

    AnalysisTemplates(JdbcTemplate db, ObjectMapper json, @org.springframework.context.annotation.Lazy ResultAnalysis analysis) {
        this.db=db; this.json=json; this.analysis=analysis;
    }

    List<Map<String,Object>> standards() {
        return db.queryForList("SELECT code,name,description,config FROM wb_analysis_standard WHERE enabled=1 ORDER BY sort_order,code");
    }

    List<Map<String,Object>> list() {
        return db.queryForList("""
            SELECT t.id,t.name,t.config,t.created_at,
                (SELECT COUNT(*) FROM wb_analysis_template_run r WHERE r.template_id=t.id) runs,
                (SELECT COUNT(*) FROM wb_analysis_template_run r WHERE r.template_id=t.id AND r.status='FAILED') failed
            FROM wb_analysis_template t ORDER BY t.created_at DESC
            """);
    }
    Map<String,Object> columns(String id) {
        var rows=db.queryForList("SELECT table_name FROM wb_experiment_metric WHERE result_id=? AND table_name IS NOT NULL GROUP BY table_name",id);
        return Map.of("tables",rows.stream().map(r->r.get("table_name")).toList());
    }
    Map<String,Object> tableColumns(String resultId,String table) {
        if (!resultId.matches("[a-f0-9]{64}")) throw ResultAnalysis.bad("请选择已入库的实验");
        var rows=db.queryForList("SELECT details FROM wb_experiment_metric WHERE result_id=? AND table_name=? ORDER BY row_index LIMIT 1",resultId,table);
        if (rows.isEmpty()) return Map.of("columns",List.of());
        JsonNode fields;
        try { fields=json.readTree(rows.get(0).get("details").toString()); }
        catch(Exception e) { throw ResultAnalysis.bad("无法读取表列"); }
        var columns=new ArrayList<String>(); fields.fieldNames().forEachRemaining(columns::add);
        return Map.of("columns",columns);
    }
    Map<String,Object> create(Map<String,Object> request) {
        Config config=config(request.get("config"));
        String name=name(request.get("name")), id=UUID.randomUUID().toString();
        db.update("INSERT INTO wb_analysis_template(id,name,config) VALUES(?,?,?)",id,name,encode(config));
        try { backfill(id); } catch (RuntimeException ignored) { /* The scheduled sweep retries. */ }
        return read(id);
    }
    Map<String,Object> update(String id,Map<String,Object> request) {
        Config config=config(request.get("config"));
        if (db.update("UPDATE wb_analysis_template SET name=?,config=? WHERE id=?",name(request.get("name")),encode(config),id)==0)
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        try { backfill(id); } catch (RuntimeException ignored) { /* The scheduled sweep retries. */ }
        return read(id);
    }
    void delete(String id) { db.update("DELETE FROM wb_analysis_template WHERE id=?",id); }

    Map<String,Object> run(String id,String resultId) {
        if (resultId==null || !resultId.matches("[a-f0-9]{64}")) throw ResultAnalysis.bad("请选择已入库的实验");
        var template = db.queryForList("SELECT config FROM wb_analysis_template WHERE id=?",String.class,id).stream().findFirst()
            .orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND));
        var config=decodeConfig(template);
        if (!compatible(resultId,config)) throw ResultAnalysis.bad("该实验没有模板所需的数据表或列");
        record(id,resultId,config);
        return analysis.generic(id,resultId);
    }

    private void backfill(String template) {
        var config = decodeConfig(db.queryForList("SELECT config FROM wb_analysis_template WHERE id=?",String.class,template).get(0));
        var candidates = db.queryForList("SELECT DISTINCT result_id FROM wb_experiment_metric WHERE table_name=?",config.table());
        for (var candidate : candidates) {
            String result=candidate.get("result_id").toString();
            try {
                if (!compatible(result,config)) continue;
                record(template,result,config);
                analysis.generic(template,result);
            } catch (RuntimeException e) { /* Leave the existing status so the periodic sweep retries. */ }
        }
    }
    private boolean compatible(String result,Config config) {
        var columns=(List<?>)tableColumns(result,config.table()).get("columns");
        return columns.containsAll(split(config.groupBy())) && columns.containsAll(split(config.pairBy()))
            && columns.containsAll(config.metrics()) && (config.weight()==null || columns.contains(config.weight()));
    }

    void record(String template,String result,Config config) {
        db.update("""
            INSERT INTO wb_analysis_template_run(template_id,result_id,status) VALUES(?,?,'PENDING') AS incoming
            ON DUPLICATE KEY UPDATE status=incoming.status
            """,template,result);
    }
    @Scheduled(initialDelay=20000,fixedDelay=180000)
    void recordNewResults() {
        for (var template : list()) for (var candidate : db.queryForList("SELECT DISTINCT result_id FROM wb_experiment_metric WHERE table_name=?",
            decodeConfig(node(template.get("config"))).table())) {
            if (!recorded(template.get("id").toString(),candidate.get("result_id").toString())) {
                try {
                    var config=decodeConfig(node(template.get("config")));
                    if (!compatible(candidate.get("result_id").toString(),config)) continue;
                    record(template.get("id").toString(),candidate.get("result_id").toString(),config);
                    analysis.generic(template.get("id").toString(),candidate.get("result_id").toString());
                } catch (RuntimeException e) { /* The row remains PENDING and is retried next sweep. */ }
            }
        }
    }
    private boolean recorded(String template,String result) {
        return db.queryForObject("SELECT COUNT(*) FROM wb_analysis_template_run WHERE template_id=? AND result_id=? AND status='DONE'",
            Integer.class,template,result)>0;
    }

    private Config config(Object value) {
        if (value==null) throw ResultAnalysis.bad("缺少模板配置");
        Config config;
        try { config=json.convertValue(value,Config.class); }
        catch(RuntimeException e) { throw ResultAnalysis.bad("模板配置格式不正确"); }
        if (config.metrics()==null || config.metrics().isEmpty()) throw ResultAnalysis.bad("至少选择一个指标");
        if (config.metrics().size()>10) throw ResultAnalysis.bad("最多选择 10 个指标");
        if (config.metrics().stream().anyMatch(m->m==null||!IDENTIFIER.matcher(m).matches())) throw ResultAnalysis.bad("指标列名格式不正确");
        if (config.directions()==null || config.directions().size()!=config.metrics().size()
            || config.directions().stream().anyMatch(d->!d.equals("lower")&&!d.equals("higher")))
            throw ResultAnalysis.bad("每个指标需指定 lower（越低越好）或 higher（越高越好）");
        if (config.groupBy()==null || config.groupBy().isBlank()) throw ResultAnalysis.bad("请选择分组列");
        List<List<String>> keys=new ArrayList<>();
        for (String key : List.of(config.groupBy(),config.table(),
            config.baseline()==null?"":config.baseline())) {
            if (key.isBlank()) { keys.add(List.of()); continue; }
            var parts=Arrays.stream(key.split("\\+")).map(String::strip).filter(p->!p.isEmpty()).toList();
            if (parts.isEmpty() || parts.stream().anyMatch(p->!IDENTIFIER.matcher(p).matches())) throw ResultAnalysis.bad("列名格式不正确");
            keys.add(parts);
        }
        var pairParts=config.pairBy()==null||config.pairBy().isBlank()?List.<String>of():Arrays.stream(config.pairBy().split("\\+")).map(String::strip).filter(p->!p.isEmpty()).toList();
        if (pairParts.stream().anyMatch(p->!IDENTIFIER.matcher(p).matches())) throw ResultAnalysis.bad("配对列名格式不正确");
        String weight=config.weight()==null||config.weight().isBlank()||config.weight().equals("none")?null:config.weight().strip();
        if (weight!=null && !IDENTIFIER.matcher(weight).matches()) throw ResultAnalysis.bad("权重列名格式不正确");
        if (config.baseline()!=null && !config.baseline().isBlank() && keys.get(2).size()!=keys.get(0).size())
            throw ResultAnalysis.bad("基线组取值个数需与分组列数一致");
        if (config.absoluteTolerance()!=null && config.absoluteTolerance()<0 || config.relativeTolerance()!=null && config.relativeTolerance()<0)
            throw ResultAnalysis.bad("容差不能为负");
        return new Config(keys.get(1).get(0),String.join("+",keys.get(0)),String.join("+",pairParts),
            config.baseline()==null||config.baseline().isBlank()?null:String.join("+",keys.get(2)),
            config.orderBy()==null||config.orderBy().isBlank()?null:config.orderBy().strip(),config.metrics(),config.directions(),
            weight,config.absoluteTolerance(),config.relativeTolerance());
    }
    static List<String> split(String value) {
        if (value==null || value.isBlank()) return List.of();
        return Arrays.stream(value.split("\\+")).map(String::strip).filter(part->!part.isEmpty()).toList();
    }
    private static String name(Object value) {
        String name=value==null?"":value.toString().strip();
        return name.isEmpty()?"未命名模板":name.substring(0,Math.min(name.length(),100));
    }
    Map<String,Object> read(String id) {
        return db.queryForList("SELECT id,name,config,created_at FROM wb_analysis_template WHERE id=?",id).stream().findFirst().orElseThrow();
    }
    private Config decodeConfig(String value) { return decodeConfig(node(value)); }
    private Config decodeConfig(JsonNode value) { return json.convertValue(value,Config.class); }
    private JsonNode node(Object value) {
        try { return value instanceof String text ? json.readTree(text) : json.valueToTree(value); }
        catch(Exception e) { throw new IllegalStateException(e); }
    }
    private String encode(Config value) {
        try { return json.writeValueAsString(value); } catch(Exception e) { throw new IllegalStateException(e); }
    }
}
