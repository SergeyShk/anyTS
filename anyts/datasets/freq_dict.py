import csv
from collections.abc import Iterator, Mapping
from itertools import islice
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, NamedTuple

from ..exceptions import ParameterError
from ..utils import check_number, check_word, fold_form, load_once
from . import ArchiveDataset, check_limit


class Entry(NamedTuple):
    """
    Entry of a frequency dictionary

    Attributes:
        lemma (str): Lemma, folded for the lookup
        pos (tuple[str, ...]): Parts of speech of the lemma
        ipm (float): Occurrences per million words, summed over the parts of speech
        range (int): Number of the parts of the corpus in which the lemma occurs
        dispersion (int): Juilland's D over the parts of the corpus, from 0 to 100
        docs (int): Number of texts in which the lemma occurs
    """

    lemma: str
    pos: tuple[str, ...]
    ipm: float
    range: int
    dispersion: int
    docs: int


class FreqDict(ArchiveDataset):
    """
    Base of a frequency dictionary of lemmas

    Description:
        The file filename is a UTF-8 table with a heading, its columns separated by tabs:
        lemma, part of speech, frequency per million words, range, dispersion and number
        of texts. For a lookup the parts of speech of a lemma are merged: the frequencies
        are summed, the range, the dispersion and the number of texts are the greatest
        ones. The file is read once for all the objects of a class

    Arguments:
        data_dir (str|Path): Directory of the dictionary; default_dir by default

    Attributes:
        entries (Mapping[str, Entry]): Entries by lemma, the parts of speech merged
        min_ipm (float): Minimum frequency of an entry
        word_ipm (Mapping[str, float]): Frequencies by the key a word form reaches without
            a part of speech - the reference of keyness

    Methods:
        fold: Folding of a lemma for its lookup
        word_key: Key a word form written as a lemma reaches without a part of speech
        lookup: Getting the entry of a lemma
        ipm: Getting the frequency of a lemma
        get_texts: Getting the lemmas of the dictionary
        get_records: Getting the records of the dictionary

    Class attributes:
        pos_tags (tuple[str, ...]): Parts of speech of the dictionary

    Raises:
        SourceTypeError: If the directory of the data is neither a string nor a Path
        DatasetNotFoundError: If the dictionary is read before it is downloaded
    """

    pos_tags: ClassVar[tuple[str, ...]] = ()

    def __init__(self, *, data_dir: str | Path | None = None) -> None:
        super().__init__(data_dir=data_dir)
        # A string: the hash of a Path would be computed at every lookup
        self._path: str | None = None

    @classmethod
    def fold(cls, lemma: str, /) -> str:
        """
        Folding a lemma for its lookup

        Arguments:
            lemma (str): Lemma

        Returns:
            str: Lemma in lower case (fold_form); a library may fold more
        """
        return fold_form(lemma)

    @classmethod
    def word_key(cls, lemma: str, pos: str, /) -> str:
        """
        Getting the key a word form written as a lemma reaches without a part of speech

        Description:
            The lemma by default. A library whose dictionary keeps the form of a proper noun
            (Adams) gives the key a word of a text without annotation reaches (adam)

        Arguments:
            lemma (str): Folded lemma
            pos (str): Part of speech of the row

        Returns:
            str: Key of word_ipm
        """
        return lemma

    def download(self, *, force: bool = False) -> None:
        """
        Downloading the dictionary and extracting the file

        Arguments:
            force (bool): Download the dictionary even if it is already downloaded

        Raises:
            DownloadError: If the archive cannot be downloaded or fails the checksum
            DataFileError: If the archive cannot be extracted
            DatasetNotFoundError: If the archive lacks the file of the dictionary
        """
        super().download(force=force)
        self._path = None
        for load in (_load_entries, _load_min_ipm, _load_word_ipm):
            load.cache_clear()

    def __iter__(self) -> Iterator[dict[str, Any]]:
        """
        Iterating over the dictionary

        Returns:
            iterator[dict[str, object]]: Records, one for every lemma and part of speech, in
                the order of the file

        Raises:
            DatasetNotFoundError: If the dictionary is not downloaded
        """
        self.check_data()
        for lemma, pos, ipm, range_, dispersion, docs in _rows(self.dirpath / self.filename):
            yield {
                "lemma": lemma,
                "pos": pos,
                "ipm": float(ipm),
                "range": int(range_),
                "dispersion": int(dispersion),
                "docs": int(docs),
            }

    def get_records(
        self,
        *,
        pos: str | None = None,
        min_ipm: float | None = None,
        limit: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        """
        Getting the records of the dictionary

        Arguments:
            pos (str): Part of speech from pos_tags
            min_ipm (float): Minimum frequency
            limit (int): Number of records

        Returns:
            iterator[dict[str, object]]: Records of the dictionary

        Raises:
            ParameterError: If the part of speech is unknown, the minimum frequency is not a
                number, or the number of records is not an integer or is negative
            DatasetNotFoundError: If the dictionary is not downloaded
        """
        messages = self.messages
        if pos is not None and pos not in self.pos_tags:
            raise ParameterError(
                messages["unknown_pos"].format(pos=pos, available=", ".join(self.pos_tags))
            )
        if min_ipm is not None:
            check_number(min_ipm, "min_ipm", message=messages["number_param"])
        check_limit(limit, messages=messages)
        records = (
            record
            for record in self
            if (pos is None or record["pos"] == pos)
            and (min_ipm is None or record["ipm"] >= min_ipm)
        )
        yield from islice(records, limit)

    def get_texts(
        self,
        *,
        pos: str | None = None,
        min_ipm: float | None = None,
        limit: int | None = None,
    ) -> Iterator[str]:
        """
        Getting the lemmas of the dictionary

        Arguments:
            pos (str): Part of speech from pos_tags
            min_ipm (float): Minimum frequency
            limit (int): Number of lemmas

        Returns:
            iterator[str]: Lemmas

        Raises:
            ParameterError: If a filter is wrong (get_records)
            DatasetNotFoundError: If the dictionary is not downloaded
        """
        for record in self.get_records(pos=pos, min_ipm=min_ipm, limit=limit):
            yield record["lemma"]

    @property
    def entries(self) -> Mapping[str, Entry]:
        """
        Entries of the dictionary by lemma, the parts of speech of a lemma merged
        """
        return _load_entries(type(self), self._file())

    @property
    def min_ipm(self) -> float:
        """
        Minimum frequency of an entry of the dictionary
        """
        return _load_min_ipm(type(self), self._file())

    @property
    def word_ipm(self) -> Mapping[str, float]:
        """
        Frequencies of the dictionary by the key a word form reaches without a part of speech
        """
        return _load_word_ipm(type(self), self._file())

    def _file(self) -> str:
        """Path to the file of the dictionary, checked on the first reading"""
        if self._path is None:
            self.check_data()
            self._path = str(self.dirpath / self.filename)
        return self._path

    def lookup(self, lemma: str) -> Entry | None:
        """
        Getting the entry of a lemma

        Arguments:
            lemma (str): Lemma in any case, not a word form

        Returns:
            Entry|None: Entry of the dictionary, None if the lemma is not in it

        Raises:
            SourceTypeError: If the lemma is not a string
            DatasetNotFoundError: If the dictionary is not downloaded
        """
        check_word(lemma, "lemma", message=self.messages["word_type"])
        return self.entries.get(self.fold(lemma))

    def ipm(self, lemma: str) -> float:
        """
        Getting the frequency of a lemma

        Arguments:
            lemma (str): Lemma in any case, not a word form

        Returns:
            float: Occurrences per million words, 0 if the lemma is not in the dictionary

        Raises:
            SourceTypeError: If the lemma is not a string
            DatasetNotFoundError: If the dictionary is not downloaded
        """
        entry = self.lookup(lemma)
        return entry.ipm if entry else 0.0

    def __len__(self) -> int:
        """
        Number of the lemmas of the dictionary, fewer than the rows of the iteration
        """
        return len(self.entries)

    def __contains__(self, lemma: object) -> bool:
        return isinstance(lemma, str) and self.fold(lemma) in self.entries


def _rows(filepath: str | Path) -> Iterator[list[str]]:
    """Rows of the file of a dictionary after its heading"""
    with Path(filepath).open(encoding="utf-8", newline="") as file:
        reader = csv.reader(file, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(reader)
        yield from reader


@load_once
def _load_entries(cls: type[FreqDict], filepath: str) -> Mapping[str, Entry]:
    """Entries of the file of a dictionary by lemma"""
    entries: dict[str, Entry] = {}
    for lemma, pos, ipm, range_, dispersion, docs in _rows(filepath):
        key = cls.fold(lemma)
        entry = Entry(key, (pos,), float(ipm), int(range_), int(dispersion), int(docs))
        known = entries.get(key)
        if known is not None:
            entry = Entry(
                key,
                known.pos + entry.pos,
                round(known.ipm + entry.ipm, 2),
                max(known.range, entry.range),
                max(known.dispersion, entry.dispersion),
                max(known.docs, entry.docs),
            )
        entries[key] = entry
    return MappingProxyType(entries)


@load_once
def _load_min_ipm(cls: type[FreqDict], filepath: str) -> float:
    """Minimum frequency of an entry of the file of a dictionary"""
    return min(entry.ipm for entry in _load_entries(cls, filepath).values())


@load_once
def _load_word_ipm(cls: type[FreqDict], filepath: str) -> Mapping[str, float]:
    """Frequencies of the file of a dictionary by the keys of word_key, summed over the rows"""
    ipm: dict[str, float] = {}
    for lemma, pos, value, *_ in _rows(filepath):
        key = cls.word_key(cls.fold(lemma), pos)
        ipm[key] = round(ipm[key] + float(value), 2) if key in ipm else float(value)
    return MappingProxyType(ipm)
