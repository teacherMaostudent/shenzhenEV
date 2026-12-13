package local.mem;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.regex.Pattern;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/experiment-results")
class ExperimentResultApi {
    private final JdbcTemplate db;
    ExperimentResultApi(JdbcTemplate db) { this.db = db; }
    @GetMapping List<Map<String,Object>> list() {
        return db.queryForList("SELECT id,relative_path,origin,imported_at, " + ResultAnalysis.COMPARISON_COLUMNS + " FROM wb_experiment_result ORDER BY imported_at DESC, relative_path LIMIT 200");
    }
    @GetMapping("/{id}/metrics") List<Map<String,Object>> metrics(@PathVariable String id) {
        return db.queryForList("SELECT * FROM wb_experiment_metric WHERE result_id=? ORDER BY metric_set,row_index LIMIT 5000", id);
    }
}

@Service
@EnableScheduling
class ExperimentResults {
    private static final org.slf4j.Logger LOG = LoggerFactory.getLogger(ExperimentResults.class);
    private static final List<String> CSV_FILES = List.of("pooled_metrics.csv", "weekly_metrics.csv", "learning_curves.csv", "validation_grid.csv");
    // Metrics exports contain one record per physical line; allow quoted fields and commas.
    private static final Pattern CSV_DELIMITER = Pattern.compile(",(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)");
    private final Path experiments, workbenchRuns;
    private final Runs runs;
    private final JdbcTemplate db;
    private final TransactionTemplate transactions;
    private final ObjectMapper json;
    private final ResultAnalysis analysis;

    ExperimentResults(JdbcTemplate db, TransactionTemplate transactions, ObjectMapper json, ResultAnalysis analysis,
                      ProjectPaths paths, Runs runs) {
        this.db = db;
        this.transactions = transactions;
        this.json = json;
        this.analysis = analysis;
        experiments = paths.get("experiments");
        workbenchRuns = paths.get("workbenchRuns");
        this.runs = runs;
    }

    @Scheduled(initialDelay = 1000, fixedDelay = 60000)
    void backfill() {
        if (!Files.isDirectory(experiments)) return;
        Set<Path> directories = new TreeSet<>();
        try (var markers = Files.find(experiments, 8, (path, attributes) -> attributes.isRegularFile()
            && (path.getFileName().toString().equals("manifest.json") || path.getFileName().toString().equals("summary.json")))) {
            markers.forEach(marker -> directories.add(marker.getParent()));
        } catch (IOException | java.io.UncheckedIOException e) {
            LOG.warn("Could not scan experiment result directories", e);
        }
        for (Path directory : directories) {
            // Intermediate tuning output is only indexed via the published final report.
            if (experiments.relativize(directory).getParent() != null && internalTuning(directory)) continue;
            try {
                if (eligibleForBackfill(directory)) importDirectory(directory);
            }
            catch (IOException | RuntimeException e) { LOG.warn("Result not recorded; will retry: {}", directory, e); }
        }
    }

    private boolean eligibleForBackfill(Path directory) {
        if (!directory.startsWith(workbenchRuns)) return true;
        for (Path part : workbenchRuns.relativize(directory)) {
            if (!part.toString().matches("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")) continue;
            var run = runs.get(part.toString());
            return run == null || "SUCCEEDED".equals(run.get("status"));
        }
        return true;
    }

    private boolean internalTuning(Path path) {
        for (Path part : experiments.relativize(path)) if (part.toString().equals("tuning")) return true;
        return false;
    }

    synchronized void importDirectory(Path artifacts) throws IOException {
        if (!artifacts.startsWith(experiments)) throw new IllegalArgumentException("Result outside experiment directory");
        Path manifest = artifacts.resolve("manifest.json"),
             rolling = artifacts.resolve("summary.json"), report = artifacts.resolve("tuning_report.json");
        Path run = artifacts.getFileName().toString().equals("artifacts") ? artifacts.getParent() : artifacts;
        Path parameters = run.resolve("parameters.json");
        var csvFiles = new ArrayList<>(CSV_FILES.stream().map(artifacts::resolve).filter(ExperimentResults::regular).toList());
        boolean rolled = regular(rolling) && regular(artifacts.resolve("weekly_metrics.csv")) && !regular(manifest);
        boolean siting = regular(rolling) && regular(artifacts.resolve("comparison.csv"))
            && List.of("graph_gru", "phase_fusion", "legacy").stream()
                .anyMatch(branch -> regular(artifacts.resolve(branch).resolve("plan_ranking.csv")));
        if (siting) {
            csvFiles.add(artifacts.resolve("comparison.csv"));
            for (String branch : List.of("graph_gru", "phase_fusion", "legacy", "archived_corrected")) {
                for (String file : List.of("plan_ranking.csv", "topsis_preferences.csv")) {
                    Path csv = artifacts.resolve(branch).resolve(file);
                    if (regular(csv)) csvFiles.add(csv);
                }
            }
        }
        Path totals = artifacts.resolve("weekly_totals.csv");
        boolean publication = !siting && regular(manifest) && regular(totals);
        if (publication) csvFiles.add(totals);
        Path stationThroughput = artifacts.resolve("per-station-throughput.csv");
        Path spatialMetrics = artifacts.resolve("metrics.csv");
        boolean capacity = false, spatial = false;
        if (regular(rolling) && (regular(stationThroughput) || regular(spatialMetrics))) {
            JsonNode summary = json.readTree(Files.readString(rolling));
            capacity = summary.has("per_pile_daily_throughput_kwh") && regular(stationThroughput);
            spatial = summary.has("included_zone_count") && summary.has("metrics") && regular(spatialMetrics);
        }
        if (capacity) csvFiles.add(stationThroughput);
        if (spatial) csvFiles.add(spatialMetrics);
        if (csvFiles.isEmpty() || (!regular(manifest) && !rolled && !siting && !capacity && !spatial)) return;

        Path relative = experiments.relativize(artifacts);
        String path = relative.toString().replace('\\', '/');
        boolean workbench = relative.startsWith(Path.of("workbench"));
        String origin = workbench && db.queryForObject("SELECT COUNT(*) FROM wb_run WHERE id=?", Integer.class,
            run.getFileName().toString()) > 0 ? "web" : "script";
        String id = HexFormat.of().formatHex(digest().digest(path.getBytes(StandardCharsets.UTF_8)));
        MessageDigest fingerprint = digest();
        fingerprint.update("metric-schema-v3".getBytes(StandardCharsets.UTF_8));
        var metadata = new HashMap<Path,String>();
        for (Path file : List.of(parameters, manifest, report, rolling)) {
            if (!regular(file)) continue;
            byte[] content = Files.readAllBytes(file);
            fingerprint.update(digest().digest(content));
            metadata.put(file, new String(content, StandardCharsets.UTF_8));
        }
        var csvContent = new LinkedHashMap<Path,String>();
        for (Path file : csvFiles) {
            byte[] content = Files.readAllBytes(file);
            fingerprint.update(artifacts.relativize(file).toString().replace('\\', '/').getBytes(StandardCharsets.UTF_8));
            fingerprint.update(digest().digest(content));
            csvContent.put(file, new String(content, StandardCharsets.UTF_8));
        }
        String revision = HexFormat.of().formatHex(fingerprint.digest());
        List<String> current = db.queryForList("SELECT revision FROM wb_experiment_result WHERE id=?", String.class, id);
        if (current.contains(revision)) {
            analyze(id);
            return;
        }

        var rows = new ArrayList<Object[]>();
        for (var entry : csvContent.entrySet()) {
            var csv = entry.getValue().lines().filter(line -> !line.isBlank()).iterator();
            if (!csv.hasNext()) throw new IOException("Empty metrics export: " + entry.getKey());
            String[] headers = csvFields(csv.next().replaceFirst("^﻿", ""));
            int line = 0;
            while (csv.hasNext()) {
                String[] values = csvFields(csv.next());
                if (headers.length != values.length) throw new IOException("Invalid metric row in " + entry.getKey());
                var fields = json.createObjectNode();
                for (int column = 0; column < headers.length; column++) fields.put(headers[column], values[column]);
                String metricSet = artifacts.relativize(entry.getKey()).toString().replace('\\', '/');
                boolean overview = !siting && entry.getKey().equals(artifacts.resolve("pooled_metrics.csv"));
                String table = overview ? "all" : entry.getKey().getFileName().toString().replaceFirst("\\.csv$", "");
                if (capacity && entry.getKey().equals(stationThroughput)) table = "capacity_stations";
                if (spatial && entry.getKey().equals(spatialMetrics)) {
                    table = "spatial_metrics";
                    fields.put("model", fields.path("method").asText());
                    String seed = text(fields, "seed");
                    if (seed != null) fields.put("seed", new java.math.BigDecimal(seed).intValueExact());
                }
                String window = text(fields, "start");
                if (window == null) window = text(fields, "week");
                if (siting) {
                    if (entry.getKey().getParent().equals(artifacts)) fields.put("model", fields.path("run").asText());
                    else fields.put("model", entry.getKey().getParent().getFileName().toString());
                    window = text(fields, "profile");
                }
                rows.add(metric(id, metricSet, table, ++line, fields,
                    fields.has("split") ? text(fields,"split") : (rolled ? "rolling" : siting ? "siting" : null), window));
            }
        }
        if (metadata.containsKey(report)) {
            JsonNode tuning = json.readTree(metadata.get(report));
            for (String stage : List.of("screening", "confirmation")) {
                int number = 0;
                for (JsonNode trial : tuning.path(stage)) {
                    for (JsonNode seed : trial.path("seeds")) {
                        rows.add(metric(id, "tuning_" + stage, "tuning", ++number, seed, "val", text(trial,"trial")));
                    }
                }
            }
        }
        transactions.executeWithoutResult(status -> {
            db.update("""
                INSERT INTO wb_experiment_result(id,relative_path,origin,revision,parameters,manifest,tuning_report,rolling_summary)
                VALUES(?,?,?,?,?,?,?,?) AS incoming
                ON DUPLICATE KEY UPDATE origin=incoming.origin, revision=incoming.revision, parameters=incoming.parameters,
                    manifest=incoming.manifest, tuning_report=incoming.tuning_report, rolling_summary=incoming.rolling_summary
                """, id, path, origin, revision, metadata.get(parameters), metadata.get(manifest), metadata.get(report), metadata.get(rolling));
            db.update("DELETE FROM wb_experiment_metric WHERE result_id=?", id);
            db.batchUpdate("""
                INSERT INTO wb_experiment_metric(result_id,metric_set,table_name,row_index,
                    model,split_name,seed,window_label,
                    mae,peak_mae,rmse,wape,details) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, rows);
        });
        LOG.info("Recorded experiment {} ({}, {} metric rows)", path, origin, rows.size());
        analyze(id);
    }

    private void analyze(String id) {
        try { analysis.automatic(id); }
        catch (RuntimeException e) { LOG.warn("Metrics saved; default analysis will retry: {}", id, e); }
    }

    private Object[] metric(String id, String set, String table, int number, JsonNode fields, String split, String window) throws IOException {
        String seed = text(fields, "seed");
        return new Object[]{id, set, table, number, text(fields,"model"), split, seed == null ? null : Integer.valueOf(seed), window,
            number(fields,"MAE"), number(fields,"Peak_MAE"), number(fields,"RMSE"), number(fields,"WAPE_pct"), json.writeValueAsString(fields)};
    }
    private static String text(JsonNode fields, String key) {
        String value = fields.path(key).asText("");
        return value.isBlank() ? null : value;
    }
    private static Double number(JsonNode fields, String key) {
        String value = text(fields, key);
        if (value == null) return null;
        double number = Double.parseDouble(value);
        return Double.isFinite(number) ? number : null;
    }
    private static String[] csvFields(String line) {
        String[] fields = CSV_DELIMITER.split(line, -1);
        for (int i = 0; i < fields.length; i++) {
            String value = fields[i];
            if (value.length() >= 2 && value.startsWith("\"") && value.endsWith("\""))
                fields[i] = value.substring(1, value.length() - 1).replace("\"\"", "\"");
        }
        return fields;
    }
    private static boolean regular(Path file) { return Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS); }
    private static MessageDigest digest() {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }
}
