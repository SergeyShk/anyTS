import json
import sys
from importlib import metadata
from io import BytesIO, StringIO, TextIOWrapper
from pathlib import Path
from typing import ClassVar

import pandas as pd
import pytest

import anyts
from anyts.basic_stats import BasicStats
from anyts.cli import Command
from anyts.cohesion_stats import CohesionStats
from anyts.constants import CLI_TEXTS
from anyts.diversity_stats import DiversityStats
from anyts.document import document_words, to_document
from anyts.exceptions import DownloadError, ParameterError, SourceError
from anyts.report import Report
from anyts.style_stats import StyleStats
from anyts.syntax_stats import SyntaxStats
from tests.documents import parsed


class Vowels(BasicStats):
    def count_syllables(self, word):
        return sum(char in "aeiou" for char in word.lower())


class Prototype(Command):
    """The command of a library over the classes of the core"""

    prog = "proto"
    stats_classes: ClassVar[dict[str, type]] = {
        "basic": Vowels,
        "diversity": DiversityStats,
        "style": StyleStats,
        "syntax": SyntaxStats,
    }


FIRST = "The cat sleeps. A dog barks loudly!\n\nA bird sings."
SECOND = "One more text here."


@pytest.fixture
def files(tmp_path):
    first, second = tmp_path / "first.txt", tmp_path / "second.txt"
    first.write_text(FIRST, encoding="utf-8")
    second.write_text(SECOND, encoding="utf-8")
    return str(first), str(second)


def run(capsys, *argv):
    code = Prototype().run(["stats", *argv])
    out, err = capsys.readouterr()
    return code, out, err


def finite(stats):
    return {
        key: None if isinstance(value, float) and value != value else value
        for key, value in stats.items()
    }


def by_source(out):
    return {record["source"]: record["stats"] for record in json.loads(out)}


def test_json_is_the_flat_statistics(capsys, files):
    """JSON gives a record per text with get_stats(flat=True) of every class, nan as null"""
    code, out, err = run(capsys, "-s", "basic,diversity,style", "-f", "json", *files)
    assert (code, err) == (0, "")
    data = json.loads(out)
    assert [(record["source"], list(record)) for record in data] == [
        (source, ["source", "stats"]) for source in files
    ]
    document = to_document(FIRST)
    stats = data[0]["stats"]
    assert stats["basic"] == Vowels(document).get_stats(flat=True)
    assert stats["diversity"] == finite(
        DiversityStats(document_words(document)).get_stats(flat=True)
    )
    assert stats["style"] == finite(StyleStats(document).get_stats(flat=True))


def test_a_file_given_twice(capsys, files):
    """Every text given has its record and its row, a repeated --stats adds its classes"""
    code, out, _ = run(capsys, "-s", "basic", "-s", "style,basic", "-f", "json", *files, files[0])
    assert code == 0
    data = json.loads(out)
    assert [record["source"] for record in data] == [*files, files[0]]
    assert data[2] == data[0] and list(data[0]["stats"]) == ["basic", "style"]
    _, out, _ = run(capsys, "-s", "basic", "-p", "sentences", "-f", "csv", files[1], files[1])
    table = pd.read_csv(StringIO(out), index_col=["source", "sentence"])
    assert table.index.tolist() == [(files[1], 0), (files[1], 0)]


def stdin(text, encoding="utf-8"):
    return TextIOWrapper(BytesIO(text.encode(encoding)), encoding="utf-8")


def test_standard_input(capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", stdin(SECOND))
    code, out, _ = run(capsys, "-s", "basic", "-f", "json")
    assert code == 0
    assert by_source(out)["-"]["basic"]["n_words"] == 4
    monkeypatch.setattr(sys, "stdin", stdin(SECOND))
    code, out, _ = run(capsys, "-s", "basic", "-f", "json", "-")
    assert by_source(out)["-"]["basic"]["n_words"] == 4
    # The encoding of the option, not that of the locale
    monkeypatch.setattr(sys, "stdin", stdin("Кот спит у окна.", "cp1251"))
    code, out, _ = run(capsys, "-s", "basic", "-f", "json", "-e", "cp1251")
    assert by_source(out)["-"]["basic"]["n_letters"] == 12


def test_csv_of_several_texts(capsys, files):
    """A row per text, the columns named by their class; a count a text lacks is 0"""
    code, out, _ = run(capsys, "-s", "basic,style", "-f", "csv", *files)
    assert code == 0
    table = pd.read_csv(StringIO(out), index_col="source")
    assert list(table.index) == list(files)
    assert table.loc[files[1], "basic.n_words"] == 4
    assert table.loc[files[1], "basic.c_letters_1"] == 0
    assert "style.water" in table.columns


def test_parts(capsys, files):
    """With --parts a row per sentence or paragraph of every text, in CSV and JSON"""
    code, out, _ = run(capsys, "-s", "basic,style", "-p", "sentences", "-f", "csv", *files)
    assert code == 0
    table = pd.read_csv(StringIO(out), index_col=["source", "sentence"])
    assert len(table) == 4
    assert table.loc[(files[0], 1), ["start", "end", "basic.n_words"]].tolist() == [16, 35, 4]
    assert table.loc[(files[1], 0), "basic.c_letters_1"] == 0
    code, out, _ = run(capsys, "-s", "basic", "-p", "paragraphs", "-f", "json", files[0])
    records = by_source(out)[files[0]]["basic"]
    assert [(record["paragraph"], record["n_sents"]) for record in records] == [(0, 2), (1, 1)]


def test_tables(capsys, files):
    code, out, _ = run(capsys, "-s", "basic", files[1])
    assert code == 0
    assert out.startswith("    Statistic") or "Sentences" in out.splitlines()[2]
    assert "basic" not in out
    _, out, _ = run(capsys, "-s", "basic,style", *files)
    assert f"{files[0]}: basic" in out and f"{files[1]}: style" in out
    _, out, _ = run(capsys, "-s", "basic", "-p", "sentences", files[0])
    assert out.splitlines()[1].startswith("sentence")


def test_output_file_and_encoding(capsys, tmp_path):
    source = tmp_path / "cp1251.txt"
    source.write_text("Кот спит.", encoding="cp1251")
    output = tmp_path / "out.json"
    code, out, _ = run(
        capsys, "-s", "basic", "-f", "json", "-e", "cp1251", "-o", str(output), str(source)
    )
    assert (code, out) == (0, "")
    assert by_source(output.read_text(encoding="cp1251"))[str(source)]["basic"]["n_words"] == 2


def test_a_text_that_fails(capsys, files, tmp_path):
    """A file that cannot be read and a class that cannot count a text are reported, the rest
    is counted, with the exit code 1"""
    missing = str(tmp_path / "missing.txt")
    code, out, err = run(capsys, "-s", "basic,syntax", "-f", "json", files[1], missing)
    assert code == 1
    assert json.loads(out) == [
        {"source": files[1], "stats": {"basic": Vowels(SECOND).get_stats(flat=True)}}
    ]
    assert err.splitlines()[0].startswith(f"proto: {files[1]}, syntax: ")
    assert err.splitlines()[1].startswith(f"proto: {missing}: ")


def test_a_text_that_cannot_be_parsed(capsys, files):
    class Failing(Prototype):
        def parse(self, text):
            raise ParameterError("broken")

    code = Failing().run(["stats", "-s", "basic", files[1]])
    assert code == 1
    assert capsys.readouterr().err == f"proto: {files[1]}: broken\n"


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (
            ["stats", "-s", "lexical"],
            "unknown statistics lexical; available: basic, diversity, style, syntax",
        ),
        (["stats", "-s", "diversity", "-p", "sentences"], "diversity counts no sentences"),
        (["stats", "-f", "xml"], "invalid choice: 'xml'"),
    ],
)
def test_wrong_arguments(capsys, argv, message):
    """An error of the arguments comes with the usage of their command"""
    assert Prototype().run(argv) == 2
    err = capsys.readouterr().err
    assert message in err
    assert err.startswith("usage: proto stats ")


def test_without_a_command(capsys):
    assert Prototype().run([]) == 2
    out, err = capsys.readouterr()
    assert out.startswith("usage: proto ")
    assert "Print the statistics of texts" in out
    assert err == ""


def test_version(capsys, monkeypatch):
    """--version shows the versions of the library, of the core and of its suppliers on one line
    whatever the width of the terminal, a command without a version has no such option"""
    monkeypatch.setenv("COLUMNS", "20")

    class Versioned(Prototype):
        version = "1.2.3"

    anyseg = metadata.version("anyseg")
    assert Versioned().run(["--version"]) == 0
    assert capsys.readouterr().out == f"proto 1.2.3 (anyTS {anyts.__version__}, anySeg {anyseg})\n"

    class Supplied(Versioned):
        suppliers: ClassVar[dict[str, str]] = {"NumPy": "numpy"}

    assert Supplied().run(["--version"]) == 0
    numpy = metadata.version("numpy")
    assert capsys.readouterr().out == (
        f"proto 1.2.3 (anyTS {anyts.__version__}, anySeg {anyseg}, NumPy {numpy})\n"
    )
    assert Prototype().run(["--version"]) == 2


def test_help(capsys):
    assert Prototype().run(["stats", "--help"]) == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "Classes of statistics, by name and separated by commas: basic, diversity" in help_text


def test_texts_of_a_library(capsys):
    class Translated(Prototype):
        texts: ClassVar[dict[str, str]] = {**CLI_TEXTS, "no_parts": "{name} не считает {parts}"}

    assert Translated().run(["stats", "-s", "diversity", "-p", "sentences"]) == 2
    assert "diversity не считает sentences" in capsys.readouterr().err
    with pytest.raises(ParameterError, match="lack the keys"):
        type("Partial", (Command,), {"texts": {"description": "Статистика"}})


class SourceDiversity(DiversityStats):
    """DiversityStats of a library, which takes a source and finds its words itself"""

    def __init__(self, source):
        super().__init__(document_words(to_document(source)))


class Lazy(Vowels):
    """A statistic computed when it is read, which fails for a text with no long word"""

    stats_desc: ClassVar[dict[str, str]] = {**Vowels.stats_desc, "longest": "Longest word"}

    @property
    def longest(self):
        if not self.n_long_words:
            raise SourceError("No long words")
        return self.n_long_words


class Library(Command):
    prog = "library"
    stats_classes: ClassVar[dict[str, type]] = {
        "syntax": SyntaxStats,
        "basic": Vowels,
        "diversity": SourceDiversity,
        "lazy": Lazy,
    }


def test_diversity_of_a_library(capsys, files):
    """A DiversityStats with its own constructor gets the document, the core one its words"""
    assert Library().run(["stats", "-s", "diversity", "-f", "json", files[0]]) == 0
    data = by_source(capsys.readouterr().out)
    assert (
        data[files[0]]["diversity"]["ttr"]
        == DiversityStats(document_words(to_document(FIRST))).ttr
    )


def test_a_statistic_that_fails_when_read(capsys, tmp_path):
    """It is reported for its text, and the other texts and classes are counted; a part keeps its
    row without statistics"""
    plain, wordy = tmp_path / "plain.txt", tmp_path / "wordy.txt"
    plain.write_text("The cat sleeps.", encoding="utf-8")
    wordy.write_text("Wonderful creatures. A cat.", encoding="utf-8")
    code = Library().run(["stats", "-s", "basic,lazy", "-f", "json", str(plain), str(wordy)])
    out, err = capsys.readouterr()
    assert code == 1
    data = by_source(out)
    assert set(data[str(plain)]) == {"basic"} and set(data[str(wordy)]) == {"basic", "lazy"}
    assert err == f"library: {plain}, lazy: No long words\n"
    # The rows of CSV keep the order given, the text the first class could not count included
    argv = ["stats", "-s", "lazy,basic", "-f", "csv", str(wordy), str(plain), str(wordy)]
    assert Library().run(argv) == 1
    table = pd.read_csv(StringIO(capsys.readouterr().out), index_col="source")
    assert list(table.index) == [str(wordy), str(plain), str(wordy)]
    code = Library().run(["stats", "-s", "lazy", "-p", "sentences", "-f", "json", str(wordy)])
    records = by_source(capsys.readouterr().out)[str(wordy)]["lazy"]
    assert code == 0
    assert [record["longest"] for record in records] == [2, None]


def test_positions_of_the_parts_of_a_failed_class(capsys, files):
    """The positions of the parts come from any class that counted the text"""
    code = Library().run(["stats", "-s", "syntax,basic", "-p", "sentences", "-f", "csv", *files])
    out, err = capsys.readouterr()
    assert code == 1 and "syntax" in err
    table = pd.read_csv(StringIO(out), index_col=["source", "sentence"])
    assert table[["start", "end"]].dtypes.tolist() == ["int64", "int64"]
    assert table.loc[(files[1], 0), ["start", "end"]].tolist() == [0, 19]


def test_parts_without_stats(capsys, files):
    """Without --stats, --parts takes the classes that count such parts"""
    code, out, err = run(capsys, "-p", "sentences", "-f", "json", files[1])
    # SyntaxStats needs a parse the core does not make, DiversityStats counts no sentences
    assert code == 1 and err.startswith(f"proto: {files[1]}, syntax: ")
    assert set(by_source(out)[files[1]]) == {"basic", "style"}

    class Diverse(Command):
        prog = "diverse"
        stats_classes: ClassVar[dict[str, type]] = {"diversity": DiversityStats}

    assert Diverse().run(["stats", "-p", "lines", files[1]]) == 2
    assert "diverse stats: error: no class counts lines" in capsys.readouterr().err


def test_lines(capsys, files):
    code, out, _ = run(capsys, "-s", "basic", "-p", "lines", "-f", "json", files[0])
    records = by_source(out)[files[0]]["basic"]
    assert code == 0
    assert [(record["line"], record["n_sents"]) for record in records] == [(0, 2), (1, 1)]
    assert all(isinstance(record["n_words"], int) for record in records)


def test_output_is_utf_8(capsys, tmp_path):
    """-e is the encoding of the files: the output is in UTF-8, the descriptions of the
    statistics outside the encoding of the files among them"""
    source = tmp_path / "cp1251.txt"
    source.write_text("Кот спит на окне. Кот любит окно.", encoding="cp1251")
    output = tmp_path / "out.txt"
    code, out, _ = run(capsys, "-s", "diversity", "-e", "cp1251", "-o", str(output), str(source))
    assert (code, out) == (0, "")
    assert "Honoré's R" in output.read_text(encoding="utf-8")
    code, out, _ = run(capsys, "-s", "diversity", "-e", "cp1251", "-o", "-", str(source))
    assert code == 0 and "Honoré's R" in out


def test_help_and_errors_in_utf_8(monkeypatch, tmp_path):
    """The help and the errors go out in UTF-8, as the output, whatever the encoding of the
    console"""

    class Russian(Prototype):
        texts: ClassVar[dict[str, str]] = {
            **CLI_TEXTS,
            "description": "Статистики текстов",
            "unknown_stats": "неизвестные статистики {name}",
            "no_file": "{source}: нет файла",
        }

    out, err = BytesIO(), BytesIO()
    monkeypatch.setattr(sys, "stdout", TextIOWrapper(out, encoding="cp1252"))
    monkeypatch.setattr(sys, "stderr", TextIOWrapper(err, encoding="cp1252"))
    assert Russian().run(["--help"]) == 0
    assert Russian().run(["stats", "-s", "lexical"]) == 2
    assert Russian().run(["stats", str(tmp_path / "нет.txt")]) == 1
    assert "Статистики текстов" in out.getvalue().decode("utf-8")
    errors = err.getvalue().decode("utf-8")
    assert "неизвестные статистики lexical" in errors
    assert "нет.txt: нет файла" in errors


def test_no_standard_error(monkeypatch, files, tmp_path):
    """Without a standard error, as under pythonw, the errors go nowhere and the other texts are
    counted"""
    monkeypatch.setattr(sys, "stderr", None)
    output = tmp_path / "out.json"
    argv = ["stats", "-s", "basic", "-f", "json", "-o", str(output), "nope.txt", files[1]]
    assert Prototype().run(argv) == 1
    assert list(by_source(output.read_text(encoding="utf-8"))) == [files[1]]
    assert Prototype().run(["stats", "-s", "lexical"]) == 2


def test_csv_line_ends(capsys, files, tmp_path):
    output = tmp_path / "out.csv"
    assert run(capsys, "-s", "basic", "-f", "csv", "-o", str(output), *files)[0] == 0
    data = output.read_bytes()
    assert b"\r\r" not in data and data.count(b"\n") == 3


@pytest.mark.parametrize("encoding", ["cp-1251", "utf9"])
def test_unknown_encoding(capsys, files, encoding):
    code, _, err = run(capsys, "-e", encoding, files[1])
    assert code == 2
    assert f"proto stats: error: argument -e/--encoding: unknown encoding {encoding}" in err


def test_a_file_in_another_encoding(capsys, tmp_path):
    source = tmp_path / "cp1251.txt"
    source.write_text("Кот спит.", encoding="cp1251")
    code, _, err = run(capsys, "-s", "basic", str(source))
    assert code == 1
    assert err.startswith(f"proto: {source}: 'utf-8' codec can't decode")
    assert err.endswith("; give its encoding with -e\n")


def test_standard_input_reads_as_a_file(capsys, monkeypatch, tmp_path):
    """The line breaks and the byte order mark of the standard input are read as in a file"""
    data = "﻿The cat sleeps.\r\n\r\nA dog barks.".encode()
    source = tmp_path / "crlf.txt"
    source.write_bytes(data)
    _, from_file, _ = run(capsys, "-s", "basic", "-p", "paragraphs", "-f", "json", str(source))
    monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(data)))
    _, from_stdin, _ = run(capsys, "-s", "basic", "-p", "paragraphs", "-f", "json")
    assert by_source(from_file)[str(source)] == by_source(from_stdin)["-"]
    assert by_source(from_file)[str(source)]["basic"][0]["start"] == 0


class Filtered(Report):
    """A report whose classes leave the numbers out of their words"""

    sentence_columns: ClassVar[tuple[tuple[str, str], ...]] = (("basic", "n_words"),)
    sections: ClassVar[tuple[str, ...]] = ("sentences",)

    @classmethod
    def compute(cls, stats_class, document):
        if issubclass(stats_class, Vowels):
            return stats_class(document, filter_nums=True)
        return super().compute(stats_class, document)


class FilteredCommand(Prototype):
    report_class = Filtered


def test_compute_counts_the_text_its_parts_and_the_report(capsys, tmp_path):
    """compute of the report counts the whole text, its parts and the report alike"""
    source = tmp_path / "numbers.txt"
    source.write_text("In 2024 we had 15 cats. And 3 dogs.", encoding="utf-8")
    command = FilteredCommand()
    assert command.run(["stats", "-s", "basic", "-f", "json", str(source)]) == 0
    whole = by_source(capsys.readouterr().out)[str(source)]["basic"]["n_words"]
    assert command.run(["stats", "-s", "basic", "-p", "sentences", "-f", "json", str(source)]) == 0
    parts = by_source(capsys.readouterr().out)[str(source)]["basic"]
    assert whole == sum(record["n_words"] for record in parts) == 6
    assert command.run(["report", "-s", "basic", str(source)]) == 0
    page = capsys.readouterr().out
    cells = [cell.split("<")[0] for cell in page.split('<td class="number">')[1:]]
    assert cells == ["1", "4", "2", "2"]


class Archive:
    """A dataset of a library, its downloads recorded"""

    downloads: ClassVar[list[tuple[str, bool]]] = []

    def download(self, force=False):
        Archive.downloads.append((type(self).__name__, force))


class Broken(Archive):
    def download(self, force=False):
        raise DownloadError("No network")


class Defaults(Prototype):
    """A command whose classes without --stats are some of them, with its datasets"""

    default_stats = ("basic", "diversity")
    datasets: ClassVar[dict[str, type]] = {"archive": Archive, "broken": Broken}


def test_default_stats(capsys, files):
    """Without --stats the command counts the classes of default_stats, with --parts those of
    them that count the parts, and the report has them"""
    command = Defaults()
    assert command.run(["stats", "-f", "json", files[1]]) == 0
    assert list(by_source(capsys.readouterr().out)[files[1]]) == ["basic", "diversity"]
    assert command.run(["stats", "-p", "sentences", "-f", "json", files[1]]) == 0
    assert list(by_source(capsys.readouterr().out)[files[1]]) == ["basic"]
    assert command.run(["stats", "-s", "style", "-f", "json", files[1]]) == 0
    assert list(by_source(capsys.readouterr().out)[files[1]]) == ["style"]
    assert command.run(["report", files[1]]) == 0
    assert command.names == ["basic", "diversity"]
    capsys.readouterr()
    assert command.run(["stats", "--help"]) == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "basic, diversity, style, syntax; basic, diversity by default" in help_text
    assert command.run(["report", "--help"]) == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "basic, diversity, style, syntax; basic, diversity by default" in help_text
    assert "--parts" not in help_text


def test_default_stats_name_classes():
    with pytest.raises(ParameterError, match=r"must be names of stats_classes, not lexical$"):
        type("Wrong", (Prototype,), {"default_stats": ("basic", "lexical")})


def test_download(capsys):
    """download downloads every dataset, or those named, and goes on past one that fails"""
    Archive.downloads.clear()
    command = Defaults()
    assert command.run(["download"]) == 1
    out, err = capsys.readouterr()
    assert out == "archive: ready\n"
    assert err == "proto: broken: No network\n"
    assert command.run(["download", "archive", "archive", "--force"]) == 0
    assert capsys.readouterr().out == "archive: ready\n"
    assert Archive.downloads == [("Archive", False), ("Archive", True)]
    assert command.run(["download", "words"]) == 2
    assert "unknown dataset words; available: archive, broken" in capsys.readouterr().err
    assert Prototype().run(["download"]) == 2
    assert "invalid choice: 'download'" in capsys.readouterr().err


class Described(Defaults):
    """A command of a library whose arguments are also names"""

    def subcommands(self, commands):
        describe = commands.add_parser("describe", help="Describe classes", texts=self.texts)
        describe.add_argument("names", nargs="*")

    def command_describe(self, args):
        print(", ".join(args.names))
        return 0


def test_names_of_another_command(capsys):
    """Only the names of download are those of datasets"""
    assert Described().run(["describe", "basic"]) == 0
    assert capsys.readouterr().out == "basic\n"


def test_an_error_of_parse_is_not_one_of_the_output(files, tmp_path):
    """An error of the environment in parse, as a missing model, is no error of the output"""

    class Missing(Prototype):
        def parse(self, text):
            raise OSError("Can't find model")

    with pytest.raises(OSError, match="Can't find model"):
        Missing().run(["stats", "-o", str(tmp_path / "out.json"), files[1]])


def test_a_file_in_utf_16_without_its_mark(capsys, tmp_path):
    source = tmp_path / "odd.txt"
    source.write_bytes(b"abc")
    code, _, err = run(capsys, "-s", "basic", "-e", "utf-16", str(source))
    assert code == 1 and err.endswith("; give its encoding with -e\n")


class Options(Prototype):
    """A command with an option of its own that parse reads, and a command of its own"""

    def arguments(self, parser, command):
        if command == "stats":
            parser.add_argument("--upper", action="store_true")

    def subcommands(self, commands):
        commands.add_parser("names", help="Print the names of the classes", texts=self.texts)

    def parse(self, text):
        return super().parse(text.upper() if self.args.upper else text)

    def command_names(self, args):
        print(", ".join(self.names))
        return 0


def test_options_and_commands_of_a_library(capsys, files):
    command = Options()
    assert command.run(["stats", "-s", "basic", "-f", "json", "--upper", files[1]]) == 0
    assert by_source(capsys.readouterr().out)[files[1]]["basic"]["n_words"] == 4
    assert command.run(["names"]) == 0
    assert capsys.readouterr().out == "basic, diversity, style, syntax\n"


def test_texts_of_argparse(capsys):
    texts = {
        **CLI_TEXTS,
        "usage": "использование: ",
        "commands": "команды",
        "positionals": "аргументы",
        "options": "параметры",
        "help_option": "показать справку",
        "files_metavar": "файлы",
        "error": "{prog}: ошибка: {message}",
    }

    class Translated(Prototype):
        pass

    Translated.texts = texts
    Translated.arguments = lambda self, parser, command: parser.add_argument(
        "--upper", action="store_true", help="upper case"
    )
    assert Translated().run(["stats", "--help"]) == 0
    help_text = capsys.readouterr().out
    for text in ("использование: proto stats", "аргументы:", "параметры:", "показать справку"):
        assert text in help_text
    # An option of the library goes among the translated options
    assert "options:" not in help_text and "--upper" in help_text.split("параметры:")[1]
    assert "[файлы ...]" in help_text
    assert Translated().run(["--help"]) == 0
    assert "команды:" in capsys.readouterr().out
    assert Translated().run(["stats", "-f", "xml"]) == 2
    assert "proto stats: ошибка: argument -f/--format: invalid choice" in capsys.readouterr().err


def test_interrupted(capsys, files, monkeypatch):
    def interrupt(self, text):
        raise KeyboardInterrupt

    monkeypatch.setattr(Prototype, "parse", interrupt)
    assert run(capsys, files[1])[0] == 130


def test_closed_output(tmp_path):
    """A reader of the output that stops, as head, ends the command quietly with the code 1"""
    import subprocess

    script = tmp_path / "command.py"
    script.write_text(
        "import sys\n"
        "from anyts.basic_stats import BasicStats\n"
        "from anyts.cli import Command\n"
        "class Vowels(BasicStats):\n"
        "    def count_syllables(self, word):\n"
        "        return 1\n"
        "class Big(Command):\n"
        "    prog = 'big'\n"
        "    stats_classes = {'basic': Vowels}\n"
        "sys.exit(Big().run())\n",
        encoding="utf-8",
    )
    text = tmp_path / "text.txt"
    text.write_text("The cat sleeps. " * 2000, encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, str(script), "stats", "-p", "sentences", str(text)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None
    process.stdout.read(10)
    process.stdout.close()
    _, err = process.communicate()
    assert process.returncode == 1
    assert err == b""


class ClosedOutput:
    """A standard output whose reader has stopped, on a descriptor of a pipe"""

    def __init__(self, descriptor):
        self.descriptor = descriptor
        self.buffer = self

    def write(self, data):
        raise BrokenPipeError

    def flush(self):
        pass

    def fileno(self):
        return self.descriptor


@pytest.mark.parametrize("command", ["stats", "report"])
def test_closed_output_in_process(monkeypatch, files, command):
    import os

    reader, writer = os.pipe()
    try:
        monkeypatch.setattr(sys, "stdout", ClosedOutput(writer))
        assert Prototype().run([command, "-s", "basic", files[1]]) == 1
    finally:
        os.close(reader)
        os.close(writer)


class FullOutput(ClosedOutput):
    """A standard output that cannot be written"""

    def write(self, data):
        raise OSError("No space left on device")


@pytest.mark.parametrize(
    "argv", [["stats"], ["stats", "-f", "json"], ["stats", "-f", "csv"], ["report"]]
)
def test_an_output_that_cannot_be_written_is_named(capsys, monkeypatch, files, argv):
    monkeypatch.setattr(sys, "stdout", FullOutput(1))
    assert Prototype().run([*argv, "-s", "basic", files[1]]) == 1
    assert capsys.readouterr().err == "proto: -: No space left on device\n"


@pytest.mark.parametrize("fmt", ["table", "json", "csv"])
def test_the_output_is_replaced_only_by_a_result(capsys, tmp_path, fmt):
    """A text that cannot be read leaves the output as it was"""
    output = tmp_path / "out.txt"
    output.write_text("before", encoding="utf-8")
    missing = str(tmp_path / "missing.txt")
    assert run(capsys, "-s", "basic", "-f", fmt, "-o", str(output), missing)[0] == 1
    assert output.read_text(encoding="utf-8") == "before"
    assert Prototype().run(["report", "-o", str(output), missing]) == 1
    assert output.read_text(encoding="utf-8") == "before"


@pytest.mark.parametrize("fmt", ["table", "json", "csv"])
def test_a_failed_command_leaves_no_new_output(capsys, tmp_path, fmt):
    """A new output file goes again when no result went to it"""
    output = tmp_path / "new.txt"
    missing = str(tmp_path / "missing.txt")
    assert run(capsys, "-s", "basic", "-f", fmt, "-o", str(output), missing)[0] == 1
    assert not output.exists()
    assert Prototype().run(["report", "-o", str(output), missing]) == 1
    assert not output.exists()
    undecodable = tmp_path / "latin.txt"
    undecodable.write_bytes("Café".encode("latin-1"))
    assert Prototype().run(["report", "-o", str(output), str(undecodable)]) == 1
    assert not output.exists()
    # A text that no class can count, as one without words, writes no result either
    empty = tmp_path / "empty.txt"
    empty.write_text("*** --- ***", encoding="utf-8")
    assert run(capsys, "-s", "basic", "-f", fmt, "-o", str(output), str(empty))[0] == 1
    assert not output.exists()
    kept = tmp_path / "kept.txt"
    kept.write_text("before", encoding="utf-8")
    assert run(capsys, "-s", "basic", "-f", fmt, "-o", str(kept), str(empty))[0] == 1
    assert kept.read_text(encoding="utf-8") == "before"


def test_the_output_that_is_the_input(capsys, files):
    """The output named as the text gets the statistics of the text, read before"""
    assert run(capsys, "-s", "basic", "-f", "json", "-o", files[1], files[1])[0] == 0
    found = by_source(Path(files[1]).read_text(encoding="utf-8"))
    assert found[files[1]]["basic"]["n_words"] == 4


def test_the_output_that_is_a_later_text_of_a_table(capsys, files):
    """A table, written as every text is counted, refuses an output that is a text after the
    first, which it would replace before reading it; the first and the other formats read the
    texts before"""
    first, second = files
    code, _, err = run(capsys, "-s", "basic", "-o", second, first, second)
    assert code == 2
    assert f"the output {second} is also the text {second}" in err
    assert Path(second).read_text(encoding="utf-8") == SECOND
    assert run(capsys, "-s", "basic", "-o", first, first, second)[0] == 0
    assert f"{second}: basic" in Path(first).read_text(encoding="utf-8")
    new = str(Path(first).parent / "new.txt")
    assert run(capsys, "-s", "basic", "-o", new, first, second)[0] == 0


def test_parts_of_a_class_that_cannot_parse_them(capsys, monkeypatch, files):
    """A class whose document of the parts fails is reported for its text, and the others
    count their parts"""

    def failing(cls, source, **params):
        raise SourceError("No parts here")

    monkeypatch.setattr(Vowels, "parts_document", classmethod(failing))
    code, out, err = run(capsys, "-s", "basic,style", "-p", "sentences", "-f", "json", files[0])
    assert code == 1
    assert "No parts here" in err
    assert list(by_source(out)[files[0]]) == ["style"]


def test_report_checks_its_output_before_the_text(capsys, monkeypatch, files):
    """A wrong path of the output is reported before the text is parsed"""
    parsed_texts = []
    monkeypatch.setattr(Prototype, "parse", lambda self, text: parsed_texts.append(text))
    output = str(Path(files[0]).parent / "missing" / "report.html")
    assert Prototype().run(["report", "-o", output, files[0]]) == 1
    assert parsed_texts == []
    assert "no such file or directory" in capsys.readouterr().err


def test_a_report_of_no_class_writes_nothing(capsys, tmp_path):
    """A text that no class could count leaves no page, as stats leaves no table"""
    wordless = tmp_path / "wordless.txt"
    wordless.write_text("*** --- ***", encoding="utf-8")
    output = tmp_path / "report.html"
    assert Prototype().run(["report", "-s", "basic", "-o", str(output), str(wordless)]) == 1
    assert not output.exists()
    assert "basic" in capsys.readouterr().err


def test_errors_of_files(capsys, tmp_path):
    """A missing file, a directory and a denied access have texts of their own"""
    missing = tmp_path / "missing.txt"
    assert run(capsys, "-s", "basic", str(missing))[2] == (
        f"proto: {missing}: no such file or directory\n"
    )
    assert run(capsys, "-s", "basic", str(tmp_path))[2] == f"proto: {tmp_path}: is a directory\n"
    command = Prototype()
    assert (
        command._file_error("a.txt", PermissionError(13, "Denied")) == "a.txt: permission denied"
    )
    # Windows denies reading a directory
    denied = command._file_error(str(tmp_path), PermissionError(13, "Denied"))
    assert denied == f"{tmp_path}: is a directory"
    assert command._file_error("a.txt", OSError(28, "Full")) == "a.txt: [Errno 28] Full"


@pytest.mark.parametrize("fmt", ["table", "json", "csv"])
def test_the_statistics_are_read_once(capsys, files, monkeypatch, fmt):
    calls = []
    read = DiversityStats.get_stats

    def counted(self, **kwargs):
        calls.append(kwargs)
        return read(self, **kwargs)

    monkeypatch.setattr(DiversityStats, "get_stats", counted)
    assert run(capsys, "-s", "diversity", "-f", fmt, files[1])[0] == 0
    assert len(calls) == 1


def test_the_tree_of_a_text_is_built_once(capsys, files, monkeypatch):
    """The classes of a text share its tree, which is broken after them"""
    from anyts import document as document_module

    built = []
    build = document_module._built_tree

    def counted(document):
        built.append(build(document))
        return built[-1]

    monkeypatch.setattr(document_module, "_built_tree", counted)

    class Trees(Prototype):
        stats_classes: ClassVar[dict[str, type]] = {
            "syntax": SyntaxStats,
            "cohesion": CohesionStats,
        }

        def parse(self, text):
            return parsed(
                ["Cats", "sleep", "."],
                [1, 1, 1],
                ["nsubj", "ROOT", "punct"],
                pos=["NOUN", "VERB", "PUNCT"],
                lemmas=["cat", "sleep", "."],
            )

    assert Trees().run(["stats", "-f", "json", files[0]]) == 0
    capsys.readouterr()
    assert len(built) == 1
    assert all(word.head is None for word in built[0].words)
