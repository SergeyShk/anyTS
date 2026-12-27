from __future__ import annotations

import html
import io
import re
from collections.abc import Mapping, Sequence
from functools import partial
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from .constants import MESSAGES, REPORT_TEXTS, STATS_TITLES
from .exceptions import AnyTSError, MissingDependencyError, ParameterError
from .stats import Stats, _parts_dataframe, _read_columns, _shared_language
from .utils import check_bool, check_messages
from .visualizers._axes import check_viz

if TYPE_CHECKING:
    from anyseg import Document
    from matplotlib.figure import Figure
    from pandas import DataFrame

    from .language import Language
    from .visualizers.highlight import HighlightedText

# Sentences a plot of their lengths marks one by one; a longer text has its curve alone
_MARKED_SENTENCES = 300
# Style of the report, inline so that the file needs nothing else
_STYLE = """
body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 60rem; color: #222; }
h1, h2, h3 { font-weight: 600; }
table { border-collapse: collapse; margin: 0.5rem 0 1.5rem; }
th, td { border-bottom: 1px solid #ddd; padding: 0.25rem 0.75rem; text-align: left;
  vertical-align: top; }
td.number { text-align: right; font-variant-numeric: tabular-nums; }
figure { margin: 1rem 0; }
figure svg { max-width: 100%; height: auto; }
"""


class Report:
    """
    HTML report of the statistics of a text

    Description:
        One HTML file with no outside resources: the statistics of every class
        with their descriptions and readings (describe), as print_stats, the
        chosen statistics of every sentence (by_parts), at most max_sentences of
        them, the highlighted text and, with matplotlib (the extra viz), plots
        in SVG. The text is parsed once (parse), and every class counts it and
        its sentences by compute. Every section is a method section_<name> that
        gives a fragment of HTML, in the
        order of sections; a language library sets the classes, their titles,
        the columns of the sentences, the highlighting and the texts, and
        overrides or adds sections. Every text of the source or of the statistics
        goes through escape, and the page is the same for the same text

    Arguments:
        source (str|Document): Data source
        title (str): Title of the report; that of texts by default
        stats_classes (dict[str, type[Stats]]): Classes of statistics by name; those
            of the class by default
        skip_errors (bool): Leave out a class that cannot count the source, with its
            error in errors, instead of raising it

    Attributes:
        classes (dict[str, type[Stats]]): Classes of the report by name, set before parse
        document (Document): Document of the source
        title (str): Title of the report
        stats (dict[str, Stats]): Statistics of every class by name
        errors (dict[str, AnyTSError]): Errors of the classes left out by skip_errors

    Class attributes:
        stats_classes (dict[str, type[Stats]]): Classes of statistics by name
        titles (dict[str, str]): Headings of the classes by name; STATS_TITLES by default,
            and the name of a class without one
        language (Language|None): Input of the language, which gives parse the document of
            the source; that of the classes by default
        sentence_columns (tuple[tuple[str, str], ...]): Statistics of every sentence in
            the table of the sentences, as names of a class and of a statistic, a key
            of its flat statistics among them; those the classes of the report count. The
            characters, the words, the syllables, the reading ease and the water by default
        max_sentences (int): Sentences of the table, those with the highest values of
            its first statistic for a longer text; 100 by default
        highlight_class (type[HighlightedText]): Highlighting of the text, with its
            default layers; none by default
        highlight_params (dict[str, Any]): Parameters of highlight_class
        visualizer_labels (dict[str, dict[str, str]]): Labels of the plots by visualizer,
            over VISUALIZER_LABELS
        texts (dict[str, str]): Headings and labels by key (REPORT_TEXTS), complete as
            the messages of a class of statistics
        messages (dict[str, str]): Messages of its errors by key (MESSAGES)
        sections (tuple[str, ...]): Sections in their order

    Raises:
        ParameterError: When a class is defined, if its texts or messages are
            incomplete or have a field their default lacks; if skip_errors is not a
            bool or stats_classes is not a dictionary of classes of statistics
        SourceTypeError, SourceError: As the classes raise for the source, unless
            skip_errors

    Example:
        >>> from anyts.basic_stats import BasicStats
        >>> from anyts.report import Report
        >>> class Vowels(BasicStats):
        ...     def count_syllables(self, word):
        ...         return sum(char in "aeiou" for char in word.lower())
        >>> class VowelsReport(Report):
        ...     stats_classes = {"basic": Vowels}
        ...     sentence_columns = (("basic", "n_words"),)
        >>> page = VowelsReport("The cat sleeps. A dog barks loudly!").to_html()
        >>> page.startswith("<!DOCTYPE html>"), "<svg" in page
        (True, True)
    """

    stats_classes: ClassVar[Mapping[str, type[Stats]]] = {}
    titles: ClassVar[Mapping[str, str]] = STATS_TITLES
    language: ClassVar[Language[Any, Any] | None] = None
    # The first column picks the hard sentences: characters are closer than words to how
    # readers rate them
    sentence_columns: ClassVar[Sequence[tuple[str, str]]] = (
        ("basic", "n_chars"),
        ("basic", "n_words"),
        ("basic", "n_syllables"),
        ("readability", "flesch_reading_ease"),
        ("style", "water"),
    )
    max_sentences: ClassVar[int] = 100
    highlight_class: ClassVar[type[HighlightedText] | None] = None
    highlight_params: ClassVar[Mapping[str, Any]] = {}
    visualizer_labels: ClassVar[Mapping[str, Mapping[str, str]]] = {}
    texts: ClassVar[Mapping[str, str]] = REPORT_TEXTS
    messages: ClassVar[Mapping[str, str]] = MESSAGES
    sections: ClassVar[Sequence[str]] = ("statistics", "sentences", "highlight", "plots")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        check_messages(cls.texts, defaults=REPORT_TEXTS, retired=())
        check_messages(cls.messages, defaults=MESSAGES)

    def __init__(
        self,
        source: str | Document,
        *,
        title: str | None = None,
        stats_classes: Mapping[str, type[Stats]] | None = None,
        skip_errors: bool = False,
    ):
        from .document import _Shared, _sharing_document

        check_bool(skip_errors, "skip_errors", message=self.messages["bool_param"])
        classes = self.stats_classes if stats_classes is None else stats_classes
        _check_classes(classes, self.messages)
        # The classes of the object, which parse may read to annotate only what they need
        self.classes = classes
        self.document = self.parse(source)
        self.title = self.texts["title"] if title is None else title
        self.stats: dict[str, Stats] = {}
        self.errors: dict[str, AnyTSError] = {}
        # The statistics read once, so that a statistic computed when it is read raises here,
        # for its class
        self._values: dict[str, dict[str, Any]] = {}
        # The statistics of the report keep the tree and the sections use it, so it is not broken
        self._shared = _Shared(self.document)
        with _sharing_document(self.document, release=False, shared=self._shared):
            for name, cls in classes.items():
                try:
                    stats = self.compute(cls, self.document)
                    self._values[name] = stats.get_stats()
                except AnyTSError as error:
                    if not skip_errors:
                        raise
                    self.errors[name] = error
                else:
                    self.stats[name] = stats

    def parse(self, source: str | Document, /) -> Document:
        """
        Getting the document of a data source, once for all the sections

        Description:
            The document of language with the columns the classes of the report
            (annotations) and the layers of the highlighted text read; without a
            language to_document

        Arguments:
            source (str|Document): Data source

        Returns:
            Document: Document of anySeg
        """
        language = _shared_language(self.language, self.classes.values())
        if language is not None:
            columns = _read_columns(self.classes.values())
            if self.highlight_class is not None and "highlight" in self.sections:
                layers = self.highlight_class._layer_names(self.highlight_params.get("layers"))
                columns |= self.highlight_class._layer_columns(layers)
            return language.get_document(source, annotations=columns)
        from .document import to_document

        return to_document(source)

    @classmethod
    def compute(cls, stats_class: type[Stats], document: Document, /) -> Stats:
        """
        Getting the statistics of a class of the document or of its sentence

        Description:
            The class of the document; DiversityStats, which takes words, of the
            words of the document (document_words); BasicStats shared with the
            classes of readability that keep the numbers. A library overrides it for a
            class that takes something else or other parameters; Command.compute
            is this one of its report, so that the command counts alike

        Arguments:
            stats_class (type[Stats]): Class of statistics
            document (Document): Document of the text or of its sentence

        Returns:
            Stats: Statistics
        """
        from .basic_stats import BasicStats
        from .diversity_stats import DiversityStats
        from .document import _shared_value, document_words

        if issubclass(stats_class, DiversityStats) and (
            stats_class.__init__ is DiversityStats.__init__
        ):
            return stats_class(document_words(document))
        if issubclass(stats_class, BasicStats):
            return _shared_value(document, (stats_class, False), lambda: stats_class(document))
        return stats_class(document)  # type: ignore[call-arg]

    def to_html(self) -> str:
        """
        Getting the report as one HTML page

        Returns:
            str: HTML page
        """
        from .document import _Shared, _sharing_document

        try:
            with _sharing_document(self.document, release=False, shared=self._shared):
                body = "".join(getattr(self, f"section_{name}")() for name in self.sections)
        finally:
            # The page is made: the tree goes unless the statistics keep it
            self._shared = _Shared(self.document)
        style = _STYLE
        if self.highlight_class is not None and "highlight" in self.sections:
            style += self.highlight_class.css()
        return (
            f'<!DOCTYPE html>\n<html lang="{escape(self.texts["lang"])}">\n<head>\n'
            f'<meta charset="utf-8">\n<title>{escape(self.title)}</title>\n'
            f"<style>{style}</style>\n</head>\n<body>\n<main>\n"
            f"<h1>{escape(self.title)}</h1>\n{body}</main>\n</body>\n</html>\n"
        )

    def save(self, path: str | Path) -> None:
        """
        Writing the report to a file in UTF-8, the encoding the page declares

        Arguments:
            path (str|Path): Path of the file
        """
        Path(path).write_text(self.to_html(), encoding="utf-8")

    def section_statistics(self) -> str:
        """
        Getting the section of the statistics: a table per class with the
        description, the value and the reading of every statistic of stats_desc,
        as print_stats, the values of a dictionary from the most frequent and
        described by value_desc; the classes left out by skip_errors named

        Returns:
            str: Fragment of HTML
        """
        texts = self.texts
        tables = []
        if self.errors:
            names = ", ".join(self.titles.get(name, name) for name in self.errors)
            tables.append(f"<p>{escape(texts['left_out'].format(names=names))}</p>\n")
        for name, stats in self.stats.items():
            values = self._values[name]
            rows = []
            for stat, desc in stats.stats_desc.items():
                value = values[stat]
                if isinstance(value, Mapping):
                    # The values from the most frequent, as print_stats
                    pairs = sorted(value.items(), key=lambda pair: pair[1], reverse=True)
                    value = {stats.value_desc(stat, key): item for key, item in pairs}
                rows.append(
                    f"<tr><td>{escape(desc)}</td>"
                    f'<td class="number">{escape(_number(value, texts))}</td>'
                    f"<td>{escape(stats.describe(stat) or '')}</td></tr>"
                )
            tables.append(
                f"<h3>{escape(self.titles.get(name, name))}</h3>\n<table>\n"
                f"<tr><th>{escape(texts['statistic'])}</th>"
                f"<th>{escape(texts['value'])}</th><th>{escape(texts['reading'])}</th></tr>\n"
                + "\n".join(rows)
                + "\n</table>\n"
            )
        return _section(texts["statistics"], "".join(tables)) if self.stats or self.errors else ""

    def section_sentences(self) -> str:
        """
        Getting the section of the sentences: the text of every sentence with
        words, numbered as on the plot of their lengths, with the statistics of
        sentence_columns, none without them; a text of more than max_sentences
        such sentences has those with the highest values of the first statistic,
        in their order

        Returns:
            str: Fragment of HTML
        """
        texts = self.texts
        columns = [
            (name, stat)
            for name, stat in self.sentence_columns
            if name in self.stats and stat in self.stats[name]._flat(self._values[name])
        ]
        if not columns:
            return ""
        first_name = columns[0][0]
        tables = self._sentences_tables({first_name: type(self.stats[first_name])})
        heads = "".join(
            f"<th>{escape(self.stats[name].stats_desc.get(stat, stat))}</th>"
            for name, stat in columns
        )
        from .visualizers.sentences import _document_lengths

        first = tables[first_name]
        lengths = _document_lengths(self.document)
        numbers = [number for number, length in enumerate(lengths) if length]
        places = {number: place for place, number in enumerate(numbers, start=1)}
        note = ""
        if len(numbers) > self.max_sentences:
            name, stat = columns[0]
            ranked = tables[name][stat].reset_index(drop=True).iloc[numbers]
            top = ranked.sort_values(ascending=False, kind="stable", na_position="last")
            note = "<p>{}</p>\n".format(
                escape(
                    texts["top_sentences"].format(
                        shown=self.max_sentences,
                        total=len(numbers),
                        stat=self.stats[name].stats_desc.get(stat, stat),
                    )
                )
            )
            numbers = sorted(top.index[: self.max_sentences])
        # The other classes count only the sentences shown, together
        others = {name: type(self.stats[name]) for name, _ in columns if name not in tables}
        tables.update(self._sentences_tables(others, set(numbers)))
        text = self.document.text
        bounds = first[["start", "end"]].to_numpy().tolist()
        rows = []
        for number in numbers:
            start, end = bounds[number]
            cells = "".join(
                f'<td class="number">{escape(_cell(tables[name][stat].iloc[number], texts))}</td>'
                for name, stat in columns
            )
            rows.append(
                f'<tr><td class="number">{places[number]}</td>'
                f"<td>{escape(text[start:end])}</td>{cells}</tr>"
            )
        return _section(
            texts["sentences"],
            note
            + f"<table>\n<tr><th>#</th><th>{escape(texts['sentence'])}</th>{heads}</tr>\n"
            + "\n".join(rows)
            + "\n</table>\n",
        )

    def _sentences_tables(
        self, classes: Mapping[str, type[Stats]], numbers: set[int] | None = None
    ) -> dict[str, DataFrame]:
        """Tables of the statistics of every sentence of the document, or of those of numbers,
        by the name of a class, counted by compute, the classes together"""
        from .stats import _count_classes_parts

        counted = _count_classes_parts(
            classes,
            self.document,
            "sentences",
            lambda cls: partial(self.compute, cls),
            numbers,
        )
        tables = {}
        for name, found in counted.items():
            if isinstance(found, AnyTSError):
                raise found
            tables[name] = _parts_dataframe(
                [(number, *part) for number, part in enumerate(found)], "sentence"
            )
        return tables

    def section_highlight(self) -> str:
        """
        Getting the section of the highlighted text, with the default layers of
        highlight_class, its styles in the head of the page; none without it

        Returns:
            str: Fragment of HTML
        """
        if self.highlight_class is None:
            return ""
        text = self.highlight_class(self.document, **self.highlight_params)
        return _section(self.texts["highlight"], text.to_html(css=False))

    def section_plots(self) -> str:
        """
        Getting the section of the plots of plots, in SVG

        Returns:
            str: Fragment of HTML, empty without matplotlib: plots is then not called
        """
        try:
            check_viz("matplotlib", self.messages)
        except MissingDependencyError:
            return ""
        figures = "".join(
            f"<figure>\n{_svg(figure, f'plot{number}-')}\n"
            f"<figcaption>{escape(caption)}</figcaption>\n</figure>\n"
            for number, (caption, figure) in enumerate(self.plots(), start=1)
        )
        return _section(self.texts["plots"], figures) if figures else ""

    def plots(self) -> list[tuple[str, Figure]]:
        """
        Getting the plots of the report with their captions

        Description:
            The lengths of the sentences (sentence_lengths_plot) by default, with
            the labels of visualizer_labels, a mark on every sentence of a text
            of a few hundred of them; a text without sentences has none. A
            library overrides it to add its own, made on a Figure of matplotlib,
            not of pyplot, so that a command chooses no interactive backend

        Returns:
            list[tuple[str, Figure]]: Captions and figures of matplotlib

        Raises:
            MissingDependencyError: If matplotlib is not installed (the extra viz)
        """
        check_viz("matplotlib", self.messages)
        from matplotlib.figure import Figure

        from .visualizers.sentences import sentence_lengths_plot

        figure = Figure(figsize=(9, 4))
        ax = figure.subplots()
        try:
            sentence_lengths_plot(
                self.document,
                ax=ax,
                labels=self.visualizer_labels.get("sentence_lengths_plot"),
            )
        except AnyTSError:
            return []
        if len(self.document.sentences) > _MARKED_SENTENCES:
            legend = ax.get_legend()
            for line in [*ax.get_lines(), *(legend.get_lines() if legend else [])]:
                line.set_marker("")
        return [(self.texts["sentence_lengths"], figure)]


def escape(value: object) -> str:
    """
    Getting a text for HTML

    Description:
        The characters & < > " ' as character references, so that a text of the
        source or of the statistics never becomes markup

    Arguments:
        value (object): Value; its str

    Returns:
        str: Text for HTML

    Example:
        >>> from anyts.report import escape
        >>> escape('<script>alert("x")</script>')
        '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;'
    """
    return html.escape(str(value), quote=True)


def _check_classes(classes: Any, messages: Mapping[str, str]) -> None:
    """Classes of statistics of a report: a dictionary of subclasses of Stats by name"""
    values = list(classes.values()) if isinstance(classes, Mapping) else [classes]
    wrong = [
        value for value in values if not (isinstance(value, type) and issubclass(value, Stats))
    ]
    if not isinstance(classes, Mapping) or wrong:
        value = wrong[0] if wrong else classes
        name = value.__name__ if isinstance(value, type) else type(value).__name__
        raise ParameterError(messages["report_stats_classes"].format(type=name))


def _section(heading: str, content: str) -> str:
    """Section of the report with its heading"""
    return f"<section>\n<h2>{escape(heading)}</h2>\n{content}</section>\n"


def _number(value: Any, texts: Mapping[str, str]) -> str:
    """Value of a statistic as text: a float with two decimals, a small one with two significant
    digits, an undefined one as the text of undefined, a dictionary as its pairs"""
    if isinstance(value, Mapping):
        return ", ".join(f"{key}: {_number(item, texts)}" for key, item in value.items())
    if value is None or (isinstance(value, float) and not isfinite(value)):
        return texts["undefined"]
    if isinstance(value, float):
        return f"{value:.2g}" if 0 < abs(value) < 0.1 else f"{value:.2f}"
    return str(value)


def _cell(value: Any, texts: Mapping[str, str]) -> str:
    """Value of a statistic of a sentence, undefined for a sentence without statistics"""
    from pandas import isna

    return texts["undefined"] if isna(value) else _number(value, texts)


def _svg(figure: Figure, prefix: str) -> str:
    """SVG of a figure of matplotlib, with the text as paths, so that it needs no font, the same
    for the same figure, its ids starting with the prefix, so that those of several figures of a
    page differ"""
    import matplotlib

    buffer = io.StringIO()
    with matplotlib.rc_context({"svg.fonttype": "path", "svg.hashsalt": "anyts"}):
        figure.savefig(
            buffer,
            format="svg",
            bbox_inches="tight",
            metadata={"Date": None, "Creator": None, "Format": None, "Type": None},
        )
    svg = buffer.getvalue()
    return re.sub(r'(\bid="|href="#|url\(#)', rf"\1{prefix}", svg[svg.index("<svg") :])
