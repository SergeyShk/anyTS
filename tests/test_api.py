"""Rules of the public signatures, so that an option can be added or moved without breaking a
call"""

import dataclasses
import importlib
import inspect
import pkgutil
import re
from pathlib import Path

import anyts

# A hook in the table of the hooks of its class: name, arguments, kind
HOOK_ROW = re.compile(r"^\| `(\w+)\(([^)]*)\)` \| (?:class |static )?method \|", re.MULTILINE)

# Parameters with a default that are data, not options: they stay positional
DATA_WITH_DEFAULTS = {
    "anyts.cli.Command.run": {"argv"},
    "anyts.readability_stats.ReadabilityStats.describe_grade": {"stat"},
    "anyts.readability_stats.ReadabilityStats.describe_level": {"stat"},
    "anyts.utils.check_sequence": {"what"},
    "anyts.utils.check_word": {"what"},
    "anyts.utils.check_words": {"what"},
    "anyts.visualizers.corpus.keyness_plot": {"negative"},
}


def _public_callables():
    """Public functions, constructors and methods of the modules of the package, by full name"""
    for info in pkgutil.walk_packages(anyts.__path__, "anyts."):
        module = importlib.import_module(info.name)
        for name, value in vars(module).items():
            if name.startswith("_") or getattr(value, "__module__", None) != module.__name__:
                continue
            if inspect.isfunction(value):
                yield f"{module.__name__}.{name}", value
            elif inspect.isclass(value) and not (
                issubclass(value, (tuple, BaseException)) or dataclasses.is_dataclass(value)
            ):
                if "__init__" in vars(value):
                    yield f"{module.__name__}.{name}.__init__", value.__init__
                for attr, member in vars(value).items():
                    function = getattr(member, "__func__", member)
                    if not attr.startswith("_") and inspect.isfunction(function):
                        yield f"{module.__name__}.{name}.{attr}", function


def test_options_are_keyword_only():
    """A parameter with a default is passed by name, apart from the data of DATA_WITH_DEFAULTS"""
    positional = {}
    for name, function in _public_callables():
        found = {
            parameter.name
            for parameter in inspect.signature(function).parameters.values()
            if parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
            and parameter.default is not inspect.Parameter.empty
        } - DATA_WITH_DEFAULTS.get(name, set())
        if found:
            positional[name] = sorted(found)
    assert positional == {}


def test_data_with_defaults_stay_positional():
    names = dict(_public_callables())
    for name, params in DATA_WITH_DEFAULTS.items():
        parameters = inspect.signature(names[name]).parameters
        for param in params:
            assert parameters[param].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD, (name, param)


def _documented_hooks():
    """Names of the hooks of the tables of the docs with their arguments"""
    hooks = {"sentenize": {("text",)}}
    for page in (Path(__file__).parents[1] / "docs").rglob("*.md"):
        for name, params in HOOK_ROW.findall(page.read_text(encoding="utf-8")):
            names = tuple(
                param.strip()
                for param in params.split(",")
                if param.strip().lstrip("*") == param.strip()
            )
            hooks.setdefault(name, set()).add(tuple(filter(None, names)))
    return hooks


def test_hooks_take_their_arguments_by_position():
    """The core calls a hook by position, so a library may name its arguments as it likes and the
    core may rename them"""
    hooks = _documented_hooks()
    found, by_name = set(), []
    for name, function in _public_callables():
        method = name.rpartition(".")[2]
        parameters = list(inspect.signature(function).parameters.values())[1:]
        named = tuple(p.name for p in parameters if p.kind is not p.VAR_KEYWORD)
        if method in hooks and named and named in hooks[method]:
            found.add(method)
            if any(p.kind is p.POSITIONAL_OR_KEYWORD for p in parameters):
                by_name.append(name)
    assert by_name == []
    assert {"parse", "doc_words", "verb_form", "find", "sentenize"} <= found
