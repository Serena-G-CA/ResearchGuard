"""Render an audit as GitHub-flavored Markdown."""

import html
import re


def _text(value: str) -> str:
    value = " ".join(value.splitlines())
    return re.sub(r"([\\`*_{}\[\]()#|~])", r"\\\1", html.escape(value, quote=False))


def _stat_cells(claim: dict) -> list[str]:
    stat = claim["statistics"]
    if not stat:
        return ["—"] * 5
    if claim["test"] == "paired_t":
        estimate = f"{stat['mean_improvement']:.6g}"
        precision = ".6g"
    else:
        observed = stat["win_probability"]
        estimate = f"{observed:.2%}" if observed is not None else "—"
        precision = ".2%"
    intervals = []
    for field in ("pointwise_ci", "familywise_ci"):
        bounds = stat.get(field)
        intervals.append("[" + ", ".join(format(bound, precision) for bound in bounds) + "]" if bounds else "—")
    return [estimate, *intervals, f"{stat['raw_p']:.6g}", f"{stat['holm_p']:.6g}"]


def render_markdown(report: dict) -> str:
    analysis = report["analysis"]
    summary = report["summary"]
    count = len(report["claims"])
    label = "claim" if count == 1 else "claims"
    lines = [
        "# ResearchGuard Audit",
        "",
        f"**{count} {label}** · {summary['supported']} supported · "
        f"{summary['insufficient']} insufficient · {summary['blocked']} blocked",
        "",
        f"Holm adjustment across {analysis['family_size']} claims at α = {analysis['alpha']:g}. "
        f"Fixed-sample intervals have {1 - analysis['alpha']:.2%} nominal coverage, as labeled.",
        f"Analysis lock **{report['plan_lock']['status']}**.",
        "",
        "| Claim | Status | Pairs | Estimate | Pointwise CI | Simultaneous CI | Raw p | Holm p |",
        "| --- | --- | ---: | ---: | --- | --- | ---: | ---: |",
    ]
    for claim in report["claims"]:
        lines.append(
            f"| {_text(claim['id'])} | {claim['status']} | {claim['observed_complete_pairs']} | "
            + " | ".join(_stat_cells(claim)) + " |"
        )
    changed = report["plan_lock"].get("changed_fields", [])
    if changed:
        lines.extend(["", "## Changes from the frozen plan", ""])
        lines.extend(f"- {_text(pointer)}" for pointer in changed)
    if report["bundle_findings"]:
        lines.extend(["", "## Bundle findings", ""])
        lines.extend(_finding_line(finding) for finding in report["bundle_findings"])
    lines.extend(["", "## Claim evidence"])
    for claim in report["claims"]:
        comparison = claim["comparison"]
        lines.extend([
            "",
            f"### {_text(claim['id'])}",
            "",
            _text(claim["statement"]),
            "",
            f"- {_text(comparison['method'])} vs. {_text(comparison['baseline'])} on "
            f"{_text(comparison['metric'])} ({comparison['direction']} is better). "
            f"Minimum improvement {claim['minimum_effect']:g}.",
        ])
        if claim["test"] == "sequential_win":
            lines.append(
                f"- Sequential Bernoulli mixture test of whether the win probability exceeds "
                f"{claim['minimum_win_probability']:.2%}. The raw p-value accounts for repeated monitoring."
            )
            if claim["statistics"]:
                stat = claim["statistics"]
                lines.append(f"- {stat['wins']} of {stat['n']} pairs exceeded the margin. "
                             f"Peak log e-value {stat['log_peak_e_value']:.4g} at look {stat['best_look']}.")
        elif claim["test"] == "paired_win":
            lines.append(
                f"- Exact binomial test of whether the chance of exceeding that improvement is "
                f"above {claim['minimum_win_probability']:.2%}. Ties at the margin count as non-wins."
            )
            if claim["statistics"]:
                lines.append(f"- {claim['statistics']['wins']} of {claim['statistics']['n']} pairs exceeded the margin.")
        else:
            lines.append("- One-sided paired *t*-test of mean improvement against the margin.")
        if claim["mechanism_factor"]:
            lines.append(f"- Ablation factor {_text(claim['mechanism_factor'])}. Interpret within these configurations.")
        if claim["kind"] == "performance":
            lines.append("- Scope is the named performance comparison on the declared split.")
        for role, source in claim["sources"].items():
            if isinstance(source, str):
                lines.append(f"- {role} {_text(source)}")
                continue
            line = f"- {role.replace('_', ' ')} {_text(source['path'])}"
            if "locator" in source:
                line += f" ({_text(source['locator'])})"
            lines.append(line)
            if source.get("pending_units"):
                lines.append(f"  - {len(source['pending_units'])} planned pairs remain.")
            for field in ("missing_units", "unplanned_units", "incomplete_units"):
                if source.get(field):
                    units = ", ".join(_text(unit) for unit in source[field])
                    lines.append(f"  - {field.replace('_', ' ').capitalize()} — {units}")
        lines.extend(_finding_line(finding) for finding in claim["findings"])
    if report["recommended_next_steps"]:
        lines.extend(["", "## Recommended next steps", ""])
        lines.extend(f"{index}. {_text(value)}" for index, value in enumerate(report["recommended_next_steps"], 1))
    lines.extend(["", "## Files and SHA-256", ""])
    for source in report["file_inventory"]:
        lines.append(f"- {_text(source['path'])} · `{source['sha256']}`")
    lines.extend([
        "",
        "The gate assumes a prespecified plan and valid test assumptions within each claim. "
        "Simultaneous intervals use Bonferroni coverage. The JSON report records CSV line "
        "references for complete pairs and the details of the run inventory.",
        "",
    ])
    return "\n".join(lines)


def _finding_line(finding: dict) -> str:
    return f"- **{_text(finding['code'])}**. {_text(finding['message'])} ({_text(finding['source'])})"
