import csv
from collections.abc import Iterator, Mapping
from itertools import islice
from typing import Any, ClassVar

from ..exceptions import ParameterError
from . import (
    ArchiveDataset,
    Filters,
    check_limit,
    length_filters,
    name_filter,
    substring_filter,
    year_filters,
)


class Literature(ArchiveDataset):
    """
    Base of a collection of literary works

    Description:
        The directory of the dataset has the file filename, the list of the works: a UTF-8
        table with a heading, its columns separated by tabs - file, genre, author, title,
        year_from, year_to and country - and the text of every work in its file

    Arguments:
        data_dir (str|Path): Directory of the data; default_dir by default

    Attributes:
        genres (tuple[str, ...]): Genres
        authors (dict[str, str]): Names of the authors by the names of their folders

    Methods:
        get_texts: Getting the texts (without the headers) of the dataset
        get_records: Getting the records (with the headers) of the dataset

    Class attributes:
        genres (tuple[str, ...]): Genres
        authors (dict[str, str]): Names of the authors by the names of their folders
        skip_middle_names (bool): Whether a second name of the author asked for may be
            absent from the name of the record (skip_middle of name_filter)

    Raises:
        SourceTypeError: If the directory of the data is neither a string nor a Path
    """

    filename: ClassVar[str] = "metadata.tsv"
    genres: ClassVar[tuple[str, ...]] = ()
    authors: ClassVar[Mapping[str, str]] = {}
    skip_middle_names: ClassVar[bool] = True

    @property
    def filepath(self) -> str | None:
        """
        Path to the directory of the texts of the dataset; None before the download
        """
        return str(self.dirpath) if self.is_complete() else None

    def is_complete(self) -> bool:
        """
        Checking whether the list of the works and the file of every work are in place

        Returns:
            bool: Result of the check
        """
        return super().is_complete() and all(
            (self.dirpath / work["file"]).is_file() for work in self._works()
        )

    def _works(self) -> list[dict[str, str]]:
        """Rows of the list of the works"""
        with (self.dirpath / self.filename).open(encoding="utf-8", newline="") as file:
            return list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))

    def get_texts(
        self,
        *,
        genre: str | None = None,
        author: str | None = None,
        title: str | None = None,
        country: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        min_len: int | None = None,
        max_len: int | None = None,
        limit: int | None = None,
    ) -> Iterator[str]:
        """
        Getting the texts (without the headers) of the dataset

        Arguments:
            genre (str): Genre from genres
            author (str): Author (the words of the name or the name with initials,
                regardless of case and accents)
            title (str): Title (a substring, regardless of case, accents and punctuation)
            country (str): Country (a substring of the name, regardless of case and accents)
            year_from (int): Earliest year of the first publication
            year_to (int): Latest year of the first publication
            min_len (int): Minimum length of the text (in characters)
            max_len (int): Maximum length of the text (in characters)
            limit (int): Number of texts

        Returns:
            iterator[str]: Texts

        Raises:
            ParameterError: If a filter is wrong (get_records)
            DatasetNotFoundError: If the dataset is not downloaded
        """
        for record in self.get_records(
            genre=genre,
            author=author,
            title=title,
            country=country,
            year_from=year_from,
            year_to=year_to,
            min_len=min_len,
            max_len=max_len,
            limit=limit,
        ):
            yield record["text"]

    def get_records(
        self,
        *,
        genre: str | None = None,
        author: str | None = None,
        title: str | None = None,
        country: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        min_len: int | None = None,
        max_len: int | None = None,
        limit: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        """
        Getting the records (with the headers) of the dataset

        Arguments:
            genre (str): Genre from genres
            author (str): Author (the words of the name or the name with initials,
                regardless of case and accents)
            title (str): Title (a substring, regardless of case, accents and punctuation)
            country (str): Country (a substring of the name, regardless of case and accents)
            year_from (int): Earliest year of the first publication
            year_to (int): Latest year of the first publication
            min_len (int): Minimum length of the text (in characters)
            max_len (int): Maximum length of the text (in characters)
            limit (int): Number of records

        Returns:
            iterator[dict[str, object]]: Records

        Raises:
            ParameterError: If the genre is unknown, the author, the title or the country is
                not a string, a year is not an integer or the earliest one is greater than
                the latest, a length is not an integer, is below one or the minimum is
                greater than the maximum, or the number of records is not an integer or is
                negative
            DatasetNotFoundError: If the dataset is not downloaded
        """
        messages = self.messages
        fields: Filters = []
        if genre is not None:
            if genre not in self.genres:
                raise ParameterError(
                    messages["unknown_genre"].format(genre=genre, available=", ".join(self.genres))
                )
            fields.append(lambda record: record["genre"] == genre)
        if author is not None:
            fields.append(
                name_filter(
                    "author", author, skip_middle=self.skip_middle_names, messages=messages
                )
            )
        if title is not None:
            fields.append(substring_filter("title", title, messages=messages))
        if country is not None:
            fields.append(substring_filter("country", country, messages=messages))
        fields += year_filters(year_from, year_to, messages=messages)
        lengths = length_filters(min_len, max_len, messages=messages)
        check_limit(limit, messages=messages)
        yield from islice(self._records(fields, lengths), limit)

    def __iter__(self) -> Iterator[dict[str, Any]]:
        """
        Iterating over the dataset

        Returns:
            iterator[dict[str, object]]: Records in the order of the list of the works; the
                texts are read one at a time

        Raises:
            DatasetNotFoundError: If the dataset is not downloaded
        """
        yield from self._records([], [])

    def _records(self, fields: Filters, lengths: Filters) -> Iterator[dict[str, Any]]:
        """Records that pass the filters of the fields, before their text is read, and those of
        its length"""
        self.check_data()
        for work in self._works():
            filepath = self.dirpath / work["file"]
            record: dict[str, Any] = {
                "id": work["file"],
                "genre": work["genre"],
                "author": work["author"],
                "title": work["title"],
                "year_from": int(work["year_from"]),
                "year_to": int(work["year_to"]),
                "country": work["country"],
                "text": "",
                "file": filepath,
            }
            if all(keep(record) for keep in fields):
                record["text"] = filepath.read_text(encoding="utf-8").strip()
                if all(keep(record) for keep in lengths):
                    yield record
