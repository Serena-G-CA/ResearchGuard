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
from .statistics import holm_adjust, paired_t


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


def _check_design(bundle: dict) -> list[dict]:
    design = object_only(bundle.get("design", {}), "design")
    checks = (
        ("fixed_before_test", True, "analysis_plan_unverified",
         "Supply a fixed analysis plan recorded before test outcomes were accessed."),
        ("test_used_for_selection", False, "test_selection_risk",
         "Use a fresh test split after freezing model, metric, and reporting choices."),
        ("paired_t_assumptions_reviewed", True, "assumptions_unverified",
         "Review independent paired units and the distribution of the differences."),
    )
    return [
        _finding(code, f"Expected a declaration of {expected!r} for {field}.",
                 f"#/design/{field}", next_step)
        for field, expected, code, next_step in checks
        if design.get(field) is not expected
    ]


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
    claim: dict, index: int, evidence: Evidence, alpha: float, tolerance: float, blocked: bool,
) -> dict:
    location = f"#/claims/{index}"
    claim_id = nonempty_text(claim.get("id"), f"{location}/id")
    statement = nonempty_text(claim.get("statement"), f"{location}/statement")
    metric = nonempty_text(claim.get("metric"), f"{location}/metric")
    method = nonempty_text(claim.get("method"), f"{location}/method")
    baseline = nonempty_text(claim.get("baseline"), f"{location}/baseline")
    if method == baseline or "unit" in (method, baseline):
        raise ValueError(f"{claim_id}: method and baseline must be distinct CSV columns other than unit.")
    kind = claim.get("kind")
    if kind not in ("performance", "mechanism"):
        raise ValueError(f"{claim_id}: kind must be performance or mechanism.")
    direction = claim.get("direction")
    if direction not in ("higher", "lower"):
        raise ValueError(f"{claim_id}: direction must be higher or lower.")
    margin = number(claim.get("margin"), f"{location}/margin")
    if margin < 0:
        raise ValueError(f"{claim_id}: margin must be nonnegative.")
    planned = unique_strings(claim.get("planned_units"), f"{location}/planned_units")
    if len(planned) < 3:
        raise ValueError(f"{claim_id}: at least three planned paired units are required.")

    sources = {"manifest": location}
    findings = []
    complete = {}
    mechanism_factor = None

    try:
        name, digest = evidence_ref(claim.get("results"), f"{location}/results")
        data, sources["results"] = evidence.read(name, digest)
        pairs, absent_values = read_pairs(data, method, baseline, direction)
        missing = sorted(planned - pairs.keys())
        extra = sorted(pairs.keys() - planned)
        complete = {unit: value for unit, value in pairs.items() if value[0] is not None}
        if missing or extra or absent_values:
            findings.append(_finding(
                "run_inventory_mismatch",
                "Observed units or complete pairs differ from the plan.",
                f"{sources['results']['path']} and {location}/planned_units",
                "Reconcile every planned unit against raw logs and recover the missing pairs.",
            ))
        sources["results"].update({
            "complete_pairs": [
                {"unit": unit, "csv_line": line} for unit, (_, line) in sorted(complete.items())
            ],
            "missing_units": missing,
            "unplanned_units": extra,
            "incomplete_units": sorted(absent_values),
        })
    except EVIDENCE_ERRORS as error:
        findings.append(_finding(
            "pair_evidence_invalid", str(error), f"{location}/results",
            "Export one row per planned independent unit with both original metric values.",
        ))

    try:
        _check_budget(claim, f"{location}/budgets", tolerance)
    except (ValueError, OverflowError) as error:
        findings.append(_finding(
            "baseline_fairness_unverified", str(error), f"{location}/budgets",
            "Run a matched baseline with the same test split, training recipe, and budget.",
        ))

    if kind == "mechanism":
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

    statistics = None
    if not blocked and not findings:
        try:
            statistics = paired_t([value for value, _ in complete.values()], margin, alpha)
        except (ValueError, OverflowError) as error:
            findings.append(_finding(
                "inference_unavailable", str(error), f"{location}/results",
                "Review the paired outcomes and specify a suitable analysis before collecting fresh evidence.",
            ))

    return {
        "id": claim_id,
        "statement": statement,
        "kind": kind,
        "mechanism_factor": mechanism_factor,
        "comparison": {"method": method, "baseline": baseline, "metric": metric, "direction": direction},
        "minimum_effect": margin,
        "planned_units": sorted(planned),
        "observed_complete_pairs": len(complete),
        "sources": sources,
        "findings": findings,
        "statistics": statistics,
    }


def audit(manifest: str | Path) -> dict:
    """Audit a version-1 JSON bundle. Paths resolve relative to the manifest."""
    path = Path(manifest).resolve()
    evidence = Evidence(path.parent)
    content, manifest_source = evidence.read(path.name)
    bundle = read_json(content, path.name)
    if type(bundle.get("schema_version")) is not int or bundle["schema_version"] != 1:
        raise ValueError("schema_version must be 1.")
    alpha = number(bundle.get("alpha"), "alpha")
    tolerance = number(bundle.get("budget_relative_tolerance"), "budget_relative_tolerance")
    if not (0 < alpha < 1 and 0 <= tolerance <= 1):
        raise ValueError("Require 0 < alpha < 1 and 0 <= budget_relative_tolerance <= 1.")
    specification = bundle.get("claims")
    if not isinstance(specification, list) or not specification:
        raise ValueError("claims must be a nonempty array.")

    artifacts, bundle_findings = _check_artifacts(bundle, evidence)
    bundle_findings.extend(_check_design(bundle))
    claims = [
        _audit_claim(object_only(item, f"claims[{index}]"), index, evidence, alpha, tolerance,
                     blocked=bool(bundle_findings))
        for index, item in enumerate(specification)
    ]
    if len({claim["id"] for claim in claims}) != len(claims):
        raise ValueError("Claim IDs must be unique.")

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
            if status == "insufficient":
                claim["findings"].append(_finding(
                    "threshold_not_met", "The adjusted test did not clear the practical-effect threshold.",
                    claim["sources"]["manifest"],
                    "Plan a new fixed-sample evaluation using a justified effect size and variance estimate.",
                ))
        claim["status"] = status
        summary[status] += 1
    recommendations = list(dict.fromkeys(
        finding["next_step"]
        for finding in bundle_findings + [finding for claim in claims for finding in claim["findings"]]
    ))
    return {
        "schema_version": 1,
        "manifest": manifest_source,
        "analysis": {
            "test": "one-sided paired t-test against the minimum effect",
            "multiplicity": "Holm family-wise error control",
            "alpha": alpha,
            "family_size": len(claims),
            "budget_relative_tolerance": tolerance,
        },
        "artifact_inventory": artifacts,
        "file_inventory": list(evidence.files.values()),
        "bundle_findings": bundle_findings,
        "summary": summary,
        "claims": claims,
        "recommended_next_steps": recommendations,
    }
