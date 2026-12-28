import hashlib
import sys
import textwrap
from pathlib import Path
from pprint import pformat

import pandas as pd
import pytest

import anyts
from anyts.testing import (
    Pages,
    doctest_errors,
    example_errors,
    positional_options,
    public_callables,
)

pytest_plugins = ["pytester"]

SECTION = "The mean.\n\n[Words](words.md)\n"
CORE_PAGE = f"""# Core

<!-- --8<-- [start:calc_mean] -->
{SECTION}<!-- --8<-- [end:calc_mean] -->
"""
CONSTANTS = "_limits = {'a': 1}\nLIMITS = _limits\n"
STATS = """
from dataclasses import dataclass
from functools import cache

from .constants import LIMITS
from .words import split


class Stats:
    def __init__(self, source, *, limits=LIMITS, key=len):
        pass

    def values(self, kind="all"):
        pass

    @classmethod
    def names(cls, sep=","):
        pass

    def _hidden(self, option=1):
        pass


@dataclass
class Word:
    text: str
    lemma: str = ""


class StatsError(Exception):
    def __init__(self, text="error"):
        pass


@cache
def calc_mean(values, digits=2):
    pass


def total(*values, sep=" ", **options):
    pass


def _hidden(option=1):
    pass
"""
WORDS = """
def split(text, *, sep=None):
    pass


class Splitter:
    def run(self, text):
        pass
"""
PAGE = """# Stats { #stats }

``` {.python .signature}
Stats(source, *, limits=LIMITS, key=len)
```

--8<-- "core.md:calc_mean"

``` {.python .signature}
calc_mean(values, digits=2)
```

## Words { #words }

``` {.python .signature}
split(text, *, sep=None)
```

``` {.python .signature}
total(*values, sep=' ', **options)
```
"""


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A package `sample` with the pages of its documentation"""
    modules = {"constants": CONSTANTS, "stats": STATS, "words": WORDS}
    modules |= {"__init__": "", "__main__": "raise SystemExit"}
    (tmp_path / "sample").mkdir()
    for name, text in modules.items():
        (tmp_path / "sample" / f"{name}.py").write_text(text, encoding="utf-8")
    write(tmp_path / "docs" / "core" / "core.md", CORE_PAGE)
    write(tmp_path / "docs" / "stats" / "stats.md", PAGE)
    monkeypatch.syspath_prepend(tmp_path)
    import sample

    yield sample
    for name in [name for name in sys.modules if name.partition(".")[0] == "sample"]:
        monkeypatch.delitem(sys.modules, name)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def docs(tmp_path):
    return tmp_path / "docs"


def test_pages(package, docs):
    pages = Pages(package, docs)
    page = docs / "stats" / "stats.md"
    assert pages.pages == [page]
    assert pages.text(page) == PAGE.replace('--8<-- "core.md:calc_mean"\n', SECTION + "\n")
    assert pages.signature_errors() == []


@pytest.mark.parametrize(
    ("ref", "error"),
    [("other.md:calc_mean", FileNotFoundError), ("core.md:calc_median", LookupError)],
)
def test_section_not_found(package, docs, ref, error):
    page = write(docs / "page.md", f'--8<-- "{ref}"\n')
    with pytest.raises(error, match=ref.split(":")[error is LookupError]):
        Pages(package, docs).text(page)


def test_target(package, docs):
    from sample import stats, words

    pages = Pages(
        package, docs, modules={"guides": "sample.words", "guides/stats": "sample.stats"}
    )
    # The module of the page comes first, by its name or by `modules`
    words.Stats = object()
    assert pages.target(docs / "stats/stats.md", "Stats") is stats.Stats
    assert pages.target(docs / "words.en.md", "Stats") is words.Stats
    assert pages.target(docs / "guides/first.md", "Stats") is words.Stats
    assert pages.target(docs / "guides/stats.md", "Stats") is stats.Stats
    # Then the only object of the package with the name
    assert pages.target(docs / "index.md", "split") is words.split
    assert pages.target(docs / "index.md", "Stats") is None
    assert pages.target(docs / "index.md", "median") is None


def test_default(package, docs):
    from sample.constants import LIMITS

    pages = Pages(package, docs)
    defaults = [None, True, 2, 0.5, "a", (1, "b"), len, Pages.text, LIMITS, {"a": 1}]
    assert [pages.default(value) for value in defaults] == [
        *("None", "True", "2", "0.5", "'a'", "(1, 'b')"),
        *("len", "Pages.text", "LIMITS", "{'a': 1}"),
    ]
    assert pages.default(anyts.constants.MESSAGES) == "MESSAGES"


def test_signature_errors(package, docs):
    page = docs / "stats" / "stats.md"
    write(page, PAGE.replace("digits=2", "digits=3").replace("split(", "splits("))
    assert Pages(package, docs).signature_errors() == [
        "stats/stats.md: calc_mean(values, digits=3), the code has calc_mean(values, digits=2)",
        "stats/stats.md: no splits in sample",
    ]
    write(page, "# Stats\n")
    assert Pages(package, docs).signature_errors() == [f"{docs}: no signature block in the pages"]


DIGEST = hashlib.sha1(SECTION.encode()).hexdigest()[:7]
TRANSLATED = f"""# Estadísticas {{ #stats }}

<!-- core: core.md:calc_mean {DIGEST} -->
La media.

[Palabras](words.md)

## Palabras {{ #words }}
"""


@pytest.mark.parametrize(
    ("text", "errors"),
    [
        (TRANSLATED, []),
        (TRANSLATED.replace("#words", "#word"), ["Anchors on one of the pages only: ['word', "]),
        (TRANSLATED.replace("words.md", "word.md"), ["Links on one of the pages only: ['word.md"]),
        (TRANSLATED.replace("## P", "### P"), ["1 sections, 0 in the translation"]),
        (TRANSLATED.replace(DIGEST, "0123abc"), ["core.md:calc_mean: translated from 0123abc, "]),
        (TRANSLATED.replace("calc_mean", "calc_sum"), ["The page includes ['core.md:calc_mean']"]),
    ],
)
def test_translation_errors(package, docs, text, errors):
    page = docs / "stats" / "stats.md"
    translation = write(page.with_name("stats.es.md"), text)
    found = Pages(package, docs).translation_errors(page, translation)
    assert len(found) == len(errors)
    for message, start in zip(found, errors, strict=True):
        assert message.startswith(start)


def test_no_translation(package, docs):
    page = docs / "stats" / "stats.md"
    found = Pages(package, docs).translation_errors(page, page.with_name("stats.es.md"))
    assert found == ["No page stats/stats.es.md"]


README = """# Sample

```python
>>> values = [1, 2]
>>> dataset.download()
>>> 1 / 3, 1 / 7
(0.333333333399, 0.142857142857)
```

``` python
>>> values = [1, 2]
>>> values
[1,
 2]
>>> list(range(20))
[0, 1, ..., 19]
```

```python
>>> from anyts.exceptions import DatasetNotFoundError
>>> raise DatasetNotFoundError("no dataset")
```
"""


def test_doctest_errors(tmp_path):
    path = write(tmp_path / "README.md", README)
    assert doctest_errors(path) == []
    write(path, README.replace("0.333333333399", "0.333333343333").replace("\n 2]", "\n 3]"))
    errors = doctest_errors(path)
    assert len(errors) == 2
    assert 'README.md", line 6' in errors[0]
    assert "Expected:\n    [1,\n     3]" in errors[1]
    # A block has only the names it defines itself
    write(path, README.replace("``` python\n>>> values = [1, 2]\n", "``` python\n"))
    assert ["NameError" in error for error in doctest_errors(path)] == [True]


def test_doctest_of_a_missing_dataset(tmp_path):
    path = write(tmp_path / "README.md", README)
    assert ["no dataset" in error for error in doctest_errors(path, need_datasets=True)] == [True]


EXAMPLES = """# Sample

``` python
values = {"b": 1, "a": 2}
```

=== "Code"

    ``` python
    print("first")
    values
    lambda: 0
    int("x")
    values["c"]
    ```

=== "Result"

    ```
    first
    {'b': 1,
     'a': 2}
    Traceback (most recent call last):
      ...
    ValueError: invalid literal for int() with base 10: 'x'
    KeyError: 'c'
    ```

``` bash
sample --help
```

!!! note

    ``` text
    first
    ```

=== "Code"

    ``` python
    values = dict(values)
    ```

=== "Code"

    ``` python
    from anyts.utils import check_words

    check_words("the cat")
    ```

=== "Result"

    ```
    anyts.exceptions.SourceTypeError: A list of words is expected, not a string
    ```
"""


RESULT_FIRST = """=== "Result"

    ```
    1
    ```

=== "Code"

    ``` python
    1
    ```
"""


def test_example_errors():
    assert example_errors(EXAMPLES) == []
    # The tabs of a page in another language
    spanish = EXAMPLES.replace('"Code"', '"Código"').replace('"Result"', '"Resultado"')
    assert example_errors(spanish, tabs=("Código", "Resultado")) == []
    assert example_errors(spanish) == [
        f"line {line}: a block in a tab that is neither Code nor Result"
        for line in (9, 19, 41, 47, 55)
    ]


TABS = """=== "Code"

    ``` python
{code}
    ```

=== "Result"

    ```
{result}
    ```
"""


def tabs(code, result):
    return TABS.format(code=textwrap.indent(code, "    "), result=textwrap.indent(result, "    "))


LONG = "The cat sleeps in the house. " * 5
# pprint sorts a set that does not fit on a line
RECORD = {"text": LONG, "id": 1, "forms": {letter * 12 for letter in "abcdefghij"}}


@pytest.mark.parametrize(
    ("value", "result"),
    [
        (LONG, repr(LONG)),
        (LONG, pformat(LONG)),
        (RECORD, pformat(RECORD, sort_dicts=False)),
        (RECORD, pformat(RECORD, width=60, sort_dicts=False)),
    ],
    ids=["repr", "pprint", "order", "width"],
)
def test_forms_of_a_value(value, result):
    """A page shows a value as repr does, or as pprint of any width without sorting the keys"""
    assert example_errors(tabs(repr(value), result)) == []
    assert example_errors(tabs(repr(value), result.replace("house", "yard", 1))) != []


@pytest.mark.parametrize(
    ("result", "same"),
    [
        ("{'mean': 0.30000000000000004, 'share': 0.25}", True),
        ("{'mean': 0.3, 'share': 0.25}", True),
        ("{'mean': 0.3000000001, 'share': 0.25}", True),
        ("{'mean': 0.300000003, 'share': 0.25}", False),
        ("{'mean': 0.30000000000000004, 'share': 0.2500000001}", False),
        ("{'mean': 0.30000000000000004}", False),
    ],
)
def test_long_floats_of_a_page(result, same):
    """The last digits of a long float depend on the machine, a short one is shown as it is"""
    code = "{'mean': 0.1 + 0.2, 'share': 0.25}"
    assert (example_errors(tabs(code, result)) == []) is same


def test_wide_table_of_a_page():
    """A page shows a table as repr does, cut to the width of the terminal, or whole"""
    code = "import pandas as pd\n\npd.DataFrame([[0.5] * 20], columns=['column'] * 20)"
    table = pd.DataFrame([[0.5] * 20], columns=["column"] * 20)
    assert "..." in repr(table)
    assert example_errors(tabs(code, repr(table))) == []
    assert example_errors(tabs(code, table.to_string())) == []
    assert example_errors(tabs(code, table.to_string().replace("0.5", "0.6"))) != []


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("'a': 2}\n", "'a': 3}\n", "line 9: "),
        ("    KeyError: 'c'\n", "", "line 9: "),
        ('"a": 2}\n', '"a": 1 / 0}\n', "line 3: ZeroDivisionError: division by zero"),
        ("``` python\n    from", "``` text\n    from", "line 55: a Result without a Python Code"),
        (EXAMPLES, RESULT_FIRST, "line 3: a Result without a Python Code block"),
        ('int("x")', 'int("x"', "line 9: [('error', \"SyntaxError: '(' was never closed"),
        (
            '=== "Result"\n\n    ```\n    any',
            '=== "Output"\n\n    ```\n    any',
            "line 55: a block in a",
        ),
        ("a string\n    ```\n", "a string\n", "line 55: a block without an end"),
    ],
)
def test_example_errors_of_a_page(old, new, error):
    assert old in EXAMPLES
    assert any(found.startswith(error) for found in example_errors(EXAMPLES.replace(old, new)))


def test_public_callables(package):
    assert [name for name, _ in public_callables(package)] == [
        "sample.stats.Stats.__init__",
        "sample.stats.Stats.values",
        "sample.stats.Stats.names",
        "sample.stats.calc_mean",
        "sample.stats.total",
        "sample.words.split",
        "sample.words.Splitter.run",
    ]


def test_positional_options(package):
    found = {"sample.stats.Stats.values": ["kind"], "sample.stats.Stats.names": ["sep"]}
    assert positional_options(package) == found | {"sample.stats.calc_mean": ["digits"]}
    assert positional_options(package, data={"sample.stats.calc_mean": {"digits"}}) == found


def test_doctests_without_a_dataset_or_an_extra_are_skipped(pytester):
    pytester.makeconftest('pytest_plugins = ["anyts.testing"]')
    pytester.makepyfile(
        '''
        from anyts.exceptions import DatasetNotFoundError, MissingDependencyError

        def read():
            """
            >>> read()
            """
            raise DatasetNotFoundError("no dataset")

        def draw():
            """
            >>> draw()
            """
            raise MissingDependencyError("no extra")

        def fail():
            """
            >>> fail()
            """
            raise ValueError("wrong")

        def differ():
            """
            >>> 1 + 1
            3
            """

        def test_read():
            read()
        '''
    )
    result = pytester.runpytest("--doctest-modules", "-rs")
    result.assert_outcomes(skipped=2, failed=3)
    result.stdout.fnmatch_lines(["SKIPPED * no dataset or extra"])
    result = pytester.runpytest("--doctest-modules", "--doctest-continue-on-failure")
    result.assert_outcomes(skipped=2, failed=3)
