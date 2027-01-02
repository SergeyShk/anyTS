from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from functools import cached_property
from math import log, nan, sqrt
from statistics import pstdev
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple

from .constants import MESSAGES, NAUSEA_TOP_N, STYLE_STATS_DESC
from .document import document_words
from .exceptions import ParameterError, SourceError, SourceTypeError
from .extractors import WordsExtractor
from .stats import Stats
from .utils import (
    _find_phrases,
    _hook_words,
    _messages,
    check_callable,
    check_integer,
    check_words,
    find_phrases,
    fold_form,
    in_order,
    is_document,
    is_punctuation,
    safe_divide,
)

if TYPE_CHECKING:
    from anyseg import Document

Expander = Callable[[Sequence[str], Collection[str]], Mapping[str, str]]


class WordFlags(NamedTuple):
    """
    Flags of the words of a document by position

    Description:
        One boolean per word of doc_words for a check; a check left None is
        decided by its predicate on the word

    Attributes:
        stopword (tuple[bool]|None): Whether every word is a stopword of the academic nausea
        water (tuple[bool]|None): Whether every word is water
        parenthetical (tuple[bool]|None): Whether every word is a parenthetical expression
            by itself
    """

    stopword: Sequence[bool] | None = None
    water: Sequence[bool] | None = None
    parenthetical: Sequence[bool] | None = None


def check_params(top_n: int, *, messages: Mapping[str, str] = MESSAGES) -> None:
    """
    Checking the parameters of the style metrics

    Arguments:
        top_n (int): Number of the most frequent words
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Raises:
        ParameterError: If the number of the most frequent words is not an integer or is
            below one
    """
    messages = _messages(messages)
    check_integer(top_n, "top_n", message=messages["integer_param"])
    if top_n < 1:
        raise ParameterError(messages["top_n"])


class StyleStats(Stats):
    """
    Base of the style metrics of a text

    Description:
        The SEO metrics of Advego and Text.ru and the markers of the officialese
        style. The services publish no formulas, so the common definitions are
        taken (see the functions). A language library subclasses the class and
        sets its hooks: the lists of phrases, the stopwords, the spelling of
        phrases, the verbal nouns and the norms of the services (level_scales)
        The words are those of the document of parse folded by fold_form (doc_words),
        or those of an extractor given on its text. The markers are counted on
        the words of the document (forms), whatever the extractor. The flags of
        doc_flags replace the predicates on the forms and on the words that are
        the forms.
        get_stats, to_dataframe, print_stats and describe come from Stats

    Arguments:
        source (str|Document): Data source (a string or a Document object)
        words_extractor (WordsExtractor): Word extraction tool
        stopwords (list[str]): Words of water; without them is_water_word decides
        top_n (int): Number of the most frequent words of the academic nausea and the
            naturalness by Zipf's law
        cliches (list[str]): Cliches; cliches_list of the class by default
        nausea_stopwords (list[str]): Stopwords of the academic nausea; without them
            is_stopword decides

    Attributes:
        words (tuple[str]): Words of the SEO metrics
        forms (tuple[str]): Word forms folded by fold_form, of the markers
        stopwords (tuple[str]|None): Words of water
        nausea_stopwords (tuple[str]|None): Stopwords of the academic nausea
        top_n (int): Number of the most frequent words
        cliches_list (tuple[str]): Cliches
        classic_nausea (float): Classic nausea
        academic_nausea (float): Academic nausea in percent
        water (float): Water content in percent
        spam (float): Spam score in percent
        zipf_naturalness (float): Naturalness by Zipf's law in percent
        verbal_nouns (float): Share of the verbal nouns among the nouns in percent
        compound_prepositions (float): Compound prepositions per 100 words
        parentheticals (float): Parenthetical expressions per 100 words
        cliches (float): Cliches per 100 words

    Methods:
        normalize: Normalized form of a word
        doc_words: Words of a document folded by fold_form
        doc_flags: Flags of the words of a document
        is_stopword: Whether a word is a stopword of the academic nausea
        is_water_word: Whether a word is water
        is_parenthetical: Whether a word is a parenthetical expression by itself
        expand_phrases: Variants of phrases in the forms of a text
        is_phrase_match: Whether an occurrence of a phrase counts in its context
        parenthetical_spans: Bounds of the parenthetical expressions in the forms
        nouns: Nouns of the text with their lemmas
        is_verbal_noun: Whether the lemma of a noun is a verbal noun
        keyword_density: Density of keywords and phrases
        nausea_words: Most frequent significant words of the academic nausea
        markers: Markers of the officialese found in the text

    Class attributes:
        compound_prepositions_list (tuple[str]): Compound prepositions
        parentheticals_list (tuple[str]): Parenthetical expressions
        cliches_list (tuple[str]): Cliches
        annotations (tuple[str, ...]): Columns of the document that nouns, and doc_flags if
            overridden, read: the parts of speech and the lemmas; the language annotates
            them on the first use
        stats_desc (dict[str, str]): Metrics of get_stats and their descriptions for
            print_stats

    Raises:
        SourceTypeError: If the source is neither a string nor a Document object,
            parse does not return a Document, doc_words does not return a sequence of
            strings, the extractor is of another type or a list is not a list of strings;
            when a class is defined, if a list of its phrases is not a list of strings
        SourceError: If the source has no words
        ParameterError: If top_n is not an integer or is below one
    """

    compound_prepositions_list: ClassVar[tuple[str, ...]] = ()
    parentheticals_list: ClassVar[tuple[str, ...]] = ()
    cliches_list: tuple[str, ...] = ()
    annotations: ClassVar[tuple[str, ...]] = ("upos", "lemma")
    stats_desc: ClassVar[Mapping[str, str]] = STYLE_STATS_DESC
    stats_headers: ClassVar[tuple[str, str]] = ("Metric", "Value")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for name in ("compound_prepositions_list", "parentheticals_list", "cliches_list"):
            check_words(getattr(cls, name), name, ordered=False)

    def __init__(
        self,
        source: str | Document,
        *,
        words_extractor: WordsExtractor | None = None,
        stopwords: Collection[str] | None = None,
        top_n: int = NAUSEA_TOP_N,
        cliches: Collection[str] | None = None,
        nausea_stopwords: Collection[str] | None = None,
    ):
        messages = self.messages
        if words_extractor is not None and not isinstance(words_extractor, WordsExtractor):
            raise SourceTypeError(messages["words_extractor_type"])
        check_params(top_n, messages=messages)
        for words, param in (
            (stopwords, "stopwords"),
            (nausea_stopwords, "nausea_stopwords"),
            (cliches, "cliches"),
        ):
            if words is not None:
                check_words(words, param, ordered=False, message=messages["words_param"])
        document = self.document_of(source)
        self.forms = _hook_words(self, "doc_words", self.doc_words(document))
        self.words = words_extractor.extract(document.text) if words_extractor else self.forms
        if not self.words:
            raise SourceError(messages["no_words"])
        self._flags_document: Document | None = document
        annotated = self.language is not None and self.annotations
        self._nouns_document: Document | None = document if annotated else None
        self._extracted = words_extractor is not None
        self.stopwords = in_order(stopwords) if stopwords is not None else None
        self.nausea_stopwords = (
            in_order(nausea_stopwords) if nausea_stopwords is not None else None
        )
        self.top_n = top_n
        if cliches is not None:
            self.cliches_list = in_order(cliches)

    def parse(self, source: str | Document, /) -> Document:
        """
        Getting the document of a data source

        Description:
            That of Stats without the columns of annotations, which are annotated on the
            first use

        Arguments:
            source (str|Document): Data source

        Returns:
            Document: Document of anySeg
        """
        if self.language is None:
            return super().parse(source)
        return self.language.get_document(source)

    @classmethod
    def parts_document(cls, source: str | Document, /, **params: Any) -> Document:
        """
        Getting the document whose parts by_parts counts

        Description:
            That of Stats with the columns of annotations, so that the nouns of a part are
            those of the whole text

        Arguments:
            source (str|Document): Data source
            **params: Parameters of the class

        Returns:
            Document: Document of anySeg
        """
        return cls._annotated(super().parts_document(source, **params))

    @classmethod
    def _annotated(cls, document: Document) -> Document:
        """The document with the columns of annotations by the language, as it is without one"""
        if cls.language is None:
            return document
        return cls.language.get_document(document, annotations=cls.annotations)

    def normalize(self, word: str, /) -> str:
        """
        Getting the normalized form of a word or a phrase

        Description:
            fold_form by default; a library overrides it for letters
            written in two ways. The stopwords, the phrases and the keywords are
            compared by it

        Arguments:
            word (str): Word or phrase

        Returns:
            str: Normalized form
        """
        return fold_form(word)

    def doc_words(self, document: Document, /) -> tuple[str, ...]:
        """
        Getting the words of a document folded by fold_form

        Description:
            The words of document_words folded by fold_form; a language library
            overrides it to normalize the forms of its words

        Arguments:
            document (Document): Document of anySeg

        Returns:
            tuple[str]: Words
        """
        return tuple(fold_form(word) for word in document_words(document))

    def doc_flags(self, document: Document, /) -> WordFlags:
        """
        Getting the flags of the words of a document

        Description:
            None by default, so the predicates decide by the word; a library with
            a parse in context gives them by position, for the words of doc_words

        Arguments:
            document (Document): Document of anySeg with the columns of annotations

        Returns:
            WordFlags: Flags of the words, read on the first use of a metric that needs them
        """
        return WordFlags()

    def is_stopword(self, word: str, /) -> bool:
        """
        Checking whether a word is a stopword of the academic nausea

        Description:
            No word by default; a library gives the function words of its
            language. The list nausea_stopwords, when given, replaces it

        Arguments:
            word (str): Word

        Returns:
            bool: Result of the check
        """
        return False

    def is_water_word(self, word: str, /) -> bool:
        """
        Checking whether a word is water

        Description:
            is_stopword by default; the list stopwords, when given, replaces it

        Arguments:
            word (str): Word

        Returns:
            bool: Result of the check
        """
        return self.is_stopword(word)

    def is_parenthetical(self, word: str, /) -> bool:
        """
        Checking whether a word is a parenthetical expression by itself

        Description:
            No word by default; an accepted word counts as a parenthetical
            expression outside the phrases of parentheticals_list

        Arguments:
            word (str): Word

        Returns:
            bool: Result of the check
        """
        return False

    def expand_phrases(self, text: Sequence[str], phrases: Collection[str], /) -> dict[str, str]:
        """
        Spelling out phrases in the forms of a text

        Description:
            Every phrase as it is by default; a library adds the forms of a verb
            or the contractions, each with its phrase

        Arguments:
            text (list[str]): List of words
            phrases (list[str]|set[str]): Phrases, words separated by spaces

        Returns:
            dict[str, str]: Variants of the phrases with the phrase of each
        """
        return {phrase: phrase for phrase in in_order(phrases)}

    def is_phrase_match(self, text: Sequence[str], phrase: str, start: int, end: int, /) -> bool:
        """
        Checking whether an occurrence of a phrase counts in its context

        Description:
            Every occurrence of a compound preposition, a parenthetical phrase or a cliche
            counts by default; a library rejects one by its context, as a cliche only
            before a genitive or a parenthetical phrase only set off by punctuation

        Arguments:
            text (list[str]): List of words
            phrase (str): Phrase of the list that the occurrence matches
            start (int): Index of the first word of the occurrence
            end (int): Index after its last word

        Returns:
            bool: Result of the check
        """
        return True

    def nouns(self) -> list[tuple[str, str]]:
        """
        Getting the nouns of the text with their lemmas

        Description:
            The words tagged NOUN of the document, which the language annotates when they are
            first read (find_nouns); none without a language or with empty annotations, so the
            share of the verbal nouns is nan

        Returns:
            list[tuple[str, str]]: Word forms of the nouns folded by fold_form with their
                lemmas
        """
        return list(self._nouns)

    def is_verbal_noun(self, lemma: str, /) -> bool:
        """
        Checking whether the lemma of a noun is a verbal noun

        Arguments:
            lemma (str): Lemma of a noun

        Returns:
            bool: Result of the check, False by default
        """
        return False

    @cached_property
    def _nouns(self) -> tuple[tuple[str, str], ...]:
        """Nouns of nouns, on first use; the document is dropped then"""
        document = self._nouns_document
        if document is not None:
            # Stored before the document is dropped, for the other threads
            self._nouns = tuple(find_nouns(self._annotated(document), messages=self.messages))
            self._nouns_document = None
        nouns: tuple[tuple[str, str], ...] = vars(self).get("_nouns", ())
        return nouns

    @cached_property
    def _flags(self) -> WordFlags:
        """Flags of the forms from doc_flags, on first use; the document is dropped then"""
        document = self._flags_document
        if document is not None:
            if type(self).doc_flags is not StyleStats.doc_flags:
                document = self._annotated(document)
            self._flags = _hook_flags(self, self.doc_flags(document), len(self.forms))
            self._flags_document = None
        flags: WordFlags = vars(self)["_flags"]
        return flags

    @property
    def _word_flags(self) -> WordFlags:
        """Flags of the words: those of the forms, none for the words of an extractor"""
        return WordFlags() if self._extracted else self._flags

    @property
    def classic_nausea(self) -> float:
        return calc_classic_nausea(self.words)

    @property
    def academic_nausea(self) -> float:
        return calc_academic_nausea(
            self.words,
            top_n=self.top_n,
            stopwords=self.nausea_stopwords,
            is_stopword=self.is_stopword,
            flags=self._word_flags.stopword,
            normalize=self.normalize,
            messages=self.messages,
        )

    @property
    def water(self) -> float:
        return calc_water(
            self.words,
            stopwords=self.stopwords,
            is_water_word=self.is_water_word,
            flags=self._word_flags.water,
            normalize=self.normalize,
        )

    @property
    def spam(self) -> float:
        return calc_spam(self.words)

    @property
    def zipf_naturalness(self) -> float:
        return calc_zipf_naturalness(self.words, top_n=self.top_n, messages=self.messages)

    @property
    def verbal_nouns(self) -> float:
        nouns = self.nouns()
        verbal = sum(1 for _, lemma in nouns if self.is_verbal_noun(lemma))
        return safe_divide(verbal, len(nouns), default=nan) * 100

    @property
    def compound_prepositions(self) -> float:
        return self._density(self.compound_prepositions_list)

    @property
    def parentheticals(self) -> float:
        return safe_divide(len(self._parenthetical_spans()), len(self.forms)) * 100

    @property
    def cliches(self) -> float:
        return self._density(self.cliches_list)

    def _density(self, phrases: Collection[str]) -> float:
        """Occurrences of the phrases in the forms per 100 words"""
        return safe_divide(len(self._phrase_spans(phrases)), len(self.forms)) * 100

    def _phrase_spans(self, phrases: Collection[str]) -> list[tuple[int, int]]:
        """Bounds of the phrases in the forms, with their variants, that is_phrase_match accepts"""
        variants = self.expand_phrases(self.forms, phrases)
        return _matched_phrases(self.forms, variants, self.normalize, self.is_phrase_match)

    def parenthetical_spans(self) -> list[tuple[int, int]]:
        """
        Getting the bounds of the parenthetical expressions in the forms

        Description:
            find_parentheticals with the list and the hooks of the class; a library overrides
            it when is_phrase_match, which is not told the list of a phrase, does not serve

        Returns:
            list[tuple[int, int]]: Bounds of the expressions as slices of the forms, in order
        """
        return find_parentheticals(
            self.forms,
            phrases=self.parentheticals_list,
            is_parenthetical=self.is_parenthetical,
            flags=self._flags.parenthetical,
            expand=self.expand_phrases,
            normalize=self.normalize,
            is_match=self.is_phrase_match,
        )

    def _parenthetical_spans(self) -> list[tuple[int, int]]:
        """The name of parenthetical_spans in the core 1.0, which enTS 1.0 overrides"""
        return self.parenthetical_spans()

    def keyword_density(self, *keywords: str) -> dict[str, float]:
        """
        Computing the density of keywords and phrases

        Description:
            calc_keyword_density with normalize of the class

        Arguments:
            keywords (tuple[str]): Keywords or phrases of several words separated by spaces

        Returns:
            dict[str, float]: Density of every keyword in percent

        Raises:
            SourceTypeError: If a keyword is not a string
        """
        check_words(keywords, "keywords", ordered=False, message=self.messages["words_param"])
        return calc_keyword_density(self.words, keywords, normalize=self.normalize)

    def nausea_words(self) -> dict[str, int]:
        """
        Getting the most frequent significant words of the academic nausea

        Returns:
            dict[str, int]: Occurrences of the top_n most frequent words without the
                stopwords, the most frequent first
        """
        return find_nausea_words(
            self.words,
            top_n=self.top_n,
            stopwords=self.nausea_stopwords,
            is_stopword=self.is_stopword,
            flags=self._word_flags.stopword,
            normalize=self.normalize,
            messages=self.messages,
        )

    def markers(self) -> dict[str, tuple[str, ...]]:
        """
        Getting the markers of the officialese found in the text

        Description:
            The words and phrases counted by verbal_nouns, compound_prepositions,
            parentheticals and cliches, in the order of the text as the forms
            write them; a phrase is found with the variants of expand_phrases and only
            where is_phrase_match accepts it

        Returns:
            dict[str, tuple[str, ...]]: Name of the metric - the words and phrases found
        """
        forms = self.forms
        found = {
            "compound_prepositions": self._phrase_spans(self.compound_prepositions_list),
            "parentheticals": self._parenthetical_spans(),
            "cliches": self._phrase_spans(self.cliches_list),
        }
        verbal = tuple(form for form, lemma in self.nouns() if self.is_verbal_noun(lemma))
        return {
            "verbal_nouns": verbal,
            **{
                name: tuple(" ".join(forms[start:end]) for start, end in spans)
                for name, spans in found.items()
            },
        }


def find_nouns(
    document: Document, *, messages: Mapping[str, str] | None = None
) -> list[tuple[str, str]]:
    """
    Finding the nouns of an annotated document with their lemmas

    Description:
        The words tagged NOUN; a mark or a symbol so tagged (%) is no noun

    Arguments:
        document (Document): Document with parts of speech and lemmas
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[tuple[str, str]]: Word forms of the nouns folded by fold_form with their lemmas,
            an empty string for a noun without one

    Raises:
        SourceTypeError: If the document is not a Document
        SourceError: If the words of the document have no parts of speech or no lemmas

    Example:
        >>> from anyts.document import to_document
        >>> from anyts.style_stats import find_nouns
        >>> document = to_document("The decisions matter")
        >>> document.set_columns(upos=["DET", "NOUN", "VERB"], lemma=["the", "decision", "matter"])
        >>> find_nouns(document)
        [('decisions', 'decision')]
    """
    messages = _messages(messages)
    if not is_document(document):
        raise SourceTypeError(messages["tree_document_type"].format(type=type(document).__name__))
    words = [word for word in document.words if not is_punctuation(word.form)]
    for column, key in (("upos", "no_pos"), ("lemma", "no_lemmas")):
        if words and not any(getattr(word, column) for word in words):
            raise SourceError(messages[key])
    return [(fold_form(word.form), word.lemma or "") for word in words if word.upos == "NOUN"]


def calc_classic_nausea(
    text: Sequence[str], *, messages: Mapping[str, str] | None = None
) -> float:
    """
    Computing the classic nausea

    Description:
        The square root of the occurrences of the most frequent word (Advego):
        how much one word is pressed. Not corrected for length, it grows with
        the text

    References:
        https://advego.com/text/seo/

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the nausea, 0 for no words

    Raises:
        SourceTypeError: If the words are not a list of strings
    """
    check_words(text, "text", message=_messages(messages)["words_param"])
    if not len(text):
        return 0.0
    return sqrt(max(Counter(text).values()))


def find_nausea_words(
    text: Sequence[str],
    *,
    top_n: int = NAUSEA_TOP_N,
    stopwords: Collection[str] | None = None,
    is_stopword: Callable[[str], bool] | None = None,
    flags: Sequence[bool] | None = None,
    normalize: Callable[[str], str] = fold_form,
    messages: Mapping[str, str] = MESSAGES,
) -> dict[str, int]:
    """
    Finding the most frequent significant words of the academic nausea

    Description:
        The top_n most frequent words without the stopwords, the most frequent
        first, ties in the order of the text. A stopword is a word of stopwords
        by its normalized form or, without the list, one of the flags or
        is_stopword accepts; without them there are none

    Arguments:
        text (list[str]): List of words
        top_n (int): Number of the most frequent words
        stopwords (list[str]|set[str]): Stopwords
        is_stopword (callable): Whether a word is a stopword
        flags (list[bool]): Whether every word is a stopword, in place of is_stopword
        normalize (callable): Normalized form of a word, fold_form by default
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Returns:
        dict[str, int]: Occurrences of every word

    Raises:
        SourceTypeError: If the words or the stopwords are not a list of strings, the
            flags are not a list of booleans, or is_stopword or normalize is not callable
        ParameterError: If top_n is not an integer or is below one, or the flags are not
            one per word

    Example:
        >>> from anyts.style_stats import find_nausea_words
        >>> find_nausea_words(["cat", "and", "cat", "and", "dog"], top_n=1, stopwords=["and"])
        {'cat': 2}
    """
    messages = _messages(messages)
    check_words(text, "text", message=messages["words_param"])
    check_params(top_n, messages=messages)
    stops = _stop_flags(text, stopwords, is_stopword, flags, normalize, "is_stopword", messages)
    significant = [word for word, stop in zip(text, stops, strict=True) if not stop]
    return dict(Counter(significant).most_common(top_n))


def _stop_flags(
    text: Sequence[str],
    stopwords: Collection[str] | None,
    is_stopword: Callable[[str], bool] | None,
    flags: Sequence[bool] | None,
    normalize: Callable[[str], str],
    what: str,
    messages: Mapping[str, str],
) -> list[bool]:
    """Whether every word is a stopword: of the list, by its normalized form, of the flags or of
    the predicate, what being the name of the predicate"""
    check_callable(normalize, "normalize", message=messages["callable_param"])
    if is_stopword is not None:
        check_callable(is_stopword, what, message=messages["callable_param"])
    if flags is not None:
        _check_flags(flags, len(text), messages)
    if stopwords is not None:
        check_words(stopwords, "stopwords", ordered=False, message=messages["words_param"])
        stopwords_set = {normalize(word) for word in stopwords}
        return [normalize(word) in stopwords_set for word in text]
    if flags is not None:
        return list(flags)
    if is_stopword is not None:
        return [is_stopword(word) for word in text]
    return [False] * len(text)


def calc_academic_nausea(
    text: Sequence[str],
    *,
    top_n: int = NAUSEA_TOP_N,
    stopwords: Collection[str] | None = None,
    is_stopword: Callable[[str], bool] | None = None,
    flags: Sequence[bool] | None = None,
    normalize: Callable[[str], str] = fold_form,
    messages: Mapping[str, str] = MESSAGES,
) -> float:
    """
    Computing the academic nausea

    Description:
        The occurrences of the top_n words of find_nausea_words over the number
        of all the words, in percent (Advego)

    References:
        https://advego.com/text/seo/

    Arguments:
        text (list[str]): List of words
        top_n (int): Number of the most frequent words
        stopwords (list[str]|set[str]): Stopwords
        is_stopword (callable): Whether a word is a stopword, without the list
        flags (list[bool]): Whether every word is a stopword, in place of is_stopword
        normalize (callable): Normalized form of a word, fold_form by default
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Returns:
        float: Value of the nausea in percent

    Raises:
        SourceTypeError: If the words or the stopwords are not a list of strings, the
            flags are not a list of booleans, or is_stopword or normalize is not callable
        ParameterError: If top_n is not an integer or is below one, or the flags are not
            one per word
    """
    messages = _messages(messages)
    found = find_nausea_words(
        text,
        top_n=top_n,
        stopwords=stopwords,
        is_stopword=is_stopword,
        flags=flags,
        normalize=normalize,
        messages=messages,
    )
    return safe_divide(100 * sum(found.values()), len(text))


def calc_water(
    text: Sequence[str],
    *,
    stopwords: Collection[str] | None = None,
    is_water_word: Callable[[str], bool] | None = None,
    flags: Sequence[bool] | None = None,
    normalize: Callable[[str], str] = fold_form,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the water content

    Description:
        The share of the words without content in percent (Text.ru): the words
        of stopwords by their normalized forms or, without the list, those the
        flags or is_water_word accept

    References:
        https://text.ru/seo

    Arguments:
        text (list[str]): List of words
        stopwords (list[str]|set[str]): Words of water
        is_water_word (callable): Whether a word is water, without the list
        flags (list[bool]): Whether every word is water, in place of is_water_word
        normalize (callable): Normalized form of a word, fold_form by default
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the water content in percent

    Raises:
        SourceTypeError: If the words or the stopwords are not a list of strings, the
            flags are not a list of booleans, or is_water_word or normalize is not callable
        ParameterError: If the flags are not one per word
    """
    messages = _messages(messages)
    check_words(text, "text", message=messages["words_param"])
    water = _stop_flags(
        text, stopwords, is_water_word, flags, normalize, "is_water_word", messages
    )
    return safe_divide(100 * sum(water), len(text))


def calc_spam(text: Sequence[str], *, messages: Mapping[str, str] | None = None) -> float:
    """
    Computing the spam score

    Description:
        The share of the repeated words in percent, every occurrence of a word
        after the first: 100 · (1 - TTR)

    Arguments:
        text (list[str]): List of words
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Value of the spam score in percent

    Raises:
        SourceTypeError: If the words are not a list of strings
    """
    check_words(text, "text", message=_messages(messages)["words_param"])
    n_words = len(text)
    return safe_divide(100 * (n_words - len(set(text))), n_words)


def calc_zipf_naturalness(
    text: Sequence[str], *, top_n: int = NAUSEA_TOP_N, messages: Mapping[str, str] = MESSAGES
) -> float:
    """
    Computing the naturalness of a text by Zipf's law

    Description:
        The agreement of the frequencies of the most frequent words with
        f_r = C / r, r being the rank and C any constant:
        100 · (1 - σ(ln(r · f_r)) / σ(ln r)) over the ranks 1 to
        min(top_n, V, f_1), σ being the standard deviation. 100 is the law itself
        and 0 equal frequencies; negative values are cut to 0; nan without ranks
        to compare: all the words hapaxes, one lexeme or top_n below 2

    References:
        https://en.wikipedia.org/wiki/Zipf's_law

    Arguments:
        text (list[str]): List of words
        top_n (int): Number of the most frequent words
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Returns:
        float: Value of the naturalness in percent, nan without ranks to compare

    Raises:
        SourceTypeError: If the words are not a list of strings
        ParameterError: If top_n is not an integer or is below one
    """
    messages = _messages(messages)
    check_words(text, "text", message=messages["words_param"])
    check_params(top_n, messages=messages)
    frequencies = sorted(Counter(text).values(), reverse=True)
    if not frequencies:
        return nan
    top_freq = frequencies[0]
    n_ranks = min(top_n, len(frequencies), top_freq)
    if n_ranks < 2:
        return nan
    ranks = range(1, n_ranks + 1)
    # As shares of the top frequency, equal frequencies give exactly 0
    spread = pstdev(
        log(rank * freq / top_freq) for rank, freq in zip(ranks, frequencies, strict=False)
    )
    return max(0.0, 100 * (1 - spread / pstdev(log(rank) for rank in ranks)))


def calc_keyword_density(
    text: Sequence[str],
    keywords: Collection[str],
    *,
    normalize: Callable[[str], str] = fold_form,
    messages: Mapping[str, str] | None = None,
) -> dict[str, float]:
    """
    Computing the density of keywords

    Description:
        The occurrences of every keyword per 100 words (Text.ru). A keyword of
        several words separated by spaces is a sequence of words, and its
        occurrences may overlap. The words and the keywords are compared by
        their normalized forms; the keywords of a set come in sorted order

    References:
        https://text.ru/seo

    Arguments:
        text (list[str]): List of words
        keywords (list[str]|set[str]): Keywords or phrases
        normalize (callable): Normalized form of a word and of a keyword, the lower
            case by default
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        dict[str, float]: Density of every keyword in percent

    Raises:
        SourceTypeError: If the words or the keywords are not a list of strings, or
            normalize is not callable

    Example:
        >>> from anyts.style_stats import calc_keyword_density
        >>> calc_keyword_density("the cat and the dog".split(), ["the", "the cat"])
        {'the': 40.0, 'the cat': 20.0}
    """
    messages = _messages(messages)
    check_words(text, "text", message=messages["words_param"])
    check_words(keywords, "keywords", ordered=False, message=messages["words_param"])
    check_callable(normalize, "normalize", message=messages["callable_param"])
    n_words = len(text)
    normalized = [normalize(word) for word in text]
    density = {}
    for keyword in in_order(keywords):
        parts = normalize(keyword).split()
        size = len(parts)
        if not size:
            density[keyword] = 0.0
            continue
        count = sum(1 for i in range(n_words - size + 1) if normalized[i : i + size] == parts)
        density[keyword] = safe_divide(100 * count, n_words)
    return density


def calc_phrase_density(
    text: Sequence[str],
    phrases: Collection[str],
    *,
    expand: Expander | None = None,
    normalize: Callable[[str], str] = fold_form,
    is_match: Callable[[Sequence[str], str, int, int], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the density of the phrases of a list

    Description:
        The occurrences of the phrases (find_phrases) per 100 words; expand
        spells the phrases out in the forms of the text (the forms of a verb,
        contractions), every variant with its phrase. An occurrence counts where
        is_match accepts it, as StyleStats.is_phrase_match; the words of a
        rejected one stay free for the other phrases

    Arguments:
        text (list[str]): List of words
        phrases (list[str]|set[str]): Phrases, words separated by spaces
        expand (callable): Variants of the phrases in the text, by the words and
            the phrases
        normalize (callable): Normalized form of a word, fold_form by default
        is_match (callable): Whether an occurrence - the words, the phrase of the
            list, the bounds of the occurrence - counts in its context; every one
            if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Occurrences per 100 words

    Raises:
        SourceTypeError: If the words or the phrases are not a list of strings, or
            expand, normalize or is_match is not callable
    """
    messages = _messages(messages)
    check_words(text, "text", message=messages["words_param"])
    check_words(phrases, "phrases", ordered=False, message=messages["words_param"])
    if expand is not None:
        check_callable(expand, "expand", message=messages["callable_param"])
    spans = _phrase_bounds(text, phrases, expand, normalize, is_match, messages)
    return safe_divide(len(spans), len(text)) * 100


def _phrase_bounds(
    text: Sequence[str],
    phrases: Collection[str],
    expand: Expander | None,
    normalize: Callable[[str], str],
    is_match: Callable[[Sequence[str], str, int, int], bool] | None,
    messages: Mapping[str, str],
) -> list[tuple[int, int]]:
    """Bounds of the phrases in the words, with the variants of expand, that is_match accepts"""
    if is_match is None:
        variants: Collection[str] = expand(text, phrases) if expand is not None else phrases
        return find_phrases(text, variants, normalize=normalize, messages=messages)
    check_callable(normalize, "normalize", message=messages["callable_param"])
    check_callable(is_match, "is_match", message=messages["callable_param"])
    pairs = expand(text, phrases) if expand is not None else {p: p for p in in_order(phrases)}
    return _matched_phrases(text, pairs, normalize, is_match)


def _matched_phrases(
    text: Sequence[str],
    variants: Mapping[str, str],
    normalize: Callable[[str], str],
    is_match: Callable[[Sequence[str], str, int, int], bool],
) -> list[tuple[int, int]]:
    """Bounds of the variants of the phrases in the words that is_match accepts for their phrase"""
    by_words = {tuple(normalize(variant).split()): phrase for variant, phrase in variants.items()}

    def accepts(start: int, end: int) -> bool:
        return is_match(text, by_words[tuple(map(normalize, text[start:end]))], start, end)

    return _find_phrases(text, variants, normalize, accepts)


def find_parentheticals(
    text: Sequence[str],
    *,
    phrases: Collection[str] = (),
    is_parenthetical: Callable[[str], bool] | None = None,
    flags: Sequence[bool] | None = None,
    expand: Expander | None = None,
    normalize: Callable[[str], str] = fold_form,
    is_match: Callable[[Sequence[str], str, int, int], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[tuple[int, int]]:
    """
    Finding the parenthetical expressions of a text

    Description:
        The phrases of the list (spelled out by expand, as in
        calc_phrase_density) that is_match accepts and the single words accepted
        by the flags or is_parenthetical outside the phrases found

    Arguments:
        text (list[str]): List of words
        phrases (list[str]|set[str]): Parenthetical phrases, words separated by spaces
        is_parenthetical (callable): Whether a word is a parenthetical expression by
            itself; none by default
        flags (list[bool]): Whether every word is a parenthetical expression by itself,
            in place of is_parenthetical
        expand (callable): Variants of the phrases in the forms of the text with the
            phrase of each; the phrases as they are by default
        normalize (callable): Normalized form of a word and of a phrase, the lower
            case by default
        is_match (callable): Whether an occurrence of a phrase counts in its context,
            as in calc_phrase_density; every one if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[tuple[int, int]]: Bounds of the expressions as slices of the words, in order

    Raises:
        SourceTypeError: If the words or the phrases are not a list of strings, the flags
            are not a list of booleans, or is_parenthetical, expand, normalize or is_match
            is not callable
        ParameterError: If the flags are not one per word

    Example:
        >>> from anyts.style_stats import find_parentheticals
        >>> find_parentheticals(
        ...     "in fact it is surely true".split(),
        ...     phrases=["in fact"],
        ...     is_parenthetical={"surely"}.__contains__,
        ... )
        [(0, 2), (4, 5)]
    """
    messages = _messages(messages)
    check_words(text, "text", message=messages["words_param"])
    check_words(phrases, "phrases", ordered=False, message=messages["words_param"])
    for hook, what in ((is_parenthetical, "is_parenthetical"), (expand, "expand")):
        if hook is not None:
            check_callable(hook, what, message=messages["callable_param"])
    if flags is not None:
        _check_flags(flags, len(text), messages)
    spans = _phrase_bounds(text, phrases, expand, normalize, is_match, messages)
    if flags is None:
        if is_parenthetical is None:
            return spans
        flags = [is_parenthetical(word) for word in text]
    covered = {position for start, end in spans for position in range(start, end)}
    singles = [
        (position, position + 1)
        for position, flag in enumerate(flags)
        if flag and position not in covered
    ]
    return sorted(spans + singles)


def calc_parentheticals(
    text: Sequence[str],
    *,
    phrases: Collection[str] = (),
    is_parenthetical: Callable[[str], bool] | None = None,
    flags: Sequence[bool] | None = None,
    expand: Expander | None = None,
    normalize: Callable[[str], str] = fold_form,
    is_match: Callable[[Sequence[str], str, int, int], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the density of the parenthetical expressions

    Description:
        The expressions of find_parentheticals per 100 words

    Arguments:
        text (list[str]): List of words
        phrases (list[str]|set[str]): Parenthetical phrases, words separated by spaces
        is_parenthetical (callable): Whether a word is a parenthetical expression by
            itself; none by default
        flags (list[bool]): Whether every word is a parenthetical expression by itself,
            in place of is_parenthetical
        expand (callable): Variants of the phrases in the forms of the text with the
            phrase of each; the phrases as they are by default
        normalize (callable): Normalized form of a word and of a phrase, the lower
            case by default
        is_match (callable): Whether an occurrence of a phrase counts in its context,
            as in calc_phrase_density; every one if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Parenthetical expressions per 100 words

    Raises:
        SourceTypeError: If the words or the phrases are not a list of strings, the flags
            are not a list of booleans, or is_parenthetical, expand, normalize or is_match
            is not callable
        ParameterError: If the flags are not one per word
    """
    spans = find_parentheticals(
        text,
        phrases=phrases,
        is_parenthetical=is_parenthetical,
        flags=flags,
        expand=expand,
        normalize=normalize,
        is_match=is_match,
        messages=messages,
    )
    return safe_divide(len(spans), len(text)) * 100


def _check_flags(flags: object, size: int, messages: Mapping[str, str]) -> None:
    """Checking that the flags are a sequence of booleans, one per word of the size"""
    problem = _flags_problem(flags, size)
    if problem.isdigit():
        raise ParameterError(messages["flags_size"].format(count=problem, size=size))
    if problem:
        raise SourceTypeError(messages["flags_type"].format(type=problem))


def _hook_flags(owner: StyleStats, flags: object, size: int) -> WordFlags:
    """Flags of doc_flags, checked to be WordFlags of a boolean per word, with tuples"""
    fields = {"hook": "doc_flags", "cls": type(owner).__name__, "size": size}
    if not isinstance(flags, WordFlags):
        raise SourceTypeError(
            owner.messages["hook_flags"].format(**fields, value=type(flags).__name__)
        )
    for name, values in zip(WordFlags._fields, flags, strict=True):
        if values is not None and (problem := _flags_problem(values, size)):
            raise SourceTypeError(
                owner.messages["hook_flags_check"].format(**fields, value=problem, check=name)
            )
    return WordFlags(*(None if values is None else tuple(values) for values in flags))


def _flags_problem(values: object, size: int) -> str:
    """What is wrong with flags that must be a sequence of booleans of the size, empty if nothing:
    the type of the flags or of a flag, or their number"""
    if isinstance(values, str) or not isinstance(values, Sequence):
        return type(values).__name__
    other = [value for value in values if not isinstance(value, bool)]
    if other:
        return type(other[0]).__name__
    return "" if len(values) == size else str(len(values))
