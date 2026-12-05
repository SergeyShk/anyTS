"""The core without the extra viz: these tests import neither matplotlib nor graphviz and run in
an environment without them too"""

import inspect
import subprocess
import sys
from typing import ClassVar

import pytest

import anyts.visualizers
from anyts.basic_stats import BasicStats
from anyts.cli import Command
from anyts.exceptions import MissingDependencyError
from anyts.report import Report

# The package every plot draws with
PLOTS = {
    "collocation_network": "graphviz",
    "delta_histogram_plot": "matplotlib",
    "dendrogram_plot": "matplotlib",
    "dispersion_plot": "matplotlib",
    "fingerprinting": "matplotlib",
    "frequency_spectrum_plot": "matplotlib",
    "heaps_plot": "matplotlib",
    "keyness_plot": "matplotlib",
    "mds_plot": "matplotlib",
    "mendenhall_plot": "matplotlib",
    "pca_plot": "matplotlib",
    "rhythm_plot": "matplotlib",
    "rolling_delta_plot": "matplotlib",
    "sentence_lengths_plot": "matplotlib",
    "wordtree": "graphviz",
    "zeta_scatter_plot": "matplotlib",
    "zipf": "matplotlib",
    "zipf_theory": "matplotlib",
}
TEXT = "The cat sleeps. A dog barks loudly!\n\nA bird sings."


class Vowels(BasicStats):
    def count_syllables(self, word):
        return sum(char in "aeiou" for char in word.lower())


class VowelsReport(Report):
    stats_classes: ClassVar[dict[str, type]] = {"basic": Vowels}


class Prototype(Command):
    prog = "proto"
    stats_classes: ClassVar[dict[str, type]] = {"basic": Vowels}
    report_class = VowelsReport


@pytest.fixture
def no_viz(monkeypatch):
    for package in ("matplotlib", "graphviz"):
        monkeypatch.setitem(sys.modules, package, None)


def test_every_plot_needs_its_package():
    functions = {
        name
        for name in anyts.visualizers.__all__
        if inspect.isfunction(getattr(anyts.visualizers, name))
    }
    assert functions - {"sentence_lengths"} == set(PLOTS)


@pytest.mark.parametrize(("name", "package"), PLOTS.items())
def test_plot_without_its_package(no_viz, name, package):
    plot = getattr(anyts.visualizers, name)
    required = [
        parameter
        for parameter in inspect.signature(plot).parameters.values()
        if parameter.default is inspect.Parameter.empty
        and parameter.kind is not inspect.Parameter.VAR_KEYWORD
    ]
    with pytest.raises(MissingDependencyError) as raised:
        plot(*[None] * len(required))
    assert str(raised.value) == f"Plots need {package}: install the extra viz"
    assert isinstance(raised.value, ImportError)
    assert isinstance(raised.value.__cause__, ImportError)


def test_report_without_plots(no_viz):
    report = VowelsReport(TEXT)
    page = report.to_html()
    assert report.texts["statistics"] in page
    assert "<svg" not in page and report.texts["plots"] not in page
    with pytest.raises(MissingDependencyError, match=r"^Plots need matplotlib"):
        report.plots()


def test_report_does_not_call_plots_of_a_library(no_viz):
    class OwnPlots(VowelsReport):
        def plots(self):
            raise AssertionError("plots is called")

    assert "<svg" not in OwnPlots(TEXT).to_html()


def test_command_without_viz(no_viz, tmp_path, capsys):
    source, page = tmp_path / "text.txt", tmp_path / "text.html"
    source.write_text(TEXT, encoding="utf-8")
    assert Prototype().run(["stats", str(source)]) == 0
    assert Prototype().run(["report", str(source), "-o", str(page)]) == 0
    assert "<svg" not in page.read_text(encoding="utf-8")
    assert capsys.readouterr().err == ""


def test_every_module_imports_without_viz():
    """No module imports matplotlib or graphviz when it is imported"""
    code = (
        "import importlib, pkgutil, sys\n"
        "sys.modules.update(matplotlib=None, graphviz=None, mpl_toolkits=None)\n"
        "import anyts, anyts.corpus, anyts.visualizers\n"
        "names = [info.name for info in pkgutil.walk_packages(anyts.__path__, 'anyts.')]\n"
        "for name in names:\n"
        "    importlib.import_module(name)\n"
        "for package in (anyts.corpus, anyts.visualizers):\n"
        "    for name in package.__all__:\n"
        "        getattr(package, name)\n"
        "print('anyts.visualizers.word_tree' in names)\n"
    )
    found = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, check=True, text=True
    )
    assert found.stdout == "True\n"
