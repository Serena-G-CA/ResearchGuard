"""Load an evidence bundle, audit its claims, and apply the evidence gate."""

import csv
import json
from itertools import combinations
from pathlib import Path

from .evidence import (
    ARTIFACT_ROLES,
    BUDGET_FIELDS,
    Evidence,
    evidence_ref,
    nonempty_text,
    number,
    object_only,
    read_json,
    read_pairs,
    unique_strings,
)
from .plan import TESTS, build_plan, plan_changes, read_manifest
from .statistics import holm_adjust, paired_t, paired_win, sequential_win


EVIDENCE_ERRORS = (OSError, ValueError, OverflowError, RuntimeError, csv.Error)


def _finding(code: str, message: str, source: str, next_step: str) -> dict:
    return {"code": code, "message": message, "source": source, "next_step": next_step}


def _check_artifacts(bundle: dict, evidence: Evidence) -> tuple[dict, list]:
    descriptors = object_only(bundle.get("artifacts", {}), "artifacts")
    artifacts = {}
    findings = []
    for role in ARTIFACT_ROLES:
        try:
            name, digest = evidence_ref(descriptors.get(role), f"artifacts.{role}")
            data, source = evidence.read(name, digest)
            artifacts[role] = {**source, "matches_declared_sha256": True if digest else None}
            if role == "splits":
                _check_splits(data)
        except EVIDENCE_ERRORS as error:
            findings.append(_finding(
                "split_audit_failed" if role == "splits" else "artifact_unverified",
                str(error), f"#/artifacts/{role}",
                f"Supply and verify the {role} artifact before interpreting this test.",
            ))
    return artifacts, findings


def _check_splits(data: bytes) -> None:
    splits = read_json(data, "splits")
    members = {name: unique_strings(splits.get(name), name) for name in ("train", "validation", "test")}
    if not members["train"] or not members["test"]:
        raise ValueError("Train and test split identifiers must be nonempty.")
    for left, right in combinations(members, 2):
        overlap = members[left] & members[right]
        if overlap:
            raise ValueError(f"{left} and {right} share {len(overlap)} sample identifiers.")


def _check_design(design: dict) -> list[dict]:
    checks = (
        ("fixed_before_test", True, "analysis_plan_unverified",
         "Supply a fixed analysis plan recorded before test outcomes were accessed."),
        ("test_used_for_selection", False, "test_selection_risk",
         "Use a fresh test split after freezing model, metric, and reporting choices."),
    )
    return [
        _finding(code, f"Expected a declaration of {expected!r} for {field}.",
                 f"#/design/{field}", next_step)
        for field, expected, code, next_step in checks
        if design.get(field) is not expected
    ]


def _check_plan_lock(bundle: dict, evidence: Evidence, plan: dict, required: bool) -> tuple[dict, list]:
    if "plan_lock" not in bundle:
        lock = {"status": "unprovided", "required": required}
        findings = []
        if required:
            findings.append(_finding(
                "plan_lock_missing", "This audit requires a frozen analysis plan.", "#/plan_lock",
                "Retrieve the analysis lock recorded before test outcomes were accessed.",
            ))
        return lock, findings

    try:
        name, digest = evidence_ref(bundle["plan_lock"], "plan_lock")
        data, source = evidence.read(name, digest)
        changed = plan_changes(plan, read_json(data, name))
    except EVIDENCE_ERRORS as error:
        return {"status": "invalid", "required": required}, [_finding(
            "plan_lock_invalid", str(error), "#/plan_lock",
            "Retrieve the original analysis lock and check its recorded SHA-256 digest.",
        )]

    lock = {
        **source,
        "status": "mismatched" if changed else "matched",
        "required": required,
        "matches_declared_sha256": True if digest else None,
        "changed_fields": changed,
    }
    findings = []
    if changed:
        findings.append(_finding(
            "plan_lock_mismatch", "The current analysis diverges from the frozen plan.",
            source["path"],
            "Audit the original prespecified analysis or evaluate the revised plan on fresh test evidence.",
        ))
    return lock, findings


def _check_budget(claim: dict, location: str, tolerance: float) -> None:
    budgets = object_only(claim.get("budgets"), "budgets")
    nonempty_text(budgets.get("compute_unit"), "budgets.compute_unit")
    arms = [object_only(budgets.get(arm), f"budgets.{arm}") for arm in ("method", "baseline")]
    if any(arm.get("split") != "test" for arm in arms):
        raise ValueError("Both arms must declare evaluation on the test split.")
    recipes = [nonempty_text(arm.get("recipe"), "training recipe ID") for arm in arms]
    mismatches = []
    if recipes[0] != recipes[1]:
        mismatches.append("training recipe")
    for field in BUDGET_FIELDS + ("training_compute",):
        left, right = [number(arm.get(field), field) for arm in arms]
        minimum = 0 if field in {"parameters", "tuning_trials"} else 1
        if field == "training_compute":
            if min(left, right) <= 0:
                raise ValueError("training_compute must be positive.")
        elif min(left, right) < minimum or not (left.is_integer() and right.is_integer()):
            raise ValueError(f"{field} must be an integer of at least {minimum}.")
        field_tolerance = tolerance if field in {"parameters", "training_compute"} else 0
        if abs(left - right) > field_tolerance * max(left, right):
            mismatches.append(field)
    if mismatches:
        raise ValueError(f"Unmatched comparison at {location}: {', '.join(mismatches)}.")


def _check_mechanism(claim: dict, evidence: Evidence, sources: dict) -> str:
    mechanism = object_only(claim.get("mechanism"), "mechanism")
    factor = nonempty_text(mechanism.get("factor"), "mechanism.factor")
    configs = []
    for arm in ("method", "baseline"):
        name, digest = evidence_ref(mechanism.get(f"{arm}_config"), f"{arm}_config")
        data, sources[f"{arm}_config"] = evidence.read(name, digest)
        configs.append(read_json(data, name))
    left, right = configs
    if factor not in left or factor not in right:
        raise ValueError("Both configurations must explicitly define the mechanism factor.")
    changed = {
        key for key in left.keys() | right.keys()
        if key not in left or key not in right
        or json.dumps(left[key], sort_keys=True, allow_nan=False)
        != json.dumps(right[key], sort_keys=True, allow_nan=False)
    }
    if changed != {factor}:
        raise ValueError(f"Only {factor!r} should change. Observed differences: {sorted(changed)}.")
    return factor


def _audit_claim(
    claim: dict, hypothesis: dict, index: int, evidence: Evidence, plan: dict, design: dict,
    blocked: bool,
) -> dict:
    location = f"#/claims/{index}"
    test = hypothesis["test"]
    method = hypothesis["method"]
    baseline = hypothesis["baseline"]
    direction = hypothesis["direction"]
    margin = hypothesis["margin"]
    ordered = hypothesis["planned_units"]
    planned = set(ordered)
    sequential = test == "sequential_win"

    sources = {"manifest": location}
    findings = []
    complete = {}
    mechanism_factor = None

    try:
        name, digest = evidence_ref(claim.get("results"), f"{location}/results")
        data, sources["results"] = evidence.read(name, digest)
        pairs, absent_values = read_pairs(
            data, method, baseline, direction, win_margin=None if test == "paired_t" else margin,
        )
        missing = sorted(planned - pairs.keys())
        extra = sorted(pairs.keys() - planned)
        complete = {unit: value for unit, value in pairs.items() if value.difference is not None}
        if sequential and (list(pairs) != ordered[:len(pairs)] or absent_values):
            findings.append(_finding(
                "sequential_prefix_invalid",
                "Sequential results must be a complete, correctly ordered prefix of the frozen run plan.",
                f"{sources['results']['path']} and {location}/planned_units",
                "Recover the original ordered run log with every observed pair before auditing.",
            ))
        elif not sequential and (missing or extra or absent_values):
            findings.append(_finding(
                "run_inventory_mismatch",
                "Observed units or complete pairs differ from the plan.",
                f"{sources['results']['path']} and {location}/planned_units",
                "Reconcile every planned unit against raw logs and recover the missing pairs.",
            ))
        sources["results"].update({
            "complete_pairs": [
                {"unit": unit, "csv_line": pair.csv_line}
                for unit, pair in (complete.items() if sequential else sorted(complete.items()))
            ],
            "missing_units": missing,
            "unplanned_units": extra,
            "incomplete_units": sorted(absent_values),
        })
        if sequential and not findings:
            sources["results"]["pending_units"] = ordered[len(pairs):]
            sources["results"]["missing_units"] = []
        if test != "paired_t":
            for row in sources["results"]["complete_pairs"]:
                row["exceeds_margin"] = complete[row["unit"]].exceeds_margin
    except EVIDENCE_ERRORS as error:
        findings.append(_finding(
            "pair_evidence_invalid", str(error), f"{location}/results",
            "Export one row per planned independent unit with both original metric values.",
        ))

    try:
        _check_budget(claim, f"{location}/budgets", plan["budget_relative_tolerance"])
    except (ValueError, OverflowError) as error:
        findings.append(_finding(
            "baseline_fairness_unverified", str(error), f"{location}/budgets",
            "Run a matched baseline with the same test split, training recipe, and budget.",
        ))

    if hypothesis["kind"] == "mechanism":
        try:
            mechanism_factor = _check_mechanism(claim, evidence, sources)
        except EVIDENCE_ERRORS as error:
            findings.append(_finding(
                "mechanism_not_isolated", str(error), f"{location}/mechanism",
                "Run a paired, budget-matched comparison that changes only the named factor.",
            ))

    if "statement_source" in claim:
        try:
            descriptor = object_only(claim["statement_source"], f"{location}/statement_source")
            locator = nonempty_text(descriptor.get("locator"), "statement_source.locator")
            name, digest = evidence_ref(descriptor, "statement_source")
            _, source = evidence.read(name, digest)
            sources["statement"] = {**source, "locator": locator}
        except EVIDENCE_ERRORS as error:
            findings.append(_finding(
                "statement_source_unverified", str(error), f"{location}/statement_source",
                "Supply the cited manuscript file and identify the exact claim location.",
            ))

    assumptions_field = f"{test}_assumptions_reviewed"
    if design.get(assumptions_field) is not True:
        findings.append(_finding(
            "assumptions_unverified", f"Review of {test} assumptions is missing.",
            f"#/design/{assumptions_field}",
            "Review the independent paired units and the assumptions of the prespecified test.",
        ))

    statistics = None
    if not blocked and not findings:
        try:
            alpha = plan["alpha"]
            family_size = len(plan["claims"])
            if test == "paired_t":
                differences = [pair.difference for pair in complete.values()]
                statistics = paired_t(differences, margin, alpha, family_size)
            elif sequential:
                outcomes = [pair.exceeds_margin for pair in complete.values()]
                statistics = sequential_win(outcomes, hypothesis["min_win_probability"])
            else:
                wins = sum(pair.exceeds_margin is True for pair in complete.values())
                statistics = paired_win(wins, len(complete), hypothesis["min_win_probability"], alpha, family_size)
        except (ValueError, OverflowError) as error:
            findings.append(_finding(
                "inference_unavailable", str(error), f"{location}/results",
                "Review the paired outcomes and specify a suitable analysis before collecting fresh evidence.",
            ))

    return {
        "id": hypothesis["id"],
        "statement": hypothesis["statement"],
        "kind": hypothesis["kind"],
        "test": test,
        "estimand": TESTS[test],
        "mechanism_factor": mechanism_factor,
        "comparison": {"method": method, "baseline": baseline, "metric": hypothesis["metric"], "direction": direction},
        "minimum_effect": margin,
        "minimum_win_probability": hypothesis.get("min_win_probability"),
        "planned_units": hypothesis["planned_units"],
        "observed_complete_pairs": len(complete),
        "sources": sources,
        "findings": findings,
        "statistics": statistics,
    }


def audit(manifest: str | Path, *, require_lock: bool = False) -> dict:
    """Audit a version-1 JSON bundle. Paths resolve relative to the manifest."""
    bundle, evidence, manifest_source = read_manifest(manifest)
    plan = build_plan(bundle)
    alpha = plan["alpha"]
    design = object_only(bundle.get("design", {}), "design")
    contains_sequential = any(claim["test"] == "sequential_win" for claim in plan["claims"].values())
    lock, plan_findings = _check_plan_lock(bundle, evidence, plan, require_lock or contains_sequential)
    artifacts, bundle_findings = _check_artifacts(bundle, evidence)
    bundle_findings.extend(_check_design(design))
    bundle_findings.extend(plan_findings)
    claims = [
        _audit_claim(claim, hypothesis, index, evidence, plan, design, blocked=bool(bundle_findings))
        for index, (claim, hypothesis) in enumerate(zip(bundle["claims"], plan["claims"].values()))
    ]

    # Keep unavailable claims in the family so missing evidence never shrinks the correction.
    adjusted = holm_adjust([claim["statistics"]["raw_p"] if claim["statistics"] else 1.0 for claim in claims])
    summary = dict.fromkeys(("supported", "insufficient", "blocked"), 0)
    for claim, adjusted_p in zip(claims, adjusted):
        statistics = claim["statistics"]
        if statistics is None:
            status = "blocked"
        else:
            statistics["holm_p"] = adjusted_p
            status = "supported" if adjusted_p <= alpha else "insufficient"
            pending = claim["sources"].get("results", {}).get("pending_units", [])
            if status == "insufficient" and pending:
                claim["findings"].append(_finding(
                    "sequential_evidence_pending", "The monitored prefix has not crossed the family threshold.",
                    claim["sources"]["results"]["path"],
                    "Collect the next frozen run in order if the study is continuing.",
                ))
            elif status == "insufficient":
                claim["findings"].append(_finding(
                    "threshold_not_met", "The adjusted test did not support the prespecified threshold.",
                    claim["sources"]["manifest"],
                    "Plan a fresh fixed-sample evaluation with a sample size justified for the chosen estimand.",
                ))
        claim["status"] = status
        summary[status] += 1
    recommendations = list(dict.fromkeys(
        finding["next_step"]
        for finding in bundle_findings + [finding for claim in claims for finding in claim["findings"]]
    ))
    tests = sorted({claim["test"] for claim in claims})
    return {
        "schema_version": 1,
        "manifest": manifest_source,
        "analysis": {
            "test": "one-sided paired t-test against the minimum effect" if tests == ["paired_t"] else "prespecified paired tests",
            "tests": tests,
            "multiplicity": "Holm family-wise error control",
            "interval_multiplicity": "Bonferroni simultaneous coverage",
            "alpha": alpha,
            "family_size": len(claims),
            "budget_relative_tolerance": plan["budget_relative_tolerance"],
        },
        "plan_lock": lock,
        "artifact_inventory": artifacts,
        "file_inventory": list(evidence.files.values()),
        "bundle_findings": bundle_findings,
        "summary": summary,
        "claims": claims,
        "recommended_next_steps": recommendations,
    }
