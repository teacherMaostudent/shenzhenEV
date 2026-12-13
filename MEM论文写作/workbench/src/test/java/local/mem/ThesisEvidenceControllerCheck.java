package local.mem;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/** Standalone regression test for the workbench's dependency-only Java test classpath. */
public class ThesisEvidenceControllerCheck {
    private static final String SOURCE = "experiments/observed-wma-siting-20261204/weekly_layouts.csv";
    private static final Path INJECTED_ARCHIVE = Path.of("test-experiments/observed-wma-siting-20261204/weekly_layouts.csv");

    public static void main(String[] args) throws Exception {
        String configured = System.getenv("THESIS_EVIDENCE_TEST_PROJECT");
        Path project = Path.of(configured != null && !configured.isBlank() ? configured : (args.length == 0 ? ".." : args[0]));
        ObjectMapper json = new ObjectMapper();
        Path temporary = Files.createTempDirectory("thesis-evidence-test-");
        try {
            Files.writeString(temporary.resolve("project-paths.json"), "{\"experiments\":\"test-experiments\"}");
            Path archive = temporary.resolve(INJECTED_ARCHIVE);
            Files.createDirectories(archive.getParent());
            var controller = new ThesisEvidenceController(new ProjectPaths(json, temporary.toString()));

            expectStatus(controller, HttpStatus.NOT_FOUND, "缺失");

            // Reverse the frozen data rows so the test exercises date pairing independently of file order.
            var rows = new ArrayList<>(Files.readAllLines(project.resolve(SOURCE)));
            Collections.reverse(rows.subList(1, rows.size()));
            Files.write(archive, rows);
            var result = controller.observedSiting();
            var document = json.readTree(json.writeValueAsBytes(result));
            System.out.println(json.writerWithDefaultPrettyPrinter().writeValueAsString(document));
            check(document.size() == 4, "top-level JSON field count");
            check(SOURCE.equals(document.path("source").asText()), "relative source");
            String scope = document.path("scope").asText();
            for (String text : List.of("事后固定候选池", "同一预算上限", "成本可以不同", "共享容量", "发布", "三月")) {
                check(scope.contains(text), "scope describes " + text);
            }
            var weeks = document.path("weeks");
            check(weeks.size() == 6 && weeks.get(0).size() == 5, "six weekly records with five fields");
            check(weeks.get(0).path("start").asText().equals("2023-01-18"), "first week is sorted");
            check(weeks.get(5).path("start").asText().equals("2023-02-22"), "last week is sorted");
            check(weeks.get(0).path("baselineCoverage").isNumber(), "weekly coverage is a JSON number");
            check(weeks.get(0).path("fusionCoverage").isNumber(), "weekly fusion coverage is a JSON number");
            decimal(result.weeks().get(0).baselineCoverage(), "0.5282190130942374");
            decimal(result.weeks().get(0).fusionCoverage(), "0.4845006509049572");
            decimal(result.weeks().get(0).baselineCost(), "8389.63338");
            decimal(result.weeks().get(0).fusionCost(), "8081.13624");

            var summary = result.summary();
            check(document.path("summary").size() == 8, "summary JSON field count");
            decimal(summary.baselineCoverage().setScale(4, RoundingMode.HALF_UP), "0.3955");
            decimal(summary.fusionCoverage().setScale(4, RoundingMode.HALF_UP), "0.3823");
            decimal(summary.baselineCost().setScale(2, RoundingMode.HALF_UP), "8237.83");
            decimal(summary.fusionCost().setScale(2, RoundingMode.HALF_UP), "8184.41");
            decimal(summary.coverageDeltaPp().setScale(2, RoundingMode.HALF_UP), "-1.32");
            decimal(summary.costDelta().setScale(2, RoundingMode.HALF_UP), "-53.42");
            check(summary.decreased() == 5 && summary.increased() == 1, "weekly coverage directions");

            // Change a coverage in the injected copy and verify that the same controller reads it again.
            String firstRow = rows.get(1);
            String[] columns = firstRow.split(",", -1);
            columns[8] = "0.999";
            rows.set(1, String.join(",", columns));
            Files.write(archive, rows);
            var updated = controller.observedSiting();
            decimal(updated.weeks().get(5).fusionCoverage(), "0.999");
            check(updated.summary().fusionCoverage().compareTo(summary.fusionCoverage()) > 0, "summary updates from CSV");

            rows.remove(1);
            Files.write(archive, rows);
            expectStatus(controller, HttpStatus.UNPROCESSABLE_ENTITY, "无法配对");

            rows.set(1, firstRow.replace(",phase_wma,", ",graph_gru,"));
            Files.write(archive, rows);
            expectStatus(controller, HttpStatus.UNPROCESSABLE_ENTITY, "重复");

            columns[8] = "NaN";
            rows.set(1, String.join(",", columns));
            Files.write(archive, rows);
            expectStatus(controller, HttpStatus.UNPROCESSABLE_ENTITY, "格式无效");
        } finally {
            List<Path> files;
            try (var entries = Files.walk(temporary)) {
                files = entries.sorted(Comparator.reverseOrder()).toList();
            }
            for (Path file : files) Files.deleteIfExists(file);
        }
        System.out.println("ThesisEvidenceControllerCheck passed (valid, refreshed, missing, unpaired, duplicate and malformed archive)");
    }

    private static void expectStatus(ThesisEvidenceController controller, HttpStatus status, String message) {
        try {
            controller.observedSiting();
            throw new AssertionError("Expected status " + status);
        } catch (ResponseStatusException e) {
            check(e.getStatusCode().equals(status) && e.getReason().contains(message), "expected " + status + " and " + message + ", got " + e);
        }
    }

    private static void decimal(BigDecimal actual, String expected) {
        check(actual.compareTo(new BigDecimal(expected)) == 0, "expected " + expected + ", got " + actual);
    }

    private static void check(boolean condition, String description) {
        if (!condition) throw new AssertionError(description);
    }
}
