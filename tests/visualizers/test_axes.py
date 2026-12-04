import inspect
from collections import Counter

import matplotlib.pyplot as plt
import pytest

import anyts.visualizers
from anyts import WordsExtractor
from anyts.corpus import Keyword, delta, rolling_delta, zeta_segments
from anyts.exceptions import ParameterError
from anyts.visualizers import (
    delta_histogram_plot,
    dendrogram_plot,
    dispersion_plot,
    fingerprinting,
    frequency_spectrum_plot,
    heaps_plot,
    keyness_plot,
    mds_plot,
    mendenhall_plot,
    pca_plot,
    rhythm_plot,
    rolling_delta_plot,
    sentence_lengths_plot,
    zeta_scatter_plot,
    zipf,
    zipf_theory,
)

WORDS = [
    "the",
    "cat",
    "and",
    "the",
    "dog",
    "saw",
    "the",
    "cat",
    "on",
    "the",
    "mat",
    "and",
    "the",
    "dog",
    "ran",
]
TEXTS = {
    "A": "The cat sat on the mat. The dog saw the cat and ran away from it.",
    "B": "A dog ran in the park. The cat slept on the warm mat all day long.",
    "C": "The bird sang in the tree. A cat and a dog watched the bird sing.",
}
CORPUS = {name: WordsExtractor(lowercase=True).extract(text) for name, text in TEXTS.items()}
KEYWORD = Keyword("cat", 5, 1.0, 5000.0, 1000.0, 10.0, 0.001, 2.0, 10.0)

PLOTS = {
    "sentence_lengths_plot": lambda ax, **kwargs: sentence_lengths_plot(
        [5, 8, 3, 12], ax=ax, **kwargs
    ),
    "fingerprinting": lambda ax, **kwargs: fingerprinting([WORDS, WORDS[::-1]], ax=ax, **kwargs),
    "dispersion_plot": lambda ax, **kwargs: dispersion_plot(WORDS, ["cat"], ax=ax, **kwargs),
    "keyness_plot": lambda ax, **kwargs: keyness_plot([KEYWORD], ax=ax, **kwargs),
    "dendrogram_plot": lambda ax, **kwargs: dendrogram_plot(
        delta(CORPUS, n_mfw=5), ax=ax, **kwargs
    ),
    "pca_plot": lambda ax, **kwargs: pca_plot(CORPUS, n_mfw=5, ax=ax, **kwargs),
    "mds_plot": lambda ax, **kwargs: mds_plot(delta(CORPUS, n_mfw=5), ax=ax, **kwargs),
    "delta_histogram_plot": lambda ax, **kwargs: delta_histogram_plot(
        delta(CORPUS, n_mfw=5), {"A": "X", "B": "X", "C": "Y"}, ax=ax, **kwargs
    ),
    "rolling_delta_plot": lambda ax, **kwargs: rolling_delta_plot(
        rolling_delta(CORPUS, WORDS, window=5, step=5, n_mfw=5), ax=ax, **kwargs
    ),
    "zeta_scatter_plot": lambda ax, **kwargs: zeta_scatter_plot(
        zeta_segments(CORPUS, ["cat"], ["dog"], segment_size=5), ax=ax, **kwargs
    ),
    "mendenhall_plot": lambda ax, **kwargs: mendenhall_plot(CORPUS, ax=ax, **kwargs),
    "heaps_plot": lambda ax, **kwargs: heaps_plot(WORDS, ax=ax, **kwargs),
    "frequency_spectrum_plot": lambda ax, **kwargs: frequency_spectrum_plot(
        WORDS, ax=ax, **kwargs
    ),
    "zipf": lambda ax, **kwargs: zipf(Counter(WORDS), ax=ax, **kwargs),
    "zipf_theory": lambda ax, **kwargs: zipf_theory(10, 5, ax=ax, **kwargs),
    "rhythm_plot": lambda ax, **kwargs: rhythm_plot(["cCcC"], "C", ax=ax, **kwargs),
}


@pytest.mark.parametrize("plot", PLOTS.values(), ids=PLOTS)
def test_plot_on_other_axes(plot):
    plt.close("all")
    with pytest.raises(ParameterError, match=r"^The axes must be a matplotlib Axes, not str$"):
        plot("x")
    assert plt.get_fignums() == []


@pytest.mark.parametrize("plot", PLOTS.values(), ids=PLOTS)
def test_axes_checked_with_the_messages(plot):
    with pytest.raises(ParameterError, match=r"^No axes: str$"):
        plot("x", messages={"axes_type": "No axes: {type}"})


@pytest.mark.parametrize("plot", PLOTS.values(), ids=PLOTS)
def test_labels_checked_with_the_messages(plot):
    with pytest.raises(ParameterError, match=r"^No labels: \['x'\]$"):
        plot(None, labels={"x": "X"}, messages={"unknown_labels": "No labels: {labels}"})


@pytest.mark.parametrize("plot", PLOTS.values(), ids=PLOTS)
def test_plot_on_given_axes(plot):
    _, ax = plt.subplots()
    assert plot(ax) is ax
    plt.close("all")


def test_every_plot_with_axes_is_checked():
    with_axes = {
        name
        for name in anyts.visualizers.__all__
        if inspect.isfunction(function := getattr(anyts.visualizers, name))
        and "ax" in inspect.signature(function).parameters
    }
    assert with_axes == set(PLOTS)
