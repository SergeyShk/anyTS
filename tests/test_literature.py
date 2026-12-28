import hashlib
from unittest import mock

import pytest

from anyts.datasets.literature import Literature
from anyts.exceptions import DatasetNotFoundError, ParameterError
from tests.test_datasets import _tar

METADATA = """file\tgenre\tauthor\ttitle\tyear_from\tyear_to\tcountry
prose/galdos/1.txt\tprose\tBenito Pérez Galdós\tLa de "Bringas"\t1884\t1884\tEspaña
prose/quiroga/2.txt\tprose\tHoracio Quiroga\tCuentos de amor, de locura y de muerte\t1905\t1917\tUruguay
poems/lorca/3.txt\tpoems\tFederico Lorca\t"Romancero" gitano\t1924\t1927\tEspaña
"""
TEXTS = {
    "prose/galdos/1.txt": "\nEra aquello...\n",
    "prose/quiroga/2.txt": "Su luna de miel",
    "poems/lorca/3.txt": "Verde",
}


class Works(Literature):
    name = "works"
    archive = "works_v1.tar.xz"
    genres = ("prose", "poems", "drama")
    authors = {"galdos": "Benito Pérez Galdós"}  # noqa: RUF012


class WholeNames(Works):
    skip_middle_names = False


@pytest.fixture
def works(tmp_path, monkeypatch):
    files = {"works/metadata.tsv": METADATA}
    files |= {f"works/{name}": text for name, text in TEXTS.items()}
    archive = _tar(tmp_path / Works.archive, files)
    monkeypatch.setattr(Works, "checksum", hashlib.sha256(archive).hexdigest())
    works = Works(data_dir=tmp_path)
    # The archive in place keeps the test off the network
    with mock.patch("anyts.datasets.download_file"):
        works.download()
    return works


def ids(works, **filters):
    records = list(works.get_records(**filters))
    assert list(works.get_texts(**filters)) == [record["text"] for record in records]
    return [record["id"][-5] for record in records]


def test_records(works):
    assert works.filepath == str(works.dirpath)
    records = list(works)
    assert records[0] == {
        "id": "prose/galdos/1.txt",
        "genre": "prose",
        "author": "Benito Pérez Galdós",
        "title": 'La de "Bringas"',
        "year_from": 1884,
        "year_to": 1884,
        "country": "España",
        "text": "Era aquello...",
        "file": works.dirpath / "prose/galdos/1.txt",
    }
    assert records[2]["title"] == '"Romancero" gitano'
    assert [record["text"] for record in records] == [text.strip() for text in TEXTS.values()]


@pytest.mark.parametrize(
    ("filters", "found"),
    [
        ({}, "123"),
        ({"genre": "prose"}, "12"),
        ({"genre": "drama"}, ""),
        ({"author": "b. perez galdos"}, "1"),
        ({"author": "Federico García Lorca"}, "3"),
        ({"title": "de amor de locura"}, "2"),
        ({"country": "espana"}, "13"),
        ({"year_from": 1905}, "23"),
        ({"year_to": 1917}, "12"),
        ({"year_from": 1885, "year_to": 1926}, "2"),
        ({"min_len": 6}, "12"),
        ({"max_len": 14}, "13"),
        ({"genre": "prose", "country": "España", "min_len": 5}, "1"),
        ({"limit": 2}, "12"),
        ({"limit": 0}, ""),
    ],
)
def test_filters(works, filters, found):
    assert ids(works, **filters) == list(found)


def test_whole_names(works):
    assert ids(WholeNames(data_dir=works.data_dir), author="Federico García Lorca") == []


@pytest.mark.parametrize(
    ("bad_filter", "message"),
    [
        ({"genre": "novel"}, "^Unknown genre: novel. Available genres: prose, poems, drama$"),
        ({"author": 5}, "^The author must be a string, not int$"),
        ({"title": 5}, "^The title must be a string, not int$"),
        ({"country": 5}, "^The country must be a string, not int$"),
        ({"year_from": "1884"}, "^The year_from must be an integer, not str$"),
        ({"year_from": 1900, "year_to": 1884}, "^The earliest year is greater than the latest"),
        ({"min_len": 0}, "^The min_len must be greater than 0$"),
        ({"limit": -1}, "^The limit cannot be negative$"),
    ],
)
def test_bad_filters(works, bad_filter, message):
    for method in (works.get_records, works.get_texts):
        with pytest.raises(ParameterError, match=message):
            list(method(**bad_filter))


def test_text_is_read_when_its_fields_pass(works):
    (works.dirpath / "prose/galdos/1.txt").write_bytes(b"\xff")
    assert ids(works, genre="poems") == ["3"]
    with pytest.raises(UnicodeDecodeError):
        next(works.get_texts(genre="prose"))


@pytest.mark.parametrize("missing", ["metadata.tsv", "prose/quiroga/2.txt"])
def test_missing_file(works, missing):
    (works.dirpath / missing).unlink()
    assert works.filepath is None
    with pytest.raises(DatasetNotFoundError, match=r"^The dataset works is not found"):
        next(works.get_texts())
