"""Checks a language library runs in its tests: the pages of its documentation against its code,
the examples, the signatures; as a plugin of pytest, the skip of the examples that cannot run"""

import ast
import contextlib
import dataclasses
import doctest
import hashlib
import importlib
import inspect
import io
import math
import pkgutil
import pprint
import re
from collections.abc import Callable, Generator, Iterator, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import anyts
from anyts.exceptions import DatasetNotFoundError, MissingDependencyError

# A line of a page that includes a section of a page of anyTS
_INCLUDE = re.compile(r'^--8<-- "([\w/.-]+\.md:[\w-]+)"$', re.MULTILINE)
_SECTION = re.compile(
    r"^<!-- --8<-- \[start:(?P<name>[\w-]+)\] -->\n(?P<body>.*?)^<!-- --8<-- \[end:(?P=name)\] -->$",
    re.MULTILINE | re.DOTALL,
)
# The mark of a translated section: the section and the digest of the text it was translated from
_TRANSLATION = re.compile(r"^<!-- core: ([\w/.-]+\.md:[\w-]+) ([0-9a-f]{7}) -->$", re.MULTILINE)
# A signature block of a page: one call on one line
_SIGNATURE = re.compile(r"^``` \{\.python \.signature\}\n(\w+)\((.*)\)\n```$", re.MULTILINE)
_LANGUAGE_SUFFIX = re.compile(r"\.[a-z]{2}$")
_ANCHOR = re.compile(r"\{ #([\w-]+) \}")
_PAGE_LINK = re.compile(r"\]\(([^)#\s]+\.md)")
_FENCE = re.compile(r"^(\s*)```(.*)$")
_TAB = re.compile(r'^(\s*)=== "([^"]+)"')
# The lines of a traceback that a Result abridges
_TRACEBACK = re.compile(r"^\s*(Traceback \(most recent call last\):|\.\.\.)\s*$", re.MULTILINE)
_FLOAT = re.compile(r"-?\d+\.\d+")
_LONG_FLOAT = re.compile(r"-?\d+\.\d{11,}")


def _modules(package: ModuleType) -> list[ModuleType]:
    """Modules of a package but its command"""
    return [
        importlib.import_module(info.name)
        for info in pkgutil.walk_packages(package.__path__, f"{package.__name__}.")
        if not info.name.endswith(".__main__")
    ]


class Pages:
    """
    Pages of the documentation of a package, with the sections of the pages of anyTS they include

    Description:
        The pages of anyTS are read from the folder core of the documentation. The object of a
        signature block is looked for in the module named after the page
        (stats/syntax_stats.md, corpus/kwic.md), then in the whole package if it has one
        object of the name

    Arguments:
        package (ModuleType): Package the pages describe
        docs (Path): Folder of the pages
        modules (dict[str, str]): Module by the page or by its first folder, without the
            extension and the suffix of the language, where it is not named after the page

    Attributes:
        pages (list[Path]): Paths of the pages, those of anyTS left out
        core (Path): Folder of the pages of anyTS

    Methods:
        section: Text of a section of anyTS
        text: Text of a page with the sections it includes
        target: Object a page describes under a name
        default: Default as a signature block writes it
        signature: Parameters of a callable as a signature block writes them
        signature_errors: Signature blocks that differ from the code
        translation_errors: Differences of a translated page from its source
    """

    def __init__(
        self, package: ModuleType, docs: Path, *, modules: Mapping[str, str] | None = None
    ) -> None:
        self.package = package
        self.docs = docs
        self.core = docs / "core"
        self.modules = dict(modules or {})
        self.pages = sorted(
            page for page in docs.rglob("*.md") if not page.is_relative_to(self.core)
        )
        self._own = _modules(package)
        self._constants = [*self._own, *_modules(anyts)]

    def section(self, ref: str) -> str:
        """Text of a section of anyTS by its page and name, `page.md:name`"""
        page, _, name = ref.partition(":")
        path = self.core / page
        if not path.is_file():
            raise FileNotFoundError(f"{path}: the pages of anyTS are not fetched")
        for match in _SECTION.finditer(path.read_text(encoding="utf-8")):
            if match["name"] == name:
                return match["body"]
        raise LookupError(f"No section {name} in the page {page} of anyTS")

    def text(self, page: Path) -> str:
        """Text of a page with the sections it includes"""
        return _INCLUDE.sub(lambda match: self.section(match[1]), page.read_text(encoding="utf-8"))

    def target(self, page: Path, name: str) -> Any:
        """Object of the package a page describes under a name, None if there is none"""
        key = _LANGUAGE_SUFFIX.sub("", page.relative_to(self.docs).with_suffix("").as_posix())
        module_name = self.modules.get(key) or self.modules.get(key.split("/")[0])
        if module_name is None:
            path = key.removeprefix("stats/").replace("/", ".")
            module_name = f"{self.package.__name__}.{path}"
        for module in self._own:
            if module.__name__ == module_name and name in vars(module):
                return vars(module)[name]
        found = {id(vars(module)[name]): module for module in self._own if name in vars(module)}
        return vars(next(iter(found.values())))[name] if len(found) == 1 else None

    def default(self, value: object) -> str:
        """Default as a signature block writes it: a literal, a name or a constant"""
        if value is None or isinstance(value, bool | int | float | str | tuple):
            return repr(value)
        if callable(value) and hasattr(value, "__qualname__"):
            return str(value.__qualname__)
        for module in self._constants:
            for name, constant in vars(module).items():
                if name.isupper() and constant is value:
                    return name
        return repr(value)

    def signature(self, target: Callable[..., Any]) -> str:
        """Parameters of a callable as a signature block writes them"""
        parts = []
        keyword_only = False
        for param in inspect.signature(target).parameters.values():
            if param.kind is param.KEYWORD_ONLY and not keyword_only:
                parts.append("*")
                keyword_only = True
            if param.kind is param.VAR_POSITIONAL:
                parts.append(f"*{param.name}")
                keyword_only = True
            elif param.kind is param.VAR_KEYWORD:
                parts.append(f"**{param.name}")
            elif param.default is param.empty:
                parts.append(param.name)
            else:
                parts.append(f"{param.name}={self.default(param.default)}")
        return ", ".join(parts)

    def signature_errors(self) -> list[str]:
        """Signature blocks of the pages that differ from the code"""
        errors = []
        blocks = [
            (page, name, written)
            for page in self.pages
            for name, written in _SIGNATURE.findall(self.text(page))
        ]
        if not blocks:
            errors.append(f"{self.docs}: no signature block in the pages")
        for page, name, written in blocks:
            where = page.relative_to(self.docs).as_posix()
            target = self.target(page, name)
            if target is None:
                errors.append(f"{where}: no {name} in {self.package.__name__}")
            elif written != (actual := self.signature(target)):
                errors.append(f"{where}: {name}({written}), the code has {name}({actual})")
        return errors

    def translation_errors(self, page: Path, translation: Path) -> list[str]:
        """
        Finding the differences of a translated page from the one that includes the sections

        Description:
            The two have the same anchors, links to pages and number of sections, and the
            translation carries every included section under a mark
            <!-- core: page.md:name digest -->, where the digest is the first seven digits of
            the SHA-1 of the section it was translated from

        Arguments:
            page (Path): Page that includes the sections
            translation (Path): Page with their translations

        Returns:
            list[str]: Differences, none if the translation is up to date
        """
        if not translation.is_file():
            return [f"No page {translation.relative_to(self.docs).as_posix()}"]
        source, translated = self.text(page), translation.read_text(encoding="utf-8")
        errors = [
            f"{what} on one of the pages only: {sorted(differ)}"
            for what, pattern in (("Anchors", _ANCHOR), ("Links", _PAGE_LINK))
            if (differ := set(pattern.findall(source)) ^ set(pattern.findall(translated)))
        ]
        counts = source.count("\n## "), translated.count("\n## ")
        if counts[0] != counts[1]:
            errors.append(f"{counts[0]} sections, {counts[1]} in the translation")
        included = _INCLUDE.findall(page.read_text(encoding="utf-8"))
        marks = _TRANSLATION.findall(translated)
        if [ref for ref, _ in marks] != included:
            errors.append(f"The page includes {included}, the translation has {marks}")
            return errors
        for ref, digest in marks:
            actual = hashlib.sha1(self.section(ref).encode()).hexdigest()[:7]
            if digest != actual:
                errors.append(f"{ref}: translated from {digest}, the core has {actual}")
        return errors


class _FloatChecker(doctest.OutputChecker):
    """Long floats compared to nine digits: the last ones differ between versions of numpy"""

    def check_output(self, want: str, got: str, optionflags: int) -> bool:
        wanted = iter(_LONG_FLOAT.findall(want))

        def close(match: re.Match[str]) -> str:
            expected = next(wanted, match[0])
            return expected if math.isclose(float(match[0]), float(expected)) else match[0]

        return super().check_output(want, _LONG_FLOAT.sub(close, got), optionflags)


def doctest_errors(path: Path, *, need_datasets: bool = False) -> list[str]:
    """
    Running the examples after >>> in the Python blocks of a page, such as README.md

    Description:
        Each block runs in a namespace of its own, as a reader copies it. A line that downloads
        a dataset is left out. Long floats are compared to nine digits

    Arguments:
        path (Path): Page with the examples
        need_datasets (bool): Whether a block that needs a dataset not downloaded is an error;
            by default it is not checked

    Returns:
        list[str]: Reports of the blocks that print something else
    """
    text = path.read_text(encoding="utf-8")
    parser = doctest.DocTestParser()
    runner = doctest.DocTestRunner(
        _FloatChecker(), optionflags=doctest.NORMALIZE_WHITESPACE | doctest.ELLIPSIS
    )
    errors = []
    for block in re.finditer(r"```\s?python\n(.*?)```", text, re.DOTALL):
        line = text.count("\n", 0, block.start(1))
        test = parser.get_doctest(block[1], {}, path.name, str(path), line)
        test.examples = [item for item in test.examples if ".download(" not in item.source]
        report: list[str] = []
        failed = runner.run(test, out=report.append).failed
        missing = any(DatasetNotFoundError.__name__ in part for part in report)
        if failed and (need_datasets or not missing):
            errors.append("".join(report))
    return errors


def _blocks(text: str, tabs: tuple[str, str]) -> list[tuple[str, str, str, int]]:
    """Fenced blocks of a page: the tab they are in (code, result, other or none), their
    language, their text and their line; a block without an end is open"""
    kinds = dict(zip(tabs, ("code", "result"), strict=True))
    found = []
    lines = text.split("\n")
    tab: tuple[str, int] | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if match := _TAB.match(line):
            tab = (kinds.get(match[2], "other"), len(match[1]))
        elif match := _FENCE.match(line):
            indent, info = match[1], match[2].strip()
            end = index + 1
            while end < len(lines) and not re.match(rf"^{indent}```\s*$", lines[end]):
                end += 1
            body = "\n".join(row[len(indent) :] for row in lines[index + 1 : end])
            kind = tab[0] if tab and len(indent) > tab[1] else "none"
            if end == len(lines):
                kind = "open"
            found.append((kind, info, body, index + 1))
            index = end
        elif line.strip() and not line.startswith((" ", "\t")):
            tab = None
        index += 1
    return found


def _run(code: str, namespace: dict[str, Any]) -> list[tuple[str, Any]]:
    """Outputs of the statements of a block, one after another as in an interpreter: the
    printed text, the values of the expressions and the errors by their last line"""
    outputs: list[tuple[str, Any]] = []
    try:
        statements = ast.parse(code).body
    except SyntaxError as error:
        return [("error", f"SyntaxError: {error}")]
    for statement in statements:
        printed = io.StringIO()
        value = None
        try:
            with contextlib.redirect_stdout(printed):
                if isinstance(statement, ast.Expr):
                    value = eval(
                        compile(ast.Expression(statement.value), "<docs>", "eval"), namespace
                    )
                else:
                    exec(compile(ast.Module([statement], []), "<docs>", "exec"), namespace)
        except Exception as error:
            outputs.append(("print", printed.getvalue()))
            module, name = type(error).__module__, type(error).__name__
            outputs.append(
                ("error", f"{name if module == 'builtins' else f'{module}.{name}'}: {error}")
            )
            continue
        outputs.append(("print", printed.getvalue()))
        # An object without a readable form, such as a function a decorator returns, shows nothing
        if value is not None and not re.search(r" at 0x[0-9A-Fa-f]+>$", repr(value)):
            outputs.append(("value", value))
    return outputs


def _spaced(text: str) -> str:
    """A text with each run of whitespace as one space, and the parts pprint breaks a long
    string into as one string"""
    return re.sub(r"(['\"]) \1", "", re.sub(r"\s+", " ", text).strip())


def _same(found: str, wanted: str) -> bool:
    """Whether two texts are the same but for the last digits of long floats, which depend on the
    machine and on the version of numpy"""
    if _FLOAT.sub("#", found) != _FLOAT.sub("#", wanted):
        return False
    return all(
        one == other
        or (
            (_LONG_FLOAT.fullmatch(one) or _LONG_FLOAT.fullmatch(other)) is not None
            and math.isclose(float(one), float(other))
        )
        for one, other in zip(_FLOAT.findall(found), _FLOAT.findall(wanted), strict=True)
    )


def _matches(outputs: list[tuple[str, Any]], expected: str) -> bool:
    """Whether the outputs give the Result, whatever the breaks of the lines and the form of the
    values"""
    wanted = _spaced(_TRACEBACK.sub("", expected))
    forms: tuple[Callable[[Any], str], ...] = (
        lambda value: pprint.pformat(value, sort_dicts=False),
        # A wide table of pandas whole: repr and pprint cut it to the width of the terminal
        lambda value: value.to_string() if hasattr(value, "to_string") else repr(value),
    )
    return any(
        _same(
            _spaced("\n".join(form(item) if kind == "value" else item for kind, item in outputs)),
            wanted,
        )
        for form in forms
    )


def example_errors(text: str, *, tabs: tuple[str, str] = ("Code", "Result")) -> list[str]:
    """
    Running the Python blocks of a page and comparing their output with the results

    Description:
        The blocks run one after another in one namespace, as a reader runs them, with all
        they do: the files go to the current directory, the datasets are downloaded. The line
        breaks of a result do not matter, long floats are compared to nine digits, and a
        traceback may be cut to its last line

    Arguments:
        text (str): Text of the page
        tabs (tuple[str, str]): Names of the tabs of the code and of its result

    Returns:
        list[str]: Blocks that fail and blocks with another output, by their line
    """
    namespace: dict[str, Any] = {"__name__": "__main__"}
    errors = []
    items = _blocks(text, tabs)
    for index, (kind, language, body, line) in enumerate(items):
        if kind == "open":
            errors.append(f"line {line}: a block without an end")
            continue
        if kind == "other":
            errors.append(f"line {line}: a block in a tab that is neither {' nor '.join(tabs)}")
            continue
        if kind == "result":
            if not index or items[index - 1][:2] != ("code", "python"):
                errors.append(f"line {line}: a Result without a Python Code block")
            continue
        if language != "python":
            continue
        outputs = _run(body, namespace)
        result = items[index + 1] if index + 1 < len(items) else None
        if kind == "code" and result is not None and result[0] == "result":
            if not _matches(outputs, result[2]):
                errors.append(f"line {line}: {outputs}")
        else:
            errors += [f"line {line}: {item}" for name, item in outputs if name == "error"]
    return errors


def public_callables(package: ModuleType) -> Iterator[tuple[str, Callable[..., Any]]]:
    """
    Getting the public functions, constructors and methods the modules of a package define

    Description:
        The inherited and re-exported ones, and the constructors of exceptions, tuples and
        dataclasses, are left out

    Arguments:
        package (ModuleType): Package to walk

    Returns:
        iterator[tuple[str, callable]]: Full names with the functions
    """
    for module in _modules(package):
        for name, value in vars(module).items():
            if name.startswith("_") or getattr(value, "__module__", None) != module.__name__:
                continue
            if inspect.isfunction(inspect.unwrap(value)):
                yield f"{module.__name__}.{name}", value
            elif inspect.isclass(value) and not (
                issubclass(value, (tuple, BaseException)) or dataclasses.is_dataclass(value)
            ):
                if "__init__" in vars(value):
                    yield f"{module.__name__}.{name}.__init__", vars(value)["__init__"]
                for attr, member in vars(value).items():
                    function = getattr(member, "__func__", member)
                    if not attr.startswith("_") and inspect.isfunction(function):
                        yield f"{module.__name__}.{name}.{attr}", function


def positional_options(
    package: ModuleType, *, data: Mapping[str, set[str]] | None = None
) -> dict[str, list[str]]:
    """
    Finding the parameters with a default that can be passed by position

    Description:
        An option passed by name can be added or moved without breaking a call

    Arguments:
        package (ModuleType): Package to walk
        data (dict[str, set[str]]): Parameters with a default that are data and stay
            positional, by the full name of their function

    Returns:
        dict[str, list[str]]: Such parameters by the full name of their function
    """
    data = data or {}
    positional = {}
    for name, function in public_callables(package):
        found = {
            param.name
            for param in inspect.signature(function).parameters.values()
            if param.kind is param.POSITIONAL_OR_KEYWORD and param.default is not param.empty
        } - data.get(name, set())
        if found:
            positional[name] = sorted(found)
    return positional


def _cannot_run(error: BaseException) -> bool:
    """Whether an example of a docstring failed for want of a dataset or of an extra"""
    return any(
        isinstance(failure, doctest.UnexpectedException)
        and isinstance(failure.exc_info[1], (DatasetNotFoundError, MissingDependencyError))
        # With --doctest-continue-on-failure pytest raises the failures of a docstring together
        for failure in getattr(error, "failures", [error])
    )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Skips an example of a docstring that needs a dataset not downloaded or an extra not
    installed"""
    report = yield
    if call.excinfo is not None and _cannot_run(call.excinfo.value):
        report.outcome = "skipped"
        report.longrepr = (str(item.path), item.reportinfo()[1] or 0, "no dataset or extra")
    return report
