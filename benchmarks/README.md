# ResearchGuard-Bench

The benchmark runs 12 labeled synthetic cases through the public audit API. It checks the verdict and the expected finding for each target claim. The matrix covers clean effects, insufficient evidence, selective seeds, duplicated pairs, split overlap, confounded ablations, threshold changes, altered locks, ties, and a comparison that clears the raw threshold and fails Holm adjustment.

```bash
python -m benchmarks.run
python -m benchmarks.run --null-trials 5000 --seed 2027
```

The optional simulation places all eight claims at the null boundary, with four paired mean tests and four exact win tests. It draws 24 independent paired units, with Gaussian differences correlated 0.65 across claims within a unit. It measures the fraction of simulated families with at least one false acceptance at alpha 0.05 and gives exact Monte Carlo confidence intervals. The simulation isolates this decision rule under a known generator and provides a calibration diagnostic for that design.

The labeled cases test deterministic engine behavior against constructed ground truth. Empirical coverage of real manuscripts or agent decisions requires a separate dataset and evaluation.
