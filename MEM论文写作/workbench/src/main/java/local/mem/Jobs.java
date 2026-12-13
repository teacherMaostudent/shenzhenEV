package local.mem;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.concurrent.*;

@RestController
@RequestMapping("/api")
class Jobs {
    record Field(String title, int initial, int min, int max) {}
    record Submit(String kind, String parent, Map<String,Integer> values, String capacityRun, Integer capacityPercentile, String dataVersion, String batchId) {}
    record BatchSelection(String batchId) {}
    private static final Set<String> VERSIONED = Set.of("graph-gru", "phase-wma", "residual-wma", "publish", "capacity", "spatial", "siting");
    record CapacityReport(String sha256, Map<Integer,Double> percentiles) {}
    record CapacityInput(String runId, int percentile, double dailyKwh, String reportSha256) {}
    record Task(String title, Map<String,Field> fields, String parentKind, boolean parentRequired) {}
    private static final Map<String,Task> TASKS = Map.of(
        "graph-gru", new Task("图-GRU 训练", graphGruFields(), null, false),
        "phase-wma", new Task("同小时 WMA 校准", Map.of("gridPoints",new Field("WMA 权重网格点数",21,2,101),
            "dayWindow",new Field("同钟点回看天数",14,1,60), "weekWindow",new Field("同周相位回看周数",4,1,12),
            "levelWindow",new Field("水平外推回看小时数",24,1,168),
            "wmaPower",new Field("WMA 递增指数（× 0.1；0 等权，10 线性）",10,0,40)), "graph-gru", true),
        "residual-wma", new Task("残差 WMA 评估", Map.of("tuneWeeks",new Field("调参周数",6,1,8),
            "testWeeks",new Field("测试周数",6,1,8)), null, false),
        "publish", new Task("168 小时预测发布", Map.of(
            "branch",new Field("历史分支：0 日WMA / 1 周WMA / 2 近24小时WMA / 3 日SMA / 4 周SMA",0,0,4),
            "scheme",new Field("权重方案：0 全程统一 / 1 按预测时段",0,0,1),
            "manualPercent",new Field("手动 WMA 占比 %（-1 使用验证权重）",-1,-1,100),
            "threads",new Field("推理 CPU 线程",6,1,16),
            "ensembleMode",new Field("检查点集成方式",0,0,1),
            "ensembleFirst",new Field("第 1 个检查点的相对权重",1,0,100),
            "ensembleSecond",new Field("第 2 个检查点的相对权重",1,0,100),
            "ensembleThird",new Field("第 3 个检查点的相对权重",1,0,100)), "phase-wma", false),
        "capacity", new Task("单桩容量情景分析", Map.of(
            "low",new Field("低情景分位数",50,1,99), "mid",new Field("中情景分位数",75,1,99),
            "high",new Field("高情景分位数",90,1,99), "minDays",new Field("最少有效观测天数",1,1,181),
            "minPiles",new Field("站点最少充电桩数",1,1,200)), null, false),
        "spatial", new Task("空间基准对照", Map.of(
            "sites",new Field("布局站点数",12,1,60), "radiusM",new Field("优化主半径（米）",3000,100,20000),
            "historyWeeks",new Field("规划需求历史周数",4,1,20), "coveragePercent",new Field("TOPSIS 覆盖权重（%）",50,0,100),
            "population",new Field("NSGA-II 种群",64,8,128), "generations",new Field("NSGA-II 代数",100,5,200),
            "seed",new Field("NSGA-II 起始种子",42,0,2147483640), "seedCount",new Field("连续种子数",5,1,10)), null, false),
        "siting", new Task("深圳候选点选址", Map.ofEntries(
            Map.entry("population",new Field("搜索种群",36,8,128)), Map.entry("iterations",new Field("迭代次数",45,5,200)),
            Map.entry("budget",new Field("预算（元）",85000000,1000000,300000000)), Map.entry("spacingM",new Field("最小站距（米）",800,0,5000)),
            Map.entry("radiusM",new Field("覆盖半径（米）",3000,500,10000)), Map.entry("seed",new Field("随机种子",42,0,Integer.MAX_VALUE)),
            Map.entry("pileKw",new Field("单桩功率（kW）",60,10,350)), Map.entry("dailyKwh",new Field("单桩每日服务量（kWh）",720,60,5000)),
            Map.entry("costWeight",new Field("成本偏好权重",34,0,100)), Map.entry("coverageWeight",new Field("覆盖偏好权重",42,0,100)),
            Map.entry("distanceWeight",new Field("距离偏好权重",24,0,100)), Map.entry("demand",new Field("需求：0 两个方案 / 1 融合 / 2 图-GRU",0,0,2)),
            Map.entry("comparePreferences",new Field("同一方案集比较四套固定 TOPSIS 偏好（1 启用）",0,0,1)),
            Map.entry("decayPower",new Field("覆盖距离衰减指数（× 0.1）",10,1,50)),
            Map.entry("uncoveredMultiplier",new Field("未覆盖替代距离（半径倍数 × 0.1）",20,10,100)),
            Map.entry("fitnessCostScale",new Field("适应度成本除数（万元）",10000,1,1000000)),
            Map.entry("fitnessUncoveredWeight",new Field("适应度未覆盖乘数（× 0.1）",22,0,100)),
            Map.entry("fitnessDistanceScale",new Field("适应度距离除数（× 0.1）",80,1,1000)),
            Map.entry("fitnessBudgetScale",new Field("适应度预算超额除数（万元）",10000,1,1000000)),
            Map.entry("fitnessGridScale",new Field("适应度电网超限除数（kW）",10000,1,1000000)),
            Map.entry("penaltyBudgetWeight",new Field("预算超额比例惩罚乘数（× 0.1）",10,0,100)),
            Map.entry("penaltyGridScale",new Field("评价电网超限除数（kW）",10000,1,1000000)),
            Map.entry("penaltyCoverageWeight",new Field("覆盖扣减惩罚乘数（× 0.1）",10,0,100)),
            Map.entry("penaltyDistanceWeight",new Field("距离增加惩罚乘数（公里）",20,0,100)),
            Map.entry("initBase",new Field("初始化基础概率（%）",8,0,100)),
            Map.entry("initDemand",new Field("初始化需求乘数（%）",42,0,100)),
            Map.entry("initCap",new Field("初始化概率上限（%）",72,1,100)),
            Map.entry("leaderProbability",new Field("引导分支概率（%）",55,0,100)),
            Map.entry("exploreStart",new Field("初始探索概率（%）",47,0,100)),
            Map.entry("exploreEnd",new Field("最终探索概率（%）",5,0,100))), "publish", false));
    private static Map<String,Field> graphGruFields() {
        var fields = new LinkedHashMap<String,Field>();
        fields.put("autoTune", new Field("训练方式", 0, 0, 1));
        fields.put("autoTrials", new Field("自动筛选组数（含基线）", 12, 2, 24));
        fields.put("autoPeakTolerance", new Field("峰值 MAE 允许上升（%）", 2, 0, 100));
        fields.put("smoke", new Field("冒烟模式（1 启用，0 完整训练）", 1, 0, 1));
        fields.put("epochs", new Field("训练轮数", 16, 1, 100));
        fields.put("batch", new Field("批大小", 8, 1, 32));
        fields.put("threads", new Field("CPU 线程", 4, 1, 16));
        fields.put("hidden", new Field("GRU 隐层宽度", 16, 4, 128));
        fields.put("layers", new Field("GRU 层数", 1, 1, 4));
        fields.put("dropoutPercent", new Field("GRU 层间 Dropout（%，需至少两层）", 0, 0, 90));
        fields.put("lookback", new Field("历史输入窗口（小时）", 24, 1, 168));
        fields.put("stride", new Field("样本间隔（小时）", 12, 1, 168));
        fields.put("distanceScale", new Field("距离图衰减尺度（0.1 公里）", 50, 1, 1000));
        fields.put("optimizer", new Field("优化器", 0, 0, 2));
        fields.put("learningRate", new Field("学习率（× 0.00001）", 300, 1, 10000));
        fields.put("fusionLearningRate", new Field("直接融合权重学习率（× 0.00001）", 2500, 1, 10000));
        fields.put("weightDecay", new Field("权重衰减（× 0.00001）", 0, 0, 10000));
        fields.put("clipNorm", new Field("梯度裁剪阈值（× 0.1，0 关闭）", 50, 0, 1000));
        fields.put("selfEdge", new Field("邻接图本区权重（相对相邻边，× 0.1）", 10, 1, 100));
        fields.put("neighborEdge", new Field("相邻分区边权（× 0.1，0 只保留本区）", 10, 0, 100));
        fields.put("peakPercentile", new Field("高需求分位数 P", 90, 50, 99));
        fields.put("spatialSmooth", new Field("空间平滑损失系数（× 0.01，0 禁用）", 0, 0, 500));
        fields.put("peakWeight", new Field("峰值损失系数（%）", 15, 0, 500));
        fields.put("dayInit", new Field("日跳连初值（%）", 30, 0, 200));
        fields.put("weekInit", new Field("周跳连初值（%）", 70, 0, 200));
        fields.put("fusionInit", new Field("直接融合中图-GRU 初始占比（%）", 80, 1, 99));
        fields.put("seed", new Field("起始随机种子", 42, 0, Integer.MAX_VALUE - 10));
        fields.put("seedCount", new Field("连续种子数", 3, 1, 10));
        return Collections.unmodifiableMap(fields);
    }

    private final Runs runs;
    private final ExperimentResults results;
    private final ObjectMapper json;
    private final Path project, data, raw, base;
    private final ProjectPaths paths;
    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS, new LinkedBlockingQueue<>());
    private final Semaphore slots = new Semaphore(8);
    private final ConcurrentMap<String,Ticket> tickets = new ConcurrentHashMap<>();
    private final Batches batches;

    private final class Ticket implements Runnable {
        final String id;
        final Runnable work;
        Process child;
        volatile boolean cancelled;
        Ticket(String id, Runnable work) { this.id = id; this.work = work; }
        @Override public void run() {
            try {
                synchronized (this) {
                    if (cancelled || "CANCELLED".equals(runs.get(id).get("status"))) return;
                    runs.state(id, "RUNNING", null, null);
                }
                work.run();
            } finally { release(); }
        }
        void release() { if (tickets.remove(id, this)) slots.release(); }
    }

    private void dispatch(String id, Runnable work) {
        var ticket = new Ticket(id, work);
        tickets.put(id, ticket);
        try { worker.execute(ticket); }
        catch (RuntimeException e) {
            tickets.remove(id, ticket);
            runs.state(id, "FAILED", null, "任务未能进入队列");
            throw e;
        }
    }

    private final DataVersions versions;
    private final RunAcceptance acceptance;

    Jobs(Runs runs, ExperimentResults results, ObjectMapper json, ProjectPaths paths, DataVersions versions, Batches batches,
         RunAcceptance acceptance,
         @Value("${workbench.data}") String data, @Value("${workbench.raw}") String raw) {
        this.runs = runs; this.results = results; this.json = json;
        this.paths = paths; this.versions = versions; this.batches = batches; this.acceptance = acceptance;
        this.project = paths.root();
        this.data = data.isBlank() ? null : Path.of(data).toAbsolutePath().normalize();
        this.raw = !raw.isBlank() ? Path.of(raw).toAbsolutePath().normalize() :
            this.data == null ? null : this.data.resolveSibling("20220901-20230228_station-raw");
        this.base = paths.get("workbenchRuns");
    }
    @Bean ApplicationRunner recheckRuns() { return args -> runs.interruptPending(); }
    @PreDestroy void stop() {
        worker.shutdownNow();
        for (var ticket : tickets.values()) synchronized (ticket) {
            if (ticket.child != null) stopProcessTree(ticket.child);
        }
    }
    private static void stopProcessTree(Process process) {
        process.descendants().forEach(ProcessHandle::destroyForcibly);
        process.destroyForcibly();
    }
    @GetMapping("/tasks") Map<String,Task> catalog() { return TASKS; }
    @GetMapping("/runs") List<Map<String,Object>> list() { return runs.recent(); }
    @GetMapping("/history") Map<String,List<Map<String,Object>>> history() {
        return Map.of("archives", runs.archives(), "datasets", runs.datasets());
    }
    @GetMapping("/runs/{id}") Map<String,Object> get(@PathVariable String id) {
        try { if (!UUID.fromString(id).toString().equals(id)) throw new IllegalArgumentException(); }
        catch (IllegalArgumentException e) { throw new ResponseStatusException(HttpStatus.NOT_FOUND); }
        var run = runs.get(id);
        if (run == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return run;
    }
    @GetMapping("/runs/{id}/children") List<Map<String,Object>> children(@PathVariable String id) {
        get(id);
        return runs.children(id);
    }

    @PostMapping("/runs/{id}/cancel")
    Map<String,String> cancel(@PathVariable String id) {
        get(id);
        var ticket = tickets.get(id);
        if (ticket == null) {
            if (runs.cancel(id) == 0) throw new ResponseStatusException(HttpStatus.CONFLICT, "任务已结束，不能取消");
        } else synchronized (ticket) {
            if (runs.cancel(id) == 0) throw new ResponseStatusException(HttpStatus.CONFLICT, "任务已结束，不能取消");
            ticket.cancelled = true;
            if (worker.remove(ticket)) ticket.release();
            if (ticket.child != null) stopProcessTree(ticket.child);
        }
        return Map.of("id", id, "status", "CANCELLED");
    }

    @PostMapping("/runs/{id}/retry") @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String,String> retry(@PathVariable String id) throws IOException {
        var row = get(id);
        if (!Set.of("FAILED", "INTERRUPTED", "CANCELLED").contains(row.get("status")))
            throw new ResponseStatusException(HttpStatus.CONFLICT, "只能重试失败、中断或取消的任务");
        String kind = row.get("kind").toString();
        var saved = json.readTree(row.get("parameters").toString());
        var batch = saved.path("batchId").asText(null);
        if (FIGURE_KIND.equals(kind)) {
            if ("full".equals(saved.path("mode").asText())) return submitFullThesis(batch, id);
            if ("delivery".equals(saved.path("mode").asText()))
                return submitDelivery(new Delivery((String) row.get("parent_id"), saved.path("label").asText(), batch), id);
            if ("adoption".equals(saved.path("mode").asText()))
                return adopt((String) row.get("parent_id"), new Adoption(saved.path("reviewer").asText(), saved.path("notes").asText()),
                    id, saved.path("previewSha256").asText());
            if ("rollback".equals(saved.path("mode").asText()))
                return rollback((String) row.get("parent_id"), new Adoption(saved.path("reviewer").asText(), saved.path("notes").asText()),
                    id, saved.path("baseSha256").asText(), saved.path("restoreSha256").asText());
            var original = directory(row).resolve("inputs").toRealPath();
            return submitUploadedFigures(batch, id, input -> {
                var file = original.resolve(input.path());
                if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS) || !file.toRealPath().startsWith(original))
                    throw bad("原始 CSV 缺失，请重新上传：" + input.filename());
                return Files.newInputStream(file);
            });
        }
        if (!TASKS.containsKey(kind)) throw bad("无法重试未登记的任务类型");
        var values = new TreeMap<String,Integer>();
        saved.path("values").fields().forEachRemaining(field -> values.put(field.getKey(), field.getValue().intValue()));
        var capacity = saved.path("capacityInput");
        return submit(new Submit(kind, (String) row.get("parent_id"), values,
            capacity.path("runId").asText(null), capacity.has("percentile") ? capacity.path("percentile").asInt() : null,
            saved.path("dataVersion").asText(null), batch), id, saved.path("upstreamFingerprints"));
    }

    @PostMapping("/runs") @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String,String> submit(@RequestBody Submit input) throws IOException { return submit(input, null, null); }

    private Map<String,String> submit(Submit input, String retryOf, com.fasterxml.jackson.databind.JsonNode previousFingerprints) throws IOException {
        if (input.batchId() != null) batches.require(input.batchId());
        var task = input.kind() == null ? null : TASKS.get(input.kind());
        if (task == null) throw bad("未知实验类型");
        var parentRow = input.parent() == null ? null : get(input.parent());
        var inherited = parentRow == null ? "" : json.readTree(parentRow.get("parameters").toString()).path("dataVersion").asText("");
        boolean supportsVersion = VERSIONED.contains(input.kind());
        if (!supportsVersion && input.dataVersion() != null) throw bad("此任务暂不支持小时数据快照");
        boolean siting = "siting".equals(input.kind());
        boolean spatial = "spatial".equals(input.kind());
        boolean capacity = "capacity".equals(input.kind());
        if (supportsVersion && !siting && !inherited.isEmpty() && input.dataVersion() != null && !inherited.equals(input.dataVersion()))
            throw bad("下游任务须沿用上游数据版本");
        String versionId = !supportsVersion ? null : input.dataVersion() != null ? input.dataVersion() : inherited.isEmpty() ? null : inherited;
        var snapshot = versionId == null ? null : versions.snapshot(versionId);
        if (snapshot != null) {
            String profile = snapshot.profile();
            if (capacity ? !profile.equals("capacity") : spatial || siting ? !profile.equals("planning") : profile.equals("capacity"))
                throw bad(capacity ? "请选择站点容量数据版本" : spatial || siting ? "请选择空间与选址数据版本" : "请选择分区小时数据版本");
            if (siting && !inherited.isEmpty() && !inherited.equals(versionId) &&
                !snapshot.hourlyHash().equals(versions.snapshot(inherited).hourlyHash()))
                throw bad("选址版本的小时需求与上游预测使用的版本不一致");
        }
        if (capacity && snapshot == null) {
            if (raw == null || !Files.isDirectory(raw.resolve("charge_5min")) || !Files.isRegularFile(raw.resolve("station_information.csv"))
                || !Files.isRegularFile(raw.resolve("pile_rated_power.csv"))) throw bad("未找到站点原始数据，请配置 WORKBENCH_RAW");
        } else if (snapshot == null && (data == null || !Files.isRegularFile(data.resolve("charge_1hour/volume.csv")))) throw bad("请配置 UrbanEV 分区数据目录 WORKBENCH_DATA");
        Path dataset = snapshot != null ? snapshot.path() : capacity ? raw : data;
        var supplied = input.values() == null ? Map.<String,Integer>of() : input.values();
        if (!task.fields().keySet().containsAll(supplied.keySet())) throw bad("收到未登记的参数");
        var values = new TreeMap<String,Integer>();
        task.fields().forEach((key, field) -> {
            Integer value = supplied.getOrDefault(key, field.initial());
            if (value == null || value < field.min() || value > field.max()) throw bad(field.title() + " 超出范围");
            values.put(key, value);
        });
        if ("graph-gru".equals(input.kind()) && values.get("autoTune") == 1) values.put("smoke", 0);
        if ("graph-gru".equals(input.kind()) && values.get("layers") == 1 && values.get("dropoutPercent") > 0)
            throw bad("GRU 层间 Dropout 需要至少两层");
        if (capacity && !(values.get("low") < values.get("mid") && values.get("mid") < values.get("high")))
            throw bad("低、中、高分位数必须严格递增");
        if ("publish".equals(input.kind()) && values.get("ensembleMode") == 1 &&
            values.get("ensembleFirst") + values.get("ensembleSecond") + values.get("ensembleThird") == 0)
            throw bad("集成权重不能同时为零");
        if ("siting".equals(input.kind()) && (values.get("exploreStart") < values.get("exploreEnd") || values.get("initBase") > values.get("initCap")))
            throw bad("初始探索概率不得低于最终值，初始化基础概率不得高于上限");
        if ("publish".equals(input.kind()) && values.get("manualPercent") >= 0 && values.get("scheme") != 0)
            throw bad("手动权重只能使用全程统一方案");
        if ("siting".equals(input.kind()) && values.get("costWeight") + values.get("coverageWeight") + values.get("distanceWeight") == 0)
            throw bad("TOPSIS 权重不能同时为零");
        CapacityInput capacityInput = null;
        if (input.capacityRun() != null || input.capacityPercentile() != null) {
            if (!"siting".equals(input.kind()) || input.capacityRun() == null || input.capacityPercentile() == null)
                throw bad("只有选址可引用容量报告，且需要同时选择运行和分位数");
            var report = readCapacity(input.capacityRun());
            Double daily = report.percentiles().get(input.capacityPercentile());
            if (daily == null) throw bad("该容量报告未提供所选分位数");
            capacityInput = new CapacityInput(input.capacityRun(), input.capacityPercentile(), daily, report.sha256());
        }
        var inputs = new ArrayList<Path>();
        if (input.parent() != null) {
            if (task.parentKind() == null) throw bad("此任务不接受上游运行");
            var row = parentRow;
            if (!task.parentKind().equals(row.get("kind")) || !"SUCCEEDED".equals(row.get("status")))
                throw bad("请选择相应类型且已成功的上游运行");
            if (task.parentRequired() && json.readTree(row.get("parameters").toString()).path("values").path("smoke").asInt(1) != 0)
                throw bad("校准需要已成功的完整图-GRU 训练");
            if ("publish".equals(input.kind())) inputs.add(directory(get((String)row.get("parent_id"))).resolve("artifacts"));
            inputs.add(directory(row).resolve("artifacts"));
        } else if (task.parentRequired()) throw bad("请选择完整训练运行");
        else if ("publish".equals(input.kind())) {
            inputs.add(paths.get("directFusion"));
            inputs.add(paths.get("phaseWma"));
        } else if ("siting".equals(input.kind())) inputs.add(paths.get("mainCase").resolve("forecast"));
        if (siting && snapshot != null) {
            var manifest = inputs.get(0).resolve("manifest.json");
            if (!Files.isRegularFile(manifest)) throw bad("缺少上游预测清单，无法核对需求版本");
            var forecastHash = json.readTree(manifest.toFile()).path("data_sha256").path("volume").asText("");
            if (forecastHash.isEmpty() || !forecastHash.equals(snapshot.hourlyHash()))
                throw bad("选址版本的小时需求与上游预测清单不一致");
        }
        var fingerprints = upstreamFingerprints(input.kind(), inputs, capacityInput);
        if (previousFingerprints != null && !previousFingerprints.isMissingNode() &&
            !previousFingerprints.equals(json.valueToTree(fingerprints)))
            throw new ResponseStatusException(HttpStatus.CONFLICT, "上游产物已变更，无法按原配置重试");
        if (!slots.tryAcquire()) throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "运行队列已满");
        var id = UUID.randomUUID().toString();
        var category = switch(input.kind()) { case "capacity" -> "capacity"; case "siting", "spatial" -> "siting"; default -> "forecasting"; };
        var relative = category + "/" + input.kind() + "/" + id;
        var dir = base.resolve(relative);
        var parameters = new LinkedHashMap<String,Object>();
        parameters.put("kind", input.kind()); parameters.put("values", values);
        if (input.batchId() != null) parameters.put("batchId", input.batchId());
        if (retryOf != null) parameters.put("retryOf", retryOf);
        parameters.put("datasetDirectory", dataset.toString()); parameters.put("parentRun", input.parent());
        parameters.put("upstreamArtifacts", inputs.stream().map(path -> path.startsWith(project) ? project.relativize(path) : path).map(Path::toString).toList());
        parameters.put("upstreamFingerprints", fingerprints);
        if (capacityInput != null) parameters.put("capacityInput", capacityInput);
        if (snapshot != null) {
            parameters.put("dataVersion", versionId);
            parameters.put("dataProfile", snapshot.profile());
            parameters.put("dataFingerprint", snapshot.report().path("fingerprint").asText());
        }
        try {
            Files.createDirectories(dir.getParent()); Files.createDirectory(dir);
            json.writerWithDefaultPrettyPrinter().writeValue(dir.resolve("parameters.json").toFile(), parameters);
            runs.insert(id, input.kind(), input.parent(), json.writeValueAsString(parameters), relative);
            dispatch(id, () -> execute(id, input.kind(), dir, dataset, inputs, snapshot, fingerprints));
        } catch (RuntimeException | IOException e) { slots.release(); throw e; }
        return Map.of("id", id);
    }
    private static final String FIGURE_KIND = "thesis-figures";
    record FigureInput(String key, String label, String path) {
        public String filename() { return Path.of(path).getFileName().toString(); }
    }
    private static final List<FigureInput> FIGURE_INPUTS = List.of(
        new FigureInput("weekly", "分区周预测", "forecast/weekly_totals.csv"),
        new FigureInput("hourly", "逐小时融合预测", "forecast/phase_fusion_hourly.csv"),
        new FigureInput("ranking", "选址方案排名", "planning/phase_fusion/plan_ranking.csv"),
        new FigureInput("sites", "推荐站点", "planning/phase_fusion/recommended_sites.csv"),
        new FigureInput("candidates", "候选站点与约束", "intermediate/08_candidate_sites_and_constraints.csv"),
        new FigureInput("poi", "高德 POI 特征", "intermediate/08b_amap_poi_features.csv")
    );

    @GetMapping("/thesis-figures/inputs") List<FigureInput> figureInputs() { return FIGURE_INPUTS; }

    @PostMapping(value="/thesis-figures", consumes=MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String,String> submitFigures(@RequestParam Map<String,MultipartFile> uploads, @RequestParam(required=false) String batchId) throws IOException {
        if (batchId != null) batches.require(batchId);
        if (uploads.size() != FIGURE_INPUTS.size()) throw bad("请上传全部六个 CSV 文件");
        for (var input : FIGURE_INPUTS) {
            var file = uploads.get(input.key());
            if (file == null || file.isEmpty()) throw bad("缺少数据：" + input.filename());
            var name = file.getOriginalFilename();
            if (name == null || !name.toLowerCase(Locale.ROOT).endsWith(".csv"))
                throw bad("请选择 CSV 文件：" + input.filename());
        }
        return submitUploadedFigures(batchId, null, input -> uploads.get(input.key()).getInputStream());
    }

    @FunctionalInterface
    private interface FigureSource { InputStream open(FigureInput input) throws IOException; }

    private Map<String,String> submitUploadedFigures(String batchId, String retryOf, FigureSource files) throws IOException {
        if (batchId != null) batches.require(batchId);
        if (!slots.tryAcquire()) throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "运行队列已满");
        var id = UUID.randomUUID().toString();
        var relative = "figures/" + id;
        var dir = base.resolve(relative);
        var dataDir = dir.resolve("inputs");
        var output = dir.resolve("artifacts");
        try {
            Files.createDirectories(output);
            for (var input : FIGURE_INPUTS) {
                var target = dataDir.resolve(input.path());
                Files.createDirectories(target.getParent());
                try (var source = files.open(input)) { Files.copy(source, target); }
            }
            var parameters = new LinkedHashMap<String,Object>();
            parameters.put("kind", FIGURE_KIND);
            parameters.put("inputs", FIGURE_INPUTS.stream().map(FigureInput::path).toList());
            if (batchId != null) parameters.put("batchId", batchId);
            if (retryOf != null) parameters.put("retryOf", retryOf);
            json.writerWithDefaultPrettyPrinter().writeValue(dir.resolve("parameters.json").toFile(), parameters);
            runs.insert(id, FIGURE_KIND, null, json.writeValueAsString(parameters), relative);
            var command = pythonCommand(paths.get("figureScripts").resolve("render_full_main_case_figures.py").toString());
            command.addAll(List.of("--run", dataDir.toString(), "--archive", dataDir.toString(), "--output", output.toString()));
            dispatch(id, () -> executeCommand(id, dir, command, false));
        } catch (RuntimeException | IOException e) { slots.release(); throw e; }
        return Map.of("id", id);
    }

    @PostMapping("/thesis-figures/full")
    @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String,String> submitFullThesis(@RequestBody(required=false) BatchSelection input) throws IOException {
        return submitFullThesis(input == null ? null : input.batchId(), null);
    }

    private Map<String,String> submitFullThesis(String batchId, String retryOf) throws IOException {
        if (batchId != null) batches.require(batchId);
        if (!Files.isRegularFile(paths.get("manuscript").resolve("main.tex")))
            throw bad("未找到正式主稿");
        if (!slots.tryAcquire()) throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "运行队列已满");
        var id = UUID.randomUUID().toString();
        var relative = "figures/" + id;
        var dir = base.resolve(relative);
        try {
            Files.createDirectories(dir.resolve("artifacts"));
            var parameters = new LinkedHashMap<String,Object>();
            parameters.put("kind", FIGURE_KIND); parameters.put("mode", "full");
            parameters.put("source", "正式主稿快照");
            if (batchId != null) parameters.put("batchId", batchId);
            if (retryOf != null) parameters.put("retryOf", retryOf);
            json.writerWithDefaultPrettyPrinter().writeValue(dir.resolve("parameters.json").toFile(), parameters);
            runs.insert(id, FIGURE_KIND, null, json.writeValueAsString(parameters), relative);
            var command = pythonCommand("workbench/python/render_thesis.py");
            command.add(dir.resolve("artifacts").toString());
            dispatch(id, () -> executeCommand(id, dir, command, false));
        } catch (RuntimeException | IOException e) { slots.release(); throw e; }
        return Map.of("id", id);
    }

    record Delivery(String runId, String label, String batchId) {}

    @PostMapping("/thesis-delivery") @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String,String> submitDelivery(@RequestBody Delivery input) throws IOException {
        return submitDelivery(input, null);
    }

    private Map<String,String> submitDelivery(Delivery input, String retryOf) throws IOException {
        if (input.runId() == null) throw bad("请选择已验收运行");
        var run = get(input.runId());
        var review = acceptance.read(input.runId());
        if (!Boolean.TRUE.equals(review.get("accepted"))) throw bad("请选择已验收运行");
        if (RunAcceptance.deliveryItems(run.get("kind")).stream().noneMatch(item -> item.label().equals(input.label())))
            throw bad("该运行没有对应的论文图表交付项");
        if (input.batchId() != null) batches.require(input.batchId());
        var archive = base.resolve("accepted").resolve(review.get("archive_id") + ".zip");
        if (!Files.isRegularFile(archive, LinkOption.NOFOLLOW_LINKS)) throw bad("归档文件缺失");
        if (!slots.tryAcquire()) throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "运行队列已满");
        var id = UUID.randomUUID().toString();
        var relative = "figures/" + id;
        var dir = base.resolve(relative);
        try {
            Files.createDirectories(dir.resolve("artifacts"));
            var parameters = new LinkedHashMap<String,Object>();
            parameters.put("kind", FIGURE_KIND); parameters.put("mode", "delivery");
            parameters.put("sourceRun", input.runId()); parameters.put("label", input.label());
            parameters.put("archiveSha256", review.get("archive_sha256"));
            if (input.batchId() != null) parameters.put("batchId", input.batchId());
            if (retryOf != null) parameters.put("retryOf", retryOf);
            json.writerWithDefaultPrettyPrinter().writeValue(dir.resolve("parameters.json").toFile(), parameters);
            runs.insert(id, FIGURE_KIND, input.runId(), json.writeValueAsString(parameters), relative);
            var command = pythonCommand("workbench/python/render_thesis_delivery.py");
            command.addAll(List.of(archive.toString(), dir.toString()));
            dispatch(id, () -> executeCommand(id, dir, command, false));
        } catch (RuntimeException | IOException e) { slots.release(); throw e; }
        return Map.of("id", id);
    }

    record Adoption(String reviewer, String notes) {}

    @PostMapping("/runs/{id}/adopt-thesis") @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String,String> adopt(@PathVariable String id, @RequestBody Adoption review) throws IOException {
        return adopt(id, review, null, null);
    }

    private Map<String,String> adopt(String previewId, Adoption review, String retryOf, String expectedPreview) throws IOException {
        var preview = get(previewId);
        var saved = json.readTree(preview.get("parameters").toString());
        if (!FIGURE_KIND.equals(preview.get("kind")) || !"SUCCEEDED".equals(preview.get("status")) ||
            !"delivery".equals(saved.path("mode").asText())) throw bad("请选择已成功的论文交付预览");
        String label = saved.path("label").asText();
        String relativeTarget = thesisTarget(label);
        Path pack = directory(preview).resolve("artifacts/thesis-delivery.zip");
        String previewHash = sha256(pack);
        if (expectedPreview != null && !expectedPreview.equals(previewHash))
            throw new ResponseStatusException(HttpStatus.CONFLICT, "交付源文件包已变更，请重新审核");
        String baseline;
        try (var zip = new java.util.zip.ZipFile(pack.toFile())) {
            var entry = zip.getEntry("thesis-delivery-source.json");
            if (entry == null) throw bad("交付包缺少来源清单");
            try (var content = zip.getInputStream(entry)) {
                var source = json.readTree(content);
                if (!label.equals(source.path("label").asText()) || !relativeTarget.equals(source.path("manuscript").asText()) ||
                    !saved.path("sourceRun").equals(source.path("sourceRun")) ||
                    !saved.path("archiveSha256").equals(source.path("archiveSha256"))) throw bad("交付包来源与预览记录不匹配");
                baseline = source.path("manuscriptSha256").asText();
            }
        }
        var parameters = new LinkedHashMap<String,Object>();
        parameters.put("mode", "adoption"); parameters.put("previewRun", previewId);
        parameters.put("label", label); parameters.put("previewSha256", previewHash);
        parameters.put("baseSha256", baseline);
        return submitThesisChange(previewId, review, retryOf, saved.path("batchId").asText(null), parameters, pack);
    }

    @PostMapping("/runs/{id}/rollback-thesis") @ResponseStatus(HttpStatus.ACCEPTED)
    Map<String,String> rollback(@PathVariable String id, @RequestBody Adoption review) throws IOException {
        return rollback(id, review, null, null, null);
    }

    private Map<String,String> rollback(String adoptionId, Adoption review, String retryOf, String expectedBase, String expectedRestore) throws IOException {
        var run = get(adoptionId);
        var saved = json.readTree(run.get("parameters").toString());
        if (!FIGURE_KIND.equals(run.get("kind")) || !"SUCCEEDED".equals(run.get("status")) ||
            !"adoption".equals(saved.path("mode").asText())) throw bad("请选择已成功的主稿纳入任务");
        String label = saved.path("label").asText();
        Path artifacts = directory(run).resolve("artifacts");
        Path backup = artifacts.resolve("previous.tex");
        Path updated = artifacts.resolve("updated.tex");
        Path auditPath = artifacts.resolve("adoption-audit.json");
        for (Path file : List.of(backup, updated, auditPath)) {
            if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS))
                throw new ResponseStatusException(HttpStatus.CONFLICT, "原纳入任务的备份或审核记录缺失");
        }
        var audit = json.readTree(auditPath.toFile());
        String baseline = audit.path("updatedSha256").asText();
        String restore = saved.path("baseSha256").asText();
        if (!label.equals(audit.path("label").asText()) || !thesisTarget(label).equals(audit.path("manuscript").asText()) ||
            !restore.equals(audit.path("baseSha256").asText()) || !restore.equals(sha256(backup)) || !baseline.equals(sha256(updated)) ||
            (expectedBase != null && !expectedBase.equals(baseline)) || (expectedRestore != null && !expectedRestore.equals(restore)))
            throw new ResponseStatusException(HttpStatus.CONFLICT, "原纳入任务的备份或审核指纹不匹配");
        var parameters = new LinkedHashMap<String,Object>();
        parameters.put("mode", "rollback"); parameters.put("adoptionRun", adoptionId);
        parameters.put("label", label); parameters.put("baseSha256", baseline); parameters.put("restoreSha256", restore);
        return submitThesisChange(adoptionId, review, retryOf, saved.path("batchId").asText(null), parameters, backup);
    }

    private static String thesisTarget(String label) {
        return switch (label) {
            case "fig:urbanev-forecast-cycle" -> "figures/fig-urbanev-11-forecast-cycle.tex";
            case "tab:recommended-sites" -> "chapters/location-optimization.tex";
            case "tab:siting-comparison" -> "chapters/urbanev-stwma-system.tex";
            default -> throw bad("未知的主稿图表标签");
        };
    }

    private Map<String,String> submitThesisChange(String parentId, Adoption review, String retryOf, String batch,
                                                Map<String,Object> parameters, Path source) throws IOException {
        boolean rollback = "rollback".equals(parameters.get("mode"));
        String reviewer = Objects.toString(review.reviewer(), "").strip();
        String notes = Objects.toString(review.notes(), "").strip();
        if (reviewer.isEmpty() || reviewer.length() > 100 || notes.isEmpty() || notes.length() > 2000)
            throw bad("请输入审核人（1–100 字）和审核说明（1–2000 字）");
        Path target = paths.get("manuscript").resolve(thesisTarget(parameters.get("label").toString()));
        String baseline = parameters.get("baseSha256").toString();
        String conflict = rollback ? "当前主稿与当次纳入版本不一致，无法回滚" : "正式主稿已变更，请重新生成预览并审核";
        if (!Files.isRegularFile(target, LinkOption.NOFOLLOW_LINKS) || !sha256(target).equals(baseline))
            throw new ResponseStatusException(HttpStatus.CONFLICT, conflict);
        if (!slots.tryAcquire()) throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "运行队列已满");
        String id = UUID.randomUUID().toString();
        String relative = "figures/" + id;
        Path dir = base.resolve(relative);
        String audit = rollback ? "rollback-audit.json" : "adoption-audit.json";
        try {
            parameters.put("kind", FIGURE_KIND);
            parameters.put("reviewer", reviewer); parameters.put("notes", notes);
            if (batch != null) parameters.put("batchId", batch);
            if (retryOf != null) parameters.put("retryOf", retryOf);
            Files.createDirectories(dir.resolve("artifacts"));
            json.writerWithDefaultPrettyPrinter().writeValue(dir.resolve("parameters.json").toFile(), parameters);
            runs.insert(id, FIGURE_KIND, parentId, json.writeValueAsString(parameters), relative);
            var command = pythonCommand("workbench/python/stage_thesis_adoption.py");
            command.addAll(List.of(source.toString(), dir.toString()));
            dispatch(id, () -> executeCommand(id, dir, command, false, () -> promoteThesis(target, baseline, dir, audit, conflict)));
        } catch (RuntimeException | IOException e) { slots.release(); throw e; }
        return Map.of("id", id);
    }

    @FunctionalInterface private interface Finish { void run() throws IOException; }

    private void promoteThesis(Path target, String baseline, Path dir, String auditFile, String conflict) throws IOException {
        var artifacts = dir.resolve("artifacts");
        var audit = json.readTree(artifacts.resolve(auditFile).toFile());
        var temporary = Files.createTempFile(target.getParent(), ".thesis-adoption-", ".tmp");
        try {
            Files.copy(artifacts.resolve("updated.tex"), temporary, StandardCopyOption.REPLACE_EXISTING);
            if (!sha256(temporary).equals(audit.path("updatedSha256").asText()) || !sha256(artifacts.resolve("previous.tex")).equals(baseline))
                throw new IOException("候选图表或备份指纹不匹配");
            if (!Files.isRegularFile(target, LinkOption.NOFOLLOW_LINKS) || !sha256(target).equals(baseline))
                throw new IOException(conflict);
            Files.move(temporary, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } finally { Files.deleteIfExists(temporary); }
    }

    private ArrayList<String> pythonCommand(String script) {
        var python = paths.get("python");
        return new ArrayList<>(List.of(python.toString(), "-I", "-X", "utf8", "-u", project.resolve(script).toString()));
    }

    private Map<String,String> upstreamFingerprints(String kind, List<Path> inputs, CapacityInput capacity) throws IOException {
        var fingerprints = new TreeMap<String,String>();
        if (Set.of("phase-wma", "publish").contains(kind)) {
            Path neural = inputs.get(0);
            Path manifest = neural.resolve("manifest.json");
            fingerprint(fingerprints, manifest);
            fingerprint(fingerprints, neural.resolve("predictions.npz"));
            if ("publish".equals(kind)) {
                var seeds = json.readTree(manifest.toFile()).path("seeds");
                if (!seeds.isArray() || seeds.isEmpty()) throw bad("上游训练清单缺少随机种子");
                for (var seed : seeds) {
                    if (!seed.isIntegralNumber() || !seed.canConvertToInt()) throw bad("上游训练清单的随机种子无效");
                    fingerprint(fingerprints, neural.resolve("graph_gru-" + seed.intValue() + ".pt"));
                }
                fingerprint(fingerprints, inputs.get(1).resolve("manifest.json"));
                fingerprint(fingerprints, inputs.get(1).resolve("fusion_weights.csv"));
            }
        } else if ("siting".equals(kind)) {
            fingerprint(fingerprints, inputs.get(0).resolve("manifest.json"));
            fingerprint(fingerprints, inputs.get(0).resolve("weekly_totals.csv"));
            var archived = paths.get("fullSystemArchive").resolve("intermediate");
            fingerprint(fingerprints, archived.resolve("07_stgnn_forecast_zone_total.csv"));
            fingerprint(fingerprints, archived.resolve("08_candidate_sites_and_constraints.csv"));
            if (capacity != null) {
                Path report = directory(get(capacity.runId())).resolve("artifacts/summary.json");
                fingerprints.put(upstreamPath(report), capacity.reportSha256());
            }
        }
        return fingerprints;
    }

    private String upstreamPath(Path path) {
        path = path.toAbsolutePath().normalize();
        return (path.startsWith(project) ? project.relativize(path) : path).toString().replace('\\', '/');
    }

    private void fingerprint(Map<String,String> fingerprints, Path path) {
        try { fingerprints.put(upstreamPath(path), sha256(path)); }
        catch (IOException e) { throw bad("无法读取上游产物：" + upstreamPath(path)); }
    }

    private static String sha256(Path path) throws IOException {
        try (var input = new java.security.DigestInputStream(Files.newInputStream(path), MessageDigest.getInstance("SHA-256"))) {
            input.transferTo(OutputStream.nullOutputStream());
            return HexFormat.of().formatHex(input.getMessageDigest().digest());
        } catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }

    private void execute(String id, String kind, Path dir, Path dataset, List<Path> inputs,
                         DataVersions.Snapshot snapshot, Map<String,String> fingerprints) {
        if (snapshot != null) {
            try { versions.verify(snapshot); }
            catch (IOException e) {
                runs.state(id, "FAILED", null, "数据快照校验失败，请检查版本文件或重新登记");
                return;
            }
        }
        for (var entry : fingerprints.entrySet()) {
            if (tickets.get(id).cancelled) return;
            try {
                if (sha256(project.resolve(entry.getKey())).equals(entry.getValue())) continue;
            } catch (IOException e) {
                runs.state(id, "FAILED", null, "无法读取上游产物：" + entry.getKey());
                return;
            }
            runs.state(id, "FAILED", null, "上游产物指纹不匹配：" + entry.getKey());
            return;
        }
        var command = pythonCommand("workbench/python/run_experiment.py");
        command.addAll(List.of(kind, dataset.toString(), dir.toString()));
        inputs.forEach(path -> command.add(path.toString()));
        executeCommand(id, dir, command, true);
    }

    private void executeCommand(String id, Path dir, List<String> command, boolean importResults) {
        executeCommand(id, dir, command, importResults, null);
    }

    private void executeCommand(String id, Path dir, List<String> command, boolean importResults, Finish finish) {
        var ticket = tickets.get(id);
        try {
            var builder = new ProcessBuilder(command).directory(project.toFile()).redirectErrorStream(true)
                .redirectOutput(dir.resolve("run.log").toFile());
            builder.environment().remove("WORKBENCH_DB_PASSWORD");
            Process running;
            synchronized (ticket) {
                if (ticket.cancelled) return;
                if (Thread.currentThread().isInterrupted()) throw new InterruptedException();
                running = builder.start(); ticket.child = running;
            }
            int code;
            try { code = running.waitFor(); }
            catch (InterruptedException e) { stopProcessTree(running); throw e; }
            synchronized (ticket) {
                ticket.child = null;
                if (ticket.cancelled) return;
                String error = code == 0 ? null : "查看运行日志";
                if (code == 0 && importResults) {
                    try { results.importDirectory(dir.resolve("artifacts")); }
                    catch (IOException | RuntimeException failure) {
                        error = "训练产物已生成，指标入库待重试";
                        System.getLogger(Jobs.class.getName()).log(System.Logger.Level.WARNING, error, failure);
                    }
                }
                if (code == 0 && finish != null) {
                    try { finish.run(); }
                    catch (IOException e) {
                        Files.writeString(dir.resolve("run.log"), "\n写入主稿失败：" + e.getMessage() + "\n", StandardOpenOption.APPEND);
                        runs.state(id, "FAILED", null, "写入主稿失败，请检查运行日志");
                        return;
                    }
                }
                runs.state(id, code == 0 ? "SUCCEEDED" : "FAILED", code, error);
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            runs.state(id, "INTERRUPTED", null, "服务中断");
        } catch (Exception e) { runs.state(id, "FAILED", null, "无法执行任务，检查解释器及运行目录"); }
    }
    @GetMapping("/capacity/{id}/percentiles") Map<Integer,Double> capacityPercentiles(@PathVariable String id) throws IOException {
        return readCapacity(id).percentiles();
    }
    private CapacityReport readCapacity(String id) throws IOException {
        var row = get(id);
        if (!"capacity".equals(row.get("kind")) || !"SUCCEEDED".equals(row.get("status")))
            throw bad("请选择已成功的容量分析");
        Path summary = directory(row).resolve("artifacts/summary.json");
        if (!Files.isRegularFile(summary)) throw bad("容量分析报告缺失");
        byte[] bytes = Files.readAllBytes(summary);
        var document = json.readTree(bytes);
        var percentiles = new TreeMap<Integer,Double>();
        for (var entry : document.path("reported_percentiles")) {
            int p = entry.asInt(-1);
            var value = document.path("per_pile_daily_throughput_kwh").path("p" + p);
            if (p >= 1 && p <= 99 && value.isNumber() && Double.isFinite(value.asDouble()) && value.asDouble() > 0)
                percentiles.put(p, value.asDouble());
        }
        if (percentiles.isEmpty()) throw bad("容量报告没有正数的单桩吞吐量分位数");
        try {
            return new CapacityReport(HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes)), percentiles);
        } catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }
    private Path directory(Map<String,Object> row) {
        Path dir = base.resolve(row.get("result_dir").toString()).normalize();
        if (!dir.startsWith(base)) throw bad("无效结果目录");
        return dir;
    }
    @GetMapping(value="/runs/{id}/log", produces="text/plain;charset=UTF-8")
    String log(@PathVariable String id) throws IOException {
        var path = directory(get(id)).resolve("run.log");
        if (!Files.isRegularFile(path)) return "";
        try (var file = new RandomAccessFile(path.toFile(), "r")) {
            long length = file.length();
            byte[] bytes = new byte[(int)Math.min(length, 65536)];
            file.seek(length - bytes.length); file.readFully(bytes);
            return new String(bytes, StandardCharsets.UTF_8);
        }
    }
    @GetMapping("/runs/{id}/files") List<String> files(@PathVariable String id) throws IOException {
        Path root = directory(get(id));
        if (!Files.isDirectory(root)) return List.of();
        var build = root.resolve("render-build");
        try (var stream = Files.walk(root, 3)) {
            return stream.filter(p -> !p.startsWith(build) && Files.isRegularFile(p, LinkOption.NOFOLLOW_LINKS))
                .map(root::relativize).map(p -> p.toString().replace('\\','/')).sorted().limit(200).toList();
        }
    }
    @GetMapping("/thesis-figures/sources") Map<String,String> thesisSources() {
        var sources = new LinkedHashMap<String,String>();
        for (String key : List.of("manuscript", "mainCase", "directFusion", "phaseWma",
                "spatialBenchmark", "fullSystemArchive", "baselineArchive", "workbenchRuns")) {
            sources.put(key, project.getRoot().equals(paths.get(key).getRoot())
                ? project.relativize(paths.get(key)).toString().replace('\\', '/') : paths.get(key).toString());
        }
        return sources;
    }
    @GetMapping("/runs/{id}/file") ResponseEntity<FileSystemResource> file(@PathVariable String id, @RequestParam String name) throws IOException {
        var row = get(id);
        Path root = directory(row).toRealPath();
        Path path = root.resolve(name).normalize();
        if (!path.startsWith(root) || !Files.isRegularFile(path) || !path.toRealPath().startsWith(root))
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return ResponseEntity.ok().contentType(MediaType.APPLICATION_OCTET_STREAM)
            .header(HttpHeaders.CONTENT_DISPOSITION, ContentDisposition.attachment().filename("urbanev-" + row.get("kind") + "-" + row.get("id") + "-" + path.getFileName(), StandardCharsets.UTF_8).build().toString())
            .body(new FileSystemResource(path));
    }
    private static ResponseStatusException bad(String message) { return new ResponseStatusException(HttpStatus.BAD_REQUEST, message); }
}
