package local.mem;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.file.*;
import java.security.DigestInputStream;
import java.security.DigestOutputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.*;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;
import org.springframework.core.io.FileSystemResource;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/runs/{id}/acceptance")
class RunAcceptance {
    record Decision(String reviewer, String notes) {}
    record DeliveryItem(String label, String title) {}
    static List<DeliveryItem> deliveryItems(Object kind) {
        return switch (kind.toString()) {
            case "publish" -> List.of(new DeliveryItem("fig:urbanev-forecast-cycle", "168 小时全市预测需求"));
            case "siting" -> List.of(new DeliveryItem("tab:recommended-sites", "推荐站点与配置"));
            case "spatial" -> List.of(new DeliveryItem("tab:siting-comparison", "空间基准对照"));
            default -> List.of();
        };
    }
    private final Runs runs;
    private final JdbcTemplate db;
    private final ObjectMapper json;
    private final ResultAnalysis analysis;
    private final Path runRoot, experiments, archiveRoot;

    RunAcceptance(Runs runs, JdbcTemplate db, ObjectMapper json, ResultAnalysis analysis, ProjectPaths paths) {
        this.runs = runs;
        this.db = db;
        this.json = json;
        this.analysis = analysis;
        runRoot = paths.get("workbenchRuns");
        experiments = paths.get("experiments");
        archiveRoot = runRoot.resolve("accepted");
    }

    @GetMapping Map<String,Object> read(@PathVariable String id) {
        var run = requireRun(id);
        var row = decision(id);
        if (row.isEmpty()) return Map.of("accepted", false);
        var response = new LinkedHashMap<>(row.get());
        response.put("accepted", true);
        response.put("deliveryItems", deliveryItems(run.get("kind")));
        return response;
    }

    @PostMapping @ResponseStatus(HttpStatus.CREATED)
    Map<String,Object> accept(@PathVariable String id, @RequestBody Decision decision) throws IOException {
        var run = requireRun(id);
        if (!"SUCCEEDED".equals(run.get("status"))) throw conflict("只有成功运行可以验收");
        if (decision(id).isPresent()) throw conflict("该运行已验收归档");
        String reviewer = required(decision.reviewer(), 100, "验收人");
        String notes = required(decision.notes(), 2000, "验收说明");
        Path artifacts = runRoot.resolve(run.get("result_dir").toString()).resolve("artifacts").normalize();
        if (!Files.isDirectory(artifacts, LinkOption.NOFOLLOW_LINKS) || !artifacts.toRealPath().startsWith(runRoot.toRealPath()))
            throw conflict("找不到可归档的运行产物");
        List<Path> files;
        try (var tree = Files.walk(artifacts)) {
            files = tree.filter(file -> !Files.isDirectory(file, LinkOption.NOFOLLOW_LINKS)).sorted().toList();
        }
        if (files.isEmpty()) throw conflict("找不到可归档的运行产物");
        if (files.stream().anyMatch(file -> !Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)))
            throw conflict("产物目录含有无法归档的文件");

        String relative = experiments.relativize(artifacts).toString().replace('\\', '/');
        var results = db.queryForList("SELECT id,revision FROM wb_experiment_result WHERE relative_path=?", relative);
        var manifest = json.createObjectNode();
        manifest.put("runId", id);
        manifest.put("kind", run.get("kind").toString());
        manifest.put("reviewer", reviewer);
        manifest.put("notes", notes);
        manifest.put("frozenAt", Instant.now().toString());
        manifest.set("parameters", json.readTree(run.get("parameters").toString()));
        Map<String,Object> report = null;
        String analysisId = null;
        if (!results.isEmpty()) {
            var result = results.get(0);
            String resultId = result.get("id").toString();
            report = analysis.generate(new ResultAnalysis.Request(resultId, null, null, null), false);
            String revision = db.queryForObject("SELECT revision FROM wb_experiment_result WHERE id=?", String.class, resultId);
            if (!Objects.equals(revision, result.get("revision"))) throw conflict("结果入库版本正在更新，请重新验收");
            analysisId = report.get("id").toString();
            manifest.put("resultId", resultId);
            manifest.put("resultRevision", revision);
            manifest.put("analysisId", analysisId);
        }

        Files.createDirectories(archiveRoot);
        String archiveId = UUID.randomUUID().toString();
        Path archive = archiveRoot.resolve(archiveId + ".zip");
        Path temporary = Files.createTempFile(archiveRoot, "freeze-", ".tmp");
        var archiveDigest = digest();
        try {
            var checksums = manifest.putObject("sha256");
            try (var zip = new ZipOutputStream(new DigestOutputStream(Files.newOutputStream(temporary), archiveDigest))) {
                for (Path file : files) {
                    String name = "artifacts/" + artifacts.relativize(file).toString().replace('\\', '/');
                    zip.putNextEntry(new ZipEntry(name));
                    var fileDigest = digest();
                    try (var input = new DigestInputStream(Files.newInputStream(file, LinkOption.NOFOLLOW_LINKS), fileDigest)) {
                        input.transferTo(zip);
                    }
                    zip.closeEntry();
                    checksums.put(name, HexFormat.of().formatHex(fileDigest.digest()));
                }
                if (report != null) {
                    byte[] bytes = json.writerWithDefaultPrettyPrinter().writeValueAsBytes(report);
                    entry(zip, "analysis.json", bytes);
                    checksums.put("analysis.json", HexFormat.of().formatHex(digest().digest(bytes)));
                }
                entry(zip, "acceptance.json", json.writerWithDefaultPrettyPrinter().writeValueAsBytes(manifest));
            }
            Files.move(temporary, archive, StandardCopyOption.ATOMIC_MOVE);
            try {
                db.update("""
                    INSERT INTO wb_run_acceptance(run_id,archive_id,reviewer,notes,archive_sha256,artifact_count,analysis_id)
                    VALUES(?,?,?,?,?,?,?)
                    """, id, archiveId, reviewer, notes, HexFormat.of().formatHex(archiveDigest.digest()), files.size(), analysisId);
            } catch (RuntimeException e) {
                Files.deleteIfExists(archive);
                if (e instanceof DuplicateKeyException) throw conflict("该运行已验收归档");
                throw e;
            }
        } finally {
            Files.deleteIfExists(temporary);
        }
        return read(id);
    }

    @GetMapping("/archive") ResponseEntity<FileSystemResource> download(@PathVariable String id) {
        requireRun(id);
        var row = decision(id).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "该运行尚未验收"));
        Path archive = archiveRoot.resolve(row.get("archive_id") + ".zip");
        if (!Files.isRegularFile(archive, LinkOption.NOFOLLOW_LINKS))
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "归档文件缺失");
        return ResponseEntity.ok().contentType(MediaType.parseMediaType("application/zip"))
            .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=accepted-" + id + ".zip")
            .body(new FileSystemResource(archive));
    }

    private Optional<Map<String,Object>> decision(String id) {
        return db.queryForList("""
            SELECT archive_id,reviewer,notes,archive_sha256,artifact_count,analysis_id,created_at
            FROM wb_run_acceptance WHERE run_id=?
            """, id).stream().findFirst();
    }

    private Map<String,Object> requireRun(String id) {
        var run = runs.get(id);
        if (run == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "找不到运行");
        return run;
    }

    private static String required(String value, int max, String label) {
        String text = Objects.toString(value, "").strip();
        if (text.isEmpty() || text.length() > max)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, label + "长度须为 1–" + max + " 个字符");
        return text;
    }

    private static ResponseStatusException conflict(String message) {
        return new ResponseStatusException(HttpStatus.CONFLICT, message);
    }

    private static MessageDigest digest() {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }

    private static void entry(ZipOutputStream zip, String name, byte[] content) throws IOException {
        zip.putNextEntry(new ZipEntry(name));
        zip.write(content);
        zip.closeEntry();
    }
}
