from fractions import Fraction
from itertools import combinations
from math import comb, inf, isnan, nan, sqrt

import numpy as np
import pandas as pd
import pytest
from scipy.stats import mannwhitneyu, rankdata

from anyts.constants import MESSAGES
from anyts.corpus import (
    bootstrap_median_diff,
    calc_cliff_delta,
    calc_cohen_d,
    check_comparison_params,
    compare_corpora,
    compare_features,
    corpus_features,
    holm_correction,
    sentence_rhythm,
    split_windows,
)
from anyts.corpus.compare import (
    COMPARISON_COLUMNS,
    _check_table,
    _compare_values,
    _mann_whitney,
    _resampled_medians,
)
from anyts.exceptions import ParameterError, SourceError, SourceTypeError
from anyts.utils import count_letters, is_number


def test_compare_values():
    a = np.array([1.0, 2.0, 3.0, 4.0])
    b = np.array([3.0, 4.0, 5.0, 6.0])
    values = _compare_values(a, b, n_bootstrap=100, rng=np.random.default_rng(0))
    assert len(values) == len(COMPARISON_COLUMNS)
    assert values[:5] == (2.5, 4.5, 2.5, 4.5, -2.0)
    assert values[8] == pytest.approx(calc_cliff_delta(a, b))
    assert values[9] == pytest.approx(mannwhitneyu(a, b)[0] / 16)
    assert values[11] == pytest.approx(10 / comb(8, 4))
    assert isnan(values[12])
    assert values[13:] == (4, 4, 4, 4)
    assert all(isnan(value) for value in _compare_values(np.array([1.0]), b)[:13])
    assert _compare_values(np.array([1.0]), b)[13:] == (1, 4, 1, 4)
    # Each side constant with values that differ keeps its test
    assert not isnan(_compare_values(np.array([0.0, 0.0]), np.array([1.0, 1.0]))[11])
    texts = np.array([0, 0, 1, 1])
    assert _compare_values(a, b, 100, np.random.default_rng(0), texts, texts)[13:] == (4, 4, 2, 2)


def test_compare_values_of_lists_with_undefined_values():
    rng = np.random.default_rng(0)
    expected = _compare_values(np.array([1.0, 2.0, 3.0]), np.array([4.0, 5.0, 6.0]), 50, rng)
    rng = np.random.default_rng(0)
    values = _compare_values([1.0, nan, 2, 3, inf], [4.0, 5, -inf, 6], 50, rng)
    assert values == pytest.approx(expected, nan_ok=True)
    # The texts of the dropped values go with them: the first text keeps no value
    texts = _compare_values([nan, nan, 2.0, 3.0], [4.0, 5.0], 10, None, ["x", "x", "y", "z"])
    assert texts[13:] == (2, 2, 2, 2)
    with pytest.raises(ParameterError, match=r"^The texts must match the values one to one"):
        _compare_values([1.0, nan], [2.0, 3.0], texts_a=["x"])


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ([1, 2, 0], [0] * 9),
        ([0] * 9, [1, 2, 0]),
        ([3, 3, 1, 2], [2, 2, 1, 0, 1, 5]),
        ([1, 1, 1], [1, 0, 1, 1, 0, 1, 1]),
        ([0.5, 0.5], [0.5, 1, 0.25, 0.5, 0.75, 7]),
        ([0, 0], [1, 1]),
        # Eight windows, of which six are expected with a value other than the most frequent one
        ([0, 0, 1, 1, 2, 2, 3, 3], [1, 1, 2, 2, 3, 3, 4, 5]),
    ],
)
def test_exact_p_value(a, b):
    # The share of all the divisions of the values with the sum of ranks as far from its mean
    ranks = rankdata([*a, *b])
    mean = len(a) * ranks.mean()
    distance = abs(ranks[: len(a)].sum() - mean)
    far = [
        abs(ranks[list(side)].sum() - mean) >= distance - 1e-9
        for side in combinations(range(len(ranks)), len(a))
    ]
    u, p_value = _mann_whitney(np.array(a, dtype=float), np.array(b, dtype=float))
    assert u == mannwhitneyu(a, b)[0]
    assert p_value == pytest.approx(np.mean(far), rel=1e-12)


def test_exact_p_value_of_rare_values():
    zeros = np.zeros(200)
    # Two of the three windows with a value against none of the sixty
    assert _mann_whitney(np.array([1.0, 2.0, 0.0]), zeros[:60])[1] == pytest.approx(
        3 / comb(63, 2)
    )
    # A side of more than eight windows, the values expected on it being few
    rare = np.r_[[1.0, 1.0, 1.0], zeros[:7]]
    assert _mann_whitney(rare, zeros)[1] == pytest.approx(comb(10, 3) / comb(210, 3))
    assert _mann_whitney(zeros, rare)[1] == pytest.approx(comb(10, 3) / comb(210, 3))
    assert mannwhitneyu(rare, zeros)[1] < 1e-12


def test_approximate_p_value():
    rng = np.random.default_rng(0)
    frequent = rng.poisson(3, 20).astype(float), rng.poisson(3, 40).astype(float)
    nine = rng.poisson(3, 9).astype(float), rng.poisson(3, 40).astype(float)
    small = rng.normal(size=5), rng.normal(size=30)
    large = rng.normal(size=20), rng.normal(size=30)
    for a, b in (frequent, nine, small, large):
        assert _mann_whitney(a, b) == tuple(mannwhitneyu(a, b))


def test_ties_of_rounding():
    # 0.1 + 0.2 is not 0.3: the order of the additions does not break a tie
    a, b = np.array([0.1 + 0.2, 0.5, 0.7]), np.array([0.3, 0.3, 0.4])
    assert a[0] > b[0]
    assert _mann_whitney(a, b) == _mann_whitney(np.array([0.3, 0.5, 0.7]), b)
    assert calc_cliff_delta(a, b) == calc_cliff_delta([0.3, 0.5, 0.7], b)
    assert _compare_values(a, b, 10)[8] == pytest.approx(calc_cliff_delta(a, b))
    assert isnan(_mann_whitney(np.array([0.1 + 0.2, 0.3]), np.array([0.3, 0.3]))[1])
    assert calc_cliff_delta([1 + 1e-9], [1.0]) == 1.0


def test_effect_sizes():
    a = [2.0, 4.0, 6.0, 8.0]
    b = [1.0, 3.0, 5.0, 7.0]
    assert calc_cohen_d(a, b) == pytest.approx(1 / sqrt(20 / 3))
    assert isnan(calc_cohen_d([1.0, 1.0], [1.0, 1.0]))
    assert isnan(calc_cohen_d([1.0], [2.0, 3.0]))
    assert calc_cliff_delta(a, b) == pytest.approx((10 - 6) / 16)
    assert calc_cliff_delta([1, 1], [1, 1]) == 0.0
    assert calc_cliff_delta([5, 6], [1, 2]) == 1.0
    assert isnan(calc_cliff_delta([], [1.0]))
    assert isnan(calc_cliff_delta([1.0, nan], [0.0]))
    assert isnan(calc_cliff_delta([1.0], [0.0, nan]))
    assert calc_cliff_delta([inf], [inf, 1.0]) == 0.5
    low, high = bootstrap_median_diff(a, b, n_bootstrap=500, seed=np.random.default_rng(0))
    assert low <= 1.0 <= high
    assert bootstrap_median_diff([3.0, 3.0, 3.0], [1.0, 1.0, 1.0], n_bootstrap=10) == (2.0, 2.0)
    assert all(isnan(value) for value in bootstrap_median_diff([], [1.0]))
    with pytest.raises(ParameterError):
        bootstrap_median_diff(a, b, n_bootstrap=0)
    with pytest.raises(ParameterError, match=r"must be an integer, not float$"):
        bootstrap_median_diff(a, b, n_bootstrap=10.0)
    with pytest.raises(ParameterError):
        bootstrap_median_diff(a, b, confidence=1.0)


def test_cluster_bootstrap():
    # Windows alike within a text: resampling whole texts widens the interval
    rng = np.random.default_rng(1)
    texts = np.repeat(np.arange(4), 20)
    a = np.repeat([10.0, 12.0, 14.0, 16.0], 20) + rng.normal(scale=0.1, size=80)
    b = np.repeat([9.0, 11.0, 13.0, 15.0], 20) + rng.normal(scale=0.1, size=80)
    windows = bootstrap_median_diff(a, b, n_bootstrap=500, seed=np.random.default_rng(0))
    clusters = bootstrap_median_diff(
        a, b, n_bootstrap=500, seed=np.random.default_rng(0), texts_a=texts, texts_b=texts
    )
    assert clusters[1] - clusters[0] > 1.5 * (windows[1] - windows[0])
    assert clusters[0] <= 1.0 <= clusters[1]
    assert all(
        isnan(value) for value in bootstrap_median_diff(a, b, texts_a=np.zeros(80), texts_b=texts)
    )
    # The medians of the draws equal np.median of the drawn texts put together
    values = rng.normal(size=40)
    groups = rng.integers(0, 6, size=40)
    medians = _resampled_medians(values, groups, 200, np.random.default_rng(0))
    labels = np.unique(groups)
    draws = np.random.default_rng(0).multinomial(
        len(labels), np.full(len(labels), 1 / len(labels)), 200
    )
    expected = [
        np.median(
            np.concatenate(
                [
                    np.repeat(values[groups == label], n)
                    for label, n in zip(labels, row, strict=True)
                ]
            )
        )
        for row in draws
    ]
    assert medians == pytest.approx(expected)


def test_holm_correction():
    adjusted = holm_correction([0.01, 0.04, 0.03, float("nan")])
    assert adjusted[:3] == pytest.approx([0.03, 0.06, 0.06])
    assert isnan(adjusted[3])
    assert list(holm_correction([0.5, 0.9])) == [1.0, 1.0]
    assert list(holm_correction([])) == []
    assert all(isnan(value) for value in holm_correction([float("nan")]))


@pytest.mark.parametrize(
    "p_values",
    ["0.5", 0.5, [[0.1, 0.2]], ["a"], ["0.1"], [True], [0.1, [0.2, 0.3]], [1j], {0.1, 0.2}, None],
)
def test_holm_correction_input(p_values):
    with pytest.raises(SourceTypeError):
        holm_correction(p_values)


def test_missing_values_are_nan():
    adjusted = holm_correction([0.01, None, 0.03])
    assert adjusted[[0, 2]].tolist() == pytest.approx([0.02, 0.03])
    assert isnan(adjusted[1])
    assert isnan(holm_correction([pd.NA])[0])
    assert isnan(calc_cohen_d([1.0, None, 3.0, 4.0], [2.0, 3.0, 5.0]))
    row = _compare_values([1.0, None, 3.0, 4.0], [2.0, 3.0, 5.0], n_bootstrap=10)
    assert row[-4:] == (3, 3, 3, 3)


def test_values_of_other_number_types():
    assert holm_correction([Fraction(1, 100), Fraction(3, 100)]).tolist() == pytest.approx(
        [0.02, 0.03]
    )
    assert calc_cliff_delta([2**64, 3], [1, 2]) == 1.0
    assert _compare_values([2**64, 3, 4], [1, 2, 3], n_bootstrap=10)[-4:] == (3, 3, 3, 3)


def test_holm_correction_containers():
    expected = holm_correction([0.01, 0.04]).tolist()
    assert holm_correction(pd.Series([0.01, 0.04], dtype=object)).tolist() == expected
    assert holm_correction(np.array([0.01, 0.04], dtype=object)).tolist() == expected
    assert holm_correction({"a": 0.01, "b": 0.04}.values()).tolist() == expected
    assert holm_correction(pd.Series([0.01, 0.04])).tolist() == expected
    assert holm_correction((0.01, 0.04)).tolist() == expected


@pytest.mark.parametrize(
    "values", ["123", {1.0, 2.0, 3.0}, ["a", "b"], [1.0, [2.0, 3.0]], [[1.0, 2.0]], [1.0, 2j]]
)
def test_values_checked(values):
    for call in (
        lambda: calc_cohen_d(values, [1.0, 2.0]),
        lambda: calc_cliff_delta([1.0, 2.0], values),
        lambda: bootstrap_median_diff(values, [1.0, 2.0]),
        lambda: _compare_values([1.0, 2.0], values),
    ):
        with pytest.raises(SourceTypeError):
            call()


def test_texts_checked_after_the_values():
    with pytest.raises(SourceTypeError):
        bootstrap_median_diff(0.5, [1.0, 2.0], texts_a=[1])


def test_compare_features_tables():
    empty = compare_features(pd.DataFrame(), pd.DataFrame(), n_bootstrap=5)
    assert empty.shape == (0, 17)
    with pytest.raises(SourceTypeError, match=r"^The features must be a DataFrame, not dict$"):
        compare_features({"x": [1.0]}, LONG)
    for values in (["a", "b", "c"], ["1.5", "2", "3"], pd.to_datetime(["2020", "2021", "2022"])):
        with pytest.raises(SourceTypeError, match=r"^The feature name must be numeric$"):
            compare_features(SHORT.assign(name=values), LONG)
    repeated = pd.concat([SHORT["length"], SHORT["length"]], axis=1)
    with pytest.raises(SourceTypeError, match=r"^The names of the features must be distinct$"):
        compare_features(repeated, LONG)
    mixed = SHORT.assign(
        flag=[True, False, True],
        count=pd.array([1, None, 3], dtype="Int64"),
        loose=pd.Series([1.0, None, 2], dtype=object),
    )
    result = compare_features(mixed, mixed, n_bootstrap=5)
    assert (result.loc["count", "n_A"], result.loc["loose", "n_A"]) == (2, 2)


def test_seed_and_confidence_checked():
    with pytest.raises(ParameterError, match=r"^The seed must be an integer, not str$"):
        bootstrap_median_diff([1.0, 2.0], [1.0, 3.0], seed="0")
    with pytest.raises(ParameterError, match=r"seed"):
        bootstrap_median_diff([1.0, 2.0], [1.0, 3.0], seed=-1)
    assert bootstrap_median_diff([1.0, 2.0], [3.0, 5.0], n_bootstrap=50) == bootstrap_median_diff(
        [1.0, 2.0], [3.0, 5.0], n_bootstrap=50, seed=0
    )
    with pytest.raises(ParameterError, match=r"^The confidence must be a finite number"):
        bootstrap_median_diff([1.0, 2.0], [1.0, 3.0], confidence=None)


def test_holm_correction_range():
    with pytest.raises(SourceError, match=r"^The p-values must lie within \[0, 1\]$"):
        holm_correction([0.5, 1.5])
    with pytest.raises(SourceError):
        holm_correction([-0.1])
    assert list(holm_correction([0.0, 1.0])) == [0.0, 1.0]


SHORT = pd.DataFrame({"length": [14.0, 15.0, 13.0], "constant": [1.0, 1.0, 1.0]})
LONG = pd.DataFrame({"length": [33.0, 35.0, 31.0], "constant": [1.0, 1.0, 1.0]})


def test_compare_features():
    result = compare_features(SHORT, LONG, labels=("short", "long"), n_bootstrap=200)
    columns = [
        column.replace("_a", "_short").replace("_b", "_long") for column in COMPARISON_COLUMNS
    ]
    assert list(result.columns) == columns
    assert list(result.index) == ["length", "constant"]
    row = result.loc["length"]
    assert (row["mean_short"], row["mean_long"]) == (14.0, 33.0)
    assert (row["median_short"], row["median_long"], row["median_diff"]) == (14.0, 33.0, -19.0)
    assert row["cliff_delta"] == -1.0
    assert row["auc"] == 0.0
    assert row["ci_low"] <= row["median_diff"] <= row["ci_high"]
    counts = (row["n_short"], row["n_long"], row["n_texts_short"], row["n_texts_long"])
    assert counts == (3, 3, 3, 3)
    assert result["n_short"].dtype.kind == "i"
    constant = result.loc["constant"]
    assert isnan(constant["cohen_d"])
    assert constant["cliff_delta"] == 0.0
    # One value everywhere gives no test, and Holm's correction counts the other feature alone
    assert isnan(constant["p_value"]) and isnan(constant["p_holm"])
    assert row["p_holm"] == row["p_value"]


def test_compare_features_seed_and_errors():
    first = compare_features(SHORT, LONG, n_bootstrap=50, seed=1)
    assert first.equals(compare_features(SHORT, LONG, n_bootstrap=50, seed=1))
    with pytest.raises(ParameterError, match=r"^The n_bootstrap must be greater than 0$"):
        compare_features(SHORT, LONG, n_bootstrap=0)
    with pytest.raises(ParameterError, match=r"must be an integer, not float$"):
        compare_features(SHORT, LONG, n_bootstrap=50.0)
    with pytest.raises(ParameterError, match=r"^The seed cannot be negative$"):
        compare_features(SHORT, LONG, seed=-1)
    with pytest.raises(ParameterError, match=r"^The names of the corpora"):
        compare_features(SHORT, LONG, labels=("A", "A"))
    generated = compare_features(SHORT, LONG, n_bootstrap=50, seed=np.random.default_rng(1))
    assert generated.equals(first)
    named = compare_features(SHORT, LONG, labels=np.array(["x", "y"]), n_bootstrap=5)
    assert list(named.columns[:4]) == ["mean_x", "mean_y", "median_x", "median_y"]


def test_compare_features_intervals_of_a_feature_alone():
    rng = np.random.default_rng(3)
    index = pd.MultiIndex.from_arrays(
        [np.repeat(range(6), 5), np.tile(range(5), 6)], names=["text", "window"]
    )
    a = pd.DataFrame({"x": rng.normal(size=30), "y": rng.normal(size=30)}, index=index)
    b = pd.DataFrame({"x": rng.normal(1, size=30), "y": rng.normal(size=30)}, index=index)
    both = compare_features(a, b, n_bootstrap=200)
    alone = compare_features(a[["y"]], b[["y"]], n_bootstrap=200)
    reordered = compare_features(a[["y", "x"]], b[["y", "x"]], n_bootstrap=200)
    for other in (alone, reordered):
        assert other.loc["y", ["ci_low", "ci_high"]].equals(both.loc["y", ["ci_low", "ci_high"]])
    # A generator gives the same intervals for the same state
    assert compare_features(a, b, n_bootstrap=200, seed=np.random.default_rng(5)).equals(
        compare_features(a, b, n_bootstrap=200, seed=np.random.default_rng(5))
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"labels": ("A",)},
        {"labels": ("A", "B", "C")},
        {"labels": ("A", "A")},
        {"labels": ("A", 1)},
        {"labels": "AB"},
        {"labels": None},
        {"labels": ("diff", "B")},
        {"labels": ("A", "texts_A")},
        {"labels": iter(("A", "B"))},
        {"labels": {"A": 1, "B": 2}},
        {"labels": {"A", "B"}},
        {"labels": {"A": 1, "B": 2}.keys()},
        {"n_bootstrap": 0},
        {"n_bootstrap": 1.0},
        {"seed": 1.5},
        {"seed": -1},
        {"seed": True},
        {"seed": "1"},
    ],
)
def test_check_comparison_params(kwargs):
    with pytest.raises(ParameterError):
        check_comparison_params(**kwargs)


def test_check_comparison_params_valid():
    assert check_comparison_params(labels=["short", "long"], n_bootstrap=1, seed=None) is None
    assert check_comparison_params(seed=np.int64(3)) is None


def test_compare_features_undefined_values():
    extra = SHORT.assign(extra=1.0, sparse=[1.0, float("nan"), float("inf")])
    result = compare_features(extra, LONG.assign(sparse=[2.0, 3.0, 4.0]), n_bootstrap=10)
    # A column missing from one of the tables gives no statistics and goes last
    assert isnan(result.loc["extra", "cliff_delta"])
    assert (result.loc["extra", "n_A"], result.loc["extra", "n_B"]) == (3, 0)
    # Undefined and infinite values are dropped, and one value is too few
    assert (result.loc["sparse", "n_A"], result.loc["sparse", "n_B"]) == (1, 3)
    assert isnan(result.loc["sparse", "cliff_delta"])
    assert list(result.index[:2]) == ["length", "constant"]


def test_compare_features_significant_first():
    # A rare feature with a large chance delta goes after a smaller one significant after
    # Holm's correction: its p of 0.029 is no longer below 0.05 with three features
    steady, same = np.arange(40.0), np.arange(40.0)
    rare_a = np.r_[[1.0, 2.0, 3.0, 4.0], np.full(36, np.nan)]
    rare_b = np.r_[[5.0, 6.0, 7.0, 8.0], np.full(36, np.nan)]
    table_a = pd.DataFrame({"same": same, "rare": rare_a, "steady": steady})
    table_b = pd.DataFrame({"same": same, "rare": rare_b, "steady": steady + 15})
    result = compare_features(table_a, table_b, n_bootstrap=10)
    assert abs(result.loc["rare", "cliff_delta"]) > abs(result.loc["steady", "cliff_delta"])
    assert result.loc["rare", "p_value"] < 0.05 <= result.loc["rare", "p_holm"]
    assert list(result.index) == ["steady", "rare", "same"]


def test_compare_features_texts():
    index = pd.MultiIndex.from_product([range(3), range(4)], names=["text", "window"])
    rng = np.random.default_rng(2)
    table_a = pd.DataFrame({"length": rng.normal(10, 1, 12)}, index=index)
    table_b = pd.DataFrame({"length": rng.normal(12, 1, 12)}, index=index)
    result = compare_features(table_a, table_b, n_bootstrap=50)
    assert result.loc["length", "n_texts_A"] == 3
    assert result.loc["length", "n_A"] == 12
    flat = compare_features(table_a.reset_index(drop=True), table_b, n_bootstrap=50)
    assert flat.loc["length", "n_texts_A"] == flat.loc["length", "n_A"] == 12


@pytest.mark.parametrize("texts", [np.array([0, 0, 1, 1, 2, 3]), np.array([0, 1])])
def test_texts_match_the_values(texts):
    values = np.array([1.0, 2.0, 3.0, 4.0])
    message = rf"^The texts must match the values one to one: {len(texts)} texts, 4 values$"
    with pytest.raises(ParameterError, match=message):
        bootstrap_median_diff(values, values, texts_a=texts)
    with pytest.raises(ParameterError, match=message):
        _compare_values(values, values, texts_b=texts)
    with pytest.raises(ParameterError, match=message):
        _compare_values(values[:1], values, texts_b=texts)


def test_compare_values_checks_first():
    with pytest.raises(ParameterError, match="n_bootstrap"):
        _compare_values([1.0], [2.0], n_bootstrap=0)
    for texts in ((text for text in "abc"), "abc"):
        with pytest.raises(SourceTypeError, match="A list of texts is expected"):
            _compare_values([1.0, 2.0, 3.0], [4.0, 5.0, 6.0], 10, None, texts)
    with pytest.raises(SourceTypeError, match=r"^The texts must be labels of one type$"):
        _compare_values([1.0, 2.0, 3.0], [4.0, 5.0, 6.0], 10, None, ["a", None, "b"])
    for texts in ([0, "a", 0], [0, "0", 1], [{}, {}, {}]):
        with pytest.raises(SourceTypeError, match=r"^The texts must be labels of one type$"):
            _compare_values([1.0, 2.0, 3.0], [4.0, 5.0, 6.0], 10, None, texts)


def test_feature_columns():
    table = pd.DataFrame({"x": [1.0, 2.0]})
    with pytest.raises(SourceTypeError, match="must be numeric"):
        _check_table(table.assign(x=[1 + 1j, 2 + 0j]), MESSAGES)
    _check_table(table.assign(x=pd.Series([1.0, pd.NA], dtype=object)), MESSAGES)


WINDOW_TEXT = (
    "The cat sat on the sill. It watched the birds, and the birds flew away. "
    "The cat slept. Tomorrow it will sit on the sill again and watch."
)


def test_split_windows_of_exact_size():
    windows = [
        "The cat sat on the",
        "sill. It watched the birds,",
        "and the birds flew away.",
        "The cat slept. Tomorrow it",
        "will sit on the sill",
    ]
    assert split_windows(WINDOW_TEXT, window=5) == windows
    assert split_windows(WINDOW_TEXT, window=5, min_words=3) == [*windows, "again and watch."]
    assert split_windows(WINDOW_TEXT, window=None) == [WINDOW_TEXT]
    assert split_windows(f" \n{WINDOW_TEXT}\n ", window=None) == [WINDOW_TEXT]
    assert split_windows(WINDOW_TEXT, window=100) == []
    assert split_windows(WINDOW_TEXT, window=100, min_words=1) == [WINDOW_TEXT]
    assert split_windows(WINDOW_TEXT, window=None, min_words=100) == []
    assert len(split_windows(WINDOW_TEXT, window=8)) == 3


@pytest.mark.parametrize(
    ("n_words", "window", "min_words", "lengths"),
    [
        (1500, 1000, None, [1000]),
        (1500, 1000, 500, [1000, 500]),
        (2500, 1000, None, [1000, 1000]),
        (3999, 1000, None, [1000, 1000, 1000]),
        (999, 1000, None, []),
    ],
)
def test_split_windows_counts(n_words, window, min_words, lengths):
    windows = split_windows(" ".join(["a"] * n_words), window=window, min_words=min_words)
    assert [len(chunk.split()) for chunk in windows] == lengths


def test_split_windows_without_words():
    assert split_windows("", window=5) == []
    assert split_windows("... !!!", window=5) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('one two three "four" five six', ['one two three "four"', "five six"]),
        ("one two three (four) five six", ["one two three (four)", "five six"]),
        ('one two three four "five" six', ["one two three four", '"five" six']),
        ('one two three "four!" five six', ['one two three "four!"', "five six"]),
        ("one two three four.—Five six", ["one two three four.", "—Five six"]),
        ("one two three four.— Five six", ["one two three four.—", "Five six"]),
        ('one two three four."— Five six', ['one two three four."—', "Five six"]),
        ('one two three four.—"Five six', ["one two three four.", '—"Five six']),
        ('one two three four."—Five six', ["one two three four.", '"—Five six']),
    ],
)
def test_split_windows_marks_at_a_boundary(source, expected):
    assert split_windows(source, window=4, min_words=1) == expected


def test_split_windows_marks_of_a_language():
    low, high, dash = "„", "“", "—"
    source = f"one two three {low}four{high} five six"
    assert split_windows(source, window=4, min_words=1) == [
        f"one two three {low}four",
        f"{high} five six",
    ]
    symmetric = {'"', high, dash}
    assert split_windows(source, window=4, min_words=1, symmetric_marks=symmetric) == [
        f"one two three {low}four{high}",
        "five six",
    ]
    source = f"one two three four{dash} five six"
    assert split_windows(source, window=4, min_words=1) == [
        f"one two three four{dash}",
        "five six",
    ]
    inverted = "¿"
    source = f"one two three four {inverted}five six?"
    assert split_windows(source, window=4, min_words=1) == [
        f"one two three four {inverted}",
        "five six?",
    ]
    assert split_windows(source, window=4, min_words=1, opening_marks={inverted}) == [
        "one two three four",
        f"{inverted}five six?",
    ]


def test_split_windows_with_a_tokenizer():
    def spaces(text):
        start = 0
        for word in text.split(" "):
            yield start, start + len(word), word
            start += len(word) + 1

    assert split_windows("a-b c-d e-f", window=2, min_words=1) == ["a-b", "c-d", "e-f"]
    assert split_windows("a-b c-d e-f", window=2, min_words=1, tokenize=spaces) == [
        "a-b c-d",
        "e-f",
    ]


@pytest.mark.parametrize(
    ("kwargs", "error", "message"),
    [
        ({"window": 0}, ParameterError, "^The window size must be greater than 0$"),
        ({"min_words": 0}, ParameterError, "^The smallest number of words in a window must be"),
        ({"window": 5, "min_words": 6}, ParameterError, "cannot be greater than the window$"),
        ({"window": 2.5}, ParameterError, "^The window must be an integer, not float$"),
        ({"tokenize": 5}, SourceTypeError, "^The tokenize must be callable, not int$"),
    ],
)
def test_split_windows_errors(kwargs, error, message):
    with pytest.raises(error, match=message):
        split_windows(WINDOW_TEXT, **kwargs)


def test_split_windows_of_a_non_string():
    with pytest.raises(SourceTypeError, match=r"^A text string is expected, not list$"):
        split_windows(["text"], window=5)


def test_sentence_rhythm():
    lengths = [4, 8, 2, 7]
    rhythm = sentence_rhythm(lengths)
    centered = np.array(lengths) - 5.25
    assert rhythm["sents_mean"] == 5.25
    assert rhythm["sents_std"] == pytest.approx(np.std(lengths, ddof=1))
    assert rhythm["sents_cv"] == pytest.approx(rhythm["sents_std"] / 5.25)
    assert rhythm["sents_autocorr"] == pytest.approx(
        (centered[:-1] * centered[1:]).sum() / (centered**2).sum()
    )
    assert sentence_rhythm([5, 5, 5])["sents_std"] == 0
    assert isnan(sentence_rhythm([5, 5, 5])["sents_autocorr"])
    assert isnan(sentence_rhythm([3])["sents_std"])
    assert isnan(sentence_rhythm([3, 4])["sents_autocorr"])
    assert isnan(sentence_rhythm([0, 0])["sents_cv"])
    assert all(isnan(value) for value in sentence_rhythm([]).values())
    assert sentence_rhythm(np.array([4, 8, 2, 7])) == rhythm


def test_sentence_rhythm_of_the_values_of_a_dict():
    assert sentence_rhythm({"a": 4, "b": 8, "c": 2}.values()) == sentence_rhythm([4, 8, 2])


@pytest.mark.parametrize("lengths", [[4, 2.5], ["4"], "48"])
def test_sentence_rhythm_errors(lengths):
    with pytest.raises(SourceTypeError):
        sentence_rhythm(lengths)


def test_split_windows_english_marks():
    left, right, dash = "“", "”", "—"
    assert split_windows("one two three four 'five six' seven", window=4, min_words=1) == [
        "one two three four",
        "'five six' seven",
    ]
    source = f"one two three {left}four!{right}{dash} five six"
    assert split_windows(source, window=4, min_words=1) == [
        f"one two three {left}four!{right}{dash}",
        "five six",
    ]
    assert split_windows('one two three {four}" five six', window=4, min_words=1) == [
        'one two three {four}"',
        "five six",
    ]


@pytest.mark.parametrize(
    ("marks", "error", "message"),
    [
        (None, SourceTypeError, "^The opening_marks must be a list of strings, not NoneType$"),
        ([1], SourceTypeError, "^The opening_marks must be a list of strings, not int$"),
        ({"--"}, ParameterError, "must be one character, not '--'"),
    ],
)
def test_split_windows_marks_errors(marks, error, message):
    with pytest.raises(error, match=message):
        split_windows(WINDOW_TEXT, window=5, opening_marks=marks)


def test_split_windows_marks_as_a_string():
    assert split_windows(WINDOW_TEXT, window=5, opening_marks="(") == split_windows(
        WINDOW_TEXT, window=5
    )


def test_sentence_rhythm_of_bools_and_negative_lengths():
    with pytest.raises(SourceTypeError):
        sentence_rhythm([True, False, True])
    with pytest.raises(SourceError, match="cannot be negative"):
        sentence_rhythm([-3, 5, -2])


@pytest.mark.parametrize(
    "tokenize", [str.split, lambda text: [(3, 1, "a")], lambda text: [(0, 99, "a")]]
)
def test_split_windows_checks_the_words_of_its_tokenizer(tokenize):
    with pytest.raises(SourceTypeError, match=r"^The tokenize must "):
        split_windows("one two three", window=2, tokenize=tokenize)


CORPUS = ["One two three four five", "", "Six 7, eight", "9 10 11"]


def lengths(text):
    return {"letters": count_letters(text), "undefined": None}


def test_corpus_features():
    table = corpus_features(CORPUS, lengths, window=3)
    assert table.index.names == ["text", "window"]
    assert list(table.index) == [(0, 0), (2, 0), (3, 0)]
    assert table["letters"].tolist() == [11, 8, 0]
    assert table["undefined"].isna().all() and set(map(str, table.dtypes)) == {"float64"}
    table = corpus_features(CORPUS, lengths, window=3, min_words=2)
    assert list(table.index) == [(0, 0), (0, 1), (2, 0), (3, 0)]
    assert corpus_features(CORPUS, lengths, window=None)["letters"].tolist() == [19, 8, 0]


def test_corpus_features_skip_a_window():
    """The windows after a skipped one keep their numbers"""

    def only_numbers(window):
        return all(is_number(word) for word in window.split())

    texts = ["1 2 three four", "5 6"]
    table = corpus_features(texts, lengths, window=2, skip=only_numbers)
    assert list(table.index) == [(0, 1)]


def test_corpus_features_of_a_splitter():
    calls = []

    def lines(text, *, window, min_words):
        calls.append((window, min_words))
        return text.splitlines()

    table = corpus_features(["a b\nc", "d"], lengths, window=7, min_words=2, split=lines)
    assert list(table.index) == [(0, 0), (0, 1), (1, 0)]
    assert calls == [(7, 2)] * 2


@pytest.mark.parametrize(
    ("texts", "params", "message"),
    [
        ([], {}, "has no words$"),
        (["", "..."], {}, "has no words$"),
        (["..."], {"window": None}, "has no words$"),
        (CORPUS, {"window": 6}, "has no window of 6 words or more: decrease window$"),
        (
            CORPUS,
            {"window": 9, "min_words": 6},
            "has no window of 6 words or more: decrease min_words$",
        ),
        (
            CORPUS,
            {"window": None, "min_words": 6},
            "has no window of 6 words or more: decrease min_words$",
        ),
        (["1 2"], {"window": None, "skip": str.isascii}, "has no words$"),
        (["1 2 3 4", "5 6"], {"window": 2, "skip": str.isascii}, "has no words$"),
        (
            ["1 2", "я"],
            {"window": 2, "skip": str.isascii},
            "has no window of 2 words or more: decrease window$",
        ),
    ],
)
def test_corpus_features_without_windows(texts, params, message):
    with pytest.raises(SourceError, match=message):
        corpus_features(texts, lengths, **params)
    with pytest.raises(SourceError, match=f"^Corpus B: The data source {message}"):
        compare_corpora(["я " * 1000], texts, lengths, **params)


@pytest.mark.parametrize(
    ("found", "value"), [([1], "list"), ({"a": "1"}, "'a': '1'"), ({"a": [1]}, r"'a': \[1\]")]
)
def test_features_that_are_no_numbers(found, value):
    message = f"^The features must give a mapping of numbers by name, not {value}$"
    with pytest.raises(SourceTypeError, match=message):
        corpus_features(CORPUS, lambda text: found, window=2)


@pytest.mark.parametrize(
    ("args", "params", "error"),
    [
        (("One two", lengths), {}, SourceTypeError),
        (([["One", "two"]], lengths), {}, SourceTypeError),
        ((CORPUS, "letters"), {}, SourceTypeError),
        ((CORPUS, lengths), {"split": None}, SourceTypeError),
        ((CORPUS, lengths), {"skip": True}, SourceTypeError),
        ((CORPUS, lengths), {"window": 0}, ParameterError),
        ((CORPUS, lengths), {"window": 2, "min_words": 3}, ParameterError),
    ],
)
def test_corpus_features_errors(args, params, error):
    with pytest.raises(error):
        corpus_features(*args, **params)


def test_compare_corpora():
    short, long = ["One two", "Three four", "Five six"], ["One two three four", "Five six seven"]
    params = {"labels": ("short", "long"), "n_bootstrap": 50, "seed": 3}
    result = compare_corpora(short, long, lengths, window=None, **params)
    tables = (corpus_features(texts, lengths, window=None) for texts in (short, long))
    pd.testing.assert_frame_equal(result, compare_features(*tables, **params))
    assert result.loc["letters", "mean_short"] < result.loc["letters", "mean_long"]
    result = compare_corpora(short, long, lengths, window=2, min_words=1, **params)
    assert result.loc["letters", ["n_short", "n_long"]].tolist() == [3, 4]


def test_compare_corpora_passes_the_hooks():
    def halves(text, *, window, min_words):
        return text.split(",")

    texts = ["a b,c", "d,e"]
    result = compare_corpora(texts, texts, lengths, split=halves, skip="c".__eq__, n_bootstrap=5)
    assert result.loc["letters", ["n_A", "n_B"]].tolist() == [3, 3]
    with pytest.raises(SourceError, match=r"^Corpus A: Нет окна$"):
        compare_corpora(texts, texts, lengths, messages={"no_window": "Нет окна"})


def test_a_corpus_of_words():
    message = "^An item of {} must be a text, not list: give the texts as strings$"
    with pytest.raises(SourceTypeError, match=message.format("texts")):
        corpus_features([["One", "two"]], lengths)
    with pytest.raises(SourceTypeError, match=message.format("b")):
        compare_corpora(CORPUS, [["One", "two"]], lengths)


def test_compare_corpora_checks_before_the_features():
    def fails(text):
        raise AssertionError

    for args, params in (
        ((CORPUS, "text"), {}),
        ((CORPUS, CORPUS), {"labels": ("A", "A")}),
        ((CORPUS, CORPUS), {"n_bootstrap": 0}),
        ((CORPUS, CORPUS), {"window": 0}),
    ):
        with pytest.raises((SourceTypeError, ParameterError)):
            compare_corpora(*args, fails, **params)
