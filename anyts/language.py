from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from copy import copy
from functools import lru_cache
from typing import TYPE_CHECKING, Generic, Protocol, TypeVar

from .document import get_tree, to_document
from .exceptions import ParameterError, SourceError
from .utils import (
    _messages,
    _unknown_columns,
    check_callable,
    check_word,
    is_punctuation,
    load_once,
)

if TYPE_CHECKING:
    from anyseg import Document, Segmenter

    from .document import Tree


class _Annotator(Protocol):
    """A morphological analyzer or a dependency parser of Language"""

    def annotate(self, document: Document, /) -> Document | None: ...


# The columns of a document the parser fills
_TREE_COLUMNS = frozenset(("head", "deprel", "deps"))

# The columns the analyzer fills for every word
_MORPHOLOGY = ("upos", "lemma")


AnalyzerT = TypeVar("AnalyzerT", bound=_Annotator)
ParserT = TypeVar("ParserT", bound=_Annotator)


class Language(Generic[AnalyzerT, ParserT]):
    """
    Input of the library of a language: its segmenter, morphological analyzer and dependency
    parser

    Description:
        A string is split into tokens and sentences by the segmenter; the analyzer gives
        the words of a document their lemmas, parts of speech and features, and the parser
        their dependency tree. The analyzer and the parser are loaded once, on their first use.
        A document is not changed: one without the annotation asked for is annotated as a
        copy, and the copy of the last such document is kept, so that the classes that count
        one document annotate it once

    Arguments:
        segmenter (Segmenter): Segmenter of anySeg for the language
        analyzer (Callable[[], Any]): Class or function that gives the morphological
            analyzer, an object with annotate(document), which returns the annotated
            document or None if it filled the given one
        parser (Callable[[], Any]): Class or function that gives the dependency parser, an
            object with annotate(document), which fills the document
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Attributes:
        segmenter (Segmenter): Segmenter
        messages (dict[str, str]): Messages of the errors
        analyzer (Any): Morphological analyzer
        parser (Any): Dependency parser

    Methods:
        token_form: Text of a token of iter_tokens
        word_form: Text of a word of iter_text_words
        iter_tokens: Tokens of a string with their positions
        iter_text_words: Words of a string with their positions
        iter_text_sents: Sentences of a string with their positions
        get_document: Document of a data source
        annotate_document: Document of a data source with its morphology
        parse_document: Document of a data source with its morphology and syntax
        get_tree: Dependency tree of a parsed document

    Raises:
        SourceTypeError: If analyzer or parser is not callable

    Example:
        >>> from anyseg import Segmenter
        >>> from anyts.language import Language
        >>> class Analyzer:
        ...     def annotate(self, document):
        ...         document.set_columns(upos=["X"] * len(document.words))
        >>> class Parser:
        ...     def annotate(self, document):
        ...         heads = [word.index for word in document.words]
        ...         document.set_columns(head=heads, deprel=["dep" if i else "root" for i in heads])
        >>> spanish = Language(Segmenter("es"), Analyzer, Parser)
        >>> list(spanish.iter_text_words("Salió del cine."))
        [(0, 5, 'Salió'), (6, 9, 'del'), (10, 14, 'cine')]
        >>> [(word.form, word.upos) for word in spanish.annotate_document("Salió del cine").words]
        [('Salió', 'X'), ('de', 'X'), ('el', 'X'), ('cine', 'X')]
    """

    def __init__(
        self,
        segmenter: Segmenter,
        analyzer: Callable[[], AnalyzerT],
        parser: Callable[[], ParserT],
        *,
        messages: Mapping[str, str] | None = None,
    ):
        self.segmenter = segmenter
        self.messages = _messages(messages)
        for value, what in ((analyzer, "analyzer"), (parser, "parser")):
            check_callable(value, what, message=self.messages["callable_param"])
        self._load_analyzer = load_once(analyzer)
        self._load_parser = load_once(parser)
        self._annotated_copy = lru_cache(maxsize=1)(self._copy_annotated)
        self._parsed_copy = lru_cache(maxsize=1)(self._copy_parsed)

    @property
    def analyzer(self) -> AnalyzerT:
        """Morphological analyzer, loaded on the first use"""
        return self._load_analyzer()

    @property
    def parser(self) -> ParserT:
        """Dependency parser, loaded on the first use"""
        return self._load_parser()

    def token_form(self, token: str, /) -> str:
        """
        Getting the text of a token of iter_tokens

        Description:
            The token as it is written by default; a language library overrides it to clean the
            token, and an empty string leaves the token out

        Arguments:
            token (str): Token of the segmenter

        Returns:
            str: Text of the token
        """
        return token

    def word_form(self, token: str, /) -> str:
        """
        Getting the text of a word of iter_text_words

        Description:
            The token as it is by default; a language library overrides it, for example to take
            the period of an abbreviation off

        Arguments:
            token (str): Text of a token (token_form)

        Returns:
            str: Text of the word
        """
        return token

    def iter_tokens(self, text: str) -> Iterator[tuple[int, int, str]]:
        """
        Splitting a string into tokens

        Arguments:
            text (str): Text string

        Returns:
            iterator[tuple[int, int, str]]: Position of the first character, position after the
                last character and text of each token (token_form)

        Raises:
            SourceTypeError: If the text is not a string
        """
        check_word(text, "text", message=self.messages["text_type"])
        return (
            (span.start, span.end, form)
            for span in self.segmenter.tokenize(text)
            if (form := self.token_form(span.text))
        )

    def iter_text_words(self, text: str) -> Iterator[tuple[int, int, str]]:
        """
        Extracting words with positions from a string

        Description:
            The tokens of iter_tokens without punctuation marks and symbols (is_punctuation)

        Arguments:
            text (str): Text string

        Returns:
            iterator[tuple[int, int, str]]: Position of the first character, position after the
                last character and text of each word (word_form)

        Raises:
            SourceTypeError: If the text is not a string
        """
        return (
            (start, end, self.word_form(token))
            for start, end, token in self.iter_tokens(text)
            if not is_punctuation(token)
        )

    def iter_text_sents(self, text: str) -> Iterator[tuple[int, int, str]]:
        """
        Splitting a string into sentences

        Arguments:
            text (str): Text string

        Returns:
            iterator[tuple[int, int, str]]: Position of the first character, position after the
                last character and text of each sentence

        Raises:
            SourceTypeError: If the text is not a string
        """
        check_word(text, "text", message=self.messages["text_type"])
        return ((span.start, span.end, span.text) for span in self.segmenter.sentenize(text))

    def get_document(
        self, source: str | Document, *, annotations: Collection[str] = ()
    ) -> Document:
        """
        Getting the document of a data source

        Description:
            A string is segmented, a Document is returned as it is. With annotations, a
            string is parsed for a column of the tree (head, deprel, deps) and annotated
            for the others. A Document is returned as it is with a tree in the first case,
            and in the second with those of the parts of speech and the lemmas that are
            read (the parts of speech for the features alone); one without them is annotated
            as by parse_document or annotate_document

        Arguments:
            source (str|Document): Data source
            annotations (list[str]): Columns of the document that are read, as those of
                Stats.annotations

        Returns:
            Document: Document of anySeg

        Raises:
            SourceTypeError: If the source is neither a string nor a Document
            ParameterError: If the annotations are not a list of columns of a document
        """
        unknown = _unknown_columns(annotations)
        if unknown:
            raise ParameterError(self.messages["annotations"].format(columns=unknown))
        if not _TREE_COLUMNS.isdisjoint(annotations):
            return self.parse_document(source)
        if annotations:
            columns = [column for column in _MORPHOLOGY if column in annotations]
            return self._with_morphology(source, columns or ["upos"])
        if isinstance(source, str):
            return self.segmenter.segment(source)
        return to_document(source, messages=self.messages)

    def annotate_document(self, source: str | Document) -> Document:
        """
        Getting the document of a data source with its morphology

        Description:
            The document of get_document with the lemmas, the parts of speech and the features
            of the analyzer. A Document with both parts of speech and lemmas is returned
            as it is; one with only one of them or none is annotated as a copy, where the
            analyzer replaces the one it has

        Arguments:
            source (str|Document): Data source

        Returns:
            Document: Document of anySeg

        Raises:
            SourceTypeError: If the source is neither a string nor a Document
        """
        return self._with_morphology(source, _MORPHOLOGY)

    def parse_document(self, source: str | Document) -> Document:
        """
        Getting the document of a data source with its morphology and syntax

        Description:
            The document of get_document with the annotation of the analyzer and the tree of
            the parser. A Document with a dependency parse is returned as it is, one without
            it is annotated and parsed as a copy, whatever its lemmas and parts of speech

        Arguments:
            source (str|Document): Data source

        Returns:
            Document: Document of anySeg

        Raises:
            SourceTypeError: If the source is neither a string nor a Document
        """
        document = self.get_document(source)
        if isinstance(source, str):
            return self._parsed(self._annotated(document))
        if any(head is not None for head in document.column("head")):
            return document
        return self._parsed_copy(document)

    def get_tree(self, document: Document) -> Tree:
        """
        Getting the dependency tree of a parsed document

        Description:
            The tree of the document (anyts.document.get_tree); an empty document has an empty
            tree

        Arguments:
            document (Document): Document with a dependency parse (parse_document)

        Returns:
            Tree: Tree of the document

        Raises:
            SourceTypeError: If the document is not a Document
            SourceError: If the document has no dependency parse
        """
        tree = get_tree(document, messages=self.messages)
        if tree.words and not any(document.column("deprel")):
            raise SourceError(self.messages["no_parse"])
        return tree

    def _with_morphology(self, source: str | Document, columns: Iterable[str]) -> Document:
        document = self.get_document(source)
        if isinstance(source, str):
            return self._annotated(document)
        if all(any(document.column(column)) for column in columns):
            return document
        return self._annotated_copy(document)

    def _annotated(self, document: Document) -> Document:
        annotated = self.analyzer.annotate(document)
        return document if annotated is None else annotated

    def _parsed(self, document: Document) -> Document:
        self.parser.annotate(document)
        return document

    def _copy_annotated(self, document: Document) -> Document:
        return self._annotated(copy(document))

    def _copy_parsed(self, document: Document) -> Document:
        return self._parsed(copy(self._annotated_copy(document)))
