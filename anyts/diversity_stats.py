from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from functools import partial, wraps
from itertools import islice, pairwise
from math import exp, expm1, inf, log, log2, nan, sqrt
from statistics import pstdev
from typing import Any, ClassVar, NamedTuple, TypeVar, cast

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .constants import (
    BRUNET_W_EXPONENT,
    BURSTINESS_MIN_FREQ,
    DIVERSITY_LOG_BASE,
    DIVERSITY_STATS_DESC,
    HDD_SAMPLE_SIZE,
    MATTR_WINDOW_LEN,
    MESSAGES,
    MTLD_MIN_LEN,
    MTLD_TTR_THRESHOLD,
)
from .exceptions import ParameterError, SourceError, SourceTypeError, UnknownStatError
from .stats import Stats
from .utils import (
    _messages,
    _sliceable,
    check_counts,
    check_integer,
    check_number,
    check_sequence,
    check_words,
    safe_divide,
    safe_mean,
    shannon_entropy,
)

# Block of factor starts and window of offsets in the MA-MTLD and MTLD-W computation
_MTLD_BLOCK_SIZE = 4096
_MTLD_WINDOW_LEN = 32
# Largest ln Z of Orlov's Z before exp overflows a float
_MAX_LOG_Z = 709.0

Calculator = Callable[[Sequence[str]], float]
Function = TypeVar("Function", bound=Callable[..., Any])


def _checks_words(func: Function) -> Function:
    """Checking the words of a function with check_words before calling it"""

    @wraps(func)
    def checked(text: Any, *args: Any, **kwargs: Any) -> Any:
        check_words(text, "text", message=_messages(kwargs.get("messages"))["words_param"])
        return func(_sliceable(text), *args, **kwargs)

    checked.__unchecked__ = func  # type: ignore[attr-defined]
    return cast(Function, checked)


class WindowStats(NamedTuple):
    """
    Result of the windowed computation of a metric

    Attributes:
        mean (float): Mean of the metric over the windows
        std (float): Sample standard deviation over the windows
        lower (float): Lower bound of the confidence interval of the mean
        upper (float): Upper bound of the confidence interval of the mean
        n_windows (int): Number of windows with a defined value of the metric
    """

    mean: float
    std: float
    lower: float
    upper: float
    n_windows: int


def check_params(
    *,
    mattr_window_len: int = MATTR_WINDOW_LEN,
    mtld_threshold: float = MTLD_TTR_THRESHOLD,
    mtld_min_len: int = MTLD_MIN_LEN,
    hdd_sample_size: int = HDD_SAMPLE_SIZE,
    log_base: float = DIVERSITY_LOG_BASE,
    messages: Mapping[str, str] = MESSAGES,
) -> None:
    """
    Checking the parameters of the lexical diversity metrics

    Arguments:
        mattr_window_len (int): Window size for MATTR and segment size for MSTTR
        mtld_threshold (float): TTR threshold for MTLD, MA-MTLD and MTLD-W
        mtld_min_len (int): Minimum factor length for MTLD, MA-MTLD and MTLD-W
        hdd_sample_size (int): Sample size for HD-D
        log_base (float): Logarithm base for the Summer, Maas and Dugast metrics
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Raises:
        ParameterError: If a parameter is not a number of its type or is out of range
    """
    messages = _messages(messages)
    check_integer(mattr_window_len, "mattr_window_len", message=messages["integer_param"])
    if mattr_window_len < 1:
        raise ParameterError(messages["window_len"])
    _check_mtld_params(mtld_threshold, mtld_min_len, messages, ("mtld_threshold", "mtld_min_len"))
    check_integer(hdd_sample_size, "hdd_sample_size", message=messages["integer_param"])
    if hdd_sample_size < 1:
        raise ParameterError(messages["hdd_sample_size"])
    _check_log_base(log_base, messages, "log_base")


def _check_log_base(
    base: float, messages: Mapping[str, str] = MESSAGES, name: str = "base"
) -> None:
    """Checking the logarithm base of the Summer, Maas and Dugast metrics, named as the
    parameter that takes it"""
    check_number(base, name, message=messages["number_param"])
    if not base > 1:
        raise ParameterError(messages["log_base"])


def _check_mtld_params(
    threshold: float,
    min_len: int,
    messages: Mapping[str, str] = MESSAGES,
    names: tuple[str, str] = ("threshold", "min_len"),
) -> None:
    """Checking the TTR threshold and the minimum factor length of MTLD, named as the parameters
    that take them"""
    check_number(threshold, names[0], message=messages["number_param"])
    if not 0 < threshold < 1:
        raise ParameterError(messages["mtld_threshold"])
    check_integer(min_len, names[1], message=messages["integer_param"])
    if min_len < 0:
        raise ParameterError(messages["mtld_min_len"])


class DiversityStats(Stats):
    """
    Class for computing the main lexical diversity metrics of a text

    Description:
        Lexical diversity reflects the richness of the vocabulary of a text of a given
        length. An MTLD factor closes at a TTR not above the threshold
        get_stats, to_dataframe, print_stats and describe come from Stats

    References:
        https://en.wikipedia.org/wiki/Lexical_diversity
        https://en.wikipedia.org/wiki/Diversity_index
        https://core.ac.uk/download/pdf/82620241.pdf

    Example:
        >>> from anyts import DiversityStats
        >>> ds = DiversityStats("a b c d e b c f g h g i g j k".split())
        >>> ds.ttr
        0.7333333333333333
        >>> ds.yule_k
        444.44444444444446
        >>> ds.windowed("ttr", window_len=5)
        WindowStats(mean=0.9333333333333332, std=0.11547005383792512, lower=0.646489818..., upper=1.220176848..., n_windows=3)

    Arguments:
        words (iterable[str]): Words of the text, used as given (a language library
            folds them by fold_form)
        mattr_window_len (int): Window size for MATTR and segment size for MSTTR
        mtld_threshold (float): TTR threshold for MTLD, MA-MTLD and MTLD-W
        mtld_min_len (int): Minimum factor length for MTLD, MA-MTLD and MTLD-W
        hdd_sample_size (int): Sample size for HD-D
        log_base (float): Logarithm base for the Summer, Maas and Dugast metrics

    Attributes:
        words (tuple[str]): Tuple of the words
        mattr_window_len (int): Window size for MATTR and segment size for MSTTR
        mtld_threshold (float): TTR threshold for MTLD, MA-MTLD and MTLD-W
        mtld_min_len (int): Minimum factor length for MTLD, MA-MTLD and MTLD-W
        hdd_sample_size (int): Sample size for HD-D
        log_base (float): Logarithm base for the Summer, Maas and Dugast metrics;
            the five parameters can be changed on the object
        frequency_spectrum (dict[int, int]): Frequency spectrum - the number of lexemes with a given frequency
        ttr (float): Type-Token Ratio (TTR)
        rttr (float): Root Type-Token Ratio (RTTR)
        cttr (float): Corrected Type-Token Ratio (CTTR)
        httr (float): Herdan Type-Token Ratio (HTTR)
        sttr (float): Summer Type-Token Ratio (STTR)
        mttr (float): Maas Type-Token Ratio (MTTR)
        dttr (float): Dugast Type-Token Ratio (DTTR)
        mattr (float): Moving Average Type-Token Ratio (MATTR)
        msttr (float): Mean Segmental Type-Token Ratio (MSTTR)
        mtld (float): Measure of Textual Lexical Diversity (MTLD)
        mamtld (float): Moving Average Measure of Textual Lexical Diversity (MA-MTLD)
        mtldw (float): MTLD with a moving window and text wrap (MTLD-W)
        hdd (float): Hypergeometric Distribution D (HD-D)
        simpson_index (float): Simpson's index (D)
        inverse_simpson_index (float): Inverse Simpson's index (1/D)
        gini_simpson_index (float): Gini-Simpson index (1-D)
        hapax_index (float): Hapax index, a.k.a. Honoré's R
        yule_k (float): Yule's characteristic (Yule's K)
        yule_i (float): Inverse Yule's characteristic (Yule's I)
        herdan_vm (float): Herdan's Vm
        sichel_s (float): Sichel's S
        michea_m (float): Michéa's M
        brunet_w (float): Brunet's W
        dugast_k (float): Dugast's k
        baayen_p (float): Baayen's P
        orlov_z (float): Orlov's Z, a text length in words
        hapax_ratio (float): Share of hapaxes among lexemes
        alpha2 (float): The α₂ exponent
        entropy (float): Shannon entropy in bits
        evenness (float): Evenness - the ratio of entropy to its maximum
        perplexity (float): Perplexity
        zipf_alpha (float): Zipf's law slope
        heaps_beta (float): Heaps' law exponent
        burstiness (float): Mean burstiness of the lexemes of BURSTINESS_MIN_FREQ
            occurrences or more

    Methods:
        windowed: Windowed computation of a metric with the mean and a confidence interval

    Class attributes:
        stats_desc (dict[str, str]): Metrics of get_stats and their descriptions for
            print_stats
        stats_headers (tuple[str, str]): Headers of the columns for print_stats

    Raises:
        SourceTypeError: If the words are a string, a set, an object without a length other
            than an iterator, or not strings
        SourceError: If there are no words
        ParameterError: If the parameters of the metrics are set incorrectly
    """

    stats_desc: ClassVar[Mapping[str, str]] = DIVERSITY_STATS_DESC
    stats_headers: ClassVar[tuple[str, str]] = ("Metric", "Value")
    # The class takes words, which a document of a part does not give
    part_kinds: ClassVar[tuple[str, ...]] = ()

    def __init__(
        self,
        words: Iterable[str],
        *,
        mattr_window_len: int = MATTR_WINDOW_LEN,
        mtld_threshold: float = MTLD_TTR_THRESHOLD,
        mtld_min_len: int = MTLD_MIN_LEN,
        hdd_sample_size: int = HDD_SAMPLE_SIZE,
        log_base: float = DIVERSITY_LOG_BASE,
    ):
        check_params(
            mattr_window_len=mattr_window_len,
            mtld_threshold=mtld_threshold,
            mtld_min_len=mtld_min_len,
            hdd_sample_size=hdd_sample_size,
            log_base=log_base,
            messages=self.messages,
        )
        message = self.messages["words_param"]
        if not isinstance(words, Iterator):
            check_sequence(words, message=message)
        self.words = tuple(words)
        check_words(self.words, message=message)
        if not self.words:
            raise SourceError(self.messages["no_words"])
        self.mattr_window_len = mattr_window_len
        self.mtld_threshold = mtld_threshold
        self.mtld_min_len = mtld_min_len
        self.hdd_sample_size = hdd_sample_size
        self.log_base = log_base

    @property
    def _calculators(self) -> dict[str, Calculator]:
        """Functions of the metrics with the current parameters of the object"""
        return {
            "ttr": calc_ttr,
            "rttr": calc_rttr,
            "cttr": calc_cttr,
            "httr": calc_httr,
            "sttr": partial(calc_sttr, base=self.log_base),
            "mttr": partial(calc_mttr, base=self.log_base),
            "dttr": partial(calc_dttr, base=self.log_base),
            "mattr": partial(calc_mattr, window_len=self.mattr_window_len),
            "msttr": partial(calc_msttr, segment_len=self.mattr_window_len),
            "mtld": partial(calc_mtld, min_len=self.mtld_min_len, threshold=self.mtld_threshold),
            "mamtld": partial(
                calc_mamtld, min_len=self.mtld_min_len, threshold=self.mtld_threshold
            ),
            "mtldw": partial(calc_mtldw, min_len=self.mtld_min_len, threshold=self.mtld_threshold),
            "hdd": partial(calc_hdd, sample_size=self.hdd_sample_size),
            "simpson_index": calc_simpson_index,
            "inverse_simpson_index": calc_inverse_simpson_index,
            "gini_simpson_index": calc_gini_simpson_index,
            "hapax_index": calc_hapax_index,
            "yule_k": calc_yule_k,
            "yule_i": calc_yule_i,
            "herdan_vm": calc_herdan_vm,
            "sichel_s": calc_sichel_s,
            "michea_m": calc_michea_m,
            "brunet_w": calc_brunet_w,
            "dugast_k": partial(calc_dugast_k, base=self.log_base),
            "baayen_p": calc_baayen_p,
            "orlov_z": calc_orlov_z,
            "hapax_ratio": calc_hapax_ratio,
            "alpha2": calc_alpha2,
            "entropy": calc_entropy,
            "evenness": calc_evenness,
            "perplexity": calc_perplexity,
            "zipf_alpha": calc_zipf_alpha,
            "heaps_beta": calc_heaps_beta,
            "burstiness": calc_burstiness,
        }

    def _calc(self, stat: str) -> float:
        return _unchecked(self._calculators[stat])(self.words)

    @property
    def frequency_spectrum(self) -> dict[int, int]:
        return _unchecked(calc_frequency_spectrum)(self.words)

    @property
    def ttr(self) -> float:
        return self._calc("ttr")

    @property
    def rttr(self) -> float:
        return self._calc("rttr")

    @property
    def cttr(self) -> float:
        return self._calc("cttr")

    @property
    def httr(self) -> float:
        return self._calc("httr")

    @property
    def sttr(self) -> float:
        return self._calc("sttr")

    @property
    def mttr(self) -> float:
        return self._calc("mttr")

    @property
    def dttr(self) -> float:
        return self._calc("dttr")

    @property
    def mattr(self) -> float:
        return self._calc("mattr")

    @property
    def msttr(self) -> float:
        return self._calc("msttr")

    @property
    def mtld(self) -> float:
        return self._calc("mtld")

    @property
    def mamtld(self) -> float:
        return self._calc("mamtld")

    @property
    def mtldw(self) -> float:
        return self._calc("mtldw")

    @property
    def hdd(self) -> float:
        return self._calc("hdd")

    @property
    def simpson_index(self) -> float:
        return self._calc("simpson_index")

    @property
    def inverse_simpson_index(self) -> float:
        return self._calc("inverse_simpson_index")

    @property
    def gini_simpson_index(self) -> float:
        return self._calc("gini_simpson_index")

    @property
    def hapax_index(self) -> float:
        return self._calc("hapax_index")

    @property
    def yule_k(self) -> float:
        return self._calc("yule_k")

    @property
    def yule_i(self) -> float:
        return self._calc("yule_i")

    @property
    def herdan_vm(self) -> float:
        return self._calc("herdan_vm")

    @property
    def sichel_s(self) -> float:
        return self._calc("sichel_s")

    @property
    def michea_m(self) -> float:
        return self._calc("michea_m")

    @property
    def brunet_w(self) -> float:
        return self._calc("brunet_w")

    @property
    def dugast_k(self) -> float:
        return self._calc("dugast_k")

    @property
    def baayen_p(self) -> float:
        return self._calc("baayen_p")

    @property
    def orlov_z(self) -> float:
        return self._calc("orlov_z")

    @property
    def hapax_ratio(self) -> float:
        return self._calc("hapax_ratio")

    @property
    def alpha2(self) -> float:
        return self._calc("alpha2")

    @property
    def entropy(self) -> float:
        return self._calc("entropy")

    @property
    def evenness(self) -> float:
        return self._calc("evenness")

    @property
    def perplexity(self) -> float:
        return self._calc("perplexity")

    @property
    def zipf_alpha(self) -> float:
        return self._calc("zipf_alpha")

    @property
    def heaps_beta(self) -> float:
        return self._calc("heaps_beta")

    @property
    def burstiness(self) -> float:
        return self._calc("burstiness")

    def windowed(
        self,
        stat: str,
        *,
        window_len: int = 100,
        step: int | None = None,
        confidence: float = 0.95,
    ) -> WindowStats:
        """
        Windowed computation of a metric with the mean and a confidence interval

        Description:
            Computed by calc_windowed with the current parameters of the object

        Arguments:
            stat (str): Name of the metric from get_stats
            window_len (int): Window size
            step (int): Window step, by default equal to the window size (windows do not overlap)
            confidence (float): Confidence level

        Returns:
            WindowStats: Mean, standard deviation, bounds of the interval and number of windows

        Raises:
            UnknownStatError: If the metric is unknown
            ParameterError: If the window size, the step or the confidence level are set incorrectly
        """
        calculators = self._calculators
        if not isinstance(stat, str) or stat not in calculators:
            raise UnknownStatError(
                self.messages["unknown_stat"].format(stat=stat, stats=tuple(calculators))
            )
        return calc_windowed(
            self.words,
            calculators[stat],
            window_len=window_len,
            step=step,
            confidence=confidence,
            messages=self.messages,
        )


def _unchecked(func: Function) -> Function:
    """The function without the check of its words, for words already checked"""
    if isinstance(func, partial):
        return cast(Function, partial(_unchecked(func.func), *func.args, **func.keywords))
    return cast(Function, getattr(func, "__unchecked__", func))


@_checks_words
def calc_frequency_spectrum(
    text: Sequence[str], *, messages: Mapping[str, str] | None = None
) -> dict[int, int]:
    """
    Computing the frequency spectrum

    Description:
        The number of lexemes V_i that occur in the text exactly i times

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        dict[int, int]: Number of lexemes by frequency

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    return dict(sorted(Counter(Counter(text).values()).items()))


@_checks_words
def calc_ttr(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the Type-Token Ratio (TTR)

    Description:
        The number of lexemes divided by the number of words; strongly depends
        on text length

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    n_lexemes = len(set(text))
    return safe_divide(n_lexemes, n_words)


@_checks_words
def calc_rttr(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the Root Type-Token Ratio (RTTR)

    Description:
        A modification of TTR (Guiraud, 1960)

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    n_lexemes = len(set(text))
    return safe_divide(n_lexemes, sqrt(n_words))


@_checks_words
def calc_cttr(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the Corrected Type-Token Ratio (CTTR)

    Description:
        A modification of TTR (Carroll, 1964)

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    n_lexemes = len(set(text))
    return safe_divide(n_lexemes, sqrt(2 * n_words))


@_checks_words
def calc_httr(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the Herdan Type-Token Ratio (HTTR)

    Description:
        A logarithmic modification of TTR (Herdan, 1960)
        The ratio of logarithms does not depend on the base

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric, 0 for an empty text

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    if not n_words:
        return 0
    n_lexemes = len(set(text))
    return safe_divide(log(n_lexemes), log(n_words))


@_checks_words
def calc_sttr(
    text: Sequence[str],
    *,
    base: float = DIVERSITY_LOG_BASE,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Summer Type-Token Ratio (STTR)

    Description:
        A logarithmic modification of TTR (Summer, 1966)
        The value depends on the logarithm base, 10 by default

    Arguments:
        text (list[str]): List of words
        base (float): Logarithm base
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric, 0 for an empty text, nan for a text of one
            lexeme or of no more words than the logarithm base

    Raises:
        ParameterError: If the logarithm base is not greater than 1
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    _check_log_base(base, _messages(messages))
    n_words = len(text)
    if not n_words:
        return 0
    n_lexemes = len(set(text))
    if n_lexemes == 1 or log(n_words, base) <= 1:
        return nan
    return log(log(n_lexemes, base), base) / log(log(n_words, base), base)


@_checks_words
def calc_mttr(
    text: Sequence[str],
    *,
    base: float = DIVERSITY_LOG_BASE,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Maas Type-Token Ratio (MTTR)

    Description:
        A logarithmic modification of TTR (Maas, 1972)
        The value depends on the logarithm base, 10 by default

    Arguments:
        text (list[str]): List of words
        base (float): Logarithm base
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric, 0 for an empty text

    Raises:
        ParameterError: If the logarithm base is not greater than 1
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    _check_log_base(base, _messages(messages))
    n_words = len(text)
    if not n_words:
        return 0
    n_lexemes = len(set(text))
    log_words = log(n_words, base)
    return safe_divide(log_words - log(n_lexemes, base), log_words**2)


@_checks_words
def calc_dttr(
    text: Sequence[str],
    *,
    base: float = DIVERSITY_LOG_BASE,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Dugast Type-Token Ratio (DTTR)

    Description:
        A logarithmic modification of TTR (Dugast, 1978), a.k.a. Dugast's U,
        the reciprocal of the Maas metric
        The value depends on the logarithm base, 10 by default

    Arguments:
        text (list[str]): List of words
        base (float): Logarithm base
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric, 0 for an empty text, inf for a text without
            repeated words

    Raises:
        ParameterError: If the logarithm base is not greater than 1
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    _check_log_base(base, _messages(messages))
    n_words = len(text)
    if not n_words:
        return 0
    n_lexemes = len(set(text))
    log_words = log(n_words, base)
    return safe_divide(log_words**2, log_words - log(n_lexemes, base), default=inf)


@_checks_words
def calc_mattr(
    text: Sequence[str],
    *,
    window_len: int = MATTR_WINDOW_LEN,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Moving Average Type-Token Ratio (MATTR)

    Description:
        A moving-average modification of TTR (Covington & McFall, 2010)
        For texts shorter than the window the TTR of the whole text is returned

    Arguments:
        text (list[str]): List of words
        window_len (int): Window size
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric

    Raises:
        ParameterError: If the window size is less than one
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    messages = _messages(messages)
    check_integer(window_len, "window_len", message=messages["integer_param"])
    if window_len < 1:
        raise ParameterError(messages["window_len"])
    n_words = len(text)
    if n_words < (window_len + 1):
        return _unchecked(calc_ttr)(text)
    counts = Counter(islice(text, window_len))
    window_ttr = len(counts) / window_len
    # By position, whatever the index of the sequence
    for incoming, outgoing in zip(islice(text, window_len, None), text, strict=False):
        counts[incoming] += 1
        counts[outgoing] -= 1
        if not counts[outgoing]:
            del counts[outgoing]
        window_ttr += len(counts) / window_len
    return window_ttr / (n_words - window_len + 1)


@_checks_words
def calc_msttr(
    text: Sequence[str],
    *,
    segment_len: int = MATTR_WINDOW_LEN,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Mean Segmental Type-Token Ratio (MSTTR)

    Description:
        A segmentation-based modification of TTR (Johnson, 1944)
        For texts shorter than the segment the TTR of the whole text is returned,
        an incomplete last segment is dropped

    Arguments:
        text (list[str]): List of words
        segment_len (int): Segment size
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric

    Raises:
        ParameterError: If the segment size is less than one
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    messages = _messages(messages)
    check_integer(segment_len, "segment_len", message=messages["integer_param"])
    if segment_len < 1:
        raise ParameterError(messages["positive_param"].format(param="segment_len"))
    n_words = len(text)
    if n_words < (segment_len + 1):
        return _unchecked(calc_ttr)(text)
    segments = [text[start : start + segment_len] for start in range(0, n_words, segment_len)]
    segments = [segment for segment in segments if len(segment) == segment_len]
    ttr = _unchecked(calc_ttr)
    return sum(ttr(segment) for segment in segments) / len(segments)


@_checks_words
def calc_mtld(
    text: Sequence[str],
    *,
    min_len: int = MTLD_MIN_LEN,
    threshold: float = MTLD_TTR_THRESHOLD,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Measure of Textual Lexical Diversity (MTLD)

    Description:
        A modification of MSTTR (McCarthy, 2005): the number of words divided by
        the number of factors - stretches on which TTR drops to the threshold
        (TTR <= threshold); an incomplete last factor counts in proportion to how
        close its TTR came to the threshold
        The value is the mean of a forward and a backward pass (McCarthy & Jarvis, 2010)
        The minimum factor length is non-standard, min_len=0 disables it
        Infinity if no factor completes and TTR never drops below 1

    Arguments:
        text (list[str]): List of words
        min_len (int): Minimum factor length
        threshold (float): TTR threshold for completing a factor
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric

    Raises:
        ParameterError: If the TTR threshold is outside the interval (0, 1)
            or the minimum factor length is negative
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    _check_mtld_params(threshold, min_len, _messages(messages))
    n_words = len(text)
    forward = safe_divide(n_words, _count_mtld_factors(text, threshold, min_len), default=inf)
    backward = safe_divide(
        n_words, _count_mtld_factors(text[::-1], threshold, min_len), default=inf
    )
    return (forward + backward) / 2


def _count_mtld_factors(text: Sequence[str], threshold: float, min_len: int) -> float:
    """Counting the MTLD factors in one pass over the text"""
    factors = 0.0
    counts: Counter[str] = Counter()
    factor_len = 0
    for word in text:
        counts[word] += 1
        factor_len += 1
        if len(counts) / factor_len <= threshold and factor_len >= min_len:
            factors += 1
            counts.clear()
            factor_len = 0
    if factor_len:
        ttr = len(counts) / factor_len
        factors += min(1.0, (1 - ttr) / (1 - threshold))
    return factors


@_checks_words
def calc_mamtld(
    text: Sequence[str],
    *,
    min_len: int = MTLD_MIN_LEN,
    threshold: float = MTLD_TTR_THRESHOLD,
    step: int = 1,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Moving Average Measure of Textual Lexical Diversity (MA-MTLD)

    Description:
        A moving-window modification of MTLD after MTLD-MA of koRpus: a factor
        starts at every position of the text, the value is the mean length of the
        completed factors over a forward and a backward pass; factors close as in
        calc_mtld, incomplete ones are ignored. koRpus makes the forward pass only,
        closes a factor at TTR strictly below the threshold and drops factors
        shorter than the minimum. With a step k a factor starts at every k-th
        position from either end (MTLDMA.steps of koRpus)

    Arguments:
        text (list[str]): List of words
        min_len (int): Minimum factor length
        threshold (float): TTR threshold for completing a factor
        step (int): Distance between the starts of the factors
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric, nan if no factor completes

    Raises:
        ParameterError: If the TTR threshold is outside the interval (0, 1),
            the minimum factor length is negative or the step is not an integer
            greater than 0
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    messages = _messages(messages)
    _check_mtld_params(threshold, min_len, messages)
    check_integer(step, "step", message=messages["integer_param"])
    if step < 1:
        raise ParameterError(messages["positive_param"].format(param="step"))
    lengths = _mtld_factor_lengths(text, threshold, min_len, wrap=False, step=step)
    lengths += _mtld_factor_lengths(text[::-1], threshold, min_len, wrap=False, step=step)
    return safe_divide(sum(lengths), len(lengths), default=nan)


def _mtld_factor_lengths(
    text: Sequence[str], threshold: float, min_len: int, wrap: bool, step: int = 1
) -> list[int]:
    """
    Lengths of the first MTLD factors starting at every step-th position of the text

    Description:
        The number of lexemes on the stretch [start, pos] is the number of its
        positions whose previous occurrence of the word lies before start; the
        starts go in blocks over windows of _MTLD_WINDOW_LEN offsets, the threshold
        is compared in integers through _max_types. A factor of length L closes
        only with at least L − max_types[L] repeated words, so the repeats after
        a start bound its factor: those of the rest of the text, or of the whole
        text with wrap
    """
    n_words = len(text)
    if not n_words:
        return []
    previous = _previous_positions(text, wrap)
    padded = np.concatenate([previous, np.full(_MTLD_WINDOW_LEN, previous.size)])
    windows = sliding_window_view(padded, _MTLD_WINDOW_LEN)
    max_types = _max_types(threshold, n_words + _MTLD_WINDOW_LEN)
    # Number of the factor lengths that need at most so many repeats
    fits = np.cumsum(np.bincount(np.arange(1, max_types.size) - max_types[1:]))
    if wrap:
        repeats = np.full(n_words, n_words - np.count_nonzero(previous[:n_words] < 0))
    else:
        repeated = np.bincount(previous[previous >= 0], minlength=n_words)
        repeats = np.cumsum(repeated[::-1])[::-1]
    reach = fits[np.minimum(repeats, fits.size - 1)]
    lengths = np.zeros(n_words, dtype=np.int64)
    for block_start in range(0, n_words, _MTLD_BLOCK_SIZE * step):
        pending = np.arange(block_start, min(block_start + _MTLD_BLOCK_SIZE * step, n_words), step)
        limits = np.minimum(reach[pending], n_words if wrap else n_words - pending)
        reachable = limits >= max(min_len, 1)
        pending = pending[reachable]
        limits = limits[reachable]
        counts = np.zeros(pending.size, dtype=np.int32)
        offset = 0
        while pending.size:
            types = np.cumsum(windows[pending + offset] < pending[:, None], axis=1, dtype=np.int32)
            types += counts[:, None]
            factor_lens = offset + np.arange(1, _MTLD_WINDOW_LEN + 1)
            closed = types <= max_types[factor_lens]
            if min_len > offset + 1:
                closed[:, : min_len - offset - 1] = False
            if offset + _MTLD_WINDOW_LEN > limits.min():
                closed &= factor_lens[None, :] <= limits[:, None]
            hit = closed.any(axis=1)
            lengths[pending[hit]] = factor_lens[closed[hit].argmax(axis=1)]
            remaining = ~hit & (offset + _MTLD_WINDOW_LEN < limits)
            pending = pending[remaining]
            limits = limits[remaining]
            counts = types[remaining, -1]
            offset += _MTLD_WINDOW_LEN
    starts = lengths[::step]
    return [int(length) for length in starts[starts > 0]]


def _previous_positions(text: Sequence[str], wrap: bool) -> np.ndarray:
    """Position of the previous occurrence of the word for every position of the text (-1 without one)"""
    ids: dict[str, int] = {}
    codes = np.fromiter(
        (ids.setdefault(word, len(ids)) for word in text), dtype=np.int64, count=len(text)
    )
    if wrap:
        codes = np.concatenate([codes, codes])
    order = np.argsort(codes, kind="stable")
    previous = np.full(codes.size, -1, dtype=np.int64)
    same = codes[order[1:]] == codes[order[:-1]]
    previous[order[1:][same]] = order[:-1][same]
    return previous


def _max_types(threshold: float, max_len: int) -> np.ndarray:
    """The largest number of lexemes at which the TTR of a factor of each length is not above the threshold"""
    lengths = np.arange(1, max_len + 1)
    allowed = np.floor(threshold * lengths).astype(np.int64)
    while np.any(higher := (allowed + 1) / lengths <= threshold):
        allowed[higher] += 1
    while np.any(lower := allowed / lengths > threshold):
        allowed[lower] -= 1
    return np.concatenate([[-1], allowed])


@_checks_words
def calc_mtldw(
    text: Sequence[str],
    *,
    min_len: int = MTLD_MIN_LEN,
    threshold: float = MTLD_TTR_THRESHOLD,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing MTLD with a moving window and text wrap (MTLD-W)

    Description:
        A modification of MA-MTLD (mtld_ma_wrap of lexical-diversity): factors not
        completed by the end of the text continue from its beginning, so all factors
        get equal weight; factors close as in calc_mtld
        Unstable on texts shorter than 100 words

    Arguments:
        text (list[str]): List of words
        min_len (int): Minimum factor length
        threshold (float): TTR threshold for completing a factor
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric, nan if no factor completes

    Raises:
        ParameterError: If the TTR threshold is outside the interval (0, 1)
            or the minimum factor length is negative
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    _check_mtld_params(threshold, min_len, _messages(messages))
    lengths = _mtld_factor_lengths(text, threshold, min_len, wrap=True)
    return safe_divide(sum(lengths), len(lengths), default=nan)


@_checks_words
def calc_hdd(
    text: Sequence[str],
    *,
    sample_size: int = HDD_SAMPLE_SIZE,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the Hypergeometric Distribution D (HD-D)

    Description:
        An alternative to vocd-D (McCarthy & Jarvis, 2010): the expected TTR of a
        random sample of sample_size words of the text, computed exactly from the
        hypergeometric distribution, without drawing samples

    Arguments:
        text (list[str]): List of words
        sample_size (int): Sample size in words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the metric, nan for texts shorter than 50 words or the sample size

    Raises:
        ParameterError: If the sample size is less than one
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    messages = _messages(messages)
    check_integer(sample_size, "sample_size", message=messages["integer_param"])
    if sample_size < 1:
        raise ParameterError(messages["hdd_sample_size"])
    n_words = len(text)
    if n_words < 50 or n_words < sample_size:
        return nan
    from scipy.special import gammaln

    frequencies = np.fromiter(Counter(text).values(), dtype=np.int64)
    # probability that a lexeme is absent from the sample, in logarithms: C(N, k) overflows
    absent = np.exp(
        gammaln(n_words - frequencies + 1)
        - gammaln(np.maximum(n_words - frequencies - sample_size, 0) + 1)
        - gammaln(n_words + 1)
        + gammaln(n_words - sample_size + 1)
    )
    absent[n_words - frequencies < sample_size] = 0.0
    return float(np.sum(1.0 - absent) / sample_size)


@_checks_words
def calc_simpson_index(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing Simpson's index (D)

    Description:
        D = Σ n·(n-1) / N·(N-1), without replacement. The lower the value, the
        richer the vocabulary

    References:
        https://en.wikipedia.org/wiki/Diversity_index#Simpson_index

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the index, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    if n_words < 2:
        return nan
    num = sum(freq * (freq - 1) for freq in Counter(text).values())
    return num / (n_words * (n_words - 1))


@_checks_words
def calc_inverse_simpson_index(
    text: Sequence[str], *, messages: Mapping[str, str] | None = None
) -> float:
    """
    Computing the inverse Simpson's index (1/D)

    Description:
        An estimate of the Hill number of order two from pairs drawn without
        replacement; the higher the value, the richer the vocabulary. Infinity
        if all words are unique

    References:
        https://en.wikipedia.org/wiki/Diversity_index#Inverse_Simpson_index

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the index, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    return safe_divide(1, _unchecked(calc_simpson_index)(text), default=inf)


@_checks_words
def calc_gini_simpson_index(
    text: Sequence[str], *, messages: Mapping[str, str] | None = None
) -> float:
    """
    Computing the Gini-Simpson index (1-D)

    Description:
        The probability that two randomly chosen words of the text are different;
        the higher the value, the richer the vocabulary

    References:
        https://en.wikipedia.org/wiki/Diversity_index#Gini–Simpson_index

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the index, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    return 1 - _unchecked(calc_simpson_index)(text)


@_checks_words
def calc_hapax_index(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the hapax index (Honoré's R)

    Description:
        Honoré's measure (1979): R = 100 · ln N / (1 - V1/V), where N is the number
        of words, V the number of lexemes, V1 the number of hapaxes (words that occur
        once); infinity if all words of the text are hapaxes

    References:
        https://en.wikipedia.org/wiki/Hapax_legomenon

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the index, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    if n_words < 2:
        return nan
    n_lexemes = len(set(text))
    num = 100 * log(n_words)
    hapaxes = _unchecked(calc_frequency_spectrum)(text).get(1, 0)
    den = 1 - (safe_divide(hapaxes, n_lexemes))
    return safe_divide(num, den, default=inf)


@_checks_words
def calc_yule_k(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing Yule's characteristic (Yule's K)

    Description:
        K = 10⁴ · (Σ i²·V_i - N) / N², where V_i is the number of lexemes with frequency i (Yule, 1944)
        Theoretically independent of text length (Tweedie & Baayen, 1998)
        The lower the value, the richer the vocabulary; K ≈ 10⁴ · D (Simpson's index)

    References:
        https://link.springer.com/content/pdf/10.1007/s10579-005-8622-8.pdf

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the characteristic, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    if n_words < 2:
        return nan
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    sum_squares = sum(freq**2 * count for freq, count in spectrum.items())
    return 1e4 * (sum_squares - n_words) / n_words**2


@_checks_words
def calc_yule_i(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the inverse Yule's characteristic (Yule's I)

    Description:
        I = V² / (Σ i²·V_i - V), where V is the number of lexemes, V_i the number of lexemes with frequency i
        The reciprocal of the characteristic K; the higher the value, the richer the vocabulary
        Infinity if all words are unique

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the characteristic, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    if len(text) < 2:
        return nan
    n_lexemes = len(set(text))
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    sum_squares = sum(freq**2 * count for freq, count in spectrum.items())
    return safe_divide(n_lexemes**2, sum_squares - n_lexemes, default=inf)


@_checks_words
def calc_herdan_vm(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing Herdan's measure (Herdan's Vm)

    Description:
        Vm = sqrt(Σ V_i · (i/N)² - 1/V), where N is the number of words, V the number
        of lexemes, V_i the number of lexemes with frequency i (Herdan, 1955)
        Theoretically independent of text length, the lower the value, the richer the vocabulary

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the measure, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    if n_words < 2:
        return nan
    n_lexemes = len(set(text))
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    sum_probs = sum(count * (freq / n_words) ** 2 for freq, count in spectrum.items())
    return sqrt(max(sum_probs - 1 / n_lexemes, 0))


@_checks_words
def calc_sichel_s(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing Sichel's measure (Sichel's S)

    Description:
        S = V2 / V - the share of dis legomena, lexemes with frequency 2, among all lexemes (Sichel, 1975)
        Stable across texts of different lengths

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the measure

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    return safe_divide(spectrum.get(2, 0), len(set(text)))


@_checks_words
def calc_michea_m(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing Michéa's measure (Michéa's M)

    Description:
        M = V / V2 - the reciprocal of Sichel's measure (Michéa, 1969)
        If the text has no dis legomena, the value is infinity

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the measure

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    return safe_divide(len(set(text)), spectrum.get(2, 0), default=inf)


@_checks_words
def calc_brunet_w(
    text: Sequence[str], *, a: float = BRUNET_W_EXPONENT, messages: Mapping[str, str] | None = None
) -> float:
    """
    Computing Brunet's measure (Brunet's W)

    Description:
        W = N ^ (V ^ -a), where N is the number of words, V the number of lexemes, a = 0.172 (Brunet, 1978)
        Values for texts usually lie within 10-20, the lower the value, the richer the vocabulary

    Arguments:
        text (list[str]): List of words
        a (float): Exponent
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the measure

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
        ParameterError: If the exponent is not a finite number
    """
    check_number(a, "a", message=_messages(messages)["number_param"])
    n_words = len(text)
    n_lexemes = len(set(text))
    if not n_words:
        return nan
    return float(n_words ** (n_lexemes ** -float(a)))


@_checks_words
def calc_dugast_k(
    text: Sequence[str],
    *,
    base: float = DIVERSITY_LOG_BASE,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing Dugast's measure (Dugast's k)

    Description:
        k = log V / log log N, where N is the number of words, V the number of lexemes (Dugast, 1979)
        The value depends on the logarithm base, 10 by default

    Arguments:
        text (list[str]): List of words
        base (float): Logarithm base
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the measure, nan for texts no longer than the logarithm
            base (log N <= 1)

    Raises:
        ParameterError: If the logarithm base is not greater than 1
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    _check_log_base(base, _messages(messages))
    n_words = len(text)
    n_lexemes = len(set(text))
    if not n_words or log(n_words, base) <= 1:
        return nan
    return log(n_lexemes, base) / log(log(n_words, base), base)


@_checks_words
def calc_baayen_p(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing Baayen's measure (Baayen's P)

    Description:
        P = V1 / N - the share of hapaxes among all words of the text (Baayen, 1991)
        Equals the slope of the vocabulary growth curve at the end of the text:
        the probability that the next word is new

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the measure

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    return safe_divide(spectrum.get(1, 0), len(text))


@_checks_words
def calc_orlov_z(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing Orlov's Z

    Description:
        The text length at which the law of Zipf fits the vocabulary best
        (Orlov 1983): the solution Z of
        V = Z / ln(pZ) · N / (N − Z) · ln(N / Z)
        for N words, V lexemes and the share p of the most frequent one. The
        right side has a minimum over Z, and Z is the solution above it; it is
        nan when a Z ten times larger would add less than one lexeme, since the
        vocabulary does not determine it. On a text shorter than about ten
        thousand words Z is unstable and grows with the length, and its values
        span orders of magnitude

    References:
        https://doi.org/10.1023/A:1001749303137 (Tweedie and Baayen 1998)

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the measure in words; nan when V lies at or below the minimum
            of the right side or the vocabulary does not determine Z

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)

    Example:
        >>> from anyts.diversity_stats import calc_orlov_z
        >>> round(calc_orlov_z("the cat saw the dog and the dog saw a bird near the old tree".split()))
        60
    """
    n_words = len(text)
    counts = Counter(text)
    n_lexemes = len(counts)
    if n_lexemes == n_words:
        return nan
    from scipy.optimize import brentq, minimize_scalar

    share = max(counts.values()) / n_words
    # Over u = ln Z the right side is defined above u = -ln p and tends to N at infinity
    low = -log(share)
    expected = partial(_orlov_vocabulary, n_words=n_words, share=share)
    bound = log(n_words) + 50.0
    lowest = minimize_scalar(expected, bounds=(low + 1e-9, bound), method="bounded")
    if n_lexemes <= lowest.fun:
        return nan
    high = bound
    while expected(high) <= n_lexemes:
        if high >= _MAX_LOG_Z:
            return nan
        high = min(2 * high, _MAX_LOG_Z)
    root = brentq(lambda u: expected(u) - n_lexemes, lowest.x, high, xtol=1e-12)
    return exp(root) if expected(root + log(10)) >= n_lexemes + 1 else nan


def _orlov_vocabulary(u: float, n_words: int, share: float) -> float:
    """Number of lexemes Orlov's model expects for Z = e^u, without the singularity at Z = N"""
    v = u - log(n_words)
    growth = v / -expm1(-v) if v else 1.0
    return n_words * growth / (log(share) + u)


@_checks_words
def calc_hapax_ratio(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the hapax ratio

    Description:
        V1 / V - the share of hapaxes among all lexemes of the text

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the ratio

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    return safe_divide(spectrum.get(1, 0), len(set(text)))


@_checks_words
def calc_alpha2(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the α₂ exponent

    Description:
        α₂ = 1 - 2·V2 / V1, where V1 is the number of hapaxes, V2 the number of dis legomena
        An estimate of the Zipf-Mandelbrot parameter from the lower part of the frequency spectrum (Evert, 2004)

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the exponent, nan if the text has no hapaxes

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    spectrum = _unchecked(calc_frequency_spectrum)(text)
    hapaxes = spectrum.get(1, 0)
    if not hapaxes:
        return nan
    return 1 - 2 * spectrum.get(2, 0) / hapaxes


@_checks_words
def calc_entropy(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the Shannon entropy

    Description:
        H = -Σ p_k · log₂ p_k, where p_k is the relative frequency of a lexeme
        In bits; the higher the value, the richer the vocabulary

    References:
        https://en.wikipedia.org/wiki/Diversity_index#Shannon_index

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the entropy

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    return shannon_entropy(Counter(text))


@_checks_words
def calc_evenness(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing evenness

    Description:
        H / log₂ V - the ratio of the Shannon entropy to its maximum for the given
        number of lexemes (Pielou's evenness), lies between 0 and 1

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the evenness, nan for texts of a single lexeme

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_lexemes = len(set(text))
    if n_lexemes < 2:
        return nan
    return _unchecked(calc_entropy)(text) / log2(n_lexemes)


@_checks_words
def calc_perplexity(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing perplexity

    Description:
        2^H, where H is the Shannon entropy in bits; the Hill number of order one,
        the effective number of lexemes of the text

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the perplexity

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    return float(2 ** _unchecked(calc_entropy)(text))


@_checks_words
def calc_zipf_alpha(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the slope of Zipf's law

    Description:
        The exponent α of the law f(r) ∝ r^(-α), where r is the frequency rank of a lexeme
        Estimated by linear regression of log frequency on log rank, which is biased
        For natural texts α is close to 1

    References:
        https://en.wikipedia.org/wiki/Zipf's_law

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the exponent, nan for texts of a single lexeme

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    frequencies = sorted(Counter(text).values(), reverse=True)
    if len(frequencies) < 2:
        return nan
    ranks = np.arange(1, len(frequencies) + 1)
    slope = np.polyfit(np.log(ranks), np.log(frequencies), 1)[0]
    return float(-slope) or 0.0


class ZipfMandelbrot(NamedTuple):
    """
    Parameters of the Zipf-Mandelbrot law f(r) = C / (r + q)^s

    Attributes:
        c (float): Scale C
        q (float): Rank shift q
        s (float): Exponent s
        r2 (float): Coefficient of determination of the fit in logarithmic coordinates
    """

    c: float
    q: float
    s: float
    r2: float


def fit_zipf_mandelbrot(
    text: Sequence[str] | Mapping[str, int], *, messages: Mapping[str, str] | None = None
) -> ZipfMandelbrot:
    """
    Fitting the Zipf-Mandelbrot law to the frequency distribution

    Description:
        The law f(r) = C / (r + q)^s, where r is the frequency rank of a lexeme; with q = 0
        it is Zipf's law with exponent s, the shift q flattens the curve on the most
        frequent words
        Fitted by least squares in logarithmic coordinates with q ≥ 0 and s ≥ 0

    References:
        https://en.wikipedia.org/wiki/Zipf–Mandelbrot_law

    Arguments:
        text (list[str]|Counter): List of words or frequency counter
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        ZipfMandelbrot: Parameters of the law, nan for texts of fewer than three lexemes,
            with identical frequencies of all lexemes or if the fit diverges

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
            or the counter fails check_counts
    """
    messages = _messages(messages)
    if isinstance(text, Mapping):
        check_counts(text, messages=messages)
    else:
        check_words(text, "text", message=messages["words_param"])
    frequencies = np.array(
        sorted((count for count in Counter(text).values() if count > 0), reverse=True),
        dtype=float,
    )
    if len(frequencies) < 3 or frequencies[0] == frequencies[-1]:
        return ZipfMandelbrot(nan, nan, nan, nan)
    ranks = np.arange(1, len(frequencies) + 1, dtype=float)
    log_frequencies = np.log(frequencies)

    def model(rank: np.ndarray, log_c: float, q: float, s: float) -> np.ndarray:
        return np.asarray(log_c - s * np.log(rank + q))

    def residuals(params: np.ndarray) -> np.ndarray:
        log_c, q, s = (float(value) for value in params)
        return np.asarray(model(ranks, log_c, q, s) - log_frequencies)

    from scipy.optimize import least_squares

    # not curve_fit: it warns when the covariance cannot be estimated
    try:
        result = least_squares(
            residuals,
            x0=(log_frequencies[0], 1.0, 1.0),
            bounds=([-np.inf, 0.0, 0.0], [np.inf, np.inf, np.inf]),
        )
    except ValueError:
        return ZipfMandelbrot(nan, nan, nan, nan)
    if not result.success:
        return ZipfMandelbrot(nan, nan, nan, nan)
    log_c, q, s = (float(value) for value in result.x)
    residual = float(((log_frequencies - model(ranks, log_c, q, s)) ** 2).sum())
    total = float(((log_frequencies - log_frequencies.mean()) ** 2).sum())
    return ZipfMandelbrot(float(np.exp(log_c)), float(q), float(s), 1 - residual / total)


class HeapsFit(NamedTuple):
    """
    Parameters of Heaps' law V(N) = K · N^β

    Attributes:
        k (float): Coefficient K
        beta (float): Exponent β
        r2 (float): Coefficient of determination of the fit in logarithmic coordinates
    """

    k: float
    beta: float
    r2: float


@_checks_words
def fit_heaps(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> HeapsFit:
    """
    Fitting Heaps' law to the vocabulary growth curve

    Description:
        The law V(N) = K · N^β, where V is the vocabulary size after N words of the text;
        fitted by linear regression of log V on log N along the vocabulary growth curve
        Depends on word order

    References:
        https://en.wikipedia.org/wiki/Heaps'_law

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        HeapsFit: Parameters of the law, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    n_words = len(text)
    if n_words < 2:
        return HeapsFit(nan, nan, nan)
    growth = np.log(_unchecked(vocabulary_growth)(text))
    lengths = np.log(np.arange(1, n_words + 1))
    slope, intercept = np.polyfit(lengths, growth, 1)
    residual = float(((growth - (intercept + slope * lengths)) ** 2).sum())
    total = float(((growth - growth.mean()) ** 2).sum())
    r2 = 1 - residual / total if total else nan
    return HeapsFit(float(np.exp(intercept)), float(slope) or 0.0, r2)


@_checks_words
def vocabulary_growth(
    text: Sequence[str], *, messages: Mapping[str, str] | None = None
) -> list[int]:
    """
    Computing the vocabulary growth curve

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[int]: Vocabulary size after every word of the text

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    seen: set[str] = set()
    growth = []
    for word in text:
        seen.add(word)
        growth.append(len(seen))
    return growth


@_checks_words
def calc_heaps_beta(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the exponent of Heaps' law

    Description:
        The exponent β of the law V(N) = K · N^β, estimated as in fit_heaps
        Needs several hundred words or more; a single text gives 0.6-0.9 (corpora of
        millions of words 0.4-0.6), so compare only texts of similar length

    References:
        https://en.wikipedia.org/wiki/Heaps'_law

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the exponent, nan for texts shorter than two words

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words)
    """
    return _unchecked(fit_heaps)(text).beta


@_checks_words
def calc_burstiness(
    text: Sequence[str],
    *,
    min_freq: int = BURSTINESS_MIN_FREQ,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the burstiness of the lexemes

    Description:
        The burstiness of Kim and Jo (2016) of every lexeme with min_freq
        occurrences or more, averaged over them. For the n occurrences of a
        lexeme r is the coefficient of variation of their n intervals, the one
        from the last to the first around the end of the text included, and
        A = (√(n+1)·r − √(n−1)) / ((√(n+1) − 2)·r + √(n−1)):
        −1 for occurrences at equal intervals, the one around the end included,
        near 0 for a rare lexeme at random places, up to 1 for occurrences in
        bursts. On a short text the lexemes of min_freq occurrences are mostly
        function words, and the value grows with the length

    References:
        https://doi.org/10.1103/PhysRevE.94.032311 (Kim and Jo 2016)

    Arguments:
        text (list[str]): List of words
        min_freq (int): Smallest number of occurrences of a lexeme measured
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Mean burstiness, nan without a lexeme of min_freq occurrences

    Raises:
        ParameterError: If the smallest number of occurrences is not an integer of at
            least 2
        SourceTypeError: If the words are not a list of strings (check_words)

    Example:
        >>> from anyts.diversity_stats import calc_burstiness
        >>> calc_burstiness("a x a x a x a x a x".split()), round(calc_burstiness("a a a a a x x x x x".split()), 3)
        (-1.0, 0.184)
    """
    messages = _messages(messages)
    check_integer(min_freq, "min_freq", message=messages["integer_param"])
    if min_freq < 2:
        raise ParameterError(messages["burstiness_min_freq"].format(value=min_freq))
    n_words = len(text)
    positions: dict[str, list[int]] = {}
    for position, word in enumerate(text):
        positions.setdefault(word, []).append(position)
    values = [
        _burstiness(occurrences, n_words)
        for occurrences in positions.values()
        if len(occurrences) >= min_freq
    ]
    return safe_mean(values)


def _burstiness(occurrences: Sequence[int], n_words: int) -> float:
    """Burstiness of Kim and Jo of the occurrences of a lexeme in a text of n_words words"""
    n = len(occurrences)
    intervals = [later - earlier for earlier, later in pairwise(occurrences)]
    intervals.append(n_words - occurrences[-1] + occurrences[0])
    ratio = pstdev(intervals) / (n_words / n)
    return (sqrt(n + 1) * ratio - sqrt(n - 1)) / ((sqrt(n + 1) - 2) * ratio + sqrt(n - 1))


@_checks_words
def calc_windowed(
    text: Sequence[str],
    metric: Calculator,
    *,
    window_len: int = 100,
    step: int | None = None,
    confidence: float = 0.95,
    messages: Mapping[str, str] = MESSAGES,
) -> WindowStats:
    """
    Windowed computation of a metric

    Description:
        The values of the metric over consecutive windows of equal length give the
        mean, the sample standard deviation and the confidence interval of the mean
        by Student's distribution; a text shorter than the window is a single window
        Windows where the metric is nan are ignored; if it is infinite in any window,
        the mean is infinite and the deviation and the interval are nan

    Arguments:
        text (list[str]): List of words
        metric (callable): Function computing the metric from a list of words
        window_len (int): Window size
        step (int): Window step, by default equal to the window size (windows do not overlap)
        confidence (float): Confidence level
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Returns:
        WindowStats: Mean, standard deviation, bounds of the interval and number of windows

    Raises:
        ParameterError: If the window size, the step or the confidence level are
            set incorrectly
        SourceTypeError: If the words are not a list of strings (check_words) or the
            metric is not a function
    """
    messages = _messages(messages)
    check_integer(window_len, "window_len", message=messages["integer_param"])
    if window_len < 1:
        raise ParameterError(messages["window_len"])
    if step is None:
        step = window_len
    check_integer(step, "step", message=messages["integer_param"])
    if step < 1:
        raise ParameterError(messages["window_step"])
    if not callable(metric):
        raise SourceTypeError(messages["window_metric"].format(type=type(metric).__name__))
    check_number(confidence, "confidence", message=messages["number_param"])
    if not 0 < confidence < 1:
        raise ParameterError(messages["confidence"])
    starts = range(0, max(len(text) - window_len, 0) + 1, step)
    # The windows are slices of words checked on the way in
    compute = _unchecked(metric)
    values = np.array([compute(text[start : start + window_len]) for start in starts], dtype=float)
    values = values[~np.isnan(values)]
    n_windows = int(values.size)
    if not n_windows:
        return WindowStats(nan, nan, nan, nan, 0)
    with np.errstate(invalid="ignore"):
        mean = float(values.mean())
    if n_windows < 2 or not np.isfinite(mean):
        return WindowStats(mean, nan, nan, nan, n_windows)
    from scipy.stats import t as student_t

    std = float(values.std(ddof=1))
    half_width = float(student_t.ppf((1 + confidence) / 2, n_windows - 1)) * std / sqrt(n_windows)
    return WindowStats(mean, std, mean - half_width, mean + half_width, n_windows)
