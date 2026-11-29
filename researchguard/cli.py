"""Command line entry point for ResearchGuard."""

import argparse
import csv
import json
import sys
from pathlib import Path

from .audit import audit
from .report import render_markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit statistical evidence for ML claims.")
    commands = parser.add_subparsers(required=True, dest="command")
    audit_parser = commands.add_parser("audit", help="audit a JSON evidence bundle")
    audit_parser.add_argument("manifest", type=Path)
    audit_parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    audit_parser.add_argument("--output", type=Path, help="write the report to a new file")
    audit_parser.add_argument(
        "--require-supported",
        action="store_true",
        help="return exit code 2 unless all claims are supported",
    )
    args = parser.parse_args(argv)
    try:
        report = audit(args.manifest)
        output = (
            json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            if args.format == "json"
            else render_markdown(report)
        )
        if args.output:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output)
        else:
            sys.stdout.write(output)
    except (OSError, ValueError, OverflowError, csv.Error) as error:
        print(f"researchguard: {error}", file=sys.stderr)
        return 1
    if args.require_supported and report["summary"]["supported"] != len(report["claims"]):
        return 2
    return 0
