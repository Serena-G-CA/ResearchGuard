# Synthetic sequential monitoring protocol

The graph model and baseline are frozen before opening the synthetic test results. The planned maximum is 24 seed pairs, collected in the order listed in the manifest. At each complete pair, record whether its MAE reduction strictly exceeds 0.05. The chance of a win is tested against 0.50 with the Bernoulli mixture e-process at family alpha 0.05. The test set, models, metric, and threshold are fixed. The only outcome-dependent choice is when to stop collection.

The example CSV contains 14 fabricated pairs, with 12 wins followed by two non-wins. The last 10 planned pairs have yet to be observed. This illustrates how an earlier evidence peak is reflected in a later audit.
