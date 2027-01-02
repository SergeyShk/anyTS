import zlib
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set
from itertools import pairwise
from math import comb, isnan, nan, sqrt
from numbers import Integral, Number, Real
from typing import Any, Protocol, cast

import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu

from ..constants import CLOSING_MARKS, OPENING_MARKS, SYMMETRIC_MARKS
from ..exceptions import ParameterError, SourceError, SourceTypeError
from ..extractors import _check_spans, _iter_words, _spans_error
from ..utils import (
    _messages,
    _sliceable,
    check_callable,
    check_integer,
    check_number,
    check_sequence,
    check_words,
)
from .kwic import Tokenizer

Values = Sequence[float] | np.ndarray[Any, Any]
Features = Callable[[str], Mapping[str, float | None]]


class _Splitter(Protocol):
    """A function that splits a text into windows, as split_windows"""

    def __call__(
        self, text: str, /, *, window: int | None, min_words: int | None
    ) -> Sequence[str]: ...


COMPARISON_COLUMNS = (
    "mean_a",
    "mean_b",
    "median_a",
    "median_b",
    "median_diff",
    "ci_low",
    "ci_high",
    "cohen_d",
    "cliff_delta",
    "auc",
    "u",
    "p_value",
    "p_holm",
    "n_a",
    "n_b",
    "n_texts_a",
    "n_texts_b",
)
# Orlov's Z, and MA-MTLD and MTLD-W with few completed factors, are unstable on a window
WINDOW_UNSTABLE_DIVERSITY = frozenset({"diversity_orlov_z", "diversity_mamtld", "diversity_mtldw"})
# The same ranks as another feature, or constant on a window
REDUNDANT_FEATURES = frozenset(
    {
        "readability_reading_time",
        "diversity_gini_simpson_index",
        "diversity_inverse_simpson_index",
        "diversity_simpson_index",
        "diversity_cttr",
        "diversity_dttr",
        "diversity_perplexity",
        "diversity_michea_m",
        "morph_pos_PUNCT",
        "morph_pos_SYM",
    }
)
# With ties the normal approximation of the U test fails on a side of few windows and on a feature
# with few values other than the most frequent one
_EXACT_WINDOWS = 8
_EXACT_EXPECTED = 5


def compare_features(
    table_a: pd.DataFrame,
    table_b: pd.DataFrame,
    *,
    labels: tuple[str, str] = ("A", "B"),
    n_bootstrap: int = 1000,
    seed: int | np.random.Generator | None = 0,
    messages: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """
    Comparing two corpora by the tables of the features of their windows

    Description:
        For every column: the means and medians, the difference of the medians
        with its bootstrap interval, Cohen's d, Cliff's delta, the AUC (the
        share of the pairs of windows with A greater, ties as half; Cliff's
        delta = 2·AUC − 1), the two-sided Mann-Whitney U test and Holm's
        correction over the features with a p-value. Values equal to about 12
        significant digits are ties. The p-value is exact when the smaller side
        has at most 8 windows, or with ties when fewer than 5 of its windows
        are expected to have a value other than the most frequent one; the
        normal approximation with the correction for ties otherwise. Undefined
        and infinite values are dropped; with fewer than two values on a side
        the statistics are nan, and with all the values of both corpora equal
        the p-values.
        Rows go by descending absolute Cliff's delta, the features that differ
        after Holm's correction (p_holm below 0.05) first and the features
        without statistics last. The test and the effect sizes take the windows as
        independent, so with few texts the p-values are too small. The
        bootstrap resamples whole texts by the index level text, or single rows
        without it, with a generator of every feature from the seed and the name
        of the feature: its interval does not depend on the other columns. A
        column missing from one of the tables gives nan

    References:
        https://doi.org/10.1037/0033-2909.114.3.494
        https://en.wikipedia.org/wiki/Mann–Whitney_U_test
        https://doi.org/10.18637/jss.v028.i08

    Arguments:
        table_a (DataFrame): Features of the windows of the first corpus (rows - the windows)
        table_b (DataFrame): Features of the windows of the second corpus
        labels (tuple[str, str]): Names of the corpora for the columns (mean_<a>, ...)
        n_bootstrap (int): Number of bootstrap samples
        seed (int|Generator): Seed of the random number generator or the
            generator itself; None - a random one
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        DataFrame: Features × statistics of the comparison (COMPARISON_COLUMNS
            with the names of the corpora in the columns)

    Raises:
        SourceTypeError: If a table is not a DataFrame, repeats the name of a
            column or has a column that is not numeric
        ParameterError: If the parameters fail check_comparison_params
    """
    messages = _messages(messages)
    check_comparison_params(labels=labels, n_bootstrap=n_bootstrap, seed=seed, messages=messages)
    for table in (table_a, table_b):
        _check_table(table, messages)
    base = seed if isinstance(seed, Integral) else np.random.default_rng(seed).integers(2**63)
    rows = {}
    for name in table_a.columns.union(table_b.columns, sort=False):
        values_a, texts_a = _column(table_a, name)
        values_b, texts_b = _column(table_b, name)
        rng = np.random.default_rng([int(base), zlib.crc32(str(name).encode())])
        rows[name] = _compare_values(
            values_a, values_b, n_bootstrap, rng, texts_a, texts_b, messages=messages
        )
    result = pd.DataFrame.from_dict(rows, orient="index", columns=list(COMPARISON_COLUMNS))
    result["p_holm"] = holm_correction(result["p_value"].to_numpy(dtype=float))
    order = pd.DataFrame(
        {
            "not_significant": ~(result["p_holm"] < 0.05),
            "effect": -result["cliff_delta"].abs(),
        }
    )
    result = result.loc[order.sort_values(list(order.columns), kind="stable").index]
    counts = ["n_a", "n_b", "n_texts_a", "n_texts_b"]
    result[counts] = result[counts].astype(int)
    return result.rename(columns=_labelled_columns(labels))


def _labelled_columns(labels: Iterable[str]) -> dict[str, str]:
    """Columns of COMPARISON_COLUMNS with the names of the corpora, by the column"""
    label_a, label_b = labels
    return {
        column: column[:-1] + (label_a if column.endswith("_a") else label_b)
        for column in COMPARISON_COLUMNS
        if column.endswith(("_a", "_b"))
    }


def _column(table: pd.DataFrame, name: str) -> tuple[np.ndarray, np.ndarray | None]:
    """
    Values of a column and the texts of their windows (level text of the index, or None)
    """
    if name not in table:
        return np.array([]), None
    texts = (
        table.index.get_level_values("text").to_numpy() if "text" in table.index.names else None
    )
    return table[name].to_numpy(dtype=float, na_value=nan), texts


def _check_table(table: object, messages: Mapping[str, str]) -> None:
    """
    Checking a table of features: a DataFrame of distinct numeric columns

    Description:
        A column is numeric when pandas takes it for one (bools and nullable
        integers included) or when it holds only numbers and missing values
        (None, NA); dates, complex numbers and text, numeric strings included,
        are not
    """
    if not isinstance(table, pd.DataFrame):
        raise SourceTypeError(messages["features_type"].format(type=type(table).__name__))
    if not table.columns.is_unique:
        raise SourceTypeError(messages["feature_names"])
    for name, column in table.items():
        numeric = pd.api.types.is_numeric_dtype(column) and not pd.api.types.is_complex_dtype(
            column
        )
        if not numeric and not (
            column.dtype == object
            and all(value is None or value is pd.NA or isinstance(value, Real) for value in column)
        ):
            raise SourceTypeError(messages["feature_numeric"].format(name=name))


def check_comparison_params(
    *,
    labels: tuple[str, str] = ("A", "B"),
    n_bootstrap: int = 1000,
    seed: int | np.random.Generator | None = 0,
    messages: Mapping[str, str] | None = None,
) -> None:
    """
    Checking the parameters of compare_features

    Description:
        Called before the tables are built, it fails on a wrong parameter
        before the texts are processed. The names of the corpora must give
        distinct columns: ("diff", "B") would repeat median_diff

    Arguments:
        labels (tuple[str, str]): Names of the corpora for the columns
        n_bootstrap (int): Number of bootstrap samples
        seed (int|Generator): Seed of the random number generator or the
            generator itself; None - a random one
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Raises:
        ParameterError: If the names are not two strings that give distinct
            columns, the number of samples is not an integer or is below one,
            or the seed is neither None, a non-negative integer nor a generator

    Example:
        >>> from anyts.corpus import check_comparison_params
        >>> check_comparison_params(labels=("A", "A"))
        Traceback (most recent call last):
        ...
        anyts.exceptions.ParameterError: The names of the corpora must be two strings that give distinct columns
    """
    messages = _messages(messages)
    names = (
        ()
        if isinstance(labels, str | Set | Mapping | Iterator) or not isinstance(labels, Iterable)
        else tuple(labels)
    )
    if len(names) != 2 or not all(isinstance(name, str) for name in names):
        raise ParameterError(messages["corpus_labels"])
    renamed = _labelled_columns(names)
    if len({renamed.get(column, column) for column in COMPARISON_COLUMNS}) != len(
        COMPARISON_COLUMNS
    ):
        raise ParameterError(messages["corpus_labels"])
    _check_n_bootstrap(n_bootstrap, messages)
    _check_seed(seed, messages)


def _check_seed(seed: int | np.random.Generator | None, messages: Mapping[str, str]) -> None:
    """Checking that a seed is None, a non-negative integer or a numpy Generator"""
    if seed is not None and not isinstance(seed, np.random.Generator):
        check_integer(seed, "seed", message=messages["integer_param"])
        if seed < 0:
            raise ParameterError(messages["negative_param"].format(param="seed"))


def _check_n_bootstrap(n_bootstrap: int, messages: Mapping[str, str]) -> None:
    """Checking the number of bootstrap samples: an integer of at least one"""
    check_integer(n_bootstrap, "n_bootstrap", message=messages["integer_param"])
    if n_bootstrap < 1:
        raise ParameterError(messages["positive_param"].format(param="n_bootstrap"))


def _compare_values(
    values_a: Values,
    values_b: Values,
    n_bootstrap: int = 1000,
    rng: np.random.Generator | None = None,
    texts_a: Values | None = None,
    texts_b: Values | None = None,
    *,
    messages: Mapping[str, str] | None = None,
) -> tuple[float, ...]:
    """Row of compare_features for one feature: the values in the order of COMPARISON_COLUMNS,
    p_holm nan; undefined and infinite values are dropped together with their texts"""
    messages = _messages(messages)
    _check_n_bootstrap(n_bootstrap, messages)
    values_a, texts_a = _finite(values_a, texts_a, "values_a", messages)
    values_b, texts_b = _finite(values_b, texts_b, "values_b", messages)
    n_a, n_b = len(values_a), len(values_b)
    n_texts_a = n_a if texts_a is None else len(np.unique(texts_a))
    n_texts_b = n_b if texts_b is None else len(np.unique(texts_b))
    if n_a < 2 or n_b < 2:
        return (*(nan,) * 13, n_a, n_b, n_texts_a, n_texts_b)
    u, p_value = _mann_whitney(values_a, values_b)
    auc = u / (n_a * n_b)
    ci_low, ci_high = bootstrap_median_diff(
        values_a, values_b, n_bootstrap=n_bootstrap, seed=rng, texts_a=texts_a, texts_b=texts_b
    )
    return (
        float(values_a.mean()),
        float(values_b.mean()),
        float(np.median(values_a)),
        float(np.median(values_b)),
        float(np.median(values_a) - np.median(values_b)),
        ci_low,
        ci_high,
        calc_cohen_d(values_a, values_b),
        2 * auc - 1,
        auc,
        u,
        p_value,
        nan,
        n_a,
        n_b,
        n_texts_a,
        n_texts_b,
    )


def _finite(
    values: Values, texts: Values | None, what: str, messages: Mapping[str, str]
) -> tuple[np.ndarray, np.ndarray | None]:
    """
    Finite values and their texts
    """
    array = _as_values(values, what, messages)
    _check_texts(array, texts, messages)
    finite = np.isfinite(array)
    return array[finite], None if texts is None else np.asarray(texts)[finite]


def _as_values(values: Iterable[Any], what: str, messages: Mapping[str, str]) -> np.ndarray:
    """
    Values as an array of floats, a missing value (None, NA) taken for nan

    Raises:
        SourceTypeError: If the values are not a flat list of numbers and missing
            values (bools, strings and complex numbers are not numbers here)
    """
    check_sequence(values, what, message=messages["values_type"])
    error = SourceTypeError(messages["values_type"].format(param=what, type=type(values).__name__))
    try:
        array = np.asarray(values if hasattr(values, "__array__") else list(values))
    except ValueError as e:
        raise error from e
    if array.ndim != 1:
        raise error
    if array.dtype.kind in "iuf":
        return array.astype(float)
    if array.dtype.kind == "O" and all(
        value is None
        or value is pd.NA
        or (isinstance(value, Real) and not isinstance(value, bool))
        for value in array
    ):
        return np.array(
            [nan if value is None or value is pd.NA else value for value in array], dtype=float
        )
    raise error


def _check_texts(values: Values, texts: Values | None, messages: Mapping[str, str]) -> None:
    """Checking that the texts of the values are labels of one type, as many as the values"""
    if texts is None:
        return
    check_sequence(texts, "texts", message=messages["texts_type"])
    if len(texts) != len(values):
        raise ParameterError(messages["texts_values"].format(texts=len(texts), values=len(values)))
    kinds = {
        str if isinstance(text, str) else Number if isinstance(text, Number) else type(text)
        for text in texts
    }
    if len(kinds) > 1:
        raise SourceTypeError(messages["texts_labels"])
    try:
        np.unique(np.asarray(texts))
    except TypeError as e:
        raise SourceTypeError(messages["texts_labels"]) from e


def _mann_whitney(values_a: np.ndarray, values_b: np.ndarray) -> tuple[float, float]:
    """U of the first values and its two-sided p-value, nan (out of Holm's correction) with all
    the values equal"""
    n_a, n_b = len(values_a), len(values_b)
    values = _with_ties(np.concatenate([values_a, values_b]))
    _, ties, counts = np.unique(values, return_inverse=True, return_counts=True)
    u, p_value = mannwhitneyu(values[:n_a], values[n_a:], alternative="two-sided")
    n, n_side, most_frequent = n_a + n_b, min(n_a, n_b), int(counts.max())
    if most_frequent == n:
        p_value = nan
    elif most_frequent > 1 and (
        n_side <= _EXACT_WINDOWS or n_side * (n - most_frequent) < _EXACT_EXPECTED * n
    ):
        p_value = _exact_p_value(ties[:n_a] if n_a <= n_b else ties[n_a:], counts)
    return float(u), float(p_value)


def _with_ties(values: np.ndarray) -> np.ndarray:
    """Values to 40 binary (about 12 decimal) digits: equal ones that the order of the additions
    made different are ties again"""
    fraction, exponent = np.frexp(values)
    rounded: np.ndarray = np.ldexp(np.rint(fraction * 2**40), exponent - 40)
    return rounded


def _exact_p_value(side: np.ndarray, counts: np.ndarray) -> float:
    """
    Exact two-sided p-value of the U test with ties

    Description:
        The share of the divisions of the values between the sides whose sum of midranks is at
        least as far from its mean as the observed one, by the shift algorithm (Streitberg and
        Röhmel 1986; Hothorn et al. 2008). The values of the largest tie are not gone through

    Arguments:
        side (ndarray): Numbers of the ties of the values on the smaller side
        counts (ndarray): Sizes of the ties by ascending value, two at least
    """
    n, n_side, largest = int(counts.sum()), len(side), int(counts.argmax())
    # Doubled midranks from that of the largest tie, whose values add nothing to a sum
    scores = 2 * np.cumsum(counts) - counts
    scores -= scores[largest]
    mean = n_side * int(scores @ counts)
    distance = abs(int(scores[side].sum()) * n - mean)
    others, sizes = np.delete(scores, largest), np.delete(counts, largest)
    base = int(others.min())
    step = int(np.gcd.reduce(others - base)) or 1
    shifts = (others - base) // step
    most = min(n_side, int(sizes.sum()))
    width = int(np.repeat(shifts, sizes)[-most:].sum())
    # Number of the ways to take so many of the other values with such a sum of shifts
    ways = np.zeros((most + 1, width + 1))
    ways[0, 0] = 1
    for shift, size in zip(shifts.tolist(), sizes.tolist(), strict=True):
        for taken in range(most, 0, -1):
            # The shifts ascend: so many of the values so far have no greater sum
            stop = min(shift * taken, width) + 1
            for more in range(1, min(size, taken) + 1):
                start = shift * more
                ways[taken, start:stop] += (
                    float(comb(size, more)) * ways[taken - more, : stop - start]
                )
    p_value = 0.0
    for taken in range(most + 1):
        sums = taken * base + step * np.arange(width + 1)
        far = np.abs(sums * n - mean) >= distance
        rest = comb(int(counts[largest]), n_side - taken) / comb(n, n_side)
        p_value += rest * float(ways[taken, far].sum())
    return min(p_value, 1.0)


def calc_cohen_d(
    values_a: Values,
    values_b: Values,
    *,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing Cohen's d - the standardized difference of the means

    Description:
        (mean_a − mean_b) / s, where s is the pooled standard deviation with
        the sample variances (ddof=1); by Cohen 0.2 is a small effect, 0.5
        a medium one, 0.8 a large one

    Arguments:
        values_a (list[float]): Values in the first corpus
        values_b (list[float]): Values in the second corpus
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Cohen's d, nan with fewer than two values on a side or a zero variance

    Raises:
        SourceTypeError: If the values are not a flat list of numbers

    Example:
        >>> from anyts.corpus import calc_cohen_d
        >>> round(calc_cohen_d([2, 4, 6, 8], [1, 3, 5, 7]), 3)
        0.387
    """
    messages = _messages(messages)
    a = _as_values(values_a, "values_a", messages)
    b = _as_values(values_b, "values_b", messages)
    if len(a) < 2 or len(b) < 2:
        return nan
    pooled = ((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2)
    if not pooled:
        return nan
    return float((a.mean() - b.mean()) / sqrt(pooled))


def calc_cliff_delta(
    values_a: Values,
    values_b: Values,
    *,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing Cliff's delta - a probabilistic effect size

    Description:
        The share of the pairs (x from A, y from B) with x > y minus the share
        of the pairs with x < y (Cliff 1993); from −1 to 1, 0 - the
        distributions do not differ; |δ| < 0.147 - a negligible effect,
        < 0.33 - small, < 0.474 - medium, a large one otherwise (Romano et al. 2006).
        Values equal to about 12 significant digits are ties

    Arguments:
        values_a (list[float]): Values in the first corpus
        values_b (list[float]): Values in the second corpus
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Cliff's delta, nan for an empty set or an undefined value

    Raises:
        SourceTypeError: If the values are not a flat list of numbers

    Example:
        >>> from anyts.corpus import calc_cliff_delta
        >>> calc_cliff_delta([2, 4, 6, 8], [1, 3, 5, 7])
        0.25
    """
    messages = _messages(messages)
    a = _with_ties(_as_values(values_a, "values_a", messages))
    b = np.sort(_with_ties(_as_values(values_b, "values_b", messages)))
    if not len(a) or not len(b) or np.isnan(a).any() or np.isnan(b).any():
        return nan
    greater = np.searchsorted(b, a, "left").sum()
    less = (len(b) - np.searchsorted(b, a, "right")).sum()
    return float((greater - less) / (len(a) * len(b)))


def bootstrap_median_diff(
    values_a: Values,
    values_b: Values,
    *,
    n_bootstrap: int = 1000,
    seed: int | np.random.Generator | None = 0,
    confidence: float = 0.95,
    texts_a: Values | None = None,
    texts_b: Values | None = None,
    messages: Mapping[str, str] | None = None,
) -> tuple[float, float]:
    """
    Computing the percentile bootstrap interval of the difference of the medians

    Description:
        Both sets are resampled with replacement n_bootstrap times; the bounds
        are the percentiles (1 − confidence) / 2 and 1 − (1 − confidence) / 2
        of median_a − median_b. With the texts given, whole texts are resampled
        (a cluster bootstrap), which needs at least two texts on each side

    Arguments:
        values_a (list[float]): Values in the first corpus
        values_b (list[float]): Values in the second corpus
        n_bootstrap (int): Number of samples
        seed (int|Generator): Seed of the random number generator or the
            generator itself; None - a new one without a seed
        confidence (float): Confidence level
        texts_a (list): Texts of the values in the first corpus; None - every
            value is resampled on its own
        texts_b (list): Texts of the values in the second corpus
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        tuple[float, float]: Lower and upper bounds, nan for an empty set or,
            with the texts given, fewer than two texts on a side

    Raises:
        SourceTypeError: If the values are not a flat list of numbers
        ParameterError: If the number of samples is below one, the confidence
            level is outside the interval (0, 1), the seed is neither None, a
            non-negative integer nor a generator, or the texts are given and are
            not as many as the values

    Example:
        >>> from anyts.corpus import bootstrap_median_diff
        >>> bootstrap_median_diff([3.0, 3.0, 3.0], [1.0, 1.0, 1.0], n_bootstrap=10)
        (2.0, 2.0)
    """
    messages = _messages(messages)
    _check_n_bootstrap(n_bootstrap, messages)
    check_number(confidence, "confidence", message=messages["number_param"])
    if not 0 < confidence < 1:
        raise ParameterError(messages["confidence"])
    _check_seed(seed, messages)
    a = _as_values(values_a, "values_a", messages)
    b = _as_values(values_b, "values_b", messages)
    _check_texts(a, texts_a, messages)
    _check_texts(b, texts_b, messages)
    if not len(a) or not len(b):
        return nan, nan
    if any(texts is not None and len(np.unique(texts)) < 2 for texts in (texts_a, texts_b)):
        return nan, nan
    generator = seed if isinstance(seed, np.random.Generator) else np.random.default_rng(seed)
    differences = _resampled_medians(a, texts_a, n_bootstrap, generator) - _resampled_medians(
        b, texts_b, n_bootstrap, generator
    )
    tail = (1 - confidence) / 2 * 100
    low, high = np.percentile(differences, [tail, 100 - tail])
    return float(low), float(high)


def _resampled_medians(
    values: np.ndarray, texts: Values | None, n_bootstrap: int, generator: np.random.Generator
) -> np.ndarray:
    """
    Medians of bootstrap samples of values, drawn one by one or by whole texts

    Description:
        A draw of texts is the number of times every text is taken; the median
        is read from the sorted values weighted by those numbers
    """
    if texts is None:
        return np.asarray(
            np.median(generator.choice(values, size=(n_bootstrap, len(values))), axis=1)
        )
    labels, inverse = np.unique(np.asarray(texts), return_inverse=True)
    draws = generator.multinomial(len(labels), np.full(len(labels), 1 / len(labels)), n_bootstrap)
    order = np.argsort(values, kind="stable")
    cumulative = draws[:, inverse[order]].cumsum(axis=1)
    total = cumulative[:, -1:]
    lower = (cumulative > (total - 1) // 2).argmax(axis=1)
    upper = (cumulative > total // 2).argmax(axis=1)
    ordered = values[order]
    return np.asarray((ordered[lower] + ordered[upper]) / 2)


def holm_correction(
    p_values: Sequence[float],
    *,
    messages: Mapping[str, str] | None = None,
) -> np.ndarray:
    """
    Holm's correction for multiple comparisons

    Description:
        The p-values are sorted in ascending order, the i-th is multiplied by
        (m − i + 1), where m is the number of defined values, then the
        running maximum is taken and capped at one; nan stays nan

    Arguments:
        p_values (list[float]): p-values
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        ndarray: Corrected p-values in the original order

    Raises:
        SourceTypeError: If the p-values are not a flat list of numbers
        SourceError: If a p-value lies outside [0, 1]

    Example:
        >>> from anyts.corpus import holm_correction
        >>> holm_correction([0.01, 0.04, 0.03]).round(3).tolist()
        [0.03, 0.06, 0.06]
    """
    messages = _messages(messages)
    values = _as_values(p_values, "p_values", messages)
    defined = np.flatnonzero(~np.isnan(values))
    if ((values[defined] < 0) | (values[defined] > 1)).any():
        raise SourceError(messages["p_values"])
    adjusted = np.full(len(values), nan)
    if not len(defined):
        return adjusted
    order = defined[np.argsort(values[defined], kind="stable")]
    m = len(order)
    scaled = values[order] * (m - np.arange(m))
    adjusted[order] = np.minimum(np.maximum.accumulate(scaled), 1.0)
    return adjusted


def split_windows(
    text: str,
    *,
    window: int | None = 1000,
    min_words: int | None = None,
    tokenize: Tokenizer | None = None,
    opening_marks: Collection[str] = OPENING_MARKS,
    symmetric_marks: Collection[str] = SYMMETRIC_MARKS,
    closing_marks: Collection[str] = CLOSING_MARKS,
    messages: Mapping[str, str] | None = None,
) -> list[str]:
    """
    Splitting a text into windows of words

    Description:
        Consecutive windows of exactly window words, so the features that
        depend on length are comparable between texts; the rest is a window
        only with at least min_words words. A boundary goes before the first
        word of a window and its opening marks; symmetric marks (a straight
        quote, the dash of an aside) close the previous window when glued to
        its last word, or after a closing mark when whitespace follows them (a
        dash glued to the next word opens a line of dialogue); a run of such
        marks goes as a whole. The windows are stripped of whitespace

    Arguments:
        text (str): Text string
        window (int): Size of a window in words; None - the whole text
        min_words (int): Smallest number of words in a window; None - a whole
            window, or one word when window is None
        tokenize (callable): Words of a text with their start and end positions;
            the words of WordsExtractor by default
        opening_marks (collection[str]): Marks that open a phrase (OPENING_MARKS)
        symmetric_marks (collection[str]): Opening marks that close a phrase as well
            (SYMMETRIC_MARKS)
        closing_marks (collection[str]): Marks that close a phrase (CLOSING_MARKS)
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[str]: Windows of the text; an empty list for a text without words or
            shorter than min_words

    Raises:
        SourceTypeError: If the text is not a string, the tokenizer is not callable or
            does not give the words in order, or the marks are not a collection of
            strings
        ParameterError: If the size of a window or min_words is not an integer or is
            below one, min_words is greater than the window, or a mark is not one
            character

    Example:
        >>> from anyts.corpus import split_windows
        >>> split_windows('He said: "Go home." Then he left the room', window=4)
        ['He said: "Go home."', 'Then he left the']
        >>> split_windows("One two three four five", window=2, min_words=1)
        ['One two', 'three four', 'five']
    """
    messages = _messages(messages)
    if not isinstance(text, str):
        raise SourceTypeError(messages["text_type"].format(type=type(text).__name__))
    _check_windows(window, min_words, messages)
    if tokenize is not None:
        check_callable(tokenize, "tokenize", message=messages["callable_param"])
    for marks, name in (
        (opening_marks, "opening_marks"),
        (symmetric_marks, "symmetric_marks"),
        (closing_marks, "closing_marks"),
    ):
        _check_marks(marks, name, messages)
    if min_words is None:
        min_words = 1 if window is None else window
    found = (
        _iter_words(text)
        if tokenize is None
        else _check_spans(
            tokenize(text), text, "tokenizer", error=_spans_error("tokenize", messages)
        )
    )
    words = [(start, end) for start, end, _ in found]
    if not words:
        return []
    size = len(words) if window is None else window
    chunks = [range(start, min(start + size, len(words))) for start in range(0, len(words), size)]
    boundaries = [0]
    for chunk in chunks[1:]:
        start = words[chunk[0]][0]
        previous_end = words[chunk[0] - 1][1]
        boundary = start
        while boundary > previous_end and (
            text[boundary - 1].isspace() or text[boundary - 1] in opening_marks
        ):
            boundary -= 1
        run_end = boundary
        while run_end < start and text[run_end] in symmetric_marks:
            run_end += 1
        if run_end > boundary and (
            boundary == previous_end
            or (text[boundary - 1] in closing_marks and text[run_end].isspace())
        ):
            boundary = run_end
        boundaries.append(boundary)
    boundaries.append(len(text))
    return [
        text[start:end].strip()
        for (start, end), chunk in zip(pairwise(boundaries), chunks, strict=True)
        if len(chunk) >= min_words
    ]


def _check_marks(marks: Collection[str], name: str, messages: Mapping[str, str]) -> None:
    """Checking that the marks of a parameter are a collection of single characters"""
    if isinstance(marks, str):
        return
    check_words(marks, name, ordered=False, message=messages["words_param"])
    for mark in marks:
        if len(mark) != 1:
            raise ParameterError(messages["mark_length"].format(param=name, mark=repr(mark)))


def _check_windows(window: int | None, min_words: int | None, messages: Mapping[str, str]) -> None:
    """Checking the size of a window and the smallest number of words in it"""
    if window is not None:
        check_integer(window, "window", message=messages["integer_param"])
        if window < 1:
            raise ParameterError(messages["window_len"])
    if min_words is not None:
        check_integer(min_words, "min_words", message=messages["integer_param"])
        if min_words < 1:
            raise ParameterError(messages["min_words"])
        if window is not None and min_words > window:
            raise ParameterError(messages["min_words_window"])


def corpus_features(
    texts: Sequence[str],
    features: Features,
    *,
    window: int | None = 1000,
    min_words: int | None = None,
    split: _Splitter = split_windows,
    skip: Callable[[str], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """
    Computing the features of the windows of a corpus

    Description:
        Every text is split into windows, and the features are computed for every
        window. The rows are the windows indexed by (number of the text, number of
        the window), the columns the features; a feature that is None is nan

    Arguments:
        texts (list[str]): Texts of the corpus
        features (callable): Function of the features of a text: numbers by name
        window (int): Size of a window in words; None - the whole texts
        min_words (int): Smallest number of words in a window; None - a whole
            window, or one word when window is None
        split (callable): Function that splits a text into windows by window and
            min_words; split_windows by default
        skip (callable): Function that tells whether a window is left out; none
            is by default
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        DataFrame: Features of the windows, the table of compare_features

    Raises:
        SourceTypeError: If the texts are not a list of strings, a function is not
            callable, or the features are not a mapping of numbers by name
        SourceError: If the corpus has no words or no window of enough of them
        ParameterError: If the size of a window or min_words is not an integer or is
            below one, or min_words is greater than the window

    Example:
        >>> from anyts.corpus import corpus_features
        >>> texts = ["The cat sleeps. The dog eats.", "It rains."]
        >>> corpus_features(texts, lambda text: {"chars": len(text)}, window=3, min_words=1)
                     chars
        text window
        0    0        15.0
             1        13.0
        1    0         9.0
    """
    messages = _messages(messages)
    _check_corpus(texts, "texts", messages)
    check_callable(features, "features", message=messages["callable_param"])
    check_callable(split, "split", message=messages["callable_param"])
    if skip is not None:
        check_callable(skip, "skip", message=messages["callable_param"])
    _check_windows(window, min_words, messages)
    rows = {}
    for text_index, text in enumerate(texts):
        for window_index, chunk in enumerate(split(text, window=window, min_words=min_words)):
            if skip is None or not skip(chunk):
                rows[text_index, window_index] = _feature_row(features(chunk), messages)
    if not rows:
        least = min_words or window or 1
        whole = (chunk for text in texts for chunk in split(text, window=None, min_words=1))
        if least == 1 or all(skip is not None and skip(chunk) for chunk in whole):
            raise SourceError(messages["no_words"])
        param = "window" if min_words is None else "min_words"
        raise SourceError(messages["no_window"].format(min_words=least, param=param))
    table = pd.DataFrame.from_dict(rows, orient="index").astype(float)
    table.index = pd.MultiIndex.from_tuples(table.index, names=["text", "window"])
    return table


def _check_corpus(texts: object, name: str, messages: Mapping[str, str]) -> None:
    """Checking that a corpus is a list of texts, not of their words"""
    check_sequence(texts, name, message=messages["words_param"])
    for text in cast(Sequence[object], texts):
        if not isinstance(text, str):
            raise SourceTypeError(
                messages["corpus_text"].format(param=name, type=type(text).__name__)
            )


def _feature_row(found: object, messages: Mapping[str, str]) -> dict[str, float]:
    """Features of a window as numbers by name"""
    if not isinstance(found, Mapping):
        raise SourceTypeError(messages["feature_values"].format(value=type(found).__name__))
    row = {}
    for name, value in found.items():
        try:
            if isinstance(value, str):
                raise TypeError
            row[name] = nan if value is None else float(value)
        except (TypeError, ValueError):
            problem = f"{name!r}: {value!r}"
            raise SourceTypeError(messages["feature_values"].format(value=problem)) from None
    return row


def compare_corpora(
    a: Sequence[str],
    b: Sequence[str],
    features: Features,
    *,
    window: int | None = 1000,
    min_words: int | None = None,
    labels: tuple[str, str] = ("A", "B"),
    n_bootstrap: int = 1000,
    seed: int | np.random.Generator | None = 0,
    split: _Splitter = split_windows,
    skip: Callable[[str], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """
    Comparing two corpora by every feature of a text

    Description:
        The compare_features of the tables of corpus_features of both corpora

    Arguments:
        a (list[str]): Texts of the first corpus
        b (list[str]): Texts of the second corpus
        features (callable): Function of the features of a text: numbers by name
        window (int): Size of a window in words; None - the whole texts
        min_words (int): Smallest number of words in a window; None - a whole
            window, or one word when window is None
        labels (tuple[str, str]): Names of the corpora for the columns (mean_<a>, ...)
        n_bootstrap (int): Number of bootstrap samples
        seed (int|Generator): Seed of the random number generator or the generator
            itself; None - a random one
        split (callable): Function that splits a text into windows, as in corpus_features
        skip (callable): Function that tells whether a window is left out
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        DataFrame: Features × statistics of the comparison (COMPARISON_COLUMNS
            with the names of the corpora in the columns)

    Raises:
        SourceTypeError: If the texts are not a list of strings, a function is not
            callable, or the features are not a mapping of numbers by name
        SourceError: If one of the corpora has no words or no window of enough of them
        ParameterError: If the names of the corpora are not two strings that give
            distinct columns, or the number of samples, the seed, the size of a window
            or min_words is set incorrectly

    Example:
        >>> from anyts.corpus import compare_corpora
        >>> short = ["The cat sleeps.", "It rains a lot.", "The dog eats."]
        >>> long = ["The cat sleeps on the big bed.", "The dog eats meat in the kitchen."]
        >>> result = compare_corpora(short, long, lambda text: {"chars": len(text)}, window=None)
        >>> result.loc["chars", ["mean_A", "mean_B", "cliff_delta"]].tolist()
        [14.333333333333334, 31.5, -1.0]
    """
    messages = _messages(messages)
    check_comparison_params(labels=labels, n_bootstrap=n_bootstrap, seed=seed, messages=messages)
    _check_corpus(a, "a", messages)
    _check_corpus(b, "b", messages)
    tables = []
    for label, texts in zip(labels, (a, b), strict=True):
        try:
            tables.append(
                corpus_features(
                    texts,
                    features,
                    window=window,
                    min_words=min_words,
                    split=split,
                    skip=skip,
                    messages=messages,
                )
            )
        except SourceError as error:
            raise SourceError(messages["corpus_error"].format(name=label, error=error)) from error
    return compare_features(
        *tables, labels=labels, n_bootstrap=n_bootstrap, seed=seed, messages=messages
    )


def sentence_rhythm(
    lengths: Sequence[int], *, messages: Mapping[str, str] | None = None
) -> dict[str, float]:
    """
    Computing the features of the rhythm of the sentences

    Description:
        The mean length of a sentence in words, the standard deviation, the
        coefficient of variation and the autocorrelation at lag 1 - the link
        between the lengths of neighbouring sentences (Yule 1939); the
        autocorrelation needs at least three sentences of unequal lengths, the
        deviation two sentences, the coefficient of variation a mean above zero;
        otherwise, and without sentences, a feature is nan

    Arguments:
        lengths (list[int]): Lengths of the sentences in words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        dict[str, float]: Features sents_mean, sents_std, sents_cv, sents_autocorr

    Raises:
        SourceTypeError: If the lengths are not a list of integers
        SourceError: If a length is negative

    Example:
        >>> from anyts.corpus import sentence_rhythm
        >>> {key: round(value, 3) for key, value in sentence_rhythm([4, 8, 2, 7]).items()}
        {'sents_mean': 5.25, 'sents_std': 2.754, 'sents_cv': 0.525, 'sents_autocorr': -0.794}
    """
    messages = _messages(messages)
    try:
        check_sequence(lengths, "lengths")
    except SourceTypeError:
        raise SourceTypeError(messages["sentence_lengths"]) from None
    items: Sequence[object] = lengths
    if not all(not isinstance(length, bool) and isinstance(length, Integral) for length in items):
        raise SourceTypeError(messages["sentence_lengths"])
    if any(length < 0 for length in lengths):
        raise SourceError(messages["negative_lengths"])
    values = np.asarray(_sliceable(lengths), dtype=float)
    if not len(values):
        return dict.fromkeys(("sents_mean", "sents_std", "sents_cv", "sents_autocorr"), nan)
    mean = float(values.mean())
    std = float(values.std(ddof=1)) if len(values) > 1 else nan
    centered = values - mean
    variance = float((centered**2).sum())
    autocorr = (
        float((centered[:-1] * centered[1:]).sum() / variance)
        if len(values) > 2 and variance
        else nan
    )
    return {
        "sents_mean": mean,
        "sents_std": std,
        "sents_cv": std / mean if mean and not isnan(std) else nan,
        "sents_autocorr": autocorr,
    }
