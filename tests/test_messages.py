import importlib
import inspect
import io
import pkgutil
import re
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import ClassVar
from unittest import mock

import pandas as pd
import pytest
from anyseg import Segmenter

import anyts
from anyts import CharNgramsExtractor, SentsExtractor, WordsExtractor, datasets
from anyts.basic_stats import BasicStats, count_punctuations, dash_pattern
from anyts.cohesion_stats import CohesionStats, ConnectorMatcher, count_given, read_connectors
from anyts.constants import GRADE_AGE_LEVELS, MESSAGES, RETIRED_MESSAGES
from anyts.corpus import (
    FrequencyReference,
    Keyword,
    bootstrap_median_diff,
    check_comparison_params,
    collocations,
    compare_corpora,
    compare_features,
    corpus_features,
    delta,
    delta_profiles,
    dispersion,
    format_kwic,
    frequency_table,
    holm_correction,
    keyness,
    kwic,
    rolling_delta,
    sentence_rhythm,
    split_windows,
    z_scores,
    zeta_segments,
)
from anyts.datasets import (
    download_file,
    extract_archive,
    fetch_archive,
    length_filters,
    sha256,
    substring_filter,
    to_path,
    year_filters,
)
from anyts.datasets.freq_dict import FreqDict
from anyts.datasets.literature import Literature
from anyts.diversity_stats import (
    DiversityStats,
    calc_burstiness,
    calc_ttr,
    calc_windowed,
    check_params,
)
from anyts.document import document_part, get_tree, to_document
from anyts.exceptions import (
    AnyTSError,
    DataFileError,
    DatasetNotFoundError,
    DownloadError,
    MissingDependencyError,
    ParameterError,
    SourceError,
    SourceTypeError,
    UnknownStatError,
)
from anyts.extractors import iter_part_sents
from anyts.language import Language
from anyts.lexical_stats import LexicalStats, LexicalWord, calc_surprisal
from anyts.morph_stats import MorphStats
from anyts.phon_stats import PhonStats
from anyts.readability_stats import (
    ReadabilityStats,
    calc_consensus_grade,
    calc_reading_time,
    describe_level_norm,
    grade_to_age,
)
from anyts.report import Report
from anyts.stats import scale_level, stats_dataframe
from anyts.style_stats import StyleStats, WordFlags, calc_water
from anyts.syntax_stats import SyntaxStats, base_dep, calc_edit_distance
from anyts.unadapted_readability_stats import (
    UnadaptedReadabilityStats,
    calc_forcast,
    calc_wiener_sachtextformel,
)
from anyts.utils import check_counts, check_messages, count_words_by_spans
from anyts.visualizers import (
    collocation_network,
    delta_histogram_plot,
    dendrogram_plot,
    fingerprinting,
    heaps_plot,
    keyness_plot,
    mds_plot,
    pca_plot,
    rhythm_plot,
    rolling_delta_plot,
    wordtree,
    zeta_scatter_plot,
    zipf,
)
from anyts.visualizers.highlight import (
    Highlight,
    HighlightedText,
    calc_alliteration_runs,
    find_alliteration,
    find_long_sents,
)
from anyts.visualizers.highlight import check_params as check_highlight_params
from tests.documents import parsed

# Messages of a language library: every message differs from the default and keeps its fields
OWN = {key: f"Own: {message}" for key, message in MESSAGES.items()}
TEXT = "The cat sleeps on the mat. The dog barks."
WORDS = ["the", "cat", "sleeps", "the", "cat"]
UNITS = {"a": ["x"], "b": ["y"]}
TEN = ["a"] * 10
LONG = {"A": TEN, "B": TEN}
FEATURES = pd.DataFrame({"a": [1.0, 2.0]})
DISTANCES = pd.DataFrame(
    [[0, 3, 4], [3, 0, 5], [4, 5, 0]], index=list("ABC"), columns=list("ABC"), dtype=float
)
SEGMENTS = pd.DataFrame({"corpus": ["a"], "preferred": [0.1], "avoided": [0.2]})


class OwnReport(Report):
    messages = OWN


class Unfloored:
    """A frequency dictionary whose lowest frequency is not positive"""

    min_ipm = 0

    def ipm(self, word):
        return 1.0


class Stats(BasicStats):
    messages = OWN

    def count_syllables(self, word):
        return 1


class OtherStats(BasicStats):
    def count_syllables(self, word):
        return 1


class Readability(ReadabilityStats):
    basic_stats_class = Stats
    messages = OWN


class Unadapted(UnadaptedReadabilityStats):
    basic_stats_class = Stats
    messages = OWN


class BareUnadapted(UnadaptedReadabilityStats):
    messages = OWN


class Bare(ReadabilityStats):
    basic_stats_class = None
    messages = OWN


class Diversity(DiversityStats):
    messages = OWN


class Sents(SentsExtractor):
    messages = OWN


class Words(WordsExtractor):
    messages = OWN


class CharNgrams(CharNgramsExtractor):
    messages = OWN


class Matcher(ConnectorMatcher):
    messages = OWN


class Untagged:
    """An analyzer and a parser that annotate nothing"""

    def annotate(self, document):
        pass


UNTAGGED = Language(Segmenter("es"), Untagged, Untagged)


def norm(stat="mtld", value=60, grade=3, genre="fiction", levels=GRADE_AGE_LEVELS):
    """The reading of a statistic by the norms of one stage"""
    norms = {"fiction": {1: {"mtld": (55, 86)}}}
    return describe_level_norm(stat, value, grade, norms, genre, levels=levels, messages=OWN)


class Style(StyleStats):
    messages = OWN


class Frequencies:
    min_ipm = 1.0

    def lookup(self, lemma):
        return None

    def ipm(self, lemma):
        return 0.0


class Lexical(LexicalStats):
    messages = OWN

    def analyze(self, source):
        return [LexicalWord(word, word, True) for word in source.split()]


class Checked(Lexical):
    freq_dict_class = Frequencies


class Phon(PhonStats):
    messages = OWN

    def syllabify(self, word):
        return [word]


class Syntax(SyntaxStats):
    messages = OWN


class Cohesion(CohesionStats):
    messages = OWN


class Morph(MorphStats):
    messages = OWN


class Lemmas(Syntax):
    requires_lemmas = True


PARSED = parsed(["Yes"], [0], ["ROOT"])
TAGGED_PARSE = parsed(["Yes"], [0], ["ROOT"], pos=["INTJ"])
TAGGED = parsed(["Yes"], pos=["INTJ"])


class Layers(HighlightedText):
    layers_desc: ClassVar[dict[str, str]] = {"all": "all", "parsed": "parsed", "bare": "bare"}
    layer_annotations: ClassVar[dict[str, tuple[str, ...]]] = {"parsed": ("deprel",), "bare": ()}
    messages = OWN

    def find(self, layer, words, sents, doc):
        if layer == "all":
            return [Highlight(0, len(self.text) + 1, layer)]
        return [Highlight(0, 1, "other")]


class OtherLayer(Layers):
    layers_desc: ClassVar[dict[str, str]] = {"bare": "bare"}
    layer_annotations: ClassVar[dict[str, tuple[str, ...]]] = {}

    def __init__(self, source):
        super().__init__(source, layers=["bare"])


def hooked(cls, **hooks):
    """A subclass with hooks that return what the core cannot use"""
    return type(f"Hooked{cls.__name__}", (cls,), hooks)


WORDS = TEXT.split()


# One case for every raise site of the classes, a key raised at several sites several times
@pytest.fixture(autouse=True)
def temporary(tmp_path, monkeypatch):
    """The directories of scratch inside the directory of the test, which pytest removes"""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


def scratch() -> Path:
    """A new empty directory"""
    return Path(tempfile.mkdtemp())


def zip_archive(members: dict[str, str], name: str = "data.zip") -> Path:
    """A ZIP archive with the files given, in a new directory"""
    path = scratch() / name
    with zipfile.ZipFile(path, "w") as archive:
        for member, text in members.items():
            archive.writestr(member, text)
    return path


def fetched(archive: Path, checksum: str) -> None:
    """The archive fetched by its file address into a new directory"""
    fetch_archive(archive.as_uri(), scratch() / archive.name, checksum, True, messages=OWN)


class Dictionary(FreqDict):
    name = "own"
    archive = "own_v1.zip"
    filename = "own.tsv"
    pos_tags = ("NOUN",)
    messages = OWN


class Works(Literature):
    genres = ("prose",)
    messages = OWN


def not_downloaded(first: int, last: int | None = None, command: str = "") -> None:
    """The lines of the error of a dataset that is not downloaded, next to its other version"""
    data_dir = scratch()
    (data_dir / "own_v2").mkdir()
    (data_dir / "own_v2" / Dictionary.filename).write_text("x")
    try:
        if command:
            hooked(Dictionary, default_dir=data_dir, command=command)().check_data()
        Dictionary(data_dir=data_dir).check_data()
    except DatasetNotFoundError as error:
        lines = str(error).split("\n")[first:last]
        raise DatasetNotFoundError("\n".join(lines)) from error


def cannot_replace() -> None:
    """The extracted directory of a fetched archive cannot take its place"""
    archive = zip_archive({"data/a.txt": "a"})
    with mock.patch.object(datasets, "_replace", side_effect=[None, OSError("busy")]):
        fetched(archive, sha256(archive))


def cut_download() -> None:
    """An answer shorter than its Content-Length"""

    class Answer(io.BytesIO):
        headers: ClassVar[dict[str, str]] = {"Content-Length": "10"}

    with (
        mock.patch.object(datasets, "DOWNLOAD_PAUSES", ()),
        mock.patch.object(datasets.urllib.request, "urlopen", return_value=Answer(b"abc")),
    ):
        download_file("https://example.com/a.zip", scratch(), messages=OWN)


def put_over(member: str, existing: str, directory: bool) -> None:
    """An archive of several roots whose member would replace a file or a directory"""
    archive = zip_archive({member: "x", "other.txt": "y"})
    target = scratch()
    if directory:
        (target / existing).mkdir()
    else:
        (target / existing).write_text("x")
    extract_archive(archive, extract_dir=target, messages=OWN)


def blocked_directory() -> Path:
    """A path under a file, which cannot be a directory"""
    blocker = scratch() / "file"
    blocker.write_text("x")
    return blocker / "sub"


def not_an_archive() -> Path:
    path = scratch() / "a.zip"
    path.write_text("x")
    return path


def cannot_extract() -> None:
    archive = zip_archive({"data/a.txt": "a"})
    with mock.patch.object(datasets, "_replace", side_effect=OSError("busy")):
        extract_archive(archive, messages=OWN)


def without_viz(plot, *args):
    """A plot with the messages of a library while matplotlib and graphviz are not installed"""
    with mock.patch.dict(sys.modules, {"matplotlib": None, "graphviz": None}):
        return plot(*args, messages=OWN)


CASES = [
    ("source_type", SourceTypeError, lambda: Stats(5)),
    ("no_words", SourceError, lambda: Stats("?!")),
    ("no_words", SourceError, lambda: Diversity([])),
    (
        "no_sentences",
        SourceError,
        lambda: Readability(TEXT, sents_extractor=SentsExtractor(min_len=1000)),
    ),
    ("sents_extractor_type", SourceTypeError, lambda: Stats(TEXT, sents_extractor=5)),
    ("words_extractor_type", SourceTypeError, lambda: Readability(TEXT, words_extractor=5)),
    ("complex_syl_factor", ParameterError, lambda: Stats(TEXT, complex_syl_factor=0)),
    ("long_word_letter_factor", ParameterError, lambda: Stats(TEXT, long_word_letter_factor=0)),
    ("preset_type", ParameterError, lambda: Readability(TEXT, preset=5)),
    ("unknown_preset", ParameterError, lambda: Readability(TEXT, preset="unknown")),
    ("basic_stats_type", SourceTypeError, lambda: Readability(OtherStats(TEXT))),
    ("basic_stats_type", SourceTypeError, lambda: Unadapted(OtherStats(TEXT))),
    ("basic_filter_nums", ParameterError, lambda: Readability(Stats(TEXT), filter_nums=True)),
    ("basic_filter_nums", ParameterError, lambda: Unadapted(Stats(TEXT), filter_nums=True)),
    ("no_basic_stats_class", SourceTypeError, lambda: BareUnadapted(TEXT)),
    (
        "no_sentences",
        SourceError,
        lambda: Unadapted(TEXT, sents_extractor=SentsExtractor(min_len=1000)),
    ),
    ("sents_extractor_type", SourceTypeError, lambda: Unadapted(TEXT, sents_extractor=5)),
    ("no_basic_stats_class", SourceTypeError, lambda: Bare(TEXT)),
    ("not_grade_formula", ParameterError, lambda: Readability(TEXT).describe_grade("lix")),
    ("no_scale", ParameterError, lambda: Readability(TEXT).describe_level("smog_index")),
    ("unknown_stat", UnknownStatError, lambda: Stats(TEXT).describe("unknown")),
    ("unknown_stat", UnknownStatError, lambda: Readability(TEXT).describe("unknown")),
    ("unknown_stat", UnknownStatError, lambda: Diversity(WORDS).windowed("unknown")),
    ("unknown_norm", ParameterError, lambda: Readability(TEXT).reading_time_by_norm("unknown")),
    ("reading_speed", ParameterError, lambda: Readability(TEXT).reading_time_by_speed(0)),
    ("window_len", ParameterError, lambda: Diversity(WORDS, mattr_window_len=0)),
    ("window_len", ParameterError, lambda: Diversity(WORDS).windowed("ttr", window_len=0)),
    (
        "window_step",
        ParameterError,
        lambda: Diversity(WORDS).windowed("ttr", window_len=2, step=0),
    ),
    ("window_metric", SourceTypeError, lambda: calc_windowed(WORDS, 5, messages=OWN)),
    (
        "confidence",
        ParameterError,
        lambda: Diversity(WORDS).windowed("ttr", window_len=2, step=1, confidence=2.0),
    ),
    ("mtld_threshold", ParameterError, lambda: Diversity(WORDS, mtld_threshold=2.0)),
    ("mtld_min_len", ParameterError, lambda: Diversity(WORDS, mtld_min_len=-1)),
    ("hdd_sample_size", ParameterError, lambda: Diversity(WORDS, hdd_sample_size=0)),
    ("log_base", ParameterError, lambda: Diversity(WORDS, log_base=1.0)),
    ("sent_len_bounds", ParameterError, lambda: Sents(min_len=-1)),
    ("sent_len_order", ParameterError, lambda: Sents(min_len=5, max_len=2)),
    ("word_len_bounds", ParameterError, lambda: Words(max_len=-1)),
    ("word_len_order", ParameterError, lambda: Words(min_len=5, max_len=2)),
    ("ngram_range", ParameterError, lambda: Words(ngram_range=(1,))),
    ("ngram_lower", ParameterError, lambda: Words(ngram_range=(0, 1))),
    ("ngram_order", ParameterError, lambda: Words(ngram_range=(2, 1))),
    ("ngram_len", ParameterError, lambda: CharNgrams(n=0)),
    ("top_words", ParameterError, lambda: Words().get_most_common(top_n=0)),
    ("top_ngrams", ParameterError, lambda: CharNgrams().get_most_common(top_n=0)),
    ("text_type", SourceTypeError, lambda: Sents().extract(5)),
    ("text_type", SourceTypeError, lambda: Words().extract(5)),
    ("text_type", SourceTypeError, lambda: CharNgrams().extract(5)),
    ("tokenizer", SourceTypeError, lambda: Words(tokenizer=5).extract(TEXT)),
    ("tokenizer_iterable", SourceTypeError, lambda: Words(tokenizer=len).extract(TEXT)),
    (
        "tokenizer_strings",
        SourceTypeError,
        lambda: Words(tokenizer=lambda text: [1]).extract(TEXT),
    ),
    ("connector_dict", SourceTypeError, lambda: Matcher(["and"])),
    ("connector_entry", SourceTypeError, lambda: Matcher({"and": "additive"})),
    ("connectors_line", DataFileError, lambda: read_connectors(__file__, messages=OWN)),
    ("connector_words", SourceTypeError, lambda: Matcher({}).find("and")),
    ("connector_sent_index", ParameterError, lambda: Matcher({}).find(["and"], sent_index=1.5)),
    ("connector_pos_list", SourceTypeError, lambda: Matcher({}).find(["and"], pos="CCONJ")),
    ("connector_breaks_type", SourceTypeError, lambda: Matcher({}).find(["a", "b"], breaks=1)),
    ("connector_blocked_type", ParameterError, lambda: Matcher({}).find(["a"], blocked=[0.5])),
    ("connector_pos_type", SourceTypeError, lambda: Matcher({}).find(["and"], pos=[1])),
    ("connector_class", ParameterError, lambda: Matcher({"and": ("other", "primary")})),
    (
        "hook_string",
        SourceTypeError,
        lambda: hooked(Matcher, normalize=lambda self, word: None)(
            {"and": ("additive", "primary")}
        ),
    ),
    (
        "matcher_class",
        ParameterError,
        lambda: type("Bad", (Cohesion,), {"connector_matcher_class": dict}),
    ),
    ("connector_pos", ParameterError, lambda: Matcher({}).find(["and"], pos=[])),
    ("connector_breaks", ParameterError, lambda: Matcher({}).find(["a", "b"], breaks={2})),
    ("connector_breaks_short", ParameterError, lambda: Matcher({}).find(["a"], breaks={1})),
    ("connector_blocked", ParameterError, lambda: Matcher({}).find(["a"], blocked={1})),
    ("connector_blocked_empty", ParameterError, lambda: Matcher({}).find([], blocked={0})),
    ("connector_type", SourceTypeError, lambda: Matcher({}).is_subordinator("and")),
    ("text_type", SourceTypeError, lambda: split_windows(5, messages=OWN)),
    ("window_len", ParameterError, lambda: split_windows(TEXT, window=0, messages=OWN)),
    (
        "min_words",
        ParameterError,
        lambda: split_windows(TEXT, window=5, min_words=0, messages=OWN),
    ),
    (
        "min_words_window",
        ParameterError,
        lambda: split_windows(TEXT, window=5, min_words=6, messages=OWN),
    ),
    ("sentence_lengths", SourceTypeError, lambda: sentence_rhythm([1.5], messages=OWN)),
    ("negative_lengths", SourceError, lambda: sentence_rhythm([-1], messages=OWN)),
    ("top_n", ParameterError, lambda: Style(TEXT, top_n=0)),
    ("freq_dict_type", SourceTypeError, lambda: Checked(TEXT, freq_dict={})),
    ("no_freq_dict_class", SourceTypeError, lambda: Lexical(TEXT)),
    (
        "bands_type",
        ParameterError,
        lambda: Lexical(TEXT, freq_dict=Frequencies()).band_coverage(bands=5),
    ),
    (
        "band_bound",
        ParameterError,
        lambda: Lexical(TEXT, freq_dict=Frequencies()).band_coverage(bands=[0]),
    ),
    ("phon_window_len", ParameterError, lambda: Phon(TEXT, window_len=1)),
    ("source_type", SourceTypeError, lambda: Phon(5)),
    ("source_type", SourceTypeError, lambda: Style(5)),
    ("source_type", SourceTypeError, lambda: Syntax(5)),
    ("no_parse", SourceError, lambda: Syntax(parsed(["Yes"]))),
    ("no_pos", SourceError, lambda: Syntax(PARSED)),
    ("no_lemmas", SourceError, lambda: Lemmas(TAGGED_PARSE)),
    ("source_type", SourceTypeError, lambda: Cohesion(5)),
    ("source_type", SourceTypeError, lambda: Morph(5)),
    ("no_pos", SourceError, lambda: Morph(PARSED)),
    ("unknown_stat", UnknownStatError, lambda: Morph(TAGGED).get_stats("cases")),
    ("no_words", SourceError, lambda: Morph(parsed(["."], pos=["PUNCT"]))),
    (
        "hook_morph_words",
        SourceTypeError,
        lambda: hooked(Morph, analyze=lambda self, source: ["Yes"])(PARSED),
    ),
    ("morph_features", ParameterError, lambda: type("Bad", (Morph,), {"feature_names": ["case"]})),
    (
        "morph_markers",
        SourceTypeError,
        lambda: type("Markers", (Morph,), {"markers_desc": {"p_past": "Past"}})(
            TAGGED
        ).print_markers(),
    ),
    (
        "morph_stats_desc",
        ParameterError,
        lambda: type("Bad", (Morph,), {"feature_names": {"case": "Case"}}),
    ),
    (
        "morph_values_desc",
        ParameterError,
        lambda: type("Bad", (Morph,), {"values_desc": [5]}),
    ),
    (
        "hook_document",
        SourceTypeError,
        lambda: hooked(Stats, parse=lambda self, source: "Yes")(TEXT),
    ),
    (
        "hook_document",
        SourceTypeError,
        lambda: hooked(Style, parse=lambda self, source: "Yes")(TEXT),
    ),
    (
        "hook_document",
        SourceTypeError,
        lambda: hooked(Phon, parse=lambda self, source: "Yes")(TEXT),
    ),
    (
        "hook_document",
        SourceTypeError,
        lambda: hooked(Syntax, parse=lambda self, source: "Yes")(PARSED),
    ),
    (
        "hook_lexical_words",
        SourceTypeError,
        lambda: hooked(Lexical, analyze=lambda self, source: ["a"])(TEXT, freq_dict=Frequencies()),
    ),
    (
        "hook_cohesion_words",
        SourceTypeError,
        lambda: hooked(Cohesion, analyze=lambda self, s: [["a"]])(PARSED),
    ),
    (
        "hook_lexical_words",
        SourceTypeError,
        lambda: hooked(Lexical, analyze=lambda self, s: None)(TEXT, freq_dict=Frequencies()),
    ),
    (
        "hook_cohesion_words",
        SourceTypeError,
        lambda: hooked(Cohesion, analyze=lambda self, s: None)(PARSED),
    ),
    (
        "hook_cohesion_words",
        SourceTypeError,
        lambda: hooked(Cohesion, analyze=lambda self, s: [5])(PARSED),
    ),
    (
        "hook_words",
        SourceTypeError,
        lambda: hooked(Phon, syllabify=lambda self, word: None)(TEXT),
    ),
    ("hook_words", SourceTypeError, lambda: hooked(Phon, doc_words=lambda self, d: [5])(TEXT)),
    ("hook_words", SourceTypeError, lambda: hooked(Stats, doc_words=lambda self, d: "a")(TEXT)),
    ("hook_words", SourceTypeError, lambda: hooked(Style, doc_words=lambda self, d: 5)(TEXT)),
    (
        "hook_flags",
        SourceTypeError,
        lambda: hooked(Style, doc_flags=lambda self, d: 5)(TEXT).water,
    ),
    (
        "hook_flags_check",
        SourceTypeError,
        lambda: hooked(Style, doc_flags=lambda self, d: WordFlags(water=(True,)))(TEXT).water,
    ),
    (
        "hook_word_pairs",
        SourceTypeError,
        lambda: hooked(Syntax, find_split_predicates=lambda self, words: ["ab"])(TAGGED_PARSE),
    ),
    (
        "hook_sounds",
        SourceTypeError,
        lambda: hooked(Phon, transcribe=lambda self, word: None)(TEXT),
    ),
    (
        "fragment_outside",
        ParameterError,
        lambda: hooked(Layers, find=lambda self, *args: [Highlight("0", "1", "all")])(
            TEXT, layers=["all"]
        ),
    ),
    (
        "hook_highlights",
        SourceTypeError,
        lambda: hooked(Layers, find=lambda self, *args: None)(TEXT, layers=["all"]),
    ),
    (
        "hook_highlights",
        SourceTypeError,
        lambda: hooked(Layers, find=lambda self, *args: [5])(TEXT, layers=["all"]),
    ),
    ("source_type", SourceTypeError, lambda: Layers(5)),
    ("no_words", SourceError, lambda: Layers("?!")),
    ("layers_type", ParameterError, lambda: Layers(TEXT, layers=5)),
    ("unknown_layer", ParameterError, lambda: Layers(TEXT, layers=["rhymes"])),
    ("layer_annotations", ParameterError, lambda: Layers(TEXT, layers=["parsed"])),
    ("fragment_outside", ParameterError, lambda: Layers(TEXT, layers=["all"])),
    ("fragment_layer", ParameterError, lambda: OtherLayer(TEXT)),
    ("hook_document", SourceTypeError, lambda: hooked(Layers, parse=lambda self, s: s)(TEXT)),
    (
        "annotations",
        ParameterError,
        lambda: type("Columns", (MorphStats,), {"annotations": ("upos"), "messages": OWN}),
    ),
    (
        "layer_columns",
        ParameterError,
        lambda: type("Columns", (Layers,), {"layer_annotations": {"parsed": ("DEP",)}}),
    ),
    ("layer_unavailable", ParameterError, lambda: Layers._refuse("bare")),
    (
        "long_sent_word_factor",
        ParameterError,
        lambda: check_highlight_params(0, 1, 0.5, messages=OWN),
    ),
    (
        "complex_syl_factor",
        ParameterError,
        lambda: check_highlight_params(1, 0, 0.5, messages=OWN),
    ),
    (
        "alliteration_threshold",
        ParameterError,
        lambda: check_highlight_params(1, 1, 0, messages=OWN),
    ),
    ("bool_param", ParameterError, lambda: Cohesion(PARSED, blank_lines=1)),
    ("bool_param", ParameterError, lambda: Words(filter_punct=1)),
    ("integer_param", ParameterError, lambda: Words(min_len=1.5)),
    ("integer_param", ParameterError, lambda: Stats(TEXT).count_words_by_letters("5")),
    ("number_param", ParameterError, lambda: Readability(TEXT).reading_ease_to_grade("5")),
    ("words_param", SourceTypeError, lambda: Diversity("some text")),
    ("words_param", SourceTypeError, lambda: Words(stopwords="the")),
    ("words_param", SourceTypeError, lambda: Style(TEXT).keyword_density(5)),
    ("negative_words", ParameterError, lambda: calc_reading_time(-1, messages=OWN)),
    (
        "mark_length",
        ParameterError,
        lambda: split_windows(TEXT, closing_marks=["--"], messages=OWN),
    ),
    (
        "hook_bounds",
        SourceTypeError,
        lambda: to_document(TEXT, tokenize=lambda text: 5, messages=OWN),
    ),
    (
        "document_tokens",
        SourceTypeError,
        lambda: to_document("a\n\nb", tokenize=lambda text: [(0, 4, "a\n\nb")], messages=OWN),
    ),
    ("sents_extractor_type", SourceTypeError, lambda: Cohesion(PARSED, sents_extractor="x")),
    ("no_pos", SourceError, lambda: Cohesion(PARSED)),
    ("no_lemmas", SourceError, lambda: Cohesion(parsed(["Yes"], pos=["INTJ"]))),
    (
        "no_words",
        SourceError,
        lambda: Cohesion(parsed(["."], pos=["PUNCT"], lemmas=["."])),
    ),
    (
        "temporal_features",
        ParameterError,
        lambda: type("Bad", (Cohesion,), {"temporal_features": ("voice",)}),
    ),
    (
        "no_words",
        SourceError,
        lambda: Syntax(parsed(["."], [0], ["ROOT"], pos=["PUNCT"])),
    ),
    (
        "phon_classes",
        ParameterError,
        lambda: type("Bad", (Phon,), {"vowels": frozenset("a"), "skipped": frozenset("a")}),
    ),
    # The corpus functions take the messages of a library as a parameter
    ("callable_param", SourceTypeError, lambda: kwic(TEXT, "cat", fold=5, messages=OWN)),
    ("callable_param", SourceTypeError, lambda: kwic(TEXT, "cat", tokenize=5, messages=OWN)),
    (
        "hook_bounds",
        SourceTypeError,
        lambda: split_windows(TEXT, tokenize=str.split, messages=OWN),
    ),
    ("negative_param", ParameterError, lambda: kwic(TEXT, "cat", window=-1, messages=OWN)),
    ("positive_param", ParameterError, lambda: format_kwic([], width=0, messages=OWN)),
    ("keyword_type", SourceTypeError, lambda: kwic(TEXT, 5, messages=OWN)),
    ("no_keyword", ParameterError, lambda: kwic(TEXT, "?!", messages=OWN)),
    ("concordances_type", SourceTypeError, lambda: format_kwic("x", messages=OWN)),
    ("counts_type", SourceTypeError, lambda: check_counts([("a", 1)], messages=OWN)),
    ("counts_words", SourceTypeError, lambda: check_counts({1: 2}, messages=OWN)),
    ("frequency_type", SourceTypeError, lambda: check_counts({"a": "2"}, messages=OWN)),
    ("frequency_value", SourceError, lambda: check_counts({"a": -1}, messages=OWN)),
    (
        "association_measure",
        ParameterError,
        lambda: collocations(WORDS, measure="x", messages=OWN),
    ),
    ("node_type", SourceTypeError, lambda: collocations(WORDS, node=5, messages=OWN)),
    (
        "collocation_side",
        ParameterError,
        lambda: collocations(WORDS, node="cat", side="up", messages=OWN),
    ),
    ("side_node", ParameterError, lambda: collocations(WORDS, side="left", messages=OWN)),
    ("word_type", SourceTypeError, lambda: dispersion(WORDS, word=5, messages=OWN)),
    ("parts_number", ParameterError, lambda: dispersion(WORDS, parts=1, messages=OWN)),
    ("parts_type", ParameterError, lambda: dispersion(WORDS, parts="x", messages=OWN)),
    ("parts_sizes", ParameterError, lambda: dispersion(WORDS, parts=[1, 1], messages=OWN)),
    ("keyness_measure", ParameterError, lambda: keyness(WORDS, WORDS, measure="x", messages=OWN)),
    (
        "reference_ngrams",
        ParameterError,
        lambda: keyness(WORDS, FrequencyReference({"a": 1.0}, 10.0), n=2, messages=OWN),
    ),
    ("ngram_frequencies", ParameterError, lambda: keyness({"a": 1}, WORDS, n=2, messages=OWN)),
    (
        "no_kept_words",
        SourceError,
        lambda: keyness(
            WORDS, FrequencyReference({"a": 1.0}, 10.0, keep=lambda word: False), messages=OWN
        ),
    ),
    ("short_texts", SourceError, lambda: keyness([["a"]], [["a", "b"]], n=2, messages=OWN)),
    (
        "reference_counts",
        SourceTypeError,
        lambda: keyness(WORDS, FrequencyReference([1], 10.0), messages=OWN),
    ),
    ("target_counts", SourceTypeError, lambda: keyness({"a": 1.5}, WORDS, messages=OWN)),
    ("corpus_type", SourceTypeError, lambda: frequency_table([1], messages=OWN)),
    ("text_words", SourceTypeError, lambda: frequency_table({"a": "x"}, messages=OWN)),
    ("corpus_texts", SourceError, lambda: frequency_table({}, messages=OWN)),
    ("corpus_empty_text", SourceError, lambda: frequency_table({"a": []}, messages=OWN)),
    ("culling_share", ParameterError, lambda: frequency_table(UNITS, culling=2, messages=OWN)),
    ("culled_units", SourceError, lambda: frequency_table(UNITS, culling=1, messages=OWN)),
    ("delta_variant", ParameterError, lambda: delta(UNITS, variant="x", messages=OWN)),
    ("delta_texts", SourceError, lambda: delta(UNITS, messages=OWN)),
    ("scaling_texts", SourceError, lambda: delta_profiles(UNITS, UNITS, messages=OWN)),
    (
        "step_window",
        ParameterError,
        lambda: rolling_delta(LONG, TEN, window=5, step=6, messages=OWN),
    ),
    (
        "rolling_texts",
        SourceError,
        lambda: rolling_delta({"A": TEN}, TEN, window=5, step=1, messages=OWN),
    ),
    (
        "corpus_short_text",
        SourceError,
        lambda: rolling_delta({"A": TEN[:3], "B": TEN[:3]}, TEN, window=5, step=1, messages=OWN),
    ),
    (
        "short_text",
        SourceError,
        lambda: rolling_delta(LONG, TEN[:3], window=5, step=1, messages=OWN),
    ),
    (
        "scaling_windows",
        SourceError,
        lambda: rolling_delta({"A": TEN[:5], "B": TEN[:5]}, TEN, window=5, step=5, messages=OWN),
    ),
    ("corpora_type", SourceTypeError, lambda: zeta_segments([1], ["a"], ["b"], messages=OWN)),
    ("no_corpora", SourceError, lambda: zeta_segments({}, ["a"], ["b"], messages=OWN)),
    ("param_words", SourceError, lambda: zeta_segments({"c": ["a"]}, [], ["b"], messages=OWN)),
    ("corpus_words", SourceError, lambda: zeta_segments({"c": []}, ["a"], ["b"], messages=OWN)),
    ("features_type", SourceTypeError, lambda: compare_features([1], [1], messages=OWN)),
    ("frequency_table_type", SourceTypeError, lambda: z_scores({"a": ["b"]}, messages=OWN)),
    (
        "feature_names",
        SourceTypeError,
        lambda: compare_features(
            pd.DataFrame([[1, 2]], columns=["a", "a"]), FEATURES, messages=OWN
        ),
    ),
    (
        "feature_numeric",
        SourceTypeError,
        lambda: compare_features(pd.DataFrame({"a": ["x"]}), FEATURES, messages=OWN),
    ),
    (
        "feature_values",
        SourceTypeError,
        lambda: corpus_features([TEXT], len, window=2, messages=OWN),
    ),
    ("corpus_text", SourceTypeError, lambda: corpus_features([[TEXT]], len, messages=OWN)),
    ("no_window", SourceError, lambda: corpus_features([TEXT], len, messages=OWN)),
    ("corpus_error", SourceError, lambda: compare_corpora([TEXT], [], len, messages=OWN)),
    (
        "corpus_labels",
        ParameterError,
        lambda: check_comparison_params(labels=("A", "A"), messages=OWN),
    ),
    ("values_type", SourceTypeError, lambda: holm_correction(["a"], messages=OWN)),
    (
        "texts_type",
        SourceTypeError,
        lambda: bootstrap_median_diff([1], [1], texts_a="a", messages=OWN),
    ),
    (
        "texts_values",
        ParameterError,
        lambda: bootstrap_median_diff([1, 2], [1], texts_a=["a"], messages=OWN),
    ),
    (
        "texts_labels",
        SourceTypeError,
        lambda: bootstrap_median_diff([1, 2], [1], texts_a=["a", 1], messages=OWN),
    ),
    ("p_values", SourceError, lambda: holm_correction([2.0], messages=OWN)),
    (
        "words_texts",
        SourceTypeError,
        lambda: keyness(["the cat sleeps", "the dog barks"], WORDS, messages=OWN),
    ),
    (
        "part_bounds",
        ParameterError,
        lambda: document_part(to_document(TEXT), 5, 2, messages=OWN),
    ),
    (
        "document_type",
        SourceTypeError,
        lambda: document_part(TEXT, 0, 2, messages=OWN),
    ),
    ("tree_document_type", SourceTypeError, lambda: get_tree(TEXT, messages=OWN)),
    ("tree_word_type", SourceTypeError, lambda: base_dep("cat", messages=OWN)),
    ("list_param", SourceTypeError, lambda: count_words_by_spans("01", [], messages=OWN)),
    ("item_list", SourceTypeError, lambda: calc_edit_distance(["ab", "c"], messages=OWN)),
    ("item_words", SourceTypeError, lambda: count_given([[1]], messages=OWN)),
    ("hashable_items", SourceTypeError, lambda: calc_edit_distance([[[1]]], messages=OWN)),
    (
        "hook_spans",
        SourceTypeError,
        lambda: list(iter_part_sents(lambda text: 5, TEXT, messages=OWN)),
    ),
    ("empty_conjunction", ParameterError, lambda: dash_pattern(conjunctions=[""], messages=OWN)),
    ("marks_type", SourceTypeError, lambda: count_punctuations(TEXT, marks=5, messages=OWN)),
    (
        "dash_pattern_type",
        SourceTypeError,
        lambda: count_punctuations(TEXT, dash_pattern="-", messages=OWN),
    ),
    (
        "punctuation_mark",
        ParameterError,
        lambda: count_punctuations(TEXT, marks={"..": "ellipsis"}, messages=OWN),
    ),
    (
        "punctuation_type",
        ParameterError,
        lambda: count_punctuations(TEXT, marks={".": "dot"}, messages=OWN),
    ),
    ("scale_type", ParameterError, lambda: scale_level(1, [1, 2], messages=OWN)),
    ("empty_scale", ParameterError, lambda: scale_level(1, [], messages=OWN)),
    ("scale_order", ParameterError, lambda: scale_level(1, [(0, "a"), (1, "b")], messages=OWN)),
    ("levels_type", ParameterError, lambda: grade_to_age(5, levels=[(1, 5)], messages=OWN)),
    (
        "levels_strings",
        ParameterError,
        lambda: grade_to_age(5, levels=[(1, 5, 1, "a")], messages=OWN),
    ),
    (
        "levels_order",
        ParameterError,
        lambda: grade_to_age(5, levels=[(6, 8, "b", "c"), (1, 5, "a", "b")], messages=OWN),
    ),
    ("above_level", ParameterError, lambda: grade_to_age(5, above="x", messages=OWN)),
    ("no_grades", ParameterError, lambda: calc_consensus_grade([], messages=OWN)),
    ("unknown_genre", ParameterError, lambda: norm(genre="drama")),
    ("unknown_stat", UnknownStatError, lambda: norm(stat="mean")),
    ("number_param", ParameterError, lambda: norm(value="60")),
    ("number_param", ParameterError, lambda: norm(grade="3")),
    ("levels_order", ParameterError, lambda: norm(levels=[(6, 8, "b", "c"), (1, 5, "a", "b")])),
    ("no_pos", SourceError, lambda: hooked(Style, language=UNTAGGED)(TEXT).nouns()),
    (
        "burstiness_min_freq",
        ParameterError,
        lambda: calc_burstiness(WORDS, min_freq=1, messages=OWN),
    ),
    ("flags_size", ParameterError, lambda: calc_water(WORDS, flags=[True], messages=OWN)),
    ("flags_type", SourceTypeError, lambda: calc_water(WORDS, flags=["x"] * 5, messages=OWN)),
    ("min_ipm", ParameterError, lambda: calc_surprisal(WORDS, Unfloored(), messages=OWN)),
    ("monosyllable_words", ParameterError, lambda: calc_forcast(5, 2, messages=OWN)),
    (
        "wiener_variant",
        ParameterError,
        lambda: calc_wiener_sachtextformel(1, 1, 1, 10, 1, variant=5, messages=OWN),
    ),
    (
        "part_no_sentences",
        SourceError,
        lambda: document_part(to_document("  " + TEXT), 0, 1, messages=OWN),
    ),
    ("parts_kind", ParameterError, lambda: Stats.by_parts(TEXT, kind="words")),
    ("no_part_kinds", ParameterError, lambda: Diversity.by_parts(TEXT)),
    ("stats_objects", SourceTypeError, lambda: stats_dataframe([5], messages=OWN)),
    (
        "reference_keys",
        SourceTypeError,
        lambda: keyness(
            WORDS, FrequencyReference({"cat": 1.0}, 10.0, keys=lambda words: ()), messages=OWN
        ),
    ),
    (
        "archive_extension",
        ParameterError,
        lambda: fetch_archive("https://example.com/a", scratch() / "a", "0", True, messages=OWN),
    ),
    ("checksum", DownloadError, lambda: fetched(zip_archive({"data/a.txt": "a"}), "0" * 64)),
    ("replace_directory", DataFileError, cannot_replace),
    ("filter_value", ParameterError, lambda: substring_filter("author", 5, messages=OWN)),
    ("text_len_order", ParameterError, lambda: length_filters(5, 2, messages=OWN)),
    ("year_order", ParameterError, lambda: year_filters(1900, 1800, messages=OWN)),
    ("unknown_pos", ParameterError, lambda: list(Dictionary(data_dir=".").get_records(pos="X"))),
    (
        "unknown_genre",
        ParameterError,
        lambda: list(Works(data_dir=".").get_records(genre="novel")),
    ),
    ("no_dataset", DatasetNotFoundError, lambda: not_downloaded(0, 1)),
    ("dataset_versions", DatasetNotFoundError, lambda: not_downloaded(1, 2)),
    ("dataset_download", DatasetNotFoundError, lambda: not_downloaded(2)),
    ("dataset_command", DatasetNotFoundError, lambda: not_downloaded(2, command="own download")),
    ("path_type", SourceTypeError, lambda: to_path(5, messages=OWN)),
    (
        "create_directory",
        DownloadError,
        lambda: download_file("https://example.com/a.zip", blocked_directory(), messages=OWN),
    ),
    (
        "no_file_name",
        DownloadError,
        lambda: download_file("https://example.com/", scratch(), messages=OWN),
    ),
    (
        "file_name",
        DownloadError,
        lambda: download_file("https://example.com/a", scratch(), filename="../a", messages=OWN),
    ),
    (
        "download_file",
        DownloadError,
        lambda: download_file((scratch() / "a.zip").as_uri(), scratch(), messages=OWN),
    ),
    ("download_file", DownloadError, lambda: fetched(scratch() / "a.zip", "0" * 64)),
    ("download_length", DownloadError, cut_download),
    ("no_archive", DataFileError, lambda: extract_archive(scratch() / "a.zip", messages=OWN)),
    ("not_archive", DataFileError, lambda: extract_archive(not_an_archive(), messages=OWN)),
    ("not_archive", DataFileError, lambda: fetched(path := not_an_archive(), sha256(path))),
    ("extract_archive", DataFileError, cannot_extract),
    ("empty_archive", DataFileError, lambda: extract_archive(zip_archive({}), messages=OWN)),
    (
        "archive_paths",
        DataFileError,
        lambda: extract_archive(zip_archive({"../a.txt": "a"}), messages=OWN),
    ),
    ("archive_directory", DataFileError, lambda: put_over("a/b.txt", "a", directory=False)),
    ("archive_file", DataFileError, lambda: put_over("a.txt", "a.txt", directory=True)),
    (
        "archive_itself",
        DataFileError,
        lambda: extract_archive(zip_archive({"data/a.txt": "a"}, name="data"), messages=OWN),
    ),
    ("bool_param", ParameterError, lambda: OwnReport(TEXT, skip_errors="yes")),
    ("report_stats_classes", ParameterError, lambda: OwnReport(TEXT, stats_classes=("basic",))),
    ("report_stats_classes", ParameterError, lambda: OwnReport(TEXT, stats_classes={"x": int})),
    # The visualizers take the messages of a library as a parameter as well
    ("axes_type", ParameterError, lambda: heaps_plot(WORDS, ax="x", messages=OWN)),
    ("viz_package", MissingDependencyError, lambda: without_viz(heaps_plot, WORDS)),
    ("keywords_type", SourceTypeError, lambda: keyness_plot(None, messages=OWN)),
    ("legend_labels", ParameterError, lambda: keyness_plot([], labels=("a",), messages=OWN)),
    ("labels_type", ParameterError, lambda: heaps_plot(WORDS, labels=["X"], messages=OWN)),
    ("unknown_labels", ParameterError, lambda: heaps_plot(WORDS, labels={"x": "X"}, messages=OWN)),
    (
        "labels_strings",
        ParameterError,
        lambda: heaps_plot(WORDS, labels={"title": 1}, messages=OWN),
    ),
    (
        "label_format",
        ParameterError,
        lambda: heaps_plot(WORDS, labels={"fit": "{k"}, messages=OWN),
    ),
    (
        "label_fields",
        ParameterError,
        lambda: heaps_plot(WORDS, labels={"fit": "{x}"}, messages=OWN),
    ),
    (
        "label_values",
        ParameterError,
        lambda: heaps_plot(WORDS, labels={"fit": "{k:s}"}, messages=OWN),
    ),
    ("keyword_field", ParameterError, lambda: keyness_plot([], field="x", messages=OWN)),
    (
        "undefined_measure",
        SourceError,
        lambda: keyness_plot(
            [Keyword("a", 1, 0, 1.0, 0.0, 1.0, 0.5, 1.0, float("nan"))], messages=OWN
        ),
    ),
    ("collocations_type", SourceTypeError, lambda: collocation_network(None, messages=OWN)),
    ("no_collocations", SourceError, lambda: collocation_network([], messages=OWN)),
    ("drawing_area", ParameterError, lambda: fingerprinting([["a"]], x_size=25, messages=OWN)),
    ("unknown_cmap", ParameterError, lambda: fingerprinting([["a"]], cmap="x", messages=OWN)),
    ("no_lines", SourceError, lambda: rhythm_plot([], "C", messages=OWN)),
    ("stressed_syllable", ParameterError, lambda: rhythm_plot(["cC"], "CC", messages=OWN)),
    ("context_size", ParameterError, lambda: wordtree([["a", "b"]], "a", max_n=1, messages=OWN)),
    ("keyword_context", SourceError, lambda: wordtree([["a"]], "a", messages=OWN)),
    ("heaps_words", SourceError, lambda: heaps_plot(["a"], messages=OWN)),
    (
        "linkage_method",
        ParameterError,
        lambda: dendrogram_plot(DISTANCES, method="x", messages=OWN),
    ),
    ("distances_type", SourceTypeError, lambda: mds_plot([[0.0]], messages=OWN)),
    ("distances_type", SourceTypeError, lambda: rolling_delta_plot([[0.0]], messages=OWN)),
    ("distances_square", SourceError, lambda: mds_plot(DISTANCES.iloc[:1, :1], messages=OWN)),
    (
        "distances_names",
        SourceError,
        lambda: mds_plot(DISTANCES.rename(columns={"C": "D"}), messages=OWN),
    ),
    (
        "distances_numbers",
        SourceTypeError,
        lambda: mds_plot(DISTANCES.astype(object).replace({3.0: "far"}), messages=OWN),
    ),
    (
        "distances_finite",
        SourceError,
        lambda: mds_plot(DISTANCES.replace(3.0, float("inf")), messages=OWN),
    ),
    (
        "distances_finite",
        SourceError,
        lambda: rolling_delta_plot(pd.DataFrame({"A": [float("inf")]}), messages=OWN),
    ),
    (
        "distances_symmetric",
        SourceError,
        lambda: mds_plot(DISTANCES.assign(A=[0.0, 1.0, 4.0]), messages=OWN),
    ),
    ("distances_diagonal", SourceError, lambda: mds_plot(DISTANCES + 1, messages=OWN)),
    ("pca_texts", SourceError, lambda: pca_plot(UNITS, messages=OWN)),
    (
        "max_bins",
        ParameterError,
        lambda: delta_histogram_plot(DISTANCES, {}, bins=1001, messages=OWN),
    ),
    ("authors_type", SourceTypeError, lambda: delta_histogram_plot(DISTANCES, [], messages=OWN)),
    ("no_authors", SourceError, lambda: delta_histogram_plot(DISTANCES, {}, messages=OWN)),
    (
        "same_author",
        SourceError,
        lambda: delta_histogram_plot(DISTANCES, {"A": "x", "B": "y", "C": "z"}, messages=OWN),
    ),
    (
        "different_authors",
        SourceError,
        lambda: delta_histogram_plot(DISTANCES, dict.fromkeys("ABC", "x"), messages=OWN),
    ),
    ("rolling_empty", SourceError, lambda: rolling_delta_plot(pd.DataFrame(), messages=OWN)),
    (
        "rolling_numbers",
        SourceTypeError,
        lambda: rolling_delta_plot(pd.DataFrame({"A": ["x"]}), messages=OWN),
    ),
    (
        "window_positions",
        SourceError,
        lambda: rolling_delta_plot(pd.DataFrame({"A": [1.0]}, index=[float("nan")]), messages=OWN),
    ),
    ("segments_type", SourceTypeError, lambda: zeta_scatter_plot([1], messages=OWN)),
    (
        "segments_columns",
        SourceError,
        lambda: zeta_scatter_plot(SEGMENTS[["corpus"]], messages=OWN),
    ),
    (
        "segments_repeated",
        SourceError,
        lambda: zeta_scatter_plot(
            pd.concat([SEGMENTS, SEGMENTS[["avoided"]]], axis=1), messages=OWN
        ),
    ),
    ("no_segments", SourceError, lambda: zeta_scatter_plot(SEGMENTS.iloc[:0], messages=OWN)),
    (
        "shares_type",
        SourceTypeError,
        lambda: zeta_scatter_plot(SEGMENTS.assign(avoided="x"), messages=OWN),
    ),
    (
        "shares_finite",
        SourceError,
        lambda: zeta_scatter_plot(SEGMENTS.assign(avoided=float("nan")), messages=OWN),
    ),
    ("counter_type", SourceTypeError, lambda: zipf({"a": 1}, messages=OWN)),
    ("no_words", SourceError, lambda: zipf(Counter(), messages=OWN)),
    (
        "consonant_type",
        SourceTypeError,
        lambda: calc_alliteration_runs(["a"], {1: 0.1}, messages=OWN),
    ),
    (
        "consonant_frequency",
        SourceError,
        lambda: find_alliteration([], None, {"c": 2}, messages=OWN),
    ),
    ("long_sent_word_factor", ParameterError, lambda: find_long_sents([], 0, messages=OWN)),
]


# Functions whose messages are the subject of their check or the axes and the dependency of a
# plot, the decorators, the helpers of the highlighting that take the units the core builds
# itself, and the functions of the norms, which take the table of a library
TAKE_NO_DATA = {
    "check_messages",
    "source_type_error",
    "check_axes",
    "check_viz",
    "find_long_sents",
    "find_connector_highlights",
    "find_split_predicate_highlights",
    "level_norms",
    "describe_level_norm",
    "takes_word",
    "takes_words",
}


def functions_with_messages():
    """Public functions of the core with the keyword messages and a positional argument"""
    found = {}
    for info in pkgutil.walk_packages(anyts.__path__, "anyts."):
        module = importlib.import_module(info.name)
        for name, value in vars(module).items():
            if (
                inspect.isfunction(value)
                and value.__module__ == module.__name__
                and not name.startswith("_")
                and name not in TAKE_NO_DATA
                and "messages" in inspect.signature(value).parameters
                and positional(value)
            ):
                found[f"{module.__name__}.{name}"] = value
    return found


def positional(function):
    return [
        param
        for param in inspect.signature(function).parameters.values()
        if param.kind is param.POSITIONAL_OR_KEYWORD and param.default is param.empty
    ]


FUNCTIONS = functions_with_messages()


@pytest.mark.parametrize("function", FUNCTIONS.values(), ids=FUNCTIONS)
def test_functions_raise_their_own_messages(function):
    """A function raises the message it is given for a first argument of a wrong type, a number
    or else a string, the others being ones"""
    for first in (5, "x"):
        try:
            result = function(first, *[1] * (len(positional(function)) - 1), messages=OWN)
            if inspect.isgenerator(result):
                list(result)
        except AnyTSError as error:
            assert str(error).strip("'").startswith("Own: ")
            return
    pytest.fail("no error")


def test_cases_cover_the_messages():
    assert {key for key, _, _ in CASES} == set(MESSAGES)


@pytest.mark.parametrize(("key", "error", "call"), CASES, ids=[key for key, _, _ in CASES])
def test_own_messages(key, error, call):
    """A class of a library raises its own message at every site, with the fields filled"""
    with pytest.raises(error) as raised:
        call()
    message = str(raised.value).strip("'")
    assert message.startswith("Own: ")
    pattern = re.escape(OWN[key])
    pattern = re.sub(r"\\\{\w+\\\}", ".+", pattern)
    assert re.fullmatch(pattern, message)
    assert "{" not in message


def test_retired_keys_are_accepted():
    """The messages of a library made for an older core may hold the keys the core no longer
    reads, while another unknown key still fails"""
    old = {**MESSAGES, "gone": "Old"}
    check_messages(old, retired={"gone"})
    with pytest.raises(ParameterError, match=r"^Unknown messages: \['missing'\]"):
        check_messages({**old, "missing": "Missing"}, retired={"gone"})
    assert not RETIRED_MESSAGES & set(MESSAGES)


def test_messages_without_fields_are_raised_as_they_are():
    """A message whose default has no fields may hold braces, and they come out as written"""
    braced = {**MESSAGES, "ngram_range": "Range {n}", "sentence_lengths": "Lengths {x}"}

    class BracedWords(WordsExtractor):
        messages = braced

    with pytest.raises(ParameterError, match=r"^Range \{n\}$"):
        BracedWords(ngram_range=(1.5, 2))
    with pytest.raises(SourceTypeError, match=r"^Lengths \{x\}$"):
        sentence_rhythm("123", messages=braced)


def test_messages_of_functions():
    """A function takes the messages as a parameter with the English default"""
    with pytest.raises(ParameterError, match=r"^Own: The reading speed"):
        calc_reading_time(10, wpm=0, messages=OWN)
    with pytest.raises(ParameterError, match=r"^Own: The window size"):
        check_params(mattr_window_len=0, messages=OWN)
    with pytest.raises(ParameterError, match=r"^The window size"):
        calc_windowed(TEXT.split(), calc_ttr, window_len=0)


def test_every_message_is_raised():
    """No message of MESSAGES is left unused by the code"""
    code = "\n".join(
        path.read_text(encoding="utf-8")
        for path in Path(anyts.__file__).parent.rglob("*.py")
        if path.name != "constants.py"
    )
    assert {key for key in MESSAGES if f'"{key}"' in code} == set(MESSAGES)


@pytest.mark.parametrize(
    "call",
    [
        lambda: Dictionary(data_dir=5),
        lambda: hooked(Dictionary, archive="own")(data_dir=scratch()).download(),
        lambda: Dictionary(data_dir=".").lookup(5),
        lambda: list(Dictionary(data_dir=".").get_records(min_ipm="1")),
        lambda: list(Dictionary(data_dir=".").get_records(limit=-1)),
        *(
            lambda wrong=wrong: list(Works(data_dir=".").get_records(**wrong))
            for wrong in (
                {"author": 5},
                {"title": 5},
                {"country": 5},
                {"year_from": "1884"},
                {"min_len": 0},
                {"limit": -1},
            )
        ),
    ],
)
def test_datasets_raise_the_messages_of_a_library(call):
    with pytest.raises((ParameterError, SourceTypeError), match=r"^Own: "):
        call()


@pytest.mark.parametrize(
    ("messages", "match"),
    [
        (["no_words"], "must be a mapping"),
        ({"no_words": "No words"}, "lack the keys"),
        ({**MESSAGES, "unknown": "Unknown"}, "Unknown messages"),
        ({**MESSAGES, "no_words": 5}, "must be strings"),
        ({**MESSAGES, "unknown_norm": "Norm {name}"}, "unknown fields"),
        ({**MESSAGES, "unknown_norm": "Norm {norm"}, "not a format string"),
    ],
)
def test_check_messages(messages, match):
    with pytest.raises(ParameterError, match=match):
        check_messages(messages)


@pytest.mark.parametrize(
    "base",
    [
        BasicStats,
        ReadabilityStats,
        DiversityStats,
        SentsExtractor,
        WordsExtractor,
        CharNgramsExtractor,
        ConnectorMatcher,
        HighlightedText,
        Report,
    ],
)
def test_messages_checked_when_a_class_is_defined(base):
    """A library learns of a wrong message when it defines its class, not when a user errs"""
    with pytest.raises(ParameterError, match="lack the keys"):

        class Incomplete(base):
            messages: ClassVar[dict[str, str]] = {"no_words": "No words"}


def test_doubled_braces():
    braces = {**MESSAGES, "no_words": "{No} words", "unknown_norm": "{{{norm}}}"}
    check_messages(braces)

    class Braces(Diversity):
        messages = braces

    with pytest.raises(SourceError, match=r"^\{No\} words$"):
        Braces([])


def test_partial_messages_of_functions():
    """Functions with MESSAGES by default take messages of some keys too: a valid call works,
    a given key is used"""
    from anyts.style_stats import calc_zipf_naturalness, find_nausea_words

    partial = {"reading_speed": "The speed is not positive"}
    assert calc_reading_time(100, messages=partial) == calc_reading_time(100)
    assert find_nausea_words(["a", "b", "a"], messages=partial) == {"a": 2, "b": 1}
    assert calc_zipf_naturalness(["a"] * 4 + ["b"] * 2, messages=partial) == 100.0
    assert to_document("A cat.", messages=partial).text == "A cat."
    with pytest.raises(ParameterError, match=r"^The speed is not positive$"):
        calc_reading_time(100, wpm=0, messages=partial)
