"""Regression tests for optional stopping, frozen order, and evidence provenance."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from researchguard import audit, freeze_plan
from researchguard.report import render_markdown
from researchguard.statistics import BET_FRACTIONS, sequential_win


DEMO = Path(__file__).resolve().parents[1] / "examples" / "traffic"


class SequentialStatisticsTests(unittest.TestCase):
    def test_mixture_matches_direct_likelihood_ratios(self):
        outcomes = [True, True, False, True, True, False]
        null = 0.65
        report = sequential_win(outcomes, null)
        ratios = [1.0]
        for n in range(1, len(outcomes) + 1):
            prefix = outcomes[:n]
            wins = sum(prefix)
            alternatives = [null + (1 - null) * fraction for fraction in BET_FRACTIONS]
            ratios.append(sum(
                (q / null)**wins * ((1 - q) / (1 - null))**(n - wins)
                for q in alternatives
            ) / len(alternatives))
            self.assertAlmostEqual(report["trajectory"][n - 1]["anytime_p"], 1 / max(ratios))
        self.assertEqual(report["best_look"], ratios.index(max(ratios)))
        self.assertAlmostEqual(report["raw_p"], 1 / max(ratios))

    def test_empty_and_long_streams_remain_well_defined(self):
        empty = sequential_win([], 0.5)
        self.assertEqual(empty["raw_p"], 1.0)
        self.assertIsNone(empty["win_probability"])
        self.assertEqual(empty["best_look"], 0)
        result = sequential_win([True] * 1500 + [False] * 300, 0.5)
        self.assertGreater(result["log_peak_e_value"], 800)
        self.assertEqual(result["best_look"], 1500)
        self.assertEqual(result["raw_p"], 0.0)


class SequentialAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "traffic"
        shutil.copytree(DEMO, root)
        self.manifest = root / "sequential_manifest.json"
        self.results = root / "sequential_mae.csv"
        self.bundle = json.loads(self.manifest.read_bytes())
        self.rows = self.results.read_text().splitlines()

    def _write_results(self, rows):
        self.results.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def _audit(self):
        self.manifest.write_text(json.dumps(self.bundle), encoding="utf-8")
        return audit(self.manifest)

    def test_valid_partial_prefix_has_auditable_peak_and_pending_runs(self):
        report = self._audit()
        claim = report["claims"][0]
        statistic = claim["statistics"]
        self.assertEqual(report["plan_lock"]["status"], "matched")
        self.assertEqual(claim["status"], "supported")
        self.assertEqual(statistic["best_look"], 12)
        self.assertEqual(statistic["n"], 14)
        self.assertEqual(statistic["wins"], 12)
        records = claim["sources"]["results"]
        self.assertEqual(records["complete_pairs"][0], {"unit": "seed-03", "csv_line": 2, "exceeds_margin": True})
        self.assertEqual(records["missing_units"], [])
        self.assertEqual(len(records["pending_units"]), 10)
        self.assertIn("10 planned pairs remain", render_markdown(report))

    def test_header_only_and_short_prefix_wait_without_inference_failure(self):
        for length in (1, 3):
            with self.subTest(length=length):
                self._write_results(self.rows[:length])
                claim = self._audit()["claims"][0]
                self.assertEqual(claim["status"], "insufficient")
                self.assertEqual(claim["statistics"]["n"], length - 1)
                self.assertEqual(claim["findings"][-1]["code"], "sequential_evidence_pending")

    def test_shuffled_skipped_incomplete_and_extra_rows_are_blocked(self):
        for changed in (
            self.rows[:1] + self.rows[1:3][::-1] + self.rows[3:],
            self.rows[:2] + self.rows[3:],
            self.rows[:2] + ["seed-01,,2.48"],
            self.rows + ["other-seed,2.40,2.48"],
        ):
            with self.subTest(first_rows=changed[:4]):
                self._write_results(changed)
                claim = self._audit()["claims"][0]
                self.assertEqual(claim["status"], "blocked")
                self.assertIsNone(claim["statistics"])
                self.assertEqual(claim["findings"][0]["code"], "sequential_prefix_invalid")

    def test_lock_is_required_and_catches_reordered_plan(self):
        lock = self.bundle.pop("plan_lock")
        self.assertEqual(self._audit()["bundle_findings"][0]["code"], "plan_lock_missing")
        self.bundle["plan_lock"] = lock
        self.bundle["claims"][0]["planned_units"].reverse()
        report = self._audit()
        self.assertEqual(report["plan_lock"]["status"], "mismatched")
        self.assertEqual(report["plan_lock"]["changed_fields"], ["#/plan/claims/sequential-graph-win/planned_units"])

    def test_mixed_family_accounts_for_other_unavailable_hypotheses(self):
        fixed = json.loads((self.manifest.parent / "manifest.json").read_bytes())["claims"][2]
        self.bundle["claims"].append(fixed)
        self.bundle["design"]["paired_t_assumptions_reviewed"] = True
        self._audit()
        data = json.dumps(freeze_plan(self.manifest)).encode()
        (self.manifest.parent / "test-lock.json").write_bytes(data)
        self.bundle["plan_lock"] = {"path": "test-lock.json", "sha256": sha256(data).hexdigest()}
        sequential, unavailable = self._audit()["claims"]
        self.assertEqual(unavailable["status"], "blocked")
        self.assertAlmostEqual(sequential["statistics"]["holm_p"], 2 * sequential["statistics"]["raw_p"])


if __name__ == "__main__":
    unittest.main()
