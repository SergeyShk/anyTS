from collections.abc import Mapping

from matplotlib.axes import Axes

from ..exceptions import ParameterError


def check_axes(ax: object, messages: Mapping[str, str]) -> None:
    """
    Checking that the axes of a plot are a matplotlib Axes, if they are given

    Arguments:
        ax (object): Axes given to a plot
        messages (dict[str, str]): Messages of the errors by key

    Raises:
        ParameterError: If the axes are neither None nor an Axes
    """
    if ax is not None and not isinstance(ax, Axes):
        raise ParameterError(messages["axes_type"].format(type=type(ax).__name__))
