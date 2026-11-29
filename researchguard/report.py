"""Render an audit as GitHub-flavored Markdown."""

import html
import re


def _text(value: str) -> str:
    value = " ".join(value.splitlines())
    return re.sub(r"([\\`*_{}\[\]()#|~])", r"\\\1", html.escape(value, quote=False))


def render_markdown(report: dict) -> str:
    analysis = report["analysis"]
    summary = report["summary"]
    lines = [
        "# ResearchGuard Audit",
        "",
        f"**{len(report['claims'])} claims** · {summary['supported']} supported · "
        f"{summary['insufficient']} insufficient · {summary['blocked']} blocked",
        "",
        f"One-sided paired *t*-tests against each minimum effect. Holm adjustment across "
        f"{analysis['family_size']} claims at α = {analysis['alpha']:g}.",
        "",
        "| Claim | Status | Complete pairs | Mean improvement | Pointwise CI | Raw p | Holm p |",
        "| --- | --- | ---: | ---: | --- | ---: | ---: |",
    ]
    for claim in report["claims"]:
        stat = claim["statistics"]
        columns = ["—"] * 4
        if stat:
            lo, hi = stat["pointwise_ci"]
            columns = [
                f"{stat['mean_improvement']:.6g}",
                f"{stat['pointwise_ci_level']:.2%} [{lo:.6g}, {hi:.6g}]",
                f"{stat['raw_p']:.6g}",
                f"{stat['holm_p']:.6g}",
            ]
        lines.append(
            f"| {_text(claim['id'])} | {claim['status']} | {claim['observed_complete_pairs']} | "
            + " | ".join(columns) + " |"
        )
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
        "The gate assumes a fixed analysis plan, independent paired differences, and valid paired "
        "*t* p-values. Confidence intervals are pointwise. The JSON report records CSV line "
        "references for complete pairs and the details of the run inventory.",
        "",
    ])
    return "\n".join(lines)


def _finding_line(finding: dict) -> str:
    return f"- **{_text(finding['code'])}**. {_text(finding['message'])} ({_text(finding['source'])})"
