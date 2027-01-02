import contextlib
import errno
import hashlib
import http.client
import logging
import os
import re
import shutil
import ssl
import tarfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from abc import ABCMeta, abstractmethod
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, ClassVar

from ..constants import MESSAGES
from ..exceptions import (
    DataFileError,
    DatasetNotFoundError,
    DownloadError,
    ParameterError,
    SourceTypeError,
)
from ..utils import _messages, check_callable, check_integer, check_messages

logger = logging.getLogger(__name__)

Filter = Callable[[dict[str, Any]], bool]
Filters = list[Filter]

# Seconds a download waits for the server to answer
DOWNLOAD_TIMEOUT = 60

# Seconds before every new attempt of a download that failed for a temporary reason
DOWNLOAD_PAUSES = (1, 4)

# The statuses and the errors of the network that may be gone at the next attempt
_TEMPORARY_STATUSES = frozenset({429, 500, 502, 503, 504})
_TEMPORARY_ERRORS = (ConnectionError, TimeoutError, http.client.IncompleteRead, ssl.SSLEOFError)

# User-Agent header of the downloads
USER_AGENT = "anyTS"

# Whether tarfile has the data filter (Python 3.11.4+)
_TAR_DATA_FILTER = hasattr(tarfile, "data_filter")

# The starts of a path that expanduser turns into the home directory
_HOME = tuple(f"~{sep}" for sep in (os.sep, os.altsep) if sep)


class Dataset(metaclass=ABCMeta):
    """
    Abstract dataset

    Description:
        The class attributes repr_name and name_key are the name of the class
        in repr and the key of the name of the dataset in info

    Arguments:
        name (str): Name of the dataset
        meta (dict): Reference information about the dataset

    Methods:
        check_data: Checking that the directories and files of the dataset are in place
        get_texts: Getting the texts (without the headers) of the dataset
        get_records: Getting the records (with the headers) of the dataset
        download: Downloading the dataset from the network
    """

    __test__ = False
    repr_name: ClassVar[str] = "Dataset"
    name_key: ClassVar[str] = "name"

    @abstractmethod
    def __init__(self, name: str, *, meta: dict[str, str] | None = None) -> None:
        self.name = name
        self.meta = meta or {}

    def __repr__(self) -> str:
        return f"{self.repr_name}('{self.name}')"

    @property
    def info(self) -> dict[str, str]:
        """
        Name of the dataset and its reference information
        """
        return {self.name_key: self.name, **self.meta}

    @abstractmethod
    def __iter__(self) -> Iterator[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def check_data(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def get_texts(self, *args: Any, **kwargs: Any) -> Iterator[str]:
        raise NotImplementedError

    @abstractmethod
    def get_records(self, *args: Any, **kwargs: Any) -> Iterator[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def download(self, *, force: bool = False) -> None:
        raise NotImplementedError


class ArchiveDataset(Dataset):
    """
    Base of a dataset that a library keeps in one archive

    Description:
        The archive is downloaded into the data directory, verified and extracted into the
        directory of its name without the extensions. A subclass describes the archive with
        the class attributes and reads the files: __iter__, get_texts and get_records

    Arguments:
        data_dir (str|Path): Directory of the data; default_dir by default

    Attributes:
        data_dir (Path): Directory of the data
        dirpath (Path): Directory of the extracted files
        filepath (str|None): Path to the file of the dataset, None before the download

    Methods:
        is_complete: Whether the files of the dataset are in place
        check_data: Checking that the files of the dataset are in place
        download: Downloading the archive and extracting the files

    Class attributes:
        name (str): Name of the dataset
        meta (dict[str, str]): Reference information about the dataset
        url (str): Address of the archive
        archive (str): Name of the archive; that of a dataset with versions is
            <name>_v<N> with an extension
        checksum (str): SHA-256 checksum of the archive
        filename (str): Name of the file of the dataset in its directory; empty for a
            dataset of many files
        default_dir (Path): Directory of the data by default
        command (str): Command that downloads the dataset into the default directory, for
            the message of the error
        user_agent (str): User-Agent header of the request
        messages (dict[str, str]): Messages of the errors by key (MESSAGES)

    Raises:
        SourceTypeError: If the directory of the data is neither a string nor a Path
        ParameterError: When a class is defined, if its messages are incomplete
    """

    name: str = ""
    meta: dict[str, str] = {}  # noqa: RUF012
    url: ClassVar[str] = ""
    archive: ClassVar[str] = ""
    checksum: ClassVar[str] = ""
    filename: ClassVar[str] = ""
    default_dir: ClassVar[Path | None] = None
    command: ClassVar[str] = ""
    user_agent: ClassVar[str] = USER_AGENT
    messages: ClassVar[Mapping[str, str]] = MESSAGES

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        check_messages(cls.messages)

    def __init__(self, *, data_dir: str | Path | None = None) -> None:
        super().__init__(self.name, meta=self.meta)
        path: Any = self.default_dir if data_dir is None else data_dir
        self.data_dir = to_path(path, messages=self.messages).resolve()

    @property
    def dirpath(self) -> Path:
        """
        Directory the files are read from: that of the extracted archive; a library may override
        it for the files an earlier version of the library left elsewhere
        """
        return self.data_dir / _stem(self.archive)

    @property
    def filepath(self) -> str | None:
        """
        Path to the file of the dataset, or to the directory of a dataset of many files; None
        before the download
        """
        return str(self.dirpath / self.filename) if self.is_complete() else None

    def is_complete(self) -> bool:
        """
        Checking whether the files of the dataset are in place

        Returns:
            bool: Whether the file filename is in the directory; a dataset of many files
                overrides it
        """
        return (self.dirpath / self.filename).exists()

    def check_data(self) -> bool:
        """
        Checking that the files of the dataset are in place

        Description:
            The error names the versions of the dataset in the directory that the library
            does not read, and how to download its own

        Returns:
            bool: Result of the check

        Raises:
            DatasetNotFoundError: If the dataset is not found
        """
        if self.is_complete():
            return True
        messages, cls = self.messages, type(self)
        lines = [messages["no_dataset"].format(name=self.name, path=self.data_dir)]
        version = self.dirpath.name.removeprefix(f"{self.name}_v")
        if self.filename and version.isdecimal():
            others = other_versions(self.data_dir, self.name, int(version), self.filename)
            if others:
                lines.append(
                    messages["dataset_versions"].format(
                        found=", ".join(others), expected=self.dirpath.name
                    )
                )
        default = (
            self.default_dir is not None and self.data_dir == to_path(self.default_dir).resolve()
        )
        key = "dataset_command" if default and self.command else "dataset_download"
        lines.append(
            messages[key].format(
                command=self.command,
                module=cls.__module__,
                cls=cls.__name__,
                arguments="" if default else f"data_dir={str(self.data_dir)!r}",
            )
        )
        raise DatasetNotFoundError("\n".join(lines))

    def download(self, *, force: bool = False) -> None:
        """
        Downloading the archive of the dataset and extracting the files

        Description:
            The archive is verified against its SHA-256 checksum and downloaded again once
            if it fails, and removed once the files are in place (fetch_archive); missing
            files are downloaded again

        Arguments:
            force (bool): Download the dataset even if it is already downloaded

        Raises:
            DownloadError: If the archive cannot be downloaded or fails the checksum
            DataFileError: If the archive cannot be extracted
            DatasetNotFoundError: If the archive lacks the files of the dataset
        """
        fetch_archive(
            self.url,
            self.data_dir / self.archive,
            self.checksum,
            not self.is_complete(),
            force=force,
            user_agent=self.user_agent,
            messages=self.messages,
        )
        self.check_data()


def fetch_archive(
    url: str,
    filepath: str | Path,
    checksum: str,
    missing: bool,
    *,
    force: bool = False,
    user_agent: str = USER_AGENT,
    messages: Mapping[str, str] | None = None,
) -> None:
    """
    Downloading the archive of a dataset, verifying it and extracting the files

    Description:
        Nothing is downloaded while the extracted files are in place and force
        is off. An archive that fails the SHA-256 checksum is removed and
        downloaded again once. The extracted files replace the directory of the
        dataset only once complete, and the earlier directory is removed only
        once they are in place; concurrent calls do not share their partial
        files. The archive is removed once the files are in place

    Arguments:
        url (str): Address of the archive
        filepath (str|Path): Path to the archive; the files are extracted into its directory
        checksum (str): SHA-256 checksum of the archive, in either case
        missing (bool): Whether the extracted files are missing
        force (bool): Download and extract the archive even if the files are in place
        user_agent (str): User-Agent header of the request
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Raises:
        ParameterError: If the name of the archive has no extension
        DownloadError: If the archive cannot be downloaded or fails the checksum twice
        DataFileError: If the verified archive cannot be extracted or its files
            cannot replace the directory of the dataset
    """
    # Only the messages given go on, to the helpers the tests of a library replace too
    given = {} if messages is None else {"messages": messages}
    messages = _messages(messages)
    filepath = to_path(filepath, messages=messages)
    checksum = checksum.lower()
    stem = _stem(filepath.name)
    if stem == filepath.name:
        raise ParameterError(messages["archive_extension"].format(name=filepath.name))
    if not missing and not force:
        _remove_archive(filepath)
        return
    download_file(
        url=url,
        dirpath=filepath.parent,
        filename=filepath.name,
        force=force,
        user_agent=user_agent,
        **given,
    )
    if sha256(filepath) != checksum:
        filepath.unlink(missing_ok=True)
        download_file(
            url=url,
            dirpath=filepath.parent,
            filename=filepath.name,
            force=True,
            user_agent=user_agent,
            **given,
        )
        if sha256(filepath) != checksum:
            filepath.unlink(missing_ok=True)
            raise DownloadError(messages["checksum"].format(path=filepath))
    target = filepath.parent / stem
    partial = _partial(target)
    try:
        partial.mkdir()
        extracted = Path(extract_archive(filepath, extract_dir=partial, **given))
        _replace(extracted, target)
    except OSError as e:
        raise DataFileError(messages["replace_directory"].format(path=target, error=e)) from e
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    _remove_archive(filepath)


def _remove_archive(filepath: Path) -> None:
    """Removing the archive of extracted files; another process may still hold it open"""
    with contextlib.suppress(OSError):
        filepath.unlink(missing_ok=True)


def _partial(path: Path) -> Path:
    """Path next to the given one, unique to the call, for its partial file or directory"""
    return path.with_name(f".{path.name}.{uuid.uuid4().hex[:12]}.part")


def _replace(source: Path, target: Path) -> None:
    """
    Putting a file or a directory in place of another one

    Description:
        The earlier target is moved aside and removed only once the source is
        in place; it is put back when the source cannot take its place. A target
        that a concurrent call moves away or puts in place meanwhile is taken as
        it is
    """
    aside = _partial(target)
    backup: Path | None = aside
    try:
        target.rename(aside)
    except FileNotFoundError:
        backup = None
    try:
        source.rename(target)
    except OSError as error:
        if _taken(error, target):
            return
        if backup is not None:
            try:
                backup.rename(target)
            except OSError as restore_error:
                if _taken(restore_error, target):
                    return
                raise
            backup = None
        raise
    finally:
        if backup is not None:
            if backup.is_dir() and not backup.is_symlink():
                shutil.rmtree(backup, ignore_errors=True)
            else:
                backup.unlink(missing_ok=True)


def _taken(error: OSError, target: Path) -> bool:
    """Whether a rename failed because a concurrent call has put its target in place"""
    return error.errno in (errno.EEXIST, errno.ENOTEMPTY) or target.exists()


def _stem(name: str) -> str:
    """Name of a file without all its extensions: corpus_v1.tar.xz - corpus_v1"""
    while (stem := Path(name).stem) != name:
        name = stem
    return name


def check_limit(limit: int | None, *, messages: Mapping[str, str] | None = None) -> None:
    """
    Checking the number of records

    Arguments:
        limit (int): Number of records; None - no limit
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Raises:
        ParameterError: If the number of records is not an integer or is negative
    """
    messages = _messages(messages)
    if limit is not None:
        check_integer(limit, "limit", message=messages["integer_param"])
    if limit is not None and limit < 0:
        raise ParameterError(messages["negative_param"].format(param="limit"))


def fold_diacritics(value: str) -> str:
    """
    Folding the case and the diacritics of a string

    Description:
        The string is lower-cased with str.casefold and decomposed (NFD), and
        the combining marks are dropped, so "Galdós" and "galdos" are the same;
        a letter that is a base letter with a mark in Unicode is folded too
        ("й" gives "и")

    Arguments:
        value (str): String

    Returns:
        str: Folded string

    Example:
        >>> from anyts.datasets import fold_diacritics
        >>> fold_diacritics("Pérez Galdós")
        'perez galdos'
    """
    decomposed = unicodedata.normalize("NFD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


# The hyphen U+2010 and the non-breaking hyphen U+2011 of a typeset name are the hyphen-minus
_HYPHENS = str.maketrans({"\u2010": "-", "\u2011": "-"})


def substring_filter(
    field: str,
    value: str,
    *,
    fold: Callable[[str], str] = fold_diacritics,
    messages: Mapping[str, str] | None = None,
) -> Filter:
    """
    Filter of the records by a substring of a field

    Description:
        The substring and the field are compared after the folding, by default
        regardless of case and diacritics; with any folding, every punctuation mark
        is a space and the runs of spaces one, so "De tal palo tal astilla" finds
        "De tal palo, tal astilla"; the substring is plain text, not a regular
        expression, and a field that is not a string does not match

    Arguments:
        field (str): Name of the field of a record
        value (str): Substring to look for
        fold (callable): Folding of a string before the comparison
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Returns:
        Filter: Predicate on a record

    Raises:
        ParameterError: If the value is not a string
        SourceTypeError: If fold is not callable

    Example:
        >>> from anyts.datasets import substring_filter
        >>> substring_filter("author", "galdos")({"author": "Benito Pérez Galdós"})
        True
    """
    needle = _words(_folded_value(field, value, fold, messages))
    return lambda record: isinstance(text := record[field], str) and needle in _words(fold(text))


def _words(text: str) -> str:
    """Text with every punctuation mark a space and the runs of spaces one"""
    return " ".join(
        "".join(" " if unicodedata.category(char)[0] == "P" else char for char in text).split()
    )


def _folded_value(
    field: str, value: str, fold: Callable[[str], str], messages: Mapping[str, str] | None
) -> str:
    """Value of a filter folded for the comparison, with the checks of the value and the folding"""
    messages = _messages(messages)
    if not isinstance(value, str):
        raise ParameterError(
            messages["filter_value"].format(field=field, type=type(value).__name__)
        )
    check_callable(fold, "fold", message=messages["callable_param"])
    return fold(value.translate(_HYPHENS))


# Words of a name: the runs of letters between spaces, dots, commas and hyphens
_NAME_WORD = re.compile(r"[^\W\d_]+")
# A word of a name and the dot of its abbreviation ("Вяч.")
_NAME_PART = re.compile(r"([^\W\d_]+)(\.?)")


def name_filter(
    field: str,
    value: str,
    *,
    fold: Callable[[str], str] = fold_diacritics,
    skip_middle: bool = True,
    messages: Mapping[str, str] | None = None,
) -> Filter:
    """
    Filter of the records by the name of a person in a field

    Description:
        A record is kept when its field holds the value as whole words, folded by
        fold, or when every word of the value is a word of the
        field of its own in any order, an initial or an abbreviation with a dot
        ("Вяч.") matching a capitalized word that starts with it, and a word of the
        value that is not an initial is a word of the field: "Лев Толстой",
        "Л. Толстой" and "Толстой Лев" are one name; an initial of the field is a
        capital letter, not a conjunction ("y", "и"), and stands for a word of the
        value only when no capitalized word of the field longer than a letter is
        left unmatched ("Pedro Bermúdez" does not find "Pedro B. Palacios"). With
        skip_middle, an initial after a matched initial and a full word between two
        matched words may be absent from the field, as a patronymic or a second
        name, when every capitalized word of the field is matched: "Л. Н. Толстой"
        and "Лев Николаевич Толстой" find "Лев Толстой", "А. К. Толстой" does not
        find "Алексей Николаевич Толстой"

    Arguments:
        field (str): Name of the field of a record
        value (str): Name or a part of it
        fold (callable): Folding of a string before the comparison
        skip_middle (bool): Let a patronymic or a second name of the value be absent
            from the field
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Returns:
        Filter: Predicate on a record

    Raises:
        ParameterError: If the value is not a string
        SourceTypeError: If fold is not callable

    Example:
        >>> from anyts.datasets import name_filter
        >>> name_filter("author", "B. Pérez Galdós")({"author": "Benito Pérez Galdós"})
        True
    """
    # "José Martí" is no part of "José Martínez"; an edge without a letter needs no word border
    needle = re.escape(_folded_value(field, value, fold, messages))
    whole = re.compile(rf"(?:(?<!\w)|(?!\w)){needle}(?:(?!\w)|(?<!\w))")
    parts = [(word, bool(dot)) for word, dot in _NAME_PART.findall(fold(value))]
    short = [len(word) == 1 or dotted for word, dotted in parts]
    # Full words first and in order: "Р." is no surname, "Михайлович" takes no initial of "Михаил"
    order = sorted(range(len(parts)), key=lambda i: (short[i], i))

    def keep(record: dict[str, Any]) -> bool:
        if not isinstance(text := record[field], str):
            return False
        if whole.search(fold(text.translate(_HYPHENS))):
            return True
        found = _NAME_WORD.findall(fold(text))
        # An initial stands for a word: a surname alone does not find every initial on its letter
        if not any(len(part) > 1 and not dotted and part in found for part, dotted in parts):
            return False
        # A short form stands for a name, not for a particle ("de", "y", "и")
        capitalized = {fold(word) for word in _NAME_WORD.findall(text) if word[0].isupper()}
        matched = [False] * len(parts)
        on_initial = False
        for i in order:
            part, dotted = parts[i]
            word = next(
                (
                    word
                    for word in found
                    if (word == part and not dotted)
                    or (short[i] and word in capitalized and word.startswith(part))
                ),
                None,
            )
            if word is None:
                word = next(
                    (
                        word
                        for word in found
                        if len(word) == 1 and word in capitalized and part.startswith(word)
                    ),
                    None,
                )
                on_initial = on_initial or word is not None
            if word is not None:
                found.remove(word)
                matched[i] = True
        # With a full word of the field left, its initial is a middle name of another person
        if on_initial and any(len(word) > 1 and word in capitalized for word in found):
            return False
        if all(matched):
            return True
        # A word of the value may be absent only where the field has no capitalized word left
        if not skip_middle or any(word in capitalized for word in found):
            return False
        return all(_name_part_kept(short, matched, i) for i in range(len(parts)))

    return keep


def _name_part_kept(short: list[bool], matched: list[bool], i: int) -> bool:
    """Whether a word of a name matched a word of the field or may be absent from it: an initial
    after a matched one (the patronymic of "Л. Н. Толстой"), a full word between two matched ones
    (the patronymic of "Лев Николаевич Толстой", the second name of "Federico García Lorca")"""
    if matched[i]:
        return True
    if short[i]:
        return any(matched[j] and short[j] for j in range(i))
    return any(matched[:i]) and any(matched[i + 1 :])


def length_filters(
    min_len: int | None, max_len: int | None, *, messages: Mapping[str, str] | None = None
) -> Filters:
    """
    Filters of the records by the length of the text

    Arguments:
        min_len (int): Minimum length of the text in characters; None - no bound
        max_len (int): Maximum length of the text in characters; None - no bound
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Returns:
        Filters: List of predicates on a record

    Raises:
        ParameterError: If the minimum or the maximum length is not an integer or
            is below one, or the minimum length is greater than the maximum one
    """
    messages = _messages(messages)
    filters: Filters = []
    for value, param in ((min_len, "min_len"), (max_len, "max_len")):
        if value is not None:
            check_integer(value, param, message=messages["integer_param"])
            if value < 1:
                raise ParameterError(messages["positive_param"].format(param=param))
    if min_len is not None:
        filters.append(lambda record: len(record["text"]) >= min_len)
    if max_len is not None:
        filters.append(lambda record: len(record["text"]) <= max_len)
    if min_len is not None and max_len is not None and min_len > max_len:
        raise ParameterError(messages["text_len_order"])
    return filters


def year_filters(
    year_from: int | None, year_to: int | None, *, messages: Mapping[str, str] | None = None
) -> Filters:
    """
    Filters of the records by the years of a work

    Description:
        The first year of a record is its field year_from and the last one year_to; a record
        without them passes no bound

    Arguments:
        year_from (int): Earliest year; None - no bound
        year_to (int): Latest year; None - no bound
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Returns:
        Filters: List of predicates on a record

    Raises:
        ParameterError: If a year is not an integer, or the earliest year is greater than
            the latest one
    """
    messages = _messages(messages)
    filters: Filters = []
    for value, param in ((year_from, "year_from"), (year_to, "year_to")):
        if value is not None:
            check_integer(value, param, message=messages["integer_param"])
    if year_from is not None:
        filters.append(
            lambda record: (year := record["year_from"]) is not None and year >= year_from
        )
    if year_to is not None:
        filters.append(lambda record: (year := record["year_to"]) is not None and year <= year_to)
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ParameterError(messages["year_order"])
    return filters


def to_path(path: str | Path, *, messages: Mapping[str, str] | None = None) -> Path:
    """
    Converting the string form of a path into a Path

    Description:
        A leading ~, alone or before a separator, is expanded into the home
        directory

    Arguments:
        path (str|Path): Path as a string or a Path
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Returns:
        Path: Path object

    Raises:
        SourceTypeError: If the value is neither a string nor a Path
    """
    if isinstance(path, str | Path):
        text = str(path)
        return Path(path).expanduser() if text == "~" or text.startswith(_HOME) else Path(path)
    raise SourceTypeError(_messages(messages)["path_type"].format(type=type(path).__name__))


def download_file(
    url: str,
    dirpath: str | Path,
    *,
    filename: str | None = None,
    force: bool = False,
    user_agent: str = USER_AGENT,
    messages: Mapping[str, str] | None = None,
) -> str:
    """
    Downloading a file from the network

    Description:
        A broken or cut download, shorter than the Content-Length of the
        answer, leaves no partial file, and concurrent downloads do not share
        their partial files. Every attempt waits for the server for
        DOWNLOAD_TIMEOUT seconds at most. A download that fails for a temporary
        reason (the statuses 429, 500, 502, 503 and 504, a broken or refused
        connection, a timeout, a cut file) is tried again after every pause of
        DOWNLOAD_PAUSES

    Arguments:
        url (str): Address of the file
        dirpath (str|Path): Directory for the downloaded file
        filename (str): Name of the downloaded file; the last part of the address by default
        force (bool): Download the file even if it is already there
        user_agent (str): User-Agent header of the request
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Returns:
        str: Path to the downloaded file; an empty string if it was already there

    Raises:
        DownloadError: If the directory cannot be created, the address names no
            file and no name is given, the name is not a plain name of a file, or
            the file cannot be downloaded: at once for a lasting reason, after the
            last attempt for a temporary one
    """
    messages = _messages(messages)
    dirpath = to_path(dirpath, messages=messages)
    try:
        dirpath.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise DownloadError(messages["create_directory"].format(path=dirpath, error=e)) from e
    if not filename:
        filename = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name
    if not filename:
        raise DownloadError(messages["no_file_name"].format(url=url))
    if "\x00" in filename or _is_outside(filename) or PureWindowsPath(filename).name != filename:
        raise DownloadError(messages["file_name"].format(name=filename))
    filepath = dirpath.resolve() / filename
    if filepath.is_file() and not force:
        logger.info("The file %s is already downloaded", filepath)
        return ""
    logger.info("Downloading the file %s", url)
    pauses = iter(DOWNLOAD_PAUSES)
    while True:
        try:
            _download(url, filepath, user_agent, messages)
            break
        except DownloadError as e:
            pause = next(pauses, None)
            if pause is None or not _is_temporary(e.__cause__):
                raise
            logger.warning("%s; the next attempt is in %s s", e, pause)
        time.sleep(pause)
    logger.info("The file is downloaded: %s", filepath)
    return str(filepath)


def _download(url: str, filepath: Path, user_agent: str, messages: Mapping[str, str]) -> None:
    """One attempt of download_file"""
    partial = _partial(filepath)
    try:
        request = urllib.request.Request(url, headers={"User-Agent": user_agent})
        with (
            urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response,
            partial.open("xb") as out_file,
        ):
            shutil.copyfileobj(response, out_file)
            length = response.headers.get("Content-Length", "")
            if length.isdigit() and out_file.tell() != int(length):
                raise DownloadError(
                    messages["download_length"].format(
                        url=url, received=out_file.tell(), length=length
                    )
                )
        partial.replace(filepath)
    except DownloadError:
        raise
    except Exception as e:
        raise DownloadError(messages["download_file"].format(url=url, error=e)) from e
    finally:
        partial.unlink(missing_ok=True)


def _is_temporary(error: BaseException | None) -> bool:
    """Whether the next attempt of a download may do without this error; None - a cut file"""
    if error is None:
        return True
    if isinstance(error, urllib.error.HTTPError):
        return error.code in _TEMPORARY_STATUSES
    # An error of the connection comes as the reason of a URLError, one of the reading as itself
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    return isinstance(reason, _TEMPORARY_ERRORS)


def _is_outside(member: str) -> bool:
    """
    Whether the path of an archive member leads outside the directory of extraction

    Description:
        Read as a Windows path, so that both separators, drives and network
        shares are seen: any anchor (a leading separator, a drive, a share) or
        a part ..
    """
    path = PureWindowsPath(member)
    return bool(path.anchor) or ".." in path.parts


def extract_archive(
    archive_file: str | Path,
    *,
    extract_dir: str | Path | None = None,
    messages: Mapping[str, str] | None = None,
) -> str:
    """
    Extracting the files of a ZIP or TAR archive

    Description:
        Paths leading outside the directory (absolute, with a drive or with
        ..) and links are refused. The archive is extracted aside and put in
        place only once complete: a single root directory takes the name of
        the archive without its extensions, replacing an earlier extraction;
        the files of an archive without one root go into the directory,
        replacing those of the same names and keeping the others, once none of
        them would replace a directory or the other way round

    Arguments:
        archive_file (str|Path): Path to the archive
        extract_dir (str|Path): Directory for the extracted files; the directory of the archive by default
        messages (dict[str, str]): Messages of the errors by key, in place of those of
            the library

    Returns:
        str: Path to the directory with the extracted files

    Raises:
        DataFileError: If the file is missing or is not a ZIP or TAR archive, the archive is
            corrupted, empty, has paths outside the directory or links, its files
            would replace it or put a file in the place of a directory or the
            other way round, or the directory cannot be created or its files
            replaced
    """
    messages = _messages(messages)
    archive_path = to_path(archive_file, messages=messages).resolve()
    if not archive_path.is_file():
        raise DataFileError(messages["no_archive"].format(path=archive_path))
    extract_path = to_path(extract_dir, messages=messages) if extract_dir else archive_path.parent
    try:
        extract_path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise DataFileError(messages["create_directory"].format(path=extract_path, error=e)) from e
    # A TAR that ends with a ZIP member passes is_zipfile too
    is_tar = tarfile.is_tarfile(archive_path)
    if not is_tar and not zipfile.is_zipfile(archive_path):
        raise DataFileError(messages["not_archive"].format(path=archive_path))
    stem = _stem(archive_path.name)
    partial = _partial(extract_path / stem)
    try:
        partial.mkdir()
        members = _extract(archive_path, is_tar, partial, messages)
        roots = {parts[0] for member in members if (parts := PurePosixPath(member).parts)}
        if len(roots) == 1 and (partial / (root := roots.pop())).is_dir():
            destination = extract_path / stem
            _check_not_the_archive(destination, archive_path, messages)
            _replace(partial / root, destination)
            return str(destination)
        entries = [
            (entry, extract_path / entry.relative_to(partial))
            for entry in sorted(partial.rglob("*"))
        ]
        for entry, destination in entries:
            _check_merge(entry, destination, archive_path, messages)
        for entry, destination in entries:
            if entry.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                _replace(entry, destination)
        return str(extract_path)
    except OSError as e:
        raise DataFileError(messages["extract_archive"].format(path=archive_path, error=e)) from e
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def _check_merge(
    entry: Path, destination: Path, archive_path: Path, messages: Mapping[str, str]
) -> None:
    """Refusing a file or a directory of the archive that would replace one of the other kind"""
    if entry.is_file():
        _check_not_the_archive(destination, archive_path, messages)
    if destination.exists() and entry.is_dir() != destination.is_dir():
        key = "archive_directory" if entry.is_dir() else "archive_file"
        raise DataFileError(messages[key].format(path=archive_path, destination=destination))


def _check_not_the_archive(
    destination: Path, archive_path: Path, messages: Mapping[str, str]
) -> None:
    """Refusing a file of the archive that would take the place of the archive itself"""
    if destination.resolve() == archive_path:
        raise DataFileError(messages["archive_itself"].format(path=archive_path))


def _extract(
    archive_path: Path, is_tar: bool, extract_path: Path, messages: Mapping[str, str]
) -> list[str]:
    """
    Extracting the members of an archive; the names of the members

    Description:
        A TAR member is checked as it is extracted, so that the archive is read
        once; a refused member stops the extraction, and the caller removes
        what was written
    """
    refused = messages["archive_paths"].format(path=archive_path)

    def check(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo:
        if _is_outside(member.name) or not (member.isfile() or member.isdir()):
            raise DataFileError(refused)
        return tarfile.data_filter(member, path) if _TAR_DATA_FILTER else member

    logger.info("Extracting the archive %s", archive_path)
    try:
        if is_tar:
            with tarfile.open(archive_path, mode="r") as tar_file:
                if _TAR_DATA_FILTER:
                    tar_file.extractall(extract_path, filter=check)
                else:
                    for member in tar_file:
                        tar_file.extract(check(member, str(extract_path)), extract_path)
                # After the extraction, so that the stream is read once
                members = tar_file.getnames()
        else:
            with zipfile.ZipFile(archive_path, mode="r") as zip_file:
                members = zip_file.namelist()
                if any(_is_outside(member) for member in members):
                    raise DataFileError(refused)
                zip_file.extractall(extract_path)
    except (OSError, zipfile.BadZipFile, tarfile.TarError) as e:
        raise DataFileError(messages["extract_archive"].format(path=archive_path, error=e)) from e
    if not members:
        raise DataFileError(messages["empty_archive"].format(path=archive_path))
    return members


def sha256(path: str | Path) -> str:
    """
    Computing the SHA-256 checksum of a file

    Arguments:
        path (str|Path): Path to the file

    Returns:
        str: Hexadecimal checksum in lower case; an empty string for a missing file
    """
    path = to_path(path)
    if not path.is_file():
        return ""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def other_versions(
    data_dir: str | Path,
    name: str,
    version: int,
    filename: str,
    *,
    messages: Mapping[str, str] | None = None,
) -> list[str]:
    """
    Finding the directories of the other versions of a dataset

    Description:
        The directories <name>_v<N> of the data directory that hold the file
        of the dataset, N a number other than the version; a library names them
        when the dataset of its version is not found

    Arguments:
        data_dir (str|Path): Directory of the data
        name (str): Name of the dataset
        version (int): Version of the dataset that the library reads
        filename (str): Name of the file of the dataset in its directory
        messages (dict[str, str]): Messages of the errors by key; MESSAGES by default

    Returns:
        list[str]: Names of the directories in the order of the versions; an empty
            list for a missing data directory

    Raises:
        SourceTypeError: If the directory is neither a string nor a Path
    """
    found = []
    for path in to_path(data_dir, messages=messages).glob(f"{name}_v*/{filename}"):
        suffix = path.parent.name.removeprefix(f"{name}_v")
        if suffix.isdecimal() and int(suffix) != version:
            found.append((int(suffix), path.parent.name))
    return [dirname for _, dirname in sorted(found)]
