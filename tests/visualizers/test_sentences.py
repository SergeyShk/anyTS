import re

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
from anyseg import Document
from matplotlib.axes import Axes

from anyts import SentsExtractor, WordsExtractor
from anyts.exceptions import ParameterError, SourceError, SourceTypeError
from anyts.visualizers import sentence_lengths, sentence_lengths_plot
from tests.documents import parsed

text = (
    "The cat was on the window. It watched the birds, but the birds left. "
    "Slept? Tomorrow it will sit on the window."
)


def test_sentence_lengths():
    assert sentence_lengths(text) == [6, 8, 1, 7]
    assert sentence_lengths([3, 5, 2]) == [3, 5, 2]
    assert sentence_lengths(np.array([3, 5, 2])) == [3, 5, 2]
    assert sentence_lengths(pd.Series([3, 5, 2])) == [3, 5, 2]
    assert sentence_lengths((np.int64(3), np.int32(5))) == [3, 5]
    assert sentence_lengths(iter([3, 5])) == [3, 5]
    assert sentence_lengths("") == []
    assert sentence_lengths("?! ... !!") == []
    with pytest.raises(SourceTypeError):
        sentence_lengths(["cat", "sleeps"])
    with pytest.raises(SourceTypeError):
        sentence_lengths([3.5, 2])
    with pytest.raises(SourceTypeError):
        sentence_lengths(42)


def test_sentence_lengths_of_a_document_with_extractors():
    """A Document keeps its sentences with the extractors given"""
    document = parsed(
        ["Mr", "Smith", "came", "Then", "left"], sent_starts=[True, False, False, True, False]
    )
    extractors = {"sents_extractor": SentsExtractor(), "words_extractor": WordsExtractor()}
    assert sentence_lengths(document, **extractors) == sentence_lengths(document) == [3, 2]


@pytest.mark.parametrize(
    "lengths",
    [pd.DataFrame([3, 5, 2]), {3: "a", 5: "b"}, {3, 5}, b"Hi.", [True, False], [[3, 5]]],
)
def test_sentence_lengths_ready_lengths_checked(lengths):
    with pytest.raises(SourceTypeError):
        sentence_lengths(lengths)


def test_sentence_lengths_negative():
    with pytest.raises(SourceError, match=r"^The sentence lengths cannot be negative$"):
        sentence_lengths([3, -5, 2])
    plt.close("all")
    with pytest.raises(SourceError):
        sentence_lengths_plot([-3, -5, -2], window=2)
    assert plt.get_fignums() == []


def test_sentence_lengths_hooks():
    # The extractors of a string and the tokens of a document are the hooks of a language
    parts = SentsExtractor(tokenizer=re.compile(r"(?<=,)\s+"))
    assert sentence_lengths("The cat, the dog", sents_extractor=parts) == [2, 2]
    assert sentence_lengths(text, words_extractor=WordsExtractor(stopwords={"the"})) == [
        4,
        6,
        1,
        6,
    ]
    assert sentence_lengths("A well-known cat. It sleeps.") == [4, 2]
    # The tokens of a document decide the words: a hyphenated token is one word
    document = Document.from_tokens("A well-known cat.", [0, 2, 13, 16], [1, 12, 16, 17])
    assert sentence_lengths(document) == [3]
    with pytest.raises(SourceTypeError, match="SentsExtractor"):
        sentence_lengths(text, sents_extractor=WordsExtractor())
    with pytest.raises(SourceTypeError, match="WordsExtractor"):
        sentence_lengths(text, words_extractor=SentsExtractor())


def test_sentence_lengths_histogram_bins():
    # Whole lengths in bars of a whole width between half-integers: no bar gets two lengths and
    # its neighbour one, as with the fractional bins of "auto"
    lengths = [n for n in range(4, 19) for _ in range(100)] + list(range(1, 91))
    histogram = sentence_lengths_plot(lengths).child_axes[0]
    widths = {patch.get_width() for patch in histogram.patches}
    assert all(patch.get_x() % 1 == 0.5 for patch in histogram.patches)
    assert len(widths) == 1 and widths.pop() % 1 == 0
    assert sum(patch.get_height() for patch in histogram.patches) == len(lengths)
    # The width is "auto" rounded (11.125), and at least one for a few close lengths
    histogram = sentence_lengths_plot(list(range(1, 91))).child_axes[0]
    assert {patch.get_width() for patch in histogram.patches} == {11}
    histogram = sentence_lengths_plot([3, 4, 5, 4, 3, 5, 4, 4, 3, 5]).child_axes[0]
    assert [patch.get_height() for patch in histogram.patches] == [3, 4, 3]
    plt.close("all")


def test_sentence_lengths_plot():
    ax = sentence_lengths_plot(text, window=2)
    assert isinstance(ax, Axes)
    series, average = ax.get_lines()
    assert list(series.get_ydata()) == [6, 8, 1, 7]
    assert list(average.get_ydata()) == [7.0, 4.5, 4.0]
    assert list(average.get_xdata()) == [1.5, 2.5, 3.5]
    assert average.get_label() == "Moving average (2)"
    assert len(ax.child_axes) == 1
    assert ax.child_axes[0].get_title() == "Distribution"
    assert ax.get_ylim()[1] == pytest.approx(8 * 1.7)
    assert ax.get_title() == "Sentence lengths"
    ax = sentence_lengths_plot([3, 5, 2], window=10, inset=False)
    assert len(ax.get_lines()) == 1
    assert not ax.child_axes
    _, given = plt.subplots()
    assert sentence_lengths_plot([3, 5, 2], ax=given) is given
    with pytest.raises(SourceError):
        sentence_lengths_plot("")
    for window in (0, 2.5):
        with pytest.raises(ParameterError):
            sentence_lengths_plot(text, window=window)


def test_partial_messages():
    """Messages of some keys only: the plot passes them to sentence_lengths"""
    messages = {"negative_lengths": "Negative", "no_sentences": "No sentences"}
    assert sentence_lengths([3, 5], messages=messages) == [3, 5]
    with pytest.raises(SourceError, match=r"^Negative$"):
        sentence_lengths_plot([3, -5], messages=messages)
    with pytest.raises(SourceError, match=r"^No sentences$"):
        sentence_lengths_plot([], messages=messages)
