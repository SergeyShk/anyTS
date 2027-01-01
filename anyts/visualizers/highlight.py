from __future__ import annotations

import html
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from itertools import pairwise
from numbers import Integral, Real
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple, NoReturn

from ..constants import ALLITERATION_MIN_WORD_LEN, ALLITERATION_THRESHOLD, MESSAGES
from ..document import _is_shared, _parsed, _sharing_document, to_document
from ..exceptions import ParameterError, SourceError, SourceTypeError
from ..syntax_stats import _get_words, _modifier_chains
from ..utils import (
    LINE_BREAK,
    _check_word_list,
    _find_phrases,
    _is_mark_gap,
    _messages,
    _unknown_columns,
    check_callable,
    check_integer,
    check_messages,
    check_number,
    check_words,
    fold_form,
    has_words,
    in_order,
    takes_words,
)

if TYPE_CHECKING:
    from anyseg import Document

    from ..cohesion_stats import Connector, ConnectorMatcher
    from ..document import TreeWord
    from ..language import Language

# Control characters HTML cannot hold, the tab and the line breaks (LINE_BREAK) aside
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f]")
# What a column of a document gives a layer, for the message of an unavailable layer
_ANNOTATION_NAMES = {
    "head": "dependency parse",
    "deprel": "dependency parse",
    "lemma": "lemmas",
    "upos": "parts of speech",
    "xpos": "tags",
    "feats": "morphological features",
}


class Word(NamedTuple):
    """
    Word of a text with its position

    Attributes:
        start (int): Position of the first character
        end (int): Position after the last character
        text (str): Text of the word
        pos (str): Part of speech, if known
        lemma (str): Lemma, if known
    """

    start: int
    end: int
    text: str
    pos: str | None = None
    lemma: str | None = None


class Sent(NamedTuple):
    """
    Sentence of a text with its position

    Attributes:
        start (int): Position of the first character
        end (int): Position after the last character
        n_words (int): Number of words
    """

    start: int
    end: int
    n_words: int


@dataclass(frozen=True)
class Highlight:
    """
    Highlighted fragment of a text

    Arguments:
        start (int): Position of the first character of the fragment
        end (int): Position after the last character of the fragment
        layer (str): Layer of the highlighting
        note (str): Explanation of the fragment for the tooltip
    """

    start: int
    end: int
    layer: str
    note: str = ""


def check_params(
    long_sent_word_factor: int,
    complex_syl_factor: int,
    alliteration_threshold: float,
    *,
    messages: Mapping[str, str] = MESSAGES,
) -> None:
    """
    Checking the parameters of the highlighting

    Arguments:
        long_sent_word_factor (int): Minimum number of words of a long sentence
        complex_syl_factor (int): Minimum number of syllables of a complex word
        alliteration_threshold (float): Probability threshold of the alliteration
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Raises:
        ParameterError: If a number is not an integer of at least one, or the
            threshold does not lie in the interval (0, 1]
    """
    messages = _messages(messages)
    _check_factor(long_sent_word_factor, "long_sent_word_factor", messages)
    _check_factor(complex_syl_factor, "complex_syl_factor", messages)
    _check_threshold(alliteration_threshold, messages)


def _check_factor(value: int, key: str, messages: Mapping[str, str]) -> None:
    """Checking the least number of words or syllables of a layer, its message by key"""
    check_integer(value, key, message=messages["integer_param"])
    if value < 1:
        raise ParameterError(messages[key])


def _check_threshold(
    value: float, messages: Mapping[str, str], name: str = "alliteration_threshold"
) -> None:
    """Checking the probability threshold of the alliteration, a parameter of the name"""
    check_number(value, name, message=messages["number_param"])
    if not 0 < value <= 1:
        raise ParameterError(messages["alliteration_threshold"])


class HighlightedText:
    """
    Base of the highlighting of a text by layers, in the manner of the style checkers

    Description:
        A layer marks the fragments of a text that a statistic counts. A
        language library subclasses the class, sets the class attributes
            layers_desc - the layers in the order of drawing with their legends
            default_layers - the layers on by default
            layer_annotations - the columns of the document a layer needs
                (deprel, upos, lemma...); a layer without them is always available
            layer_styles - the CSS declarations of the layers
            css_prefix - the prefix of the CSS classes
            language - the input of the language, which gives parse the document
            annotation_names - the names of the columns in the message of an
                unavailable layer
            messages - the messages of the errors by key
        and implements find, overriding parse and doc_words when needed. The
        parameters of the common layers are checked and kept for find. The
        words and the sentences are those of the document of parse (doc_words,
        iter_doc_sents); the words of a sentence are those that start in it.
        Fragments of different layers may overlap. The result shows in Jupyter
        as HTML with a legend (to_html)

    Arguments:
        source (str|Document): Data source (a string or a Document object)
        layers (list[str]|str): Layers of the highlighting; the layers of
            default_layers the source allows if not set; "all" - every layer the
            source allows
        long_sent_word_factor (int): Minimum number of words of a long sentence
        complex_syl_factor (int): Minimum number of syllables of a complex word
        stopwords (list[str]|set[str]): Words of water
        cliches (list[str]|set[str]): Cliches
        alliteration_threshold (float): Probability threshold of the alliteration

    Attributes:
        text (str): Text of the source
        layers (tuple[str]): Layers turned on, in the order of drawing
        annotations (frozenset[str]): Columns of the document the layers asked for need, set
            before parse
        highlights (tuple[Highlight]): Highlighted fragments by start, then by descending end
        counts (dict[str, int]): Number of fragments of every layer

    Methods:
        to_html: Getting the HTML markup of the highlighted text
        css: Getting the styles of the layers

    Raises:
        SourceTypeError: If the source is neither a string nor a Document, parse
            does not return a Document, or find does not return fragments of
            Highlight
        SourceError: If the source has no words
        ParameterError: If a layer is unknown or not allowed by the source, the
            layers are not a list of names, a number of words or syllables is not an
            integer of at least one, the threshold does not lie in the interval (0, 1],
            or find gives a fragment of another
            layer, an empty one or one outside the text; when a class is defined,
            if a layer needs a column that a document has not
    """

    layers_desc: ClassVar[Mapping[str, str]] = MappingProxyType({})
    default_layers: ClassVar[Sequence[str]] = ()
    layer_annotations: ClassVar[Mapping[str, Sequence[str]]] = MappingProxyType({})
    layer_styles: ClassVar[Mapping[str, str]] = MappingProxyType({})
    css_prefix: ClassVar[str] = "anyts"
    annotation_names: ClassVar[Mapping[str, str]] = MappingProxyType(_ANNOTATION_NAMES)
    messages: ClassVar[Mapping[str, str]] = MESSAGES
    language: ClassVar[Language[Any, Any] | None] = None

    # Kept as given; None in a library that has not the layer or gives no default
    long_sent_word_factor: Any = None
    complex_syl_factor: Any = None
    stopwords: Collection[str] | None = None
    cliches: Collection[str] | None = None
    alliteration_threshold: Any = None

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        check_messages(cls.messages)
        for layer, columns in cls.layer_annotations.items():
            unknown = _unknown_columns(columns)
            if unknown:
                raise ParameterError(
                    cls.messages["layer_columns"].format(
                        layer=layer, cls=cls.__name__, columns=unknown
                    )
                )

    def __init__(
        self,
        source: str | Document,
        *,
        layers: Iterable[str] | str | None = None,
        long_sent_word_factor: int | None = None,
        complex_syl_factor: int | None = None,
        stopwords: Collection[str] | None = None,
        cliches: Collection[str] | None = None,
        alliteration_threshold: float | None = None,
    ):
        messages = self.messages
        # Only those given: a subclass may have set its own before
        if long_sent_word_factor is not None:
            _check_factor(long_sent_word_factor, "long_sent_word_factor", messages)
            self.long_sent_word_factor = long_sent_word_factor
        if complex_syl_factor is not None:
            _check_factor(complex_syl_factor, "complex_syl_factor", messages)
            self.complex_syl_factor = complex_syl_factor
        if stopwords is not None:
            check_words(stopwords, "stopwords", ordered=False, message=messages["words_param"])
            self.stopwords = in_order(stopwords)
        if cliches is not None:
            check_words(cliches, "cliches", ordered=False, message=messages["words_param"])
            self.cliches = in_order(cliches)
        if alliteration_threshold is not None:
            _check_threshold(alliteration_threshold, messages)
            self.alliteration_threshold = alliteration_threshold
        asked = self._layer_names(layers)
        self.annotations = self._layer_columns(asked)
        document = _parsed(self, source)
        self.text = document.text
        words = self.doc_words(document)
        sents = get_text_sents(iter_doc_sents(document), words)
        if not words:
            raise SourceError(self.messages["no_words"])
        self.layers = tuple(
            layer
            for layer in asked
            if all(
                _has_column(document, column) for column in self.layer_annotations.get(layer, ())
            )
        )
        if layers is not None and layers != "all" and self.layers != asked:
            self._refuse(next(layer for layer in asked if layer not in self.layers))
        highlights = []
        # The layers of a document share its tree, that of a command or a report if it is theirs
        with nullcontext() if _is_shared(document) else _sharing_document(document, release=True):
            for layer in self.layers:
                highlights.extend(self._found(layer, words, sents, document))
        self.highlights = tuple(sorted(highlights, key=lambda h: (h.start, -h.end)))

    def _found(
        self, layer: str, words: Sequence[Word], sents: Sequence[Sent], document: Document
    ) -> list[Highlight]:
        """The fragments find gives for a layer, checked to be of the layer and in the text"""
        found = self.find(layer, words, sents, document)
        if not isinstance(found, Iterable):
            raise SourceTypeError(self._find_error(found))
        checked = []
        for h in found:
            if not isinstance(h, Highlight):
                raise SourceTypeError(self._find_error(h))
            if h.layer != layer:
                raise ParameterError(
                    self.messages["fragment_layer"].format(found=h.layer, layer=layer)
                )
            if not (
                all(isinstance(bound, Integral) for bound in (h.start, h.end))
                and 0 <= h.start < h.end <= len(self.text)
            ):
                raise ParameterError(
                    self.messages["fragment_outside"].format(layer=layer, start=h.start, end=h.end)
                )
            checked.append(h)
        return checked

    def parse(self, source: str | Document, /) -> Document:
        """
        Getting the document of a data source

        Description:
            The document of language with the columns of annotations; without a
            language to_document, as Stats.parse

        Arguments:
            source (str|Document): Data source

        Returns:
            Document: Document of anySeg

        Raises:
            SourceTypeError: If the source is neither a string nor a Document object
        """
        if self.language is not None:
            return self.language.get_document(source, annotations=self.annotations)
        return to_document(source, messages=self.messages)

    def doc_words(self, document: Document, /) -> list[Word]:
        """
        Extracting the words of a document with their positions

        Description:
            By default get_doc_words; a language library overrides the method

        Arguments:
            document (Document): Document of anySeg

        Returns:
            list[Word]: Words with their positions
        """
        return get_doc_words(document)

    def find(
        self, layer: str, words: Sequence[Word], sents: Sequence[Sent], document: Document, /
    ) -> list[Highlight]:
        """
        Finding the fragments of a layer

        Description:
            A language library implements the method for its layers; it runs in
            __init__, so a subclass stores its own parameters before calling the
            __init__ of the base

        Arguments:
            layer (str): Layer of the highlighting
            words (list[Word]): Words of the text with their positions
            sents (list[Sent]): Sentences of the text with their positions
            document (Document): Document of the source

        Returns:
            list[Highlight]: Fragments of the layer, of this layer only
        """
        raise NotImplementedError

    def _find_error(self, value: object) -> str:
        """Message of a result of find that is not fragments of the highlighting"""
        return self.messages["hook_highlights"].format(
            hook="find", cls=type(self).__name__, type=type(value).__name__
        )

    @classmethod
    def _layer_names(cls, layers: Iterable[str] | str | None) -> tuple[str, ...]:
        """
        Checking the layers asked for

        Arguments:
            layers (list[str]|str): Layers asked for; the layers of default_layers if not
                set, "all" - every layer

        Returns:
            tuple[str]: Layers in the order of drawing

        Raises:
            ParameterError: If a layer is unknown or the layers are not a list of names
        """
        if layers is None:
            return tuple(layer for layer in cls.default_layers if layer in cls.layers_desc)
        if layers == "all":
            return tuple(cls.layers_desc)
        try:
            names = [layers] if isinstance(layers, str) else list(layers)
        except TypeError as e:
            raise ParameterError(cls.messages["layers_type"]) from e
        for layer in names:
            if not isinstance(layer, str) or layer not in cls.layers_desc:
                raise ParameterError(
                    cls.messages["unknown_layer"].format(
                        layer=layer, available=tuple(cls.layers_desc)
                    )
                )
        return tuple(layer for layer in cls.layers_desc if layer in names)

    @classmethod
    def _layer_columns(cls, layers: Iterable[str]) -> frozenset[str]:
        """The columns of the document the layers need (layer_annotations)"""
        return frozenset(
            column for layer in layers for column in cls.layer_annotations.get(layer, ())
        )

    @classmethod
    def _refuse(cls, layer: str) -> NoReturn:
        """Raising the error of a layer the document does not allow"""
        needs = dict.fromkeys(
            cls.annotation_names.get(annotation, annotation)
            for annotation in cls.layer_annotations.get(layer, ())
        )
        if not needs:
            raise ParameterError(cls.messages["layer_unavailable"].format(layer=layer))
        raise ParameterError(
            cls.messages["layer_annotations"].format(layer=layer, annotations=", ".join(needs))
        )

    @classmethod
    def css(cls) -> str:
        """
        Getting the styles of the layers

        Description:
            The CSS classes are named by css_prefix; the text of a layer with a
            background (layer_styles) keeps a dark colour on it

        Returns:
            str: CSS
        """
        p = cls.css_prefix
        lines = [
            f".{p}-highlight {{ line-height: 1.7; }}",
            f".{p}-highlight-legend {{ display: flex; flex-wrap: wrap; gap: 0.4em 1.2em; "
            "margin-bottom: 0.8em; font-size: 0.9em; }",
            f".{p}-highlight-legend .{p}-hl {{ padding: 0 0.3em; }}",
            f".{p}-highlight-count {{ opacity: 0.6; margin-left: 0.3em; }}",
            f".{p}-highlight-text {{ white-space: pre-wrap; }}",
        ]
        painted = [layer for layer, style in cls.layer_styles.items() if "background" in style]
        if painted:
            selectors = ", ".join(f".{p}-highlight .{p}-hl.{p}-hl-{layer}" for layer in painted)
            lines.append(f"{selectors} {{ color: #1f2328; border-radius: 2px; }}")
        lines.extend(f".{p}-hl-{layer} {{ {style} }}" for layer, style in cls.layer_styles.items())
        return "\n".join(lines) + "\n"

    @property
    def counts(self) -> dict[str, int]:
        return {
            layer: sum(1 for h in self.highlights if h.layer == layer) for layer in self.layers
        }

    def to_html(self, *, legend: bool = True, css: bool = True) -> str:
        """
        Getting the HTML markup of the highlighted text

        Description:
            A div of the class <prefix>-highlight with the legend and the text,
            where a highlighted segment is a span of the classes <prefix>-hl and
            <prefix>-hl-<layer> with the notes in its title. Line breaks
            (LINE_BREAK) become character references, so the markup can go into
            Markdown with no blank line inside the block, and the control
            characters HTML cannot hold are left out

        Arguments:
            legend (bool): Add the legend with the counts of the fragments
            css (bool): Add the styles of the layers

        Returns:
            str: HTML markup
        """
        p = self.css_prefix
        parts = [f'<div class="{p}-highlight">']
        if css:
            parts.append(f"<style>{self.css()}</style>")
        if legend:
            items = "".join(
                f'<span><span class="{p}-hl {p}-hl-{layer}">'
                f"{html.escape(self.layers_desc[layer], quote=False)}</span>"
                f'<span class="{p}-highlight-count">{count}</span></span>'
                for layer, count in self.counts.items()
            )
            parts.append(f'<div class="{p}-highlight-legend">{items}</div>')
        parts.append(f'<div class="{p}-highlight-text">{self._render_text()}</div></div>')
        return "".join(parts)

    def _repr_html_(self) -> str:
        return self.to_html()

    def __repr__(self) -> str:
        return f"{type(self).__name__}(counts={self.counts})"

    def _render_text(self) -> str:
        p = self.css_prefix
        chunks = []
        for start, end, active in split_segments(len(self.text), self.highlights):
            chunk = _CONTROL.sub("", LINE_BREAK.sub("&#10;", html.escape(self.text[start:end])))
            if active:
                active.sort(key=lambda h: self.layers.index(h.layer))
                classes = " ".join(f"{p}-hl-{h.layer}" for h in active)
                notes = "; ".join(dict.fromkeys(h.note for h in active if h.note))
                title = f' title="{html.escape(notes)}"' if notes else ""
                chunk = f'<span class="{p}-hl {classes}"{title}>{chunk}</span>'
            chunks.append(chunk)
        return "".join(chunks)


def get_doc_words(document: Document) -> list[Word]:
    """
    Extracting the words of a document with their positions

    Description:
        The tokens with a letter or a digit (has_words), with the part of
        speech and the lemma of their first word of Universal Dependencies
        when the document has them

    Arguments:
        document (Document): Document of anySeg

    Returns:
        list[Word]: Words with their positions
    """
    words = []
    for token in document.tokens:
        text = token.text
        if has_words(text):
            first = token.words[0]
            words.append(Word(token.start, token.end, text, first.upos, first.lemma))
    return words


def iter_doc_sents(document: Document) -> Iterator[tuple[int, int, str]]:
    """
    Extracting the sentences of a document with their positions

    Arguments:
        document (Document): Document of anySeg

    Returns:
        iterator[tuple[int, int, str]]: Position of the first character,
            position after the last character and text of each sentence
    """
    return ((sent.start, sent.end, sent.text) for sent in document.sentences)


def get_text_sents(spans: Iterable[tuple[int, int, str]], words: Sequence[Word]) -> list[Sent]:
    """
    Counting the words of the sentences of a text

    Description:
        A word belongs to the sentence of its first character; the words and
        the sentences are ordered by position

    Arguments:
        spans (iterable[tuple[int, int, str]]): Sentences with their positions
            (the start, the position after the end and the text)
        words (list[Word]): Words of the text with their positions

    Returns:
        list[Sent]: Sentences with their positions and numbers of words

    Example:
        >>> from anyts.visualizers.highlight import Word, get_text_sents
        >>> words = [Word(0, 5, "Hello"), Word(7, 12, "world"), Word(14, 17, "Bye")]
        >>> get_text_sents([(0, 13, "Hello, world."), (14, 18, "Bye.")], words)
        [Sent(start=0, end=13, n_words=2), Sent(start=14, end=18, n_words=1)]
    """
    ordered = list(words)
    sents = []
    index = 0
    for start, end, _ in spans:
        n_words = 0
        while index < len(ordered) and ordered[index].start < end:
            n_words += ordered[index].start >= start
            index += 1
        sents.append(Sent(start, end, n_words))
    return sents


def group_words_by_sents(words: Sequence[Word], sents: Sequence[Sent]) -> list[list[Word]]:
    """
    Grouping the words by sentences

    Description:
        The words and the sentences must be ordered by position; a word belongs
        to the sentence of its first character, the words out of the sentences
        are skipped

    Arguments:
        words (list[Word]): Words with their positions
        sents (list[Sent]): Sentences with their positions

    Returns:
        list[list[Word]]: Words of every sentence
    """
    ordered = list(sents)
    groups: list[list[Word]] = [[] for _ in ordered]
    index = 0
    for word in words:
        while index < len(ordered) and ordered[index].end <= word.start:
            index += 1
        if index < len(ordered) and ordered[index].start <= word.start:
            groups[index].append(word)
    return groups


@takes_words
def tokens_span(
    words: Iterable[TreeWord], *, messages: Mapping[str, str] | None = None
) -> tuple[int, int]:
    """
    Computing the positions of the fragment of a text that covers some words

    Description:
        The tokens of the words of the tree; punctuation marks and symbols are
        left out (get_words)

    Arguments:
        words (list[TreeWord]): Words of the tree with a word among them
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        tuple[int, int]: Position of the first character and position after the last one

    Raises:
        SourceTypeError: If a word is not a TreeWord
        SourceError: If there is no word among the words
    """
    found = _get_words(words)
    if not found:
        raise SourceError(_messages(messages)["no_words"])
    return min(word.start for word in found), max(word.end for word in found)


def split_segments(
    length: int, highlights: Sequence[Highlight]
) -> Iterator[tuple[int, int, list[Highlight]]]:
    """
    Splitting a text into segments with the same set of fragments

    Description:
        The bounds of the segments are the starts and the ends of all the
        fragments; overlapping and nested fragments of different layers give
        segments with several layers

    Arguments:
        length (int): Length of the text
        highlights (list[Highlight]): Fragments

    Returns:
        iterator[tuple[int, int, list[Highlight]]]: Positions of a segment and
            the fragments that cover it

    Example:
        >>> from anyts.visualizers.highlight import Highlight, split_segments
        >>> highlights = [Highlight(0, 4, "a"), Highlight(2, 6, "b")]
        >>> [(start, end, [h.layer for h in active]) for start, end, active in split_segments(8, highlights)]
        [(0, 2, ['a']), (2, 4, ['a', 'b']), (4, 6, ['b']), (6, 8, [])]
    """
    bounds = sorted({0, length, *(h.start for h in highlights), *(h.end for h in highlights)})
    pending = sorted(highlights, key=lambda h: h.start)
    active: list[Highlight] = []
    index = 0
    for start, end in pairwise(bounds):
        while index < len(pending) and pending[index].start <= start:
            active.append(pending[index])
            index += 1
        active = [h for h in active if h.end > start]
        yield start, end, list(active)


def find_long_sents(
    sents: Iterable[Sent],
    long_sent_word_factor: int,
    *,
    note: Callable[[int], str] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the long sentences

    Arguments:
        sents (list[Sent]): Sentences with their positions and numbers of words
        long_sent_word_factor (int): Minimum number of words of a long sentence
        note (Callable[[int], str]): Note of a sentence by its number of words; in
            English if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer long_sents

    Raises:
        ParameterError: If the number of words is not an integer of at least one
        SourceTypeError: If note is not callable
    """
    messages = _messages(messages)
    _check_factor(long_sent_word_factor, "long_sent_word_factor", messages)
    _check_hooks(messages, (note, "note"))
    note = note or (lambda n: f"long sentence, {_plural(n, 'word')}")
    return [
        Highlight(sent.start, sent.end, "long_sents", note(sent.n_words))
        for sent in sents
        if sent.n_words >= long_sent_word_factor
    ]


def _check_hooks(messages: Mapping[str, str], *hooks: tuple[object, str]) -> None:
    """Checking that every hook of a finder that is set can be called"""
    for hook, what in hooks:
        if hook is not None:
            check_callable(hook, what, message=messages["callable_param"])


def _has_column(document: Document, column: str) -> bool:
    """Whether a column of a document holds a value for a word"""
    return any(value is not None for value in document.column(column))


def _plural(n: int, noun: str) -> str:
    """Number with an English noun in the singular or the plural"""
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def find_complex_words(
    words: Iterable[Word],
    complex_syl_factor: int,
    count_syllables: Callable[[str], int],
    *,
    note: Callable[[int], str] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the complex words

    Arguments:
        words (list[Word]): Words with their positions
        complex_syl_factor (int): Minimum number of syllables of a complex word
        count_syllables (Callable[[str], int]): Number of the syllables of a word
        note (Callable[[int], str]): Note of a word by its number of syllables; in
            English if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer complex_words

    Raises:
        ParameterError: If the number of syllables is not an integer of at least one
        SourceTypeError: If count_syllables or note is not callable
    """
    messages = _messages(messages)
    _check_factor(complex_syl_factor, "complex_syl_factor", messages)
    _check_hooks(messages, (count_syllables, "count_syllables"), (note, "note"))
    note = note or (lambda n: f"complex word, {_plural(n, 'syllable')}")
    highlights = []
    for word in words:
        n_syllables = count_syllables(word.text)
        if n_syllables >= complex_syl_factor:
            highlights.append(Highlight(word.start, word.end, "complex_words", note(n_syllables)))
    return highlights


def find_words(
    words: Iterable[Word],
    is_match: Callable[[Word], bool],
    layer: str,
    *,
    note: str = "",
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the words of a layer one by one

    Description:
        For the layers of single words - stopwords, rare words, verbal nouns -
        whose check of a word belongs to a language

    Arguments:
        words (list[Word]): Words with their positions, parts of speech and lemmas
        is_match (Callable[[Word], bool]): Whether a word is a fragment of the layer
        layer (str): Layer of the highlighting
        note (str): Note of every fragment
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer

    Raises:
        SourceTypeError: If is_match is not callable
    """
    _check_hooks(_messages(messages), (is_match, "is_match"))
    return [Highlight(word.start, word.end, layer, note) for word in words if is_match(word)]


def find_phrase_highlights(
    words: Sequence[Word],
    phrases: Mapping[str, str] | Collection[str],
    layer: str,
    *,
    note: Callable[[str], str] | None = None,
    normalize: Callable[[str], str] = fold_form,
    is_match: Callable[[Sequence[str], str, int, int], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the phrases of a list

    Description:
        The phrases are matched by the normalized forms of their words, each
        normalized alone as in the text (find_phrases). A mapping gives
        variants of the phrases - contractions, forms of verbs - with the
        phrase each stands for; of the variants that normalize alike the first
        wins. A set is read in order (in_order). A fragment covers the words
        from the first to the last, and the note reads the phrase of the list. An
        occurrence counts where is_match accepts it, as StyleStats.is_phrase_match;
        the words of a rejected one stay free for the other phrases

    Arguments:
        words (list[Word]): Words with their positions
        phrases (list[str]|set[str]|dict[str, str]): Phrases, words separated by spaces, or
            their variants with the phrase of each
        layer (str): Layer of the highlighting
        note (Callable[[str], str]): Note of a fragment by its phrase; the phrase in
            quotes if not set
        normalize (Callable[[str], str]): Normalized form of a word
        is_match (Callable[[list[str], str, int, int], bool]): Whether an occurrence -
            the words of the text, the phrase of the list, the bounds of the occurrence -
            counts in its context; every one if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer

    Raises:
        SourceTypeError: If the phrases are not a list of strings or a mapping of
            strings, or note, normalize or is_match is not callable
    """
    messages = _messages(messages)
    _check_hooks(messages, (note, "note"), (normalize, "normalize"), (is_match, "is_match"))
    note = note or (lambda phrase: f"\u00ab{phrase}\u00bb")
    _check_word_list(phrases, "phrases", messages, ordered=False)
    if isinstance(phrases, Mapping):
        _check_word_list(list(phrases.values()), "phrases", messages)
        pairs: Iterable[tuple[str, str]] = phrases.items()
    else:
        pairs = ((phrase, phrase) for phrase in in_order(phrases))
    forms: dict[str, str] = {}
    for variant, phrase in pairs:
        # A part may normalize to nothing or to several words, as find_phrases splits it
        if form := " ".join(" ".join(normalize(part) for part in variant.split()).split()):
            forms.setdefault(form, phrase)
    normalized = [normalize(word.text) for word in words]
    texts = [word.text for word in words]

    def phrase_of(start: int, end: int) -> str:
        return forms[" ".join(normalized[start:end])]

    def accepts(start: int, end: int) -> bool:
        return is_match is None or is_match(texts, phrase_of(start, end), start, end)

    return [
        Highlight(words[start].start, words[end - 1].end, layer, note(phrase_of(start, end)))
        for start, end in _find_phrases(normalized, forms, str, accepts)
    ]


def find_connector_highlights(
    words: Sequence[Word],
    sents: Sequence[Sent] | None,
    matcher: ConnectorMatcher,
    *,
    note: Callable[[Connector], str] | None = None,
    pos: Callable[[Word], str | None] | None = None,
    text: str | None = None,
    blocked: Callable[[Word], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the connectors

    Description:
        The connectors of a matcher are looked for inside every sentence, in
        the whole text without the sentences, a one-word one checked by its
        part of speech when a word of the sentence has one. With the text, an
        is_punctuation character between two words is a punctuation mark,
        which the rules of the matcher do not read through, as in find_marks.
        No connector starts at a word that blocked rules out

    Arguments:
        words (list[Word]): Words with their positions and parts of speech
        sents (list[Sent]): Sentences with their positions; None for the whole text
        matcher (ConnectorMatcher): Matcher of the connectors of a language
        note (Callable[[Connector], str]): Note of a connector; its class and kind if
            not set
        pos (Callable[[Word], str|None]): Part of speech of a word for the matcher;
            that of the word if not set
        text (str): Text of the words, for the punctuation marks between them
        blocked (Callable[[Word], bool]): Whether no connector starts at a word, by a
            rule of the language such as its parse; a connector may start at any word
            if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer connectors

    Raises:
        SourceTypeError: If note, pos or blocked is not callable or the text is not a
            string
    """
    messages = _messages(messages)
    _check_hooks(messages, (note, "note"), (pos, "pos"), (blocked, "blocked"))
    if text is not None and not isinstance(text, str):
        raise SourceTypeError(messages["text_type"].format(type=type(text).__name__))
    note = note or (lambda connector: f"{connector.text}: {connector.cls}, {connector.kind}")
    groups = [list(words)] if sents is None else group_words_by_sents(words, sents)
    highlights: list[Highlight] = []
    for group in groups:
        tags = [word.pos if pos is None else pos(word) for word in group]
        texts = [word.text for word in group]
        breaks = (
            {
                i
                for i in range(1, len(group))
                if _is_mark_gap(text[group[i - 1].end : group[i].start])
            }
            if text is not None
            else None
        )
        highlights.extend(
            Highlight(
                group[connector.start].start,
                group[connector.end - 1].end,
                "connectors",
                note(connector),
            )
            for connector in matcher.find(
                texts,
                sent_index=0,
                pos=tags if any(tags) else None,
                breaks=breaks,
                blocked=None
                if blocked is None
                else {i for i, word in enumerate(group) if blocked(word)},
            )
        )
    return highlights


def find_split_predicate_highlights(
    pairs: Iterable[tuple[TreeWord, TreeWord]],
    *,
    note: Callable[[TreeWord, TreeWord], str] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the split predicates

    Description:
        The pairs of a light verb and its noun of a language; a fragment covers
        the words from the first to the last of the pair

    Arguments:
        pairs (list[tuple[TreeWord, TreeWord]]): Verb and noun of every split predicate
        note (Callable[[TreeWord, TreeWord], str]): Note of a pair; its lemmas, or forms
            without them, in lower case if not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer split_predicates

    Raises:
        SourceTypeError: If note is not callable or a word of a pair is not a TreeWord
    """
    messages = _messages(messages)
    _check_hooks(messages, (note, "note"))
    note = note or (
        lambda verb, noun: (
            f"split predicate: {(verb.lemma or verb.form).lower()} "
            f"{(noun.lemma or noun.form).lower()}"
        )
    )
    highlights = []
    for verb, noun in pairs:
        start, end = tokens_span([verb, noun], messages=messages)
        highlights.append(Highlight(start, end, "split_predicates", note(verb, noun)))
    return highlights


@takes_words
def find_chain_highlights(
    words: Iterable[TreeWord],
    is_modifier: Callable[[TreeWord], bool],
    layer: str,
    *,
    note: Callable[[int], str] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the chains of nested modifiers

    Description:
        The chains calc_modifier_chains counts; a fragment covers the head of the chain and
        all its modifiers: the growth of the efficiency of the use of resources

    Arguments:
        words (list[TreeWord]): Words of the tree
        is_modifier (Callable[[TreeWord], bool]): Whether a word is a modifier of the chain
        layer (str): Name of the layer
        note (Callable[[int], str]): Note of a chain by its length; the length in English if
            not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer in the order of the words

    Raises:
        SourceTypeError: If a word is not a TreeWord, or is_modifier or note is not callable
    """
    messages = _messages(messages)
    check_callable(is_modifier, "is_modifier", message=messages["callable_param"])
    _check_hooks(messages, (note, "note"))
    note = note or (lambda length: f"chain of {length} modifiers")
    return [
        Highlight(*tokens_span([chain[0].head or chain[0], *chain]), layer, note(length))
        for chain, length in _modifier_chains(words, is_modifier)
    ]


def calc_alliteration_runs(
    words: Sequence[str],
    frequencies: Mapping[str, float],
    *,
    threshold: float = ALLITERATION_THRESHOLD,
    stem: Callable[[str], Sequence[str]] = list,
    is_transparent: Callable[[str], bool] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[tuple[int, int, str]]:
    """
    Finding the repetitions of a consonant in neighbouring words

    Description:
        A run of two or more neighbouring words with the same consonant in the
        stem of each; the stem of a language leaves out the endings that repeat
        by agreement. The probability of a run under an independent spread of
        the consonants is the product over its words of 1 - (1 - f)^n, with f
        the frequency of the consonant and n the length of the stem; a run is
        alliteration when it is below the threshold. Transparent words - by
        default shorter than ALLITERATION_MIN_WORD_LEN letters, such as
        stopwords for a language - neither break nor continue a run. The words
        are folded by fold_form

    Arguments:
        words (list[str]): Words of a sentence
        frequencies (dict[str, float]): Consonants to look for with their frequencies
        threshold (float): Probability threshold
        stem (Callable[[str], list[str]]): Sounds or letters of the stem of a word;
            the letters of the word if not set
        is_transparent (Callable[[str], bool]): Whether a word neither breaks nor
            continues a run
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[tuple[int, int, str]]: Positions of the first word and after the last
            word of every run and its consonant, in the order of the text

    Raises:
        SourceTypeError: If the words are not a list of strings (check_words), the
            frequencies not a mapping of consonants to numbers, or stem or
            is_transparent is not callable
        SourceError: If a frequency does not lie in the interval [0, 1]
        ParameterError: If the threshold does not lie in (0, 1]
    """
    messages = _messages(messages)
    _check_word_list(words, "words", messages)
    _check_frequencies(frequencies, messages)
    _check_threshold(threshold, messages, "threshold")
    _check_hooks(messages, (stem, "stem"), (is_transparent, "is_transparent"))
    return _alliteration_runs(words, frequencies, threshold, stem, is_transparent)


def _alliteration_runs(
    words: Sequence[str],
    frequencies: Mapping[str, float],
    threshold: float,
    stem: Callable[[str], Sequence[str]],
    is_transparent: Callable[[str], bool] | None,
) -> list[tuple[int, int, str]]:
    """calc_alliteration_runs of checked arguments"""
    lowered = [fold_form(word) for word in words]
    if is_transparent is None:
        transparent = [len(word) < ALLITERATION_MIN_WORD_LEN for word in lowered]
    else:
        transparent = [is_transparent(word) for word in lowered]
    stems = [stem(word) for word in lowered]
    runs = []
    for consonant in sorted(frequencies):
        frequency = frequencies[consonant]
        start = None
        stop = 0
        probability = 1.0
        for i, word_stem in enumerate(stems):
            if transparent[i]:
                continue
            if consonant in word_stem:
                if start is None:
                    start, probability = i, 1.0
                stop = i + 1
                probability *= 1 - (1 - frequency) ** len(word_stem)
            elif start is not None:
                if stop - start >= 2 and probability < threshold:
                    runs.append((start, stop, consonant))
                start = None
        if start is not None and stop - start >= 2 and probability < threshold:
            runs.append((start, stop, consonant))
    return sorted(runs)


def _check_frequencies(frequencies: object, messages: Mapping[str, str]) -> None:
    """Checking the frequencies of the consonants of the alliteration"""
    if not isinstance(frequencies, Mapping):
        raise SourceTypeError(messages["counts_type"].format(type=type(frequencies).__name__))
    for consonant, frequency in frequencies.items():
        if not isinstance(consonant, str):
            raise SourceTypeError(messages["consonant_type"].format(type=type(consonant).__name__))
        if isinstance(frequency, bool) or not isinstance(frequency, Real):
            raise SourceTypeError(messages["frequency_type"].format(type=type(frequency).__name__))
        if not 0 <= float(frequency) <= 1:
            raise SourceError(messages["consonant_frequency"].format(frequency=frequency))


def find_alliteration(
    words: Sequence[Word],
    sents: Sequence[Sent] | None,
    frequencies: Mapping[str, float],
    *,
    threshold: float = ALLITERATION_THRESHOLD,
    stem: Callable[[str], Sequence[str]] = list,
    is_transparent: Callable[[str], bool] | None = None,
    note: Callable[[str], str] | None = None,
    messages: Mapping[str, str] | None = None,
) -> list[Highlight]:
    """
    Finding the alliterations

    Description:
        The repetitions of calc_alliteration_runs are looked for inside the
        sentences, in the whole text without them

    Arguments:
        words (list[Word]): Words with their positions
        sents (list[Sent]): Sentences with their positions; None for the whole text
        frequencies (dict[str, float]): Consonants to look for with their frequencies
        threshold (float): Probability threshold
        stem (Callable[[str], list[str]]): Sounds or letters of the stem of a word
        is_transparent (Callable[[str], bool]): Whether a word neither breaks nor
            continues a run
        note (Callable[[str], str]): Note of a run by its consonant; in English if
            not set
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[Highlight]: Fragments of the layer alliteration

    Raises:
        SourceTypeError: If the frequencies are not a mapping of consonants to
            numbers, or a hook is not callable
        SourceError: If a frequency does not lie in the interval [0, 1]
        ParameterError: If the threshold does not lie in (0, 1]
    """
    messages = _messages(messages)
    _check_frequencies(frequencies, messages)
    _check_threshold(threshold, messages, "threshold")
    _check_hooks(messages, (stem, "stem"), (is_transparent, "is_transparent"), (note, "note"))
    note = note or (lambda consonant: f"alliteration on {consonant}")
    groups = [list(words)] if sents is None else group_words_by_sents(words, sents)
    highlights = []
    for group in groups:
        runs = _alliteration_runs(
            [word.text for word in group], frequencies, threshold, stem, is_transparent
        )
        for start, stop, consonant in runs:
            highlights.append(
                Highlight(group[start].start, group[stop - 1].end, "alliteration", note(consonant))
            )
    return highlights
