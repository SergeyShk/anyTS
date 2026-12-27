import os
import random
import re
import subprocess
import sys
import unicodedata
from fractions import Fraction
from itertools import combinations, pairwise
from math import isnan
from typing import ClassVar

import anyseg
import numpy as np
import pandas as pd
import pytest
from anyseg import Document

from anyts.cohesion_stats import (
    CohesionStats,
    CohesionWord,
    Connector,
    ConnectorMatcher,
    Overlap,
    _count_sharing_pairs,
    _paragraph_breaks,
    _paragraph_sets,
    _sum_dice,
    calc_forward_overlap,
    calc_overlap,
    calc_overlaps,
    calc_proportional_overlap,
    calc_repetition,
    count_given,
    dice,
    dominant,
    read_connectors,
)
from anyts.constants import COHESION_STATS_DESC, MESSAGES
from anyts.document import to_document
from anyts.exceptions import DataFileError, ParameterError, SourceError, SourceTypeError
from anyts.extractors import SentsExtractor
from tests.documents import parsed


@pytest.mark.parametrize(
    ("sets", "adjacent", "expected"),
    [
        ([{"a"}, {"a"}, {"b"}], True, 0.5),
        ([{"a"}, {"a"}, {"b"}], False, 1 / 3),
        ([{"a"}], True, None),
        ([{"a", "b"}, {"b", "c"}], True, 1.0),
    ],
)
def test_calc_overlap(sets, adjacent, expected):
    value = calc_overlap(sets, adjacent=adjacent)
    assert isnan(value) if expected is None else value == pytest.approx(expected)


@pytest.mark.parametrize(
    ("sets", "adjacent", "expected"),
    [
        ([{"a", "b"}, {"b", "c"}], True, 0.5),
        ([{"a"}, {"a"}, {"b"}], False, 1 / 3),
        ([{"a"}], False, None),
        ([set(), set()], True, 0.0),
    ],
)
def test_calc_proportional_overlap(sets, adjacent, expected):
    value = calc_proportional_overlap(sets, adjacent=adjacent)
    assert isnan(value) if expected is None else value == pytest.approx(expected)


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ({"a", "b"}, {"b", "c"}, 0.5),
        ({"a"}, {"a"}, 1.0),
        ({"a"}, {"b"}, 0.0),
        (set(), set(), 0.0),
    ],
)
def test_dice(first, second, expected):
    assert dice(frozenset(first), frozenset(second)) == pytest.approx(expected)


def test_calc_overlaps_matches_the_direct_computation():
    rng = random.Random(17)
    sets = [frozenset(str(rng.randrange(12)) for _ in range(rng.randrange(5))) for _ in range(40)]
    adjacent = list(pairwise(sets))
    all_pairs = list(combinations(sets, 2))
    shared = [sum(1 for a, b in pairs if a & b) / len(pairs) for pairs in (adjacent, all_pairs)]
    dices = [
        sum(Fraction(2 * len(a & b), len(a) + len(b)) if a or b else 0 for a, b in pairs)
        / len(pairs)
        for pairs in (adjacent, all_pairs)
    ]
    overlap = calc_overlaps(sets)
    assert isinstance(overlap, Overlap)
    assert overlap.adjacent == calc_overlap(sets) == pytest.approx(shared[0])
    assert overlap.all == calc_overlap(sets, adjacent=False) == pytest.approx(shared[1])
    assert overlap.prop_adjacent == calc_proportional_overlap(sets)
    assert overlap.prop_adjacent == pytest.approx(float(dices[0]), rel=1e-15)
    assert overlap.prop_all == calc_proportional_overlap(sets, adjacent=False)
    assert overlap.prop_all == pytest.approx(float(dices[1]), rel=1e-15)


def test_sum_dice_exact():
    rng = random.Random(3)
    sets = [
        frozenset(f"w{rng.randrange(30)}" for _ in range(rng.randrange(1, 12))) for _ in range(60)
    ]
    exact = sum(
        (Fraction(2 * len(first & second), len(first) + len(second)))
        for first, second in combinations(sets, 2)
    )
    assert _sum_dice(sets) == pytest.approx(float(exact), rel=1e-15)


def test_sum_dice_does_not_depend_on_the_hash_seed():
    code = (
        "import random\n"
        "from anyts.cohesion_stats import _sum_dice\n"
        "rng = random.Random(5)\n"
        "sets = [frozenset(f'w{rng.randrange(400)}' for _ in range(rng.randrange(1, 25)))"
        " for _ in range(300)]\n"
        "print(repr(_sum_dice(sets)))\n"
    )
    values = {
        subprocess.run(
            [sys.executable, "-c", code],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("0", "1", "2", "3")
    }
    assert len(values) == 1


def test_calc_overlaps_without_the_proportional_half():
    sets = [{"a", "b"}, {"b", "c"}, {"d"}]
    overlap = calc_overlaps(sets, proportional=False)
    assert overlap.adjacent == calc_overlaps(sets).adjacent
    assert overlap.all == calc_overlaps(sets).all
    assert isnan(overlap.prop_adjacent)
    assert isnan(overlap.prop_all)


def test_calc_overlaps_of_a_single_sentence():
    assert all(isnan(value) for value in calc_overlaps([{"a"}]))


def test_count_sharing_pairs_in_blocks():
    sets = [frozenset({"a"}), frozenset({"a"}), frozenset({"b"}), frozenset({"a", "b"})]
    assert _count_sharing_pairs(sets) == _count_sharing_pairs(sets, block_size=2) == 4


def test_sum_dice_without_shared_elements():
    assert _sum_dice([frozenset({"a"}), frozenset({"b"}), frozenset()]) == 0


def test_count_given():
    assert count_given([["a", "b"], ["b", "c"], ["a"]]) == 2
    assert count_given([["a", "a", "a"]]) == 2
    assert count_given([]) == 0


@pytest.mark.parametrize(
    ("values", "expected"),
    [(["a", "b", "a"], "a"), (["a", "b"], "a"), ([], None)],
)
def test_dominant(values, expected):
    assert dominant(values) == expected
    assert dominant(pd.Series(values)) == expected


def test_dominant_of_an_array():
    assert dominant(np.array(["a", "b", "b"])) == "b"
    assert dominant(np.array([], dtype=str)) is None


@pytest.mark.parametrize(
    ("sents", "expected"),
    [
        ([["Pres"], ["Pres"], ["Past"]], 0.5),
        ([["Pres"], [], ["Pres"]], None),
        ([["Pres", "Past", "Past"], ["Past"]], 1.0),
        ([[], []], None),
    ],
)
def test_calc_repetition(sents, expected):
    value = calc_repetition(sents)
    assert isnan(value) if expected is None else value == pytest.approx(expected)


@pytest.mark.parametrize(
    "func",
    [calc_overlap, calc_proportional_overlap, calc_overlaps, count_given, calc_repetition],
)
def test_sentences_checked(func):
    with pytest.raises(SourceTypeError, match=r"^The \w+ must be a list, not str$"):
        func("the cat sleeps")
    with pytest.raises(SourceTypeError, match=r"not list_iterator$"):
        func(iter([["a"], ["b"]]))
    with pytest.raises(
        SourceTypeError, match=r"^An item of the \w+ must be a list of strings, not str$"
    ):
        func(["the cat", "the dog"])
    with pytest.raises(
        SourceTypeError, match=r"^An item of the \w+ must be a list of strings, not int$"
    ):
        func([[1, 2], [2]])
    with pytest.raises(SourceTypeError, match=r"^The \w+ must be a list, not set$"):
        func({frozenset({"a"}), frozenset({"b"})})


@pytest.mark.parametrize("func", [count_given, calc_repetition])
def test_ordered_sentences_checked(func):
    with pytest.raises(
        SourceTypeError, match=r"^An item of the sents must be a list of strings, not set$"
    ):
        func([{"a", "b"}, {"b"}])


def test_dominant_checked():
    with pytest.raises(SourceTypeError, match=r"^The values must be a list of strings, not str$"):
        dominant("Pres")
    with pytest.raises(SourceTypeError, match=r"^The values must be a list of strings, not set$"):
        dominant({"Pres", "Past"})
    with pytest.raises(SourceTypeError, match=r"^The values must be a list of strings, not int$"):
        dominant([1, 1])


CONNECTORS = {
    "and": ("additive", "primary"),
    "because": ("causal", "primary"),
    "before": ("temporal", "primary"),
    "after": ("temporal", "primary"),
    "so": ("causal", "primary"),
    "well": ("reformulative", "primary"),
    "still": ("concessive", "primary"),
    "however": ("adversative", "secondary"),
    "above all": ("additive", "secondary"),
    "as well as": ("additive", "secondary"),
    "on the other hand": ("adversative", "secondary"),
    "in addition": ("additive", "secondary"),
    "e.g.": ("reformulative", "secondary"),
    "Summing up": ("reformulative", "secondary"),
    "summing": ("reformulative", "secondary"),
}


class Matcher(ConnectorMatcher):
    """The context rules of a language, here on English words"""

    pos_tags = frozenset({*ConnectorMatcher.pos_tags, "PROPN"})
    pos_extra: ClassVar = {"summing": frozenset({"VERB"})}
    not_after_pos = frozenset({"DET"})
    start_only_pos = frozenset({"PROPN"})
    blocked_after: ClassVar = {"before": frozenset({"the", "a"}), "after": frozenset({"the"})}
    blocked_before: ClassVar = {"as well as": frozenset({"something"})}
    blocked_after_pos: ClassVar = {"above all": frozenset({"DET"})}
    not_at_start = frozenset({"well"})
    only_after: ClassVar = {"still": frozenset({"and", "but"})}


@pytest.fixture(scope="module")
def matcher():
    return Matcher(CONNECTORS)


def texts(found):
    return [connector.text for connector in found]


def test_find_longest_without_overlaps():
    found = ConnectorMatcher(CONNECTORS).find(
        ["On", "the", "other", "hand", "and", "in", "addition"]
    )
    assert found == [
        Connector(0, 0, 4, "on the other hand", "adversative", "secondary"),
        Connector(0, 4, 5, "and", "additive", "primary"),
        Connector(0, 5, 7, "in addition", "additive", "secondary"),
    ]


def test_find_by_the_normalized_forms():
    matcher = ConnectorMatcher(CONNECTORS)
    assert texts(matcher.find(["HOWEVER", "Summing", "UP"])) == ["however", "Summing up"]
    assert texts(matcher.find(["e", "g", "water"])) == ["e.g."]
    assert texts(matcher.find(["e.g.", "water"])) == ["e.g."]
    assert texts(matcher.find(["e.", "g.", "water"])) == ["e.g."]
    assert (
        texts(matcher.find(["e", "g.", "water"])) == texts(matcher.find(["e.", "g"])) == ["e.g."]
    )
    assert matcher.find(["e.", "water"]) == []
    spellings = {"e. g.": ("reformulative", "secondary"), "e.g.": ("additive", "primary")}
    for dictionary in (spellings, dict(reversed(spellings.items()))):
        both = ConnectorMatcher(dictionary)
        assert texts(both.find(["e.", "g."])) == ["e. g."]
        assert texts(both.find(["e.g."])) == ["e.g."]
    assert matcher.find(["and"], sent_index=3)[0].sent == 3
    # A connector in NFD matches the dictionary in NFC (fold_form)
    accented = ConnectorMatcher({"además": ("additive", "primary")})
    assert len(accented.find(["Adema\u0301s", "vino"])) == 1

    class Apostrophes(ConnectorMatcher):
        def normalize(self, text):
            return text.lower().replace("’", "'")

    assert texts(Apostrophes({"don't": ("adversative", "primary")}).find(["Don’t"])) == ["don't"]


def test_rules_are_empty_by_default():
    words = ["Well", "before", "the", "end", "and", "still"]
    pos = ["PROPN", "ADV", "DET", "NOUN", "CCONJ", "ADV"]
    assert texts(ConnectorMatcher(CONNECTORS).find(words)) == ["well", "before", "and", "still"]
    assert texts(ConnectorMatcher(CONNECTORS).find(words, pos=pos)) == ["before", "and", "still"]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("He left before the end", []),
        ("He left before noon", ["before"]),
        ("Before he left", ["before"]),
        ("After the rain", []),
        ("something as well as cats", ["well"]),
        ("As well as cats", ["as well as"]),
        ("Well he left", []),
        ("He did well", ["well"]),
        ("And still it rains", ["and", "still"]),
        ("Still it rains", ["still"]),
        ("It still rains", []),
    ],
)
def test_context_rules(matcher, text, found):
    assert texts(matcher.find(text.split())) == found


@pytest.mark.parametrize(
    ("text", "breaks", "found"),
    [
        # A mark cuts a connector off the neighbour its rule reads
        ("He left before the end", {3}, ["before"]),
        ("something as well as cats", {1}, ["as well as"]),
        ("It still rains", {1}, ["still"]),
        ("He left before the end", {2}, []),
        ("It still rains", {2}, []),
    ],
)
def test_context_rules_through_a_mark(matcher, text, breaks, found):
    assert texts(matcher.find(text.split(), breaks=breaks)) == found


def test_rules_read_through_the_marks_of_some_connectors():
    matcher = type("Through", (Matcher,), {"read_through_marks": frozenset({"before", "still"})})(
        CONNECTORS
    )
    assert matcher.find(["He", "left", "before", "the", "end"], breaks={3}) == []
    assert matcher.find(["It", "still", "rains"], breaks={1}) == []
    assert texts(matcher.find(["something", "as", "well", "as", "cats"], breaks={1})) == [
        "as well as"
    ]


def test_parts_of_speech_read_through_the_marks_of_some_connectors():
    class Through(ConnectorMatcher):
        not_after_pos = frozenset({"DET"})
        read_through_marks = frozenset({"before"})

    matcher = Through({"before": ("temporal", "primary")})
    assert matcher.find(["the", "before", "it"], pos=["DET", "ADV", "PRON"], breaks={1}) == []


def test_connectors_split_by_marks():
    class Split(ConnectorMatcher):
        split_by_marks = frozenset({"so that"})

    matcher = Split({"so that": ("causal", "primary"), "so": ("causal", "primary")})
    words = ["so", "that", "he", "left"]
    assert texts(matcher.find(words)) == ["so that"]
    assert texts(matcher.find(words, breaks={1})) == ["so"]
    assert texts(matcher.find(words, breaks={2})) == ["so that"]


def test_rules_of_the_parts_of_speech_through_a_mark(matcher):
    assert texts(matcher.find(["The", "before"], pos=["DET", "ADV"], breaks=[1])) == ["before"]
    words = ["Above", "all", "the", "rest"]
    pos = ["ADV", "ADV", "DET", "NOUN"]
    assert matcher.find(words, pos=pos) == []
    assert texts(matcher.find(words, pos=pos, breaks={2})) == ["above all"]


@pytest.mark.parametrize(
    ("breaks", "error"),
    [
        ("1", SourceTypeError),
        ([1.5], ParameterError),
        ([0], ParameterError),
        ([2], ParameterError),
    ],
)
def test_positions_of_the_marks_are_checked(matcher, breaks, error):
    with pytest.raises(error):
        matcher.find(["and", "so"], breaks=breaks)


@pytest.mark.parametrize(("words", "position"), [(["so"], 1), ([], 0)])
def test_positions_of_the_marks_in_a_sentence_of_fewer_than_two_words(matcher, words, position):
    with pytest.raises(
        ParameterError, match=r"^A sentence of fewer than two words has no positions"
    ):
        matcher.find(words, breaks={position})


def test_no_connector_starts_at_a_blocked_word(matcher):
    words = ["Before", "he", "left", "on", "the", "other", "hand"]
    assert texts(matcher.find(words)) == ["before", "on the other hand"]
    assert texts(matcher.find(words, blocked={0})) == ["on the other hand"]
    # A blocked word inside a connector does not block it
    assert texts(matcher.find(words, blocked={4})) == ["before", "on the other hand"]
    assert matcher.find(words, blocked=[0, 3]) == []


@pytest.mark.parametrize(
    ("blocked", "error", "message"),
    [
        ("1", SourceTypeError, r"^The positions of the words that start no connector must be a "),
        ([1.5], ParameterError, r"^The positions of .+ collection of integers, not float$"),
        (
            [-1],
            ParameterError,
            r"^A position of a word that starts no connector must be between 0 and 1, not -1$",
        ),
        (
            [2],
            ParameterError,
            r"^A position of a word that starts no connector must be between 0 and 1, not 2$",
        ),
    ],
)
def test_blocked_positions_are_checked(matcher, blocked, error, message):
    with pytest.raises(error, match=message):
        matcher.find(["and", "so"], blocked=blocked)
    with pytest.raises(ParameterError, match=r"^A sentence without words has no positions"):
        matcher.find([], blocked={0})


def test_rules_by_the_normalized_text_of_a_connector():
    class Rules(Subordinating):
        subordinators = frozenset({"as  Soon as"})
        blocked_after: ClassVar = {"Before": frozenset({"the"})}

    matcher = Rules({"As soon AS": ("temporal", "secondary"), "BEFORE": ("temporal", "primary")})
    (as_soon_as,) = matcher.find(["as", "soon", "as", "he", "came"])
    assert as_soon_as.text == "As soon AS" and matcher.is_subordinator(as_soon_as)
    assert matcher.find(["before", "the", "rain"]) == []
    with pytest.raises(SourceTypeError, match=r"^A Connector is expected, not str$"):
        matcher.is_subordinator("before")


def test_rules_of_the_parts_of_speech(matcher):
    words = ["The", "before", "and", "the", "after"]
    assert texts(matcher.find(words, pos=["DET", "ADV", "CCONJ", "DET", "ADV"])) == ["and"]
    assert texts(matcher.find(words)) == ["before", "and", "after"]
    assert texts(matcher.find(["So", "he", "left"], pos=["PROPN", "PRON", "VERB"])) == ["so"]
    assert matcher.find(["Ann", "So", "left"], pos=["PROPN", "PROPN", "VERB"]) == []
    assert texts(matcher.find(["summing"], pos=["VERB"])) == ["summing"]
    assert matcher.find(["and"], pos=["VERB"]) == []
    assert texts(matcher.find(["and"], pos=[None])) == ["and"]
    words = ["above", "all", "the", "text"]
    assert matcher.find(words, pos=["ADV", "ADV", "DET", "NOUN"]) == []
    assert texts(matcher.find(words)) == ["above all"]
    assert texts(matcher.find(["above", "all"], pos=["ADV", "ADV"])) == ["above all"]


def test_a_connector_of_punctuation():
    assert ConnectorMatcher({".": ("additive", "primary")}).find(["and", "so"]) == []


@pytest.mark.parametrize(
    ("connectors", "error", "message"),
    [
        (["and"], SourceTypeError, "must be a dictionary"),
        ({"and": "additive"}, SourceTypeError, "a pair of its class and kind: 'and'"),
        ({"and": ("additive",)}, SourceTypeError, "a pair of its class and kind"),
        ({1: ("additive", "primary")}, SourceTypeError, "a pair of its class and kind"),
        ({"and": ("additive", 1)}, SourceTypeError, "a pair of its class and kind"),
        ({"and": ("other", "primary")}, ParameterError, "Unknown class or kind"),
        ({"and": ("additive", "other")}, ParameterError, "Unknown class or kind"),
    ],
)
def test_matcher_errors(connectors, error, message):
    with pytest.raises(error, match=message):
        ConnectorMatcher(connectors)


def test_find_errors(matcher):
    with pytest.raises(SourceTypeError):
        matcher.find("and so")
    with pytest.raises(SourceTypeError):
        matcher.find(["and"], pos="CCONJ")
    with pytest.raises(ParameterError, match="as many as the words"):
        matcher.find(["and", "so"], pos=["CCONJ"])
    with pytest.raises(ParameterError, match="number of the sentence"):
        matcher.find(["The", "before"], sent_index=["DET", "ADV"])
    for sent_index in (None, "3", 1.5):
        with pytest.raises(ParameterError, match="number of the sentence"):
            matcher.find(["and"], sent_index=sent_index)


def test_find_parts_of_speech_of_another_type(matcher):
    with pytest.raises(SourceTypeError, match="must be a string or None, not"):
        matcher.find(["and"], pos=[89])


def test_own_classes_and_messages():
    class Own(ConnectorMatcher):
        classes = ("contrast",)
        kinds = ("single",)
        messages: ClassVar = {**MESSAGES, "connector_class": "Own: {cls} {kind}"}

    assert Own({"but": ("contrast", "single")}).find(["but"])[0].cls == "contrast"
    with pytest.raises(ParameterError, match=r"^Own: additive primary$"):
        Own({"and": ("additive", "primary")})
    with pytest.raises(ParameterError, match="lack the keys"):

        class Incomplete(ConnectorMatcher):
            messages: ClassVar = {"connector_pos": "No"}


def test_matcher_does_not_depend_on_the_hash_seed():
    code = (
        "from anyts.cohesion_stats import ConnectorMatcher\n"
        "m = ConnectorMatcher({'so': ('causal', 'primary'), 'so that': ('causal', 'secondary'),"
        " 'so-so': ('additive', 'primary'), 'so far': ('temporal', 'secondary')})\n"
        "print(m._by_first)"
    )
    outputs = {
        subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            check=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
        ).stdout
        for seed in ("0", "1", "2")
    }
    assert len(outputs) == 1


# The cat sat on the mat. It saw this bird. However, the bird and the cat slept.
CAT_TEXT = [
    ("The", "DET", "the", "PronType=Art", True),
    ("cat", "NOUN", "cat", "", True),
    ("sat", "VERB", "sit", "Aspect=Perf|Mood=Ind|Tense=Past", True),
    ("on", "ADP", "on", "", True),
    ("the", "DET", "the", "PronType=Art", True),
    ("mat", "NOUN", "mat", "", False),
    (".", "PUNCT", ".", "", True),
    ("It", "PRON", "it", "PronType=Prs", True),
    ("saw", "VERB", "see", "Aspect=Perf|Mood=Ind|Tense=Past", True),
    ("this", "DET", "this", "PronType=Dem", True),
    ("bird", "NOUN", "bird", "", False),
    (".", "PUNCT", ".", "", True),
    ("However", "ADV", "however", "", False),
    (",", "PUNCT", ",", "", True),
    ("the", "DET", "the", "PronType=Art", True),
    ("bird", "NOUN", "bird", "", True),
    ("and", "CCONJ", "and", "", True),
    ("the", "DET", "the", "PronType=Art", True),
    ("cat", "NOUN", "cat", "", True),
    ("slept", "VERB", "sleep", "Aspect=Imp|Mood=Ind|Tense=Past", False),
    (".", "PUNCT", ".", "", False),
]
CAT_STARTS = {0, 7, 12}
TEXT_CONNECTORS = {"however": ("adversative", "secondary"), "and": ("additive", "primary")}


def text_document(lemmas=True, pos=True):
    words, tags, lemma_list, morphs, spaces = (
        list(column) for column in zip(*CAT_TEXT, strict=True)
    )
    return parsed(
        words,
        spaces=spaces,
        pos=tags if pos else None,
        lemmas=lemma_list if lemmas else None,
        morphs=morphs,
        sent_starts=[i in CAT_STARTS for i in range(len(words))],
    )


class English(CohesionStats):
    @classmethod
    def load_connectors(cls):
        return TEXT_CONNECTORS


def test_cohesion_stats_counts():
    stats = CohesionStats(text_document())
    assert stats.words == (
        ("The", "cat", "sat", "on", "the", "mat"),
        ("It", "saw", "this", "bird"),
        ("However", "the", "bird", "and", "the", "cat", "slept"),
    )
    assert stats.lemmas[2] == ("however", "the", "bird", "and", "the", "cat", "sleep")
    assert (stats.n_sents, stats.n_words, stats.n_nouns) == (3, 17, 5)
    # It and this are pronouns, this a demonstrative; the article is neither
    assert (stats.n_pronouns, stats.n_demonstratives) == (2, 1)
    # cat, sit, mat | see, bird | however, bird, cat, sleep: bird and cat are given
    assert (stats.n_content_words, stats.n_given) == (9, 2)
    assert stats.n_connectors == 0 and stats.connector_spans == () and stats.c_connectors == {}
    assert stats.n_inter_connectors == 0


def test_cohesion_stats_metrics():
    stats = CohesionStats(text_document())
    values = stats.get_stats()
    assert list(values) == list(COHESION_STATS_DESC)
    # The nouns and the arguments share bird in the last pair, cat in the first and the last
    for name in ("noun", "argument", "content"):
        assert values[f"{name}_overlap_adjacent"] == 0.5
        assert values[f"{name}_overlap_all"] == 2 / 3
    assert values["content_overlap_prop_adjacent"] == pytest.approx((0 + 2 / 6) / 2)
    assert values["content_overlap_prop_all"] == pytest.approx((0 + 2 / 7 + 2 / 6) / 3)
    assert values["p_pronouns"] == 2 / 17 and values["p_demonstratives"] == 1 / 17
    assert values["pronoun_noun_ratio"] == 2 / 5 and values["p_given"] == 2 / 9
    # The tense repeats in both pairs, the aspect in the first only
    assert (values["tense_repetition"], values["aspect_repetition"]) == (1.0, 0.5)
    assert values["temporal_cohesion"] == 0.75
    assert stats.mood_repetition == 1.0
    assert all(values[name] == 0 for name in values if name.startswith("connectors"))
    # Only the first sentence has two after it: cat of cat, mat; of cat, mat; of cat, sit, mat
    assert (values["noun_overlap_2_sent"], values["argument_overlap_2_sent"]) == (0.5, 0.5)
    assert values["content_overlap_2_sent"] == 1 / 3
    # The text is one paragraph
    assert stats.n_paragraphs == 1
    assert all(isnan(values[f"{name}_overlap_para"]) for name in ("noun", "argument", "content"))


def test_forward_overlap():
    sets = [{"cat", "mat"}, {"dog"}, {"cat"}, {"dog", "mat"}]
    # No segment shares an element with the next; cat of the first is in the third, dog of
    # the second in the fourth
    assert calc_forward_overlap(sets) == 0.0
    assert calc_forward_overlap(sets, span=2) == 2 / 3
    assert calc_forward_overlap(sets, span=3) == 1.0
    assert isnan(calc_forward_overlap(sets, span=4)) and isnan(calc_forward_overlap([]))
    assert isnan(calc_forward_overlap([set(), {"cat"}]))
    assert calc_forward_overlap([["cat", "cat"], ["cat"]]) == 1.0
    for span in (0, -1):
        with pytest.raises(ParameterError, match=r"^The span must be greater than 0"):
            calc_forward_overlap(sets, span=span)
    with pytest.raises(ParameterError):
        calc_forward_overlap(sets, span=1.5)
    with pytest.raises(SourceTypeError):
        calc_forward_overlap("cat")


def paragraph_document(gap="\n\n", starts=(0, 5, 9)):
    # The cat slept . <gap> The cat ate . The dog ran .
    words = ["The", "cat", "slept", ".", gap, "The", "cat", "ate", ".", "The", "dog", "ran", "."]
    pos = ["DET", "NOUN", "VERB", "PUNCT", "SPACE", *["DET", "NOUN", "VERB", "PUNCT"] * 2]
    lemmas = [word.lower() for word in words]
    spaces = [True, True, False, True, False, True, True, False, True, True, True, False, False]
    sent_starts = [i in starts for i in range(len(words))]
    return parsed(words, spaces=spaces, pos=pos, lemmas=lemmas, sent_starts=sent_starts)


def test_paragraphs():
    stats = CohesionStats(paragraph_document())
    assert stats.n_paragraphs == 2 and not stats.blank_lines
    # The cat of the first paragraph is repeated in the second, the verbs are not
    assert (stats.noun_overlap_para, stats.content_overlap_para) == (1.0, 0.5)
    first = [
        word.paragraph_start for sent in stats.analyze(paragraph_document()) for word in sent[:1]
    ]
    assert first == [False, True, False]
    # A paragraph is a line, or a part between blank lines with blank_lines; a break inside a
    # sentence starts one too, as when a parser joins a heading to the next sentence
    for gap in ("\n", "\r\n", "\u2028"):
        document = paragraph_document(gap)
        assert CohesionStats(document).n_paragraphs == 2, repr(gap)
        assert CohesionStats(document, blank_lines=True).n_paragraphs == 1, repr(gap)
    for gap in ("\n\n", "\u2029"):
        document = paragraph_document(gap)
        assert CohesionStats(document, blank_lines=True).n_paragraphs == 2, repr(gap)
    with pytest.raises(ParameterError, match=r"^The blank_lines must be a bool, not str$"):
        CohesionStats(paragraph_document(), blank_lines="yes")
    # Whitespace after the last word starts nothing
    trailing = parsed(
        ["Rain", ".", "\n\n"],
        spaces=[False, False, False],
        pos=["NOUN", "PUNCT", "SPACE"],
        lemmas=["rain", ".", "\n\n"],
    )
    assert CohesionStats(trailing).n_paragraphs == 1
    inside = paragraph_document("\n", starts=(0, 9))
    assert CohesionStats(inside).n_paragraphs == 2
    assert [word.paragraph_start for word in CohesionStats(inside).analyze(inside)[0]] == [
        False,
        False,
        False,
        True,
        False,
        False,
    ]
    # The sentences of an extractor over the text keep the paragraphs
    assert CohesionStats(paragraph_document(), sents_extractor=SentsExtractor()).n_paragraphs == 2


def test_paragraphs_without_content_words():
    # 1 <\n> The cat slept . <\n> The cat ate . <\n> 2: the numbers of the lines join the
    # paragraphs after them, the last one the paragraph before it
    words = ["1", "\n", "The", "cat", "slept", ".", "\n", "The", "cat", "ate", ".", "\n", "2"]
    pos = ["NUM", "SPACE", *["DET", "NOUN", "VERB", "PUNCT", "SPACE"] * 2, "NUM"]
    document = parsed(
        words,
        spaces=[
            False,
            False,
            True,
            True,
            False,
            False,
            False,
            True,
            True,
            False,
            False,
            False,
            False,
        ],
        pos=pos,
        lemmas=[word.lower() for word in words],
        sent_starts=[i in (0, 7, 12) for i in range(len(words))],
    )
    stats = CohesionStats(document)
    assert stats.n_paragraphs == 2
    assert (stats.noun_overlap_para, stats.content_overlap_para) == (1.0, 0.5)
    only = parsed(
        ["1", "\n", "2"],
        spaces=[False] * 3,
        pos=["NUM", "SPACE", "NUM"],
        lemmas=["1", "\n", "2"],
    )
    assert CohesionStats(only).n_paragraphs == 1


def test_pickle_and_copy():
    """The object keeps its metrics and none of the sets they are computed from"""
    import copy
    import pickle

    stats = CohesionStats(text_document())
    assert [name for name in vars(stats) if name.startswith("_")] == []
    for clone in (pickle.loads(pickle.dumps(stats)), copy.copy(stats), copy.deepcopy(stats)):
        assert repr(clone.get_stats()) == repr(stats.get_stats())


def test_paragraphs_of_a_library():
    class Marked(CohesionStats):
        def analyze(self, source):
            return [
                [CohesionWord("cats", "cat", "NOUN", True, False, False, True, True)],
                [
                    CohesionWord(
                        "cats", "cat", "NOUN", True, False, False, True, True, paragraph_start=True
                    ),
                    # A paragraph may start inside a sentence
                    CohesionWord(
                        "dogs", "dog", "NOUN", True, False, False, True, True, paragraph_start=True
                    ),
                ],
            ]

    stats = Marked(text_document())
    # cat, cat and dog: the first paragraph shares its noun with the second, which does not
    assert stats.n_paragraphs == 3 and stats.noun_overlap_para == 0.5

    def word(text, noun=True, paragraph_start=False):
        pos = "NOUN" if noun else "VERB"
        return CohesionWord(
            text, text, pos, noun, False, False, noun, True, paragraph_start=paragraph_start
        )

    class Opened(CohesionStats):
        def analyze(self, source):
            # A start at the very first word opens no second paragraph
            return [
                [word("cat", paragraph_start=True), word("ran", noun=False)],
                [
                    word("cat", paragraph_start=True),
                    word("fat", noun=False),
                    word("sat", noun=False, paragraph_start=True),
                ],
                [word("dog", paragraph_start=True), word("cat")],
            ]

    stats = Opened(text_document())
    # cat ran | cat fat | sat | dog cat: the nouns of the parts, the rest among the content words
    assert stats.n_paragraphs == 4
    sents = [list(sent) for sent in stats.analyze(None)]
    nouns = [frozenset(word.lemma for word in sent if word.noun) for sent in sents]
    content = [frozenset(word.lemma for word in sent if word.content) for sent in sents]
    segments = {"noun": nouns, "argument": nouns, "content": content}
    paragraphs = _paragraph_sets(segments, _paragraph_breaks(sents))
    assert paragraphs["noun"] == [{"cat"}, {"cat"}, set(), {"dog", "cat"}]
    assert paragraphs["content"] == [{"cat", "ran"}, {"cat", "fat"}, {"sat"}, {"dog", "cat"}]
    # cat of the first part is in the second; the cat of the second is not in the third
    assert stats.noun_overlap_para == 1 / 2 and stats.content_overlap_para == 1 / 5
    # The same sentences in one paragraph give the overlap of their sentences
    assert stats.noun_overlap_2_sent == 1.0
    assert CohesionWord("a", "a", None, False, False, False, False, False).paragraph_start is False


def test_connectors():
    document = text_document()
    stats = English(document)
    assert stats.connector_spans == (
        Connector(2, 0, 1, "however", "adversative", "secondary"),
        Connector(2, 3, 4, "and", "additive", "primary"),
    )
    assert stats.c_connectors == {"and": 1, "however": 1}
    per_1000 = 1000 / 17
    assert stats.connectors == 2 * per_1000
    # However opens its sentence and links it to the ones before; and is inside
    assert stats.n_inter_connectors == 1
    assert stats.connectors_inter == stats.connectors_intra == per_1000
    assert stats.connectors_adversative == stats.connectors_additive == per_1000
    assert stats.connectors_primary == stats.connectors_secondary == per_1000
    assert stats.connectors_causal == 0
    # A dictionary given replaces that of the class
    assert CohesionStats(document, connectors={"and": ("additive", "primary")}).n_connectors == 1
    assert English(document, connectors={}).n_connectors == 0


def test_connectors_read_once_for_a_class():
    calls = []

    class Counted(CohesionStats):
        @classmethod
        def load_connectors(cls):
            calls.append(cls)
            return TEXT_CONNECTORS

    Counted(text_document())
    Counted(text_document())
    assert calls == [Counted]
    assert Counted.connector_matcher() is Counted.connector_matcher()
    assert calls == [Counted]

    class Own(ConnectorMatcher):
        pass

    class Child(Counted):
        connector_matcher_class = Own

    # A subclass builds its own matcher, of its own class
    assert type(Child.connector_matcher()) is Own
    assert type(Counted.connector_matcher()) is ConnectorMatcher
    assert calls == [Counted, Child]
    # A dictionary of the call is not kept
    own = Child.connector_matcher(connectors={"so": ("causal", "primary")})
    assert type(own) is Own and own.find(["So"]) and not own.find(["however"])
    assert Child.connector_matcher() is not own


def test_read_connectors(tmp_path):
    path = tmp_path / "connectors.tsv"
    path.write_text("connector\tclass\tkind\nenfin, là\tadditive\tsecondary\n", encoding="utf-8")
    connectors = read_connectors(path)
    assert connectors == {"enfin, là": ("additive", "secondary")} == read_connectors(str(path))
    with pytest.raises(TypeError):
        connectors["so"] = ("causal", "primary")
    path.write_text("connector\tclass\tkind\nso\tcausal\n", encoding="utf-8")
    with pytest.raises(DataFileError, match=r"^Line 2 of .*connectors\.tsv must be"):
        read_connectors(path)


class Subordinating(ConnectorMatcher):
    subordinators = frozenset({"as soon as"})


@pytest.mark.parametrize(
    ("words", "pos", "inter"),
    [
        # A subordinator opening a sentence starts a clause of that sentence
        (["When", "it", "came"], ["SCONJ", "PRON", "VERB"], 0),
        (["As", "soon", "as", "it", "came"], ["ADV", "ADV", "SCONJ", "PRON", "VERB"], 0),
        # So does a preposition, whose phrase belongs to the sentence
        (["Despite", "the", "rain"], ["ADP", "DET", "NOUN"], 0),
        # A connector of several words is not a subordinator by the tag of its first word
        (["That", "is", "it", "came"], ["SCONJ", "AUX", "PRON", "VERB"], 1),
        # Without a part of speech the place alone decides
        (["When", "it", "came"], [None, None, None], 1),
        (["However", "it", "came"], ["ADV", "PRON", "VERB"], 1),
    ],
)
def test_connectors_by_place(words, pos, inter):
    class Places(CohesionStats):
        connector_matcher_class = Subordinating

        @classmethod
        def load_connectors(cls):
            return {
                "when": ("temporal", "primary"),
                "as soon as": ("temporal", "secondary"),
                "despite": ("concessive", "secondary"),
                "that is": ("reformulative", "secondary"),
                "however": ("adversative", "secondary"),
            }

        def analyze(self, source):
            return [
                [
                    CohesionWord(word, word.lower(), tag, False, False, False, False, True)
                    for word, tag in zip(words, pos, strict=True)
                ]
            ]

    stats = Places(text_document())
    assert stats.n_connectors == 1 and stats.n_inter_connectors == inter
    assert stats.connectors_inter == inter * 1000 / len(words)
    assert stats.connectors_intra == (1 - inter) * 1000 / len(words)


def test_is_subordinator():
    matcher = Subordinating(
        {"as soon as": ("temporal", "secondary"), "when": ("temporal", "primary")}
    )
    when, as_soon_as = matcher.find(["when", "as", "soon", "as"])
    assert matcher.is_subordinator(when, pos="SCONJ") and not matcher.is_subordinator(
        when, pos="ADV"
    )
    assert matcher.is_subordinator(when, pos="ADP")
    assert not matcher.is_subordinator(when)
    assert matcher.is_subordinator(as_soon_as) and matcher.is_subordinator(as_soon_as, pos="ADV")


def test_parcellation_is_no_subordinator():
    class Parcellating(Subordinating):
        parcellation = frozenset({"because"})

    matcher = Parcellating({"because": ("causal", "primary"), "when": ("temporal", "primary")})
    because, when = matcher.find(["because", "when"])
    assert not matcher.is_subordinator(because, pos="SCONJ")
    assert matcher.is_subordinator(when, pos="SCONJ")
    with pytest.raises(SourceTypeError):
        type("Wrong", (ConnectorMatcher,), {"parcellation": frozenset({1})})


@pytest.mark.parametrize("name", ["classes", "kinds"])
def test_names_of_the_densities_by_place_are_reserved(name):
    with pytest.raises(ParameterError, match=r"cannot be named inter, intra"):
        type("Taken", (ConnectorMatcher,), {name: ("intra", "first", "inter")})


@pytest.mark.parametrize("name", ["subordinators", "read_through_marks", "split_by_marks"])
def test_lists_of_connectors_must_be_strings(name):
    with pytest.raises(SourceTypeError):
        type("Wrong", (ConnectorMatcher,), {name: "as soon as"})


def test_default_analysis_marks_the_words():
    document = parsed(
        ["However", ",", "the", "cat", "slept"],
        pos=["ADV", "PUNCT", "DET", "NOUN", "VERB"],
        lemmas=["however", ",", "the", "cat", "sleep"],
        sent_starts=[True, False, False, False, False],
    )
    assert [word.break_before for word in CohesionStats(document).analyze(document)[0]] == [
        False,
        True,
        False,
        False,
    ]


def test_lemma_of_a_word_in_nfc_and_in_nfd():
    # The same lemma in NFC and in NFD is one lemma (fold_form)
    words = ["Café", "frío", ".", unicodedata.normalize("NFD", "Café"), "caliente", "."]
    document = parsed(
        words,
        pos=["NOUN", "ADJ", "PUNCT", "NOUN", "ADJ", "PUNCT"],
        lemmas=[word.lower() for word in words],
        sent_starts=[True, False, False, True, False, False],
    )
    assert CohesionStats(document).noun_overlap_adjacent == 1.0


def test_word_info_keeps_its_own_mark_and_its_wrong_result():
    source = parsed(
        ["However", "the", "cat", "slept"],
        pos=["ADV", "DET", "NOUN", "VERB"],
        lemmas=["however", "the", "cat", "sleep"],
        sent_starts=[True, False, False, False],
    )

    class Marking(CohesionStats):
        def word_info(self, word):
            return super().word_info(word)._replace(break_before=word.form == "cat")

    class Dicts(CohesionStats):
        def word_info(self, word):
            return {"word": word.form}

    marked = [word.break_before for word in Marking(source).analyze(source)[0]]
    assert marked == [False, False, True, False]
    # An invisible separator glued to a word is no punctuation mark
    for text, marks in (("It came before\u200b the end", 0), ("It came before, the end", 1)):
        document = nouns(text)
        assert (
            sum(word.break_before for word in CohesionStats(document).analyze(document)[0])
            == marks
        )
    with pytest.raises(SourceTypeError, match=r"must return sentences of CohesionWord"):
        Dicts(source)


def test_marks_of_the_words_reach_the_matcher():
    class Before(ConnectorMatcher):
        blocked_after: ClassVar = {"before": frozenset({"the"})}

    def stats(break_before):
        class Marked(CohesionStats):
            connector_matcher_class = Before

            @classmethod
            def load_connectors(cls):
                return {"before": ("temporal", "primary")}

            def analyze(self, source):
                return [
                    [
                        CohesionWord(word, word, "ADV", False, False, False, False, True)._replace(
                            break_before=word == "the" and break_before
                        )
                        for word in ("it", "came", "before", "the", "end")
                    ]
                ]

        return Marked(text_document())

    # It came before, the end: the comma lets before count
    assert stats(False).n_connectors == 0 and stats(True).n_connectors == 1
    assert CohesionWord("a", "a", None, False, False, False, False, False).break_before is False


def test_blocked_words_reach_the_matcher():
    document = parsed(
        ["I", "wonder", "if", "it", "rains", "and", "if", "so"],
        pos=["PRON", "VERB", "SCONJ", "PRON", "VERB", "CCONJ", "SCONJ", "ADV"],
        lemmas=["I", "wonder", "if", "it", "rain", "and", "if", "so"],
        sent_starts=[True] + [False] * 7,
    )

    class Conditions(CohesionStats):
        @classmethod
        def load_connectors(cls):
            return {"if": ("conditional", "primary"), "and": ("additive", "primary")}

    class Questions(Conditions):
        def word_info(self, word):
            # An if after wonder opens an indirect question, no condition
            blocked = word.form == "if" and word.tree.words[word.index - 1].lemma == "wonder"
            return super().word_info(word)._replace(connector_blocked=blocked)

    assert texts(Conditions(document).connector_spans) == ["if", "and", "if"]
    assert texts(Questions(document).connector_spans) == ["and", "if"]
    assert Questions(document).connectors_conditional == 1000 / 8
    assert (
        CohesionWord("a", "a", None, False, False, False, False, False).connector_blocked is False
    )


def test_densities_by_the_classes_of_the_matcher():
    class Contrast(ConnectorMatcher):
        classes = ("contrast",)
        kinds = ("single",)

    class Own(CohesionStats):
        connector_matcher_class = Contrast

        @classmethod
        def load_connectors(cls):
            return {"however": ("contrast", "single")}

    stats = Own(text_document())
    assert stats.connectors == stats.connectors_contrast == stats.connectors_single == 1000 / 17
    assert not hasattr(stats, "connectors_causal")


def test_temporal_features():
    class Mood(CohesionStats):
        temporal_features = ("tense", "mood")

    assert Mood(text_document()).temporal_cohesion == 1.0


@pytest.mark.parametrize(
    "features",
    [("tense", "voice"), (), ("tense", "tense", "aspect"), "tense", ["tense"], (["tense"],)],
)
def test_temporal_features_must_be_distinct_known_ones(features):
    with pytest.raises(ParameterError, match=r"^The temporal features of Bad must be one or more"):
        type("Bad", (CohesionStats,), {"temporal_features": features})


def test_sentences_by_an_extractor():
    class Halves(SentsExtractor):
        def sentenize(self, text):
            return [text[:23], text[24:]]

    stats = CohesionStats(text_document(), sents_extractor=Halves())
    assert stats.words == (
        ("The", "cat", "sat", "on", "the", "mat"),
        ("It", "saw", "this", "bird", "However", "the", "bird", "and", "the", "cat", "slept"),
    )

    # A sentence the text does not hold is passed over, the words outside the sentences found
    # are left out
    class Dropping(SentsExtractor):
        def sentenize(self, text):
            return ["No such sentence", text[:23]]

    assert CohesionStats(text_document(), sents_extractor=Dropping()).words == (
        ("The", "cat", "sat", "on", "the", "mat"),
    )
    # A paragraph starts at the first word kept after a line break: Ok is too short a sentence
    text = "The cat sat on the mat today.\nOk. The dog ran in the park now."
    stats = CohesionStats(nouns(text), sents_extractor=SentsExtractor(min_len=5))
    assert stats.n_sents == 2 and stats.n_paragraphs == 2


def nouns(text, lemmas=True):
    """A document of a text whose words are nouns with their lower case for lemmas"""
    document = to_document(text)
    forms = document.column("form")
    document.set_columns(
        upos=["NOUN" if form.isalpha() else "PUNCT" for form in forms],
        lemma=[form.lower() if lemmas else None for form in forms],
    )
    return document


def test_default_word_info():
    source = parsed(
        ["My", "well", "-", "known", "Ann"],
        spaces=[True, False, False, True, False],
        pos=["DET", "ADJ", "PUNCT", "ADJ", "PROPN"],
        lemmas=["my", "well", "-", "know", "Ann"],
        morphs=["Poss=Yes", "Degree=Pos", "", "", ""],
        sent_starts=[True, False, False, False, False],
    )
    stats = CohesionStats(source)
    assert stats.n_words == 4 and stats.n_pronouns == 1
    # The parts of a word the tokenizer split at its hyphen are words of their own
    assert stats.words == (("My", "well", "known", "Ann"),)
    assert stats.lemmas == (("my", "well", "know", "ann"),)
    word = stats.analyze(source)[0][1]
    assert word == CohesionWord("well", "well", "ADJ", False, False, False, False, True)
    # A word without a lemma is lemmatized by its form
    document = nouns("Cats sleep. Dogs bark.", lemmas=False)
    document.set_columns(lemma=[None, "sleep", None, None, "bark", None])
    stats = CohesionStats(document)
    assert stats.lemmas == (("cats", "sleep"), ("dogs", "bark"))
    assert stats.noun_overlap_adjacent == 0 and stats.n_given == 0


def spanish_document():
    """A document whose multiword token del holds the words de and el"""
    document = Document.from_tokens(
        "Vino del pueblo.", [0, 5, 9, 15], [4, 8, 15, 16], words={1: ["de", "el"]}
    )
    document.set_columns(
        lemma=["Venir", "de", "el", "pueblo", "."],
        upos=["VERB", "ADP", "DET", "NOUN", "PUNCT"],
        feats=["Mood=Ind|Tense=Past", None, "Definite=Def", "Number=Sing", None],
    )
    return document


def test_words_of_universal_dependencies():
    stats = CohesionStats(spanish_document())
    assert stats.words == (("Vino", "de", "el", "pueblo"),)
    assert stats.lemmas == (("venir", "de", "el", "pueblo"),)
    assert (stats.n_nouns, stats.n_pronouns, stats.n_content_words) == (1, 0, 2)
    # The words of one token have no mark between them
    words = stats.analyze(spanish_document())[0]
    assert [word.break_before for word in words] == [False] * 4
    assert words[0].tense == "Past" and words[0].mood == "Ind"


def test_connectors_in_the_text_of_multiword_tokens():
    """A connector with a contraction is found in the text of the tokens, at the positions of the
    words"""

    class Spanish(CohesionStats):
        @classmethod
        def load_connectors(cls):
            return {
                "al contrario": ("adversative", "primary"),
                "del mismo modo": ("additive", "primary"),
                "pero": ("adversative", "primary"),
            }

    text = "Al contrario, vino pero no habló. Del mismo modo calló al final."
    document = anyseg.segment(text, lang="es")
    forms = document.column("form")
    document.set_columns(lemma=[form.lower() for form in forms], upos=["X"] * len(forms))
    stats = Spanish(document)
    assert stats.words[0][:3] == ("A", "el", "contrario")
    assert [(c.sent, c.start, c.end, c.text) for c in stats.connector_spans] == [
        (0, 0, 3, "al contrario"),
        (0, 4, 5, "pero"),
        (1, 0, 4, "del mismo modo"),
    ]
    words = stats.analyze(document)[0]
    assert [word.token for word in words[:3]] == ["Al", "", None]


def test_words_of_a_connector_of_several_words():
    """The words of a connector of several words refer to nothing and give no tense; a connector
    of one word keeps its features"""

    class Spanish(CohesionStats):
        @classmethod
        def load_connectors(cls):
            return {
                "es decir": ("reformulative", "primary"),
                "por lo tanto": ("causal", "primary"),
                "luego": ("temporal", "primary"),
            }

    text = "La comisión aplazó la decisión. Es decir, nadie votó. Por lo tanto, luego siguió."
    rows = [
        ("el", "DET", None),
        ("comisión", "NOUN", None),
        ("aplazar", "VERB", "Tense=Past"),
        ("el", "DET", None),
        ("decisión", "NOUN", None),
        (".", "PUNCT", None),
        ("ser", "AUX", "Mood=Ind|Tense=Pres"),
        ("decir", "VERB", "VerbForm=Inf"),
        (",", "PUNCT", None),
        ("nadie", "PRON", None),
        ("votar", "VERB", "Tense=Past"),
        (".", "PUNCT", None),
        ("por", "ADP", None),
        ("el", "DET", None),
        ("tanto", "PRON", None),
        (",", "PUNCT", None),
        ("luego", "ADV", None),
        ("seguir", "VERB", "Tense=Past"),
        (".", "PUNCT", None),
    ]
    document = anyseg.segment(text, lang="es")
    lemmas, tags, feats = zip(*rows, strict=True)
    document.set_columns(lemma=list(lemmas), upos=list(tags), feats=list(feats))
    stats = Spanish(document)
    assert [c.text for c in stats.connector_spans] == ["es decir", "por lo tanto", "luego"]
    # es decir gives no present tense, tanto is no pronoun, decir no content word
    assert stats.tense_repetition == 1
    assert (stats.n_pronouns, stats.n_content_words) == (1, 6)
    assert stats.lemmas[1] == ("ser", "decir", "nadie", "votar")


def test_words_of_a_connector_spelled_as_one_word():
    """A connector the dictionary spells as one word may cover several words of the text"""

    class Russian(CohesionStats):
        @classmethod
        def load_connectors(cls):
            return {"т.е.": ("reformulative", "primary")}

    rows = [
        ("он", "PRON", None),
        ("уйти", "VERB", "Tense=Past"),
        (".", "PUNCT", None),
        ("то", "PRON", None),
        ("есть", "VERB", "Tense=Pres"),
        ("он", "PRON", None),
        ("сбежать", "VERB", "Tense=Past"),
        (".", "PUNCT", None),
    ]
    document = anyseg.segment("Он ушёл. Т. е. он сбежал.", lang="ru")
    lemmas, tags, feats = zip(*rows, strict=True)
    document.set_columns(lemma=list(lemmas), upos=list(tags), feats=list(feats))
    stats = Russian(document)
    assert [(c.start, c.end) for c in stats.connector_spans] == [(0, 2)]
    assert (stats.tense_repetition, stats.n_pronouns) == (1, 2)


def test_parse_of_a_library():
    """A library that annotates a string in parse needs no analyze of its own"""

    class Annotated(CohesionStats):
        def parse(self, source):
            return spanish_document() if source == "Vino del pueblo." else super().parse(source)

    assert Annotated("Vino del pueblo.").words == (("Vino", "de", "el", "pueblo"),)
    with pytest.raises(SourceError, match=f"^{re.escape(MESSAGES['no_pos'])}$"):
        Annotated("Vino del pueblo")


def test_own_word_info_without_annotations():
    """A library that reads the features of the words itself turns the checks of the annotations
    off and keeps analyze; one that extends the default word_info keeps them"""

    class Lemmatized(CohesionStats):
        requires_pos = False
        requires_lemmas = False

        def word_info(self, word):
            lemma = word.form.lower().rstrip("s")
            return CohesionWord(word.form, lemma, "NOUN", True, False, False, True, True)

    stats = Lemmatized(text_document(pos=False, lemmas=False))
    assert stats.words
    assert stats.noun_overlap_adjacent > 0

    class Blocked(CohesionStats):
        def word_info(self, word):
            return super().word_info(word)._replace(connector_blocked=True)

    with pytest.raises(SourceError, match=f"^{re.escape(MESSAGES['no_pos'])}$"):
        Blocked(text_document(pos=False))
    with pytest.raises(SourceError, match=f"^{re.escape(MESSAGES['no_lemmas'])}$"):
        Blocked(text_document(lemmas=False))


def test_own_analysis():
    class Words(CohesionStats):
        def analyze(self, source):
            return [
                [
                    CohesionWord(word, word.lower(), None, True, False, False, True, True)
                    for word in sent.split()
                ]
                for sent in source.split(". ")
            ] + [[]]

    stats = Words("Cats sleep. Cats eat")
    assert stats.words == (("Cats", "sleep"), ("Cats", "eat"))
    assert stats.noun_overlap_adjacent == 1.0
    assert isnan(stats.tense_repetition) and isnan(stats.temporal_cohesion)


@pytest.mark.parametrize(
    ("source", "kwargs", "error", "message"),
    [
        (42, {}, SourceTypeError, MESSAGES["source_type"].format(type="int")),
        (None, {"sents_extractor": "x"}, SourceTypeError, MESSAGES["sents_extractor_type"]),
        (text_document(pos=False), {}, SourceError, MESSAGES["no_pos"]),
        (
            parsed(["cats", "\n\n", "sleep"], pos=["", "SPACE", ""], lemmas=["cat", "", "sleep"]),
            {},
            SourceError,
            MESSAGES["no_pos"],
        ),
        (text_document(lemmas=False), {}, SourceError, MESSAGES["no_lemmas"]),
        (
            parsed([".", "!"], pos=["PUNCT", "PUNCT"], lemmas=[".", "!"]),
            {},
            SourceError,
            MESSAGES["no_words"],
        ),
    ],
)
def test_cohesion_stats_errors(source, kwargs, error, message):
    with pytest.raises(error, match=f"^{re.escape(message)}$"):
        CohesionStats(text_document() if source is None else source, **kwargs)


@pytest.mark.parametrize(
    ("attributes", "message"),
    [
        ({"blocked_after": {"on": "top"}}, r"^A list of blocked_after is expected, not a string$"),
        ({"pos_tags": "ADV"}, r"^A list of pos_tags is expected, not a string$"),
        (
            {"only_after": [("so", {"and"})]},
            r"^The only_after of Ruled must be a mapping, not list$",
        ),
        ({"classes": {"causal"}}, r"^A list of classes is expected, not set$"),
    ],
)
def test_rules_of_a_matcher_checked_at_class_definition(attributes, message):
    with pytest.raises(SourceTypeError, match=message):
        type("Ruled", (ConnectorMatcher,), attributes)


def test_sentences_of_analyze_as_iterators():
    class Lazy(CohesionStats):
        def analyze(self, source):
            return ((word for word in sent) for sent in super().analyze(source))

    assert Lazy(text_document()).get_stats() == CohesionStats(text_document()).get_stats()
