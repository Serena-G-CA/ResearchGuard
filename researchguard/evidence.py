"""Read and identify evidence without executing any submitted artifacts."""

import csv
import hashlib
import io
import json
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from math import isfinite
from pathlib import Path
from typing import NamedTuple


ARTIFACT_ROLES = ("protocol", "splits", "code", "environment", "data_manifest")
BUDGET_FIELDS = ("parameters", "training_steps", "tuning_trials")


def object_only(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object.")
    return value


def nonempty_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or value.strip() != value:
        raise ValueError(f"{label} must be a nonempty string without surrounding whitespace.")
    return value


def number(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{label} must be a finite number.")
    return float(value)


def unique_strings(value, label: str) -> set[str]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array of unique strings.")
    values = {nonempty_text(item, label) for item in value}
    if len(values) != len(value):
        raise ValueError(f"{label} must contain unique strings.")
    return values


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON property {key!r}.")
        result[key] = value
    return result


def _invalid_constant(value: str):
    raise ValueError(f"Invalid JSON number {value}.")


def read_json(data: bytes, label: str) -> dict:
    try:
        value = json.loads(data, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except ValueError as error:
        raise ValueError(f"{label}: {error}") from error
    return object_only(value, label)


class Evidence:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.files: dict[str, dict] = {}
        self._snapshots: dict[Path, bytes] = {}

    def read(self, name: str, expected_hash: str | None = None) -> tuple[bytes, dict]:
        name = nonempty_text(name, "evidence path")
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or "\\" in name:
            raise ValueError("Evidence paths must stay inside the bundle directory.")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise ValueError(f"Evidence file is missing or outside the bundle: {name}")
        if path not in self._snapshots:
            self._snapshots[path] = path.read_bytes()
        data = self._snapshots[path]
        digest = hashlib.sha256(data).hexdigest()
        source = {"path": path.relative_to(self.root).as_posix(), "sha256": digest}
        self.files[source["path"]] = source
        if expected_hash is not None and digest != expected_hash:
            raise ValueError(f"SHA-256 mismatch: {name}")
        return data, source


def evidence_ref(value, label: str) -> tuple[str, str | None]:
    descriptor = object_only(value, label)
    path = nonempty_text(descriptor.get("path"), f"{label}.path")
    expected_hash = descriptor.get("sha256")
    if "sha256" in descriptor and (
        not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
    ):
        raise ValueError(f"{label}.sha256 must be 64 lowercase hex digits.")
    return path, expected_hash


class Pair(NamedTuple):
    difference: float | None
    csv_line: int
    exceeds_margin: bool | None = None


def _decimal_score(text: str, approximate: float) -> Fraction:
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise ValueError(f"Expected a decimal score, found {text!r}.") from error
    if approximate == 0 and not value.is_zero():
        raise ValueError("Score magnitude is outside the supported numeric range.")
    return Fraction(value) if approximate != 0 else Fraction(0)


def read_pairs(
    data: bytes, method: str, baseline: str, direction: str, win_margin: float | None = None,
) -> tuple[dict[str, Pair], list[str]]:
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if len(fields) != len(set(fields)) or not {"unit", method, baseline}.issubset(fields):
        raise ValueError(f"CSV requires distinct unit, {method!r} and {baseline!r} columns.")
    sign = 1 if direction == "higher" else -1
    margin = Fraction(str(win_margin)) if win_margin is not None else None
    pairs = {}
    missing = []
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"CSV record at line {reader.line_num} has the wrong number of fields.")
        unit = nonempty_text(row["unit"], f"CSV line {reader.line_num} unit")
        if unit in pairs:
            raise ValueError(f"Duplicate unit {unit!r} at CSV line {reader.line_num}.")
        values = [row[method], row[baseline]]
        if any(not value.strip() for value in values):
            missing.append(unit)
            pairs[unit] = Pair(None, reader.line_num)
            continue
        method_value, baseline_value = map(float, values)
        difference = sign * (method_value - baseline_value)
        if not all(map(isfinite, (method_value, baseline_value, difference))):
            raise ValueError(f"Non-finite value at CSV line {reader.line_num}.")
        win = None
        if margin is not None:
            # Evaluate the decimal scores exactly so values on the margin remain non-wins.
            exact_method = _decimal_score(values[0], method_value)
            exact_baseline = _decimal_score(values[1], baseline_value)
            win = sign * (exact_method - exact_baseline) > margin
        pairs[unit] = Pair(difference, reader.line_num, win)
    return pairs, missing
