from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from functools import cached_property
from math import log2, log10, nan
from numbers import Integral
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple, Protocol

from .constants import CONTENT_UD_POS, FREQUENCY_BANDS, LEXICAL_STATS_DESC
from .exceptions import ParameterError, SourceError, SourceTypeError
from .stats import Stats
from .utils import _messages, check_words, has_words, is_number, safe_divide, safe_mean

if TYPE_CHECKING:
    from anyseg import Document


class FrequencyEntry(Protocol):
    """Entry of a frequency dictionary: the positive frequency, the range and the dispersion of a lemma"""

    @property
    def ipm(self) -> float: ...

    @property
    def range(self) -> float: ...

    @property
    def dispersion(self) -> float: ...


class FrequencyDictionary(Protocol):
    """Frequency dictionary of lemmas: their entries or None, frequencies and the lowest, positive frequency"""

    @property
    def min_ipm(self) -> float: ...

    def lookup(self, lemma: str) -> FrequencyEntry | None: ...

    def ipm(self, lemma: str) -> float: ...


class LexicalWord(NamedTuple):
    """
    Word of a text for the lexical sophistication

    Attributes:
        word (str): Word as the text writes it
        lemma (str): Lemma of the word, by which its rank is found
        content (bool): Whether the word is a content word
        proper (bool): Whether the word is a proper noun
        abbreviation (bool): Whether the word is an abbreviation
    """

    word: str
    lemma: str
    content: bool
    proper: bool = False
    abbreviation: bool = False


class LexicalStats(Stats):
    """
    Base of the lexical sophistication statistics of a text

    Description:
        Lexical sophistication in the manner of TAALES - how rare the words of a
        text are: statistics by a frequency dictionary and its unigram model,
        the shares of the frequency bands of a list of the most frequent lemmas,
        the lexical density and the shares of the proper nouns and of the
        abbreviations. A language library subclasses the class and
        sets the dictionary, the keys of the words and the ranks of the lemmas;
        the words, their lemmas and the content words are those of the document
        of parse by default (analyze). The statistics by the dictionary are computed
        when first read; a band beyond top_size is nan.
        get_stats, to_dataframe, print_stats and describe come from Stats

    Arguments:
        source (str|Document): Data source (a string or a Document object)
        freq_dict (FrequencyDictionary): Frequency dictionary; freq_dict_class() by
            default

    Attributes:
        freq_dict (FrequencyDictionary): Frequency dictionary
        words (tuple[str]): Words
        lemmas (tuple[str]): Lemmas of the words; the bands are counted by them
        content (tuple[bool]): Whether every word is a content word
        proper (tuple[bool]): Whether every word is a proper noun
        keys (tuple[str]): Keys of the words in the frequency dictionary
        entries (tuple[FrequencyEntry|None]): Entries of the dictionary, None for a
            word out of it
        ranks (tuple[int|None]): Ranks of the lemmas, None out of the list
        n_words (int): Number of words
        n_content_words (int): Number of content words
        n_found (int): Number of words found in the frequency dictionary
        coverage (float): Share of words found in the frequency dictionary
        mean_ipm (float): Mean frequency of the words found
        mean_ipm_content (float): Mean frequency of the content words found
        mean_log_ipm (float): Mean decimal logarithm of the frequency of the words found
        mean_log_ipm_content (float): The same over the content words
        mean_range (float): Mean range of the words found
        mean_dispersion (float): Mean dispersion of the words found
        surprisal (float): Mean surprisal of the words, in bits
        perplexity (float): Unigram perplexity - 2 to the power of the surprisal
        p_top1000 (float): Share of words with a lemma of the top 1000
        p_top2000 (float): Share of words with a lemma of the top 2000
        p_top5000 (float): Share of words with a lemma of the top 5000
        p_top10000 (float): Share of words with a lemma of the top 10000
        p_beyond_top10000 (float): Share of words with a lemma beyond the top 10000
        lexical_density (float): Share of content words
        p_proper_nouns (float): Share of proper nouns
        p_abbreviations (float): Share of abbreviations

    Methods:
        analyze: Words of a source with their lemmas and their kind
        dictionary_keys: Keys of the words in the frequency dictionary
        rank: Rank of a lemma in the list of the most frequent lemmas
        top_size: Size of the list of the most frequent lemmas
        in_bands: Whether the frequency bands count a word
        band_coverage: Shares of the words or of the lemmas by frequency bands

    Class attributes:
        freq_dict_class (type): Class of the frequency dictionary, made without
            arguments when none is given; its instances are the only ones taken
        stats_desc (dict[str, str]): Statistics of get_stats and their descriptions for
            print_stats

    Raises:
        SourceTypeError: If the dictionary is not of freq_dict_class (without it, has no
            lookup and ipm), the class has none and no dictionary is given, the source
            is neither a string nor a Document object, parse does not return a
            Document, or analyze does not give LexicalWord objects
        SourceError: If the words of the source have no parts of speech or there are
            no words
    """

    annotations: ClassVar[tuple[str, ...]] = ("upos", "lemma", "feats")
    freq_dict_class: ClassVar[type[Any] | None] = None
    stats_desc: ClassVar[Mapping[str, str]] = LEXICAL_STATS_DESC

    def __init__(self, source: str | Document, *, freq_dict: FrequencyDictionary | None = None):
        messages = self.messages
        expected = self.freq_dict_class
        if freq_dict is not None and not (
            isinstance(freq_dict, expected)
            if expected is not None
            else callable(getattr(freq_dict, "lookup", None))
            and callable(getattr(freq_dict, "ipm", None))
        ):
            name = expected.__name__ if expected is not None else "FrequencyDictionary"
            raise SourceTypeError(messages["freq_dict_type"].format(expected=name))
        if freq_dict is None:
            if expected is None:
                raise SourceTypeError(
                    messages["no_freq_dict_class"].format(cls=type(self).__name__)
                )
            freq_dict = expected()
        found = self.analyze(source)
        words = tuple(found) if isinstance(found, Iterable) else (found,)
        for word in words:
            if not isinstance(word, LexicalWord):
                raise SourceTypeError(
                    messages["hook_lexical_words"].format(
                        hook="analyze", cls=type(self).__name__, type=type(word).__name__
                    )
                )
        if not words:
            raise SourceError(messages["no_words"])
        self.freq_dict = freq_dict
        self.words = tuple(word.word for word in words)
        self.lemmas = tuple(word.lemma for word in words)
        self.content = tuple(word.content for word in words)
        self.n_words = len(self.words)
        self.n_content_words = sum(self.content)
        self.ranks = tuple(self.rank(lemma) for lemma in self.lemmas)
        self.lexical_density = self.n_content_words / self.n_words
        self.proper = tuple(word.proper for word in words)
        self.p_proper_nouns = sum(self.proper) / self.n_words
        self.p_abbreviations = sum(word.abbreviation for word in words) / self.n_words
        size = self.top_size()
        bands = self.band_coverage(bands=[band for band in FREQUENCY_BANDS if band <= size])
        self.p_top1000 = bands.get(1000, nan)
        self.p_top2000 = bands.get(2000, nan)
        self.p_top5000 = bands.get(5000, nan)
        self.p_top10000 = bands.get(10000, nan)
        self.p_beyond_top10000 = 1 - self.p_top10000

    def analyze(self, source: str | Document, /) -> Iterable[LexicalWord]:
        """
        Getting the words of a source with their lemmas and their kind

        Description:
            The words of Universal Dependencies of the document of parse that
            hold a letter or a digit and are no numbers (is_number), with the
            lemma of the column lemma or the word itself, content words by the
            parts of speech of CONTENT_UD_POS and proper nouns by PROPN (the
            column upos), and abbreviations by Abbr=Yes (the column feats); a
            library with its own lemmas or content words overrides it

        Arguments:
            source (str|Document): Data source

        Returns:
            iterable[LexicalWord]: Word, lemma and whether it is a content word, a proper
                noun and an abbreviation

        Raises:
            SourceTypeError: If the source is neither a string nor a Document object,
                or parse does not return a Document
            SourceError: If the words of the source have no parts of speech
        """
        document = self.document_of(source)
        column = document.column
        rows = [
            row
            for row in zip(
                column("form"), column("lemma"), column("upos"), column("feats"), strict=True
            )
            if has_words(row[0]) and not is_number(row[0])
        ]
        if rows and not any(pos for _, _, pos, _ in rows):
            raise SourceError(self.messages["no_pos"])
        return [
            LexicalWord(
                form,
                lemma or form,
                pos in CONTENT_UD_POS,
                pos == "PROPN",
                "Abbr=Yes" in (feats or "").split("|"),
            )
            for form, lemma, pos, feats in rows
        ]

    def dictionary_keys(self) -> tuple[str, ...]:
        """
        Getting the keys of the words in the frequency dictionary

        Description:
            The lemmas by default; a library looks a word up otherwise, such as
            a proper noun by its form

        Returns:
            tuple[str]: Key of every word
        """
        return self.lemmas

    def rank(self, lemma: str, /) -> int | None:
        """
        Getting the rank of a lemma in the list of the most frequent lemmas

        Arguments:
            lemma (str): Lemma

        Returns:
            int|None: Rank from 1, None out of the list; without a list None
        """
        return None

    def top_size(self) -> int:
        """
        Getting the size of the list of the most frequent lemmas

        Returns:
            int: The last rank of the list, the bound of the largest band by default
        """
        return max(FREQUENCY_BANDS)

    def in_bands(self, word: str, rank: int | None, /) -> bool:
        """
        Checking whether the frequency bands count a word

        Arguments:
            word (str): Word as the text writes it
            rank (int): Rank of its lemma, None out of the list

        Returns:
            bool: True by default; a library leaves out the words a list of lemmas does not
                hold, such as the abbreviations
        """
        return True

    @cached_property
    def keys(self) -> tuple[str, ...]:
        return self.dictionary_keys()

    @cached_property
    def entries(self) -> tuple[FrequencyEntry | None, ...]:
        return tuple(self.freq_dict.lookup(key) for key in self.keys)

    @property
    def n_found(self) -> int:
        return sum(1 for entry in self.entries if entry is not None)

    @property
    def coverage(self) -> float:
        return self.n_found / self.n_words

    @property
    def mean_ipm(self) -> float:
        return safe_mean([entry.ipm for entry in self.entries if entry is not None])

    @property
    def mean_ipm_content(self) -> float:
        return safe_mean([entry.ipm for entry in self._content_entries()])

    @property
    def mean_log_ipm(self) -> float:
        return safe_mean([log10(entry.ipm) for entry in self.entries if entry is not None])

    @property
    def mean_log_ipm_content(self) -> float:
        return safe_mean([log10(entry.ipm) for entry in self._content_entries()])

    @property
    def mean_range(self) -> float:
        return safe_mean([entry.range for entry in self.entries if entry is not None])

    @property
    def mean_dispersion(self) -> float:
        return safe_mean([entry.dispersion for entry in self.entries if entry is not None])

    @cached_property
    def surprisal(self) -> float:
        return calc_surprisal(self.keys, self.freq_dict)

    @property
    def perplexity(self) -> float:
        return float(2**self.surprisal)

    def _content_entries(self) -> list[FrequencyEntry]:
        """Entries of the content words found in the dictionary"""
        return [
            entry
            for entry, content in zip(self.entries, self.content, strict=True)
            if entry is not None and content
        ]

    def band_coverage(
        self, *, bands: Iterable[int] = FREQUENCY_BANDS, unique: bool = False
    ) -> dict[int, float]:
        """
        Getting the shares of the words by the frequency bands of the list

        Description:
            Of the words of in_bands, all of them by default

        Arguments:
            bands (list[int]): Bounds of the bands - the sizes of the top lists
            unique (bool): Count the distinct lemmas instead of the words

        Returns:
            dict[int, float]: Share of the words with a lemma of the top N for every bound N,
                NaN if the bands count no word

        Raises:
            ParameterError: If the bounds are not a list of integers, or a bound is out
                of 1 and top_size
        """
        messages = self.messages
        if isinstance(bands, str | bytes) or not isinstance(bands, Iterable):
            raise ParameterError(messages["bands_type"].format(type=type(bands).__name__))
        bands = tuple(bands)
        size = self.top_size()
        for band in bands:
            value: object = band
            if isinstance(value, bool) or not isinstance(value, Integral) or not 1 <= band <= size:
                raise ParameterError(messages["band_bound"].format(size=size, band=repr(band)))
        counted = [
            (lemma, rank)
            for word, lemma, rank in zip(self.words, self.lemmas, self.ranks, strict=True)
            if self.in_bands(word, rank)
        ]
        ranks = list(dict(counted).values()) if unique else [rank for _, rank in counted]
        return {
            band: safe_divide(
                sum(1 for rank in ranks if rank and rank <= band), len(ranks), default=nan
            )
            for band in bands
        }


def calc_surprisal(
    lemmas: Sequence[str],
    freq_dict: FrequencyDictionary,
    *,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the mean surprisal of the words by the unigram model of a frequency dictionary

    Description:
        The mean of -log2 P(w) over the words, P(w) = ipm / 10^6; a word out of
        the dictionary gets its lowest frequency (min_ipm). The perplexity is 2
        to the power of the surprisal

    Arguments:
        lemmas (list[str]): Keys of the words in the dictionary
        freq_dict (FrequencyDictionary): Frequency dictionary with ipm and min_ipm
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Mean surprisal in bits, nan for no words

    Raises:
        SourceTypeError: If the lemmas are not a list of strings or the dictionary has
            no ipm and min_ipm
        ParameterError: If the lowest frequency of the dictionary is not positive
    """
    messages = _messages(messages)
    check_words(lemmas, "lemmas", message=messages["words_param"])
    if not callable(getattr(freq_dict, "ipm", None)) or not hasattr(freq_dict, "min_ipm"):
        raise SourceTypeError(messages["freq_dict_type"].format(expected="FrequencyDictionary"))
    floor = freq_dict.min_ipm
    if not floor > 0:
        raise ParameterError(messages["min_ipm"].format(value=floor))
    return safe_mean([-log2(max(freq_dict.ipm(lemma), floor) / 1_000_000) for lemma in lemmas])
