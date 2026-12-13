package local.mem;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.math.BigDecimal;
import java.math.MathContext;
import java.nio.file.Files;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

@RestController
class ThesisEvidenceController {
    private static final String ARCHIVE = "observed-wma-siting-20261204/weekly_layouts.csv";
    private static final String SOURCE = "experiments/" + ARCHIVE;
    private static final String BASELINE = "graph_gru";
    private static final String FUSION = "phase_wma";
    private static final int WEEK_COUNT = 6;
    private static final String SCOPE = "六周历史选址回放在事后固定候选池内比较图-GRU 与 60% 同小时 WMA 主融合。"
        + "候选池筛选使用了部分历史起点之后的信息，因此不是严格的事前全流程验证。两组采用同一预算上限，"
        + "但所选方案的模型成本可以不同，成本单位为万元。"
        + "覆盖率是依据 UrbanEV 历史同期发布的分区需求、按共享容量分配计算的模拟服务比例，"
        + "与三月案例所用的预测需求加距离衰减代理覆盖不是同一指标。"
        + "汇总对六周等权，变化量为融合减基线。";

    private final Path archive;

    ThesisEvidenceController(ProjectPaths paths) {
        archive = paths.get("experiments").resolve(ARCHIVE);
    }

    @GetMapping("/api/thesis-evidence/observed-siting")
    Evidence observedSiting() {
        List<String> lines;
        try {
            lines = Files.readAllLines(archive);
        } catch (NoSuchFileException e) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "历史选址回放归档缺失：" + SOURCE);
        } catch (IOException e) {
            throw invalid("无法读取 CSV");
        }
        List<Week> weeks = pairedWeeks(lines);
        return new Evidence(SCOPE, weeks, summarize(weeks), SOURCE);
    }

    private static List<Week> pairedWeeks(List<String> lines) {
        if (lines.isEmpty()) throw invalid("CSV 为空");
        String[] header = fields(lines.get(0).replaceFirst("^﻿", ""), 1);
        Map<String, Integer> columns = new HashMap<>();
        for (int i = 0; i < header.length; i++) {
            if (header[i].isEmpty() || columns.putIfAbsent(header[i], i) != null) {
                throw invalid("CSV 列名为空或重复");
            }
        }
        for (String name : List.of("start", "model", "coverage", "cost")) {
            if (!columns.containsKey(name)) throw invalid("CSV 缺少列 " + name);
        }

        Map<LocalDate, Map<String, Layout>> byWeek = new TreeMap<>();
        for (int i = 1; i < lines.size(); i++) {
            int lineNumber = i + 1;
            String[] row = fields(lines.get(i), lineNumber);
            if (row.length != header.length) throw invalid("第 " + lineNumber + " 行列数不符");

            String model = row[columns.get("model")];
            if (!model.equals(BASELINE) && !model.equals(FUSION)) {
                throw invalid("第 " + lineNumber + " 行模型标识不符");
            }
            LocalDate start;
            BigDecimal coverage;
            BigDecimal cost;
            try {
                start = LocalDate.parse(row[columns.get("start")]);
                coverage = new BigDecimal(row[columns.get("coverage")]);
                cost = new BigDecimal(row[columns.get("cost")]).movePointLeft(4);
            } catch (DateTimeParseException | NumberFormatException e) {
                throw invalid("第 " + lineNumber + " 行的日期、覆盖率或成本格式无效");
            }
            if (coverage.signum() < 0 || coverage.compareTo(BigDecimal.ONE) > 0 || cost.signum() < 0) {
                throw invalid("第 " + lineNumber + " 行覆盖率须为 0 至 1 的比例，成本须为非负数");
            }
            Map<String, Layout> pair = byWeek.computeIfAbsent(start, key -> new HashMap<>());
            if (pair.putIfAbsent(model, new Layout(coverage, cost)) != null) {
                throw invalid(start + " 的 " + model + " 布局重复");
            }
        }

        List<Week> weeks = new ArrayList<>();
        for (var entry : byWeek.entrySet()) {
            LocalDate start = entry.getKey();
            Layout baseline = entry.getValue().get(BASELINE);
            Layout fusion = entry.getValue().get(FUSION);
            if (baseline == null || fusion == null) throw invalid(start + " 缺少基线或融合布局，无法配对");
            weeks.add(new Week(start.toString(), baseline.coverage(), fusion.coverage(), baseline.cost(), fusion.cost()));
        }
        if (weeks.size() != WEEK_COUNT) throw invalid("归档须包含 " + WEEK_COUNT + " 个历史周的完整配对，实际为 " + weeks.size());
        return List.copyOf(weeks);
    }

    private static String[] fields(String line, int lineNumber) {
        // The frozen export uses unquoted comma-delimited fields and semicolons inside site lists.
        if (line.indexOf('"') >= 0) throw invalid("第 " + lineNumber + " 行含有归档格式不支持的引号");
        return line.split(",", -1);
    }

    private static Summary summarize(List<Week> weeks) {
        BigDecimal baselineCoverage = BigDecimal.ZERO;
        BigDecimal fusionCoverage = BigDecimal.ZERO;
        BigDecimal baselineCost = BigDecimal.ZERO;
        BigDecimal fusionCost = BigDecimal.ZERO;
        int decreased = 0;
        int increased = 0;
        for (Week week : weeks) {
            baselineCoverage = baselineCoverage.add(week.baselineCoverage());
            fusionCoverage = fusionCoverage.add(week.fusionCoverage());
            baselineCost = baselineCost.add(week.baselineCost());
            fusionCost = fusionCost.add(week.fusionCost());
            int comparison = week.fusionCoverage().compareTo(week.baselineCoverage());
            if (comparison < 0) decreased++;
            if (comparison > 0) increased++;
        }
        BigDecimal count = BigDecimal.valueOf(weeks.size());
        return new Summary(baselineCoverage.divide(count, MathContext.DECIMAL128),
            fusionCoverage.divide(count, MathContext.DECIMAL128), baselineCost.divide(count, MathContext.DECIMAL128),
            fusionCost.divide(count, MathContext.DECIMAL128),
            fusionCoverage.subtract(baselineCoverage).movePointRight(2).divide(count, MathContext.DECIMAL128),
            fusionCost.subtract(baselineCost).divide(count, MathContext.DECIMAL128), decreased, increased);
    }

    private static ResponseStatusException invalid(String reason) {
        return new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "历史选址回放归档无效：" + reason);
    }

    record Evidence(String scope, List<Week> weeks, Summary summary, String source) {}

    record Week(String start, BigDecimal baselineCoverage, BigDecimal fusionCoverage,
                BigDecimal baselineCost, BigDecimal fusionCost) {}

    record Summary(BigDecimal baselineCoverage, BigDecimal fusionCoverage, BigDecimal baselineCost,
                   BigDecimal fusionCost, BigDecimal coverageDeltaPp, BigDecimal costDelta, int decreased, int increased) {}

    private record Layout(BigDecimal coverage, BigDecimal cost) {}
}
