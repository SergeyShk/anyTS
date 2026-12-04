import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
from matplotlib.axes import Axes

from anyts.diversity_stats import fit_heaps, vocabulary_growth
from anyts.exceptions import SourceError, SourceTypeError
from anyts.visualizers import frequency_spectrum_plot, heaps_plot

words = [
    "kitty", "is", "in", "window",
    "kitty", "is", "in", "rug",
    "kitty", "dozed", "in", "window",
]  # fmt: skip


def test_heaps_plot():
    ax = heaps_plot(words)
    assert isinstance(ax, Axes)
    growth, fit_line = ax.get_lines()
    assert list(growth.get_ydata()) == vocabulary_growth(words)
    fit = fit_heaps(words)
    assert fit_line.get_label() == f"K·N^β: K={fit.k:.2f}, β={fit.beta:.2f}"
    assert np.allclose(fit_line.get_ydata(), fit.k * np.arange(1, 13) ** fit.beta)
    assert ax.get_title() == "Heaps' law"
    _, given = plt.subplots()
    assert heaps_plot(words, ax=given) is given
    with pytest.raises(SourceError):
        heaps_plot(["kitty"])
    with pytest.raises(SourceTypeError):
        heaps_plot("kitty is in window")


def test_frequency_spectrum_plot():
    ax = frequency_spectrum_plot(words)
    assert isinstance(ax, Axes)
    line = ax.get_lines()[0]
    assert list(line.get_xdata()) == [1, 2, 3]
    assert list(line.get_ydata()) == [2, 2, 2]
    assert ax.get_xscale() == "log"
    assert ax.get_title() == "Frequency spectrum"
    _, given = plt.subplots()
    assert frequency_spectrum_plot(words, ax=given) is given
    with pytest.raises(SourceError):
        frequency_spectrum_plot([])
    for sequence in (np.array, pd.Series):
        assert list(frequency_spectrum_plot(sequence(words)).get_lines()[0].get_ydata()) == [
            2,
            2,
            2,
        ]
        with pytest.raises(SourceError):
            frequency_spectrum_plot(sequence([], dtype=str))
    with pytest.raises(SourceTypeError):
        frequency_spectrum_plot("kitty is")


def test_partial_messages():
    """Messages of some keys only: a valid call works, a given key is used"""
    messages = {"heaps_words": "Few words", "no_words": "No words"}
    assert isinstance(heaps_plot(words, messages=messages), Axes)
    with pytest.raises(SourceError, match=r"^Few words$"):
        heaps_plot(["kitty"], messages=messages)
    with pytest.raises(SourceError, match=r"^No words$"):
        frequency_spectrum_plot([], messages=messages)
