from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from itertools import pairwise
from math import fsum, nan
from operator import attrgetter
from pathlib import Path
from statistics import fmean
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple

import numpy as np

from .constants import (
    COHESION_STATS_DESC,
    CONNECTOR_CLASSES,
    CONNECTOR_KINDS,
    CONNECTOR_PLACES,
    CONNECTOR_POS,
    CONTENT_UD_POS,
    MESSAGES,
    TEMPORAL_FEATURES,
)
from .document import Tree, TreeWord, _tree_once
from .exceptions import DataFileError, ParameterError, SourceError, SourceTypeError
from .extractors import SentsExtractor
from .stats import Stats
from .utils import (
    BLANK_LINE,
    LINE_BREAK,
    _is_mark_gap,
    _messages,
    check_bool,
    check_integer,
    check_messages,
    check_sequence,
    check_words,
    fold_form,
    has_words,
    safe_divide,
)

if TYPE_CHECKING:
    from anyseg import Document

_NO_POSITIONS: frozenset[int] = frozenset()
_PARAGRAPH_START = attrgetter("paragraph_start")
_CONNECTOR_BLOCKED = attrgetter("connector_blocked")
# The features of a word of a connector of several words, which counts as the connector alone
_PLAIN_WORD: dict[str, Any] = {
    "noun": False,
    "pronoun": False,
    "demonstrative": False,
    "argument": False,
    "content": False,
    "tense": None,
    "mood": None,
    "aspect": None,
}


class Overlap(NamedTuple):
    """
    Overlaps of the sentences of a text

    Attributes:
        adjacent (float): Share of adjacent pairs of sentences with a shared element
        all (float): Share of all pairs of sentences with a shared element
        prop_adjacent (float): Mean share of shared elements in adjacent pairs
        prop_all (float): Mean share of shared elements in all pairs
    """

    adjacent: float
    all: float
    prop_adjacent: float
    prop_all: float


class Connector(NamedTuple):
    """
    Occurrence of a connector in a sentence

    Attributes:
        sent (int): Number of the sentence
        start (int): Position of the first word of the connector in the sentence
        end (int): Position after the last word of the connector
        text (str): Connector as the dictionary writes it
        cls (str): Class of the connector
        kind (str): Kind of the connector
    """

    sent: int
    start: int
    end: int
    text: str
    cls: str
    kind: str


class ConnectorMatcher:
    """
    Search of the connectors of a dictionary in the sentences of a text

    Description:
        A connector is matched by the normalized forms of its words (normalize),
        the longest one at every position, without overlaps; a period or a
        hyphen inside a connector may be split off by the tokenizer (e.g. as
        e, g), and the period of an abbreviation may stay with any of its
        parts, as in the tokens of UD (e., g.).
        The context rules of a language are class attributes, empty by default
        apart from the parts of speech of a one-word connector (pos_tags)

    Arguments:
        connectors (dict[str, tuple[str, str]]): Class and kind by connector

    Methods:
        normalize: Normalized form of a word or a connector
        find: Finding the connectors of a sentence
        is_subordinator: Whether a connector ties its clause or phrase to its own sentence

    Class attributes:
        classes (tuple[str, ...]): Classes of the connectors (CONNECTOR_CLASSES)
        kinds (tuple[str, ...]): Kinds of the connectors (CONNECTOR_KINDS)
        pos_tags (frozenset[str]): Parts of speech of a one-word connector (CONNECTOR_POS)
        pos_extra (dict[str, frozenset[str]]): Parts of speech of a one-word connector
            on top of pos_tags by its normalized form
        not_after_pos (frozenset[str]): Parts of speech of the previous word that make
            a one-word connector no connector
        start_only_pos (frozenset[str]): Parts of speech of a one-word connector that
            counts only at the start of a sentence
        blocked_after (dict[str, frozenset[str]]): Words after a connector, by its text,
            that make it no connector
        blocked_before (dict[str, frozenset[str]]): Words before a connector, by its text,
            that make it no connector
        blocked_after_pos (dict[str, frozenset[str]]): Parts of speech of the word after
            a connector, by its text, that make it no connector
        not_at_start (frozenset[str]): Connectors, by their text, that do not count at the
            start of a sentence
        only_after (dict[str, frozenset[str]]): Connectors, by their text, that count
            inside a sentence only after these words
        read_through_marks (frozenset[str]): Connectors, by their text, whose rules
            read the words before and after them through a punctuation mark
        split_by_marks (frozenset[str]): Connectors, by their text, that a punctuation
            mark between their words makes no connector
        subordinators (frozenset[str]): Connectors, by their text, that are
            subordinating conjunctions or prepositions besides the one-word ones
            tagged SCONJ or ADP
        parcellation (frozenset[str]): Connectors, by their text, that are no
            subordinators whatever their part of speech: a sentence they open is
            linked to the one before (parcellation)
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Raises:
        SourceTypeError: If the connectors are not a dictionary of a phrase and a pair
            of strings, or normalize does not return a string; when a class is defined,
            if its rules are not collections of strings or mappings of strings to them
        ParameterError: If a connector has an unknown class or kind; when a class is
            defined, if a class or a kind takes the name inter or intra of the
            densities by place (CohesionStats)

    Example:
        >>> from anyts.cohesion_stats import ConnectorMatcher
        >>> class Matcher(ConnectorMatcher):
        ...     blocked_after = {"before": frozenset({"the"})}
        >>> matcher = Matcher({
        ...     "however": ("adversative", "secondary"),
        ...     "before": ("temporal", "primary"),
        ...     "on the other hand": ("adversative", "secondary"),
        ... })
        >>> [c.text for c in matcher.find("On the other hand he left before".split())]
        ['on the other hand', 'before']
        >>> matcher.find("He left before the end".split())
        []
    """

    classes: ClassVar[tuple[str, ...]] = CONNECTOR_CLASSES
    kinds: ClassVar[tuple[str, ...]] = CONNECTOR_KINDS
    pos_tags: ClassVar[frozenset[str]] = CONNECTOR_POS
    pos_extra: ClassVar[Mapping[str, frozenset[str]]] = {}
    not_after_pos: ClassVar[frozenset[str]] = frozenset()
    start_only_pos: ClassVar[frozenset[str]] = frozenset()
    blocked_after: ClassVar[Mapping[str, frozenset[str]]] = {}
    blocked_before: ClassVar[Mapping[str, frozenset[str]]] = {}
    blocked_after_pos: ClassVar[Mapping[str, frozenset[str]]] = {}
    not_at_start: ClassVar[frozenset[str]] = frozenset()
    only_after: ClassVar[Mapping[str, frozenset[str]]] = {}
    read_through_marks: ClassVar[frozenset[str]] = frozenset()
    split_by_marks: ClassVar[frozenset[str]] = frozenset()
    subordinators: ClassVar[frozenset[str]] = frozenset()
    parcellation: ClassVar[frozenset[str]] = frozenset()
    messages: ClassVar[Mapping[str, str]] = MESSAGES

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        check_messages(cls.messages)
        for name in ("classes", "kinds"):
            check_words(getattr(cls, name), name)
            if reserved := [place for place in CONNECTOR_PLACES if place in getattr(cls, name)]:
                raise ParameterError(
                    f"The {name} of {cls.__name__} cannot be named {', '.join(reserved)}, "
                    "the names of the connectors by place"
                )
        for name in (
            "pos_tags",
            "not_after_pos",
            "start_only_pos",
            "not_at_start",
            "read_through_marks",
            "split_by_marks",
            "subordinators",
            "parcellation",
        ):
            check_words(getattr(cls, name), name, ordered=False)
        for name in (
            "pos_extra",
            "blocked_after",
            "blocked_before",
            "blocked_after_pos",
            "only_after",
        ):
            rules = getattr(cls, name)
            if not isinstance(rules, Mapping):
                raise SourceTypeError(
                    f"The {name} of {cls.__name__} must be a mapping, not {type(rules).__name__}"
                )
            check_words(list(rules), f"connectors of {name}")
            for words in rules.values():
                check_words(words, name, ordered=False)

    def __init__(self, connectors: Mapping[str, tuple[str, str]]):
        if not isinstance(connectors, Mapping):
            raise SourceTypeError(self.messages["connector_dict"])
        self._entries: dict[str, tuple[str, str, str, str]] = {}
        patterns: dict[str, set[tuple[str, ...]]] = {}
        for connector, value in connectors.items():
            if not (
                isinstance(connector, str)
                and isinstance(value, tuple | list)
                and len(value) == 2
                and all(isinstance(item, str) for item in value)
            ):
                raise SourceTypeError(
                    self.messages["connector_entry"].format(connector=repr(connector))
                )
            cls, kind = value
            if cls not in self.classes or kind not in self.kinds:
                raise ParameterError(self.messages["connector_class"].format(cls=cls, kind=kind))
            normalized = self.normalize(connector)
            if not isinstance(normalized, str):
                raise SourceTypeError(
                    self.messages["hook_string"].format(
                        hook="normalize", cls=type(self).__name__, type=type(normalized).__name__
                    )
                )
            key = " ".join(normalized.split())
            split = " ".join(key.replace("-", " ").replace(".", " ").split())
            # Tokens of UD may keep the period of each part of an abbreviation (e., g.)
            dotted = " ".join(key.replace(".", ". ").split())
            for variant in (key, split, dotted):
                # A spelling of the dictionary wins over a variant of another spelling
                if variant and (variant == key or variant not in self._entries):
                    self._entries[variant] = (connector, key, cls, kind)
                    pattern = tuple(variant.split())
                    patterns.setdefault(pattern[0], set()).add(pattern)
        self._by_first = {
            first: tuple(sorted(group, key=lambda pattern: (-len(pattern), pattern)))
            for first, group in patterns.items()
        }
        # The rules by the normalized text of a connector, as the dictionary is matched
        self._blocked_after = self._normalized_rules(self.blocked_after)
        self._blocked_before = self._normalized_rules(self.blocked_before)
        self._blocked_after_pos = self._normalized_rules(self.blocked_after_pos)
        self._only_after = self._normalized_rules(self.only_after)
        self._not_at_start = frozenset(map(self._key, self.not_at_start))
        self._read_through_marks = frozenset(map(self._key, self.read_through_marks))
        self._split_by_marks = frozenset(map(self._key, self.split_by_marks))
        self._subordinators = frozenset(map(self._key, self.subordinators))
        self._parcellation = frozenset(map(self._key, self.parcellation))

    def _key(self, text: str) -> str:
        """Normalized text of a connector, the key of the dictionary and of the rules"""
        return " ".join(self.normalize(text).split())

    def _normalized_rules(self, rules: Mapping[str, frozenset[str]]) -> dict[str, frozenset[str]]:
        """Rules of the connectors by their normalized text"""
        return {self._key(text): words for text, words in rules.items()}

    def normalize(self, text: str, /) -> str:
        """
        Getting the normalized form of a word or a connector

        Description:
            fold_form by default; a library overrides the method for the
            letters its texts write in two ways

        Arguments:
            text (str): Word or connector

        Returns:
            str: Normalized form
        """
        return fold_form(text)

    def find(
        self,
        words: Sequence[str],
        *,
        sent_index: int = 0,
        pos: Sequence[str | None] | None = None,
        breaks: Collection[int] | None = None,
        blocked: Collection[int] | None = None,
    ) -> list[Connector]:
        """
        Finding the connectors of a sentence

        Description:
            The rules read the neighbours of a connector through no punctuation
            mark, unless it is one of read_through_marks: with the positions of
            the marks, a word after a comma neither blocks nor lets the connector
            before it count (so, it is late); a mark between the words of a
            connector of split_by_marks makes it none. No connector starts at a
            word of blocked, which a language rules out by more than the words
            and their parts of speech, such as its parse

        Arguments:
            words (list[str]): Words of the sentence without punctuation, the first
                one its start
            sent_index (int): Number of the sentence, written into the occurrences
            pos (list[str]): Parts of speech of the words, None for a word without one;
                without them the rules that read a part of speech are skipped
            breaks (set[int]): Positions of the words a punctuation mark stands
                before; without them the words are read as adjacent
            blocked (set[int]): Positions of the words no connector starts at;
                without them a connector may start at any word

        Returns:
            list[Connector]: Occurrences of the connectors in the order of the words

        Raises:
            SourceTypeError: If the words are not a list of strings, the parts of
                speech are not a list of strings and None, or the positions of the
                marks or of the blocked words are not a collection
            ParameterError: If the number of the sentence or a position is not an
                integer, a position of a mark is not that of a word after the first,
                a blocked position is not that of a word, or the parts of speech are
                not as many as the words
        """
        messages = self.messages
        check_words(words, message=messages["connector_words"])
        check_integer(
            sent_index, "number of the sentence", message=messages["connector_sent_index"]
        )
        if pos is not None:
            check_sequence(pos, "parts of speech", message=messages["connector_pos_list"])
            for tag in pos:
                if tag is not None and not isinstance(tag, str):
                    raise SourceTypeError(
                        messages["connector_pos_type"].format(type=type(tag).__name__)
                    )
            if len(pos) != len(words):
                raise ParameterError(messages["connector_pos"])
        marks = self._positions(
            breaks,
            1,
            len(words),
            ("positions of the marks", "position of a mark"),
            ("connector_breaks_type", "connector_breaks", "connector_breaks_short"),
        )
        starts = self._positions(
            blocked,
            0,
            len(words),
            ("positions of the blocked words", "position of a blocked word"),
            ("connector_blocked_type", "connector_blocked", "connector_blocked_empty"),
        )
        return self._find(words, sent_index, pos, marks, starts)

    def _positions(
        self,
        positions: Collection[int] | None,
        first: int,
        size: int,
        names: tuple[str, str],
        keys: tuple[str, str, str],
    ) -> frozenset[int]:
        """Positions of the words from first to the last one, checked: names of the positions
        and of one position for the checks, keys of the messages of positions of a wrong type, of
        a position out of range and of a sentence without such positions"""
        if positions is None:
            return frozenset()
        kind, outside, none = keys
        message = self.messages[kind]
        check_sequence(positions, names[0], ordered=False, message=message)
        for position in positions:
            check_integer(position, names[1], message=message)
            if not first <= position < size:
                raise ParameterError(
                    self.messages[outside].format(last=size - 1, position=position)
                    if size > first
                    else self.messages[none].format(position=position)
                )
        return frozenset(positions)

    def is_subordinator(self, connector: Connector, *, pos: str | None = None) -> bool:
        """
        Checking whether a connector ties its clause or phrase to its own sentence

        Description:
            A connector of subordinators, or a one-word connector whose part of
            speech is SCONJ or ADP, but none of parcellation: the clause of a
            subordinating conjunction and the phrase of a preposition belong to
            the sentence of the connector, wherever it stands

        Arguments:
            connector (Connector): Occurrence of a connector
            pos (str): Part of speech of its first word, None when unknown

        Returns:
            bool: Result of the check

        Raises:
            SourceTypeError: If the connector is not a Connector
        """
        if not isinstance(connector, Connector):
            raise SourceTypeError(
                self.messages["connector_type"].format(type=type(connector).__name__)
            )
        key = self._key(connector.text)
        if key in self._parcellation:
            return False
        return key in self._subordinators or (
            connector.end - connector.start == 1 and pos in ("SCONJ", "ADP")
        )

    def _find(
        self,
        words: Sequence[str],
        sent_index: int,
        pos: Sequence[str | None] | None,
        breaks: frozenset[int] = frozenset(),
        blocked: frozenset[int] = frozenset(),
    ) -> list[Connector]:
        """Connectors of a sentence whose words, parts of speech and positions are checked"""
        normalized = [self.normalize(word) for word in words]
        # The words without the period of a part of an abbreviation, kept by some parts ("e", "g.")
        bare = [word.removesuffix(".") if len(word) > 1 else word for word in normalized]
        found = []
        position = 0
        while position < len(normalized):
            patterns = (
                () if position in blocked else self._patterns(normalized[position], bare[position])
            )
            for pattern in patterns:
                end = position + len(pattern)
                if tuple(normalized[position:end]) != pattern and (
                    len(pattern) == 1 or tuple(bare[position:end]) != pattern
                ):
                    continue
                text, key, cls, kind = self._entries[" ".join(pattern)]
                if key in self._split_by_marks and not breaks.isdisjoint(range(position + 1, end)):
                    continue
                marks = frozenset() if key in self._read_through_marks else breaks
                if self._is_blocked(key, normalized, position, end, pos, marks):
                    continue
                if (
                    len(pattern) == 1
                    and pos is not None
                    and not self._is_pos(pattern[0], pos, position, marks)
                ):
                    continue
                found.append(Connector(sent_index, position, end, text, cls, kind))
                position = end
                break
            else:
                position += 1
        return found

    def _patterns(self, word: str, bare: str) -> tuple[tuple[str, ...], ...]:
        """Patterns of the connectors that start with a word or with it without its period,
        the longest first; of the same length, those of the word as it is first"""
        patterns = self._by_first.get(word, ())
        if bare == word or bare not in self._by_first:
            return patterns
        return tuple(sorted((*patterns, *self._by_first[bare]), key=len, reverse=True))

    def _is_blocked(
        self,
        key: str,
        words: Sequence[str],
        position: int,
        end: int,
        pos: Sequence[str | None] | None,
        breaks: frozenset[int],
    ) -> bool:
        """Whether the context of the words of a connector makes them no connector"""
        # A punctuation mark cuts the connector off its neighbour on that side
        after = end < len(words) and end not in breaks
        before = position > 0 and position not in breaks
        if after and words[end] in self._blocked_after.get(key, ()):
            return True
        if before and words[position - 1] in self._blocked_before.get(key, ()):
            return True
        if position == 0 and key in self._not_at_start:
            return True
        if before and key in self._only_after and words[position - 1] not in self._only_after[key]:
            return True
        if not after or pos is None:
            return False
        return pos[end] in self._blocked_after_pos.get(key, ())

    def _is_pos(
        self, word: str, pos: Sequence[str | None], position: int, breaks: frozenset[int]
    ) -> bool:
        """Whether the part of speech of a one-word connector lets it count"""
        tag = pos[position]
        if tag is None:
            return True
        if position and position not in breaks and pos[position - 1] in self.not_after_pos:
            return False
        if tag in self.start_only_pos:
            return position == 0
        return tag in self.pos_tags or tag in self.pos_extra.get(word, ())


def read_connectors(
    path: str | Path, *, messages: Mapping[str, str] | None = None
) -> Mapping[str, tuple[str, str]]:
    """
    Reading a dictionary of connectors from a table

    Description:
        The lines of a UTF-8 file after its heading: a connector, its class and its
        kind, separated by tabs

    Arguments:
        path (str|Path): Path to the file
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        Mapping[str, tuple[str, str]]: Class and kind by connector, read-only

    Raises:
        SourceTypeError: If the path is neither a string nor a Path
        DataFileError: If a line has other than three columns

    Example:
        >>> from anyts.cohesion_stats import read_connectors
        >>> connectors = read_connectors("connectors.tsv")  # doctest: +SKIP
        >>> connectors["however"]  # doctest: +SKIP
        ('adversative', 'secondary')
    """
    messages = _messages(messages)
    if not isinstance(path, str | Path):
        raise SourceTypeError(messages["path_type"].format(type=type(path).__name__))
    connectors = {}
    with Path(path).open(encoding="utf-8") as file:
        next(file, None)
        for number, line in enumerate(file, 2):
            columns = line.rstrip("\n").split("\t")
            if len(columns) != 3:
                raise DataFileError(messages["connectors_line"].format(path=path, line=number))
            connectors[columns[0]] = (columns[1], columns[2])
    return MappingProxyType(connectors)


class CohesionWord(NamedTuple):
    """
    Word of a text for the cohesion statistics

    Attributes:
        word (str): Word as the text writes it
        lemma (str): Lemma by which the sentences are compared
        pos (str|None): Part of speech of Universal Dependencies for the rules of the
            connectors, None when unknown
        noun (bool): Whether the word is a noun
        pronoun (bool): Whether the word is a pronoun
        demonstrative (bool): Whether the word is a demonstrative
        argument (bool): Whether the word is an argument - a noun or a pronoun
        content (bool): Whether the word is a content word
        tense (str|None): Tense of a verb form
        mood (str|None): Mood of a verb form
        aspect (str|None): Aspect of a verb form
        break_before (bool): Whether a punctuation mark stands between the word and
            the one before it, which the rules of the connectors do not read through
        connector_blocked (bool): Whether no connector starts at the word, by a rule of
            the language that reads more than the words and their parts of speech, such
            as its parse (word_info of a library)
        paragraph_start (bool): Whether a line break stands between the word and the one
            before it (a blank line with blank_lines), the start of a paragraph
        token (str|None): Text of the multiword token the word opens (del of de and el),
            an empty string for the other words of that token, None for a word that is a
            token of its own; the connectors are found in the text of the tokens
    """

    word: str
    lemma: str
    pos: str | None
    noun: bool
    pronoun: bool
    demonstrative: bool
    argument: bool
    content: bool
    tense: str | None = None
    mood: str | None = None
    aspect: str | None = None
    break_before: bool = False
    connector_blocked: bool = False
    paragraph_start: bool = False
    token: str | None = None


class CohesionStats(Stats):
    """
    Base of the cohesion statistics of a text

    Description:
        Cohesion in the manner of Coh-Metrix: the overlap of the nouns, of the
        arguments and of the content words between sentences, the givenness,
        the temporal cohesion and the connectors of a dictionary per 1000
        words. The sentences are compared by lemmas. The words of a connector
        of several words (por lo tanto, es decir) count as the connector alone:
        they are no nouns, pronouns or content words, its anaphors included
        (eso of por eso), and give no tense, mood or aspect.
        A language library subclasses the class and sets its hooks; by default
        the words are those of the tree of the document of parse (get_tree)
        with their parts of speech, lemmas and features of Universal
        Dependencies, and there are no connectors.
        get_stats, to_dataframe, print_stats and describe come from Stats

    References:
        https://doi.org/10.1017/CBO9780511894664 (McNamara et al. 2014, Coh-Metrix)
        https://doi.org/10.3758/s13428-015-0651-7 (Crossley et al. 2016, TAACO)

    Arguments:
        source (str|Document): Data source (a string or a Document object)
        sents_extractor (SentsExtractor): Sentence extraction tool; given, it splits the
            text in place of the sentences of the document, found in the text in order
        connectors (dict[str, tuple[str, str]]): Class and kind by connector;
            load_connectors() by default
        blank_lines (bool): Start the paragraphs after the blank lines alone, for a text
            whose lines are wrapped inside its paragraphs; after every line break by
            default

    Attributes:
        sents_extractor (SentsExtractor|None): Sentence extraction tool given
        blank_lines (bool): Whether the paragraphs start after the blank lines alone
        words (tuple[tuple[str, ...], ...]): Words of every sentence with words
        lemmas (tuple[tuple[str, ...], ...]): Lemmas of every sentence with words
        n_sents (int): Number of sentences with words
        n_paragraphs (int): Number of paragraphs - lines of the text (parts between blank
            lines with blank_lines) with content words; a line without them, such as the
            number of a chapter, joins the next one
        n_words (int): Number of words
        n_nouns (int): Number of nouns
        n_pronouns (int): Number of pronouns
        n_demonstratives (int): Number of demonstratives
        n_content_words (int): Number of content words
        n_given (int): Number of content words whose lemma was used before
        n_connectors (int): Number of connectors
        n_inter_connectors (int): Number of the connectors linking a sentence to the
            ones before
        connector_spans (tuple[Connector]): Occurrences of the connectors
        c_connectors (dict[str, int]): Number of the occurrences by connector
        noun_overlap_adjacent (float): Share of adjacent pairs of sentences sharing a noun
        noun_overlap_all (float): Share of all pairs of sentences sharing a noun
        argument_overlap_adjacent (float): Share of adjacent pairs sharing a noun or a pronoun
        argument_overlap_all (float): Share of all pairs sharing a noun or a pronoun
        content_overlap_adjacent (float): Share of adjacent pairs sharing a content word
        content_overlap_all (float): Share of all pairs sharing a content word
        content_overlap_prop_adjacent (float): Mean share of shared content words in
            adjacent pairs of sentences
        content_overlap_prop_all (float): Mean share of shared content words in all pairs
        noun_overlap_2_sent, argument_overlap_2_sent, content_overlap_2_sent (float):
            Shares of the nouns, the arguments and the content words of a sentence
            repeated in one of the next two sentences (calc_forward_overlap)
        noun_overlap_para, argument_overlap_para, content_overlap_para (float): The same
            for a paragraph and the next one
        p_pronouns (float): Share of pronouns among the words
        pronoun_noun_ratio (float): Ratio of the pronouns to the nouns
        p_demonstratives (float): Share of demonstratives among the words
        p_given (float): Share of content words whose lemma was used before in the text
        tense_repetition (float): Share of adjacent pairs of sentences with the same
            dominant tense
        mood_repetition (float): The same for the mood
        aspect_repetition (float): The same for the aspect
        temporal_cohesion (float): Mean of the repetitions of temporal_features
        connectors (float): Connectors per 1000 words
        connectors_inter (float): Inter-sentential connectors per 1000 words: those
            opening a sentence, unless a subordinator by is_subordinator of the
            matcher, whose clause or phrase belongs to the same sentence
        connectors_intra (float): Intra-sentential connectors per 1000 words, the
            others
        connectors_<class>, connectors_<kind> (float): Connectors of every class and
            kind of the matcher per 1000 words: connectors_causal, ...,
            connectors_primary, connectors_secondary by default; a matcher with
            other classes or kinds needs a stats_desc of its own

    Methods:
        analyze: Words of the sentences of a source with their features
        word_info: Features of a word of the tree
        load_connectors: Dictionary of the connectors of the language
        connector_matcher: Matcher of the dictionary of the class, built once

    Class attributes:
        connector_matcher_class (type): Class that finds the connectors (ConnectorMatcher)
        requires_pos (bool): Whether the source must carry parts of speech, which the
            default word_info reads
        requires_lemmas (bool): Whether the source must carry lemmas, which the default
            word_info reads
        temporal_features (tuple[str, ...]): Features of the verbs whose repetitions
            make the temporal cohesion: one or more of tense, mood, aspect
        stats_desc (dict[str, str]): Statistics of get_stats and their descriptions for
            print_stats

    Raises:
        SourceTypeError: If the extractor is of another type, the source is neither a
            string nor a Document object, parse does not return a Document,
            analyze does not give sentences of CohesionWord objects, or the connectors
            are not a dictionary of phrases and pairs of strings
        SourceError: If the words of the source have no parts of speech when
            requires_pos or no lemmas when requires_lemmas (analyze), or there are no
            words
        ParameterError: If a connector has an unknown class or kind; when a class is
            defined, if its temporal features are not one or more distinct known ones
            or its connector_matcher_class is not a subclass of ConnectorMatcher
    """

    annotations: ClassVar[tuple[str, ...]] = ("upos", "lemma", "feats")
    connector_matcher_class: ClassVar[type[ConnectorMatcher]] = ConnectorMatcher
    requires_pos: ClassVar[bool] = True
    requires_lemmas: ClassVar[bool] = True
    temporal_features: ClassVar[tuple[str, ...]] = ("tense", "aspect")
    stats_desc: ClassVar[Mapping[str, str]] = COHESION_STATS_DESC
    # Cohesion is between sentences, so a part is a line, a paragraph of the class by default,
    # or the sentences between blank lines
    part_kinds: ClassVar[tuple[str, ...]] = ("lines", "paragraphs")
    _connector_matcher: ClassVar[ConnectorMatcher | None] = None
    # The densities of the default classes and kinds, set by name with those of the matcher
    connectors_causal: float
    connectors_adversative: float
    connectors_concessive: float
    connectors_temporal: float
    connectors_additive: float
    connectors_conditional: float
    connectors_reformulative: float
    connectors_primary: float
    connectors_secondary: float

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        features = cls.temporal_features
        if (
            not isinstance(features, tuple)
            or not features
            or not all(isinstance(name, str) and name in TEMPORAL_FEATURES for name in features)
            or len(set(features)) != len(features)
        ):
            raise ParameterError(
                cls.messages["temporal_features"].format(
                    cls=cls.__name__, features=TEMPORAL_FEATURES, value=repr(features)
                )
            )
        matcher = cls.connector_matcher_class
        if not (isinstance(matcher, type) and issubclass(matcher, ConnectorMatcher)):
            raise ParameterError(
                cls.messages["matcher_class"].format(cls=cls.__name__, value=repr(matcher))
            )

    def __init__(
        self,
        source: str | Document,
        *,
        sents_extractor: SentsExtractor | None = None,
        connectors: Mapping[str, tuple[str, str]] | None = None,
        blank_lines: bool = False,
    ):
        messages = self.messages
        if sents_extractor is not None and not isinstance(sents_extractor, SentsExtractor):
            raise SourceTypeError(messages["sents_extractor_type"])
        check_bool(blank_lines, "blank_lines", message=messages["bool_param"])
        self.sents_extractor = sents_extractor
        self.blank_lines = blank_lines
        matcher = (
            self.connector_matcher()
            if connectors is None
            else self.connector_matcher_class(connectors)
        )
        found = self.analyze(source)
        found_sents = [
            tuple(sent) if isinstance(sent, Iterable) else (sent,)
            for sent in (found if isinstance(found, Iterable) else [found])
        ]
        for item in (word for sent in found_sents for word in sent):
            if not isinstance(item, CohesionWord):
                raise SourceTypeError(
                    messages["hook_cohesion_words"].format(
                        hook="analyze", cls=type(self).__name__, type=type(item).__name__
                    )
                )
        sents = [sent for sent in found_sents if sent]
        if not sents:
            raise SourceError(messages["no_words"])
        self.words = tuple(tuple(word.word for word in sent) for sent in sents)
        self.lemmas = tuple(tuple(word.lemma for word in sent) for sent in sents)
        self.n_sents = len(sents)
        self.n_words = sum(len(sent) for sent in sents)
        self.connector_spans = tuple(
            connector
            for index, sent in enumerate(sents)
            for connector in _sentence_connectors(matcher, index, sent)
        )
        sents = _without_connector_words(sents, self.connector_spans)

        nouns = [frozenset(word.lemma for word in sent if word.noun) for sent in sents]
        arguments = [frozenset(word.lemma for word in sent if word.argument) for sent in sents]
        content = [[word.lemma for word in sent if word.content] for sent in sents]
        self.n_nouns = sum(1 for sent in sents for word in sent if word.noun)
        self.n_pronouns = sum(1 for sent in sents for word in sent if word.pronoun)
        self.n_demonstratives = sum(1 for sent in sents for word in sent if word.demonstrative)
        self.n_content_words = sum(len(sent) for sent in content)
        self.n_given = count_given(content)

        content_sets = [frozenset(sent) for sent in content]
        noun_overlap = calc_overlaps(nouns, proportional=False)
        argument_overlap = calc_overlaps(arguments, proportional=False)
        content_overlap = calc_overlaps(content_sets)
        self.noun_overlap_adjacent = noun_overlap.adjacent
        self.noun_overlap_all = noun_overlap.all
        self.argument_overlap_adjacent = argument_overlap.adjacent
        self.argument_overlap_all = argument_overlap.all
        self.content_overlap_adjacent = content_overlap.adjacent
        self.content_overlap_all = content_overlap.all
        self.content_overlap_prop_adjacent = content_overlap.prop_adjacent
        self.content_overlap_prop_all = content_overlap.prop_all
        segments = {"noun": nouns, "argument": arguments, "content": content_sets}
        paragraphs = _paragraph_sets(segments, _paragraph_breaks(sents))
        self.n_paragraphs = len(paragraphs["content"])
        self.noun_overlap_2_sent = _forward_overlap(nouns, 2)
        self.argument_overlap_2_sent = _forward_overlap(arguments, 2)
        self.content_overlap_2_sent = _forward_overlap(content_sets, 2)
        self.noun_overlap_para = _forward_overlap(paragraphs["noun"], 1)
        self.argument_overlap_para = _forward_overlap(paragraphs["argument"], 1)
        self.content_overlap_para = _forward_overlap(paragraphs["content"], 1)
        self.p_pronouns = self.n_pronouns / self.n_words
        self.pronoun_noun_ratio = safe_divide(self.n_pronouns, self.n_nouns, default=nan)
        self.p_demonstratives = self.n_demonstratives / self.n_words
        self.p_given = safe_divide(self.n_given, self.n_content_words, default=nan)
        self.tense_repetition = calc_repetition(
            [[word.tense for word in sent if word.tense] for sent in sents]
        )
        self.mood_repetition = calc_repetition(
            [[word.mood for word in sent if word.mood] for sent in sents]
        )
        self.aspect_repetition = calc_repetition(
            [[word.aspect for word in sent if word.aspect] for sent in sents]
        )
        self.temporal_cohesion = fmean(
            getattr(self, f"{feature}_repetition") for feature in self.temporal_features
        )

        self.n_connectors = len(self.connector_spans)
        self.n_inter_connectors = sum(
            1
            for connector in self.connector_spans
            if connector.start == 0
            and not matcher.is_subordinator(connector, pos=sents[connector.sent][0].pos)
        )
        self.c_connectors = dict(
            sorted(Counter(connector.text for connector in self.connector_spans).items())
        )
        per_1000 = 1000 / self.n_words
        classes = Counter(connector.cls for connector in self.connector_spans)
        kinds = Counter(connector.kind for connector in self.connector_spans)
        self.connectors = self.n_connectors * per_1000
        self.connectors_inter = self.n_inter_connectors * per_1000
        self.connectors_intra = (self.n_connectors - self.n_inter_connectors) * per_1000
        for name in matcher.classes:
            setattr(self, f"connectors_{name}", classes[name] * per_1000)
        for name in matcher.kinds:
            setattr(self, f"connectors_{name}", kinds[name] * per_1000)

    def analyze(self, source: str | Document, /) -> Iterable[Sequence[CohesionWord]]:
        """
        Getting the words of the sentences of a source with their features

        Description:
            The words of the tree of the document of parse (get_tree) with a
            letter or a digit, sentence by sentence - those of the document, or
            those of sents_extractor over its text when one is given - with the
            features of word_info. A word gets break_before when a punctuation
            mark stands between it and the word before in its sentence (except a
            quote, an apostrophe, an invisible separator and a hyphen joining two
            parts of a word), paragraph_start when a line break (LINE_BREAK)
            does, or a blank line (BLANK_LINE) with blank_lines, between the
            words of the sentences, and the words of a multiword token get its
            text in token. The tree of a string or a Document is released after
            the analysis, and word_info is not to keep a word of it; a library
            that reads the features another way overrides it

        Arguments:
            source (str|Document): Data source

        Returns:
            iterable[list[CohesionWord]]: Words of every sentence

        Raises:
            SourceTypeError: If the source is neither a string nor a Document object,
                or parse does not return a Document
            SourceError: If the words of the source have no parts of speech when
                requires_pos or no lemmas when requires_lemmas
        """
        with _tree_once(self.document_of(source)) as tree:
            return self._analyzed(tree)

    def _analyzed(self, tree: Tree) -> list[list[Any]]:
        """Words of the sentences of a tree with their features, as analyze gives them"""
        messages = self.messages
        words = [word for word in tree.words if has_words(word.form)]
        if not words:
            return []
        if self.requires_pos and not any(word.upos for word in words):
            raise SourceError(messages["no_pos"])
        if self.requires_lemmas and not any(word.lemma for word in tree.words):
            raise SourceError(messages["no_lemmas"])
        text = tree.text
        sents = self._sentences(words, text)
        pattern = BLANK_LINE if self.blank_lines else LINE_BREAK
        starts = {
            word.index
            for last, word in pairwise(word for sent in sents for word in sent)
            if pattern.search(text, last.end, word.start)
        }
        found = []
        for sent in sents:
            marks = {
                word.index
                for last, word in pairwise(sent)
                if _is_mark_gap(text[last.end : word.start])
            }
            tokens = _token_texts(sent, text)
            found.append(
                [
                    self._marked(
                        self.word_info(word), word.index in marks, word.index in starts, token
                    )
                    for word, token in zip(sent, tokens, strict=True)
                ]
            )
        return found

    def _sentences(self, words: Sequence[TreeWord], text: str) -> list[list[TreeWord]]:
        """Words of every sentence: of the document, or of sents_extractor over its text"""
        sents: dict[int, list[TreeWord]] = {}
        if self.sents_extractor is None:
            for word in words:
                sents.setdefault(word.sentence, []).append(word)
            return list(sents.values())
        starts, ends = [], []
        cursor = 0
        for sent in self.sents_extractor.extract(text):
            start = text.find(sent, cursor)
            if start != -1:
                cursor = start + len(sent)
                starts.append(start)
                ends.append(cursor)
        for word in words:
            index = bisect_right(starts, word.start) - 1
            if index >= 0 and word.start < ends[index]:
                sents.setdefault(index, []).append(word)
        return list(sents.values())

    @staticmethod
    def _marked(word: object, break_before: bool, paragraph_start: bool, token: str | None) -> Any:
        """A word of word_info with a punctuation mark or a paragraph start before it and the
        text of its multiword token, another result as it is, for the check of analyze"""
        if (break_before or paragraph_start or token is not None) and isinstance(
            word, CohesionWord
        ):
            return word._replace(
                break_before=word.break_before or break_before,
                paragraph_start=word.paragraph_start or paragraph_start,
                token=token if word.token is None else word.token,
            )
        return word

    def word_info(self, word: TreeWord, /) -> CohesionWord:
        """
        Getting the features of a word of the tree by Universal Dependencies

        Description:
            A noun is NOUN or PROPN; a pronoun is PRON or a possessive,
            demonstrative or personal determiner (my book, this book, but not
            the book); a demonstrative carries PronType=Dem; an argument is
            NOUN, PROPN or PRON; a content word is one of CONTENT_UD_POS and no
            demonstrative; the lemma is that of the word folded by fold_form, its form
            without one; the tense, the mood and the aspect are the features
            Tense, Mood and Aspect. Any word may start a connector; a library
            sets connector_blocked where its parse rules one out

        Arguments:
            word (TreeWord): Word of the tree

        Returns:
            CohesionWord: Word with its features
        """
        features = word.feats
        pron_type = features.get("PronType", "").split(",")
        demonstrative = "Dem" in pron_type
        pos = word.upos or ""
        return CohesionWord(
            word=word.form,
            lemma=fold_form(word.lemma or word.form),
            pos=pos or None,
            noun=pos in ("NOUN", "PROPN"),
            pronoun=pos == "PRON" or (pos == "DET" and _is_pronominal_det(features, pron_type)),
            demonstrative=demonstrative,
            argument=pos in ("NOUN", "PROPN", "PRON"),
            content=not demonstrative and pos in CONTENT_UD_POS,
            tense=_first_value(features, "Tense"),
            mood=_first_value(features, "Mood"),
            aspect=_first_value(features, "Aspect"),
        )

    @classmethod
    def load_connectors(cls) -> Mapping[str, tuple[str, str]]:
        """
        Getting the dictionary of the connectors of the language

        Description:
            Read once for a class and shared by its instances; empty by default

        Returns:
            dict[str, tuple[str, str]]: Class and kind by connector
        """
        return {}

    @classmethod
    def connector_matcher(
        cls, *, connectors: Mapping[str, tuple[str, str]] | None = None
    ) -> ConnectorMatcher:
        """
        Getting the matcher of a dictionary of connectors

        Description:
            connector_matcher_class over load_connectors, built once for a class
            and shared by its instances and by searches outside the statistics;
            over a dictionary of the call it is built every time

        Arguments:
            connectors (dict[str, tuple[str, str]]): Class and kind by connector;
                load_connectors by default

        Returns:
            ConnectorMatcher: Matcher of the dictionary
        """
        if connectors is not None:
            return cls.connector_matcher_class(connectors)
        matcher = cls.__dict__.get("_connector_matcher")
        if matcher is None:
            matcher = cls.connector_matcher_class(cls.load_connectors())
            cls._connector_matcher = matcher
        return matcher


def _paragraph_sets(
    segments: Mapping[str, Sequence[Collection[str]]],
    breaks: Sequence[tuple[int, tuple[tuple[str, bool, bool, bool, bool], ...] | None]],
) -> dict[str, list[set[str]]]:
    """Elements of every paragraph by the name of a flag of the words: the union of the sets of
    its sentences, a sentence a paragraph starts inside of split by its words, and a
    paragraph without content words joined to the next one"""
    paragraphs: dict[str, list[set[str]]] = {name: [set()] for name in segments}
    starts = dict(breaks)
    for index in range(len(segments["content"])):
        words = starts.get(index, ())
        if words is None:
            if index:
                for parts in paragraphs.values():
                    parts.append(set())
            words = ()
        if not words:
            for name, sets in segments.items():
                paragraphs[name][-1].update(sets[index])
            continue
        for position, (lemma, *flags, paragraph_start) in enumerate(words):
            if paragraph_start and index + position:
                for parts in paragraphs.values():
                    parts.append(set())
            for parts, flag in zip(paragraphs.values(), flags, strict=True):
                if flag:
                    parts[-1].add(lemma)
    joined: dict[str, list[set[str]]] = {name: [] for name in paragraphs}
    pending: dict[str, set[str]] = {name: set() for name in paragraphs}
    for index, content in enumerate(paragraphs["content"]):
        for name, parts in paragraphs.items():
            pending[name] |= parts[index]
        if content:
            for name in paragraphs:
                joined[name].append(pending[name])
                pending[name] = set()
    # The lines after the last content word join the last paragraph
    for name, parts in joined.items():
        if parts:
            parts[-1] |= pending[name]
        else:
            parts.append(pending[name])
    return joined


def _paragraph_breaks(
    sents: Sequence[Sequence[CohesionWord]],
) -> tuple[tuple[int, tuple[tuple[str, bool, bool, bool, bool], ...] | None], ...]:
    """Sentences a paragraph starts in by their positions: None for a start at the first word
    alone, else the lemma, the flags of the overlaps and the start of a paragraph of every word"""
    breaks: list[tuple[int, tuple[tuple[str, bool, bool, bool, bool], ...] | None]] = []
    for index, sent in enumerate(sents):
        if not any(map(_PARAGRAPH_START, sent)):
            continue
        if sent[0].paragraph_start and not any(map(_PARAGRAPH_START, sent[1:])):
            breaks.append((index, None))
        else:
            words = tuple(
                (word.lemma, word.noun, word.argument, word.content, word.paragraph_start)
                for word in sent
            )
            breaks.append((index, words))
    return tuple(breaks)


def _sentence_connectors(
    matcher: ConnectorMatcher, index: int, sent: Sequence[CohesionWord]
) -> list[Connector]:
    """Connectors of a sentence, found in the text of its tokens: the words of a multiword token
    are one word with the features of the first, and the positions are those of the words"""
    firsts = [position for position, word in enumerate(sent) if word.token != ""]
    units = [sent[position] for position in firsts]
    found = matcher._find(
        [word.token or word.word for word in units],
        index,
        [word.pos for word in units],
        frozenset(position for position, word in enumerate(units) if word.break_before),
        _blocked_positions(units),
    )
    if len(units) == len(sent):
        return found
    bounds = [*firsts, len(sent)]
    return [
        connector._replace(start=bounds[connector.start], end=bounds[connector.end])
        for connector in found
    ]


def _without_connector_words(
    sents: list[tuple[CohesionWord, ...]], connectors: Sequence[Connector]
) -> list[tuple[CohesionWord, ...]]:
    """The sentences with the words of the connectors of several words as plain words: they are no
    nouns, pronouns or content words and give no tense, mood or aspect (por lo tanto, es decir)"""
    inside: dict[int, set[int]] = {}
    for connector in connectors:
        if connector.end - connector.start > 1:
            inside.setdefault(connector.sent, set()).update(range(connector.start, connector.end))
    for index, positions in inside.items():
        sents[index] = tuple(
            word._replace(**_PLAIN_WORD) if position in positions else word
            for position, word in enumerate(sents[index])
        )
    return sents


def _token_texts(sent: Sequence[TreeWord], text: str) -> list[str | None]:
    """The token of every word of a sentence: the text of the multiword token it opens, an empty
    string for its other words, None for a word of a token of its own"""
    spans = [(word.start, word.end) for word in sent]
    return [
        ""
        if position and spans[position - 1] == span
        else text[span[0] : span[1]]
        if position + 1 < len(spans) and spans[position + 1] == span
        else None
        for position, span in enumerate(spans)
    ]


def _blocked_positions(sent: Sequence[CohesionWord]) -> frozenset[int]:
    """Positions of the words of a sentence no connector starts at; most sentences have none"""
    if not any(map(_CONNECTOR_BLOCKED, sent)):
        return _NO_POSITIONS
    return frozenset(i for i, word in enumerate(sent) if word.connector_blocked)


def _is_pronominal_det(features: Mapping[str, str], pron_type: list[str]) -> bool:
    """Whether a determiner points at something: my book, this book"""
    if "Yes" in features.get("Poss", "").split(","):
        return True
    return bool({"Dem", "Prs"} & set(pron_type))


def _first_value(features: Mapping[str, str], field: str) -> str | None:
    """First value of a morphological feature, None without it"""
    value = features.get(field)
    return value.split(",")[0] if value else None


def _forward_overlap(sets: Sequence[Collection[str]], span: int) -> float:
    """The share of calc_forward_overlap, without the checks"""
    frozen = [frozenset(elements) for elements in sets]
    shared = total = 0
    for i in range(len(frozen) - span):
        later = frozenset().union(*frozen[i + 1 : i + 1 + span])
        shared += len(frozen[i] & later)
        total += len(frozen[i])
    return safe_divide(shared, total, default=nan)


def calc_overlap(
    sets: Sequence[Collection[str]],
    *,
    adjacent: bool = True,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the share of pairs of sentences with a shared element

    Description:
        The binary overlap of Coh-Metrix (CRFNO1, CRFAO1, CRFSO1 over the
        adjacent pairs, CRFNOa, CRFAOa, CRFSOa over all): a pair of sentences is
        cohesive when they share at least one element; all the pairs are counted
        without going through them

    Arguments:
        sets (list[set[str]]): Elements of every sentence
        adjacent (bool): Count the adjacent pairs only, otherwise all the pairs
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Share of the pairs with a shared element, nan for a text shorter
            than two sentences

    Raises:
        SourceTypeError: If the sentences are a string or an iterator, or a sentence
            is not a list of strings (check_words)
    """
    _check_sents(sets, "sets", messages, ordered=False)
    frozen = [frozenset(elements) for elements in sets]
    n_sents = len(frozen)
    if n_sents < 2:
        return nan
    if adjacent:
        return sum(1 for first, second in pairwise(frozen) if not first.isdisjoint(second)) / (
            n_sents - 1
        )
    return _count_sharing_pairs(frozen) / (n_sents * (n_sents - 1) // 2)


def _check_sents(
    sents: Iterable[Iterable[object]],
    what: str,
    messages: Mapping[str, str] | None,
    ordered: bool = True,
) -> None:
    """Checking a list of sentences given as collections of their elements"""
    messages = _messages(messages)
    check_sequence(sents, what, message=messages["list_param"])
    for sent in sents:
        check_words(sent, what, ordered=ordered, message=messages["item_words"])


def _count_sharing_pairs(sets: Sequence[frozenset[str]], block_size: int = 4096) -> int:
    """
    Number of pairs of sentences with a shared element, over bit masks of the occurrences

    Description:
        Every element gets a mask of the sentences of a block it occurs in; the
        union of the masks of sentence i gives the sentences it shares an
        element with, and the bits after i are counted
    """
    total = 0
    for start in range(0, len(sets), block_size):
        end = min(start + block_size, len(sets))
        masks: dict[str, int] = {}
        for j in range(start, end):
            bit = 1 << (j - start)
            for element in sets[j]:
                masks[element] = masks.get(element, 0) | bit
        for i in range(end):
            union = 0
            for element in sets[i]:
                union |= masks.get(element, 0)
            if i >= start:
                union >>= i - start + 1
            total += union.bit_count()
    return total


def calc_proportional_overlap(
    sets: Sequence[Collection[str]],
    *,
    adjacent: bool = True,
    messages: Mapping[str, str] | None = None,
) -> float:
    """
    Computing the mean share of shared elements in pairs of sentences

    Description:
        The proportional overlap of Coh-Metrix (CRFCWO1, CRFCWOa): the Dice
        coefficient of a pair of sentences (dice) averaged over the pairs; over all
        the pairs the sum is computed without going through them

    Arguments:
        sets (list[set[str]]): Elements of every sentence
        adjacent (bool): Count the adjacent pairs only, otherwise all the pairs
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Mean share of shared elements, nan for a text shorter than two sentences

    Raises:
        SourceTypeError: If the sentences are a string or an iterator, or a sentence
            is not a list of strings (check_words)
    """
    _check_sents(sets, "sets", messages, ordered=False)
    frozen = [frozenset(elements) for elements in sets]
    n_sents = len(frozen)
    if n_sents < 2:
        return nan
    if adjacent:
        return sum(dice(first, second) for first, second in pairwise(frozen)) / (n_sents - 1)
    return _sum_dice(frozen) / (n_sents * (n_sents - 1) // 2)


def _sum_dice(sets: Sequence[frozenset[str]]) -> float:
    """
    Sum of the Dice coefficients over all the pairs, over histograms of the lengths

    Description:
        A pair of sentences of lengths k and l gives 2/(k + l) for every shared
        element, so the sum over the pairs holding an element is
        (h·W·h - h·diag(W)) / 2, where h is the histogram of the lengths of its
        sentences and W[k, l] = 2/(k + l); the sums of the elements are added
        by fsum, so the result does not depend on their order
    """
    sizes = sorted({len(elements) for elements in sets if elements})
    columns = {size: column for column, size in enumerate(sizes)}
    postings: dict[str, list[int]] = {}
    for elements in sets:
        if not elements:
            continue
        column = columns[len(elements)]
        for element in elements:
            postings.setdefault(element, []).append(column)
    rows = [row for row in postings.values() if len(row) > 1]
    if not rows:
        return 0.0
    histograms = np.zeros((len(rows), len(sizes)))
    for index, row in enumerate(rows):
        np.add.at(histograms[index], row, 1)
    lengths = np.array(sizes, dtype=float)
    weights = 2 / (lengths[:, None] + lengths[None, :])
    full = np.einsum("ik,kl,il->i", histograms, weights, histograms)
    diagonal = (histograms * np.diag(weights)).sum(axis=1)
    return fsum(full - diagonal) / 2


def dice(first: frozenset[str], second: frozenset[str]) -> float:
    """
    Computing the Dice coefficient of two sets

    Arguments:
        first (frozenset[str]): First set
        second (frozenset[str]): Second set

    Returns:
        float: The coefficient 2·|A ∩ B| / (|A| + |B|), 0 for two empty sets
    """
    return safe_divide(2 * len(first & second), len(first) + len(second))


def calc_forward_overlap(
    sets: Sequence[Collection[str]], *, span: int = 1, messages: Mapping[str, str] | None = None
) -> float:
    """
    Computing the share of the elements of a segment repeated in the next ones

    Description:
        The adjacent overlap of TAACO: the distinct elements of every segment
        with span segments after it that one of these segments holds, over the
        distinct elements of those segments. With the sentences and span 2 a
        sentence is compared with the next two (adjacent_overlap_2_*_sent), with
        the paragraphs and span 1 a paragraph with the next one
        (adjacent_overlap_*_para)

    References:
        https://doi.org/10.3758/s13428-015-0651-7 (Crossley et al. 2016, TAACO)

    Arguments:
        sets (list[set[str]]): Elements of every segment
        span (int): Number of the next segments a segment is compared with
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Share of the elements, nan for no more segments than span or for
            segments without elements

    Raises:
        SourceTypeError: If the segments are a string or an iterator, or a segment
            is not a list of strings (check_words)
        ParameterError: If the span is not an integer greater than 0

    Example:
        >>> from anyts.cohesion_stats import calc_forward_overlap
        >>> calc_forward_overlap([{"cat", "mat"}, {"dog"}, {"cat"}], span=2)
        0.5
    """
    _check_sents(sets, "sets", messages, ordered=False)
    messages = _messages(messages)
    check_integer(span, "span", message=messages["integer_param"])
    if span < 1:
        raise ParameterError(messages["positive_param"].format(param="span"))
    return _forward_overlap(sets, span)


def calc_overlaps(
    sets: Sequence[Collection[str]],
    *,
    proportional: bool = True,
    messages: Mapping[str, str] | None = None,
) -> Overlap:
    """
    Computing the binary and the proportional overlap over adjacent and all pairs

    Description:
        calc_overlap and calc_proportional_overlap in one call

    Arguments:
        sets (list[set[str]]): Elements of every sentence
        proportional (bool): Compute the proportional overlap as well; without it
            prop_adjacent and prop_all are nan
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        Overlap: Shares of the pairs with a shared element and the mean Dice
            coefficients, nan for a text shorter than two sentences

    Raises:
        SourceTypeError: If the sentences are a string or an iterator, or a sentence
            is not a list of strings (check_words)
    """
    _check_sents(sets, "sets", messages, ordered=False)
    frozen = [frozenset(elements) for elements in sets]
    n_sents = len(frozen)
    if n_sents < 2:
        return Overlap(nan, nan, nan, nan)
    n_all = n_sents * (n_sents - 1) // 2
    return Overlap(
        sum(1 for first, second in pairwise(frozen) if not first.isdisjoint(second))
        / (n_sents - 1),
        _count_sharing_pairs(frozen) / n_all,
        sum(dice(first, second) for first, second in pairwise(frozen)) / (n_sents - 1)
        if proportional
        else nan,
        _sum_dice(frozen) / n_all if proportional else nan,
    )


def count_given(
    sents: Sequence[Sequence[str]], *, messages: Mapping[str, str] | None = None
) -> int:
    """
    Counting the given elements - the ones used before in the text

    Description:
        An element is given when the same lemma was used earlier in any sentence,
        the current one included; the first occurrence is new

    Arguments:
        sents (list[list[str]]): Lemmas of every sentence in the order of the text
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        int: Number of given elements

    Raises:
        SourceTypeError: If the sentences are a string or an iterator, or a sentence
            is not a list of strings (check_words)
    """
    _check_sents(sents, "sents", messages)
    seen: set[str] = set()
    given = 0
    for sent in sents:
        for lemma in sent:
            if lemma in seen:
                given += 1
            seen.add(lemma)
    return given


def dominant(values: Sequence[str], *, messages: Mapping[str, str] | None = None) -> str | None:
    """
    Getting the dominant value

    Description:
        The most frequent value, the first one of the equally frequent

    Arguments:
        values (list[str]): Values
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        str|None: Dominant value, None for an empty list

    Raises:
        SourceTypeError: If the values are not a list of strings (check_words)
    """
    check_words(values, "values", message=_messages(messages)["words_param"])
    if not len(values):
        return None
    return Counter(values).most_common(1)[0][0]


def calc_repetition(
    sents: Sequence[Sequence[str]], *, messages: Mapping[str, str] | None = None
) -> float:
    """
    Computing the share of adjacent pairs of sentences with the same dominant value

    Description:
        The repetition of the tense and of the aspect of Coh-Metrix (SMTEMP): a
        pair of adjacent sentences is cohesive when the dominant values of the
        feature of their verbs are equal; a pair with a sentence without such a
        verb is skipped

    Arguments:
        sents (list[list[str]]): Values of the feature of the verbs of every sentence
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        float: Share of the cohesive pairs, nan without a single pair with the feature

    Raises:
        SourceTypeError: If the sentences are a string or an iterator, or a sentence
            is not a list of strings (check_words)
    """
    _check_sents(sents, "sents", messages)
    pairs = [
        (first, second)
        for first, second in pairwise(dominant(sent) for sent in sents)
        if first and second
    ]
    if not pairs:
        return nan
    return sum(1 for first, second in pairs if first == second) / len(pairs)
