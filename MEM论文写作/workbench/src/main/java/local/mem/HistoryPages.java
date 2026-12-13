package local.mem;

import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
class HistoryPageApi {
    private final HistoryPages pages;
    private final Batches batches;

    HistoryPageApi(HistoryPages pages, Batches batches) { this.pages = pages; this.batches = batches; }

    @GetMapping("/api/runs/page")
    HistoryPages.Page runs(@RequestParam(defaultValue="1") int page, @RequestParam(defaultValue="20") int size,
                          @RequestParam(defaultValue="") String kind, @RequestParam(defaultValue="") String status,
                          @RequestParam(defaultValue="") String batchId, @RequestParam(defaultValue="") String q) {
        return pages.runs(page, size, kind, status, batchId, q);
    }

    @GetMapping("/api/batches/page")
    HistoryPages.Page batches(@RequestParam(defaultValue="1") int page, @RequestParam(defaultValue="20") int size,
                             @RequestParam(defaultValue="") String q) {
        return pages.batches(page, size, q);
    }

    @GetMapping("/api/batches/{id}/runs")
    HistoryPages.BatchPage batchRuns(@PathVariable String id, @RequestParam(defaultValue="1") int page,
                                    @RequestParam(defaultValue="20") int size, @RequestParam(defaultValue="") String kind,
                                    @RequestParam(defaultValue="") String status, @RequestParam(defaultValue="") String q) {
        batches.require(id);
        return pages.batchRuns(id, page, size, kind, status, q);
    }
}

@Service
class HistoryPages {
    record Page(List<Map<String,Object>> items, int page, int size, long total) {}
    record BatchPage(Page runs, List<Map<String,Object>> counts) {}
    private static final String BATCH = "JSON_UNQUOTE(JSON_EXTRACT(parameters,'$.batchId'))";
    private static final String RUN_COLUMNS = "id,kind,parent_id,status,parameters,result_dir,exit_code,error_message,created_at";
    private final NamedParameterJdbcTemplate db;
    private final Runs runs;

    HistoryPages(JdbcTemplate db, Runs runs) {
        this.db = new NamedParameterJdbcTemplate(db);
        this.runs = runs;
    }

    @Transactional(readOnly=true)
    Page runs(int page, int size, String kind, String status, String batchId, String query) {
        return runPage(page, size, kind, status, batchId, query);
    }

    @Transactional(readOnly=true)
    BatchPage batchRuns(String id, int page, int size, String kind, String status, String query) {
        return new BatchPage(runPage(page, size, kind, status, id, query), runs.batchCounts(id));
    }

    @Transactional(readOnly=true)
    Page batches(int page, int size, String query) {
        return page("wb_batch", "id,label,created_at", page, size, List.of("LOCATE(:query,label)>0"),
            new MapSqlParameterSource("query", search(query)));
    }

    private Page runPage(int page, int size, String kind, String status, String batchId, String query) {
        var filters = new ArrayList<String>();
        var args = new MapSqlParameterSource();
        if (!kind.isBlank()) { filters.add("kind=:kind"); args.addValue("kind", kind); }
        if (!status.isBlank()) { filters.add("status=:status"); args.addValue("status", status); }
        if ("none".equals(batchId)) filters.add("(" + BATCH + " IS NULL OR " + BATCH + "='null')");
        else if (!batchId.isBlank()) { filters.add(BATCH + "=:batch"); args.addValue("batch", batchId); }
        String prefix = search(query).toLowerCase(Locale.ROOT);
        if (!prefix.isEmpty()) { filters.add("LOCATE(:query,id)=1"); args.addValue("query", prefix); }
        return page("wb_run", RUN_COLUMNS, page, size, filters, args);
    }

    private Page page(String table, String columns, int page, int size, List<String> filters, MapSqlParameterSource args) {
        if (page < 1 || size < 1 || size > 100)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "页码须大于 0，每页须为 1–100 条");
        String where = filters.isEmpty() ? "" : " WHERE " + String.join(" AND ", filters);
        long total = db.queryForObject("SELECT COUNT(*) FROM " + table + where, args, Long.class);
        int current = (int) Math.min(page, total == 0 ? 1 : 1 + (total - 1) / size);
        if (total == 0) return new Page(List.of(), current, size, total);
        args.addValue("size", size).addValue("offset", (long) (current - 1) * size);
        // Sort only the IDs and timestamps so large JSON parameters stay out of MySQL's sort buffer.
        var ids = db.queryForList("SELECT id FROM " + table + where + " ORDER BY created_at DESC,id DESC LIMIT :size OFFSET :offset", args, String.class);
        if (ids.isEmpty()) return new Page(List.of(), current, size, total);
        var byId = new HashMap<String,Map<String,Object>>();
        for (var row : db.queryForList("SELECT " + columns + " FROM " + table + " WHERE id IN (:ids)", Map.of("ids", ids)))
            byId.put(row.get("id").toString(), row);
        return new Page(ids.stream().map(byId::get).filter(Objects::nonNull).toList(), current, size, total);
    }

    private static String search(String query) {
        String value = query.strip();
        if (value.length() > 100) throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "搜索内容最多 100 字符");
        return value;
    }
}
