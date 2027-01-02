from __future__ import annotations

import math
import os
import re
import sys
import threading
import unicodedata
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set, Sized
from contextlib import contextmanager
from functools import cache, lru_cache, wraps
from importlib import import_module
from itertools import repeat
from numbers import Integral, Real
from re import Pattern
from statistics import StatisticsError, fmean
from string import Formatter
from types import FrameType, ModuleType
from typing import TYPE_CHECKING, Any, ParamSpec, Protocol, TypeGuard, TypeVar, cast

from .constants import MESSAGES, RETIRED_MESSAGES
from .exceptions import ParameterError, SourceError, SourceTypeError

if TYPE_CHECKING:
    from anyseg import Document

    from .document import TreeWord

_WordFunction = TypeVar("_WordFunction", bound=Callable[..., Any])
_Params = ParamSpec("_Params")
_Resource = TypeVar("_Resource", covariant=True)
_WHITESPACE = re.compile(r"\s")

# Punctuation, symbols, combining marks, invisible format characters and lone surrogates
_PUNCTUATION_CATEGORIES = frozenset(
    (
        "Pc",
        "Pd",
        "Ps",
        "Pe",
        "Pi",
        "Pf",
        "Po",
        "Sm",
        "Sc",
        "Sk",
        "So",
        "Mn",
        "Mc",
        "Me",
        "Cf",
        "Cs",
    )
)

# A signed number with separators and an optional percent sign: -5, 1990-1995, 1,500.50, 10%,
# its thousands apart by a space, a no-break or a narrow no-break space as in a token of
# anySeg: 3 500, 1 000 000
NUMBER_PATTERN = re.compile(r"[+\-−]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,:/-]\d+)*%?")
# A line break of Unicode, the vertical tab and the form feed among them, as in anySeg
_BREAK = r"\r\n|[\n\r\x0b\x0c\x85\u2028]"
# Invisible characters anySeg keeps inside a word and leaves out at its edges: the marks of the
# direction of text, the Mongolian vowel separator and the word joiner
_IN_WORD_MARKS = (
    "\u061c\u180e\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2060\u2066\u2067\u2068\u2069"
)
# What a blank line may hold besides its breaks: whitespace, control characters and the
# invisible separators of anySeg (the soft hyphen, zero-width characters, the byte order mark,
# the marks of the direction of text)
_BLANK = (
    r"[^\S\n\r\x0b\x0c\x85\u2028\u2029]|[\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\u00ad\u200b-\u200d\ufeff"
    + _IN_WORD_MARKS
    + "]"
)
# Blank lines: a line break and the breaks after it with nothing but blank characters
# between them, or a paragraph separator - a paragraph break of anySeg
BLANK_LINE = re.compile(rf"(?>{_BREAK}|\u2029)(?:(?:{_BLANK})*(?>{_BREAK}|\u2029))+|\u2029")
# A line break of Unicode, the paragraph separator among them
LINE_BREAK = re.compile(rf"{_BREAK}|\u2029")
# One import of a name of a lazy package at a time, a nested one in the same thread included
_LAZY_IMPORT = threading.RLock()


@lru_cache(maxsize=1)
def _separators() -> str:
    """Characters between the tokens of anySeg: whitespace, control and invisible characters,
    the marks of the direction of text among them"""
    return (
        "".join(
            char
            for char in map(chr, range(0x3001))
            if char.isspace() or unicodedata.category(char) == "Cc"
        )
        + "\u00ad\u200b\u200c\u200d\ufeff"
        + _IN_WORD_MARKS
    )


def fold_form(word: str) -> str:
    """
    Folding a form for its comparisons with other forms and with lists

    Description:
        The composed form (NFC) in lower case: a text in NFD, as the names of
        the files of macOS and some PDF give it, matches the lists of a language
        written in NFC

    Arguments:
        word (str): Word or phrase

    Returns:
        str: Folded form

    Example:
        >>> from anyts.utils import fold_form
        >>> fold_form("Adema\\u0301s") == "además"
        True
    """
    return unicodedata.normalize("NFC", word).lower()


@lru_cache(maxsize=1 << 16)
def is_punctuation(token: str) -> bool:
    """
    Checking whether a token consists only of punctuation marks and symbols

    Description:
        Characters of the Unicode categories P (punctuation), S (symbols),
        M (combining marks), Cf (invisible format characters such as the
        zero-width space) and Cs (a lone surrogate, as a string decoded from
        JSON may hold), so "?!", "€", "№" and an empty token are punctuation,
        and a token with a letter or a digit is not. The results are cached, so
        the function is meant for tokens, not whole texts

    Arguments:
        token (str): Token

    Returns:
        bool: Result of the check

    Example:
        >>> from anyts.utils import is_punctuation
        >>> is_punctuation("?!"), is_punctuation("€"), is_punctuation("no.")
        (True, True, False)
    """
    return all(unicodedata.category(char) in _PUNCTUATION_CATEGORIES for char in token)


def is_number(word: str, *, pattern: Pattern[str] = NUMBER_PATTERN) -> bool:
    """
    Checking whether a word is a number

    Arguments:
        word (str): Word
        pattern (Pattern): Number of a language, matched against the whole lower-cased word;
            NUMBER_PATTERN by default

    Returns:
        bool: Result of the check

    Example:
        >>> from anyts.utils import is_number
        >>> is_number("2020"), is_number("10%"), is_number("cat")
        (True, True, False)
    """
    return _is_number(word, pattern.pattern, pattern.flags)


@lru_cache(maxsize=1 << 16)
def _is_number(word: str, pattern: str, flags: int) -> bool:
    """is_number by the text of the pattern: a compiled pattern hashes its code on every call"""
    return re.fullmatch(pattern, word.lower(), flags) is not None


@lru_cache(maxsize=1 << 16)
def count_letters(word: str) -> int:
    """
    Counting the letters of a string

    Description:
        Letters of any alphabet (str.isalpha), not digits, hyphens or marks; the
        results are cached, so the function is meant for words, not whole texts

    Arguments:
        word (str): Word form

    Returns:
        int: Number of letters

    Example:
        >>> from anyts.utils import count_letters
        >>> count_letters("well-known"), count_letters("3rd")
        (9, 2)
    """
    return sum(map(str.isalpha, word))


def has_words(text: str) -> bool:
    """
    Checking whether a text holds a word

    Description:
        A word holds a letter or a digit (str.isalnum): a text of whitespace,
        punctuation marks, symbols and characters of no class alone (?!, ..., a
        zero-width space, a bullet of private use) holds none

    Arguments:
        text (str): Text

    Returns:
        bool: Result of the check

    Example:
        >>> from anyts.utils import has_words
        >>> has_words("The cat sleeps"), has_words("?!"), has_words("\\uf0b7"), has_words("")
        (True, False, False, False)
    """
    return any(map(str.isalnum, text))


def find_marks(
    text: str, words: Sequence[str], *, messages: Mapping[str, str] | None = None
) -> frozenset[int]:
    """
    Finding the punctuation marks between the words of a text

    Description:
        The words are found in the text in their order, apart from the letters
        and digits around them unless glued to the word before or after; a word
        with an is_punctuation character between it and the word before gets
        its position, except a quote, an apostrophe, an invisible separator (the
        soft hyphen, zero-width characters, the byte order mark) and the hyphen
        that joins two parts of a word. A word the text does not hold is passed
        over

    Arguments:
        text (str): Text
        words (list[str]): Words of the text in their order
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        frozenset[int]: Positions of the words a punctuation mark stands before

    Raises:
        SourceTypeError: If the text is not a string or the words are not a list
            of strings

    Example:
        >>> from anyts.utils import find_marks
        >>> sorted(find_marks("So, it is late - very late", ["So", "it", "is", "late", "very", "late"]))
        [1, 4]
    """
    messages = _messages(messages)
    check_word(text, "text", message=messages["text_type"])
    check_words(words, message=messages["words_param"])
    return frozenset(
        position
        for position, start, end in _word_gaps(text, words)
        if _is_mark_gap(text[start:end])
    )


def _word_gaps(text: str, words: Sequence[str]) -> Iterator[tuple[int, int, int]]:
    """Position of every word found in a text after the first one, with the bounds of the text
    between it and the word found before it"""
    cursor = 0
    for position, word in enumerate(words):
        following = words[position + 1] if position + 1 < len(words) else ""
        start = text.find(word, cursor)
        # A word inside a longer one (here in Therefore) is no occurrence of it
        while start != -1 and not _stands_apart(text, start, start + len(word), cursor, following):
            start = text.find(word, start + 1)
        if start == -1:
            continue
        if position:
            yield position, cursor, start
        cursor = start + len(word)


def _stands_apart(text: str, start: int, end: int, cursor: int, following: str) -> bool:
    """Whether a word found in a text is no part of a longer word, but glued to the word
    found before it (cursor) or to the next one"""
    before = start == cursor or not text[start - 1].isalnum()
    after = (
        end == len(text)
        or not text[end].isalnum()
        or (bool(following) and text.startswith(following, end))
    )
    return before and after


def _is_mark_gap(gap: str) -> bool:
    """Whether the text between two words holds a punctuation mark, the quotes, the hyphen
    that joins two parts of a word and the invisible separators aside"""
    separators = _separators()
    return gap != "-" and any(
        is_punctuation(char) and not _is_quote(char) and char not in separators for char in gap
    )


def _is_quote(char: str) -> bool:
    """Whether a character is a quote or an apostrophe: an initial or a final quote of
    Unicode, a straight or a low one"""
    return unicodedata.category(char) in ("Pi", "Pf") or char in "\"'„‚"


def find_paragraph_starts(
    text: str,
    words: Sequence[str],
    *,
    blank_lines: bool = False,
    messages: Mapping[str, str] | None = None,
) -> frozenset[int]:
    """
    Finding the words of a text that start a paragraph

    Description:
        The words are found in the text in their order, as in find_marks; a word
        that a line break (LINE_BREAK) separates from the word before gets its
        position, or a blank line (BLANK_LINE) with blank_lines, for a text whose
        lines are wrapped inside its paragraphs. A word the text does not hold
        is passed over

    Arguments:
        text (str): Text
        words (list[str]): Words of the text in their order
        blank_lines (bool): Start the paragraphs after the blank lines alone
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        frozenset[int]: Positions of the words a paragraph starts at

    Raises:
        SourceTypeError: If the text is not a string or the words are not a list
            of strings
        ParameterError: If blank_lines is not a bool

    Example:
        >>> from anyts.utils import find_paragraph_starts
        >>> text = "It rains.\\nWe stay\\nhome.\\n\\nIt stops."
        >>> words = ["It", "rains", "We", "stay", "home", "It", "stops"]
        >>> starts = find_paragraph_starts(text, words)
        >>> sorted(starts), sorted(find_paragraph_starts(text, words, blank_lines=True))
        ([2, 4, 5], [5])
    """
    messages = _messages(messages)
    check_word(text, "text", message=messages["text_type"])
    check_words(words, message=messages["words_param"])
    check_bool(blank_lines, "blank_lines", message=messages["bool_param"])
    pattern = BLANK_LINE if blank_lines else LINE_BREAK
    return frozenset(
        position
        for position, start, end in _word_gaps(text, words)
        if pattern.search(text, start, end)
    )


def in_order(words: Collection[str]) -> tuple[str, ...]:
    """
    Putting a collection of words in a fixed order

    Arguments:
        words (list[str]|set[str]): Words; a set or a mapping is sorted, a list keeps
            its order

    Returns:
        tuple[str]: Words in order

    Example:
        >>> from anyts.utils import in_order
        >>> in_order({"dog", "cat"}), in_order(["dog", "cat"])
        (('cat', 'dog'), ('dog', 'cat'))
    """
    return tuple(sorted(words)) if isinstance(words, Set | Mapping) else tuple(words)


def find_phrases(
    words: Sequence[str],
    phrases: Collection[str],
    *,
    normalize: Callable[[str], str] = fold_form,
    messages: Mapping[str, str] | None = None,
) -> list[tuple[int, int]]:
    """
    Finding phrases in a sequence of words

    Description:
        The words and the phrases are compared by their normalized forms; at
        every position the longest phrase is taken, and the phrases found do not
        overlap

    Arguments:
        words (list[str]): Words of the text
        phrases (list[str]): Phrases, words separated by spaces
        normalize (callable): Normalized form of a word and of a phrase, the lower
            case by default
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[tuple[int, int]]: Bounds of the phrases found as slices of words; empty
            phrases are skipped

    Raises:
        SourceTypeError: If the words or the phrases are not a list of strings, or
            normalize is not callable

    Example:
        >>> from anyts.utils import find_phrases
        >>> find_phrases(["In", "fact", "it", "rains"], ["in fact", "in"])
        [(0, 2)]
    """
    messages = _messages(messages)
    check_words(words, message=messages["words_param"])
    check_words(phrases, "phrases", ordered=False, message=messages["words_param"])
    check_callable(normalize, "normalize", message=messages["callable_param"])
    return _find_phrases(words, phrases, normalize)


def _find_phrases(
    words: Sequence[str],
    phrases: Collection[str],
    normalize: Callable[[str], str],
    accepts: Callable[[int, int], bool] | None = None,
) -> list[tuple[int, int]]:
    """find_phrases without the checks; the words of an occurrence that accepts, given its bounds,
    turns down stay free for the other phrases"""
    by_first: dict[str, list[list[str]]] = {}
    for pattern in sorted(
        {pattern for phrase in phrases if (pattern := tuple(normalize(phrase).split()))},
        key=len,
        reverse=True,
    ):
        by_first.setdefault(pattern[0], []).append(list(pattern))
    normalized = list(map(normalize, words))
    spans: list[tuple[int, int]] = []
    end = 0
    for position, word in enumerate(normalized):
        if position < end or word not in by_first:
            continue
        for phrase_words in by_first[word]:
            stop = position + len(phrase_words)
            if normalized[position:stop] == phrase_words and (
                accepts is None or accepts(position, stop)
            ):
                end = stop
                spans.append((position, end))
                break
    return spans


def count_words_by_spans(
    starts: Sequence[int],
    spans: Sequence[tuple[int, int]],
    *,
    messages: Mapping[str, str] | None = None,
) -> list[int]:
    """
    Counting the words in every span of a text by the positions of the words and the spans

    Description:
        A word belongs to the span of its first character, and a span without
        words is skipped

    Arguments:
        starts (list[int]): Positions of the first characters of the words in order
        spans (list[tuple[int, int]]): Spans in order - the start and the position
            after the end
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[int]: Number of words in every span with words

    Raises:
        SourceTypeError: If the positions or the spans are not a sequence

    Example:
        >>> from anyts.utils import count_words_by_spans
        >>> count_words_by_spans([0, 4, 10, 14, 20], [(0, 9), (9, 10), (10, 19), (20, 24)])
        [2, 2, 1]
    """
    messages = _messages(messages)
    check_sequence(starts, "starts", message=messages["list_param"])
    check_sequence(spans, "spans", message=messages["list_param"])
    positions = list(starts)
    lengths = []
    index = 0
    for start, stop in spans:
        count = 0
        while index < len(positions) and positions[index] < stop:
            count += int(positions[index] >= start)
            index += 1
        lengths.append(count)
    return [length for length in lengths if length]


# The columns a document of anySeg may have
_COLUMNS = frozenset(("lemma", "upos", "xpos", "feats", "head", "deprel", "deps", "misc"))


def _unknown_columns(columns: object) -> str:
    """What of the names of columns a document has not; a value that is not a list of names
    is given whole"""
    if isinstance(columns, str) or not isinstance(columns, Collection):
        return repr(columns)
    return ", ".join(repr(column) for column in columns if column not in _COLUMNS)


def is_document(value: object) -> TypeGuard[Document]:
    """
    Checking whether a value is a Document object of anySeg

    Description:
        The check does not import anySeg: a Document exists only once anySeg
        is loaded, so before that every value gives False

    Arguments:
        value (object): Value to check

    Returns:
        bool: Result of the check

    Example:
        >>> from anyseg import Document
        >>> from anyts.utils import is_document
        >>> document = Document.from_tokens("The cat", [0, 4], [3, 7])
        >>> is_document(document), is_document("The cat")
        (True, False)
    """
    document = getattr(sys.modules.get("anyseg"), "Document", None)
    return document is not None and isinstance(value, document)


def _messages(messages: Mapping[str, str] | None) -> Mapping[str, str]:
    """Messages of the errors of a function: MESSAGES with those given over them, the given ones
    as they are when complete, as those of a class"""
    if messages is None:
        return MESSAGES
    if not isinstance(messages, Mapping) or MESSAGES.keys() <= messages.keys():
        return messages
    return {**MESSAGES, **messages}


def _call_message(key: str, params: Mapping[str, Any], own: Mapping[str, str]) -> str:
    """Message of a key: that of the argument messages of a call, or of own without it"""
    message: str = (params.get("messages") or own).get(key, own[key])
    return message


def takes_word(
    function: _WordFunction, *, messages: Mapping[str, str] | None = None
) -> _WordFunction:
    """
    Decorator of a function of a word of the tree that checks the word

    Description:
        A first argument that is not a TreeWord raises SourceTypeError. The function
        without the check is that of unchecked, for the words a module takes from a tree itself

    Arguments:
        function (Callable): Function whose first argument is a word of the tree
        messages (dict[str, str]): Messages of the errors by key; those of an argument
            messages of the function take precedence, MESSAGES by default

    Returns:
        Callable: Function with the check

    Example:
        >>> from anyts.utils import takes_word
        >>> @takes_word
        ... def is_noun(word):
        ...     return word.upos == "NOUN"
        >>> is_noun("cat")
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: A TreeWord is expected, not str
    """

    own = _messages(messages)

    @wraps(function)
    def checked(word: object, *args: Any, **kwargs: Any) -> Any:
        check_tree_word(word, message=_call_message("tree_word_type", kwargs, own))
        return function(word, *args, **kwargs)

    checked.__unchecked__ = function  # type: ignore[attr-defined]
    return cast(_WordFunction, checked)


def takes_words(
    function: _WordFunction, *, messages: Mapping[str, str] | None = None
) -> _WordFunction:
    """
    Decorator of a function of a sequence of words of the tree that checks the words

    Description:
        A first argument that is not iterable or an item of it that is not a TreeWord raises
        SourceTypeError; an iterator is read once, and the function gets a list

    Arguments:
        function (Callable): Function whose first argument is words of the tree
        messages (dict[str, str]): Messages of the errors by key, as in takes_word

    Returns:
        Callable: Function with the check

    Example:
        >>> from anyts.utils import takes_words
        >>> @takes_words
        ... def count_nouns(words):
        ...     return sum(word.upos == "NOUN" for word in words)
        >>> count_nouns(["cat"])
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: A TreeWord is expected, not str
    """

    own = _messages(messages)

    @wraps(function)
    def checked(words: object, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(words, Iterable):
            kind = type(words).__name__
            message = _call_message("list_param", kwargs, own)
            raise SourceTypeError(message.format(param="words", type=kind))
        items = list(words)
        message = _call_message("tree_word_type", kwargs, own)
        for word in items:
            check_tree_word(word, message=message)
        return function(items, *args, **kwargs)

    checked.__unchecked__ = function  # type: ignore[attr-defined]
    return cast(_WordFunction, checked)


def word_cache(
    maxsize: int, *, message: str | None = None
) -> Callable[[_WordFunction], _WordFunction]:
    """
    Decorator of a function of a word that keeps its results

    Description:
        The cache of functools.lru_cache that checks the word first: a word that is not a
        string raises SourceTypeError rather than the TypeError of hashing it. cache_info
        and cache_clear are those of the cache

    Arguments:
        maxsize (int): Number of results kept
        message (str): Message of the error with the fields {type} and {param}, as in check_word

    Returns:
        Callable: Decorator

    Example:
        >>> from anyts.utils import word_cache
        >>> @word_cache(1024)
        ... def ending(word, *, size=2):
        ...     return word[-size:]
        >>> ending("walking", size=3), ending("walking", size=3), ending.cache_info().hits
        ('ing', 'ing', 1)
        >>> ending(["walking"])
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: The word must be a string, not list
    """

    def decorate(function: _WordFunction) -> _WordFunction:
        cached = lru_cache(maxsize=maxsize)(function)

        @wraps(function)
        def checked(word: object, *args: Any, **kwargs: Any) -> Any:
            check_word(word, message=message)
            return cached(word, *args, **kwargs)

        checked.cache_info = cached.cache_info  # type: ignore[attr-defined]
        checked.cache_clear = cached.cache_clear  # type: ignore[attr-defined]
        return cast(_WordFunction, checked)

    return decorate


class _Loader(Protocol[_Params, _Resource]):
    """A function of load_once"""

    def __call__(self, *args: _Params.args, **kwargs: _Params.kwargs) -> _Resource: ...

    def cache_clear(self) -> None: ...


def load_once(function: Callable[_Params, _Resource]) -> _Loader[_Params, _Resource]:
    """
    Decorator of a loader of a resource that keeps what it has loaded

    Description:
        The cache of functools.cache for a heavy resource, such as a dictionary or an
        analyzer: threads that meet its first use wait for one load rather than each load
        their own. cache_clear drops what is loaded

    Arguments:
        function (Callable): Function that loads the resource; its arguments are hashable

    Returns:
        Callable: Function that gives the resource loaded

    Example:
        >>> from anyts.utils import load_once
        >>> @load_once
        ... def load_words():
        ...     print("loading")
        ...     return {"cat", "dog"}
        >>> load_words() is load_words()
        loading
        True
    """
    loaded = cache(function)
    # By process: a lock taken during a fork stays taken in the child
    locks: dict[int, threading.RLock] = {}

    # The outer cache answers without the lock, the inner one under it
    @cache
    @wraps(function, updated=())
    def load(*args: Any, **kwargs: Any) -> _Resource:
        with locks.setdefault(os.getpid(), threading.RLock()):
            return loaded(*args, **kwargs)

    clear = load.cache_clear

    def cache_clear() -> None:
        loaded.cache_clear()
        clear()

    load.cache_clear = cache_clear  # type: ignore[method-assign]
    return cast("_Loader[_Params, _Resource]", load)


def unchecked(function: _WordFunction) -> _WordFunction:
    """
    Getting a function of a word or of words of the tree without the check of its words

    Description:
        The functions of the tree check that they get TreeWord objects
        (check_tree_word). A library calls their unchecked versions on the words
        it takes from a tree itself, where the check would cost a call for every
        word; any other function comes back as it is

    Arguments:
        function (Callable): Function of the tree

    Returns:
        Callable: Function without the check

    Example:
        >>> from anyts.syntax_stats import base_dep
        >>> from anyts.utils import unchecked
        >>> fast_base_dep = unchecked(base_dep)
    """
    return cast(_WordFunction, getattr(function, "__unchecked__", function))


@takes_word
def has_feature(
    word: TreeWord, field: str, value: str, *, messages: Mapping[str, str] | None = None
) -> bool:
    """
    Checking whether a word carries a morphological feature with a given value

    Arguments:
        word (TreeWord): Word of the tree of a document
        field (str): Name of the feature of Universal Dependencies (VerbForm, Mood)
        value (str): Value of the feature (Part, Ger, Fin), one of several (Int of Int,Rel)
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        bool: Result of the check

    Raises:
        SourceTypeError: If the word is not a TreeWord
    """
    values = word.feats.get(field)
    return values is not None and value in values.split(",")


_has_feature = unchecked(has_feature)


@takes_word
def is_finite_verb(word: TreeWord, *, messages: Mapping[str, str] | None = None) -> bool:
    """
    Checking whether a word is a finite form of a verb

    Arguments:
        word (TreeWord): Word of the tree of a document
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        bool: Result of the check

    Raises:
        SourceTypeError: If the word is not a TreeWord
    """
    return word.upos == "VERB" and _has_feature(word, "VerbForm", "Fin")


_is_finite_verb = unchecked(is_finite_verb)


@takes_word
def is_infinitive(word: TreeWord, *, messages: Mapping[str, str] | None = None) -> bool:
    """
    Checking whether a word is an infinitive

    Arguments:
        word (TreeWord): Word of the tree of a document
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        bool: Result of the check

    Raises:
        SourceTypeError: If the word is not a TreeWord
    """
    return _has_feature(word, "VerbForm", "Inf")


_is_infinitive = unchecked(is_infinitive)


def safe_divide(num: float | int, den: float | int, *, default: float | int = 0) -> float:
    """
    Dividing two numbers safely

    Arguments:
        num (float|int): Numerator
        den (float|int): Denominator
        default (float|int): Value returned for a zero denominator

    Returns:
        float: Result of the division
    """
    if not den:
        return default
    return num / den


def safe_mean(values: Iterable[float], *, default: float = math.nan) -> float:
    """
    Computing the mean of numbers safely

    Arguments:
        values (iterable[float]): Numbers
        default (float): Value returned for no numbers

    Returns:
        float: Arithmetic mean
    """
    try:
        return fmean(values)
    except StatisticsError:
        return default


def shannon_entropy(
    counts: Mapping[Any, int], *, messages: Mapping[str, str] | None = None
) -> float:
    """
    Computing the Shannon entropy of a distribution by its counts

    Arguments:
        counts (dict[object, int]): Count of every value, such as a Counter
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Entropy in bits, 0 for one value and nan for no counts; a zero count is
            left out

    Raises:
        SourceTypeError: If the counts are not a mapping
        SourceError: If a count is negative, nan or infinite

    Example:
        >>> from anyts.utils import shannon_entropy
        >>> shannon_entropy({"a": 2, "b": 2})
        1.0
    """
    messages = _messages(messages)
    if not isinstance(counts, Mapping):
        raise SourceTypeError(messages["counts_type"].format(type=type(counts).__name__))
    for count in counts.values():
        if not math.isfinite(count) or count < 0:
            raise SourceError(messages["frequency_value"].format(value=count))
    total = sum(counts.values())
    if not total:
        return math.nan
    return (
        -sum(count / total * math.log2(count / total) for count in counts.values() if count) or 0.0
    )


def check_sequence(
    value: object, what: str = "words", *, ordered: bool = True, message: str | None = None
) -> None:
    """
    Checking that an argument is a sequence and not a text or an iterator

    Description:
        A set or a mapping holds every item once, in no order of the text, so it
        passes only with ordered=False, for a collection such as stop words

    Arguments:
        value (object): Value to check
        what (str): What is expected, for the message of the error
        ordered (bool): Whether the order and the repeats of the items matter
        message (str): Message of the error with the fields {type}, the type of the value,
            and {param}, what, in place of the English one

    Raises:
        SourceTypeError: If a string (of characters or bytes), an iterator, an
            object without iteration or without a length, a table (a
            two-dimensional array or a DataFrame) or, with ordered, a set or a
            mapping is passed

    Example:
        >>> from anyts.utils import check_sequence
        >>> check_sequence(["the", "cat"])
        >>> check_sequence({"the", "cat"}, "stop words", ordered=False)
        >>> check_sequence("the cat")
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: A list of words is expected, not a string
    """
    problem = _sequence_problem(value, what, ordered)
    if problem is not None:
        raise SourceTypeError(
            problem if message is None else message.format(type=type(value).__name__, param=what)
        )


def _sequence_problem(value: object, what: str, ordered: bool) -> str | None:
    """Why a value is no sequence of check_sequence, None for a sequence"""
    if isinstance(value, str | bytes | bytearray):
        return f"A list of {what} is expected, not a string"
    if isinstance(value, Iterator):
        return f"A list of {what} is expected, not an iterator"
    sized: object = value
    if not isinstance(value, Iterable) or not isinstance(sized, Sized):
        return f"A list of {what} is expected, not {type(value).__name__}"
    ndim = getattr(value, "ndim", 1)
    if ndim != 1:
        return f"A list of {what} is expected, not a {ndim}-dimensional {type(value).__name__}"
    if ordered and isinstance(value, Set | Mapping):
        return f"A list of {what} is expected, not {type(value).__name__}"
    return None


def _sliceable(values: Any) -> Any:
    """The values if they can be sliced, else a list of them (a deque, the values of a dict)"""
    try:
        values[:0]
    except (TypeError, KeyError, IndexError):
        return list(values)
    return values


def check_words(
    value: Iterable[object],
    what: str = "words",
    *,
    ordered: bool = True,
    message: str | None = None,
) -> None:
    """
    Checking that an argument is a list of words: a sequence of strings

    Arguments:
        value (object): Value to check
        what (str): What is expected, for the message of the error
        ordered (bool): Whether the order and the repeats of the words matter (check_sequence)
        message (str): Message of the error with the fields {type}, the type of the value or
            of the item that is not a string, and {param}, what, in place of the English one

    Raises:
        SourceTypeError: If the value fails check_sequence or holds an item
            that is not a string

    Example:
        >>> from anyts.utils import check_words
        >>> check_words(["the", "cat"])
        >>> check_words(["the", 3])
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: The words must be strings, not int
    """
    check_sequence(value, what, ordered=ordered, message=message)
    if not all(map(isinstance, value, repeat(str))):
        kind = type(next(item for item in value if not isinstance(item, str))).__name__
        raise SourceTypeError(
            f"The {what} must be strings, not {kind}"
            if message is None
            else message.format(type=kind, param=what)
        )


def check_word(value: object, what: str = "word", *, message: str | None = None) -> None:
    """
    Checking that an argument is a word: a string

    Arguments:
        value (object): Value to check
        what (str): What is expected, for the message of the error
        message (str): Message of the error with the fields {type}, the type of the value,
            and {param}, what, in place of the English one

    Raises:
        SourceTypeError: If the value is not a string

    Example:
        >>> from anyts.utils import check_word
        >>> check_word("cat")
        >>> check_word(["cat"])
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: The word must be a string, not list
    """
    if not isinstance(value, str):
        kind = type(value).__name__
        raise SourceTypeError(
            f"The {what} must be a string, not {kind}"
            if message is None
            else message.format(type=kind, param=what)
        )


def check_counts(value: object, *, messages: Mapping[str, str] | None = None) -> None:
    """
    Checking that an argument is a counter: a mapping of words to their frequencies

    Arguments:
        value (object): Value to check
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Raises:
        SourceTypeError: If the value is not a mapping, a word is not a string
            or a frequency is not a number
        SourceError: If a frequency is negative, nan or infinite

    Example:
        >>> from collections import Counter
        >>> from anyts.utils import check_counts
        >>> check_counts(Counter(["the", "cat", "the"]))
        >>> check_counts({"the": "2"})
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: The frequencies must be numbers, not str
    """
    messages = _messages(messages)
    if not isinstance(value, Mapping):
        raise SourceTypeError(messages["counts_type"].format(type=type(value).__name__))
    for word, count in value.items():
        if not isinstance(word, str):
            raise SourceTypeError(messages["counts_words"].format(type=type(word).__name__))
        _check_frequency(count, messages)


def _check_frequency(value: object, messages: Mapping[str, str]) -> float:
    """A frequency checked to be a finite number that is not negative"""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise SourceTypeError(messages["frequency_type"].format(type=type(value).__name__))
    if not math.isfinite(value) or value < 0:
        raise SourceError(messages["frequency_value"].format(value=value))
    return float(value)


def check_integer(value: object, what: str, *, message: str | None = None) -> None:
    """
    Checking that a parameter is an integer

    Description:
        A bool or a float, even a whole one, is not taken for an integer

    Arguments:
        value (object): Value to check
        what (str): Name of the parameter, for the message of the error
        message (str): Message of the error with the fields {type}, the type of the value,
            and {param}, what, in place of the English one

    Raises:
        ParameterError: If the value is not an integer

    Example:
        >>> from anyts.utils import check_integer
        >>> check_integer(5, "window size")
        >>> check_integer(5.0, "window size")
        Traceback (most recent call last):
        ...
        anyts.exceptions.ParameterError: The window size must be an integer, not float
    """
    if isinstance(value, bool) or not isinstance(value, Integral):
        kind = type(value).__name__
        raise ParameterError(
            f"The {what} must be an integer, not {kind}"
            if message is None
            else message.format(type=kind, param=what)
        )


def check_bool(value: object, what: str, *, message: str | None = None) -> None:
    """
    Checking that a parameter is a bool, a numpy bool included

    Arguments:
        value (object): Value to check
        what (str): Name of the parameter, for the message of the error
        message (str): Message of the error with the fields {type}, the type of the value,
            and {param}, what, in place of the English one

    Raises:
        ParameterError: If the value is not a bool

    Example:
        >>> from anyts.utils import check_bool
        >>> check_bool(True, "normalization")
        >>> check_bool("yes", "normalization")
        Traceback (most recent call last):
        ...
        anyts.exceptions.ParameterError: The normalization must be a bool, not str
    """
    numpy = sys.modules.get("numpy")
    if not (isinstance(value, bool) or (numpy is not None and isinstance(value, numpy.bool_))):
        kind = type(value).__name__
        raise ParameterError(
            f"The {what} must be a bool, not {kind}"
            if message is None
            else message.format(type=kind, param=what)
        )


def check_tree_word(value: object, *, message: str | None = None) -> None:
    """
    Checking that a value is a word of the tree of a document

    Arguments:
        value (object): Value to check
        message (str): Message of the error with the field {type}, the type of the value,
            in place of the English one

    Raises:
        SourceTypeError: If the value is not a TreeWord

    Example:
        >>> from anyts.utils import check_tree_word
        >>> check_tree_word("cat")
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: A TreeWord is expected, not str
    """
    if not isinstance(value, _tree_word_class()):
        kind = type(value).__name__
        raise SourceTypeError(
            f"A TreeWord is expected, not {kind}" if message is None else message.format(type=kind)
        )


@lru_cache(maxsize=1)
def _tree_word_class() -> type[TreeWord]:
    """The class TreeWord, imported once at the first check: the document imports this module"""
    from .document import TreeWord

    return TreeWord


def check_number(value: object, what: str, *, message: str | None = None) -> None:
    """
    Checking that a parameter is a finite real number

    Description:
        A bool is not taken for a number, nor are nan and infinity

    Arguments:
        value (object): Value to check
        what (str): Name of the parameter, for the message of the error
        message (str): Message of the error with the fields {type}, the type of the value or
            the value that is not finite, and {param}, what, in place of the English one

    Raises:
        ParameterError: If the value is not a finite real number

    Example:
        >>> from anyts.utils import check_number
        >>> check_number(0.95, "confidence level")
        >>> check_number("0.95", "confidence level")
        Traceback (most recent call last):
        ...
        anyts.exceptions.ParameterError: The confidence level must be a number, not str
    """
    if isinstance(value, bool) or not isinstance(value, Real):
        kind = type(value).__name__
        raise ParameterError(
            f"The {what} must be a number, not {kind}"
            if message is None
            else message.format(type=kind, param=what)
        )
    if not math.isfinite(value):
        raise ParameterError(
            f"The {what} must be a finite number, not {value}"
            if message is None
            else message.format(type=value, param=what)
        )


def check_count_params(*, messages: Mapping[str, str] | None = None, **counts: int) -> None:
    """
    Checking that the counts a formula takes are integers and not negative

    Arguments:
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default
        **counts: Counts by the names of their parameters

    Raises:
        ParameterError: If a count is not an integer or is negative

    Example:
        >>> from anyts.utils import check_count_params
        >>> check_count_params(n_words=100, n_sents=-1)
        Traceback (most recent call last):
        ...
        anyts.exceptions.ParameterError: The n_sents cannot be negative
    """
    messages = _messages(messages)
    for what, count in counts.items():
        check_integer(count, what, message=messages["integer_param"])
        if count < 0:
            raise ParameterError(messages["negative_param"].format(param=what))


def check_callable(value: object, what: str, *, message: str | None = None) -> None:
    """
    Checking that an argument is a function, such as a hook passed as a parameter

    Arguments:
        value (object): Value to check
        what (str): Name of the argument, for the message of the error
        message (str): Message of the error with the fields {type}, the type of the value,
            and {param}, what, in place of the English one

    Raises:
        SourceTypeError: If the value cannot be called

    Example:
        >>> from anyts.utils import check_callable
        >>> check_callable(str.lower, "normalization")
        >>> check_callable("lower", "normalization")
        Traceback (most recent call last):
        ...
        anyts.exceptions.SourceTypeError: The normalization must be callable, not str
    """
    if not callable(value):
        kind = type(value).__name__
        raise SourceTypeError(
            f"The {what} must be callable, not {kind}"
            if message is None
            else message.format(type=kind, param=what)
        )


def merge_labels(
    defaults: Mapping[str, str],
    labels: Mapping[str, str] | None,
    *,
    messages: Mapping[str, str] | None = None,
    **samples: object,
) -> dict[str, str]:
    """
    Merging the labels given for a plot over its default ones

    Description:
        A label not given keeps its default. A default with fields in braces is
        a format string: a label given for it may use only those fields, with a
        literal brace doubled ({{), and is tried on the samples of its fields,
        so that a wrong format spec fails before the plot. The other labels are
        taken as they are

    Arguments:
        defaults (dict[str, str]): Default labels by key
        labels (dict[str, str]): Labels given; None - the default ones
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default
        samples (object): Values of the fields of the format labels, of the types
            the plot gives them

    Returns:
        dict[str, str]: Labels by key

    Raises:
        ParameterError: If the labels are not a mapping of strings, have an
            unknown key, or a format label is not a format string of the fields
            of its default or does not format their values

    Example:
        >>> from anyts.utils import merge_labels
        >>> merge_labels({"title": "Plot", "xlabel": "x"}, {"title": "My plot"})
        {'title': 'My plot', 'xlabel': 'x'}
    """
    if labels is None:
        return dict(defaults)
    messages = _messages(messages)
    if not isinstance(labels, Mapping):
        raise ParameterError(messages["labels_type"].format(type=type(labels).__name__))
    unknown = [key for key in labels if key not in defaults]
    if unknown:
        raise ParameterError(
            messages["unknown_labels"].format(labels=unknown, available=tuple(defaults))
        )
    if not all(isinstance(label, str) for label in labels.values()):
        raise ParameterError(messages["labels_strings"])
    for key, label in labels.items():
        fields = _format_fields(defaults[key])
        if not fields:
            continue
        try:
            extra = _format_fields(label) - fields
        except ValueError as error:
            raise ParameterError(
                messages["label_format"].format(key=repr(key), error=error)
            ) from None
        if extra:
            raise ParameterError(
                messages["label_fields"].format(
                    key=repr(key), fields=sorted(extra), available=sorted(fields)
                )
            )
        if fields <= samples.keys():
            try:
                label.format(**samples)
            except (ValueError, TypeError, IndexError, KeyError, AttributeError) as error:
                raise ParameterError(
                    messages["label_values"].format(key=repr(key), error=error)
                ) from None
    return {**defaults, **labels}


def _format_fields(label: str) -> set[str]:
    """
    Names of the fields of a format string, those in the format specs included

    Raises:
        ValueError: If the string is not a format string or has an unknown conversion
    """
    fields = set()
    for _, name, spec, conversion in Formatter().parse(label):
        if name is None:
            continue
        if conversion not in (None, "r", "s", "a"):
            raise ValueError(f"Unknown conversion specifier {conversion}")
        fields.add(name)
        if spec:
            fields |= _format_fields(spec)
    return fields


def check_messages(
    messages: object,
    *,
    defaults: Mapping[str, str] = MESSAGES,
    retired: Collection[str] = RETIRED_MESSAGES,
) -> None:
    """
    Checking the messages of the errors a class of statistics raises

    Description:
        The messages must be complete, a string for every key of the defaults,
        so that an error never turns into a KeyError; a library merges its own
        over the defaults ({**MESSAGES, **own}). A key the core no longer reads
        (retired) is accepted, so that the messages of a library made for an
        older core still pass. A message whose default has fields in braces may
        use only those fields, with a literal brace doubled ({{); the others are
        taken as they are

    Arguments:
        messages (dict[str, str]): Messages by key
        defaults (dict[str, str]): Default messages by key
        retired (Collection[str]): Keys the core no longer reads

    Raises:
        ParameterError: If the messages are not a mapping of strings, lack a key
            of the defaults or have another that is not retired, or a format
            message has a field its default lacks or is not a format string

    Example:
        >>> from anyts.constants import MESSAGES
        >>> from anyts.utils import check_messages
        >>> check_messages({**MESSAGES, "no_words": "Il testo non contiene parole"})
    """
    if not isinstance(messages, Mapping):
        raise ParameterError(f"The messages must be a mapping, not {type(messages).__name__}")
    missing = [key for key in defaults if key not in messages]
    if missing:
        raise ParameterError(f"The messages lack the keys {missing}")
    unknown = [key for key in messages if key not in defaults and key not in retired]
    if unknown:
        raise ParameterError(f"Unknown messages: {unknown}. Available messages: {tuple(defaults)}")
    if not all(isinstance(message, str) for message in messages.values()):
        raise ParameterError("The messages must be strings")
    for key, default in defaults.items():
        fields = _format_fields(default)
        if not fields:
            continue
        try:
            extra = _format_fields(messages[key]) - fields
        except ValueError as error:
            raise ParameterError(f"The message {key!r} is not a format string: {error}") from None
        if extra:
            raise ParameterError(
                f"The message {key!r} has unknown fields {sorted(extra)}; "
                f"available fields: {sorted(fields)}"
            )


def _hook_words(owner: Any, hook: str, result: object) -> tuple[str, ...]:
    """Words a hook of a class returns, checked to be a sequence of strings, as a tuple"""
    words = tuple(result) if isinstance(result, Iterable) and not isinstance(result, str) else None
    if words is None or not all(map(isinstance, words, repeat(str))):
        wrong = result if words is None else next(w for w in words if not isinstance(w, str))
        raise SourceTypeError(
            owner.messages["hook_words"].format(
                hook=hook, cls=type(owner).__name__, type=type(wrong).__name__
            )
        )
    return words


def source_type_error(
    source: object, *, messages: Mapping[str, str] | None = None
) -> SourceTypeError:
    """
    Getting the error of a data source of a wrong type

    Description:
        The message source_type with the name of the type of the source

    Arguments:
        source (object): Data source
        messages (dict[str, str]): Messages by key, those of a class; MESSAGES by default

    Returns:
        SourceTypeError: Error to raise

    Example:
        >>> from anyts.utils import source_type_error
        >>> source_type_error(5)
        SourceTypeError('The data source cannot be of type int')
    """
    message = _messages(messages)["source_type"]
    return SourceTypeError(message.format(type=type(source).__name__))


class LazyPackage(ModuleType):
    """
    Package whose names are imported from their modules on first use

    Description:
        The class make_lazy gives a package. A name of its mapping is imported
        from its module when it is first read, so importing the package does
        not load the dependencies of every module; a module of the package is
        imported as its attribute too. A module named as one of its functions
        (zipf, kwic) leaves the function under that name in the package, as an
        eager import would. dir() lists the names of the mapping that __all__
        holds, all of them for a package without __all__, so that help() and
        inspect.getmembers() import only the public names. The imports of the
        names of every lazy package go one at a time, so that threads reading
        names first at once do not meet in a module half loaded by another; a
        thread that runs the body of a module it imports goes on without waiting,
        as a thread that imports may wait for that module
    """

    def __getattr__(self, name: str) -> Any:
        modules = self.__dict__["_MODULES"]
        if name in modules:
            module = f"{self.__name__}.{modules[name]}"
            with _lazy_import_lock():
                if name in self.__dict__:
                    return self.__dict__[name]
                # Python would take an AttributeError of the import for a missing name
                try:
                    value = getattr(import_module(module), name)
                except AttributeError as error:
                    raise ImportError(f"cannot import {name} from {module}: {error}") from error
                super().__setattr__(name, value)
            return value
        if name.isidentifier() and not name.startswith("__"):
            try:
                with _lazy_import_lock():
                    return import_module(f".{name}", self.__name__)
            except ModuleNotFoundError as error:
                if error.name != f"{self.__name__}.{name}":
                    raise
            except AttributeError as error:
                raise ImportError(f"cannot import {self.__name__}.{name}: {error}") from error
        raise AttributeError(f"module {self.__name__!r} has no attribute {name!r}")

    def __setattr__(self, name: str, value: Any) -> None:
        if isinstance(value, ModuleType) and name in self.__dict__.get("_MODULES", ()):
            return
        super().__setattr__(name, value)

    def __dir__(self) -> list[str]:
        names = self.__dict__["_MODULES"]
        if (public := self.__dict__.get("__all__")) is not None:
            names = [name for name in names if name in public]
        return sorted({*super().__dir__(), *names})


@contextmanager
def _lazy_import_lock() -> Iterator[None]:
    """The lock of the lazy imports; a thread that runs the body of a module it imports takes it
    only when it is free, since a thread that holds it may wait for the lock of that module"""
    acquired = _LAZY_IMPORT.acquire(blocking=not _imports_a_module())
    try:
        yield
    finally:
        if acquired:
            _LAZY_IMPORT.release()


def _imports_a_module() -> bool:
    """Whether the calling thread runs the body of a module it imports or reloads: a frame of
    _load_unlocked or _exec of the import system is on its stack, which from pkg import name at
    the top level does not put there"""
    frame: FrameType | None = sys._getframe(1)
    while frame is not None:
        code = frame.f_code
        if code.co_name in ("_load_unlocked", "_exec") and code.co_filename.startswith(
            "<frozen importlib._bootstrap"
        ):
            return True
        frame = frame.f_back
    return False


def make_lazy(name: str, modules: Mapping[str, str]) -> None:
    """
    Making a package import its names on first use

    Description:
        The package turns into a LazyPackage: every name of modules is imported
        from its module of the package when it is first read, so a light name
        does not load the dependencies of a heavy one (scipy, pandas). A
        package calls it at the end of its __init__ with its __name__; the names
        it imports itself stay as they are

    Arguments:
        name (str): Name of the package, imported
        modules (dict[str, str]): Module of the package by name

    Raises:
        SourceTypeError: If the name is not a string or modules is not a mapping of
            strings to strings
        ParameterError: If the name is not that of an imported package, a name of
            modules is not an identifier or a module is not a dotted name of them

    Example:
        >>> import anyts.visualizers
        >>> type(anyts.visualizers).__name__
        'LazyPackage'
    """
    check_word(name, "name of a lazy package")
    package = sys.modules.get(name)
    if package is None or not hasattr(package, "__path__"):
        raise ParameterError(f"{name!r} is not the name of an imported package")
    if not isinstance(modules, Mapping):
        raise SourceTypeError(
            f"The modules of a lazy package must be a mapping, not {type(modules).__name__}"
        )
    check_words(list(modules), "names of a lazy package")
    check_words(list(modules.values()), "modules of a lazy package")
    for key, module in modules.items():
        if not key.isidentifier() or not all(part.isidentifier() for part in module.split(".")):
            raise ParameterError(
                f"The lazy name {key!r} must be an identifier from a module of the package, "
                f"not {module!r}"
            )
    vars(package)["_MODULES"] = dict(modules)
    package.__class__ = LazyPackage


def _check_word_list(
    value: object,
    what: str,
    messages: Mapping[str, str],
    *,
    ordered: bool = True,
    items: bool = True,
    text: bool = False,
) -> None:
    """check_words (check_sequence without items) with the messages of a library, of the
    parameter or, with text, of one of its texts"""
    message = messages["text_words" if text else "words_param"]
    if items:
        check_words(value, what, ordered=ordered, message=message)  # type: ignore[arg-type]
    else:
        check_sequence(value, what, ordered=ordered, message=message)


def _check_corpus_words(words: Iterable[object], what: str, messages: Mapping[str, str]) -> None:
    """Checking the words of a corpus given as a list (check_words) or a list of such lists, and
    that they are no texts: most of them holding a space, as the sentences of a text with a
    sentence of one word among them, raise SourceTypeError, while a phrase of several words among
    the words passes"""
    _check_word_list(words, what, messages, items=False)
    holds_texts = _holds_texts(words)
    for text in cast(Iterable[Sequence[str]], words if holds_texts else [words]):
        _check_word_list(text, what, messages, text=holds_texts)
        if _WHITESPACE.search("".join(text)):
            spaced = sum(_WHITESPACE.search(word) is not None for word in text)
            if 2 * spaced > len(text):
                raise SourceTypeError(messages["words_texts"].format(param=what))


def _holds_texts(words: Iterable[object]) -> bool:
    """Whether a corpus is a list of texts by its first item, a sequence of its own rather than
    a word; the checks of the words refuse a list of both"""
    first = next(iter(words), None)
    return not isinstance(first, str) and isinstance(first, Iterable)
