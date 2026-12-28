import functools
import re
from collections import Counter
from math import floor, isnan, sqrt
from statistics import median
from typing import ClassVar

import numpy as np
import pytest

from anyts.basic_stats import BasicStats
from anyts.constants import (
    LEVEL_NORM_BANDS,
    LIX_LEVELS,
    READABILITY_PRESETS,
    READABILITY_STATS_DESC,
    READING_EASE_LEVELS,
    RIX_GRADES,
    RIX_LEVELS,
)
from anyts.exceptions import ParameterError, SourceError, SourceTypeError, UnknownStatError
from anyts.extractors import SentsExtractor, WordsExtractor
from anyts.readability_stats import (
    ReadabilityStats,
    calc_automated_readability_index,
    calc_coleman_liau_index,
    calc_consensus_grade,
    calc_flesch_kincaid_grade,
    calc_flesch_reading_ease,
    calc_gunning_fog_index,
    calc_lix,
    calc_mu_index,
    calc_reading_time,
    calc_rix,
    calc_smog_index,
    describe_level_norm,
    flesch_reading_ease_to_grade,
    grade_to_age,
    level_norms,
    scale_level,
)

# 2 sentences, 9 words, 11 syllables, 30 letters of the words, one word of three syllables
# and of seven or more letters (beautiful)
TEXT = "The cat sat on the mat. A beautiful day!"


class Stats(BasicStats):
    def count_syllables(self, word):
        return len(re.findall(r"[aeiouy]+", word, re.IGNORECASE))


class Readability(ReadabilityStats):
    basic_stats_class = Stats


@pytest.fixture(scope="module")
def rs():
    return Readability(TEXT)


def test_metrics_by_hand(rs):
    assert rs.flesch_reading_ease == pytest.approx(206.835 - 1.015 * 4.5 - 84.6 * 11 / 9)
    assert rs.flesch_kincaid_grade == pytest.approx(0.39 * 4.5 + 11.8 * 11 / 9 - 15.59)
    assert rs.coleman_liau_index == pytest.approx(0.0588 * 3000 / 9 - 0.296 * 200 / 9 - 15.8)
    assert rs.automated_readability_index == pytest.approx(4.71 * 30 / 9 + 0.5 * 4.5 - 21.43)
    assert rs.smog_index == pytest.approx(1.043 * sqrt(15) + 3.1291)
    assert rs.gunning_fog_index == pytest.approx(0.4 * (4.5 + 100 / 9))
    assert rs.lix == pytest.approx(4.5 + 100 / 9)
    assert rs.rix == 0.5
    # letters 1, 2, 3 (six words) and 9: mean 30 / 9, sample variance 40 / 8
    assert rs.mu_index == pytest.approx(30 / 9 / 5 * 100)
    # grades 1, -3, -3, 7, 6 and the reading ease 98.9 - grade 5
    assert rs.consensus_grade == 3.0
    assert rs.reading_time == 9 / 238


def test_init_basic_stats(rs):
    basic = Stats(TEXT)
    reused = ReadabilityStats(basic)
    assert reused.bs is basic
    assert reused.get_stats() == rs.get_stats()
    # Ready basic statistics are taken as they are, the extractors are not used
    stopwords = WordsExtractor(stopwords=["the"])
    assert Readability(basic, words_extractor=stopwords).bs is basic
    # but are checked all the same
    with pytest.raises(SourceTypeError, match=r"^The word extractor must be a WordsExtractor$"):
        Readability(basic, words_extractor="junk")
    with pytest.raises(
        SourceTypeError, match=r"^The sentence extractor must be a SentsExtractor$"
    ):
        ReadabilityStats(basic, sents_extractor=42)


def test_init_basic_stats_of_another_class():
    class OneSyllable(BasicStats):
        def count_syllables(self, word):
            return 1

    class Words(Stats):
        pass

    message = r"^The basic statistics must be a Stats object, not OneSyllable$"
    with pytest.raises(SourceTypeError, match=message):
        Readability(OneSyllable(TEXT))
    assert Readability(Words(TEXT)).bs.n_syllables == 11
    # Without basic_stats_class any basic statistics are taken
    assert ReadabilityStats(OneSyllable(TEXT)).bs.n_syllables == 9


def test_init_extractors():
    two = Readability(TEXT, words_extractor=WordsExtractor(stopwords=["the", "a", "on"]))
    assert two.bs.n_words == 5
    # The letters of the kept words - cat, sat, mat, beautiful, day - not the 30 of the text
    assert two.coleman_liau_index == pytest.approx(0.0588 * 2100 / 5 - 0.296 * 200 / 5 - 15.8)
    assert two.automated_readability_index == pytest.approx(4.71 * 21 / 5 + 0.5 * 2.5 - 21.43)
    one = Readability(TEXT, sents_extractor=SentsExtractor(min_len=20))
    assert one.bs.n_sents == 1


def test_init_without_basic_stats_class():
    with pytest.raises(SourceTypeError, match=r"^ReadabilityStats has no basic_stats_class"):
        ReadabilityStats(TEXT)


@pytest.mark.parametrize("source", [666, ["a", "b"], {"a": "b"}])
def test_init_type_error(source):
    with pytest.raises(SourceTypeError):
        Readability(source)


def test_init_no_words_error():
    with pytest.raises(SourceError, match="words"):
        Readability("+ _")


def test_init_no_sents_error():
    with pytest.raises(SourceError, match="sentences"):
        Readability("A text. Another text.", sents_extractor=SentsExtractor(min_len=1000))


@pytest.mark.parametrize(
    ("preset", "message"),
    [
        ("unknown", r"^Unknown coefficient preset: unknown\. Available presets: \('original',\)$"),
        (["original"], r"^The preset must be a string, not list$"),
    ],
)
def test_init_preset_error(preset, message):
    with pytest.raises(ParameterError, match=message):
        Readability(TEXT, preset=preset)


def test_default_preset(rs):
    assert rs.preset == "original"
    assert rs.coefficients == READABILITY_PRESETS["original"]


def test_preset_is_read_only(rs):
    with pytest.raises(AttributeError):
        rs.preset = "original"
    assert Readability(rs.bs).bs is rs.bs


class TwoPresets(Readability):
    presets: ClassVar = {"plain": {}, "strict": {}}
    default_preset = "plain"
    preset_level_scales: ClassVar = {
        "strict": {"flesch_reading_ease": ((99, "easy"), (0, "hard"))}
    }
    preset_reading_ease_grades: ClassVar = {"strict": ((99, 5), (0, 15))}
    preset_stats_desc: ClassVar = {"strict": {"flesch_reading_ease": "Strict reading ease"}}


def test_scales_by_preset():
    plain, strict = TwoPresets(TEXT), TwoPresets(TEXT, preset="strict")
    # reading ease 98.9 - 5th grade of the scale of the core
    assert plain.describe("flesch_reading_ease") == plain.describe_level() == "5th grade"
    assert strict.describe("flesch_reading_ease") == strict.describe_level() == "hard"
    assert strict.level_scale("lix") == plain.level_scale("lix") == LIX_LEVELS
    assert strict.level_scale(["lix"]) is None
    assert plain.reading_ease_to_grade(98.9) == scale_level(98.9, plain.reading_ease_grades)
    assert strict.reading_ease_to_grade(98.9) == 15
    assert strict.consensus_grade != plain.consensus_grade


def test_descriptions_by_preset(capsys):
    plain, strict = TwoPresets(TEXT), TwoPresets(TEXT, preset="strict")
    assert plain.stats_desc is TwoPresets.stats_desc is READABILITY_STATS_DESC
    # In place of the description of stats_desc, in its order, for the object alone
    assert strict.stats_desc == {
        **READABILITY_STATS_DESC,
        "flesch_reading_ease": "Strict reading ease",
    }
    assert list(strict.stats_desc) == list(READABILITY_STATS_DESC)
    assert READABILITY_STATS_DESC["flesch_reading_ease"] != "Strict reading ease"
    strict.print_stats()
    assert "Strict reading ease" in capsys.readouterr().out
    # A subclass that narrows stats_desc gets no metric back
    narrow = type("Narrow", (TwoPresets,), {"stats_desc": {"lix": "LIX"}})
    assert narrow(TEXT, preset="strict").stats_desc == {"lix": "LIX"}


@pytest.mark.parametrize(
    "attribute", ["preset_level_scales", "preset_reading_ease_grades", "preset_stats_desc"]
)
def test_scales_of_an_unknown_preset(attribute):
    message = rf"^The {attribute} of Typo name unknown presets: \['strct'\]"
    with pytest.raises(ParameterError, match=message):
        type("Typo", (TwoPresets,), {attribute: {"strct": {}}})


def test_scales_of_a_mixin_are_checked():
    class Mixin:
        preset_level_scales: ClassVar = {"strct": {}}

    with pytest.raises(ParameterError, match=r"name unknown presets: \['strct'\]"):
        type("Mixed", (Mixin, TwoPresets), {})


def test_subclass_narrows_the_presets():
    # the scales of strict stay inherited and unused
    plain = type("Plain", (TwoPresets,), {"presets": {"plain": {}}})
    assert plain(TEXT).describe_level() == TwoPresets(TEXT).describe_level()


def test_default_preset_of_a_subclass():
    assert TwoPresets(TEXT).preset == "plain"
    assert TwoPresets(TEXT, preset=None).preset == "plain"
    assert TwoPresets(TEXT, preset="strict").preset == "strict"
    with pytest.raises(ParameterError, match=r"^Unknown coefficient preset: original\."):
        type("Unset", (Readability,), {"presets": {"plain": {}}})(TEXT)


@pytest.mark.parametrize(
    ("attributes", "message"),
    [
        ({"default_preset": "orignal"}, r"^The default_preset of Typo is not one of its presets"),
        ({"basic_stats_class": int}, r"^The basic_stats_class of Typo must be a subclass"),
        ({"smog_complex_syl_factor": 0}, r"^The smog_complex_syl_factor of Typo must be greater"),
        ({"lix_long_word_letter_factor": "7"}, r"^The lix_long_word_letter_factor of Typo must"),
    ],
)
def test_class_attributes_are_checked(attributes, message):
    with pytest.raises(ParameterError, match=message):
        type("Typo", (Readability,), attributes)


def test_default_preset_of_a_mixin_is_checked():
    class Mixin:
        default_preset = "plian"

    with pytest.raises(ParameterError, match=r"^The default_preset of Mixed is not one"):
        type("Mixed", (Mixin, TwoPresets), {})


def test_coefficients_copy():
    rs = Readability(TEXT)
    rs.coefficients["flesch_reading_ease"] = (1.0, 62.3, 206.835)
    assert rs.flesch_reading_ease == pytest.approx(206.835 - 4.5 - 62.3 * 11 / 9)
    assert READABILITY_PRESETS["original"]["flesch_reading_ease"] == (1.015, 84.6, 206.835)
    del rs.coefficients["flesch_reading_ease"]
    assert rs.flesch_reading_ease == Readability(TEXT).flesch_reading_ease


@pytest.mark.parametrize(
    ("stat", "coefficients", "expected"),
    [
        ("flesch_reading_ease", (1.0, 62.3, 206.835), 206.835 - 4.5 - 62.3 * 11 / 9),
        ("flesch_kincaid_grade", (0.5, 8.4, 15.59), 0.5 * 4.5 + 8.4 * 11 / 9 - 15.59),
        ("coleman_liau_index", (0.055, 0.35, 20.33), 0.055 * 3000 / 9 - 0.35 * 200 / 9 - 20.33),
        ("automated_readability_index", (6.26, 0.28, 31.04), 6.26 * 30 / 9 + 0.28 * 4.5 - 31.04),
        ("smog_index", (1.1, 64.6, 0.05), 1.1 * sqrt(64.6 / 2) + 0.05),
        ("gunning_fog_index", (0.5,), 0.5 * (4.5 + 100 / 9)),
    ],
)
def test_preset_coefficients(rs, stat, coefficients, expected):
    class Preset(Readability):
        presets: ClassVar = {"one": {stat: coefficients}}

    value = getattr(Preset(TEXT, preset="one"), stat)
    assert value == pytest.approx(expected)
    assert value != pytest.approx(getattr(rs, stat))


class Custom(Readability):
    presets: ClassVar = {
        "short": {"smog_index": (1.1, 64.6, 0.05)},
        "long": {"smog_index": (1.1, 64.6, 0.05), "gunning_fog_index": (0.5,)},
    }
    grade_stats = ("smog_index", "rix_grade")
    stats_desc: ClassVar = {"rix_grade": "RIX grade", "smog_index": "SMOG index"}
    stats_headers = ("Measure", "Score")
    smog_complex_syl_factor = 1
    lix_long_word_letter_factor = 3
    grade_age_levels = ((1, 7, "lower school", "6-13 years"),)
    postgraduate_level = ("upper school", "over 13 years")
    reading_speed = 90
    reading_speed_norms: ClassVar = {"slow": (30, 45, 90)}
    level_scales: ClassVar = {"lix": ((50, "hard"), (0, "easy"))}
    grade_scales: ClassVar = {}

    def __init__(self, source, preset="short"):
        super().__init__(source, preset=preset)

    @property
    def rix_grade(self):
        return self.rix * 2

    def reading_ease_to_grade(self, flesch_reading_ease):
        return 1.5


def test_hooks():
    rs = Custom(TEXT)
    assert rs.preset == "short"
    # nine words of a syllable or more, seven of three letters or more
    assert rs.smog_index == pytest.approx(1.1 * sqrt(64.6 * 9 / 2) + 0.05)
    assert rs.gunning_fog_index == pytest.approx(0.4 * (4.5 + 100))
    assert Custom(TEXT, "long").gunning_fog_index == pytest.approx(0.5 * (4.5 + 100))
    assert rs.lix == pytest.approx(4.5 + 700 / 9)
    assert rs.rix_grade == 7.0
    # smog 18.8 and rix_grade 7 rounded, the reading ease 1.5
    assert rs.consensus_grade == 7.0
    assert rs.describe_grade() == "lower school (6-13 years)"
    assert rs.describe_grade("smog_index") == "upper school (over 13 years)"
    assert rs.reading_time == 0.1
    assert rs.reading_time_by_norm("slow") == (0.3, 0.2, 0.1)
    assert rs.get_stats() == {"rix_grade": 7.0, "smog_index": rs.smog_index}
    with pytest.raises(ParameterError, match=r"Grade formulas: \('consensus_grade', 'smog_index'"):
        rs.describe_grade("flesch_kincaid_grade")
    with pytest.raises(ParameterError, match=r"Available norms: \('slow',\)$"):
        rs.reading_time_by_norm("adult")
    # LIX 82.3 by the scale of the subclass, RIX and the reading ease without a scale
    assert rs.describe("lix") == rs.describe_level("lix") == "hard"
    assert rs.describe("rix") is None
    assert rs.describe("flesch_reading_ease") is None
    assert rs.describe("rix_grade") == rs.describe_grade("rix_grade")


def test_consensus_grade_hook():
    class Hard(Custom):
        def reading_ease_to_grade(self, flesch_reading_ease):
            return 30

    # smog 19 and rix_grade 7 rounded, the reading ease 30 instead of 5 by default
    assert Hard(TEXT).consensus_grade == 19.0


def test_reading_ease_grades(rs):
    class Scaled(Readability):
        reading_ease_grades = ((90, 3), (50, 9), (0, 15))

    scaled = Scaled(TEXT)
    # reading ease 98.9 - grade 3 of the scale instead of 5
    assert scaled.reading_ease_to_grade(scaled.flesch_reading_ease) == 3
    assert scaled.reading_ease_to_grade(-40) == 15
    grades = [floor(getattr(rs, stat) + 0.5) for stat in rs.grade_stats]
    assert scaled.consensus_grade == median([*grades, 3])
    for value in (120, 90, 89.9, 45, 30, 29.9, 0, -50):
        assert rs.reading_ease_to_grade(value) == flesch_reading_ease_to_grade(value)
    with pytest.raises(
        ParameterError, match=r"^The flesch_reading_ease must be a finite number, not nan"
    ):
        rs.reading_ease_to_grade(float("nan"))


def test_print_stats_hooks(capsys):
    Custom(TEXT).print_stats()
    lines = capsys.readouterr().out.split("\n")
    assert lines[0] == f"{'Measure':^11}|{'Score':^10}"
    assert lines[2] == f"{'RIX grade':11}|{7.0:^10.2f}"


def test_describe_grade(rs):
    assert rs.describe_grade() == "elementary school, grades 1-5 (6-11 years)"
    assert rs.describe_grade("smog_index") == grade_to_age(rs.smog_index)
    with pytest.raises(ParameterError, match=r"^The metric lix is not a grade formula"):
        rs.describe_grade("lix")


def test_describe_level(rs):
    # reading ease 98.9 - 5th grade, LIX 15.6 - below 30
    assert rs.describe_level() == "5th grade"
    assert rs.describe_level("lix") == "very easy texts, children's books"
    # RIX 0.5 - grade 3 of Anderson
    assert rs.describe_level("rix") == "3rd grade"
    with pytest.raises(ParameterError, match=r"^The metric mu_index has no scale of bands"):
        rs.describe_level("mu_index")


def test_describe(rs):
    for stat in ("consensus_grade", *rs.grade_stats):
        assert rs.describe(stat) == rs.describe_grade(stat)
    for stat in ("flesch_reading_ease", "lix", "rix"):
        assert rs.describe(stat) == rs.describe_level(stat)
    assert rs.describe("mu_index") is None
    assert rs.describe("reading_time") is None
    for stat in ("rix_grade", "bs", "_n_words", None, ["lix"]):
        with pytest.raises(UnknownStatError, match=r"^Unknown statistic: .+\. Available"):
            rs.describe(stat)


class OwnLevels(Readability):
    """Scales of bands without RIX, which keeps the scale of years of schooling"""

    level_scales: ClassVar = {"lix": LIX_LEVELS}


class OwnGrades(Readability):
    grade_scales: ClassVar = {"rix": ((0.4, 14), (0, 1))}


def test_describe_by_grade_scale():
    rs = OwnLevels(TEXT)
    # RIX 0.5 - grade 3 of Anderson
    assert rs.describe("rix") == grade_to_age(3) == "elementary school, grades 1-5 (6-11 years)"
    assert rs.describe("flesch_reading_ease") is None
    # A scale of bands comes first
    assert OwnGrades(TEXT).describe("rix") == "3rd grade"


def test_rix_levels_follow_the_grades():
    assert [bound for bound, _ in RIX_LEVELS] == [bound for bound, _ in RIX_GRADES]
    for (_, band), (_, grade) in zip(RIX_LEVELS[1:], RIX_GRADES[1:], strict=True):
        assert band.split()[0].rstrip("stndrh") == str(grade)
    assert scale_level(7.2, RIX_LEVELS) == scale_level(50, RIX_LEVELS) == "college and above"


class ByPreset(Readability):
    """A scale chosen by the object, as a library with scales by preset does"""

    stats_desc: ClassVar = {**READABILITY_STATS_DESC, "cached_lix": "LIX, cached"}

    @functools.cached_property
    def cached_lix(self):
        return self.lix

    @property
    def _n_words(self):
        return self.bs.n_words

    def level_scale(self, stat):
        return {"mu_index": ((50, "high"), (0, "low")), "cached_lix": LIX_LEVELS}.get(stat)

    def describe_level(self, stat="flesch_reading_ease", scale=None):
        raise RuntimeError("describe reads the scale of level_scale, not describe_level")


def test_describe_level_scale():
    rs = ByPreset(TEXT)
    # Legibilidad µ 66.7
    assert rs.describe("mu_index") == "high"
    assert rs.describe("cached_lix") == "very easy texts, children's books"
    assert rs.describe("lix") is None
    assert rs.describe("flesch_reading_ease") is None
    with pytest.raises(UnknownStatError):
        rs.describe("_n_words")


class WithMu(Readability):
    level_scales: ClassVar = {"mu_index": ((50, "high"), (0, "low"))}


def test_describe_undefined():
    """A metric with a scale whose value is undefined has no reading"""
    # three words of three letters: no variance of the word length, µ is nan
    rs = WithMu("The cat sat.")
    assert isnan(rs.mu_index)
    assert rs.describe("mu_index") is None
    with pytest.raises(ParameterError, match=r"^The value must be a finite number, not nan$"):
        rs.describe_level("mu_index")
    with pytest.raises(ParameterError, match=r"^The metric lix has no scale of bands$"):
        rs.describe_level("lix")


@pytest.mark.parametrize(
    ("value", "band"),
    [
        (100, "5th grade"),
        (90, "5th grade"),
        (89.9, "6th grade"),
        (45, "college"),
        (10, "college graduate"),
        (9.9, "professional"),
        (-40, "professional"),
    ],
)
def test_scale_level(value, band):
    assert scale_level(value, READING_EASE_LEVELS) == band


def test_scale_level_bounds():
    assert [scale_level(v, RIX_GRADES) for v in (-1, 0.19, 0.2, 7.19, 7.2, 50)] == [
        1,
        1,
        2,
        12,
        13,
        13,
    ]
    assert scale_level(30, LIX_LEVELS) == "easy texts, fiction, newspaper articles"
    assert scale_level(29.9, iter(LIX_LEVELS)) == "very easy texts, children's books"
    with pytest.raises(ParameterError, match=r"^The value must be a finite number, not nan$"):
        scale_level(float("nan"), LIX_LEVELS)
    with pytest.raises(ParameterError, match=r"^The scale is empty$"):
        scale_level(1, ())


@pytest.mark.parametrize("scale", [42, "abc", [5, 3], {80: "high"}, [(1, 2, 3)], [("a", "b")]])
def test_scale_level_of_a_wrong_scale(scale):
    with pytest.raises(ParameterError):
        scale_level(1, scale)


@pytest.mark.parametrize("stat", [["lix"], None, 42, np.array(["lix"]), np.array(["lix", "rix"])])
def test_level_scale_of_a_name_that_is_not_a_string(rs, stat):
    assert rs.level_scale(stat) is None
    with pytest.raises(UnknownStatError):
        rs.describe_level(stat)
    with pytest.raises(UnknownStatError):
        rs.describe_grade(stat)


def test_describe_a_statistic_without_a_scale_or_grade(rs):
    """A statistic of the class without a scale or that is no grade formula is no unknown one"""
    with pytest.raises(ParameterError, match="has no scale of bands") as raised:
        rs.describe_level("reading_time")
    assert not isinstance(raised.value, UnknownStatError)
    with pytest.raises(ParameterError, match="is not a grade formula") as raised:
        rs.describe_grade("reading_time")
    assert not isinstance(raised.value, UnknownStatError)


def test_reading_time_by_speed(rs):
    assert rs.reading_time_by_speed(238) == rs.reading_time
    assert rs.reading_time_by_speed(4.5) == 2.0
    with pytest.raises(ParameterError):
        rs.reading_time_by_speed(-1)


def test_reading_time_by_norm(rs):
    assert rs.reading_time_by_norm("adult") == (9 / 183, 9 / 238)
    assert rs.reading_time_by_norm("adult")[1] == rs.reading_time
    for norm in ("grade_1", ["adult"]):
        with pytest.raises(ParameterError, match=r"^Unknown reading speed norm"):
            rs.reading_time_by_norm(norm)


def test_get_stats(rs):
    stats = rs.get_stats()
    assert list(stats) == list(READABILITY_STATS_DESC)
    for key in READABILITY_STATS_DESC:
        assert stats[key] == getattr(rs, key)


def test_print_stats(capsys, rs):
    rs.print_stats()
    lines = capsys.readouterr().out.split("\n")
    left = max(map(len, READABILITY_STATS_DESC.values())) + 1
    assert lines[0] == f"{'Metric':^{left}}|{'Value':^10}"
    assert lines[1] == "-" * (left + 11)
    assert lines[2] == f"{'Flesch reading ease':{left}}|{rs.flesch_reading_ease:^10.2f}"
    assert len(lines) == len(READABILITY_STATS_DESC) + 3


def test_formulas():
    assert calc_flesch_reading_ease(15, 10, 2) == pytest.approx(74.86)
    assert calc_flesch_reading_ease(23, 10, 1, a=1.0, b=62.3, c=206.835) == pytest.approx(53.545)
    assert calc_flesch_kincaid_grade(15, 10, 2) == pytest.approx(4.06)
    assert calc_flesch_kincaid_grade(15, 10, 2, a=0.5, b=8.4, c=15.59) == pytest.approx(-0.49)
    assert calc_coleman_liau_index(50, 10, 2) == pytest.approx(7.68)
    assert calc_automated_readability_index(50, 10, 2) == pytest.approx(4.62)
    assert calc_smog_index(3, 10) == pytest.approx(1.043 * 3 + 3.1291)
    assert calc_smog_index(0, 1) == pytest.approx(3.1291)
    assert calc_smog_index(30, 30) == pytest.approx(8.8418, abs=0.0001)
    assert calc_smog_index(5, 10, a=1.1, b=64.6, c=0.05) == pytest.approx(1.1 * sqrt(32.3) + 0.05)
    assert calc_gunning_fog_index(2, 10, 2) == pytest.approx(10.0)
    assert calc_gunning_fog_index(2, 10, 2, a=0.5) == pytest.approx(12.5)
    assert calc_lix(3, 10, 2) == 35.0
    assert calc_rix(3, 2) == 1.5


@pytest.mark.parametrize(
    ("n_complex", "n_sents", "message"),
    [
        (-1, 1, "^The n_complex cannot be negative$"),
        (1, -1, "^The n_sents cannot be negative$"),
        (1.5, 1, "^The n_complex must be an integer, not float$"),
    ],
)
def test_smog_index_counts(n_complex, n_sents, message):
    with pytest.raises(ParameterError, match=message):
        calc_smog_index(n_complex, n_sents)


@pytest.mark.parametrize(
    "formula",
    [
        calc_flesch_reading_ease,
        calc_flesch_kincaid_grade,
        calc_coleman_liau_index,
        calc_automated_readability_index,
        calc_gunning_fog_index,
        calc_lix,
    ],
)
def test_formula_counts(formula):
    """A count of a formula is checked as those of SMOG, with the messages given"""
    with pytest.raises(ParameterError, match=r"^The n_words cannot be negative$"):
        formula(1, -1, 1)
    with pytest.raises(ParameterError, match=r"^The n_sents must be an integer, not str$"):
        formula(1, 1, "1")
    with pytest.raises(ParameterError, match=r"^Negative: n_sents$"):
        formula(1, 1, -1, messages={"negative_param": "Negative: {param}"})


def test_rix_counts():
    with pytest.raises(ParameterError, match=r"^The n_long_words cannot be negative$"):
        calc_rix(-1, 1)


def test_mu_index():
    # the worked example of the authors' manual: 18 words, mean 6.9444, sample variance 13.5844
    manual = Counter([4, 6, 5, 5, 8, 14, 11, 11, 6, 1, 4, 10, 9, 11, 7, 3, 9, 1])
    assert calc_mu_index(manual) == pytest.approx(51.12, abs=0.01)
    assert calc_mu_index({3: 5, 5: 5}) == pytest.approx(360.0)
    assert calc_mu_index({0: 4, 3: 5, 5: 5}) == calc_mu_index({3: 5, 5: 5})
    assert isnan(calc_mu_index({3: 1}))
    assert isnan(calc_mu_index({3: 5}))
    assert isnan(calc_mu_index({}))


@pytest.mark.parametrize(
    ("flesch_reading_ease", "grade"),
    [(120, 5), (90, 5), (89.9, 6), (65, 8.5), (50, 10), (30, 12), (29.9, 13), (-50, 13)],
)
def test_flesch_reading_ease_to_grade(flesch_reading_ease, grade):
    assert flesch_reading_ease_to_grade(flesch_reading_ease) == grade


def test_flesch_reading_ease_to_grade_bands():
    bands = ((80, 3), (65, 5), (55, 8), (40, 11))
    assert flesch_reading_ease_to_grade(70, grades=bands) == 5
    assert flesch_reading_ease_to_grade(39.9, grades=bands) == 13
    assert flesch_reading_ease_to_grade(39.9, grades=bands, below=14) == 14
    assert [flesch_reading_ease_to_grade(x, below=14) for x in (35, 20, -5)] == [12, 14, 14]


def test_calc_consensus_grade():
    # grades 4, 5, 8 and the reading ease 65 - grade 8.5
    assert calc_consensus_grade([4.4, 4.6, 7.5], flesch_reading_ease=65.0) == 6.5
    assert calc_consensus_grade([10, 12, 14], flesch_reading_ease=65.0) == 11.0
    assert calc_consensus_grade([2.5, 2.5, 3.4]) == 3.0
    assert calc_consensus_grade([8.5]) == 9.0
    assert calc_consensus_grade([], flesch_reading_ease=65.0) == 8.5
    assert calc_consensus_grade(iter([7.0])) == 7.0
    assert calc_consensus_grade([12.0], flesch_reading_ease=53.545) == 11.0
    assert (
        calc_consensus_grade([12.0], flesch_reading_ease=53.545, to_grade=lambda value: 11) == 11.5
    )
    with pytest.raises(ParameterError, match=r"^The list of grade formulas is empty$"):
        calc_consensus_grade([])
    with pytest.raises(SourceTypeError, match=r"^The to_grade must be callable, not str$"):
        calc_consensus_grade([1.0], flesch_reading_ease=50.0, to_grade="classic")


@pytest.mark.parametrize(
    ("grade", "expected"),
    [
        (-3, "elementary school, grades 1-5 (6-11 years)"),
        (5.4, "elementary school, grades 1-5 (6-11 years)"),
        (5.5, "middle school, grades 6-8 (11-14 years)"),
        (12.4, "high school, grades 9-12 (14-18 years)"),
        (16.4, "college (18-22 years)"),
        (16.5, "graduate school (over 22 years)"),
    ],
)
def test_grade_to_age(grade, expected):
    assert grade_to_age(grade) == expected


def test_grade_to_age_levels():
    levels = ((1, 3, "early", "6-9"), (4, 6, "late", "9-12"))
    assert grade_to_age(3.4, levels=levels, above=("adult", "12+")) == "early (6-9)"
    assert grade_to_age(6.5, levels=levels, above=("adult", "12+")) == "adult (12+)"


NORMS = {
    "fiction": {
        1: {"words_per_sent": (8.5, 15.0), "mtld": (55, 86)},
        9: {"words_per_sent": (14.2, 26.2)},
    },
    "essays": {6: {"words_per_sent": (17.0, 24.0)}},
}


def test_level_norms():
    assert level_norms(3, NORMS, "fiction") == NORMS["fiction"][1]
    # The grade is rounded half up, as in grade_to_age; one below the first stage is in it
    assert level_norms(5.4, NORMS, "fiction") == level_norms(-2, NORMS, "fiction")
    assert level_norms(5.5, NORMS, "fiction") is None
    assert level_norms(8.5, NORMS, "fiction") == NORMS["fiction"][9]
    assert level_norms(13, NORMS, "fiction") is level_norms(20, NORMS, "fiction") is None
    assert level_norms(6, NORMS, "essays") == {"words_per_sent": (17.0, 24.0)}
    levels = ((1, 8, "early", "6-14"), (9, 9, "late", "15"))
    assert level_norms(7, NORMS, "fiction", levels=levels) == NORMS["fiction"][1]
    # The table of the library is not changed through the norms
    level_norms(3, NORMS, "fiction").clear()
    assert NORMS["fiction"][1]


def test_describe_level_norm():
    def read(value, grade=3, stat="words_per_sent", **params):
        return describe_level_norm(stat, value, grade, NORMS, "fiction", **params)

    below, within, above = LEVEL_NORM_BANDS
    assert [read(value) for value in (8.4, 8.5, 15, 15.1, float("inf"))] == [
        below,
        within,
        within,
        above,
        above,
    ]
    assert read(8.4, bands=("low", "usual", "high")) == "low"
    assert read(10, 9) == below
    assert read(10, 9, levels=((1, 10, "early", "6-16"),)) == within
    # No stage, no norm of the feature in the stage, no value
    assert read(10, 7) is read(60, 9, "mtld") is read(float("nan")) is None


@pytest.mark.parametrize(
    ("stat", "value", "grade", "genre", "error", "message"),
    [
        ("mean", 1, 3, "fiction", UnknownStatError, "Unknown statistic: mean. Available stat"),
        ("mean", 1, 7, "fiction", UnknownStatError, r"\('words_per_sent', 'mtld'\)$"),
        (["mtld"], 1, 3, "fiction", UnknownStatError, "Unknown statistic"),
        ("mtld", "60", 3, "fiction", ParameterError, "The value must be a finite number, not str"),
        ("mtld", True, 3, "fiction", ParameterError, "The value must be a finite number"),
        ("mtld", 60, float("nan"), "fiction", ParameterError, "The grade must be a finite"),
        ("mtld", 60, 3, "drama", ParameterError, "Unknown genre: drama. Available genres: fict"),
        ("mtld", 60, 3, ["essays"], ParameterError, "Unknown genre"),
    ],
)
def test_errors_of_the_norms(stat, value, grade, genre, error, message):
    with pytest.raises(error, match=message):
        describe_level_norm(stat, value, grade, NORMS, genre)


def test_calc_reading_time():
    assert calc_reading_time(476) == 2.0
    assert calc_reading_time(278, wpm=139) == 2.0
    for wpm in (0, -1, float("nan"), "238", True, None):
        with pytest.raises(ParameterError):
            calc_reading_time(100, wpm=wpm)


@pytest.mark.parametrize("grade", [float("nan"), float("inf"), "5", None])
def test_grades_must_be_finite_numbers(grade):
    with pytest.raises(ParameterError, match="grade must be"):
        calc_consensus_grade([grade, 3.0])
    with pytest.raises(ParameterError, match="grade must be"):
        grade_to_age(grade)


def test_reading_speed_must_be_finite():
    with pytest.raises(ParameterError, match=r"^The wpm must be a finite number, not inf$"):
        calc_reading_time(100, wpm=float("inf"))


@pytest.mark.parametrize(
    "value",
    [
        lambda: calc_flesch_reading_ease(10, 0, 2),
        lambda: calc_flesch_reading_ease(10, 5, 0),
        lambda: calc_flesch_kincaid_grade(10, 0, 2),
        lambda: calc_flesch_kincaid_grade(10, 5, 0),
        lambda: calc_coleman_liau_index(10, 0, 1),
        lambda: calc_automated_readability_index(10, 0, 2),
        lambda: calc_automated_readability_index(10, 5, 0),
        lambda: calc_smog_index(3, 0),
        lambda: calc_gunning_fog_index(3, 0, 1),
        lambda: calc_gunning_fog_index(3, 5, 0),
        lambda: calc_lix(3, 0, 2),
        lambda: calc_lix(3, 5, 0),
        lambda: calc_rix(3, 0),
    ],
)
def test_formulas_without_words_or_sentences(value):
    assert isnan(value())


def test_formulas_with_a_zero_they_do_not_divide_by():
    assert calc_coleman_liau_index(500, 100, 0) == pytest.approx(0.0588 * 500 - 15.8)
    assert calc_smog_index(0, 5) == pytest.approx(3.1291)
    assert calc_rix(0, 5) == 0.0


def test_undefined_reading_ease():
    reading_ease = calc_flesch_reading_ease(10, 5, 0)
    with pytest.raises(
        ParameterError, match=r"^The flesch_reading_ease must be a finite number, not nan$"
    ):
        flesch_reading_ease_to_grade(reading_ease)
    with pytest.raises(
        ParameterError, match=r"^The flesch_reading_ease must be a finite number, not nan$"
    ):
        calc_consensus_grade([8.0], flesch_reading_ease=reading_ease)


def test_calc_mu_index_of_no_mapping():
    with pytest.raises(
        SourceTypeError, match=r"^A mapping of frequencies is expected, not NoneType$"
    ):
        calc_mu_index(None)


@pytest.mark.parametrize(
    ("attributes", "message"),
    [
        ({"preset_level_scales": {"original": ((60, "easy"), (0, "hard"))}}, r"must be a mapping"),
        (
            {"reading_ease_grades": ((90, "five"),)},
            r"^The grade of a band must be a finite number, not str$",
        ),
        ({"preset_reading_ease_grades": {"original": ((0, 5), (90, 6))}}, r"must descend"),
        ({"grade_scales": {"rix": ((1, 2, 3),)}}, r"must be a list of pairs"),
        ({"grade_age_levels": ((1, 5),)}, r"^The grade_age_levels of Graded must be a list"),
        ({"grade_age_levels": ((6, 8, "b", "c"), (1, 5, "a", "b"))}, r"must ascend$"),
        (
            {"grade_age_levels": ((1, 5, 1, "a"),)},
            r"^The stage and the age of the grade_age_levels",
        ),
        ({"postgraduate_level": "graduate"}, r"^The stage above the last one must be a pair"),
    ],
)
def test_scales_of_readability_checked_at_class_definition(attributes, message):
    with pytest.raises(ParameterError, match=message):
        type("Graded", (ReadabilityStats,), attributes)


@pytest.mark.parametrize(
    ("call", "error", "message"),
    [
        (lambda: flesch_reading_ease_to_grade(65.0, grades=[1, 2]), ParameterError, r"pairs"),
        (lambda: flesch_reading_ease_to_grade(65.0, grades="abc"), ParameterError, r"pairs"),
        (
            lambda: flesch_reading_ease_to_grade(10.0, below="x"),
            ParameterError,
            r"^The below must be a finite number",
        ),
        (
            lambda: grade_to_age(5.0, levels=[(1, 5)]),
            ParameterError,
            r"^The levels must be a list",
        ),
        (
            lambda: calc_consensus_grade(42),
            SourceTypeError,
            r"^The grades must be a flat list of numbers$",
        ),
        (lambda: calc_reading_time(-100), ParameterError, r"cannot be negative$"),
        (lambda: calc_reading_time("300"), ParameterError, r"must be an integer, not str$"),
    ],
)
def test_grade_functions_check_their_scales(call, error, message):
    with pytest.raises(error, match=message):
        call()


class Unnumbered(Readability):
    filter_nums = True


def test_numbers_left_out():
    """The class attribute filter_nums sets the default of the parameter, True in the core; the
    basic statistics keep the numbers unless asked"""
    text = "The cat sat on the mat in 2026. A beautiful day came in 1250000 hours!"
    words = Stats(text).n_words
    assert Readability(text).bs.n_words == words - 2
    assert Readability(text, filter_nums=False).bs.n_words == words
    assert Unnumbered(text).bs.n_words == words - 2
    assert Unnumbered(text, filter_nums=False).bs.n_words == words
    ready = Stats(text)
    assert Unnumbered(ready).bs is ready
    assert Stats(text, filter_nums=True).n_words == words - 2
    with pytest.raises(SourceError):
        Unnumbered("2026. 1250000!")
    for cls in (Readability, Stats):
        with pytest.raises(ParameterError, match=r"^The filter_nums must be a bool, not str$"):
            cls(text, filter_nums="yes")


def test_numbers_of_ready_basic_statistics():
    """Ready basic statistics count the numbers as they did; a filter_nums of its own that
    differs from theirs is an error, not ignored"""
    text = "The cat sat on the mat in 2026. A beautiful day came in 1250000 hours!"
    ready, unnumbered = Stats(text), Stats(text, filter_nums=True)
    assert Unnumbered(ready).bs is ready and Readability(unnumbered).bs is unnumbered
    assert Readability(unnumbered, filter_nums=True).bs is unnumbered
    assert Unnumbered(ready, filter_nums=False).bs is ready
    message = (
        r"^filter_nums=True does not match the basic statistics given, counted with "
        r"filter_nums=False: count them with filter_nums=True or leave the parameter out$"
    )
    for cls in (Readability, Unnumbered):
        with pytest.raises(ParameterError, match=message):
            cls(ready, filter_nums=True)


def test_numbers_read_but_not_counted():
    """A reader reads the numbers: the reading time keeps them; a sentence of numbers alone
    holds no word"""
    text = "1. The cat sat on the mat in 2026.\n2. A beautiful day came!"
    kept, left = Readability(text, filter_nums=False), Unnumbered(text)
    assert left.bs.n_numbers == 3 and kept.bs.n_numbers == 0
    assert left.reading_time == kept.reading_time
    assert left.reading_time_by_speed(100) == kept.reading_time_by_speed(100)
    assert left.bs.n_sents < kept.bs.n_sents


def test_number_pattern_of_a_library():
    class Roman(Stats):
        number_pattern = re.compile(r"\d+|[ivx]+")

    assert Roman("Chapter iv has 10 pages.", filter_nums=True).n_words == 3
