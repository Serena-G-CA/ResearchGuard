"""End-to-end checks for common failures in paired experiment evidence."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from researchguard import audit
from researchguard.report import render_markdown


DEMO = Path(__file__).resolve().parents[1] / "examples" / "traffic"


class AuditTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "traffic"
        shutil.copytree(DEMO, self.root)
        self.manifest = self.root / "manifest.json"
        self.bundle = json.loads(self.manifest.read_bytes())

    def run_audit(self):
        self.manifest.write_text(json.dumps(self.bundle), encoding="utf-8")
        return audit(self.manifest)

    def test_demo_verdicts_and_provenance(self):
        report = self.run_audit()
        graph, large, selected, unmatched = report["claims"]
        self.assertEqual(report["summary"], {"supported": 1, "insufficient": 1, "blocked": 2})
        self.assertEqual(graph["status"], "supported")
        self.assertEqual(large["status"], "insufficient")
        stats = graph["statistics"]
        self.assertAlmostEqual(stats["mean_improvement"], 0.14375)
        self.assertAlmostEqual(stats["holm_p"], stats["raw_p"] * 4)
        self.assertEqual(graph["sources"]["results"]["complete_pairs"][0], {"unit": "seed-01", "csv_line": 2})
        self.assertEqual(graph["sources"]["results"]["sha256"], sha256((self.root / "paired_mae.csv").read_bytes()).hexdigest())
        self.assertEqual(selected["sources"]["results"]["missing_units"], ["seed-03"])
        self.assertEqual({finding["code"] for finding in unmatched["findings"]},
                         {"baseline_fairness_unverified", "mechanism_not_isolated"})

    def test_duplicate_unit_blocks_claim(self):
        pairs = self.root / "paired_mae.csv"
        with pairs.open("a", encoding="utf-8") as file:
            file.write("seed-01,2.0,2.5\n")
        claim = self.run_audit()["claims"][0]
        self.assertEqual(claim["findings"][0]["code"], "pair_evidence_invalid")
        self.assertIsNone(claim["statistics"])

    def test_blank_metric_and_unplanned_unit_are_identified(self):
        pairs = self.root / "paired_mae.csv"
        content = pairs.read_text().splitlines()
        content[1] = "seed-01,,2.48"
        content.append("seed-99,2.0,2.5")
        pairs.write_text("\n".join(content) + "\n")
        claim = self.run_audit()["claims"][0]
        self.assertEqual(claim["status"], "blocked")
        self.assertEqual(claim["sources"]["results"]["incomplete_units"], ["seed-01"])
        self.assertEqual(claim["sources"]["results"]["unplanned_units"], ["seed-99"])

    def test_expected_hash_matches_and_tampering_blocks(self):
        protocol = self.root / "protocol.md"
        self.bundle["artifacts"]["protocol"]["sha256"] = sha256(protocol.read_bytes()).hexdigest()
        self.assertTrue(self.run_audit()["artifact_inventory"]["protocol"]["matches_declared_sha256"])
        protocol.write_text("Altered", encoding="utf-8")
        report = self.run_audit()
        self.assertEqual(report["summary"]["blocked"], 4)
        self.assertIn("SHA-256 mismatch", report["bundle_findings"][0]["message"])

    def test_sample_id_overlap_blocks_family(self):
        (self.root / "splits.json").write_text(
            json.dumps({"train": ["u"], "validation": [], "test": ["u"]}), encoding="utf-8"
        )
        report = self.run_audit()
        self.assertEqual(report["bundle_findings"][0]["code"], "split_audit_failed")
        self.assertEqual(report["summary"]["supported"], 0)

    def test_unknown_design_or_test_reuse_blocks_family(self):
        self.bundle["design"].pop("fixed_before_test")
        self.bundle["design"]["test_used_for_selection"] = True
        report = self.run_audit()
        self.assertEqual(report["summary"]["blocked"], 4)
        self.assertEqual(
            [finding["code"] for finding in report["bundle_findings"]],
            ["analysis_plan_unverified", "test_selection_risk"],
        )

    def test_nonmatching_training_recipe_blocks(self):
        self.bundle["claims"][0]["budgets"]["baseline"]["recipe"] = "different"
        claim = self.run_audit()["claims"][0]
        self.assertEqual(claim["status"], "blocked")
        self.assertIn("training recipe", claim["findings"][0]["message"])

    def test_source_path_cannot_leave_bundle(self):
        (self.root.parent / "outside.csv").write_bytes((self.root / "paired_mae.csv").read_bytes())
        self.bundle["claims"][0]["results"]["path"] = "../outside.csv"
        report = self.run_audit()
        self.assertEqual(report["claims"][0]["status"], "blocked")
        self.assertNotIn("outside.csv", [source["path"] for source in report["file_inventory"]])

    def test_symlink_cannot_leave_bundle(self):
        outside = self.root.parent / "outside.csv"
        outside.write_bytes((self.root / "paired_mae.csv").read_bytes())
        try:
            (self.root / "link.csv").symlink_to(outside)
        except OSError:
            self.skipTest("The environment cannot create symlinks.")
        self.bundle["claims"][0]["results"]["path"] = "link.csv"
        claim = self.run_audit()["claims"][0]
        self.assertEqual(claim["status"], "blocked")

    def test_nonfinite_csv_and_constant_variance_block(self):
        pairs = self.root / "paired_mae.csv"
        for first_value, code in [("NaN", "pair_evidence_invalid"), ("1", "inference_unavailable")]:
            with self.subTest(code=code):
                rows = [f"seed-{index:02d},{first_value},2" for index in range(1, 9)]
                pairs.write_text("unit,graph,no_graph\n" + "\n".join(rows) + "\n")
                claim = self.run_audit()["claims"][0]
                self.assertEqual(claim["status"], "blocked")
                self.assertEqual(claim["findings"][0]["code"], code)

    def test_report_cites_statement_location_and_escapes_html(self):
        self.bundle["claims"][0]["statement"] = 'Claim <img src="external"> | another cell'
        self.bundle["claims"][0]["statement_source"] = {"path": "protocol.md", "locator": "paragraph 1"}
        report = self.run_audit()
        rendered = render_markdown(report)
        self.assertIn("&lt;img", rendered)
        self.assertIn("paragraph 1", rendered)
        self.assertIn("Claim evidence", rendered)

    def test_cli_exit_status_json_and_existing_output(self):
        destination = self.root / "report.json"
        command = [sys.executable, "-m", "researchguard", "audit", str(self.manifest),
                   "--format", "json", "--output", str(destination), "--require-supported"]
        first = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(first.returncode, 2, first.stderr)
        self.assertEqual(json.loads(destination.read_text())["summary"]["supported"], 1)
        original = destination.read_bytes()
        second = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(second.returncode, 1)
        self.assertEqual(destination.read_bytes(), original)

    def test_duplicate_json_property_is_rejected(self):
        self.manifest.write_text('{"schema_version": 1, "schema_version": 2}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate JSON property"):
            audit(self.manifest)


if __name__ == "__main__":
    unittest.main()
