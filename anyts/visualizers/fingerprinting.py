from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from math import ceil
from typing import TYPE_CHECKING

import numpy as np

from ..constants import VISUALIZER_LABELS
from ..diversity_stats import calc_ttr
from ..exceptions import ParameterError, SourceError, SourceTypeError
from ..utils import (
    _check_word_list,
    _messages,
    check_callable,
    check_integer,
    check_sequence,
    merge_labels,
)
from ._axes import check_axes, check_viz

if TYPE_CHECKING:
    from matplotlib.axes import Axes

# Size of a square and the margin between blocks, in the units of the drawing area
_SQUARE = 15
_MARGIN = 25
# Colour of the empty cells of a block and of the undefined measure
_MISSING_COLOR = "lightgray"


def fingerprinting(
    texts: list[list[str]],
    *,
    segment_len: int = 10,
    metric: Callable[[Sequence[str]], float] | None = None,
    x_size: int = 800,
    y_size: int = 600,
    cmap: str = "viridis",
    ax: Axes | None = None,
    labels: Mapping[str, str] | None = None,
    messages: Mapping[str, str] | None = None,
) -> Axes:
    """
    Visualizing literature fingerprinting

    Description:
        Every text is cut into segments of segment_len words with a sliding
        step of a tenth of a segment, the last one ending with the text, and
        the measure is computed for every segment. A text is a block of
        squares in the order of its segments, row by row, 8 rows high, or a
        single column when it has at most 8 segments; the blocks go left to
        right and wrap downwards. The colour scale runs from the smallest to
        the greatest finite value over all the texts; undefined values (nan)
        and the empty cells of a block are light grey

    References:
        https://www.uni-konstanz.de/mmsp/pubsys/publishedFiles/KeOe07.pdf

    Arguments:
        texts (list[list[str]]): List of lists of words
        segment_len (int): Size of a segment
        metric (callable): Function of a measure of lexical diversity; calc_ttr by default
        x_size (int): Half the width of the drawing area, greater than 25
        y_size (int): Half the height of the drawing area, which grows when the blocks need more
        cmap (str): Colour map
        ax (Axes): Axes for the plot; if not given, a 15×10 figure is created
        labels (dict[str, str]): Labels over VISUALIZER_LABELS["fingerprinting"]
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        Axes: Axes with the fingerprinting

    Raises:
        MissingDependencyError: If matplotlib is not installed (the extra viz)
        SourceTypeError: If the texts are not a list of lists of words or the
            measure is not callable
        SourceError: If there are no texts or a text has no words
        ParameterError: If the size of a segment is not an integer or is below one, the half width
            is not an integer above 25, the half height not an integer above zero, the colour
            map is unknown, the labels are set incorrectly (merge_labels) or ax is not a
            matplotlib Axes (check_axes)
    """
    messages = _messages(messages)
    check_viz("matplotlib", messages)
    import matplotlib.pyplot as plt
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize
    from mpl_toolkits.axes_grid1 import make_axes_locatable

    title = merge_labels(VISUALIZER_LABELS["fingerprinting"], labels, messages=messages)["title"]
    check_sequence(texts, "texts", message=messages["texts_type"])
    for text in texts:
        if not isinstance(text, (list, tuple)):
            raise SourceTypeError(
                messages["text_words"].format(param="texts", type=type(text).__name__)
            )
        _check_word_list(text, "texts", messages, text=True)
    if len(texts) == 0 or any(not text for text in texts):
        raise SourceError(messages["no_words"])
    if metric is not None:
        check_callable(metric, "metric", message=messages["callable_param"])
    check_integer(segment_len, "segment_len", message=messages["integer_param"])
    if segment_len < 1:
        raise ParameterError(messages["positive_param"].format(param="segment_len"))
    check_integer(x_size, "x_size", message=messages["integer_param"])
    check_integer(y_size, "y_size", message=messages["integer_param"])
    if x_size <= _MARGIN or y_size < 1:
        raise ParameterError(messages["drawing_area"].format(margin=_MARGIN))
    measure = metric if metric is not None else calc_ttr
    values = [_segment_values(text, segment_len, measure) for text in texts]
    finite = [value for segments in values for value in segments if np.isfinite(value)]
    norm = Normalize(min(finite), max(finite)) if finite else Normalize(0, 1)
    try:
        colormap = plt.get_cmap(cmap).with_extremes(bad=_MISSING_COLOR)
    except (TypeError, ValueError):
        raise ParameterError(messages["unknown_cmap"].format(cmap=repr(cmap))) from None
    check_axes(ax, messages)
    if ax is None:
        _, ax = plt.subplots(figsize=(15, 10))
    left = -x_size + _MARGIN
    width = 2 * x_size - 2 * _MARGIN
    max_cols = max(1, width // _SQUARE)
    x, top, row_height = left, y_size - _MARGIN, 0
    for segments in values:
        grid = _block(segments, max_cols)
        n_rows, n_cols = grid.shape
        if x > left and x + n_cols * _SQUARE > left + width:
            x, top, row_height = left, top - row_height - _MARGIN, 0
        ax.pcolormesh(
            x + _SQUARE * np.arange(n_cols + 1),
            top - _SQUARE * np.arange(n_rows + 1),
            np.ma.masked_invalid(grid),
            cmap=colormap,
            norm=norm,
        )
        x += n_cols * _SQUARE + _MARGIN
        row_height = max(row_height, n_rows * _SQUARE)
    ax.set_xlim(-x_size, x_size)
    ax.set_ylim(min(-y_size, top - row_height - _MARGIN), y_size)
    ax.set_aspect("equal")
    # The colorbar follows the box of the axes that the equal aspect shrinks
    colorbar_ax = make_axes_locatable(ax).append_axes("right", size="3%", pad=0.1)
    colorbar_ax.set_label("<colorbar>")
    ax.figure.colorbar(ScalarMappable(norm=norm, cmap=colormap), cax=colorbar_ax)
    ax.get_xaxis().set_visible(False)
    ax.get_yaxis().set_visible(False)
    ax.set_title(title)
    return ax


def _segment_values(
    text: Sequence[str], segment_len: int, measure: Callable[[Sequence[str]], float]
) -> list[float]:
    """
    Values of the measure over the sliding segments of a text

    Description:
        Every segment is segment_len words long, so the values are comparable:
        when the step leaves words after the last segment, one more ends with
        the text; a text not longer than a segment is one segment
    """
    if len(text) <= segment_len:
        return [float(measure(text))]
    step = max(1, int(0.1 * segment_len))
    starts = list(range(0, len(text) - segment_len + 1, step))
    if starts[-1] + segment_len < len(text):
        starts.append(len(text) - segment_len)
    return [float(measure(text[start : start + segment_len])) for start in starts]


def _block(values: Sequence[float], max_cols: int) -> np.ndarray:
    """Block of a text: its values row by row, 8 rows or one column, empty cells nan"""
    n_values = len(values)
    n_cols = ceil(n_values / 8)
    n_rows = 8 if n_cols > 1 else n_values
    if n_cols > max_cols:
        n_cols, n_rows = max_cols, ceil(n_values / max_cols)
    grid = np.full(n_rows * n_cols, np.nan)
    grid[:n_values] = values
    return grid.reshape(n_rows, n_cols)
