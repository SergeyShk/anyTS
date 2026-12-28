# Checks of a library

Checks a language library runs in its tests: the pages of its documentation against its code, the examples of the pages, the signatures. The module `anyts.testing` needs `pytest`, which anyTS does not install.

## Pages of the documentation { #Pages }

``` {.python .signature}
Pages(package, docs, *, modules=None)
```

<!-- --8<-- [start:Pages] -->
The pages of a package with the sections of the pages of anyTS they include (`--8<-- "page.md:name"`), taken from the folder `core` of the documentation. The object of a signature block (`` ``` {.python .signature} ``, one call on one line) is looked for in the module named after the page (`stats/syntax_stats.md`, `corpus/kwic.md`), then in the whole package if it has one object of the name.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `package` | `ModuleType` | - | Package the pages describe |
| `docs` | `Path` | - | Folder of the pages |
| `modules` | `dict[str, str]` | `None` | Module by the page or by its first folder (`datasets/freqdict`, `extractors`), where it is not named after the page |

| Attribute or method | Description |
| :------------------ | :---------- |
| `pages` | Paths of the pages, those of anyTS left out |
| `signature_errors()` | Signature blocks that differ from the code or name nothing in it |
| `translation_errors(page, translation)` | Differences of a translated page from the one that includes the sections of anyTS: in the anchors, the links to pages, the number of sections, and in the included sections, each translated under a mark `<!-- core: page.md:name digest -->` with the first seven digits of the SHA-1 of its text |
| `text(page)`, `section(ref)` | Text of a page with its sections, and of one section by its page and name; a page of anyTS that is not there raises `FileNotFoundError`, and a section `LookupError` |
| `target(page, name)`, `signature(target)`, `default(value)` | Object a page describes under a name, its parameters and a default as a signature block writes them |
<!-- --8<-- [end:Pages] -->

``` {.python .fragment}
from pathlib import Path

import ents
from anyts.testing import Pages

DOCS = Path(__file__).parents[1] / "docs"
PAGES = Pages(ents, DOCS, modules={"document": "ents.utils", "extractors": "ents.extractors"})


def test_signatures():
    assert PAGES.signature_errors() == []
```

## Examples { #example_errors }

<!-- --8<-- [start:example_errors] -->
``` {.python .signature}
example_errors(text, *, tabs=('Code', 'Result'))
```

Runs the Python blocks of a page one after another in one namespace, as a reader does, and gives those that fail and those of a tab with code whose output differs from the tab with the result after it. The output is what an interpreter prints to the standard output, whatever the line breaks and the digits of a long float after the ninth, which differ between machines; a table of `pandas` may be shown whole, and a traceback cut to its last line. A block that has no end or stands in a tab of another name is an error too.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `str` | - | Text of the page |
| `tabs` | `tuple[str, str]` | `('Code', 'Result')` | Names of the tabs of the code and of its result |
<!-- --8<-- [end:example_errors] -->

=== "Code"

    ``` python
    from anyts.testing import example_errors

    page = '=== "Code"\n\n    ``` python\n    1 + 1\n    ```\n\n=== "Result"\n\n    ```\n    3\n    ```\n'
    example_errors(page)
    example_errors(page.replace("3", "2"))
    ```

=== "Result"

    ```
    ["line 3: [('print', ''), ('value', 2)]"]
    []
    ```

The blocks do all a reader would have them do: they write their files into the current directory and download the datasets, so the test of a library gives each page a directory of its own:

``` {.python .fragment}
import matplotlib
import pytest
from anyts.testing import example_errors

matplotlib.use("Agg")


@pytest.mark.parametrize("page", PAGES.pages, ids=str)
def test_examples(page, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert example_errors(page.read_text(encoding="utf-8")) == []
```

## Examples of a README { #doctest_errors }

<!-- --8<-- [start:doctest_errors] -->
``` {.python .signature}
doctest_errors(path, *, need_datasets=False)
```

Runs the examples after `>>>` in the Python blocks of a page, such as `README.md`, each block in a namespace of its own, and gives the reports of `doctest` for those that print something else. A line that downloads a dataset is left out, and long floats are compared to nine digits, since the last ones differ between versions of numpy.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `path` | `Path` | - | Page with the examples |
| `need_datasets` | `bool` | `False` | Whether a block that needs a dataset not downloaded is an error; by default it is not checked |
<!-- --8<-- [end:doctest_errors] -->

The same examples in docstrings are run by `pytest --doctest-modules`. The plugin of the module, named in the `conftest.py` of the root folder, skips one that needs a dataset not downloaded or an extra not installed:

``` {.python .fragment}
pytest_plugins = ["anyts.testing"]
```

## Signatures { #positional_options }

<!-- --8<-- [start:positional_options] -->
``` {.python .signature}
positional_options(package, *, data=None)
```

Finds the parameters with a default that can be passed by position in the public functions, constructors and methods a package defines (`public_callables`). An option passed by name can be added or moved without breaking a call.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `package` | `ModuleType` | - | Package to walk |
| `data` | `dict[str, set[str]]` | `None` | Parameters with a default that are data and stay positional, by the full name of their function |
<!-- --8<-- [end:positional_options] -->

=== "Code"

    ``` python
    import anyts.corpus
    from anyts.testing import positional_options

    positional_options(anyts.corpus)
    ```

=== "Result"

    ```
    {}
    ```

<!-- --8<-- [start:public_callables] -->
``` {.python .signature}
public_callables(package)
```

Gives the full names of these functions with the functions; the inherited and re-exported ones, and the constructors of exceptions, tuples and dataclasses, are left out.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `package` | `ModuleType` | - | Package to walk |
<!-- --8<-- [end:public_callables] -->
