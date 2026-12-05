from collections.abc import Mapping
from importlib import import_module

from ..exceptions import MissingDependencyError, ParameterError


def check_axes(ax: object, messages: Mapping[str, str]) -> None:
    """
    Checking that the axes of a plot are a matplotlib Axes, if they are given

    Arguments:
        ax (object): Axes given to a plot
        messages (dict[str, str]): Messages of the errors by key

    Raises:
        ParameterError: If the axes are neither None nor an Axes
    """
    from matplotlib.axes import Axes

    if ax is not None and not isinstance(ax, Axes):
        raise ParameterError(messages["axes_type"].format(type=type(ax).__name__))


def check_viz(package: str, messages: Mapping[str, str]) -> None:
    """
    Checking that a package of the extra viz a plot draws with is installed

    Arguments:
        package (str): matplotlib or graphviz
        messages (dict[str, str]): Messages of the errors by key

    Raises:
        MissingDependencyError: If the package cannot be imported
    """
    try:
        import_module(package)
    except ImportError as error:
        raise MissingDependencyError(messages["viz_package"].format(package=package)) from error
