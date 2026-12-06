from collections import Counter
from collections.abc import Mapping, Sequence
from math import isnan, log, log2, nan, sqrt
from typing import NamedTuple

from ..constants import COLLOCATION_MEASURES
from ..exceptions import ParameterError, SourceError, SourceTypeError
from ..utils import _check_corpus_words, _holds_texts, _messages, _sliceable, check_integer


class Collocation(NamedTuple):
    """
    Collocation - a pair of words with a measure of association

    Attributes:
        left (str): Left word
        right (str): Right word, which occurs within the window after the left one
        freq_left (int): Frequency of the left word
        freq_right (int): Frequency of the right word
        freq_pair (int): Frequency of the co-occurrence
        score (float): Value of the chosen measure
    """

    left: str
    right: str
    freq_left: int
    freq_right: int
    freq_pair: int
    score: float


def collocations(
    words: Sequence[str] | Sequence[Sequence[str]],
    *,
    window: int = 5,
    measure: str = "logdice",
    min_freq: int = 2,
    node: str | None = None,
    top_n: int | None = None,
    side: str | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Collocation]:
    """
    Finding the collocations of a sequence of words

    Description:
        Pairs are ordered: the right word occurs at most window words after
        the left one, each pair of positions counted once; window = 1 gives
        bigrams. The measures divide the pair frequency by the window (Church
        and Hanks 1990, as in NLTK), freq_pair keeps it undivided: with
        window > 1 a pair always side by side gets a logDice of 14 − log2(window).
        Words are compared as they are: case, lemmatization and stop words
        belong to the extraction. A corpus of several texts is a list of their
        lists of words, so that a pair does not run across two texts

    References:
        https://www.sketchengine.eu/wp-content/uploads/ske-statistics.pdf
        https://www.nltk.org/api/nltk.metrics.association.html

    Arguments:
        words (list[str]|list[list[str]]): Words of the text in order, or a list
            of the texts
        window (int): Greatest distance between the words of a pair
        measure (str): Measure of COLLOCATION_MEASURES
        min_freq (int): Minimum frequency of a pair
        node (str): Word whose collocations are needed (left or right); None - every pair
        top_n (int): Number of collocations; None - all of them
        side (str): With a node, its collocates on one side only: "left" before it,
            "right" after it; None - on both
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Collocation]: Collocations by descending measure and frequency of the
            pair, alphabetically when equal

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words) or
            a list of such lists, most words of the text or of one of the texts
            hold a space, or the node is not a string
        SourceError: If there are no words
        ParameterError: If the measure is unknown, the window or top_n is below
            one, min_freq is not an integer, or the side is neither left nor right
            or comes without a node

    Example:
        >>> from anyts.corpus import collocations
        >>> words = "red wine and white wine but red wine".split()
        >>> [(c.left, c.right, c.freq_pair) for c in collocations(words, window=1)]
        [('red', 'wine', 2)]
    """
    messages = _messages(messages)
    if not isinstance(measure, str) or measure not in COLLOCATION_MEASURES:
        raise ParameterError(
            messages["association_measure"].format(
                measure=measure, available=tuple(COLLOCATION_MEASURES)
            )
        )
    check_integer(window, "window", message=messages["integer_param"])
    if window < 1:
        raise ParameterError(messages["positive_param"].format(param="window"))
    if top_n is not None:
        check_integer(top_n, "top_n", message=messages["integer_param"])
    if top_n is not None and top_n < 1:
        raise ParameterError(messages["positive_param"].format(param="top_n"))
    check_integer(min_freq, "min_freq", message=messages["integer_param"])
    if node is not None and not isinstance(node, str):
        raise SourceTypeError(messages["node_type"].format(type=type(node).__name__))
    if side is not None and side not in ("left", "right"):
        raise ParameterError(messages["collocation_side"].format(side=repr(side)))
    if side is not None and node is None:
        raise ParameterError(messages["side_node"])
    _check_corpus_words(words, "words", messages)
    texts = [_sliceable(text) for text in words] if _holds_texts(words) else [_sliceable(words)]
    n_words = sum(len(text) for text in texts)
    if not n_words:
        raise SourceError(messages["no_words"])
    calc = _MEASURES[measure]
    frequencies = Counter(word for text in texts for word in text)
    pairs: Counter[tuple[str, str]] = Counter()
    for text in texts:
        pairs.update(_count_pairs(text, window, node, side))
    found = [
        Collocation(
            left,
            right,
            frequencies[left],
            frequencies[right],
            freq_pair,
            calc(frequencies[left], frequencies[right], freq_pair / window, n_words),
        )
        for (left, right), freq_pair in pairs.items()
        if freq_pair >= min_freq
    ]
    # A score equal to 12 significant digits is a tie that the frequency decides
    found.sort(
        key=lambda collocation: (
            isnan(collocation.score),
            -(0.0 if isnan(collocation.score) else float(f"{collocation.score:.12g}")),
            -collocation.freq_pair,
            collocation.left,
            collocation.right,
        )
    )
    return found[:top_n] if top_n else found


def _count_pairs(
    words: Sequence[str], window: int, node: str | None, side: str | None
) -> Counter[tuple[str, str]]:
    """Pairs of the words within the window; with a node, those around its occurrences on the
    side asked for, a pair of two nodes once"""
    pairs: Counter[tuple[str, str]] = Counter()
    if node is None:
        for index, left in enumerate(words):
            for right in words[index + 1 : index + 1 + window]:
                pairs[left, right] += 1
        return pairs
    for index in (index for index, word in enumerate(words) if word == node):
        if side != "left":
            for right in words[index + 1 : index + 1 + window]:
                pairs[node, right] += 1
        if side != "right":
            for left in words[max(0, index - window) : index]:
                # Without a side the pair of two nodes is counted at the first of them
                if left != node or side == "left":
                    pairs[left, node] += 1
    return pairs


def calc_mi(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing the mutual information MI

    Description:
        log2(f_ab · N / (f_a · f_b)); overrates rare pairs

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text

    Returns:
        float: MI, nan for a pair of zero frequency
    """
    if not freq_ab:
        return nan
    return log2(freq_ab * n / (freq_a * freq_b))


def calc_mi3(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing the cubic mutual information MI³

    Description:
        log2(f_ab³ · N / (f_a · f_b)); unlike MI, favours frequent pairs

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text

    Returns:
        float: MI³, nan for a pair of zero frequency
    """
    if not freq_ab:
        return nan
    return log2(freq_ab**3 * n / (freq_a * freq_b))


def calc_t_score(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing the t-score

    Description:
        (f_ab − f_a · f_b / N) / sqrt(f_ab); favours frequent pairs

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text

    Returns:
        float: t-score, nan for a pair of zero frequency
    """
    if not freq_ab:
        return nan
    return (freq_ab - freq_a * freq_b / n) / sqrt(freq_ab)


def calc_dice(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing the Dice coefficient

    Description:
        2 · f_ab / (f_a + f_b); does not depend on the size of the text

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text (not used)

    Returns:
        float: Dice coefficient
    """
    return 2 * freq_ab / (freq_a + freq_b)


def calc_logdice(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing logDice

    Description:
        14 + log2(2 · f_ab / (f_a + f_b)) by Rychlý (2008); does not depend on
        the size of the text, at most 14, values below zero - a weak link

    References:
        https://www.sketchengine.eu/glossary/logdice/

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text (not used)

    Returns:
        float: logDice, nan for a pair of zero frequency
    """
    if not freq_ab:
        return nan
    return 14 + log2(2 * freq_ab / (freq_a + freq_b))


def calc_log_likelihood(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing the log-likelihood G² of a pair of words

    Description:
        Over the 2×2 contingency table (Dunning 1993): the observed frequencies
        f_ab, f_a − f_ab, f_b − f_ab, N − f_a − f_b + f_ab against the expected
        ones under independence, G² = 2 · Σ O · ln(O / E); negative when the pair
        is rarer than under independence (f_ab < f_a · f_b / N), as in keyness

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text

    Returns:
        float: Signed G², nan if one of the words fills the whole text or a cell
            is negative (a word paired with itself in a window above one)
    """
    if freq_a >= n or freq_b >= n:
        return nan
    observed = (freq_ab, freq_a - freq_ab, freq_b - freq_ab, n - freq_a - freq_b + freq_ab)
    if min(observed) < 0:
        return nan
    expected = (
        freq_a * freq_b / n,
        freq_a * (n - freq_b) / n,
        (n - freq_a) * freq_b / n,
        (n - freq_a) * (n - freq_b) / n,
    )
    value = 2 * sum(o * log(o / e) for o, e in zip(observed, expected, strict=True) if o > 0)
    return -value if freq_ab < expected[0] else value


def calc_npmi(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing the normalized pointwise mutual information NPMI

    Description:
        MI / (−log2(f_ab / N)) by Bouma (2009); lies between −1 and 1, one - the
        words occur only together

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text

    Returns:
        float: NPMI, nan for a pair of zero frequency or a pair as long as the text
    """
    if not freq_ab or freq_ab == n:
        return nan
    return calc_mi(freq_a, freq_b, freq_ab, n) / -log2(freq_ab / n)


def calc_min_sensitivity(freq_a: int, freq_b: int, freq_ab: float, n: int) -> float:
    """
    Computing the minimum sensitivity

    Description:
        min(f_ab / f_a, f_ab / f_b) by Pedersen (1998); lies between 0 and 1

    Arguments:
        freq_a (int): Frequency of the first word
        freq_b (int): Frequency of the second word
        freq_ab (float): Frequency of the pair
        n (int): Number of words of the text (not used)

    Returns:
        float: Minimum sensitivity
    """
    return min(freq_ab / freq_a, freq_ab / freq_b)


_MEASURES = {
    "mi": calc_mi,
    "mi3": calc_mi3,
    "t_score": calc_t_score,
    "dice": calc_dice,
    "logdice": calc_logdice,
    "log_likelihood": calc_log_likelihood,
    "npmi": calc_npmi,
    "min_sensitivity": calc_min_sensitivity,
}
