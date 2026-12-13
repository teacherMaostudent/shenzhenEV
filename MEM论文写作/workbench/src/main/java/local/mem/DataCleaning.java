package local.mem;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;

/**
 * Data import → anomaly scan → Spark SQL cleaning → version registration.
 * Nothing is written to the source directory; every run owns a directory under
 * data/cleaning with its inputs, report, change log and cleaned files.
 *
 * Hourly data comes from the configured UrbanEV directory or an uploaded extract.
 */
@RestController
@RequestMapping("/api/data-cleaning")
class DataCleaning {
    record Submit(String label, String source, String profile, String scanId) {}

    private static final List<String> REQUIRED = List.of("charge_1hour/volume.csv", "adj.csv", "distance.csv");
    private static final Set<String> PROFILES = Set.of("hourly", "planning");

    private final ObjectMapper json;
    private final ProjectPaths paths;
    private final DataVersions versions;
    private final Path base;
    private final Path defaultSource;
    private final ConcurrentMap<String, String> running = new ConcurrentHashMap<>();

    DataCleaning(ObjectMapper json, ProjectPaths paths, DataVersions versions,
                 @Value("${workbench.data}") String data) {
        this.json = json; this.paths = paths; this.versions = versions;
        this.base = paths.get("dataCleaning");
        this.defaultSource = resolveSource(data);
    }

    private static Path resolveSource(String configured) {
        if (configured == null || configured.isBlank()) return null;
        Path path = Path.of(configured).toAbsolutePath().normalize();
        if (Files.isRegularFile(path.resolve("charge_1hour/volume.csv"))) return path;
        Path nested = path.resolve("20220901-20230228_zone-cleaned-aggregated");
        if (Files.isRegularFile(nested.resolve("charge_1hour/volume.csv"))) return nested;
        return path;
    }

    /** A directory is usable when it holds the three training inputs. */
    static boolean usable(Path directory) {
        return directory != null && REQUIRED.stream().allMatch(name -> Files.isRegularFile(directory.resolve(name)));
    }

    @GetMapping Map<String,Object> overview() throws IOException {
        var response = new LinkedHashMap<String,Object>();
        response.put("source", defaultSource == null ? null : defaultSource.toString());
        response.put("sourceReady", usable(defaultSource));
        response.put("sources", sources());
        var capacity = versions.capacitySource();
        response.put("capacitySource", capacity == null ? null : capacity.toString());
        response.put("scratch", scratchState());
        response.put("records", records());
        return response;
    }

    /** List the configured hourly directory and recent uploads. */
    private List<Map<String,Object>> sources() {
        var list = new ArrayList<Map<String,Object>>();
        if (defaultSource != null) {
            list.add(source("default", "已配置的 UrbanEV 目录", defaultSource, true));
        }
        var uploads = base.resolve("uploads");
        if (Files.isDirectory(uploads)) {
            try (var stream = Files.list(uploads)) {
                var items = stream.filter(path -> validId(path.getFileName().toString())).map(path -> path.resolve("dataset")).filter(DataCleaning::usable)
                    .sorted(Comparator.comparing((Path path) -> path.toFile().lastModified()).reversed())
                    .limit(20).toList();
                for (var dataset : items) {
                    String id = dataset.getParent().getFileName().toString();
                    list.add(source("upload:" + id, "上传的数据 " + id.substring(0, 8), dataset, false));
                }
            } catch (IOException ignored) { }
        }
        return list;
    }

    private static Map<String,Object> source(String key, String label, Path path, boolean fallback) {
        var row = new LinkedHashMap<String,Object>();
        row.put("key", key); row.put("label", label);
        row.put("path", path.toString()); row.put("ready", usable(path));
        row.put("default", fallback);
        return row;
    }

    private static Path localDirectory(String value) throws IOException {
        try {
            Path path = Path.of(value.strip()).normalize();
            if (!path.isAbsolute() || path.toString().startsWith("\\\\"))
                throw bad("请输入本机磁盘上的绝对路径，不支持网络路径");
            if (!Files.isDirectory(path)) throw bad("目录不存在或不可读");
            path = path.toRealPath();
            if (path.toString().startsWith("\\\\")) throw bad("不支持网络路径");
            return path;
        } catch (InvalidPathException e) { throw bad("路径格式不正确"); }
    }

    /** Spark needs Java 17+; report the reason instead of failing mid-run. */
    private Map<String,Object> scratchState() throws IOException {
        var state = new LinkedHashMap<String,Object>();
        var probe = new ProcessBuilder(paths.get("python").toString(), "-I", "-c",
            "import importlib.util,sys;print(sys.version.split()[0]);print(1 if importlib.util.find_spec('pyspark') else 0)")
            .redirectErrorStream(true).start();
        String output;
        try (var stream = probe.getInputStream()) { output = new String(stream.readAllBytes(), StandardCharsets.UTF_8).strip(); }
        catch (IOException e) { output = ""; }
        try { probe.waitFor(30, TimeUnit.SECONDS); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        var lines = output.split("\\R");
        state.put("python", lines.length > 0 ? lines[0] : "");
        state.put("spark", lines.length > 1 && "1".equals(lines[1].strip()));
        String javaHome = System.getenv("WORKBENCH_SPARK_JAVA_HOME");
        if (javaHome == null || javaHome.isBlank()) javaHome = System.getProperty("java.home", "");
        state.put("javaHome", javaHome);
        state.put("javaVersion", System.getProperty("java.version", ""));
        state.put("ready", Boolean.TRUE.equals(state.get("spark")) && major(System.getProperty("java.version", "")) >= 17);
        return state;
    }

    private static int major(String version) {
        try { return Integer.parseInt(version.split("\\.")[0]); }
        catch (RuntimeException e) { return 0; }
    }

    /** Upload a fresh UrbanEV extract before scanning it. */
    @PostMapping(value = "/uploads", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    Map<String,Object> upload(@RequestParam Map<String,MultipartFile> files) throws IOException {
        var id = UUID.randomUUID().toString();
        var target = base.resolve("uploads").resolve(id).resolve("dataset");
        Files.createDirectories(target.resolve("charge_1hour"));
        int saved = 0;
        try {
            for (var entry : files.entrySet()) {
                String key = entry.getKey();
                var file = entry.getValue();
                if (file == null || file.isEmpty()) continue;
                String name = switch (key) {
                    case "volume" -> "charge_1hour/volume.csv";
                    case "adj" -> "adj.csv";
                    case "distance" -> "distance.csv";
                    case "zoneInformation" -> "zone-information.csv";
                    case "stationInformation" -> "station_information.csv";
                    default -> throw bad("未知的上传字段：" + key);
                };
                var destination = target.resolve(name).normalize();
                if (!destination.startsWith(target)) throw bad("非法的上传路径");
                try (var input = file.getInputStream()) { Files.copy(input, destination, StandardCopyOption.REPLACE_EXISTING); }
                saved++;
            }
            if (saved == 0) throw bad("请至少上传分区小时需求、邻接矩阵和距离矩阵三个 CSV");
            if (!Files.isRegularFile(target.resolve("charge_1hour/volume.csv"))) throw bad("缺少小时需求 CSV（volume.csv）");
            for (String name : List.of("adj.csv", "distance.csv")) {
                if (!Files.isRegularFile(target.resolve(name))) throw bad("缺少 " + name);
            }
        } catch (RuntimeException | IOException e) {
            deleteQuietly(base.resolve("uploads").resolve(id));
            throw e;
        }
        return Map.of("id", id, "path", target.toString(), "files", saved);
    }

    @PostMapping("/scan")
    Map<String,Object> scan(@RequestBody(required = false) Submit input) throws IOException, InterruptedException {
        return run("scan", input == null ? null : input.label(), requestedSource(input == null ? null : input.source()));
    }

    @PostMapping("/clean")
    Map<String,Object> clean(@RequestBody(required = false) Submit input) throws IOException, InterruptedException {
        var source = requestedSource(input == null ? null : input.source());
        if (input == null || !validId(input.scanId())) throw bad("请先扫描所选数据");
        var scan = get(input.scanId());
        if (!"scan".equals(scan.get("kind")) || !"SUCCEEDED".equals(scan.get("status")) || !source.toString().equals(scan.get("source")))
            throw bad("请先扫描所选数据");
        return run("clean", input.label(), source);
    }

    private static boolean validId(String id) {
        return id != null && id.matches("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}");
    }

    private Path requestedSource(String key) {
        if (key == null || key.isBlank() || "default".equals(key)) {
            if (!usable(defaultSource)) throw bad("默认数据目录不可用，请选择已有上传或上传 CSV");
            return defaultSource;
        }
        Path directory;
        if (key.startsWith("upload:") && validId(key.substring(7))) {
            directory = base.resolve("uploads").resolve(key.substring(7)).resolve("dataset");
        } else throw bad("请选择默认数据目录或已上传的数据");
        if (!usable(directory)) throw bad("数据目录不可用，请重新选择");
        return directory;
    }

    /** Capacity data uses its existing read-only inventory audit, not the hourly Spark rules. */
    @PostMapping("/capacity/register")
    @ResponseStatus(HttpStatus.CREATED)
    Map<String,Object> registerCapacity(@RequestBody Submit input) throws IOException, InterruptedException {
        var source = input.source() == null || input.source().isBlank()
            ? versions.capacitySource() : localDirectory(input.source());
        if (source == null || !Files.isDirectory(source.resolve("charge_5min")) ||
            !Files.isRegularFile(source.resolve("station_information.csv")) || !Files.isRegularFile(source.resolve("pile_rated_power.csv")))
            throw bad("容量目录需要 charge_5min、station_information.csv 和 pile_rated_power.csv");
        return versions.register(input.label(), "capacity", source);
    }

    private Map<String,Object> run(String action, String label, Path input) throws IOException, InterruptedException {
        if (running.size() > 0) throw new ResponseStatusException(HttpStatus.CONFLICT, "已有扫描或清洗正在运行");
        var id = UUID.randomUUID().toString();
        var directory = base.resolve("runs").resolve(id);
        Files.createDirectories(directory);
        var record = new LinkedHashMap<String,Object>();
        record.put("id", id); record.put("kind", action);
        record.put("label", label == null ? "" : label.strip());
        record.put("status", "SUCCEEDED");
        record.put("createdAt", Instant.now().toString());
        record.put("source", input.toString());
        record.put("directory", directory.toString());
        running.put(id, action);
        try {
            var command = new ArrayList<String>(List.of(paths.get("python").toString(), "-I", "-X", "utf8",
                paths.root().resolve("workbench/python/spark_clean.py").toString(), action,
                "--root", input.toString()));
            if ("clean".equals(action)) command.addAll(List.of("--out", directory.resolve("cleaned").toString()));
            else command.addAll(List.of("--out", directory.toString()));
            var builder = new ProcessBuilder(command).directory(paths.root().toFile())
                .redirectErrorStream(true).redirectOutput(directory.resolve("run.log").toFile());
            builder.environment().remove("WORKBENCH_DB_PASSWORD");
            var sparkHome = System.getenv("WORKBENCH_SPARK_JAVA_HOME");
            if (sparkHome != null && !sparkHome.isBlank()) builder.environment().put("JAVA_HOME", sparkHome);
            builder.environment().put("PYSPARK_PYTHON", paths.get("python").toString());
            builder.environment().put("PYSPARK_DRIVER_PYTHON", paths.get("python").toString());
            var process = builder.start();
            boolean finished;
            try { finished = process.waitFor("clean".equals(action) ? 30 : 5, TimeUnit.MINUTES); }
            catch (InterruptedException e) { process.destroyForcibly(); throw e; }
            if (!finished) {
                process.descendants().forEach(ProcessHandle::destroyForcibly);
                process.destroyForcibly();
                record.put("status", "FAILED");
                record.put("message", "处理超时，请查看运行日志");
            } else if (process.exitValue() != 0) {
                record.put("status", "FAILED");
                record.put("message", tail(directory.resolve("run.log")));
            } else {
                var report = directory.resolve("cleaned/cleaning-report.json");
                var scan = directory.resolve("scan-report.json");
                Path chosen = "clean".equals(action) ? report : scan;
                if (!Files.isRegularFile(chosen)) throw new IOException("处理已完成但未生成报告");
                record.put("report", json.readTree(chosen.toFile()));
                if ("scan".equals(action)) {
                    var document = json.readTree(chosen.toFile());
                    record.put("message", document.path("clean_required").asBoolean()
                        ? "发现缺失或异常数据，建议执行 Spark SQL 清洗" : "未发现需修复的单元格，可继续生成清洗快照");
                } else {
                    var reportNode = json.readTree(chosen.toFile());
                    record.put("message", "清洗完成，可下载结果或登记为新数据版本");
                    record.put("needsReview", reportNode.path("repair").path("changed_cells").asInt(0) > 0);
                }
            }
        } catch (IOException e) {
            record.put("status", "FAILED");
            record.put("message", "无法启动清洗进程，请检查 Python 与 Spark 环境");
        } finally {
            running.remove(id);
            record.put("finishedAt", Instant.now().toString());
            persist(record);
        }
        return record;
    }

    @GetMapping("/{id}") Map<String,Object> get(@PathVariable String id) throws IOException {
        var file = base.resolve("runs").resolve(id).resolve("record.json");
        if (!validId(id) || !Files.isRegularFile(file)) throw notFound();
        return json.readValue(file.toFile(), Map.class);
    }

    @GetMapping("/{id}/log") ResponseEntity<String> log(@PathVariable String id) throws IOException {
        var file = base.resolve("runs").resolve(id).resolve("run.log");
        if (!validId(id) || !Files.isRegularFile(file)) throw notFound();
        return ResponseEntity.ok().contentType(new MediaType("text", "plain", StandardCharsets.UTF_8))
            .body(tail(file, 65536));
    }

    @GetMapping("/{id}/files") List<String> files(@PathVariable String id) throws IOException {
        var directory = base.resolve("runs").resolve(id);
        if (!validId(id) || !Files.isDirectory(directory)) throw notFound();
        try (var stream = Files.walk(directory, 3)) {
            return stream.filter(path -> Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS))
                .map(directory::relativize).map(path -> path.toString().replace('\\', '/'))
                .filter(name -> name.startsWith("cleaned/") || name.endsWith(".json"))
                .sorted().limit(100).toList();
        }
    }

    @GetMapping("/{id}/file") ResponseEntity<FileSystemResource> file(@PathVariable String id,
                                                                     @RequestParam String name) throws IOException {
        var directory = base.resolve("runs").resolve(id);
        if (!validId(id) || !Files.isDirectory(directory)) throw notFound();
        var root = directory.toRealPath();
        var candidates = List.of(root.resolve("cleaned").resolve(name), root.resolve("cleaned/charge_1hour").resolve(name),
            root.resolve(name));
        Path path = candidates.stream().map(Path::normalize).filter(Files::isRegularFile).findFirst()
            .orElseThrow(DataCleaning::notFound);
        if (!path.startsWith(root) || !Files.isRegularFile(path) || !path.toRealPath().startsWith(root)) throw notFound();
        return ResponseEntity.ok().contentType(MediaType.APPLICATION_OCTET_STREAM)
            .header(HttpHeaders.CONTENT_DISPOSITION, ContentDisposition.attachment()
                .filename("cleaned-" + path.getFileName(), StandardCharsets.UTF_8).build().toString())
            .body(new FileSystemResource(path));
    }

    /** Register a completed cleaning run as an audited data version. */
    @PostMapping("/{id}/register")
    @ResponseStatus(HttpStatus.CREATED)
    Map<String,Object> register(@PathVariable String id, @RequestBody(required = false) Submit input) throws IOException, InterruptedException {
        var record = get(id);
        if (!"clean".equals(record.get("kind")) || !"SUCCEEDED".equals(record.get("status")))
            throw bad("只有已完成的清洗结果可以登记为数据版本");
        var cleaned = base.resolve("runs").resolve(id).resolve("cleaned");
        if (!Files.isRegularFile(cleaned.resolve("charge_1hour/volume.csv"))) throw bad("清洗结果文件缺失");
        var label = input == null || input.label() == null ? "" : input.label().strip();
        var profile = input == null || input.profile() == null ? "hourly" : input.profile();
        if (!PROFILES.contains(profile)) throw bad("清洗结果只能登记为小时数据或空间规划数据");
        return versions.register(label, profile, cleaned);
    }

    private List<Map<String,Object>> records() {
        var directory = base.resolve("runs");
        if (!Files.isDirectory(directory)) return List.of();
        try (var stream = Files.list(directory)) {
            return stream.map(path -> path.resolve("record.json"))
                .filter(Files::isRegularFile)
                .map(this::readQuietly).filter(Objects::nonNull)
                .sorted(Comparator.comparing((Map<String,Object> row) -> String.valueOf(row.get("createdAt"))).reversed())
                .limit(50).toList();
        } catch (IOException e) { return List.of(); }
    }

    private Map<String,Object> readQuietly(Path file) {
        try { return json.readValue(file.toFile(), Map.class); }
        catch (IOException e) { return null; }
    }

    private void persist(Map<String,Object> record) throws IOException {
        var directory = Path.of((String) record.get("directory"));
        Files.createDirectories(directory);
        json.writerWithDefaultPrettyPrinter().writeValue(directory.resolve("record.json").toFile(), record);
    }

    private static String tail(Path log) throws IOException {
        if (!Files.isRegularFile(log)) return "运行日志为空";
        var text = Files.readString(log, StandardCharsets.UTF_8);
        return text.length() <= 4000 ? text.strip() : text.substring(text.length() - 4000).strip();
    }

    private static String tail(Path log, int limit) throws IOException {
        if (!Files.isRegularFile(log)) return "";
        var text = Files.readString(log, StandardCharsets.UTF_8);
        return text.length() <= limit ? text : text.substring(text.length() - limit);
    }

    private static void deleteQuietly(Path directory) {
        if (!Files.exists(directory)) return;
        try (var stream = Files.walk(directory)) {
            stream.sorted(Comparator.reverseOrder()).forEach(path -> {
                try { Files.deleteIfExists(path); } catch (IOException ignored) { }
            });
        } catch (IOException ignored) { }
    }

    private static ResponseStatusException bad(String message) { return new ResponseStatusException(HttpStatus.BAD_REQUEST, message); }
    private static ResponseStatusException notFound() { return new ResponseStatusException(HttpStatus.NOT_FOUND, "记录不存在"); }
}
