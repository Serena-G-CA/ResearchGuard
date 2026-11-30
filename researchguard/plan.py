"""Validate and freeze the parts of a protocol that define its tests."""

import json
from pathlib import Path

from .evidence import Evidence, nonempty_text, number, object_only, read_json, unique_strings
from .statistics import SEQUENTIAL_METHOD


TESTS = {
    "paired_t": "mean improvement",
    "paired_win": "probability of exceeding the minimum effect",
    "sequential_win": "probability of exceeding the minimum effect under sequential monitoring",
}


def read_manifest(manifest: str | Path) -> tuple[dict, Evidence, dict]:
    path = Path(manifest).resolve()
    evidence = Evidence(path.parent)
    content, source = evidence.read(path.name)
    return read_json(content, path.name), evidence, source


def _test_definition(claim: dict, index: int) -> dict:
    location = f"#/claims/{index}"
    hypothesis = {
        field: nonempty_text(claim.get(field), f"{location}/{field}")
        for field in ("id", "statement", "kind", "metric", "method", "baseline", "direction")
    }
    claim_id = hypothesis["id"]
    if hypothesis["method"] == hypothesis["baseline"] or "unit" in (hypothesis["method"], hypothesis["baseline"]):
        raise ValueError(f"{claim_id}: method and baseline must be distinct CSV columns other than unit.")
    if hypothesis["kind"] not in ("performance", "mechanism"):
        raise ValueError(f"{claim_id}: kind must be performance or mechanism.")
    if hypothesis["direction"] not in ("higher", "lower"):
        raise ValueError(f"{claim_id}: direction must be higher or lower.")
    hypothesis["margin"] = number(claim.get("margin"), f"{location}/margin")
    if hypothesis["margin"] < 0:
        raise ValueError(f"{claim_id}: margin must be nonnegative.")
    test = nonempty_text(claim.get("test", "paired_t"), f"{location}/test")
    if test not in TESTS:
        raise ValueError(f"{claim_id}: test must be one of {', '.join(TESTS)}.")
    hypothesis["test"] = test
    units = unique_strings(claim.get("planned_units"), f"{location}/planned_units")
    if len(units) < 3:
        raise ValueError(f"{claim_id}: at least three planned paired units are required.")
    hypothesis["planned_units"] = list(claim["planned_units"]) if test == "sequential_win" else sorted(units)
    if test in {"paired_win", "sequential_win"}:
        probability = number(claim.get("min_win_probability", 0.5), f"{location}/min_win_probability")
        if not 0.5 <= probability < 1:
            raise ValueError(f"{claim_id}: min_win_probability must be in [0.5, 1).")
        hypothesis["min_win_probability"] = probability
    elif "min_win_probability" in claim:
        raise ValueError(f"{claim_id}: min_win_probability applies only to win tests.")
    if test == "sequential_win":
        hypothesis["sequential_method"] = SEQUENTIAL_METHOD

    results = claim.get("results")
    hypothesis["results_path"] = results.get("path") if isinstance(results, dict) else None
    if hypothesis["kind"] == "mechanism":
        mechanism = claim.get("mechanism")
        hypothesis["mechanism"] = mechanism
    return hypothesis


def build_plan(bundle: dict) -> dict:
    """Normalize statistical choices. Preserve run order for sequential tests."""
    if type(bundle.get("schema_version")) is not int or bundle["schema_version"] != 1:
        raise ValueError("schema_version must be 1.")
    alpha = number(bundle.get("alpha"), "alpha")
    tolerance = number(bundle.get("budget_relative_tolerance"), "budget_relative_tolerance")
    if not (0 < alpha < 1 and 0 <= tolerance <= 1):
        raise ValueError("Require 0 < alpha < 1 and 0 <= budget_relative_tolerance <= 1.")
    specification = bundle.get("claims")
    if not isinstance(specification, list) or not specification:
        raise ValueError("claims must be a nonempty array.")
    claims = {}
    for index, item in enumerate(specification):
        hypothesis = _test_definition(object_only(item, f"claims[{index}]"), index)
        if hypothesis["id"] in claims:
            raise ValueError("Claim IDs must be unique.")
        claims[hypothesis["id"]] = hypothesis
    artifacts = object_only(bundle.get("artifacts", {}), "artifacts")
    return {
        "alpha": alpha,
        "budget_relative_tolerance": tolerance,
        "protocol": artifacts.get("protocol"),
        "splits": artifacts.get("splits"),
        "claims": claims,
    }


def freeze_plan(manifest: str | Path) -> dict:
    """Build a lock from a version-1 manifest without reading any outcome file."""
    bundle, _, _ = read_manifest(manifest)
    return {"lock_version": 1, "plan": build_plan(bundle)}


def plan_changes(actual: dict, expected: dict) -> list[str]:
    """Return JSON pointers to changed plan fields."""
    if type(expected.get("lock_version")) is not int or expected["lock_version"] != 1:
        raise ValueError("plan lock version must be 1.")
    locked = object_only(expected.get("plan"), "locked plan")
    object_only(locked.get("claims"), "locked claims")

    def differences(current, previous, pointer):
        if isinstance(current, dict) and isinstance(previous, dict):
            for key in sorted(current.keys() | previous.keys()):
                child = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
                if key not in current or key not in previous:
                    yield child
                else:
                    yield from differences(current[key], previous[key], child)
        elif json.dumps(current, sort_keys=True) != json.dumps(previous, sort_keys=True):
            yield pointer

    return list(differences(actual, locked, "#/plan"))
