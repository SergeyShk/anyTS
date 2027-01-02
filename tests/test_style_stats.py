import unicodedata
from math import isnan, log, sqrt
from statistics import pstdev
from typing import ClassVar
from unittest import mock

import numpy as np
import pandas as pd
import pytest
from anyseg import Document, Segmenter

from anyts.constants import MESSAGES, STYLE_STATS_DESC
from anyts.exceptions import ParameterError, SourceError, SourceTypeError, UnknownStatError
from anyts.extractors import WordsExtractor
from anyts.language import Language
from anyts.style_stats import (
    StyleStats,
    WordFlags,
    calc_academic_nausea,
    calc_classic_nausea,
    calc_keyword_density,
    calc_parentheticals,
    calc_phrase_density,
    calc_spam,
    calc_water,
    calc_zipf_naturalness,
    check_params,
    find_nausea_words,
    find_nouns,
    find_parentheticals,
)
from tests.documents import parsed

STOPWORDS = frozenset({"the", "and", "a", "of", "in", "it", "is", "to"})


def test_classic_nausea():
    assert calc_classic_nausea(["cat", "cat", "dog", "cat"]) == sqrt(3)
    assert calc_classic_nausea([]) == 0.0


def test_spam():
    assert calc_spam(["cat", "cat", "dog", "cat"]) == 50.0
    assert calc_spam([]) == 0.0


def test_nausea_words_and_academic_nausea():
    words = ["the", "cat", "and", "the", "dog", "and", "the", "cat", "ran"]
    assert find_nausea_words(words, top_n=2) == {"the": 3, "cat": 2}
    assert find_nausea_words(words, top_n=2, stopwords=STOPWORDS) == {"cat": 2, "dog": 1}
    assert find_nausea_words(words, top_n=2, is_stopword=STOPWORDS.__contains__) == {
        "cat": 2,
        "dog": 1,
    }
    assert find_nausea_words(["The", "cat"], top_n=1, stopwords=["the"]) == {"cat": 1}
    upper = find_nausea_words(["THE", "cat"], top_n=1, stopwords=["the"], normalize=str.upper)
    assert upper == {"cat": 1}
    assert calc_academic_nausea(words, top_n=2, stopwords=STOPWORDS) == pytest.approx(100 * 3 / 9)
    assert calc_academic_nausea([], top_n=2) == 0.0


def test_water():
    words = ["the", "cat", "and", "the", "dog"]
    assert calc_water(words, stopwords=STOPWORDS) == 60.0
    assert calc_water(words, is_water_word=lambda word: word == "and") == 20.0
    assert calc_water(words) == 0.0
    assert calc_water(["The", "cat"], stopwords=["the"]) == 50.0


@pytest.mark.parametrize(
    ("words", "top_n", "expected"),
    [
        # The products of the ranks and the frequencies: 4, 4 and 3
        (
            ["a", "a", "a", "a", "b", "b", "c"],
            10,
            100 * (1 - pstdev([log(4), log(4), log(3)]) / pstdev([0, log(2), log(3)])),
        ),
        (["a", "a", "b"], 10, 100.0),
        (["a", "a", "a", "a", "b"], 10, 0.0),
        (["a", "b", "c"], 10, nan := float("nan")),
        (["a", "a", "a"], 10, nan),
        (["a", "a", "b", "b"], 1, nan),
        ([], 10, nan),
        (["a", "a", "a", "a", "a", "a", "b", "b", "b", "b", "b", "b"], 10, 0.0),
    ],
)
def test_zipf_naturalness(words, top_n, expected):
    value = calc_zipf_naturalness(words, top_n=top_n)
    assert (isnan(value) and isnan(expected)) or value == pytest.approx(expected)


def test_zipf_naturalness_scale():
    def value(*frequencies, top_n=10):
        words = [str(rank) for rank, freq in enumerate(frequencies) for _ in range(freq)]
        return calc_zipf_naturalness(words, top_n=top_n)

    # The law with any constant, and equal frequencies
    assert value(12, 6, 4, 3) == 100.0
    assert value(9, 9, 9, 9, 9) == 0.0
    # A top without one dominant word, as de, que, y, la in Spanish, is still near the law
    flat = (60, 40, 38, 35, 28, 26, 24, 20, 16, 14)
    assert 40 < value(*flat) < 60
    # A list of words with close frequencies is not, and neither is one word over all
    assert value(8, 7, 7, 6, 6, 6, 5, 5, 5, 5) < 30
    assert value(900, *flat[1:]) < value(*flat)
    assert value(90, 1, 1, 1) == 0.0


def test_keyword_density():
    words = ["The", "cat", "and", "the", "cat", "and", "the", "dog"]
    assert calc_keyword_density(words, ["the cat", "dog", ""]) == {
        "the cat": 25.0,
        "dog": 12.5,
        "": 0.0,
    }
    assert list(calc_keyword_density(words, {"dog", "cat"})) == ["cat", "dog"]
    assert calc_keyword_density(words, ["cat and cat"]) == {"cat and cat": 0.0}
    assert calc_keyword_density(["a", "a", "a"], ["a a"]) == {"a a": pytest.approx(200 / 3)}


def test_phrase_density():
    words = ["we", "made", "a", "decision", "and", "makes", "a", "decision", "again"]
    assert calc_phrase_density(words, ["make a decision"]) == 0.0

    def expand(text, phrases):
        return {"made a decision": "make a decision", "make a decision": "make a decision"}

    assert calc_phrase_density(words, ["make a decision"], expand=expand) == pytest.approx(100 / 9)
    assert calc_phrase_density(["A", "Lot"], ["a lot"]) == 50.0


def test_phrase_density_is_match():
    """An occurrence counts where is_match accepts it, with the phrase of the list of its variant"""
    words = ["we", "made", "a", "decision", "and", "makes", "a", "decision", "again"]
    seen = []

    def expand(text, phrases):
        return {"made a decision": "make a decision", "makes a decision": "make a decision"}

    def is_match(text, phrase, start, end):
        seen.append((phrase, start, end))
        return text[end] != "again"

    density = calc_phrase_density(words, ["make a decision"], expand=expand, is_match=is_match)
    assert density == pytest.approx(100 / 9)
    assert seen == [("make a decision", 1, 4), ("make a decision", 5, 8)]
    light = ["in", "the", "light", "of", "day"]
    assert calc_phrase_density(light, ["in the light of"], is_match=lambda *_: False) == 0.0
    with pytest.raises(SourceTypeError):
        calc_phrase_density(light, ["in the light of"], is_match="yes")
    with pytest.raises(SourceTypeError):
        calc_phrase_density(light, ["in the light of"], normalize="x", is_match=lambda *_: True)


def test_rejected_phrase_leaves_its_words():
    """The words of a rejected occurrence are free for a phrase inside it and for the next one"""
    words = ["made", "up", "my", "mind", "you", "see", "it", "is", "late", "in", "fact"]

    def is_match(text, phrase, start, end):
        return phrase not in {"mind you", "in fact"}

    phrases = ["mind you", "you see", "in fact", "in"]
    assert find_parentheticals(words, phrases=phrases, is_match=is_match) == [(4, 6), (9, 10)]
    assert find_parentheticals(words, phrases=phrases) == [(3, 5), (9, 11)]
    density = calc_phrase_density(words, phrases, is_match=is_match)
    assert density == pytest.approx(200 / 11)


def test_check_params():
    check_params(1)
    with pytest.raises(ParameterError, match="greater than 0"):
        check_params(0)
    with pytest.raises(ParameterError, match="must be an integer"):
        check_params(2.5)


@pytest.mark.parametrize(
    ("func", "args", "kwargs"),
    [
        (calc_classic_nausea, ("cat",), {}),
        (calc_spam, (["cat", 1],), {}),
        (calc_water, (["cat"],), {"stopwords": "the"}),
        (find_nausea_words, (["cat"],), {"top_n": 1, "stopwords": "the"}),
        (calc_keyword_density, (["cat"], "cat"), {}),
        (calc_phrase_density, (["cat"], "a cat"), {}),
    ],
)
def test_errors_of_the_words(func, args, kwargs):
    with pytest.raises(SourceTypeError):
        func(*args, **kwargs)


class EnglishStyle(StyleStats):
    """The hooks of a language, on English words"""

    compound_prepositions_list = ("in order to", "with regard to")
    parentheticals_list = ("of course", "in fact")
    cliches_list = ("make a decision",)

    def is_stopword(self, word):
        return word in STOPWORDS

    def is_parenthetical(self, word):
        return word == "however"

    def expand_phrases(self, text, phrases):
        expanded = {phrase: phrase for phrase in phrases}
        if "make a decision" in phrases:
            expanded["made a decision"] = "make a decision"
        return expanded

    def nouns(self):
        return [(form, form.rstrip("s")) for form in self.forms if form in NOUNS]

    def is_verbal_noun(self, lemma):
        return lemma.endswith(("tion", "sion"))


NOUNS = frozenset({"decision", "decisions", "report", "organization"})
TEXT = (
    "In fact the organization made a decision in order to write the report. "
    "However the report is late, of course, and the decision is late"
)


@pytest.fixture(scope="module")
def style():
    return EnglishStyle(TEXT)


def test_phrase_match_in_context():
    """An occurrence that is_phrase_match rejects counts neither in the density nor in the markers"""

    class LightStyle(EnglishStyle):
        cliches_list = ("in light", "make a decision")

        def is_phrase_match(self, text, phrase, start, end):
            return phrase == "make a decision" or (end < len(text) and text[end] == "of")

    text = "In light of the facts we sat in light and made a decision"
    style = LightStyle(text)
    assert style.markers()["cliches"] == ("in light", "made a decision")
    assert style.cliches == pytest.approx(200 / 13)
    assert EnglishStyle(text, cliches=LightStyle.cliches_list).cliches == pytest.approx(300 / 13)


def test_parenthetical_phrase_match_in_context():
    """A parenthetical phrase counts where is_phrase_match accepts it, a single word always"""

    class FirstStyle(EnglishStyle):
        def is_phrase_match(self, text, phrase, start, end):
            return phrase not in self.parentheticals_list or start == 0

    style = FirstStyle("In fact it was however in fact true, of course")
    assert style.markers()["parentheticals"] == ("in fact", "however")
    assert style.parentheticals == pytest.approx(200 / 10)


def test_metrics_of_a_subclass(style):
    words = style.words
    assert len(words) == 25 and words[0] == "in"
    assert style.forms == words
    stats = style.get_stats()
    assert list(stats) == list(STYLE_STATS_DESC)
    assert stats["classic_nausea"] == sqrt(4)
    assert stats["academic_nausea"] == pytest.approx(
        calc_academic_nausea(words, top_n=10, stopwords=STOPWORDS)
    )
    assert stats["water"] == pytest.approx(calc_water(words, stopwords=STOPWORDS))
    assert stats["verbal_nouns"] == pytest.approx(100 * 3 / 5)
    assert stats["compound_prepositions"] == pytest.approx(100 / 25)
    assert stats["parentheticals"] == pytest.approx(100 * 3 / 25)
    assert stats["cliches"] == pytest.approx(100 / 25)


def test_markers(style):
    assert style.markers() == {
        "verbal_nouns": ("organization", "decision", "decision"),
        "compound_prepositions": ("in order to",),
        "parentheticals": ("in fact", "however", "of course"),
        "cliches": ("made a decision",),
    }


def test_nausea_words_and_keywords(style):
    assert list(style.nausea_words())[:2] == ["decision", "report"]
    assert style.keyword_density("decision", "the report") == {
        "decision": 8.0,
        "the report": 8.0,
    }


class Tagger:
    """Nouns are the words of NOUNS, and the sentence of a word is a feature of its lemma"""

    calls = 0

    def annotate(self, document):
        self.calls += 1
        words = document.words
        document.set_columns(
            upos=["NOUN" if word.form.lower() in {*NOUNS, "%"} else "X" for word in words],
            lemma=[f"{word.form.lower()}-{len(document.sentences)}" for word in words],
        )


@pytest.fixture
def tagged():
    class Tagged(StyleStats):
        language = Language(Segmenter("es"), Tagger, Tagger)

        def is_verbal_noun(self, lemma):
            return lemma.startswith("decision")

    return Tagged


def test_nouns_of_the_language(tagged):
    """The document is annotated when the nouns are first read, once"""
    analyzer = tagged.language.analyzer
    text = "Report of a 5 % Decision. The report"
    style = tagged(text)
    assert style.words[0] == "report" and style.water == style.cliches == 0
    assert analyzer.calls == 0
    nouns = [("report", "report-2"), ("decision", "decision-2"), ("report", "report-2")]
    assert style.nouns() == nouns
    assert style.verbal_nouns == pytest.approx(100 / 3)
    assert style.markers()["verbal_nouns"] == ("decision",)
    style.nouns().clear()
    assert style.nouns() == nouns
    assert analyzer.calls == 1
    # A document without annotation is annotated as a copy, one with it is read as it is
    raw = tagged.language.get_document(text)
    assert tagged(raw).nouns() == nouns and not any(raw.column("upos"))
    assert analyzer.calls == 2
    raw.set_columns(upos=["NOUN"] * len(raw.words))
    assert tagged(raw).nouns() == nouns
    raw.set_columns(lemma=["x"] * len(raw.words))
    assert tagged(raw).nouns()[:2] == [("report", "x"), ("of", "x")]
    assert analyzer.calls == 2


def test_nouns_after_an_error(tagged):
    """An analyzer that fails once is asked again"""
    style = tagged("A decision")
    with (
        mock.patch.object(Tagger, "annotate", side_effect=OSError("no dictionary")),
        pytest.raises(OSError, match="no dictionary"),
    ):
        style.nouns()
    assert style.nouns() == [("decision", "decision-1")]


def test_flags_of_the_annotation(tagged):
    """The flags of a library are read from the same columns in the class and in its parts"""

    class Flagged(tagged):
        def doc_flags(self, document, /):
            return WordFlags(water=[word.upos == "NOUN" for word in document.words])

    text = "The decision of the board"
    style = Flagged(text)
    assert (style.water, style.verbal_nouns) == (20, 100)
    assert tagged.language.analyzer.calls == 1
    assert list(Flagged.by_parts(text)["water"]) == [20]


@pytest.mark.parametrize("name", ["_nouns", "_flags"])
def test_document_is_dropped(tagged, name):
    """The document is held until its first use, and only for what reads it"""

    class Own(tagged):
        annotations = ()

    style = tagged("A decision")
    first = getattr(style, name)
    assert getattr(style, f"{name}_document") is None
    # A thread that met the first use while another one finished it gets the same
    assert getattr(tagged, name).func(style) is first
    assert Own("A decision")._nouns_document is EnglishStyle("A decision")._nouns_document is None
    assert Own("A decision").nouns() == []


def test_find_nouns():
    words = ["The", "Cat’s", "5", "%", ".", "Paws"]
    pos = ["DET", "NOUN", "NUM", "NOUN", "NOUN", "NOUN"]
    lemmas = ["the", "cat", "5", "%", ".", ""]
    assert find_nouns(parsed(words, pos=pos, lemmas=lemmas)) == [("cat’s", "cat"), ("paws", "")]
    # Marks alone need no annotation
    assert find_nouns(parsed(["%", "."])) == []
    for document, message in (
        (parsed(words, lemmas=lemmas), "The data source has no parts of speech"),
        (parsed(words, pos=pos), "The data source has no lemmas"),
    ):
        with pytest.raises(SourceError, match=message):
            find_nouns(document)
    with pytest.raises(SourceTypeError, match=r"^A Document of anySeg is expected, not str$"):
        find_nouns("The cat")


def test_nouns_of_the_parts(tagged):
    """The nouns of a part have their analysis in the whole text"""
    counted = []

    class Counted(tagged):
        def is_verbal_noun(self, lemma):
            counted.append(lemma)
            return True

    table = Counted.by_parts("The report. A decision")
    assert list(table["verbal_nouns"]) == [100, 100]
    assert counted == ["report-2", "decision-2"]
    assert tagged.language.analyzer.calls == 1


def test_parenthetical_spans():
    """A library may find the parenthetical expressions in its own way"""

    class First(EnglishStyle):
        def parenthetical_spans(self):
            return super().parenthetical_spans()[:1]

    assert EnglishStyle(TEXT).parenthetical_spans() == [(0, 2), (13, 14), (18, 20)]
    assert First(TEXT).markers()["parentheticals"] == ("in fact",)
    assert First(TEXT).parentheticals == pytest.approx(100 / 25)

    class Private(EnglishStyle):
        """A library of the core 1.0 overrides the private name"""

        def _parenthetical_spans(self):
            return super()._parenthetical_spans()[:1]

    assert Private(TEXT).markers()["parentheticals"] == ("in fact",)
    assert Private(TEXT).parentheticals == pytest.approx(100 / 25)


def test_defaults_of_the_base():
    style = StyleStats("The cat and the dog")
    assert style.words == ("the", "cat", "and", "the", "dog")
    assert style.nausea_words() == {"the": 2, "cat": 1, "and": 1, "dog": 1}
    assert style.water == 0.0
    assert isnan(style.verbal_nouns)
    assert style.compound_prepositions == style.parentheticals == style.cliches == 0.0
    assert style.markers() == dict.fromkeys(
        ("verbal_nouns", "compound_prepositions", "parentheticals", "cliches"), ()
    )
    assert style.describe("water") is None
    assert not style.is_verbal_noun("organization")
    assert not style.is_parenthetical("however")


def test_source_of_a_document_and_an_extractor():
    text = "The cat, the well-known cat"
    assert StyleStats(text).words == ("the", "cat", "the", "well", "known", "cat")

    joined = Document.from_tokens(text, [0, 4, 7, 9, 13, 24], [3, 7, 8, 12, 23, 27])
    assert StyleStats(joined).words == ("the", "cat", "the", "well-known", "cat")
    extractor = WordsExtractor(stopwords=["the"])
    style = StyleStats(text, words_extractor=extractor)
    assert style.words == ("cat", "well", "known", "cat")
    assert style.forms == ("the", "cat", "the", "well", "known", "cat")
    assert StyleStats("The cat, the cat", words_extractor=extractor).words == ("cat", "cat")


def test_parameters():
    style = EnglishStyle(
        TEXT, stopwords=["the"], top_n=2, cliches={"the report"}, nausea_stopwords=["the", "is"]
    )
    assert style.stopwords == ("the",) and style.top_n == 2
    assert style.cliches_list == ("the report",)
    assert style.cliches == pytest.approx(100 * 2 / 25)
    assert style.water == pytest.approx(100 * 4 / 25)
    assert list(style.nausea_words()) == ["in", "decision"]
    assert EnglishStyle.cliches_list == ("make a decision",)
    # A text in NFD matches the lists in NFC (fold_form)
    text = "The café crème was cold."
    nfd = unicodedata.normalize("NFD", text)
    assert EnglishStyle(nfd, cliches={"café crème"}).cliches == pytest.approx(100 / 5)
    assert (
        EnglishStyle(nfd, cliches={"café crème"}).cliches
        == EnglishStyle(text, cliches={"café crème"}).cliches
    )
    # normalize folds the words of an extractor, which doc_words does not see
    extractor = WordsExtractor()
    extracted = EnglishStyle(nfd, words_extractor=extractor, stopwords=["café"]).water
    assert extracted == EnglishStyle(text, words_extractor=extractor, stopwords=["café"]).water
    # doc_words folds the forms of the markers
    assert EnglishStyle(nfd).forms == EnglishStyle(text).forms


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"source": 5}, SourceTypeError),
        ({"source": "?!"}, SourceError),
        ({"source": TEXT, "words_extractor": 5}, SourceTypeError),
        ({"source": TEXT, "top_n": 0}, ParameterError),
        ({"source": TEXT, "stopwords": "the"}, SourceTypeError),
        ({"source": TEXT, "nausea_stopwords": [1]}, SourceTypeError),
        ({"source": TEXT, "cliches": "make"}, SourceTypeError),
    ],
)
def test_errors(kwargs, error):
    with pytest.raises(error):
        StyleStats(**kwargs)


def test_describe_by_norms():
    class Normed(StyleStats):
        level_scales: ClassVar = {"spam": ((50, "spammed"), (0, "natural"))}

    style = Normed("the cat and the cat")
    assert style.describe("spam") == "natural"
    assert style.describe("cliches") is None
    with pytest.raises(UnknownStatError):
        style.describe("unknown")


def test_own_messages():
    class Own(StyleStats):
        messages: ClassVar = {**MESSAGES, "top_n": "Own top"}

    with pytest.raises(ParameterError, match=r"^Own top$"):
        Own(TEXT, top_n=0)


@pytest.mark.parametrize(
    "name", ["compound_prepositions_list", "parentheticals_list", "cliches_list"]
)
def test_lists_checked_when_a_class_is_defined(name):
    with pytest.raises(SourceTypeError, match=name):
        type("Bad", (StyleStats,), {name: "in fact"})


class Folded(StyleStats):
    """A normalized form that folds two spellings of the same word"""

    parentheticals_list = ("in honor of",)
    cliches_list = ("best endeavor",)

    def normalize(self, word):
        return word.lower().replace("our", "or")


def test_normalize_hook():
    text = "We made our best endeavour in honour of the team and our best endeavor"
    style = Folded(text, stopwords=["colour", "we", "endeavor"], nausea_stopwords=["endeavor"])
    assert style.cliches == pytest.approx(100 * 2 / 14)
    assert style.parentheticals == pytest.approx(100 / 14)
    assert style.markers()["cliches"] == ("best endeavour", "best endeavor")
    assert style.markers()["parentheticals"] == ("in honour of",)
    assert style.water == pytest.approx(100 * 3 / 14)
    assert "endeavour" not in style.nausea_words()
    every = Folded(text, top_n=20, nausea_stopwords=["endeavor"])
    assert every.academic_nausea == pytest.approx(100 * 12 / 14)


def test_phrase_density_normalize():
    words = ["best", "endeavour"]
    assert calc_phrase_density(words, ["best endeavor"]) == 0.0
    fold = Folded("x").normalize
    assert calc_phrase_density(words, ["best endeavor"], normalize=fold) == 50.0


def test_functions_check_their_hooks():
    words = ["the", "cat", "and", "the", "dog"]
    calls = [
        lambda: calc_water(words, is_water_word=42),
        lambda: calc_water(words, stopwords=["the"], normalize=42),
        lambda: find_nausea_words(words, is_stopword=42),
        lambda: calc_academic_nausea(words, is_stopword=42),
        lambda: calc_phrase_density(words, ["the cat"], expand=42),
        lambda: calc_phrase_density(words, ["the cat"], normalize=42),
    ]
    for call in calls:
        with pytest.raises(SourceTypeError, match=r" must be callable, not int$"):
            call()


def test_classic_nausea_of_an_array():
    assert calc_classic_nausea(np.array(["a", "b", "a"])) == calc_classic_nausea(["a", "b", "a"])
    assert calc_classic_nausea(pd.Series([], dtype=object)) == 0.0


def test_keyword_density_by_a_normalization():
    words = ["Café", "and", "cafe", "café"]
    assert calc_keyword_density(words, ["café"]) == {"café": 50.0}
    plain = lambda word: word.lower().replace("é", "e")  # noqa: E731
    assert calc_keyword_density(words, ["café"], normalize=plain) == {"café": 75.0}
    with pytest.raises(SourceTypeError):
        calc_keyword_density(words, ["café"], normalize="lower")


def test_keyword_density_of_a_class_by_its_normalization():
    class PlainStyle(StyleStats):
        def normalize(self, word):
            return word.lower().replace("é", "e")

    assert PlainStyle("Café and cafe").keyword_density("café") == {"café": pytest.approx(200 / 3)}


def test_parentheticals_of_the_module(style):
    forms = list(style.forms)
    hooks = {"is_parenthetical": style.is_parenthetical, "expand": style.expand_phrases}
    spans = find_parentheticals(forms, phrases=EnglishStyle.parentheticals_list, **hooks)
    assert [" ".join(forms[start:end]) for start, end in spans] == list(
        style.markers()["parentheticals"]
    )
    assert calc_parentheticals(
        forms, phrases=EnglishStyle.parentheticals_list, **hooks
    ) == pytest.approx(style.parentheticals)
    assert find_parentheticals(forms, phrases=["of course"]) == [
        (forms.index("of"), forms.index("of") + 2)
    ]
    assert find_parentheticals(["In", "fact"], phrases=["in fact"], normalize=str) == []
    words = ["in", "fact", "it", "is", "in", "fact", "true"]
    first = lambda text, phrase, start, end: start == 0  # noqa: E731
    assert find_parentheticals(words, phrases=["in fact"], is_match=first) == [(0, 2)]
    assert calc_parentheticals(words, phrases=["in fact"], is_match=first) == pytest.approx(
        100 / 7
    )
    assert calc_parentheticals(forms) == 0.0
    for hook in ("is_parenthetical", "expand", "is_match"):
        with pytest.raises(SourceTypeError):
            find_parentheticals(forms, **{hook: "no"})


def test_flags_of_the_functions():
    words = ["the", "cat", "and", "the", "dog"]
    flags = [True, False, False, True, False]
    assert calc_water(words, flags=flags) == 40.0
    assert calc_water(words, is_water_word=lambda word: True, flags=flags) == 40.0
    assert calc_water(words, stopwords=["and"], flags=flags) == 20.0
    assert find_nausea_words(words, top_n=2, flags=flags) == {"cat": 1, "and": 1}
    assert calc_academic_nausea(words, top_n=2, flags=flags) == 40.0
    marks = [False, False, True, False, True]
    assert find_parentheticals(words, phrases=["and the"], flags=marks) == [(2, 4), (4, 5)]
    found = find_parentheticals(words, is_parenthetical=lambda word: True, flags=marks)
    assert found == [(2, 3), (4, 5)]
    assert calc_parentheticals(words, phrases=["and the"], flags=marks) == 40.0


@pytest.mark.parametrize(
    ("flags", "error", "match"),
    [
        ("yes", SourceTypeError, "list of booleans, not str$"),
        ([1, 0, 0], SourceTypeError, "list of booleans, not int$"),
        ([True], ParameterError, "one per word: 1 for 3 words$"),
    ],
)
def test_functions_check_their_flags(flags, error, match):
    words = ["the", "cat", "ran"]
    calls = [
        lambda: calc_water(words, flags=flags),
        lambda: find_nausea_words(words, flags=flags),
        lambda: calc_academic_nausea(words, flags=flags),
        lambda: find_parentheticals(words, flags=flags),
        lambda: calc_parentheticals(words, flags=flags),
    ]
    for call in calls:
        with pytest.raises(error, match=match):
            call()


class ContextStyle(StyleStats):
    """Flags in context: "like" is a stopword and water before "that", the first "well" is
    parenthetical"""

    def doc_flags(self, document):
        words = self.doc_words(document)
        stop = tuple(
            word in STOPWORDS or (word == "like" and following == "that")
            for word, following in zip(words, (*words[1:], ""), strict=True)
        )
        first = tuple(position == 0 and word == "well" for position, word in enumerate(words))
        return WordFlags(stopword=list(stop), water=stop, parenthetical=first)


CONTEXT_TEXT = "Well, I like it like that, well"


def test_flags_of_a_subclass():
    style = ContextStyle(CONTEXT_TEXT)
    assert style._flags == WordFlags(
        (False, False, False, True, True, False, False),
        (False, False, False, True, True, False, False),
        (True, False, False, False, False, False, False),
    )
    assert style.water == pytest.approx(100 * 2 / 7)
    assert style.nausea_words() == {"well": 2, "i": 1, "like": 1, "that": 1}
    assert style.academic_nausea == pytest.approx(100 * 5 / 7)
    assert style.parentheticals == pytest.approx(100 / 7)
    assert style.markers()["parentheticals"] == ("well",)
    assert ContextStyle(CONTEXT_TEXT, stopwords=["i"]).water == pytest.approx(100 / 7)
    assert StyleStats(CONTEXT_TEXT)._flags == WordFlags()


def test_flags_of_the_forms_only():
    style = ContextStyle(CONTEXT_TEXT, words_extractor=WordsExtractor())
    assert style.water == 0.0
    assert style.nausea_words()["it"] == 1
    assert style.parentheticals == pytest.approx(100 / 7)


@pytest.mark.parametrize(
    ("flags", "value"),
    [
        (None, "NoneType"),
        ((True,) * 7, "tuple"),
        (WordFlags(stopword=(True,)), "1 in stopword"),
        (WordFlags(water="abcdefg"), "str in water"),
        (WordFlags(parenthetical=[1] * 7), "int in parenthetical"),
    ],
)
def test_flags_hook_checked(flags, value):
    class Wrong(StyleStats):
        def doc_flags(self, document):
            return flags

    message = (
        f"doc_flags of Wrong must return WordFlags of 7 booleans in every check, not {value}$"
    )
    with pytest.raises(SourceTypeError, match=message):
        Wrong(CONTEXT_TEXT).get_stats()


def test_flags_on_first_use():
    class Counted(ContextStyle):
        calls = 0

        def doc_flags(self, document):
            Counted.calls += 1
            return super().doc_flags(document)

    style = Counted(CONTEXT_TEXT)
    style.keyword_density("well")
    assert Counted.calls == 0
    style.get_stats()
    style.markers()
    assert Counted.calls == 1
    assert style._flags_document is None
