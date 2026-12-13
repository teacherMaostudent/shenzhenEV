package local.mem;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.util.*;

@RestController
@RequestMapping("/api/batches")
class Batches {
    record Create(String label) {}
    private final JdbcTemplate db;
    private final Runs runs;

    Batches(JdbcTemplate db, Runs runs) { this.db = db; this.runs = runs; }

    @GetMapping List<Map<String,Object>> list() {
        return db.queryForList("SELECT id,label,created_at FROM wb_batch ORDER BY created_at DESC LIMIT 100");
    }

    @PostMapping @ResponseStatus(HttpStatus.CREATED)
    Map<String,String> create(@RequestBody Create input) {
        String label = input.label() == null ? "" : input.label().strip();
        if (label.isEmpty() || label.length() > 100) throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "批次名称须为 1–100 字符");
        var id = UUID.randomUUID().toString();
        db.update("INSERT INTO wb_batch(id,label) VALUES (?,?)", id, label);
        return Map.of("id", id, "label", label);
    }

    @GetMapping("/{id}") Map<String,Object> details(@PathVariable String id) {
        require(id);
        return Map.of("runs", runs.inBatch(id), "counts", runs.batchCounts(id));
    }

    void require(String id) {
        if (id == null || !id.matches("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}") ||
            !Boolean.TRUE.equals(db.queryForObject("SELECT EXISTS(SELECT 1 FROM wb_batch WHERE id=?)", Boolean.class, id)))
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "批次不存在");
    }
}
