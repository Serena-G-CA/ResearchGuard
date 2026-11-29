"""Generate fictional paired traffic forecasting results for the demo."""

import csv
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BASELINES = [2.48, 2.46, 2.55, 2.51, 2.44, 2.53, 2.52, 2.49]
IMPROVEMENTS = [0.16, 0.17, 0.10, 0.14, 0.18, 0.15, 0.12, 0.13]


def generate() -> None:
    rows = [
        (f"seed-{index:02d}", f"{baseline - delta:.3f}", f"{baseline:.3f}")
        for index, (baseline, delta) in enumerate(zip(BASELINES, IMPROVEMENTS), 1)
    ]
    confounded = [(unit, graph, f"{float(baseline) + 0.02:.3f}") for unit, graph, baseline in rows]
    selections = {"paired_mae.csv": rows, "selected_mae.csv": rows[:2] + rows[3:]}
    selections["confounded_mae.csv"] = confounded
    for name, selection in selections.items():
        with (ROOT / name).open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file, lineterminator="\n")
            baseline = "small_no_graph" if name == "confounded_mae.csv" else "no_graph"
            writer.writerow(["unit", "graph", baseline])
            writer.writerows(selection)


if __name__ == "__main__":
    generate()
