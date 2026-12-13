package local.mem;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/** Adds columns that older databases cannot get from the idempotent schema script. */
@Component
class Migrations implements ApplicationRunner {
    private final JdbcTemplate db;

    Migrations(JdbcTemplate db) { this.db = db; }

    @Override public void run(ApplicationArguments args) {
        addMetricTableName();
    }

    private void addMetricTableName() {
        Integer present = db.queryForObject("""
            SELECT COUNT(*) FROM information_schema.columns
            WHERE table_schema=DATABASE() AND table_name='wb_experiment_metric' AND column_name='table_name'
            """, Integer.class);
        if (present != null && present == 0) {
            db.execute("ALTER TABLE wb_experiment_metric ADD COLUMN table_name VARCHAR(64) NOT NULL DEFAULT ''");
        }
    }
}
