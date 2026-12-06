from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Iterator, Mapping
from numbers import Integral
from typing import TYPE_CHECKING, cast

import numpy as np

from ..constants import VISUALIZER_LABELS
from ..document import to_document
from ..exceptions import ParameterError, SourceError, SourceTypeError
from ..extractors import SentsExtractor, WordsExtractor
from ..utils import (
    _messages,
    check_integer,
    check_sequence,
    has_words,
    is_document,
    merge_labels,
)
from ._axes import check_axes, check_viz

if TYPE_CHECKING:
    from anyseg import Document
    from matplotlib.axes import Axes


def sentence_lengths_plot(
    source: str | Document | Iterable[int],
    *,
    window: int = 10,
    inset: bool = True,
    ax: Axes | None = None,
    labels: Mapping[str, str] | None = None,
    sents_extractor: SentsExtractor | None = None,
    words_extractor: WordsExtractor | None = None,
    messages: Mapping[str, str] | None = None,
) -> Axes:
    """
    Plotting the curve of the lengths of the sentences

    Description:
        The length of every sentence in words in the order of the text, the
        moving average over a window of sentences and an inset with the
        histogram of the lengths, a whole number of lengths per bar; the
        lengths come from sentence_lengths

    Arguments:
        source (str|Document|Iterable[int]): Text or Document object or lengths
            of the sentences (a list, a numpy array, a Series)
        window (int): Window of the moving average in sentences
        inset (bool): Show the inset with the histogram
        ax (Axes): Axes for the plot; if not given, a new figure is created
        labels (dict[str, str]): Labels over VISUALIZER_LABELS["sentence_lengths_plot"]
        sents_extractor (SentsExtractor): Extractor of the sentences of a string
        words_extractor (WordsExtractor): Extractor of the words of a sentence of a string
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        Axes: Axes with the plot

    Raises:
        MissingDependencyError: If matplotlib is not installed (the extra viz)
        SourceTypeError: If the data source or an extractor is set incorrectly
        ParameterError: If the window is not an integer or is below one, the labels are set
            incorrectly (merge_labels) or ax is not a matplotlib Axes (check_axes)
        SourceError: If there are no sentences or a length is negative
    """
    messages = _messages(messages)
    check_viz("matplotlib", messages)
    captions = merge_labels(
        VISUALIZER_LABELS["sentence_lengths_plot"], labels, window=1, messages=messages
    )
    check_integer(window, "window", message=messages["integer_param"])
    if window < 1:
        raise ParameterError(messages["positive_param"].format(param="window"))
    lengths = sentence_lengths(
        source, sents_extractor=sents_extractor, words_extractor=words_extractor, messages=messages
    )
    if not lengths:
        raise SourceError(messages["no_sentences"])
    check_axes(ax, messages)
    if ax is None:
        import matplotlib.pyplot as plt

        _, ax = plt.subplots(figsize=(9, 4))
    numbers = np.arange(1, len(lengths) + 1)
    ax.plot(numbers, lengths, marker=".", linewidth=1, color="tab:blue", label=captions["length"])
    if len(lengths) >= window:
        average = np.convolve(lengths, np.ones(window) / window, mode="valid")
        ax.plot(
            numbers[window - 1 :] - (window - 1) / 2,
            average,
            linewidth=2,
            color="tab:red",
            label=captions["average"].format(window=window),
        )
    ax.set_xlabel(captions["xlabel"])
    ax.set_ylabel(captions["ylabel"])
    ax.set_title(captions["title"])
    ax.legend(loc="upper left")
    if inset:
        ax.set_ylim(top=max(lengths) * 1.7)
        histogram = ax.inset_axes((0.7, 0.62, 0.28, 0.33))
        # Lengths are whole: the edges at half-integers with a whole step keep a length in one bin
        step = max(1, round(float(np.diff(np.histogram_bin_edges(lengths, "auto"))[0])))
        edges = np.arange(min(lengths) - 0.5, max(lengths) + step, step).tolist()
        histogram.hist(lengths, bins=edges, color="tab:gray")
        histogram.set_title(captions["distribution"], fontsize=8)
        histogram.tick_params(labelsize=7)
    return ax


def sentence_lengths(
    source: str | Document | Iterable[int],
    *,
    sents_extractor: SentsExtractor | None = None,
    words_extractor: WordsExtractor | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[int]:
    """
    Extracting the lengths of the sentences in words

    Description:
        The sentences of the document of a text or a Document (to_document)
        with their words (document_words); with an extractor given, a string is
        split into sentences by sents_extractor and every sentence into words by
        words_extractor instead, the other one by default, while a Document
        keeps its sentences.
        Ready lengths (non-negative integers in a sequence or an iterator) are
        used as they are. Sentences without words are skipped

    Arguments:
        source (str|Document|Iterable[int]): Text or Document object or ready
            lengths
        sents_extractor (SentsExtractor): Extractor of the sentences of a string
        words_extractor (WordsExtractor): Extractor of the words of a sentence of a string
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[int]: Lengths of the sentences in order

    Raises:
        SourceTypeError: If the data source or an extractor is set incorrectly (a
            table, a set, a mapping, bytes or an object without a length other than
            an iterator for the lengths, a length that is not an integer)
        SourceError: If a length is negative

    Example:
        >>> from anyts.visualizers import sentence_lengths
        >>> sentence_lengths("The cat sleeps. Does the dog? It eats, she said.")
        [3, 3, 4]
    """
    messages = _messages(messages)
    if sents_extractor is not None and not isinstance(sents_extractor, SentsExtractor):
        raise SourceTypeError(messages["sents_extractor_type"])
    if words_extractor is not None and not isinstance(words_extractor, WordsExtractor):
        raise SourceTypeError(messages["words_extractor_type"])
    if isinstance(source, str) or is_document(source):
        if isinstance(source, str) and (
            sents_extractor is not None or words_extractor is not None
        ):
            sents = (sents_extractor or SentsExtractor()).extract(source)
            words = words_extractor or WordsExtractor()
            lengths = [len(words.extract(sent)) for sent in sents]
        else:
            lengths = _document_lengths(to_document(source, messages=messages))
        return [length for length in lengths if length]
    if isinstance(source, Iterator):
        source = list(source)
    check_sequence(source, "lengths of the sentences", message=messages["source_type"])
    values: list[object] = list(cast("Iterable[object]", source))
    lengths = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, Integral):
            raise SourceTypeError(messages["sentence_lengths"])
        lengths.append(int(value))
    if any(length < 0 for length in lengths):
        raise SourceError(messages["negative_lengths"])
    return lengths


def _document_lengths(document: Document) -> list[int]:
    """Number of the words (has_words) of every sentence of a document"""
    starts = document.sentences.starts
    lengths = [0] * len(starts)
    for token in document.tokens:
        if has_words(token.text):
            lengths[bisect_right(starts, token.start) - 1] += 1
    return lengths
