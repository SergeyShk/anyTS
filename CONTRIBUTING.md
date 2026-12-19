# Contributing

Bug reports, ideas and pull requests are welcome.

anyTS is the language-independent core of [ruTS](https://github.com/SergeyShk/ruTS), [esTS](https://github.com/SergeyShk/esTS) and [enTS](https://github.com/SergeyShk/enTS). A wrong result that comes from a language - a tokenizer, a lemma, a rule of Russian, Spanish or English - belongs to the issues of that library; the core takes the bugs of the code it holds.

## Reporting a bug or proposing an idea

Open an [issue](https://github.com/SergeyShk/anyTS/issues/new/choose) using a template. A bug report needs a minimal code example that reproduces it, the expected and actual behaviour, and the versions of anyTS, Python and the OS. A proposal needs the statistic or tool you want and the source (paper, library) it relies on: the library follows published definitions, not formulas of its own.

## Development environment

The project uses [uv](https://docs.astral.sh/uv/) for dependencies and [ruff](https://docs.astral.sh/ruff/) for linting and formatting. Python 3.11 or newer is required.

```bash
git clone https://github.com/SergeyShk/anyTS.git
cd anyTS

make deps                   # create the environment and install all dependencies
uv run pre-commit install   # hooks: linters on commit, tests on push
```

The full list of commands is in `make help`.

## Checks

Before submitting a pull request, these must pass:

```bash
make lint        # ruff check --fix, ruff format, mypy (MODE=ci only checks)
make test-cov    # pytest: tests and docstring examples (doctest), 100% coverage
make docs-build  # mkdocs build --strict, if the documentation changed
```

CI runs the same on Python 3.11-3.15 (Linux) and on Windows and macOS for one Python version.

A change that may slow the statistics down is measured with `make bench`: the classes of this tree against those of the commit it starts from on `master`, or of a tag or a commit of `BASE` (`make bench BASE=0.5.7`), the time of a run over the documents and the largest memory of one document. The documents are CoNLL-U files of annotated texts in the folder of the environment variable `BENCH_DATA` (`--data` of `scripts/bench.py`), by default `core_snapshot/bench-documents` next to the clone of the repository. The two trees run in turn, three rounds each, so a change of the load falls on both; on an idle machine a repeated run on the same code stays within 5 %. Both run with the dependencies of this tree, so a change of a dependency, such as anySeg, is measured by `scripts/bench.py take` in the environment of each side and `compare`.

## What a pull request is expected to contain

- **One topic per pull request.** Unrelated changes go separately.
- **No language inside.** A tokenizer, a lemmatizer, a word list or a rule of one language comes as a class attribute that a library subclass overrides or as a function parameter with a neutral default. Dependency labels are only those shared by Universal Dependencies and ClearNLP (`cc`, `conj`, `parataxis`, `punct`, `root`). Code, docstrings and documentation name no particular library.
- **Tests.** New code is covered by tests in `tests/` (mirroring the package) on neutral tokens; line and branch coverage stays at 100%. The values of new metrics are checked against an example computed by hand or against a reference implementation.
- **Documentation.** The documentation is in English. The reference of every public function or class in `docs/` is a named section, `<!-- --8<-- [start:name] -->` ... `<!-- --8<-- [end:name] -->`, which the libraries include in their own pages: renaming or removing a section breaks their documentation build. A section is named after its function or class; the parts of a class page add a suffix (`WordsExtractor-parameters`, `WordsExtractor-extract`). Headings and examples stay outside the sections, since a library gives its own. Examples in docstrings and documentation show the actual output.
- **Sources.** A new statistic cites the source of its formula in the docstring and on the documentation page; the implementation is checked against it, and differences from other libraries are stated explicitly.
- **Compatibility.** What a version promises is on the [Versions and compatibility](https://sergeyshk.github.io/anyTS/versions/) page: a change that breaks the API for users waits for a major version, and a change of the API for language libraries or of the numbers of a statistic comes with an explanation in the pull request description, for the release notes. A public parameter with a default is keyword-only and a hook takes its arguments by position only (`tests/test_api.py`).
- **Style.** Code is formatted with ruff (`make format`), types are checked with mypy, docstrings are in English in the project format (`Description`, `Arguments`, `Returns`, `Raises`). Comments do not repeat what the code already says.
- **Commits.** Messages in English, imperative mood: "Add ...", "Fix ...", "Remove ...".

The pull request description answers two questions: what was done and why. If it closes an issue, mention its number.

## Repository layout

- `anyts/` - the package.
- `tests/` - tests mirroring the package.
- `docs/` - MkDocs (Material) documentation, `mkdocs.yml` - navigation.
- `scripts/` - development scripts: `bench.py` behind `make bench`.
- `.github/workflows/` - CI (`ci.yml`), publishing (`publish.yml`), documentation (`docs.yml`, deployed from a release).

The version lives only in `pyproject.toml`; releases are made through GitHub Releases, changes are described in the release notes, there is no separate CHANGELOG file.
