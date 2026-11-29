"""Regression checks for frozen plans and mixed-family evidence gating."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from researchguard import audit, freeze_plan
from researchguard.report import render_markdown


DEMO = Path(__file__).resolve().parents[1] / "examples" / "traffic"


class PlanTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "bundle"
        shutil.copytree(DEMO, self.root)
        self.manifest = self.root / "manifest.json"
        self.bundle = json.loads(self.manifest.read_bytes())

    def _write(self):
        self.manifest.write_text(json.dumps(self.bundle), encoding="utf-8")

    def _lock(self):
        self._write()
        lock = self.root / "analysis-lock.json"
        lock.write_text(json.dumps(freeze_plan(self.manifest)), encoding="utf-8")
        self.bundle["plan_lock"] = {"path": lock.name, "sha256": sha256(lock.read_bytes()).hexdigest()}
        self._write()
        return lock

    def test_committed_demo_preserves_the_plan_and_verdicts(self):
        report = audit(self.root / "locked_manifest.json", require_lock=True)
        self.assertEqual(report["plan_lock"]["status"], "matched")
        self.assertEqual(report["summary"], {"supported": 2, "insufficient": 1, "blocked": 0})

    def test_lock_can_be_frozen_before_outcome_files_exist(self):
        (self.root / "paired_mae.csv").unlink()
        self._lock()
        report = audit(self.manifest, require_lock=True)
        self.assertEqual(report["plan_lock"]["status"], "matched")
        self.assertTrue(report["plan_lock"]["matches_declared_sha256"])
        self.assertEqual(report["claims"][0]["status"], "blocked")

    def test_lock_detects_a_changed_threshold_and_shrinking_the_family(self):
        self._lock()
        self.bundle["claims"][0]["margin"] = 0.04
        self.bundle["claims"].pop()
        self._write()
        report = audit(self.manifest)
        self.assertEqual(report["summary"]["blocked"], 3)
        self.assertEqual(report["plan_lock"]["changed_fields"],
                         ["#/plan/claims/graph-topology/margin", "#/plan/claims/unmatched-ablation"])
        self.assertIn("Changes from the frozen plan", render_markdown(report))

    def test_lock_catches_changed_initial_seed_set_and_test_method(self):
        self._lock()
        claim = self.bundle["claims"][0]
        claim["planned_units"].pop()
        claim.update(test="paired_win", min_win_probability=0.6)
        self._write()
        fields = audit(self.manifest)["plan_lock"]["changed_fields"]
        self.assertEqual(fields, [
            "#/plan/claims/graph-topology/min_win_probability",
            "#/plan/claims/graph-topology/planned_units",
            "#/plan/claims/graph-topology/test",
        ])

    def test_reordering_runs_and_claims_preserves_lock(self):
        self._lock()
        self.bundle["claims"].reverse()
        self.bundle["claims"][-1]["planned_units"].reverse()
        self._write()
        self.assertEqual(audit(self.manifest, require_lock=True)["plan_lock"]["status"], "matched")

    def test_tampering_with_lock_is_a_bundle_failure(self):
        lock = self._lock()
        lock.write_text(lock.read_text() + "\n", encoding="utf-8")
        report = audit(self.manifest)
        self.assertEqual(report["plan_lock"]["status"], "invalid")
        self.assertEqual(report["bundle_findings"][-1]["code"], "plan_lock_invalid")

    def test_require_lock_blocks_legacy_manifest(self):
        report = audit(self.manifest, require_lock=True)
        self.assertEqual(report["bundle_findings"][-1]["code"], "plan_lock_missing")
        self.assertEqual(report["summary"]["blocked"], 4)

    def test_freeze_command_never_overwrites_lock(self):
        path = self.root / "new-analysis-lock.json"
        command = [sys.executable, "-m", "researchguard", "freeze", str(self.manifest), "--output", str(path)]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        original = path.read_bytes()
        self.assertEqual(json.loads(original)["lock_version"], 1)
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(original, path.read_bytes())

    def test_mixed_family_keeps_old_results_and_identifies_win_estimand(self):
        win = deepcopy(self.bundle["claims"][0])
        win.update(id="graph-win", kind="performance", test="paired_win")
        self.bundle["claims"] = [self.bundle["claims"][0], win]
        self.bundle["design"]["paired_win_assumptions_reviewed"] = True
        self._write()
        report = audit(self.manifest)
        mean, win = report["claims"]
        self.assertEqual(report["analysis"]["family_size"], 2)
        self.assertEqual(win["status"], "supported")
        self.assertEqual(win["statistics"]["wins"], 8)
        self.assertEqual(win["statistics"]["raw_p"], 1 / 256)
        self.assertIn("mean_improvement", mean["statistics"])
        self.assertIn("win_probability", win["statistics"])
        self.assertIn("Simultaneous CI", render_markdown(report))

    def test_missing_assumptions_declaration_blocks_only_affected_test(self):
        claim = self.bundle["claims"][1]
        claim.update(test="paired_win")
        self._write()
        mean, win, *_ = audit(self.manifest)["claims"]
        self.assertEqual(mean["status"], "supported")
        self.assertEqual(win["findings"][-1]["code"], "assumptions_unverified")
        self.assertEqual(win["status"], "blocked")

    def test_csv_margin_ties_count_as_nonwins_without_rounding_artifacts(self):
        claim = self.bundle["claims"][0]
        claim.update(kind="performance", test="paired_win", margin=0.1)
        self.bundle["claims"] = [claim]
        self.bundle["design"]["paired_win_assumptions_reviewed"] = True
        rows = ["unit,graph,no_graph"]
        rows += [f"seed-{index:02d},0.3,0.4" for index in range(1, 5)]
        rows += [f"seed-{index:02d},0.1,0.3" for index in range(5, 9)]
        (self.root / "paired_mae.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        self._write()
        result = audit(self.manifest)["claims"][0]
        self.assertEqual(result["statistics"]["wins"], 4)
        self.assertFalse(result["sources"]["results"]["complete_pairs"][0]["exceeds_margin"])
        self.assertEqual(result["status"], "insufficient")


if __name__ == "__main__":
    unittest.main()
