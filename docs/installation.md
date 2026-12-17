# Installation

## Requirements

*   `python` 3.11 or newer
*   `anyseg` 0.6 or 0.7 - the document model
*   `numpy`, `scipy`, `pandas`
*   `matplotlib`, `graphviz` - for the plots, the extra `viz`

The dependencies are installed with the package, those of the plots with the extra `viz`. Without it the statistics, the corpus measures, the highlighting and the command line work, the report has no plots, and a plot raises `MissingDependencyError`. Rendering the word tree and the network of collocations also needs the executables of [Graphviz](https://graphviz.org/download/), installed with the package manager of the system. A language library built on anyTS installs it as a dependency.

## From PyPI

``` bash
pip install anyts
pip install "anyts[viz]"  # with the plots
```

## From the repository

``` bash
git clone https://github.com/SergeyShk/anyTS.git
cd anyTS
uv sync --all-groups
```
