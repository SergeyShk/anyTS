from typing import TYPE_CHECKING

from ..utils import make_lazy

if TYPE_CHECKING:
    from .collocations import Collocation, collocations
    from .compare import (
        COMPARISON_COLUMNS,
        REDUNDANT_FEATURES,
        WINDOW_UNSTABLE_DIVERSITY,
        bootstrap_median_diff,
        calc_cliff_delta,
        calc_cohen_d,
        check_comparison_params,
        compare_features,
        holm_correction,
        sentence_rhythm,
        split_windows,
    )
    from .dispersion import Dispersion, dispersion
    from .keyness import FrequencyReference, Keyword, check_keyness_params, keyness
    from .kwic import Concordance, format_kwic, kwic, print_kwic
    from .stylometry import (
        ZetaScore,
        delta,
        delta_profiles,
        frequency_table,
        kilgarriff_chi2,
        mendenhall_curve,
        mendenhall_distance,
        rolling_delta,
        z_scores,
        zeta,
        zeta_segments,
    )

# The module of every name, imported on first use: the concordance does not load pandas
_MODULES = {
    "COMPARISON_COLUMNS": "compare",
    "Collocation": "collocations",
    "Concordance": "kwic",
    "Dispersion": "dispersion",
    "FrequencyReference": "keyness",
    "Keyword": "keyness",
    "REDUNDANT_FEATURES": "compare",
    "WINDOW_UNSTABLE_DIVERSITY": "compare",
    "ZetaScore": "stylometry",
    "bootstrap_median_diff": "compare",
    "calc_cliff_delta": "compare",
    "calc_cohen_d": "compare",
    "check_comparison_params": "compare",
    "check_keyness_params": "keyness",
    "collocations": "collocations",
    "compare_features": "compare",
    "delta": "stylometry",
    "delta_profiles": "stylometry",
    "dispersion": "dispersion",
    "format_kwic": "kwic",
    "frequency_table": "stylometry",
    "holm_correction": "compare",
    "keyness": "keyness",
    "kilgarriff_chi2": "stylometry",
    "kwic": "kwic",
    "mendenhall_curve": "stylometry",
    "mendenhall_distance": "stylometry",
    "print_kwic": "kwic",
    "rolling_delta": "stylometry",
    "sentence_rhythm": "compare",
    "split_windows": "compare",
    "z_scores": "stylometry",
    "zeta": "stylometry",
    "zeta_segments": "stylometry",
}

__all__ = [
    "COMPARISON_COLUMNS",
    "REDUNDANT_FEATURES",
    "WINDOW_UNSTABLE_DIVERSITY",
    "Collocation",
    "Concordance",
    "Dispersion",
    "FrequencyReference",
    "Keyword",
    "ZetaScore",
    "bootstrap_median_diff",
    "calc_cliff_delta",
    "calc_cohen_d",
    "check_comparison_params",
    "check_keyness_params",
    "collocations",
    "compare_features",
    "delta",
    "delta_profiles",
    "dispersion",
    "format_kwic",
    "frequency_table",
    "holm_correction",
    "keyness",
    "kilgarriff_chi2",
    "kwic",
    "mendenhall_curve",
    "mendenhall_distance",
    "print_kwic",
    "rolling_delta",
    "sentence_rhythm",
    "split_windows",
    "z_scores",
    "zeta",
    "zeta_segments",
]

make_lazy(__name__, _MODULES)
