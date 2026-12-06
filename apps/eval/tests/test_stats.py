import pytest

from evalkit.stats import bootstrap_ci, confusion, precision_recall_specificity


def test_constant_sample_has_a_degenerate_interval() -> None:
    mean, low, high = bootstrap_ci({"s1": [0.5, 0.5], "s2": [0.5], "s3": [0.5, 0.5, 0.5]})
    assert low == high == mean == 0.5


def test_bootstrap_interval_contains_the_mean_and_is_deterministic() -> None:
    sample = {"s1": [1.0, 1.0], "s2": [0.0, 1.0], "s3": [0.0, 0.0], "s4": [1.0, 0.0]}
    mean, low, high = bootstrap_ci(sample)
    assert mean == pytest.approx(0.5)
    assert low <= mean <= high
    assert low < high
    assert bootstrap_ci(sample) == (mean, low, high)


def test_bootstrap_of_no_values_raises() -> None:
    with pytest.raises(ValueError):
        bootstrap_ci({"s1": []})


@pytest.mark.parametrize("n", [0, -1])
def test_bootstrap_rejects_n_below_one(n: int) -> None:
    with pytest.raises(ValueError):
        bootstrap_ci({"s1": [1.0]}, n=n)


def test_confusion_counts_expected_rows_against_actual_columns() -> None:
    expected = ["ok", "ok", "bad", "bad", "bad"]
    actual = ["ok", "bad", "bad", "bad", "ok"]
    assert confusion(expected, actual, ["ok", "bad"]) == [[1, 1], [1, 2]]


def test_confusion_rejects_an_unknown_label() -> None:
    with pytest.raises(ValueError):
        confusion(["ok"], ["maybe"], ["ok", "bad"])


def test_precision_recall_specificity_of_a_known_matrix() -> None:
    # Rows are expected, columns are actual; the positive label is "bad".
    matrix = [[1, 1], [1, 2]]
    precision, recall, specificity = precision_recall_specificity(matrix, ["ok", "bad"], "bad")
    assert precision == pytest.approx(2 / 3)
    assert recall == pytest.approx(2 / 3)
    assert specificity == pytest.approx(1 / 2)


def test_empty_denominator_gives_none() -> None:
    # Nothing was predicted "bad" and nothing is expected "bad".
    matrix = [[3, 0], [0, 0]]
    precision, recall, specificity = precision_recall_specificity(matrix, ["ok", "bad"], "bad")
    assert precision is None
    assert recall is None
    assert specificity == pytest.approx(1.0)
