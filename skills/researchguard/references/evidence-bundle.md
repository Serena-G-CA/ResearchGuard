# Evidence bundle format

The audit uses UTF-8 JSON and CSV files. Resolve every referenced path inside the directory that contains the manifest. Reference files as `{"path": "relative/file.ext"}`. An optional `sha256` is the expected lowercase SHA-256 digest of the file bytes. The audit records the digest of each readable input. Use the synthetic bundle at `examples/traffic/manifest.json` in the project repository as a complete example.

## Manifest

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`. |
| `alpha` | Family-wise significance level in (0, 1). |
| `budget_relative_tolerance` | Number from 0 to 1. The difference in parameter count or training compute is divided by the larger budget. Steps and tuning trials must match exactly. |
| `design.fixed_before_test` | `true` when a fixed analysis plan was recorded before access to the test outcomes. |
| `design.test_used_for_selection` | `false` when final test outcomes played no role in configuring or selecting systems, outcomes, or results. |
| `design.paired_t_assumptions_reviewed` | `true` after review of the independent, identically distributed paired differences and suitability of the paired *t* model. |
| `artifacts` | References under `protocol`, `splits`, `code`, `environment`, and `data_manifest`. The splits file is a JSON object with `train`, `validation`, and `test` arrays of sample ID strings. Train and test must contain IDs. The other four files are recorded and hashed. |
| `claims` | The full prespecified hypothesis family. Include every hypothesis in that family, including tests with unavailable results. |

## Claim

| Field | Meaning |
| --- | --- |
| `id`, `statement`, `metric` | Unique ID, claim text, and metric name. |
| `kind` | `performance` or `mechanism`. |
| `method`, `baseline` | Distinct CSV column names for the method and its comparator. |
| `direction`, `margin` | `higher` or `lower` indicates the better metric direction. Set a nonnegative practical improvement in original metric units. |
| `planned_units` | At least three distinct strings identifying the planned independent paired units. |
| `results` | Reference to a CSV with a `unit` column and the two named metric columns. Put both arms on the same row with one row per planned unit. A blank metric value is an incomplete pair. |
| `budgets` | Contains a shared `compute_unit` and two objects, `method` and `baseline`. Each arm declares integer `parameters`, `training_steps`, and `tuning_trials`, positive `training_compute` in the shared unit, `split` set to `test`, and the same `recipe` ID for the matched training and evaluation protocol. |
| `mechanism` | Required for a mechanism claim. Contains `factor`, a top-level configuration key, and `method_config` and `baseline_config` JSON references. Use fully resolved configs with the named factor present in both. |
| `statement_source` | Optional file reference with an extra `locator` string, such as `Section 4.1, paragraph 2`. Check the statement against the cited location manually. |

## Interpretation

The observed improvement is method minus baseline for a higher-is-better metric and baseline minus method for a lower-is-better metric. The one-sided paired *t*-test tests a population mean improvement at most the specified margin. The reported two-sided confidence interval is pointwise in the original metric units. Holm adjusts all raw p-values within the declared family. A blocked test occupies its slot with p = 1 for adjustment.

- **Supported** means the adjusted test passed at the declared alpha and all implemented evidence checks cleared.
- **Insufficient** means the evidence was evaluable and the adjusted test failed to clear the margin.
- **Blocked** means the bundle or claim had a missing prerequisite, an inconsistency, or unsupported numeric inputs.

Under independent Gaussian paired differences, a valid fixed plan, and complete prespecification of the family, the paired p-values and Holm procedure provide finite-sample family-wise type I error control. Dependence between tests in the family is allowed. Dependence among the units within a test requires a different analysis. The procedure does not cover optional stopping, results-conditioned choices, or claims omitted from the supplied family.

When units are seed pairs on one fixed test set, interpret the inference over the declared training randomness conditional on that test set. Use independently sampled datasets, sites, or another suitable design for inference across settings. Exact sample-ID overlap checks leave more complex leakage paths for manual review. Review provenance, protocol timing, and training budget records before accepting their declarations. An isolated configuration comparison supports an effect within the tested configurations. Additional controls may be needed to identify a general mechanism.
