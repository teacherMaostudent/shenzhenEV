package local.mem;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Path;

@Component
class ProjectPaths {
    private final Path root;
    private final JsonNode config;

    ProjectPaths(ObjectMapper json, @Value("${workbench.project}") String project) throws IOException {
        root = Path.of(project).toAbsolutePath().normalize();
        config = json.readTree(root.resolve("project-paths.json").toFile());
    }

    Path root() { return root; }

    Path get(String key) {
        JsonNode value = config.path(key);
        if (!value.isTextual() || value.asText().isBlank())
            throw new IllegalStateException("Missing project-paths.json entry: " + key);
        return root.resolve(value.asText()).normalize();
    }
}
