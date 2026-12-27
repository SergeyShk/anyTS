import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import pytest

from anyts.datasets import freq_dict as module
from anyts.datasets.freq_dict import Entry, FreqDict
from anyts.exceptions import DatasetNotFoundError, ParameterError, SourceTypeError
from anyts.lexical_stats import LexicalStats, LexicalWord, calc_surprisal
from tests.test_datasets import _tar

ROWS = """lemma\tpos\tipm\trange\tdispersion\tdocs
the\tDET\t60911.65\t40\t100\t4535685
run\tVERB\t310.1\t38\t97\t5120
run\tNOUN\t45.2\t39\t98\t6017
cat\tNOUN\t46.59\t40\t97\t1318
adam\tNOUN\t0.5\t12\t40\t310
adams\tPROPN\t20.25\t40\t95\t2200
"rock\tNOUN\t0.3\t5\t10\t7
set\tNOUN\t0.1\t9\t50\t30
set\tVERB\t0.2\t8\t40\t20
"""


class Words(FreqDict):
    name = "words"
    archive = "words_v2.tar.xz"
    filename = "words.tsv"
    pos_tags = ("NOUN", "PROPN", "VERB", "DET")

    @classmethod
    def word_key(cls, lemma, pos, /):
        return lemma.removesuffix("s") if pos == "PROPN" else lemma


class Plain(Words):
    word_key = FreqDict.word_key


class Folded(Words):
    @classmethod
    def fold(cls, lemma, /):
        return super().fold(lemma).removeprefix('"')


def write(words, rows=ROWS):
    words.dirpath.mkdir(exist_ok=True)
    (words.dirpath / words.filename).write_text(rows, encoding="utf-8")
    return words


@pytest.fixture
def words(tmp_path):
    return write(Words(data_dir=tmp_path))


def test_lookup(words):
    entry = words.lookup("run")
    assert entry == Entry("run", ("VERB", "NOUN"), 355.3, 39, 98, 6017)
    # The greatest range, dispersion and number of texts of either row, the sum rounded
    assert words.lookup("set") == Entry("set", ("NOUN", "VERB"), 0.3, 9, 50, 30)
    assert words.lookup("Run") == entry
    assert words.lookup("ran") is None
    assert (words.ipm("Cat"), words.ipm("ran")) == (46.59, 0.0)
    assert "CAT" in words
    assert "ran" not in words
    assert 5 not in words
    assert len(words) == len(words.entries) == 7
    assert words.min_ipm == 0.3
    assert words.lookup('"rock').docs == 7
    for method in (words.lookup, words.ipm):
        with pytest.raises(SourceTypeError):
            method(5)
    with pytest.raises(TypeError):
        words.entries["cat"] = None


def test_word_ipm(words):
    """The row of the name goes to the key its form reaches without a part of speech"""
    assert words.word_ipm["adam"] == 20.75
    assert "adams" not in words.word_ipm
    assert words.word_ipm["set"] == words.ipm("set") == 0.3
    assert words.ipm("adams") == 20.25
    # Without the hook a row goes to its lemma
    assert Plain(data_dir=words.data_dir).word_ipm["adams"] == 20.25


def test_records(words):
    records = list(words)
    assert len(records) == 9
    assert records[2] == {
        "lemma": "run",
        "pos": "NOUN",
        "ipm": 45.2,
        "range": 39,
        "dispersion": 98,
        "docs": 6017,
    }
    assert list(words.get_records()) == records
    assert list(words.get_texts(pos="NOUN")) == ["run", "cat", "adam", '"rock', "set"]
    assert list(words.get_texts(pos="NOUN", min_ipm=45.2)) == ["run", "cat"]
    assert list(words.get_texts(limit=2)) == ["the", "run"]
    assert list(words.get_texts(limit=0)) == []


@pytest.mark.parametrize(
    ("bad_filter", "message"),
    [
        ({"pos": "noun"}, "^Unknown part of speech: noun. Available parts of speech: NOUN, PROPN"),
        ({"pos": 5}, "^Unknown part of speech: 5"),
        ({"min_ipm": "1"}, "^The min_ipm must be a finite number, not str$"),
        ({"limit": -1}, "^The limit cannot be negative$"),
    ],
)
def test_bad_filters(words, bad_filter, message):
    for method in (words.get_records, words.get_texts):
        with pytest.raises(ParameterError, match=message):
            list(method(**bad_filter))


def test_fold_of_a_library(tmp_path):
    """A library folds the lemmas of the table and those asked for alike"""
    words = write(Folded(data_dir=tmp_path))
    assert words.lookup("ROCK") == words.lookup('"Rock') == Entry("rock", ("NOUN",), 0.3, 5, 10, 7)
    assert '"Rock' in words
    assert "rock" in words.word_ipm
    # The entries of one file belong to the class
    assert "rock" not in Words(data_dir=tmp_path)


def test_table_is_read_once(words, tmp_path):
    with mock.patch.object(module, "_rows", wraps=module._rows) as rows:
        with ThreadPoolExecutor(8) as pool:
            tables = list(pool.map(lambda _: Words(data_dir=tmp_path).entries, range(8)))
        assert all(table is tables[0] for table in tables)
        assert words.entries is tables[0]
        assert words.word_ipm is Words(data_dir=tmp_path).word_ipm
        assert rows.call_count == 2


def test_not_downloaded(tmp_path):
    words = Words(data_dir=tmp_path)
    assert words.filepath is None
    for read in (
        lambda: words.lookup("cat"),
        lambda: words.min_ipm,
        lambda: words.word_ipm,
        lambda: "cat" in words,
        lambda: list(words),
        lambda: list(words.get_texts()),
    ):
        with pytest.raises(DatasetNotFoundError, match=r"^The dataset words is not found"):
            read()


def test_download_reads_the_table_anew(tmp_path, monkeypatch):
    words = write(Words(data_dir=tmp_path))
    before = words.entries, words.min_ipm, words.word_ipm
    changed = "lemma\tpos\tipm\trange\tdispersion\tdocs\ncat\tNOUN\t2.5\t40\t97\t9\n"
    archive = _tar(tmp_path / Words.archive, {"words/words.tsv": changed})
    monkeypatch.setattr(Words, "checksum", hashlib.sha256(archive).hexdigest())
    # The archive in place keeps the test off the network
    with mock.patch("anyts.datasets.download_file"):
        words.download(force=True)
    assert len(before[0]) == 7
    assert words.ipm("cat") == words.min_ipm == words.word_ipm["cat"] == 2.5
    assert not Path(tmp_path, Words.archive).exists()


class Moved(Words):
    """A dictionary whose file an earlier version of the library left in the data directory"""

    archive = "Words.tar.xz"

    @property
    def dirpath(self):
        new = super().dirpath
        old = (self.data_dir / self.filename).is_file() and not (new / self.filename).is_file()
        return self.data_dir if old else new


def test_file_of_an_earlier_version(tmp_path, monkeypatch):
    words = write(Moved(data_dir=tmp_path))
    (tmp_path / words.filename).write_text(ROWS.replace("46.59", "1.5"), encoding="utf-8")
    (words.dirpath / words.filename).unlink()
    assert words.filepath == str(tmp_path.resolve() / words.filename)
    assert words.ipm("cat") == 1.5
    archive = _tar(tmp_path / words.archive, {"words/words.tsv": ROWS})
    monkeypatch.setattr(Moved, "checksum", hashlib.sha256(archive).hexdigest())
    with mock.patch("anyts.datasets.download_file"):
        words.download(force=True)
    assert words.filepath == str(tmp_path.resolve() / "Words" / words.filename)
    assert words.ipm("cat") == 46.59


def test_dictionary_of_the_statistics(words):
    class Lexical(LexicalStats):
        freq_dict_class = Words

        def analyze(self, source, /):
            return [LexicalWord(word, word, word != "the") for word in source.split()]

    stats = Lexical("the cat ran", freq_dict=words)
    assert (stats.n_found, stats.coverage) == (2, 2 / 3)
    assert stats.entries[1] == words.lookup("cat")
    assert stats.surprisal == calc_surprisal(["the", "cat", "ran"], words)
