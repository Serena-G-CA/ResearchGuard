"""Audit labeled synthetic cases and calibrate a mixed all-null family."""

import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import numpy as np
from scipy.stats import binom, binomtest, t

from researchguard import audit
from researchguard.statistics import holm_adjust, sequential_win


DEMO = Path(__file__).resolve().parents[1] / "examples" / "traffic"
# Case, manifest, target claim, expected gate, expected finding codes.
CASES = (
    ("matched-mean", "locked_manifest.json", "graph-topology", "supported", ()),
    ("matched-win-rate", "locked_manifest.json", "graph-win", "supported", ()),
    ("below-practical-margin", "locked_manifest.json", "large-gain", "insufficient", ("threshold_not_met",)),
    ("omitted-seed", "manifest.json", "selected-seeds", "blocked", ("run_inventory_mismatch",)),
    ("unmatched-ablation", "manifest.json", "unmatched-ablation", "blocked",
     ("baseline_fairness_unverified", "mechanism_not_isolated")),
    ("post-hoc-margin", "locked_manifest.json", "graph-topology", "blocked", ("plan_lock_mismatch",)),
    ("dropped-hypothesis", "locked_manifest.json", "graph-topology", "blocked", ("plan_lock_mismatch",)),
    ("tampered-lock", "locked_manifest.json", "graph-topology", "blocked", ("plan_lock_invalid",)),
    ("exact-split-overlap", "manifest.json", "graph-topology", "blocked", ("split_audit_failed",)),
    ("duplicate-pair", "manifest.json", "graph-topology", "blocked", ("pair_evidence_invalid",)),
    ("win-test-ties", "manifest.json", "graph-topology", "insufficient", ("threshold_not_met",)),
    ("holm-borderline", "manifest.json", "graph-topology", "insufficient", ("threshold_not_met",)),
    ("sequential-early-support", "sequential_manifest.json", "sequential-graph-win", "supported", ()),
    ("sequential-short-prefix", "sequential_manifest.json", "sequential-graph-win", "insufficient",
     ("sequential_evidence_pending",)),
    ("sequential-skipped-run", "sequential_manifest.json", "sequential-graph-win", "blocked",
     ("sequential_prefix_invalid",)),
    ("sequential-reordered-plan", "sequential_manifest.json", "sequential-graph-win", "blocked",
     ("plan_lock_mismatch",)),
)


def _write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _change_case(case: str, bundle: dict, root: Path) -> None:
    if case == "post-hoc-margin":
        bundle["claims"][0]["margin"] = 0.01
    elif case == "dropped-hypothesis":
        bundle["claims"].pop()
    elif case == "tampered-lock":
        with (root / "analysis-lock.json").open("a", encoding="utf-8") as lock:
            lock.write("\n")
    elif case == "exact-split-overlap":
        path = root / "splits.json"
        splits = json.loads(path.read_bytes())
        splits["train"].append(splits["test"][0])
        _write_json(path, splits)
    elif case == "duplicate-pair":
        with (root / "paired_mae.csv").open("a", encoding="utf-8") as file:
            file.write("seed-01,2.32,2.48\n")
    elif case == "sequential-reordered-plan":
        bundle["claims"][0]["planned_units"].reverse()
    elif case in {"sequential-short-prefix", "sequential-skipped-run"}:
        path = root / "sequential_mae.csv"
        rows = path.read_text(encoding="utf-8").splitlines()
        selected = rows[:4] if case == "sequential-short-prefix" else rows[:2] + rows[3:]
        path.write_text("\n".join(selected) + "\n", encoding="utf-8")
    elif case in {"win-test-ties", "holm-borderline"}:
        target = bundle["claims"][0]
        target.update(test="paired_win", kind="performance")
        target.pop("mechanism")
        bundle["design"]["paired_win_assumptions_reviewed"] = True
        path = root / "paired_mae.csv"
        if case == "win-test-ties":
            target["margin"] = 0.1
            bundle["claims"] = [target]
            rows = [f"{unit},0.3,0.4" for unit in target["planned_units"]]
            path.write_text("unit,graph,no_graph\n" + "\n".join(rows) + "\n", encoding="utf-8")
        else:
            bundle["claims"] = [target, bundle["claims"][-1]]
            target["planned_units"] = target["planned_units"][:5]
            rows = path.read_text(encoding="utf-8").splitlines()[:6]
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def run_cases() -> dict:
    results = []
    with TemporaryDirectory() as directory:
        for case, manifest, claim_id, expected, expected_findings in CASES:
            root = Path(directory) / case
            shutil.copytree(DEMO, root)
            path = root / manifest
            bundle = json.loads(path.read_bytes())
            _change_case(case, bundle, root)
            _write_json(path, bundle)
            report = audit(path)
            claim = next(item for item in report["claims"] if item["id"] == claim_id)
            findings = sorted({item["code"] for item in report["bundle_findings"] + claim["findings"]})
            statistics = claim["statistics"] or {}
            matched = claim["status"] == expected and set(expected_findings).issubset(findings)
            if case == "holm-borderline":
                matched = matched and statistics["raw_p"] < 0.05 < statistics["holm_p"]
            results.append({
                "case": case,
                "expected_status": expected,
                "actual_status": claim["status"],
                "expected_findings": list(expected_findings),
                "findings": findings,
                "passed": matched,
            })
    return {
        "cases": results,
        "cases_passed": sum(case["passed"] for case in results),
        "false_acceptances": sum(
            case["expected_status"] != "supported" and case["actual_status"] == "supported"
            for case in results
        ),
    }


def simulate_null(trials: int, seed: int) -> dict:
    """Compare family-wise false acceptance with and without Holm at the global null."""
    alpha = 0.05
    units = 24
    family_size = 8
    rho = 0.65
    generator = np.random.default_rng(seed)
    unadjusted = adjusted = 0
    for start in range(0, trials, 256):
        batch = min(256, trials - start)
        draws = generator.normal(size=(batch, units, family_size + 1))
        differences = np.sqrt(rho) * draws[:, :, :1] + np.sqrt(1 - rho) * draws[:, :, 1:]
        mean_study = differences[:, :, :4]
        win_study = differences[:, :, 4:]
        statistic = mean_study.mean(axis=1) / (mean_study.std(axis=1, ddof=1) / np.sqrt(units))
        mean_p = t.sf(statistic, units - 1)
        win_p = binom.sf((win_study > 0).sum(axis=1) - 1, units, 0.5)
        family = np.concatenate((mean_p, win_p), axis=1)
        unadjusted += int((family.min(axis=1) <= alpha).sum())
        adjusted += sum(min(holm_adjust(row.tolist())) <= alpha for row in family)

    def summarize(failures: int) -> dict:
        interval = binomtest(failures, trials).proportion_ci()
        return {
            "false_accepted_families": failures,
            "rate": failures / trials,
            "monte_carlo_ci": [interval.low, interval.high],
        }

    return {
        "trials": trials,
        "seed": seed,
        "alpha": alpha,
        "units_per_test": units,
        "paired_t_claims": 4,
        "paired_win_claims": 4,
        "within_unit_cross_claim_correlation": rho,
        "unadjusted": summarize(unadjusted),
        "holm": summarize(adjusted),
    }


def simulate_monitoring(trials: int, seed: int) -> dict:
    """Replay repeated fixed tests and the anytime-valid gate on the same null streams."""
    alpha, null, horizon = 0.05, 0.5, 100
    generator = np.random.default_rng(seed)
    looks = np.arange(1, horizon + 1)
    repeated = anytime = 0
    for start in range(0, trials, 256):
        batch = min(256, trials - start)
        outcomes = generator.random((batch, horizon)) < null
        wins = np.cumsum(outcomes, axis=1)
        fixed_p = binom.sf(wins - 1, looks, null)
        repeated += int((fixed_p.min(axis=1) <= alpha).sum())
        anytime += sum(sequential_win(row.tolist(), null)["raw_p"] <= alpha for row in outcomes)

    def summarize(crossings: int) -> dict:
        interval = binomtest(crossings, trials).proportion_ci()
        return {
            "false_accepted_streams": crossings,
            "rate": crossings / trials,
            "monte_carlo_ci": [interval.low, interval.high],
        }

    return {
        "trials": trials,
        "seed": seed,
        "alpha": alpha,
        "null_win_probability": null,
        "max_looks": horizon,
        "repeated_fixed_sample": summarize(repeated),
        "anytime_valid": summarize(anytime),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--null-trials", type=int, default=0)
    parser.add_argument("--sequential-trials", type=int, default=0)
    parser.add_argument("--seed", type=int, default=2027)
    args = parser.parse_args()
    if min(args.null_trials, args.sequential_trials, args.seed) < 0:
        parser.error("Trial counts and seed must be nonnegative.")
    report = run_cases()
    if args.null_trials:
        report["all_null_simulation"] = simulate_null(args.null_trials, args.seed)
    if args.sequential_trials:
        report["sequential_null_simulation"] = simulate_monitoring(args.sequential_trials, args.seed)
    print(json.dumps(report, indent=2))
    return int(report["cases_passed"] != len(report["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())
