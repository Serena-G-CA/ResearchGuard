# ResearchGuard

[![Tests](https://github.com/Serena-G-CA/ResearchGuard/actions/workflows/tests.yml/badge.svg)](https://github.com/Serena-G-CA/ResearchGuard/actions/workflows/tests.yml)

**Evidence gates for machine learning experiments**

ResearchGuard checks whether original experiment records support a specific claim. Its Python engine recomputes paired tests and links each verdict to the frozen analysis plan, CSV rows, run inventory, and artifact hashes. The Agent Skill guides a coding agent through preparing and interpreting the evidence.

## Quick start

Install on Python 3.10 or later.

```bash
git clone https://github.com/Serena-G-CA/ResearchGuard.git
cd ResearchGuard
python -m venv .venv
source .venv/bin/activate
python -m pip install .
researchguard audit examples/traffic/locked_manifest.json --require-lock
researchguard audit examples/traffic/locked_manifest.json --require-lock --format json --output audit.json
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. Add `--require-supported` in CI to exit 2 when a claim is insufficient or blocked. Invalid input and file errors exit 1.

The [locked traffic example](examples/traffic/locked_manifest.json) uses fictional outcomes on eight seed pairs.

| Claim | Estimate | 95% simultaneous interval | Holm p | Gate |
| --- | ---: | ---: | ---: | --- |
| Mean MAE improvement exceeds 0.05 | 0.144 MAE | [0.114, 0.173] MAE | 0.0000335 | Supported |
| Chance of an improvement above 0.05 exceeds 50% | 8/8 pairs | [55.0%, 100%] | 0.00781 | Supported |
| Mean MAE improvement exceeds 0.20 | 0.144 MAE | [0.114, 0.173] MAE | 0.9997 | Insufficient |

The [original example](examples/traffic/manifest.json) illustrates blocked claims from incomplete runs and a confounded ablation. Existing version-1 paired *t* bundles remain readable.

## Before opening your test outcomes

1. Define the claim family, outcomes, planned paired units, test methods, and practical effect thresholds in a manifest.
2. Run `researchguard freeze manifest.json --output analysis-lock.json` and preserve the lock and SHA-256 in a dated record. Put the lock file and its digest in your manifest under `plan_lock`.
3. Collect the planned observations, attach the supporting artifacts, and audit with `--require-lock`. The report identifies any changed fields by JSON pointer.

Use `paired_t` for claims about mean improvement. Use `paired_win` for claims about the chance of surpassing the practical threshold. The latter uses an exact binomial test on paired wins and counts ties at the threshold among non-wins. The engine applies Holm across either type and reports pointwise and simultaneous confidence intervals. See the [evidence bundle format](skills/researchguard/references/evidence-bundle.md) for inputs, assumptions, and provenance.

## Use the Agent Skill

Install the engine in the environment your agent uses. Copy the complete [`skills/researchguard`](skills/researchguard) directory into your client's skill directory. Codex project skills belong in `.agents/skills/`. Claude Code project skills belong in `.claude/skills/`.

```bash
mkdir -p .agents/skills
cp -R /path/to/ResearchGuard/skills/researchguard .agents/skills/
```

> Use ResearchGuard to audit the main claim. Check the frozen plan and cite the raw runs for every decision.

The same engine is available in Python.

```python
from researchguard import audit, freeze_plan

plan = freeze_plan("examples/traffic/locked_manifest.json")
report = audit("examples/traffic/locked_manifest.json", require_lock=True)
for claim in report["claims"]:
    print(claim["id"], claim["status"])
```

## ResearchGuard-Bench

Run the [labeled synthetic benchmark](benchmarks/README.md) and optional null simulation.

```bash
python -m unittest discover -s tests -v
python -m benchmarks.run --null-trials 5000 --seed 2027
```

All 12 labeled scenarios pass. With eight correlated hypotheses at the null boundary and 5,000 simulated families, the rate of families with at least one false acceptance is 17.84% with unadjusted p-values and 2.96% with Holm adjustment. The Holm estimate has a 95% Monte Carlo interval of 2.51% to 3.47% for this generator.

## Scope

The engine checks fixed-sample claims using independent paired units, declared assumptions, and the full hypothesis family. A lock verifies agreement with the archived plan. Its timestamp comes from the dated external record. Artifact verification covers presence, hashes, declared budget comparisons, exact split-ID overlap, and config-level controls. The researcher verifies provenance, hidden leakage, and the scope of manuscript claims.

[MIT License](LICENSE) · [Citation](CITATION.cff)
