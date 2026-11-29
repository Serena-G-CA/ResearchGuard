# ResearchGuard

**Evidence-gated statistical audits for machine learning experiments**

ResearchGuard checks whether the original experiment records support a specific research claim. Its Python engine recomputes paired tests and links the verdict to the analysis plan, raw CSV rows, run inventory, and artifact hashes. The accompanying Agent Skill guides a coding agent through preparing and interpreting that evidence.

## Try it

Python 3.10 or later is required.

```bash
git clone https://github.com/Serena-G-CA/ResearchGuard.git
cd ResearchGuard
python -m venv .venv
source .venv/bin/activate
python -m pip install .
researchguard audit examples/traffic/manifest.json
researchguard audit examples/traffic/manifest.json --format json --output audit.json
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. Use `--require-supported` to return exit code 2 if any claim is insufficient or blocked. Input and file errors return 1.

The example models a traffic forecasting study with synthetic data.

| Claim | Verdict | Evidence |
| --- | --- | --- |
| `graph-topology` | Supported | A matched ablation clears a prespecified improvement margin. |
| `large-gain` | Insufficient | The experiment falls short of the larger practical margin. |
| `selected-seeds` | Blocked | Reported runs omit a planned unit. |
| `unmatched-ablation` | Blocked | The compute budget and another configuration factor differ. |

See the [evidence bundle format](skills/researchguard/references/evidence-bundle.md) for inputs and assumptions. Generate the demonstration CSVs again with `python examples/traffic/generate_runs.py`.

## Use the Agent Skill

Install the Python engine in the environment your agent uses. Copy the entire [`skills/researchguard`](skills/researchguard) directory into a skill directory recognized by your client. The skill uses the [Agent Skills specification](https://agentskills.io/specification). Its script also runs directly from a terminal.

For a Codex project, run this from the project root after installing the engine:

```bash
mkdir -p .agents/skills
cp -R /path/to/ResearchGuard/skills/researchguard .agents/skills/
```

Claude Code uses `.claude/skills/` for project skills. Invoke the skill with a request such as:

> Use ResearchGuard to audit this paper's main performance claim. Trace the verdict to the run IDs and explain what the experiment can establish.

## Use the Python API

```python
from researchguard import audit

report = audit("examples/traffic/manifest.json")
for claim in report["claims"]:
    print(claim["id"], claim["status"])
```

## Scope

The engine tests fixed-sample mean improvements from independent paired differences using one-sided paired *t*-tests and Holm correction. Supported claims depend on the declared design and on valid p-values. The JSON report includes pointwise confidence intervals, source hashes, and evidence locations. It also flags differences between planned and observed units, unmatched budgets, sample-ID overlap, and additional changes in an ablation.

Artifact verification covers presence and hashes. The agent or researcher still checks manuscript interpretation, protocol timing, hidden leakage, and whether the recorded configurations reflect the runs. Next-experiment suggestions are tied to findings. Comparative evaluation of agent judgment and adaptive evidence collection are future research.

## Run the tests

```bash
python -m unittest discover -s tests -v
```

ResearchGuard is maintained by Yifan Guo and released under the [MIT License](LICENSE). See [`CITATION.cff`](CITATION.cff) for citation metadata.
