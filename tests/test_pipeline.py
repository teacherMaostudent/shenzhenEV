import unittest
import tempfile
from pathlib import Path

from urbanev_stwma.dynamic_update import DynamicUpdateConfig, run_dynamic_update
from urbanev_stwma.full_system import FullSystemConfig, run_full_system
from urbanev_stwma.config import ForecastConfig, WMAConfig
from urbanev_stwma.mysql_persistence import collect_csv_items, infer_column_types
from urbanev_stwma.pipeline import PipelineConfig, run_pipeline


class PipelineTest(unittest.TestCase):
    def test_small_pipeline_runs(self):
        config = PipelineConfig(
            output_dir="test_outputs",
            zones=16,
            days=14,
            station_count=64,
            forecast=ForecastConfig(history_window=96, horizon=24),
            wma=WMAConfig(population_size=8, iterations=5, budget=20_000_000, random_seed=7),
            random_seed=7,
        )
        result = run_pipeline(config)
        self.assertGreater(len(result["candidates"]), 0)
        self.assertGreater(len(result["ranked"]), 0)
        self.assertIn("summary", result["files"])
        self.assertIn("intermediate_manifest", result["files"])

    def test_dynamic_update_records_history(self):
        config = DynamicUpdateConfig(
            state_dir="test_dynamic_state",
            output_root="test_dynamic_outputs",
            horizon=12,
            population_size=6,
            iterations=3,
            budget=20_000_000,
            random_seed=11,
        )
        result = run_dynamic_update(config, trigger="manual")
        self.assertTrue(Path(result.model_card).exists())
        self.assertTrue(Path(result.error_history).exists())
        self.assertTrue(Path(result.optimization_history).exists())
        self.assertTrue(Path(result.update_report).exists())

    def test_mysql_csv_collection_finds_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            (output_dir / "intermediate").mkdir()
            (output_dir / "recommended_sites.csv").write_text("site_id,score\ns1,0.9\n", encoding="utf-8")
            (output_dir / "intermediate" / "01_features.csv").write_text("zone_id,demand\nz1,10\n", encoding="utf-8")

            items = collect_csv_items(None, output_dir, "none")
        self.assertTrue(any(item.stage == "intermediate" for item in items))
        self.assertTrue(any(item.stage == "final" for item in items))

    def test_mysql_run_id_stays_text(self):
        types = infer_column_types([["20260511T013627Z"], ["20260516T143031Z"]], ["run_id"])
        self.assertEqual(types, ["VARCHAR(255)"])

    def test_full_system_smoke_run(self):
        result = run_full_system(
            FullSystemConfig(
                output_dir="test_full_system_outputs",
                horizon=12,
                population_size=6,
                iterations=3,
                budget=20_000_000,
                random_seed=13,
            )
        )
        self.assertTrue(Path(result["stage_status"]).exists())
        self.assertTrue(Path(result["data_product_catalog"]).exists())
        self.assertTrue(Path(result["scientific_contribution_report"]).exists())


if __name__ == "__main__":
    unittest.main()
