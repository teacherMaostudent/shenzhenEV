package local.mem;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.nio.file.*;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

@RestController
@RequestMapping("/api/data-versions")
class DataVersions {
    record Snapshot(Path path, JsonNode report) {
        String profile() { return report.path("profile").asText("hourly"); }
        String hourlyHash() {
            for (var file : report.path("files")) if ("charge_1hour/volume.csv".equals(file.path("path").asText()))
                return file.path("sha256").asText();
            return "";
        }
    }
    private final JdbcTemplate db;
    private final ObjectMapper json;
    private final ProjectPaths paths;
    private final Path source, raw, base;
    private final Semaphore auditSlot = new Semaphore(1);

    DataVersions(JdbcTemplate db, ObjectMapper json, ProjectPaths paths,
                 @Value("${workbench.data}") String source, @Value("${workbench.raw}") String raw) {
        this.db = db; this.json = json; this.paths = paths;
        this.source = source.isBlank() ? null : Path.of(source).toAbsolutePath().normalize();
        this.raw = !raw.isBlank() ? Path.of(raw).toAbsolutePath().normalize() : this.source == null ? null :
            this.source.resolveSibling("20220901-20230228_station-raw");
        this.base = paths.get("dataVersions");
    }

    @GetMapping List<Map<String,Object>> list() {
        return db.queryForList("""
            SELECT version.id,version.label,version.valid,version.fingerprint,
                COALESCE(JSON_UNQUOTE(JSON_EXTRACT(version.quality,'$.profile')),'hourly') AS profile,
                version.created_at
            FROM (SELECT id,created_at FROM wb_data_version ORDER BY created_at DESC,id DESC LIMIT 100) recent
            JOIN wb_data_version version ON version.id=recent.id
            ORDER BY recent.created_at DESC,recent.id DESC
            """);
    }

    @GetMapping("/{id}") Map<String,Object> report(@PathVariable String id) throws IOException {
        var row = new LinkedHashMap<>(get(id));
        row.put("quality", json.readTree(row.remove("quality").toString()));
        return row;
    }

    Path capacitySource() { return raw; }

    /** Audit an explicit directory (e.g. a Spark-cleaned snapshot) and store it as a version. */
    Map<String,Object> register(String label, String profile, Path inputPath) throws IOException, InterruptedException {
        label = label == null ? "" : label.strip();
        if (label.isEmpty() || label.length() > 100) throw bad("版本名称须为 1–100 字符");
        if (!Set.of("hourly", "planning", "capacity").contains(profile)) throw bad("无效的数据版本类型");
        if (!auditSlot.tryAcquire()) throw new ResponseStatusException(HttpStatus.CONFLICT, "已有检查正在运行");
        var id = UUID.randomUUID().toString();
        try {
            var dir = base.resolve(id);
            Files.createDirectories(dir);
            var script = paths.root().resolve("workbench/python/audit_dataset.py");
            var builder = new ProcessBuilder(paths.get("python").toString(), "-I", "-X", "utf8", script.toString(), inputPath.toString(), dir.toString(), profile)
                .directory(paths.root().toFile()).redirectErrorStream(true).redirectOutput(dir.resolve("audit.log").toFile());
            builder.environment().remove("WORKBENCH_DB_PASSWORD");
            var audit = builder.start();
            try {
                if (!audit.waitFor(profile.equals("capacity") ? 600 : 60, TimeUnit.SECONDS) || audit.exitValue() != 0)
                    throw bad("质量检查未完成，请检查 Python 环境或工作台日志");
            } finally { if (audit.isAlive()) audit.destroyForcibly(); }
            var quality = json.readTree(dir.resolve("quality.json").toFile());
            db.update("INSERT INTO wb_data_version(id,label,valid,fingerprint,quality) VALUES (?,?,?,?,?)",
                id, label, quality.path("valid").asBoolean(), quality.path("fingerprint").asText(null), json.writeValueAsString(quality));
            return report(id);
        } finally { auditSlot.release(); }
    }

    Snapshot snapshot(String id) throws IOException {
        var row = report(id);
        var quality = (JsonNode) row.get("quality");
        if (!quality.path("valid").asBoolean()) throw bad("质量检查未通过，不能用于运行");
        var location = "capacity".equals(quality.path("profile").asText())
            ? Path.of(quality.path("sourcePath").asText()).toAbsolutePath().normalize() : base.resolve(id);
        return new Snapshot(location, quality);
    }

    void verify(Snapshot snapshot) throws IOException {
        if (snapshot.profile().equals("capacity")) {
            var expected = new HashSet<String>();
            for (var file : snapshot.report().path("files")) {
                var name = file.path("path").asText();
                if (name.startsWith("charge_5min/")) expected.add(name.substring("charge_5min/".length()));
            }
            try (var entries = Files.newDirectoryStream(snapshot.path().resolve("charge_5min"), "*.csv")) {
                for (var entry : entries) if (!expected.remove(entry.getFileName().toString()))
                    throw new IOException("站点文件清单已改变");
            }
            if (!expected.isEmpty()) throw new IOException("站点文件缺失");
        }
        for (var file : snapshot.report().path("files")) {
            var path = snapshot.path().resolve(file.path("path").asText()).normalize();
            if (!path.startsWith(snapshot.path()) || !Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS))
                throw new IOException("版本文件缺失");
            try (var input = new DigestInputStream(Files.newInputStream(path), MessageDigest.getInstance("SHA-256"))) {
                input.transferTo(java.io.OutputStream.nullOutputStream());
                if (!HexFormat.of().formatHex(input.getMessageDigest().digest()).equals(file.path("sha256").asText()))
                    throw new IOException("版本文件内容已被修改，请重新登记数据");
            } catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
        }
    }

    private Map<String,Object> get(String id) {
        if (id == null || !id.matches("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")) throw bad("无效的数据版本编号");
        return db.queryForList("SELECT id,label,valid,fingerprint,quality,created_at FROM wb_data_version WHERE id=?", id)
            .stream().findFirst().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "数据版本不存在"));
    }

    private static ResponseStatusException bad(String message) { return new ResponseStatusException(HttpStatus.BAD_REQUEST, message); }
}
