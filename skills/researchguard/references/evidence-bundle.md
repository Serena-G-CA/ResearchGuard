# Evidence bundle format

The audit uses UTF-8 JSON and CSV files. Resolve every referenced path inside the directory that contains the manifest. Reference files as `{"path": "relative/file.ext"}`. An optional `sha256` is the expected lowercase SHA-256 digest of the file bytes. The audit records the digest of each readable input. Use the synthetic bundle at `examples/traffic/manifest.json` in the project repository as a complete example.

## Manifest

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`. |
| `alpha` | Family-wise significance level in (0, 1). |
| `budget_relative_tolerance` | Number from 0 to 1. The difference in parameter count or training compute is divided by the larger budget. Steps and tuning trials must match exactly. |
| `design.fixed_before_test` | `true` when a fixed analysis plan was recorded before access to the test outcomes. |
| `design.test_used_for_selection` | `false` when test outcomes played no role in choosing systems, hypotheses, the run order, or which observed pairs to retain. Monitoring for the sole purpose of stopping under the frozen sequential design is allowed. |
| `design.sequential_win_assumptions_reviewed` | `true` after review of the conditional win bound, frozen design, and ordered run logging for `sequential_win`. |
| `design.paired_win_assumptions_reviewed` | `true` after review of independent and identically distributed paired units for claims using `paired_win`. |
| `design.paired_t_assumptions_reviewed` | `true` after review of the independent, identically distributed paired differences and suitability of the paired *t* model. |
| `artifacts` | References under `protocol`, `splits`, `code`, `environment`, and `data_manifest`. The splits file is a JSON object with `train`, `validation`, and `test` arrays of sample ID strings. Train and test must contain IDs. The other four files are recorded and hashed. |
| `plan_lock` | Optional file reference to a frozen plan. Every declared lock must match. Sequential claims automatically require a matching lock. Use `--require-lock` to require it for fixed-only bundles. |
| `claims` | The full prespecified hypothesis family. Include every hypothesis in that family, including tests with unavailable results. |

## Claim

| Field | Meaning |
| --- | --- |
| `id`, `statement`, `metric` | Unique ID, claim text, and metric name. |
| `kind` | `performance` or `mechanism`. |
| `method`, `baseline` | Distinct CSV column names for the method and its comparator. |
| `direction`, `margin` | `higher` or `lower` indicates the better metric direction. Set a nonnegative practical improvement in original metric units. |
| `test` | `paired_t` (default) for mean improvement or `paired_win` and `sequential_win` for the chance of clearing the practical margin. |
| `min_win_probability` | Optional for either win test. Null threshold from 0.5 inclusive to 1 exclusive. Default 0.5. |
| `planned_units` | At least three distinct strings identifying the planned paired units. For `sequential_win`, list the full planned order up to the maximum number of pairs. |
| `results` | Reference to a CSV with a `unit` column and the two named metric columns. Put both arms on the same row with one row per unit. For `sequential_win`, include exactly the observed prefix in the frozen order. A blank metric value is an incomplete pair. |
| `budgets` | Contains a shared `compute_unit` and two objects, `method` and `baseline`. Each arm declares integer `parameters`, `training_steps`, and `tuning_trials`, positive `training_compute` in the shared unit, `split` set to `test`, and the same `recipe` ID for the matched training and evaluation protocol. |
| `mechanism` | Required for a mechanism claim. Contains `factor`, a top-level configuration key, and `method_config` and `baseline_config` JSON references. Use fully resolved configs with the named factor present in both. |
| `statement_source` | Optional file reference with an extra `locator` string, such as `Section 4.1, paragraph 2`. Check the statement against the cited location manually. |

## Freeze a prospective analysis

1. Enter the full claim family, test choices, margins, planned units, and the intended result file paths. Declare mechanism factors and configuration references before freezing. Include the protocol and split file references and their expected hashes when available.
2. Run `researchguard freeze manifest.json --output analysis-lock.json` before opening test outcomes. Keep the generated file and digest in an external dated record such as a preregistration or a committed protocol. The command reads the manifest only.
3. Add `"plan_lock": {"path": "analysis-lock.json", "sha256": "<expected digest>"}` to the manifest. You can append final artifact metadata and outcome-file hashes. Audit with `researchguard audit manifest.json --require-lock --require-supported` for a CI gate.

The lock captures the statements, tests, thresholds, complete family, run IDs, intended CSV paths, ablation configuration references, protocol and split references, alpha, and allowed budget tolerance. The audit compares those values and reports exact JSON pointers for changes. Claim ordering and fixed-sample run ordering can change. Sequential run ordering is locked. The lock and SHA-256 establish agreement with the saved bytes. Establish when those bytes existed using the dated record.

## Interpretation

Improvement is method minus baseline for a higher-is-better metric and baseline minus method for a lower-is-better metric. `paired_t` tests a population mean improvement at most the specified margin. `paired_win` counts units that strictly exceed that margin, includes ties among the non-wins, and tests whether the win probability exceeds the prespecified null threshold. Choose the test based on the claim before outcome access.

For `paired_t`, intervals estimate mean improvement in metric units. For `paired_win`, exact Clopper–Pearson intervals estimate win probability. The report gives both pointwise and Bonferroni simultaneous two-sided intervals. Holm adjusts the p-values across the full declared family, including mixed tests. Each blocked claim occupies one slot with p = 1 for adjustment. The gate uses the one-sided Holm p-value. A two-sided simultaneous interval can be wider than the threshold implied by that decision.

- **Supported** means the adjusted test passed at the declared alpha and all implemented evidence checks cleared.
- **Insufficient** means the evidence was evaluable and the adjusted test has yet to support the claim.
- **Blocked** means the bundle or claim had a missing prerequisite, an inconsistency, or unsupported numeric inputs.

The paired *t* test is finite-sample exact under independent, identically distributed Gaussian paired differences. The exact win test uses independent paired units with a common win probability. Valid p-values and a fixed, fully prespecified family allow Holm to control family-wise type I error. Dependence between tests in the family is allowed. Fixed-sample tests require their prespecified final sample. The sequential test supports optional stopping under the assumptions below. Results-conditioned model selection and claims omitted from the supplied family fall outside these guarantees.

## Monitor a sequential claim

Set `test` to `sequential_win` and freeze the full run order and the stopping horizon before opening any outcomes. Append one completed pair at a time. Use a header-only CSV before the first observation. The audit flags skipped, reordered, extra, and incomplete records. It reports the pending suffix and records each look's e-value on the log scale and its anytime p-value. The observed win fraction describes the collected pairs. Sequential reports provide the evidence trajectory and the adjusted decision.

For true nulls, require the probability of a win conditional on all past information used to monitor the experiment to be at most the threshold `p0`. Independent pairs from a fixed population with win probability at most `p0` satisfy this condition. A win means an oriented difference strictly above the practical margin. Ties count as non-wins.

The engine averages five Bernoulli likelihood-ratio processes with alternatives `q = p0 + (1 - p0) * f`, where `f` is 0.10, 0.25, 0.50, 0.75, or 0.90. Each component has next-step factors `q / p0` on a win and `(1 - q) / (1 - p0)` otherwise. Under the conditional null, their expected factors are at most one. The average starts at one and is a nonnegative supermartingale. By Ville's inequality, the reciprocal of its running maximum is an anytime-valid p-value.

Holm uses the full frozen family, including any fixed-sample tests that have their planned final samples. For any allowed monitoring time, each sequential p-value is bounded below by its value through the full planned horizon. Those horizon values are valid p-values; monotonicity of Holm gives family-wise error control over the monitoring period. A temporarily unavailable claim occupies its slot with p = 1. Preserve original run logs and dated snapshots to establish when observations were available and check for overwritten data.

When units are seed pairs on one fixed test set, interpret the inference over the declared training randomness conditional on that test set. Use independently sampled datasets, sites, or another suitable design for inference across settings. Exact sample-ID overlap checks leave more complex leakage paths for manual review. Review provenance, protocol timing, and training budget records before accepting their declarations. An isolated configuration comparison supports an effect within the tested configurations. Additional controls may be needed to identify a general mechanism.


## Statistical references

- [Howard et al. (2020), Time-uniform Chernoff bounds via nonnegative supermartingales](https://doi.org/10.1214/18-PS321)

- [Holm (1979), A Simple Sequentially Rejective Multiple Test Procedure](https://www.jstor.org/stable/4615733)
- [NIST handbook, Bonferroni simultaneous intervals](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm)
- [SciPy documentation, exact binomial tests and confidence intervals](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binomtest.html)
