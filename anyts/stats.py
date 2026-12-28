from __future__ import annotations

from collections.abc import Callable, Container, Hashable, Iterable, Mapping, Sequence
from functools import partial
from itertools import pairwise
from math import isfinite
from numbers import Real
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, cast

from .constants import MESSAGES
from .exceptions import (
    AnyTSError,
    ParameterError,
    SourceError,
    SourceTypeError,
    UnknownStatError,
)
from .utils import _messages, _unknown_columns, check_bool, check_messages, check_number

if TYPE_CHECKING:
    from anyseg import Document
    from pandas import DataFrame

    from .language import Language

Band = TypeVar("Band")
# The statistics of an object read once (get_stats), with its class, which flattens them
StatsRow = tuple[type["Stats"], dict[str, Any]]


class Stats:
    """
    Base of the classes of statistics of a text

    Description:
        The common interface of the statistics of a text. A class names its
        statistics in stats_desc, each an attribute or a property of the object

    Methods:
        parse: Document of a data source
        by_parts: Statistics of every sentence, line or paragraph of a data source
        parts_document: Document whose parts by_parts counts
        stat_names: Names of the statistics of get_stats
        get_stats: Getting the computed statistics
        to_dataframe: Getting the computed statistics as a one-row frame
        print_stats: Printing the computed statistics with descriptions
        value_desc: Description of a value of a dictionary statistic
        level_scale: Interpretation scale of a statistic, level_scales by default
        describe: Reading of a statistic by its scale

    Class attributes:
        stats_desc (dict[str, str]): Statistics of get_stats and their descriptions for
            print_stats
        stats_headers (tuple[str, str]): Headers of the columns for print_stats
        level_scales (dict[str, tuple[tuple[float, str], ...]]): Interpretation scales
            of describe by statistic, as lower bounds and their bands
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)
        part_kinds (tuple[str, ...]): Parts of by_parts the class counts, the first by
            default: sentences, lines and paragraphs
        language (Language|None): Input of the language, which gives parse the document of a
            source; None by default
        annotations (tuple[str, ...]): Columns of the document the class reads (upos, lemma,
            feats, deprel...), which the language annotates

    Raises:
        ParameterError: When a class is defined, if its messages are incomplete,
            its annotations are not a list of columns of a document, or its scales
            are not pairs of a finite lower bound and a band with the bounds descending

    Example:
        >>> from anyts.stats import Stats
        >>> class TextSize(Stats):
        ...     stats_desc = {"n_words": "Words", "c_lengths": "Words by length"}
        ...     level_scales = {"n_words": ((100, "long"), (0, "short"))}
        ...     def __init__(self, text):
        ...         words = text.split()
        ...         self.n_words = len(words)
        ...         self.c_lengths = {3: sum(len(word) == 3 for word in words)}
        >>> size = TextSize("The cat sat on the mat")
        >>> size.get_stats(), size.get_stats(flat=True)
        ({'n_words': 6, 'c_lengths': {3: 5}}, {'n_words': 6, 'c_lengths_3': 5})
        >>> size.describe("n_words")
        'short'
    """

    stats_desc: ClassVar[Mapping[str, str]] = {}
    stats_headers: ClassVar[tuple[str, str]] = ("Statistic", "Value")
    level_scales: ClassVar[Mapping[str, tuple[tuple[float, str], ...]]] = {}
    messages: ClassVar[Mapping[str, str]] = MESSAGES
    part_kinds: ClassVar[tuple[str, ...]] = ("sentences", "lines", "paragraphs")
    language: ClassVar[Language[Any, Any] | None] = None
    annotations: ClassVar[tuple[str, ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        check_messages(cls.messages)
        _check_scales(cls.level_scales, f"level_scales of {cls.__name__}")
        unknown = _unknown_columns(cls.annotations)
        if unknown:
            raise ParameterError(cls.messages["annotations"].format(columns=unknown))

    def parse(self, source: str | Document, /) -> Document:
        """
        Getting the document of a data source

        Description:
            The document of language with the columns of annotations (get_document);
            without a language to_document: a Document as it is, a string split into
            words of \\w, punctuation marks and the sentences of SentsExtractor

        Arguments:
            source (str|Document): Data source

        Returns:
            Document: Document of anySeg

        Raises:
            SourceTypeError: If the source is neither a string nor a Document object
        """
        if self.language is not None:
            return self.language.get_document(source, annotations=_read_columns([type(self)]))
        from .document import to_document

        return to_document(source, messages=self.messages)

    def document_of(self, source: str | Document, /) -> Document:
        """
        Getting the document of parse, checked to be a Document

        Description:
            The document the core reads; a subclass that annotates the source in
            its own hook calls it rather than parse

        Arguments:
            source (str|Document): Data source

        Returns:
            Document: Document of anySeg

        Raises:
            SourceTypeError: If parse returns no Document
        """
        from .document import _parsed

        return _parsed(self, source)

    @classmethod
    def by_parts(
        cls, source: str | Document, *, kind: str | None = None, **params: Any
    ) -> DataFrame:
        """
        Getting the statistics of every sentence, line or paragraph of a data source

        Description:
            The source is parsed once (parts_document), and the class with the
            parameters counts the document of every part (document_part). A line
            is the sentences between line breaks, and a paragraph those between
            blank lines, so that a text with a paragraph on every line has as
            many lines as paragraphs and one paragraph; a sentence that runs over
            a line break, as in a verse, stays in one line. The table has a row
            per part, its start and end in the text of the document and its flat
            statistics (stats_dataframe), the counts as integers; a part without
            words, such as a line of asterisks, or one the class cannot count,
            such as a number alone on a line for a class without numbers among
            its words, has its row without statistics. A statistic that compares
            the sentences of a text, as the similarity of adjacent sentences, is
            undefined in a part of one sentence

        Arguments:
            source (str|Document): Data source
            kind (str): Parts, one of part_kinds of the class; the first of them by
                default
            **params: Parameters of the class

        Returns:
            pandas.DataFrame: Table of the parts, indexed by their number

        Raises:
            ParameterError: If the class counts no parts, or the kind is not one of
                part_kinds
            SourceTypeError, SourceError: As the class raises for the source, when it
                can count none of its parts

        Example:
            >>> from anyts.basic_stats import BasicStats
            >>> class Vowels(BasicStats):
            ...     def count_syllables(self, word):
            ...         return sum(char in "aeiou" for char in word.lower())
            >>> Vowels.by_parts("The cat sleeps. A dog barks loudly.")[["start", "end", "n_words"]]
                      start  end  n_words
            sentence
            0             0   15        3
            1            16   35        4
        """
        kind = cls._parts_kind(kind)
        return _parts_dataframe(
            [
                (number, *part)
                for number, part in enumerate(cls._count_parts(source, kind, params))
            ],
            kind[:-1],
        )

    @classmethod
    def parts_document(cls, source: str | Document, /, **params: Any) -> Document:
        """
        Getting the document whose parts by_parts counts

        Description:
            parse of an object of the class made without __init__ by default, so
            a parse that reads only the class serves; a class whose parse needs
            its parameters, or that annotates a string outside parse, overrides
            it, so that the parts have the annotation of an object of the class

        Arguments:
            source (str|Document): Data source
            **params: Parameters of the class

        Returns:
            Document: Document of anySeg
        """
        return cls.__new__(cls).document_of(source)

    @classmethod
    def _parts_kind(cls, parts: object) -> str:
        """Parts of by_parts, the first of part_kinds for None, checked to be one of them"""
        if not cls.part_kinds:
            raise ParameterError(cls.messages["no_part_kinds"].format(cls=cls.__name__))
        if parts is None:
            return cls.part_kinds[0]
        if not isinstance(parts, str) or parts not in cls.part_kinds:
            raise ParameterError(
                cls.messages["parts_kind"].format(parts=repr(parts), kinds=cls.part_kinds)
            )
        return parts

    @classmethod
    def _count_parts(
        cls, source: str | Document, parts: str, params: Mapping[str, Any]
    ) -> list[tuple[int, int, StatsRow | None]]:
        """Start, end and statistics of every part of a source parsed once, None for a part
        without words or one the class cannot count, such as a number alone on a line for a
        class without numbers; when it can count no part, the error of the class for the whole
        document, so that a source without words raises as the class does"""
        kind = cls._parts_kind(parts)
        document = cls.parts_document(source, **params)
        (counted,) = _count_parts_of(document, kind, [(cls, partial(cast(Any, cls), **params))])
        if isinstance(counted, AnyTSError):
            raise counted
        return counted

    def stat_names(self) -> tuple[str, ...]:
        """
        Getting the names of the statistics of get_stats

        Returns:
            tuple[str, ...]: Names of the statistics, the keys of stats_desc by default
        """
        return tuple(self.stats_desc)

    def get_stats(self, *, flat: bool = False) -> dict[str, Any]:
        """
        Getting the computed statistics

        Arguments:
            flat (bool): Turn the values of the dictionary statistics into keys of
                their own, joined to the name of the statistic with an underscore

        Returns:
            dict[str, Any]: Copy of the statistics of stat_names

        Raises:
            ParameterError: If flat is not a bool
        """
        check_bool(flat, "flat", message=self.messages["bool_param"])
        stats = {stat: getattr(self, stat) for stat in self.stat_names()}
        return self._flat(stats) if flat else _copy(stats)

    @classmethod
    def _flat(cls, stats: Mapping[str, Any]) -> dict[str, Any]:
        """Flat statistics of get_stats(flat=True) from the nested ones"""
        return _flatten(stats)

    def to_dataframe(self) -> DataFrame:
        """
        Getting the computed statistics as a one-row frame

        Description:
            A dictionary statistic gives columns only for the keys of this object:
            in a frame of several objects a count one lacks is NaN

        Returns:
            pandas.DataFrame: Frame with a column for every key of the flat statistics
        """
        from pandas import DataFrame

        return DataFrame([self.get_stats(flat=True)])

    def print_stats(self) -> None:
        """Printing the computed statistics of stats_desc with descriptions"""
        stats = self.get_stats()
        _print_table(
            [(desc, stats[stat]) for stat, desc in self.stats_desc.items()], self.stats_headers
        )

    def value_desc(self, stat: str, value: Hashable, /) -> str:
        """
        Getting the description of a value of a dictionary statistic

        Description:
            The value itself by default, as the length of the words by length; a
            class whose values have descriptions overrides it, as MorphStats

        Arguments:
            stat (str): Name of the statistic
            value (Hashable): Value, a key of the counts of the statistic

        Returns:
            str: Description of the value
        """
        return str(value)

    def level_scale(self, stat: str, /) -> tuple[tuple[float, str], ...] | None:
        """
        Getting the interpretation scale of a statistic

        Description:
            level_scales by default; a class whose scales depend on its
            parameters overrides the method, which describe follows

        Arguments:
            stat (str): Name of the statistic

        Returns:
            tuple[tuple[float, str], ...] | None: Lower bounds and their bands, None
                for a statistic without a scale
        """
        return self.level_scales.get(stat) if isinstance(stat, str) else None

    def describe(self, stat: str) -> str | None:
        """
        Getting the reading of a statistic by its scale

        Description:
            The band of the scale of level_scale. A statistic is a name of
            stat_names or a public property of the class; a key of the flat
            statistics (get_stats(flat=True)) has no scale, and so has a key of
            any value of a dictionary statistic, which the table of another
            text may have

        Arguments:
            stat (str): Name of the statistic

        Returns:
            str | None: Band of the scale; None for a statistic without a scale
                or an undefined value

        Raises:
            UnknownStatError: If the class has no such statistic
        """
        if self._is_flat_key(stat):
            return None
        self._check_stat(stat)
        scale = self.level_scale(stat)
        if scale is None:
            return None
        value = getattr(self, stat)
        if isinstance(value, Real) and not isfinite(value):
            return None
        return scale_level(value, scale)

    def _is_flat_key(self, stat: object) -> bool:
        """Whether a name is a key of the flat statistics that is no statistic of its own"""
        if not isinstance(stat, str):
            return False
        names = self.stat_names()
        # The statistics are computed only for a name that begins as one of them
        prefixed = [name for name in names if stat.startswith(f"{name}_")]
        if stat in names or not prefixed:
            return False
        # Any value of a dictionary statistic: another text may have it in its table
        stats = self.get_stats()
        return any(isinstance(stats.get(name), Mapping) for name in prefixed)

    def _check_stat(self, stat: object) -> None:
        """Raising UnknownStatError for a name neither of stat_names nor a public property"""
        names = self.stat_names()
        if (
            isinstance(stat, str)
            and not stat.startswith("_")
            and (stat in names or isinstance(getattr(type(self), stat, None), property))
        ):
            return
        raise UnknownStatError(self.messages["unknown_stat"].format(stat=stat, stats=names))


def _copy(stats: Mapping[Any, Any]) -> dict[Any, Any]:
    """Copy of a dictionary with copies of its nested dictionaries"""
    return {
        key: _copy(value) if isinstance(value, Mapping) else value for key, value in stats.items()
    }


def _flatten(stats: Mapping[Any, Any], prefix: str = "") -> dict[str, Any]:
    """Flat dictionary with the keys of the nested ones joined to their names"""
    flat: dict[str, Any] = {}
    for key, value in stats.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping):
            flat.update(_flatten(value, f"{name}_"))
        else:
            flat[name] = value
    return flat


def _print_table(rows: Iterable[tuple[str, Any]], headers: tuple[str, str]) -> None:
    """Printing descriptions and their values in two columns as wide as their longest cell"""
    cells = [(desc, _format(value)) for desc, value in rows]
    stat_header, value_header = headers
    left = max([len(stat_header), *(len(desc) for desc, _ in cells)]) + 1
    right = max([8, len(value_header), *(len(value) for _, value in cells)]) + 2
    print(f"{stat_header:^{left}}|{value_header:^{right}}")
    print("-" * (left + 1 + right))
    for desc, value in cells:
        print(f"{desc:{left}}|{value:^{right}}")


def _format(value: Any) -> str:
    """Value for _print_table, a float with two decimals"""
    return f"{value:.2f}" if isinstance(value, float) else str(value)


def _read_columns(classes: Iterable[type[Stats]]) -> frozenset[str]:
    """The columns of a document the classes read (annotations), those of the basic statistics of
    a class of readability among them"""
    columns: set[str] = set()
    for cls in classes:
        basic: type[Stats] | None = getattr(cls, "basic_stats_class", None)
        columns.update(cls.annotations, () if basic is None else basic.annotations)
    return frozenset(columns)


def _shared_language(
    language: Language[Any, Any] | None, classes: Iterable[type[Stats]]
) -> Language[Any, Any] | None:
    """The language of a report or of a command: its own, or without it that of its classes"""
    if language is not None:
        return language
    return next((cls.language for cls in classes if cls.language is not None), None)


def _check_scales(scales: object, what: str) -> None:
    """Checking the scales of the statistics of a class by their names"""
    if not isinstance(scales, Mapping):
        raise ParameterError(f"The {what} must be a mapping of a statistic to its scale")
    for stat, scale in scales.items():
        _check_scale(scale, f"scale of {stat} in the {what}")


def _check_scale(
    scale: Iterable[tuple[float, Band]],
    what: str = "scale",
    messages: Mapping[str, str] = MESSAGES,
) -> list[tuple[float, Band]]:
    """Bands of a scale, checked to be pairs of a finite lower bound and a band, bounds descending"""
    try:
        bands = [(threshold, band) for threshold, band in scale]
    except (TypeError, ValueError):
        raise ParameterError(messages["scale_type"].format(param=what)) from None
    if not bands:
        raise ParameterError(messages["empty_scale"].format(param=what))
    for threshold, _ in bands:
        check_number(threshold, "lower bound of a band", message=messages["number_param"])
    bounds = [threshold for threshold, _ in bands]
    if any(lower >= upper for upper, lower in pairwise(bounds)):
        raise ParameterError(messages["scale_order"].format(param=what, bounds=bounds))
    return bands


def scale_level(
    value: float, scale: Iterable[tuple[float, Band]], *, messages: Mapping[str, str] | None = None
) -> Band:
    """
    Getting the band of a scale for a value

    Description:
        The first band whose lower bound the value reaches; the lowest band
        is open below

    Arguments:
        value (float): Value of a metric
        scale (list[tuple[float, Any]]): Lower bounds and their bands in descending order
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        Any: Band of the scale

    Raises:
        ParameterError: If the value is not a finite number, or the scale is empty,
            not a list of pairs of a finite lower bound and a band, or its bounds do
            not descend

    Example:
        >>> from anyts.constants import READING_EASE_LEVELS
        >>> from anyts.readability_stats import scale_level
        >>> scale_level(45, READING_EASE_LEVELS), scale_level(-40, READING_EASE_LEVELS)
        ('college', 'professional')
    """
    messages = _messages(messages)
    check_number(value, "value", message=messages["number_param"])
    bands = _check_scale(scale, "scale", messages)
    for threshold, band in bands:
        if value >= threshold:
            return band
    return bands[-1][1]


def stats_dataframe(
    stats: Iterable[Stats],
    *,
    index: Sequence[Hashable] | None = None,
    messages: Mapping[str, str] | None = None,
) -> DataFrame:
    """
    Getting the flat statistics of several objects as one table

    Description:
        A row per object, its flat statistics (get_stats(flat=True)), and a column
        for every key of any of them. A value of a dictionary statistic an object
        lacks is 0, since its text has no such value; any other value it lacks is
        NaN. The values of a dictionary with keys of numbers, such as the words
        by their length, go in the order of the keys

    Arguments:
        stats (list[Stats]): Objects of statistics
        index (list): Labels of the rows; their numbers by default
        messages (dict[str, str]): Messages of the errors by key, in place of those of the
            library

    Returns:
        pandas.DataFrame: Table of the statistics

    Raises:
        SourceTypeError: If an object is not of a class of statistics

    Example:
        >>> from anyts.stats import Stats, stats_dataframe
        >>> class TextSize(Stats):
        ...     stats_desc = {"n_words": "Words", "c_lengths": "Words by length"}
        ...     def __init__(self, text):
        ...         words = text.split()
        ...         self.n_words = len(words)
        ...         self.c_lengths = dict(sorted(Counter(map(len, words)).items()))
        >>> from collections import Counter
        >>> stats_dataframe([TextSize("The cat sat"), TextSize("A mouse ran away")])
           n_words  c_lengths_1  c_lengths_3  c_lengths_4  c_lengths_5
        0        3            0            3            0            0
        1        4            1            1            1            1
    """
    messages = _messages(messages)
    given: object = stats
    if isinstance(given, str) or not isinstance(given, Iterable):
        raise SourceTypeError(messages["stats_objects"].format(type=type(given).__name__))
    objects = list(given)
    for item in objects:
        if not isinstance(item, Stats):
            raise SourceTypeError(messages["stats_objects"].format(type=type(item).__name__))
    return _stats_table([_stats_row(item) for item in objects], index)


def _count_parts_of(
    document: Document,
    kind: str,
    counters: Sequence[tuple[type[Stats], Callable[[Document], Stats]]],
    numbers: Container[int] | None = None,
) -> list[list[tuple[int, int, StatsRow | None]] | AnyTSError]:
    """The parts of a document counted by several classes with the makes of their statistics, as
    Stats._count_parts counts them: every part is cut once and its classes share its tree and
    values (_sharing_document); a class with an error of another kind than SourceError, or that
    can count no part, gets its error in place of its parts"""
    from .document import _document_parts, _sharing_document, document_words

    counted: list[list[tuple[int, int, StatsRow | None]]] = [[] for _ in counters]
    failures: list[SourceError | None] = [None] * len(counters)
    errors: list[AnyTSError | None] = [None] * len(counters)
    for number, (start, end, part) in enumerate(_document_parts(document, kind)):
        rows: list[StatsRow | None] = [None] * len(counters)
        if (numbers is None or number in numbers) and document_words(part):
            # The statistics of a part are dropped after their rows, so its tree goes with them
            with _sharing_document(part, release=True):
                for index, (_, make) in enumerate(counters):
                    if errors[index] is not None:
                        continue
                    try:
                        rows[index] = _stats_row(make(part))
                    except SourceError as error:
                        failures[index] = failures[index] or error
                    except AnyTSError as error:
                        errors[index] = error
        for index, row in enumerate(rows):
            counted[index].append((start, end, row))
    results: list[list[tuple[int, int, StatsRow | None]] | AnyTSError] = []
    for (cls, make), rows_of, failure, refused in zip(
        counters, counted, failures, errors, strict=True
    ):
        if refused is None and numbers is None and all(row is None for _, _, row in rows_of):
            results.append(_whole_error(cls, make, document, failure))
        else:
            results.append(rows_of if refused is None else refused)
    return results


def _count_classes_parts(
    classes: Mapping[str, type[Stats]],
    source: str | Document,
    kind: str,
    make: Callable[[type[Stats]], Callable[[Document], Stats]],
    numbers: Container[int] | None = None,
) -> dict[str, list[tuple[int, int, StatsRow | None]] | AnyTSError]:
    """The parts of a source counted by several classes by name, in their order: the classes
    whose parts_document gives one document count its parts together (_count_parts_of); a
    class gets its error in place of its parts"""
    found: dict[str, list[tuple[int, int, StatsRow | None]] | AnyTSError] = {}
    groups: dict[int, tuple[Document, list[str]]] = {}
    for name, cls in classes.items():
        try:
            cls._parts_kind(kind)
            document = cls.parts_document(source)
        except AnyTSError as error:
            found[name] = error
            continue
        groups.setdefault(id(document), (document, []))[1].append(name)
    for document, names in groups.values():
        counters = [(classes[name], make(classes[name])) for name in names]
        found.update(zip(names, _count_parts_of(document, kind, counters, numbers), strict=True))
    return {name: found[name] for name in classes}


def _whole_error(
    cls: type[Stats],
    make: Callable[[Document], Stats],
    document: Document,
    failure: SourceError | None,
) -> AnyTSError:
    """The error of a class that counts no part: its error for the whole document, as the class
    checks its parameters there, else that of a part or no_words"""
    try:
        _stats_row(make(document))
    except AnyTSError as error:
        return error
    return failure or SourceError(cls.messages["no_words"])


def _stats_row(stats: Stats) -> StatsRow:
    """Statistics of an object for a table, read once"""
    return type(stats), stats.get_stats()


def _stats_table(rows: Sequence[StatsRow], index: Sequence[Hashable] | None) -> DataFrame:
    """Table of the flat statistics of stats_dataframe: a value of a dictionary statistic a row
    lacks is 0, the values of a dictionary with keys of numbers in their order"""
    from pandas import DataFrame

    # The keys of every dictionary statistic over all the rows, in order, those of its flat
    # statistics alone, as a class may leave some out of them; the flat statistics of a row are
    # made as it is read, not kept for all of them
    keys: dict[str, dict[Any, None]] = {}
    for cls, nested in rows:
        flat = cls._flat(nested)
        for name, value in nested.items():
            if isinstance(value, Mapping):
                found = keys.setdefault(name, {})
                found.update((key, None) for key in value if f"{name}_{key}" in flat)
    # The columns of every dictionary statistic, made once for all the rows
    names: dict[str, list[str]] = {}
    for name, found in keys.items():
        ordered = list(found)
        if all(isinstance(key, Real) and not isinstance(key, bool) for key in ordered):
            ordered.sort()
        names[name] = [f"{name}_{key}" for key in ordered]
    columns: dict[str, None] = {}
    table = []
    for cls, nested in rows:
        flat = cls._flat(nested)
        row: dict[str, Any] = {}
        for name, value in nested.items():
            if isinstance(value, Mapping):
                row.update((column, flat.get(column, 0)) for column in names[name])
            else:
                row[name] = value
        columns.update(dict.fromkeys(row))
        table.append(row)
    return DataFrame(table, index=index, columns=list(columns))


def _parts_dataframe(
    parts: Sequence[tuple[Hashable, int, int, StatsRow | None]], name: str | Sequence[str]
) -> DataFrame:
    """Table of parts: a row per part labelled by its key, with its start, its end and the flat
    statistics of stats_dataframe, none for a part without them, the counts as integers; name
    names the index, or its levels for keys that are tuples, such as a text and the number of
    its part"""
    from pandas import DataFrame, Index, MultiIndex
    from pandas.api.types import is_bool_dtype, is_integer_dtype

    names = [name] if isinstance(name, str) else list(name)

    def labels(keys: list[Hashable]) -> Index:
        if len(names) > 1:
            return MultiIndex.from_tuples(keys, names=names)
        return Index(keys, name=names[0])

    bounds = DataFrame(
        {"start": [start for _, start, _, _ in parts], "end": [end for _, _, end, _ in parts]},
        index=labels([key for key, _, _, _ in parts]),
    )
    counted = [(key, row) for key, _, _, row in parts if row is not None]
    table = _stats_table([row for _, row in counted], labels([key for key, _ in counted]))
    # A count stays an integer in the rows of the parts without statistics
    table = table.astype(
        {
            column: "Int64"
            for column, dtype in table.dtypes.items()
            if is_integer_dtype(dtype) and not is_bool_dtype(dtype)
        }
    )
    return bounds.join(table)
