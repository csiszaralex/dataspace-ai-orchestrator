"""Small statistics helpers: cluster bootstrap and confusion-matrix rates."""

import random
from collections.abc import Mapping, Sequence
from statistics import fmean

_CONFIDENCE = 0.95


def bootstrap_ci(
    values_by_cluster: Mapping[str, Sequence[float]], *, n: int = 2000, seed: int = 20261126
) -> tuple[float, float, float]:
    """(mean, low, high): the pooled mean of all values and its 95% percentile interval
    from `n` resamples of whole clusters (with replacement), so the repetitions of one
    cluster (for example one scenario) stay together."""
    if n < 1:
        raise ValueError(f"bootstrap_ci needs n >= 1 resamples, got {n}")
    clusters = [list(values_by_cluster[name]) for name in sorted(values_by_cluster)]
    clusters = [values for values in clusters if values]
    if not clusters:
        raise ValueError("bootstrap_ci needs at least one value")
    mean = fmean(value for values in clusters for value in values)
    rng = random.Random(seed)
    means = sorted(
        fmean(value for values in rng.choices(clusters, k=len(clusters)) for value in values)
        for _ in range(n)
    )
    tail = (1 - _CONFIDENCE) / 2
    return mean, _quantile(means, tail), _quantile(means, 1 - tail)


def _quantile(ordered: Sequence[float], q: float) -> float:
    position = q * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def confusion(
    expected: Sequence[str], actual: Sequence[str], labels: Sequence[str]
) -> list[list[int]]:
    """matrix[i][j] counts the items expected `labels[i]` and actually `labels[j]`."""
    if len(expected) != len(actual):
        raise ValueError("expected and actual differ in length")
    index = {label: i for i, label in enumerate(labels)}
    matrix = [[0] * len(labels) for _ in labels]
    for exp, act in zip(expected, actual, strict=True):
        if exp not in index or act not in index:
            raise ValueError(f"label outside {list(labels)}: {exp!r} / {act!r}")
        matrix[index[exp]][index[act]] += 1
    return matrix


def precision_recall_specificity(
    matrix: Sequence[Sequence[int]], labels: Sequence[str], positive: str
) -> tuple[float | None, float | None, float | None]:
    """Rates of `positive` against all other labels; None where the denominator is 0."""
    p = list(labels).index(positive)
    tp = matrix[p][p]
    fp = sum(row[p] for row in matrix) - tp
    fn = sum(matrix[p]) - tp
    tn = sum(sum(row) for row in matrix) - tp - fp - fn
    return _ratio(tp, tp + fp), _ratio(tp, tp + fn), _ratio(tn, tn + fp)


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None
