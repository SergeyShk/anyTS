import errno
import hashlib
import http.client
import io
import socket
import ssl
import tarfile
import zipfile
from email.message import Message
from pathlib import Path
from typing import ClassVar
from urllib.error import HTTPError, URLError

import pytest

from anyts import datasets
from anyts.constants import MESSAGES
from anyts.datasets import (
    ArchiveDataset,
    Dataset,
    check_limit,
    download_file,
    extract_archive,
    fetch_archive,
    fold_diacritics,
    length_filters,
    name_filter,
    other_versions,
    sha256,
    substring_filter,
    to_path,
    year_filters,
)
from anyts.exceptions import (
    DataFileError,
    DatasetNotFoundError,
    DownloadError,
    ParameterError,
    SourceTypeError,
)


class IncompleteDataset(Dataset):
    def __init__(self, name, meta):
        super().__init__(name, meta=meta)


class MinimalDataset(Dataset):
    def __init__(self, name, meta=None):
        super().__init__(name, meta=meta)

    def __iter__(self):
        return super().__iter__()

    def check_data(self):
        return super().check_data()

    def get_texts(self, *args):
        return super().get_texts()

    def get_records(self, *args):
        return super().get_records()

    def download(self, force=False):
        return super().download()


class NamedDataset(MinimalDataset):
    repr_name = "Corpus"
    name_key = "title"


@pytest.fixture(scope="module")
def dataset():
    return MinimalDataset("test", {"a": "1", "b": "2"})


def test_repr(dataset):
    assert repr(dataset) == "Dataset('test')"
    assert repr(NamedDataset("test")) == "Corpus('test')"


def test_info(dataset):
    assert dataset.info == {"name": "test", "a": "1", "b": "2"}
    assert list(dataset.info) == ["name", "a", "b"]
    assert MinimalDataset("empty").info == {"name": "empty"}
    assert NamedDataset("test", {"a": "1"}).info == {"title": "test", "a": "1"}


def test_abstract():
    with pytest.raises(TypeError):
        IncompleteDataset("", {})


@pytest.mark.parametrize(
    "name", ["__iter__", "check_data", "get_texts", "get_records", "download"]
)
def test_methods(dataset, name):
    with pytest.raises(NotImplementedError):
        getattr(dataset, name)()


def test_check_limit():
    check_limit(None)
    check_limit(0)
    with pytest.raises(ParameterError, match=r"^The limit cannot be negative$"):
        check_limit(-1)
    with pytest.raises(ParameterError, match=r"must be an integer, not float$"):
        check_limit(1.5)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("pérez galdós", "perez galdos"),
        ("GALDÓS", "galdos"),
        ("Straße", "strasse"),
        ("Ñandú", "nandu"),
        ("", ""),
    ],
)
def test_fold_diacritics(value, expected):
    assert fold_diacritics(value) == expected


@pytest.mark.parametrize("value", ["galdos", "GALDÓS", "Pérez", "perez galdos", "Galdó"])
def test_substring_filter(value):
    assert substring_filter("author", value)({"author": "Benito Pérez Galdós"})


def test_substring_filter_miss():
    predicate = substring_filter("country", "españa")
    assert predicate({"country": "España"})
    assert not predicate({"country": "Argentina"})
    # Characters of regular expressions are plain characters
    assert not substring_filter("title", "l+")({"title": "Azul"})
    assert substring_filter("title", "l+")({"title": "Azul+"})


@pytest.mark.parametrize(
    "value, title",
    [
        ("De tal palo tal astilla", "De tal palo, tal astilla"),
        ("¿quién sabe?", "Quién sabe"),
        ("Нивы сжаты рощи голы", "«Нивы сжаты, рощи голы…»"),
        ("социал-демократ", "Вопросы социал\u2010демократии"),
        ("социал демократ", "Вопросы социал-демократии"),
        ("социал\u2011демократ", "Вопросы социал-демократии"),
    ],
)
def test_substring_filter_punctuation(value, title):
    # Punctuation is a space with any folding
    for fold in (fold_diacritics, str.casefold):
        assert substring_filter("title", value, fold=fold)({"title": title})


def test_substring_filter_fold():
    exact = substring_filter("author", "Galdós", fold=str)
    assert exact({"author": "Benito Pérez Galdós"})
    assert not exact({"author": "Benito Perez Galdos"})


def test_substring_filter_not_a_string():
    predicate = substring_filter("author", "galdos")
    assert not predicate({"author": None})
    assert not predicate({"author": 1905})


def test_substring_filter_type():
    with pytest.raises(ParameterError, match=r"^The author must be a string, not int$"):
        substring_filter("author", 5)


# Forms of a name with every word of the value in the field
NAME_FORMS = [
    ("Лев Толстой", "Л. Толстой"),
    ("Л. Толстой", "Лев Толстой"),
    ("Толстой Лев", "Лев Николаевич Толстой"),
    ("л.н. толстой", "Лев Николаевич Толстой"),
    ("B. Pérez Galdós", "Benito Pérez Galdós"),
    ("Соколов Микитов", "И. Соколов-Микитов"),
    ("Лев Толстой", "Толстой Л. Н."),
    ("Santiago Ramón y Cajal", "Ramón y Cajal, Santiago"),
    ("Вяч. Иванов", "Вячеслав Иванов"),
    ("Чаплина", "Г. Скребицкий и В. Чаплина"),
]


@pytest.mark.parametrize(
    "value, author",
    [
        *NAME_FORMS,
        # The patronymic or a second name the field lacks: an initial after a matched one,
        # a full word between two matched ones
        ("Л. Н. Толстой", "Лев Толстой"),
        ("Толстой Л. Н.", "Лев Толстой"),
        ("Михалков С.В.", "Сергей Михалков"),
        ("Лев Николаевич Толстой", "Лев Толстой"),
        ("Федерико Гарсиа Лорка", "Федерико Лорка"),
        ("Михаил Михайлович Пришвин", "М. Пришвин"),
    ],
)
def test_name_filter(value, author):
    assert name_filter("author", value)({"author": author})


@pytest.mark.parametrize(
    "value, author",
    [
        ("Лев Толстой", "Алексей Толстой"),
        ("А. Толстой", "Лев Толстой"),
        ("Лев Толстой", "Толстой"),
        ("Л. Толстой", None),
        # The value is whole words of the field
        ("толст", "Лев Толстой"),
        ("José Martí", "José Martínez Monroy"),
        ("Casal", "Enrique Rivas Casala"),
        ("Casal", "Jorge Casals y Llorente"),
        # An initial of the field with a full word of the field left is another name
        ("Pedro Bermúdez", "Pedro B. «Almafuerte» Palacios"),
        ("Juan de Arguijo", "Juan A. de Torre"),
        # A surname alone is no initial of another one
        ("Скребицкий", "С. Маршак"),
        ("Л. Н.", "Лев Николаевич Толстой"),
        # The initial is a word of its own, and a conjunction is no initial
        ("Р. Рождественский", "Всеволод Рождественский"),
        ("Antonio Osete", "Antonio o Alfonso (El Viejo) Hernández"),
        ("Иван Скребицкий", "Г. Скребицкий и В. Чаплина"),
        # A full word is a word of the field, not its beginning
        ("Толст Лев", "Лев Николаевич Толстой"),
        ("Lope de Vega", "Antonio López de Vega"),
        ("Mariano de Eguía", "E. M. González del Valle"),
        # A short form stands for a capitalized word, not for a particle
        ("D. González", "Carmen González del Castillo"),
        ("L. Guevara", "Pedro de la Escalera Guevara"),
        ("O. Cervantes", "Francisco o Juan Cervantes de Salazar"),
        # A lone or first initial and a word at the edge of a name still match
        ("Г. Иванов", "Вячеслав Иванов"),
        ("Н. Л. Толстой", "Лев Толстой"),
        ("Толстой Лев Николаевич", "Лев Толстой"),
        ("Пришвин Михаил Михайлович", "М. Пришвин"),
        ("Гарсиа Лорка", "Федерико Лорка"),
        # A word of the value is absent only where the field has no other name in its place
        ("А. К. Толстой", "Алексей Николаевич Толстой"),
        ("Алексей Константинович Толстой", "Алексей Николаевич Толстой"),
        ("Federico García Lorca", "Federico Martín Lorca"),
        ("Juan Meléndez Valdés", "Juan de Valdés y Menéndez"),
        ("José Asunción Silva", "J. Goy de Silva"),
    ],
)
def test_name_filter_miss(value, author):
    assert not name_filter("author", value)({"author": author})


@pytest.mark.parametrize(
    "value, author",
    [
        ("Л. Н. Толстой", "Лев Толстой"),
        ("Лев Николаевич Толстой", "Лев Толстой"),
        ("J. M. Villegas", "Juan de Villegas"),
        ("Francisco Rodríguez Zapata", "Francisco Zapata"),
    ],
)
def test_name_filter_skip_middle(value, author):
    # Without skip_middle every word of the value is a word of the field
    assert name_filter("author", value)({"author": author})
    assert not name_filter("author", value, skip_middle=False)({"author": author})


@pytest.mark.parametrize("value, author", NAME_FORMS)
def test_name_filter_whole_name(value, author):
    assert name_filter("author", value, skip_middle=False)({"author": author})


def test_name_filter_checks():
    assert not name_filter("author", "...")({"author": "Tolstoy"})
    # An empty value keeps every name, as with substring_filter
    assert all(name_filter("author", "")({"author": a}) for a in ("Лев Толстой", "Л. Толстой"))
    assert not name_filter("author", "Galdós", fold=str)({"author": "B. Perez Galdos"})
    with pytest.raises(ParameterError, match=r"^The author must be a string, not int$"):
        name_filter("author", 5)


def test_length_filters():
    records = [{"text": "a" * size} for size in (1, 5, 10)]
    filters = length_filters(2, 9)
    assert [len(r["text"]) for r in records if all(f(r) for f in filters)] == [5]
    assert length_filters(None, None) == []


@pytest.mark.parametrize(
    ("min_len", "max_len"), [(0, None), (None, 0), (-1, None), (10, 5), (2.0, None), (None, "9")]
)
def test_length_filters_errors(min_len, max_len):
    with pytest.raises(ParameterError):
        length_filters(min_len, max_len)


def test_year_filters():
    records = [
        {"year_from": 1880, "year_to": 1882},
        {"year_from": 1890, "year_to": 1890},
        {"year_from": None, "year_to": None},
    ]

    def kept(year_from, year_to):
        filters = year_filters(year_from, year_to)
        return [record["year_from"] for record in records if all(f(record) for f in filters)]

    assert kept(None, None) == [1880, 1890, None]
    assert kept(1881, None) == [1890]
    assert kept(None, 1882) == [1880]
    assert kept(None, 1881) == []
    assert kept(1880, 1890) == [1880, 1890]
    assert kept(1890, 1890) == [1890]


@pytest.mark.parametrize(
    ("years", "message"),
    [
        ((1890, 1880), "^The earliest year is greater than the latest one$"),
        (("1880", None), "^The year_from must be an integer, not str$"),
        ((None, 1880.0), "^The year_to must be an integer, not float$"),
    ],
)
def test_year_filters_errors(years, message):
    with pytest.raises(ParameterError, match=message):
        year_filters(*years)


def test_to_path():
    assert to_path("/usr/local/") == Path("/usr/local/")
    assert to_path(Path("/usr/local/")) == Path("/usr/local/")
    assert to_path("~/corpora") == Path.home() / "corpora"
    assert to_path(Path("~")) == Path.home()
    # A name after ~ is not a home directory to look up
    assert to_path("~no_such_user_anyts/x") == Path("~no_such_user_anyts/x")
    assert to_path("~qa") == Path("~qa")


@pytest.mark.parametrize("path", [666, ["a", "b"], {"a": "b"}])
def test_to_path_type_error(path):
    with pytest.raises(SourceTypeError, match=r"^The path must be a string or a Path, not \w+$"):
        to_path(path)


class Answer(io.BytesIO):
    """An answer of the network with its bytes and the length it announces"""

    def __init__(self, data: bytes, length: int | None = None):
        super().__init__(data)
        self.headers = {} if length is None else {"Content-Length": str(length)}


@pytest.fixture
def online(monkeypatch):
    """The network replaced by an answer with fixed bytes; the requests are recorded"""
    requests = []

    def fake_urlopen(request, timeout=None):
        requests.append((request.full_url, request.get_header("User-agent"), timeout))
        return Answer(b"data", 4)

    monkeypatch.setattr(datasets.urllib.request, "urlopen", fake_urlopen)
    return requests


def test_download_file(tmp_path, online):
    url = "https://example.com/files/data%20v1.txt"
    assert download_file(url, tmp_path) == str(tmp_path / "data v1.txt")
    assert (tmp_path / "data v1.txt").read_bytes() == b"data"
    assert download_file(url, tmp_path) == ""
    assert download_file(url, str(tmp_path), filename="copy.txt") == str(tmp_path / "copy.txt")
    assert download_file(url, tmp_path, force=True, user_agent="library") == str(
        tmp_path / "data v1.txt"
    )
    assert sorted(path.name for path in tmp_path.iterdir()) == ["copy.txt", "data v1.txt"]
    assert online == [
        (url, "anyTS", datasets.DOWNLOAD_TIMEOUT),
        (url, "anyTS", datasets.DOWNLOAD_TIMEOUT),
        (url, "library", datasets.DOWNLOAD_TIMEOUT),
    ]


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://example.com/files/data+v1.zip", "data+v1.zip"),
        ("https://example.com/files/a%23b.txt?download=1#top", "a#b.txt"),
    ],
)
def test_download_file_name(tmp_path, online, url, name):
    assert download_file(url, tmp_path) == str(tmp_path / name)


def test_download_file_without_a_name(tmp_path, online):
    with pytest.raises(DownloadError, match="names no file"):
        download_file("https://example.com/", tmp_path)
    for url, name in (
        ("https://example.com/files/C:data.zip", None),
        ("https://example.com/a", "../a"),
        ("https://example.com/a%00b.zip", None),
        ("https://example.com/a", "a\x00b.zip"),
    ):
        with pytest.raises(DownloadError, match="is not a plain name"):
            download_file(url, tmp_path, filename=name)
    with pytest.raises(DownloadError, match="is not a plain name"):
        download_file("https://example.com/a", tmp_path, filename="sub\\a.zip")
    assert online == []


@pytest.fixture
def pauses(monkeypatch):
    """The pauses between the attempts of a download, recorded and not waited for"""
    seconds = []
    monkeypatch.setattr(datasets.time, "sleep", seconds.append)
    return seconds


def answers(monkeypatch, *results):
    """The network replaced by these answers and errors in turn; the list of those left"""
    left = list(results)

    def fake_urlopen(request, timeout=None):
        result = left.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(datasets.urllib.request, "urlopen", fake_urlopen)
    return left


def status(code):
    return HTTPError("https://example.com/data.bin", code, "status", Message(), None)


class Broken(Answer):
    """An answer whose reading fails after its bytes"""

    def __init__(self, error: Exception):
        super().__init__(b"da", 4)
        self.error = error

    def read(self, size=-1):
        if data := super().read(size):
            return data
        raise self.error


@pytest.mark.parametrize(
    "failure",
    [
        *(lambda code=code: status(code) for code in (429, 500, 502, 503, 504)),
        lambda: URLError(ConnectionResetError("reset")),
        lambda: URLError(ConnectionRefusedError("refused")),
        lambda: URLError(TimeoutError("timed out")),
        lambda: URLError(ssl.SSLEOFError("EOF")),
        lambda: http.client.RemoteDisconnected("closed"),
        lambda: TimeoutError("timed out"),
        lambda: Broken(ConnectionResetError("reset")),
        lambda: Broken(http.client.IncompleteRead(b"da", 2)),
        lambda: Answer(b"da", 4),
    ],
)
def test_download_file_again(tmp_path, monkeypatch, pauses, caplog, failure):
    url = "https://example.com/data.bin"
    left = answers(monkeypatch, failure(), failure(), Answer(b"data", 4))
    assert download_file(url, tmp_path) == str(tmp_path / "data.bin")
    assert [path.name for path in tmp_path.iterdir()] == ["data.bin"]
    assert (tmp_path / "data.bin").read_bytes() == b"data"
    assert (left, pauses) == ([], [1, 4])
    assert [record.levelname for record in caplog.records] == ["WARNING", "WARNING"]
    # The third failure is the last one
    left = answers(monkeypatch, *(failure() for _ in range(4)))
    with pytest.raises(DownloadError, match=r"^Cannot download the file https://example.com/"):
        download_file(url, tmp_path, force=True)
    assert (len(left), pauses) == (1, [1, 4, 1, 4])
    assert (tmp_path / "data.bin").read_bytes() == b"data"
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize(
    "failure",
    [
        *(lambda code=code: status(code) for code in (403, 404, 410, 501)),
        lambda: URLError(socket.gaierror(8, "nodename nor servname provided")),
        lambda: URLError(ssl.SSLCertVerificationError("certificate verify failed")),
        lambda: http.client.InvalidURL("URL can't contain control characters"),
        lambda: Broken(OSError(errno.ENOSPC, "No space left on device")),
    ],
)
def test_download_file_at_once(tmp_path, monkeypatch, pauses, failure):
    left = answers(monkeypatch, failure(), Answer(b"data", 4))
    with pytest.raises(DownloadError, match=r"^Cannot download the file https://example.com/"):
        download_file("https://example.com/data.bin", tmp_path)
    assert (len(left), pauses) == (1, [])
    assert list(tmp_path.iterdir()) == []


def test_download_file_cut(tmp_path, monkeypatch, pauses):
    # The server closes the connection before the announced length
    monkeypatch.setattr(
        datasets.urllib.request, "urlopen", lambda *args, **kwargs: Answer(b"da", 4)
    )
    with pytest.raises(DownloadError, match=r"received 2 of 4 bytes$"):
        download_file("https://example.com/data.bin", tmp_path)
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(
        datasets.urllib.request, "urlopen", lambda *args, **kwargs: Answer(b"data")
    )
    assert download_file("https://example.com/data.bin", tmp_path)


def test_download_file_keeps_other_partial_files(tmp_path, online):
    # A partial file of another download of the same file is not touched
    (tmp_path / "data.bin.part").write_bytes(b"other")
    download_file("https://example.com/data.bin", tmp_path)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["data.bin", "data.bin.part"]
    assert (tmp_path / "data.bin.part").read_bytes() == b"other"


def test_download_file_interrupted(tmp_path, monkeypatch):
    class InterruptedResponse(Answer):
        def read(self, size=-1):
            if self.tell():
                raise KeyboardInterrupt
            return super().read(4)

    monkeypatch.setattr(
        datasets.urllib.request,
        "urlopen",
        lambda *args, **kwargs: InterruptedResponse(b"data" * 4),
    )
    with pytest.raises(KeyboardInterrupt):
        download_file("https://example.com/data.zip", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_download_file_partial_cleanup(tmp_path, monkeypatch):
    class BrokenResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            raise OSError("connection reset")

    monkeypatch.setattr(
        datasets.urllib.request, "urlopen", lambda *args, **kwargs: BrokenResponse()
    )
    with pytest.raises(DownloadError, match=r"^Cannot download the file .+: connection reset$"):
        download_file("https://example.com/data.zip", tmp_path, force=True)
    assert list(tmp_path.iterdir()) == []


def test_download_file_mkdir_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a directory", encoding="utf-8")
    with pytest.raises(
        DownloadError, match=r"^Cannot create the directory .+: \[(Errno|WinError) "
    ):
        download_file("https://example.com/data.zip", blocker / "data")


def test_extract_archive_traversal(tmp_path):
    payload = tmp_path / "payload.txt"
    payload.write_text("evil", encoding="utf-8")
    archive = tmp_path / "evil.tar"
    with tarfile.open(archive, mode="w") as tar_file:
        tar_file.add(payload, arcname="../evil.txt")
    with pytest.raises(DataFileError):
        extract_archive(archive, extract_dir=tmp_path / "out")
    assert not (tmp_path / "evil.txt").exists()
    zipped = tmp_path / "evil.zip"
    with zipfile.ZipFile(zipped, "w") as zip_file:
        zip_file.writestr("../evil.txt", "evil")
    with pytest.raises(DataFileError, match="outside the directory"):
        extract_archive(zipped, extract_dir=tmp_path / "zip_out")
    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "zip_out" / "evil.txt").exists()
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(broken, "w") as zip_file:
        zip_file.writestr("good.txt", "good")
    broken.write_bytes(b"\x00" * 4 + broken.read_bytes()[4:])
    with pytest.raises(DataFileError, match=r"^Cannot extract the archive"):
        extract_archive(broken, extract_dir=tmp_path / "broken_out")


def _tar(path: Path, members: dict[str, str]) -> bytes:
    """A TAR.XZ archive of text members, written to the path; its bytes"""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as archive:
        for name, content in members.items():
            data = content.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    path.write_bytes(buffer.getvalue())
    return buffer.getvalue()


@pytest.fixture
def tar_archive(tmp_path):
    path = tmp_path / "corpus_v1.tar.xz"
    _tar(path, {"corpus/prose/a.txt": "text", "corpus/metadata.tsv": "text"})
    return path


def test_extract_archive_zip(tmp_path):
    path = tmp_path / "words.zip"
    with zipfile.ZipFile(path, mode="w") as archive:
        archive.writestr("words/first", "the\na\n")
        archive.writestr("words/second", "of\n")
    extract_dir = tmp_path / "extract"
    assert extract_archive(path, extract_dir=extract_dir) == str(extract_dir / "words")
    assert (extract_dir / "words" / "first").is_file()


def test_extract_archive_tar_renames_root(tar_archive):
    extracted = extract_archive(tar_archive)
    assert extracted == str(tar_archive.parent / "corpus_v1")
    assert (Path(extracted) / "prose" / "a.txt").is_file()
    # A second extraction replaces the renamed directory instead of nesting a copy in it
    assert extract_archive(str(tar_archive)) == extracted
    assert not (Path(extracted) / "corpus").exists()


def test_extract_archive_missing(tmp_path):
    with pytest.raises(DataFileError, match=r"is not found$"):
        extract_archive(tmp_path / "missing.zip")


def test_extract_archive_not_an_archive(tmp_path):
    not_an_archive = tmp_path / "words.tar.xz"
    not_an_archive.write_text("the\na\n", encoding="utf-8")
    with pytest.raises(DataFileError, match=r"is not a ZIP or TAR archive$"):
        extract_archive(not_an_archive)


def test_extract_archive_mkdir_error(tar_archive):
    blocker = tar_archive.parent / "file"
    blocker.write_text("not a directory", encoding="utf-8")
    with pytest.raises(DataFileError, match=r"^Cannot create the directory"):
        extract_archive(tar_archive, extract_dir=blocker / "out")


def test_extract_archive_single_file(tmp_path):
    nested = tmp_path / "nested.zip"
    with zipfile.ZipFile(nested, "w") as zip_file:
        zip_file.writestr("corpus-abc/corpus.xml", "<items />")
    extracted = Path(extract_archive(nested, extract_dir=tmp_path))
    assert extracted == tmp_path / "nested"
    assert (extracted / "corpus.xml").read_text() == "<items />"
    flat = tmp_path / "flat.zip"
    with zipfile.ZipFile(flat, "w") as zip_file:
        zip_file.writestr("corpus.xml", "<items />")
    assert extract_archive(flat, extract_dir=tmp_path / "flat") == str(tmp_path / "flat")
    assert (tmp_path / "flat" / "corpus.xml").read_text() == "<items />"


@pytest.mark.parametrize("root", ["corpus_v1", "repo-main", "./corpus_v1", "./repo-main"])
def test_extract_archive_nested_root(tmp_path, root):
    # A single root keeps its subdirectories and takes the name of the archive
    archive = tmp_path / "corpus_v1.tar.xz"
    _tar(archive, {f"{root}/texts/a.txt": "a", f"{root}/texts/b.txt": "b"})
    out = tmp_path / "out"
    assert extract_archive(archive, extract_dir=out) == str(out / "corpus_v1")
    assert sorted(path.relative_to(out).as_posix() for path in out.rglob("*")) == [
        "corpus_v1",
        "corpus_v1/texts",
        "corpus_v1/texts/a.txt",
        "corpus_v1/texts/b.txt",
    ]


def test_extract_archive_replaces_an_earlier_extraction(tmp_path):
    archive = tmp_path / "corpus_v1.tar.xz"
    _tar(archive, {"corpus_v1/a.txt": "a"})
    out = tmp_path / "out"
    (out / "corpus_v1").mkdir(parents=True)
    (out / "corpus_v1" / "stale.txt").write_text("stale", encoding="utf-8")
    extract_archive(archive, extract_dir=out)
    assert sorted(path.name for path in (out / "corpus_v1").iterdir()) == ["a.txt"]
    # A file in the place of the directory is replaced too
    (out / "corpus_v1").rename(out / "moved")
    (out / "corpus_v1").write_text("file", encoding="utf-8")
    assert Path(extract_archive(archive, extract_dir=out)).joinpath("a.txt").is_file()


def test_extract_archive_flat_merges_into_the_directory(tmp_path):
    archive = tmp_path / "flat.zip"
    with zipfile.ZipFile(archive, "w") as zip_file:
        zip_file.writestr("a.txt", "new")
        zip_file.writestr("texts/b.txt", "new")
        zip_file.writestr("empty/", "")
    out = tmp_path / "out"
    (out / "texts").mkdir(parents=True)
    (out / "a.txt").write_text("old", encoding="utf-8")
    (out / "texts" / "mine.txt").write_text("mine", encoding="utf-8")
    assert extract_archive(archive, extract_dir=out) == str(out)
    files = {path.relative_to(out).as_posix(): path.read_text() for path in out.rglob("*.txt")}
    assert files == {"a.txt": "new", "texts/b.txt": "new", "texts/mine.txt": "mine"}
    assert (out / "empty").is_dir()


@pytest.mark.parametrize(
    ("members", "existing"),
    [
        ({"data": "file", "README": "new"}, "data/mine.txt"),
        ({"README/a.txt": "new", "b.txt": "new"}, "README"),
    ],
)
def test_extract_archive_flat_keeps_the_other_kind(tmp_path, members, existing):
    # A file never replaces a directory, nor a directory a file, and nothing is merged
    archive = tmp_path / "flat.zip"
    with zipfile.ZipFile(archive, "w") as zip_file:
        for name, content in members.items():
            zip_file.writestr(name, content)
    out = tmp_path / "out"
    (out / existing).parent.mkdir(parents=True, exist_ok=True)
    (out / existing).write_text("mine", encoding="utf-8")
    if existing != "README":
        (out / "README").write_text("old", encoding="utf-8")
    with pytest.raises(DataFileError, match=r"would put a (file|directory) in the place of"):
        extract_archive(archive, extract_dir=out)
    assert (out / existing).read_text(encoding="utf-8") == "mine"
    if existing != "README":
        assert (out / "README").read_text(encoding="utf-8") == "old"
    assert sorted(path.name for path in out.iterdir() if path.name.startswith(".")) == []


@pytest.mark.parametrize("members", [["main-abc/a.txt"], ["main", "other.txt"]])
def test_extract_archive_never_replaces_itself(tmp_path, members):
    # An archive without an extension, a GitHub zipball saved as main
    archive = tmp_path / "main"
    with zipfile.ZipFile(archive, "w") as zip_file:
        for member in members:
            zip_file.writestr(member, "text")
    data = archive.read_bytes()
    with pytest.raises(DataFileError, match=r"would replace it"):
        extract_archive(archive)
    assert archive.read_bytes() == data
    assert sorted(path.name for path in tmp_path.iterdir()) == ["main"]


def test_extract_archive_refused_leaves_nothing(tmp_path):
    # A bad member after good ones: nothing is extracted
    archive = tmp_path / "corpus.tar"
    with tarfile.open(archive, mode="w") as tar_file:
        _tar_member(tar_file, "corpus/a.txt")
        _tar_member(tar_file, "corpus/b.txt")
        _tar_member(tar_file, "../evil.txt")
    out = tmp_path / "out"
    with pytest.raises(DataFileError, match="outside the directory or links"):
        extract_archive(archive, extract_dir=out)
    assert list(out.iterdir()) == []


def test_extract_archive_same_root(tmp_path):
    path = tmp_path / "words.zip"
    with zipfile.ZipFile(path, mode="w") as archive:
        archive.writestr("words/a/first", "the\n")
        archive.writestr("words/b/second", "of\n")
    assert extract_archive(path, extract_dir=tmp_path / "out") == str(tmp_path / "out" / "words")


def test_extract_archive_dotted_names(tmp_path):
    archive = tmp_path / "dotted.zip"
    with zipfile.ZipFile(archive, "w") as zip_file:
        zip_file.writestr("dotted-abc/README.md", "readme")
        zip_file.writestr("dotted-abc/a/What....txt", "text")
        zip_file.writestr("dotted-abc/a/normal.txt", "text")
    extracted = Path(extract_archive(archive, extract_dir=tmp_path))
    assert extracted == tmp_path / "dotted"
    assert sorted(path.name for path in extracted.joinpath("a").iterdir()) == [
        "What....txt",
        "normal.txt",
    ]


def test_extract_archive_empty(tmp_path):
    empty_tar = tmp_path / "empty.tar.xz"
    with tarfile.open(empty_tar, mode="w:xz"):
        pass
    with pytest.raises(DataFileError, match="has no files"):
        extract_archive(empty_tar, extract_dir=tmp_path / "tar_out")
    empty_zip = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty_zip, "w"):
        pass
    with pytest.raises(DataFileError, match="has no files"):
        extract_archive(empty_zip, extract_dir=tmp_path / "zip_out")


def test_extract_archive_without_the_data_filter(tar_archive, tmp_path, monkeypatch):
    # Python 3.11 before 3.11.4 has no filter: the members are checked by hand
    monkeypatch.setattr(datasets, "_TAR_DATA_FILTER", False)
    extracted = extract_archive(tar_archive, extract_dir=tmp_path / "out")
    assert (Path(extracted) / "prose" / "a.txt").read_text(encoding="utf-8") == "text"
    payload = tmp_path / "payload.txt"
    payload.write_text("evil", encoding="utf-8")
    outside = tmp_path / "outside.tar"
    with tarfile.open(outside, mode="w") as tar_file:
        tar_file.add(payload, arcname="../evil.txt")
    with pytest.raises(DataFileError, match="outside"):
        extract_archive(outside, extract_dir=tmp_path / "outside_out")
    assert not (tmp_path / "evil.txt").exists()
    linked = tmp_path / "linked.tar"
    with tarfile.open(linked, mode="w") as tar_file:
        link = tarfile.TarInfo("corpus/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        tar_file.addfile(link)
    with pytest.raises(DataFileError, match="links"):
        extract_archive(linked, extract_dir=tmp_path / "linked_out")
    assert not (tmp_path / "linked_out" / "corpus" / "link").exists()


@pytest.mark.parametrize(
    ("member", "outside"),
    [
        ("/x", True),
        ("//x", True),
        ("C:/x", True),
        ("C:x", True),
        ("\\\\server\\share\\x", True),
        ("\\x", True),
        ("../x", True),
        ("a\\..\\b", True),
        ("corpus/a.txt", False),
        ("corpus/", False),
        ("What....txt", False),
    ],
)
def test_is_outside(member, outside):
    assert datasets._is_outside(member) is outside


def _tar_member(archive: tarfile.TarFile, name: str, data: bytes = b"text") -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    archive.addfile(info, io.BytesIO(data))


@pytest.mark.parametrize("data_filter", [True, False])
def test_extract_archive_absolute_member(tmp_path, monkeypatch, data_filter):
    if data_filter and not datasets._TAR_DATA_FILTER:
        pytest.skip("tarfile has no data filter")
    monkeypatch.setattr(datasets, "_TAR_DATA_FILTER", data_filter)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "mine.txt").write_text("mine", encoding="utf-8")
    archive = tmp_path / "corpus.tar"
    with tarfile.open(archive, mode="w") as tar_file:
        _tar_member(tar_file, (victim / "a.txt").as_posix())
    with pytest.raises(DataFileError, match="outside the directory or links"):
        extract_archive(archive, extract_dir=tmp_path / "out")
    assert (victim / "mine.txt").read_text(encoding="utf-8") == "mine"
    assert not (victim / "a.txt").exists()


@pytest.mark.parametrize("name", ["//abs/a.txt", "C:/data/a.txt", "\\\\server\\share\\a.txt"])
def test_extract_archive_absolute_zip_member(tmp_path, name):
    archive = tmp_path / "corpus.zip"
    with zipfile.ZipFile(archive, "w") as zip_file:
        zip_file.writestr(name, "text")
    with pytest.raises(DataFileError, match="outside the directory or links"):
        extract_archive(archive, extract_dir=tmp_path / "out")


@pytest.mark.parametrize("data_filter", [True, False])
def test_extract_archive_refuses_inner_links(tmp_path, monkeypatch, data_filter):
    if data_filter and not datasets._TAR_DATA_FILTER:
        pytest.skip("tarfile has no data filter")
    monkeypatch.setattr(datasets, "_TAR_DATA_FILTER", data_filter)
    for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
        archive = tmp_path / f"corpus{kind!r}.tar"
        with tarfile.open(archive, mode="w") as tar_file:
            _tar_member(tar_file, "corpus/a.txt")
            link = tarfile.TarInfo("corpus/link.txt")
            link.type = kind
            link.linkname = "a.txt" if kind == tarfile.SYMTYPE else "corpus/a.txt"
            tar_file.addfile(link)
        with pytest.raises(DataFileError, match="outside the directory or links"):
            extract_archive(archive, extract_dir=tmp_path / "out")
        assert not (tmp_path / "out" / "corpus" / "link.txt").exists()


def test_extract_archive_tar_ending_with_a_zip(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zip_file:
        zip_file.writestr("inner/readme.txt", "readme")
    archive = tmp_path / "corpus_v1.tar"
    with tarfile.open(archive, mode="w") as tar_file:
        _tar_member(tar_file, "corpus_v1/a.txt")
        _tar_member(tar_file, "corpus_v1/extra.zip", inner.getvalue())
    assert zipfile.is_zipfile(archive)
    extracted = Path(extract_archive(archive, extract_dir=tmp_path / "out"))
    assert sorted(path.name for path in extracted.iterdir()) == ["a.txt", "extra.zip"]


def test_sha256(tmp_path):
    path = tmp_path / "data.txt"
    path.write_bytes(b"anyTS")
    assert sha256(path) == hashlib.sha256(b"anyTS").hexdigest()
    assert sha256(str(path)) == sha256(path)
    assert sha256(tmp_path / "missing.txt") == ""


def test_other_versions(tmp_path):
    for dirname in ("corpus_v1", "corpus_v2", "corpus_v10", "corpus_v3", "corpus_vx", "corpus_v"):
        (tmp_path / dirname).mkdir()
        (tmp_path / dirname / "corpus.tsv").write_text("a")
    (tmp_path / "corpus_v4").mkdir()
    # In the order of the versions, without the current one, a directory without the file and
    # a suffix that is not a number
    assert other_versions(tmp_path, "corpus", 3, "corpus.tsv") == [
        "corpus_v1",
        "corpus_v2",
        "corpus_v10",
    ]
    assert other_versions(str(tmp_path), "corpus", 10, "corpus.tsv") == [
        "corpus_v1",
        "corpus_v2",
        "corpus_v3",
    ]
    assert other_versions(tmp_path, "corpus", 3, "other.tsv") == []
    assert other_versions(tmp_path / "missing", "corpus", 3, "corpus.tsv") == []
    with pytest.raises(SourceTypeError):
        other_versions(666, "corpus", 3, "corpus.tsv")


def test_replace_errors(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError):
        datasets._replace(tmp_path / "missing", tmp_path / "target")
    assert not (tmp_path / "target").exists()
    archive = tmp_path / "corpus_v1.tar.xz"
    _tar(archive, {"corpus_v1/a.txt": "a"})

    def failing(source, target):
        raise PermissionError(target)

    monkeypatch.setattr(datasets, "_replace", failing)
    with pytest.raises(DataFileError, match=r"^Cannot extract the archive"):
        extract_archive(archive, extract_dir=tmp_path / "out")
    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize("concurrent", [True, False])
def test_replace_cannot_restore(tmp_path, monkeypatch, concurrent):
    # Neither the source nor the earlier target can take the place
    source = tmp_path / "source"
    source.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    rename = Path.rename

    def failing(self, other):
        if other == target:
            if concurrent and self != source:
                target.mkdir()
            raise PermissionError(other)
        return rename(self, other)

    monkeypatch.setattr(Path, "rename", failing)
    if concurrent:
        datasets._replace(source, target)
        assert target.is_dir()
    else:
        with pytest.raises(PermissionError):
            datasets._replace(source, target)


def test_replace_keeps_a_concurrent_target(tmp_path, monkeypatch):
    # Another call puts its complete copy in place between the two renames
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("ours", encoding="utf-8")
    target = tmp_path / "target"
    rename = Path.rename

    def concurrent(self, other):
        if self == source:
            target.mkdir()
            (target / "a.txt").write_text("theirs", encoding="utf-8")
            raise FileExistsError(other)
        return rename(self, other)

    monkeypatch.setattr(Path, "rename", concurrent)
    datasets._replace(source, target)
    assert (target / "a.txt").read_text(encoding="utf-8") == "theirs"


MEMBERS = {"corpus_v1/a.txt": "first", "corpus_v1/b/c.txt": "second"}


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """The archive of a dataset behind a fake download_file; the calls are recorded"""
    source = tmp_path / "remote.tar.xz"
    archive = _tar(source, MEMBERS)
    calls = []

    def fake_download(url, dirpath, filename=None, force=False, user_agent=None, messages=None):
        calls.append((force, user_agent))
        path = Path(dirpath) / filename
        if path.is_file() and not force:
            return ""
        path.write_bytes(source.read_bytes())
        return str(path)

    monkeypatch.setattr(datasets, "download_file", fake_download)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    return data_dir / "corpus_v1.tar.xz", hashlib.sha256(archive).hexdigest(), source, calls


def _fetch(filepath, checksum, force=False, missing=None, **kwargs):
    root = filepath.parent / "corpus_v1"
    if missing is None:
        missing = not (root / "a.txt").is_file() or not (root / "b" / "c.txt").is_file()
    fetch_archive(
        "https://example.com/corpus_v1.tar.xz", filepath, checksum, missing, force=force, **kwargs
    )
    return root


def test_fetch_archive(remote):
    filepath, checksum, _, calls = remote
    root = _fetch(filepath, checksum)
    assert (root / "a.txt").read_text(encoding="utf-8") == "first"
    assert (root / "b" / "c.txt").read_text(encoding="utf-8") == "second"
    assert calls == [(False, "anyTS")]
    # The archive is removed once the files are in place
    assert [path.name for path in filepath.parent.iterdir()] == ["corpus_v1"]


def test_fetch_archive_keeps_extracted_files(remote):
    filepath, checksum, source, calls = remote
    root = _fetch(filepath, checksum)
    (root / "a.txt").write_text("changed", encoding="utf-8")
    _fetch(filepath, checksum)
    assert calls == [(False, "anyTS")]
    assert (root / "a.txt").read_text(encoding="utf-8") == "changed"
    # An archive left next to the files in place is removed without a download
    filepath.write_bytes(source.read_bytes())
    _fetch(filepath, checksum)
    assert calls == [(False, "anyTS")]
    assert not filepath.exists()


def test_fetch_archive_held_archive(remote, monkeypatch):
    # An archive another process holds open stays, the files are in place all the same
    filepath, checksum, _, _ = remote
    unlink = Path.unlink

    def held(self, missing_ok=False):
        if self == filepath:
            raise PermissionError(self)
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", held)
    root = _fetch(filepath, checksum)
    assert (root / "b" / "c.txt").is_file()
    assert filepath.is_file()


def test_fetch_archive_restores_missing_files(remote):
    filepath, checksum, _, calls = remote
    root = _fetch(filepath, checksum)
    (root / "stray.txt").write_text("stray", encoding="utf-8")
    (root / "b" / "c.txt").unlink()
    _fetch(filepath, checksum)
    assert calls == [(False, "anyTS"), (False, "anyTS")]
    assert (root / "b" / "c.txt").read_text(encoding="utf-8") == "second"
    assert not (root / "stray.txt").exists()


def test_fetch_archive_force(remote):
    filepath, checksum, _, calls = remote
    _fetch(filepath, checksum)
    _fetch(filepath, checksum, force=True, user_agent="library")
    assert calls == [(False, "anyTS"), (True, "library")]


def test_fetch_archive_replaces_broken_archive(remote):
    filepath, checksum, _, calls = remote
    filepath.write_bytes(b"\x00" * 40)
    root = _fetch(filepath, checksum)
    assert calls == [(False, "anyTS"), (True, "anyTS")]
    assert (root / "a.txt").is_file()
    assert not filepath.exists()


def test_fetch_archive_checksum_error(remote):
    filepath, _, _, calls = remote
    with pytest.raises(DownloadError, match="failed the checksum verification"):
        _fetch(filepath, "0" * 64)
    assert calls == [(False, "anyTS"), (True, "anyTS")]
    assert not filepath.exists()
    assert not (filepath.parent / "corpus_v1").exists()


def test_fetch_archive_without_an_extension(remote):
    filepath, checksum, _, calls = remote
    with pytest.raises(ParameterError, match="has no extension"):
        _fetch(filepath.with_name("corpus_v1"), checksum)
    assert calls == []


def test_fetch_archive_replaces_a_link(remote):
    filepath, checksum, _, _ = remote
    elsewhere = filepath.parent.parent / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "a.txt").write_text("elsewhere", encoding="utf-8")
    try:
        (filepath.parent / "corpus_v1").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not available")
    root = _fetch(filepath, checksum, missing=True)
    assert not root.is_symlink()
    assert (root / "b" / "c.txt").is_file()
    assert (elsewhere / "a.txt").read_text(encoding="utf-8") == "elsewhere"


@pytest.mark.parametrize("step", ["aside", "in place"])
def test_fetch_archive_cannot_replace(remote, monkeypatch, step):
    # The earlier directory stays whole whichever rename fails
    filepath, checksum, _, _ = remote
    root = _fetch(filepath, checksum)
    (root / "a.txt").write_text("earlier", encoding="utf-8")
    rename = Path.rename

    def failing(self, other):
        moves = (step == "aside" and self == root) or (step == "in place" and other == root)
        if moves and self.name == "corpus_v1":
            raise PermissionError(self)
        return rename(self, other)

    monkeypatch.setattr(Path, "rename", failing)
    with pytest.raises(DataFileError, match=r"^Cannot replace the directory"):
        _fetch(filepath, checksum, missing=True)
    assert (root / "a.txt").read_text(encoding="utf-8") == "earlier"
    assert (root / "b" / "c.txt").is_file()
    assert sorted(path.name for path in filepath.parent.iterdir()) == [
        "corpus_v1",
        "corpus_v1.tar.xz",
    ]


def test_fetch_archive_path_and_checksum_forms(remote):
    filepath, checksum, _, _ = remote
    fetch_archive("https://example.com/corpus_v1.tar.xz", str(filepath), checksum.upper(), True)
    assert (filepath.parent / "corpus_v1" / "a.txt").is_file()


def test_fetch_archive_interrupted_extraction(remote, monkeypatch):
    filepath, checksum, _, _ = remote
    root = _fetch(filepath, checksum)
    (root / "a.txt").write_text("earlier", encoding="utf-8")
    (root / "b" / "c.txt").unlink()

    def broken_extract(archive_file, extract_dir=None):
        # The first members are written, then the extraction stops
        folder = Path(extract_dir) / "corpus_v1" / "b"
        folder.mkdir(parents=True)
        (folder / "c.txt").write_text("second", encoding="utf-8")
        raise KeyboardInterrupt

    extract = datasets.extract_archive
    monkeypatch.setattr(datasets, "extract_archive", broken_extract)
    with pytest.raises(KeyboardInterrupt):
        _fetch(filepath, checksum)
    # The earlier directory stays as it was and the partial one is gone
    assert (root / "a.txt").read_text(encoding="utf-8") == "earlier"
    assert sorted(path.name for path in filepath.parent.iterdir()) == [
        "corpus_v1",
        "corpus_v1.tar.xz",
    ]
    monkeypatch.setattr(datasets, "extract_archive", extract)
    _fetch(filepath, checksum)
    assert (root / "a.txt").read_text(encoding="utf-8") == "first"
    assert (root / "b" / "c.txt").is_file()


def test_substring_filter_checks_the_folding():
    with pytest.raises(SourceTypeError, match=r"^The fold must be callable, not str$"):
        substring_filter("author", "galdos", fold="lower")


class Corpus(ArchiveDataset):
    """A dataset of one file, its archive that of the fixture remote"""

    name = "corpus"
    meta = {"license": "CC BY 4.0"}  # noqa: RUF012
    url = "https://example.com/corpus_v1.tar.xz"
    archive = "corpus_v1.tar.xz"
    filename = "a.txt"
    user_agent = "library"

    def __iter__(self):
        yield {"text": (self.dirpath / self.filename).read_text(encoding="utf-8")}

    def get_records(self):
        return iter(self)

    def get_texts(self):
        return (record["text"] for record in self)


class Files(Corpus):
    """The same archive as a dataset of many files"""

    filename = ""

    def is_complete(self):
        return (self.dirpath / "b" / "c.txt").is_file()


def test_archive_dataset(remote, monkeypatch):
    filepath, checksum, _, calls = remote
    monkeypatch.setattr(Corpus, "checksum", checksum)
    corpus = Corpus(data_dir=str(filepath.parent))
    assert repr(corpus) == "Dataset('corpus')"
    assert corpus.info == {"name": "corpus", "license": "CC BY 4.0"}
    assert corpus.data_dir == filepath.parent.resolve()
    assert corpus.dirpath == corpus.data_dir / "corpus_v1"
    assert corpus.filepath is None
    corpus.download()
    corpus.download()
    assert calls == [(False, "library")]
    assert corpus.check_data()
    assert corpus.filepath == str(corpus.dirpath / "a.txt")
    assert list(corpus.get_texts()) == ["first"]
    corpus.download(force=True)
    assert calls == [(False, "library"), (True, "library")]


def test_archive_dataset_of_many_files(remote, monkeypatch):
    filepath, checksum, _, _ = remote
    monkeypatch.setattr(Files, "checksum", checksum)
    files = Files(data_dir=filepath.parent)
    assert files.filepath is None
    files.download()
    assert files.filepath == str(files.dirpath)
    (files.dirpath / "b" / "c.txt").unlink()
    assert files.filepath is None
    with pytest.raises(DatasetNotFoundError, match="not found"):
        files.check_data()
    files.download()
    assert files.filepath == str(files.dirpath)


def test_archive_without_the_files_of_the_dataset(remote, monkeypatch):
    filepath, checksum, _, _ = remote
    monkeypatch.setattr(Corpus, "checksum", checksum)
    monkeypatch.setattr(Corpus, "filename", "other.txt")
    with pytest.raises(DatasetNotFoundError):
        Corpus(data_dir=filepath.parent).download()


def test_dataset_not_found(tmp_path, monkeypatch):
    data_dir = tmp_path.resolve()
    how = f"Download it in Python:\n>>> from {__name__} import Corpus\n>>> Corpus"
    corpus = Corpus(data_dir=data_dir)
    with pytest.raises(DatasetNotFoundError) as error:
        corpus.check_data()
    missing = f"The dataset corpus is not found or is incomplete in {data_dir}"
    assert str(error.value) == f"{missing}\n{how}(data_dir={str(data_dir)!r}).download()"
    # The default directory is not named, and the command downloads into it alone
    monkeypatch.setattr(Corpus, "default_dir", tmp_path)
    with pytest.raises(DatasetNotFoundError) as error:
        Corpus().check_data()
    assert str(error.value) == f"{missing}\n{how}().download()"
    monkeypatch.setattr(Corpus, "command", "library download corpus")
    with pytest.raises(DatasetNotFoundError) as error:
        Corpus().check_data()
    command = "Download it with the command library download corpus or in Python:\n"
    assert str(error.value) == f"{missing}\n{command}{how.partition(chr(10))[2]}().download()"
    with pytest.raises(DatasetNotFoundError) as error:
        Corpus(data_dir=tmp_path / "other").check_data()
    assert "library download" not in str(error.value)
    # A relative directory of the library is the same one
    monkeypatch.chdir(tmp_path.parent)
    monkeypatch.setattr(Corpus, "default_dir", Path(tmp_path.name))
    with pytest.raises(DatasetNotFoundError, match="command library download corpus"):
        Corpus().check_data()


def test_dataset_of_another_version(tmp_path):
    for version in (3, 2):
        (tmp_path / f"corpus_v{version}").mkdir()
        (tmp_path / f"corpus_v{version}" / "a.txt").write_text("other", encoding="utf-8")
    message = "\nThe directory has corpus_v2, corpus_v3, but this version of the library reads corpus_v1\n"
    with pytest.raises(DatasetNotFoundError, match=message):
        Corpus(data_dir=tmp_path).check_data()
    # The versions are told by the file, which a dataset of many files does not name
    with pytest.raises(DatasetNotFoundError) as error:
        Files(data_dir=tmp_path).check_data()
    assert "corpus_v2" not in str(error.value)


def test_archive_without_a_version(tmp_path, monkeypatch):
    monkeypatch.setattr(Corpus, "archive", "Corpus2011.zip")
    (tmp_path / "corpus_v2").mkdir()
    (tmp_path / "corpus_v2" / "a.txt").write_text("other", encoding="utf-8")
    with pytest.raises(DatasetNotFoundError) as error:
        Corpus(data_dir=tmp_path).check_data()
    assert "corpus_v2" not in str(error.value)


def test_archive_dataset_checks():
    with pytest.raises(SourceTypeError, match="not NoneType"):
        Corpus()
    with pytest.raises(SourceTypeError, match="not int"):
        Corpus(data_dir=5)
    with pytest.raises(ParameterError):

        class Untranslated(Corpus):
            messages: ClassVar = dict(list(MESSAGES.items())[1:])
