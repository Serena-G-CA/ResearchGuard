"""Run the installed ResearchGuard engine from an Agent Skills client."""

import sys


try:
    from researchguard.cli import main
except ModuleNotFoundError as error:
    if error.name not in {"researchguard", "scipy"}:
        raise
    print("Install ResearchGuard and its dependencies from the project repository first.", file=sys.stderr)
    raise SystemExit(1) from error


if __name__ == "__main__":
    raise SystemExit(main())
