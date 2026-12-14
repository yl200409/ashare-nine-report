from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import ashare_analyzer


ROOT = Path(__file__).resolve().parents[1]


class EnvironmentTests(unittest.TestCase):
    def test_python_version_supports_the_project(self) -> None:
        self.assertGreaterEqual(sys.version_info[:2], (3, 10))

    def test_required_directories_exist(self) -> None:
        for relative in (
            "ashare_analyzer",
            "config",
            "data/samples",
            "docs",
            "examples",
            "templates",
            "tests",
        ):
            with self.subTest(relative=relative):
                self.assertTrue((ROOT / relative).is_dir())

    def test_required_project_files_exist(self) -> None:
        for relative in (
            "README.md",
            "CHANGELOG.md",
            "LICENSE",
            "DISCLAIMER.md",
            ".gitignore",
            "pyproject.toml",
            "examples/demo_tdx.csv",
            "examples/demo_report.md",
            "templates/nine-section-report.md",
            "docs/methodology.md",
        ):
            with self.subTest(relative=relative):
                self.assertTrue((ROOT / relative).is_file())

    def test_rules_configuration_is_complete(self) -> None:
        path = ROOT / "config" / "rules_v21.json"
        self.assertTrue(path.is_file())
        rules = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(rules["knowledge_base_version"], "2.1")
        self.assertEqual(rules["primary_timeframe"], "daily")
        self.assertEqual(
            rules["auxiliary_timeframes"],
            ["120m", "90m", "60m"],
        )
        self.assertEqual(rules["channels"]["short_high"]["period"], 25)
        self.assertEqual(rules["channels"]["long_low"]["period"], 90)
        self.assertEqual(rules["channels"]["long_warmup_bars"], 150)
        self.assertEqual(rules["divergence"]["price_field"], "close")
        self.assertEqual(len(rules["divergence"]["top_conditions"]), 4)
        self.assertEqual(len(rules["divergence"]["bottom_conditions"]), 4)
        self.assertEqual(
            rules["divergence"]["lock_thresholds"]["locked_above"],
            0.30,
        )
        self.assertEqual(rules["nine_turn"]["comparison_lag"], 4)
        self.assertEqual(rules["nine_turn"]["required_count"], 9)
        self.assertEqual(rules["position"]["single_stock_cap_pct"], 30)
        self.assertEqual(rules["position"]["trial_cap_pct"], 10)
        self.assertEqual(rules["backtest"]["signal_execution"], "next trading day open")
        self.assertEqual(ashare_analyzer.__version__, "0.2.0")


if __name__ == "__main__":
    unittest.main()
