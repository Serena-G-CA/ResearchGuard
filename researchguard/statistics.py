"""Fixed-sample inference for independent paired differences."""

from math import isfinite, sqrt
from statistics import mean, stdev

from scipy.stats import beta, binom, t


def holm_adjust(p_values: list[float]) -> list[float]:
    """Return Holm-adjusted p-values in the original input order."""
    if any(not 0 <= p <= 1 for p in p_values):
        raise ValueError("p-values must be in [0, 1]")
    order = sorted(range(len(p_values)), key=p_values.__getitem__)
    adjusted = [1.0] * len(p_values)
    running_max = 0.0
    for rank, index in enumerate(order):
        running_max = max(running_max, (len(p_values) - rank) * p_values[index])
        adjusted[index] = min(1.0, running_max)
    return adjusted


def paired_t(
    differences: list[float], margin: float, alpha: float, family_size: int = 1,
) -> dict:
    """Test whether the population mean oriented difference exceeds margin."""
    n = len(differences)
    if n < 3 or any(not isfinite(value) for value in differences):
        raise ValueError("At least three finite paired differences are required.")
    estimate = mean(differences)
    standard_error = stdev(differences) / sqrt(n)
    if not isfinite(standard_error) or standard_error <= 0:
        raise ValueError("Paired differences must have positive, finite variation.")
    intervals = {}
    for name, divisor in (("pointwise_ci", 1), ("familywise_ci", family_size)):
        critical = float(t.isf(alpha / (2 * divisor), n - 1))
        interval = [estimate - critical * standard_error, estimate + critical * standard_error]
        if not all(isfinite(value) for value in interval):
            raise ValueError("The confidence interval is outside the supported numeric range.")
        intervals[name] = interval
    statistic = (estimate - margin) / standard_error
    return {
        "n": n,
        "mean_improvement": estimate,
        "standard_error": standard_error,
        "pointwise_ci_level": 1 - alpha,
        "familywise_ci_level": 1 - alpha,
        **intervals,
        "raw_p": float(t.sf(statistic, n - 1)),
    }


def paired_win(wins: int, n: int, probability: float, alpha: float, family_size: int = 1) -> dict:
    """Test whether P(oriented difference > margin) exceeds probability."""
    if n < 3 or not 0 <= wins <= n or not 0.5 <= probability < 1:
        raise ValueError("Require at least three paired units and a valid win threshold.")

    def interval(divisor: int) -> list[float]:
        tail = alpha / (2 * divisor)
        lower = float(beta.ppf(tail, wins, n - wins + 1)) if wins else 0.0
        upper = float(beta.isf(tail, wins + 1, n - wins)) if wins < n else 1.0
        return [lower, upper]

    return {
        "n": n,
        "wins": wins,
        "win_probability": wins / n,
        "min_win_probability": probability,
        "pointwise_ci_level": 1 - alpha,
        "pointwise_ci": interval(1),
        "familywise_ci_level": 1 - alpha,
        "familywise_ci": interval(family_size),
        "raw_p": float(binom.sf(wins - 1, n, probability)),
    }
