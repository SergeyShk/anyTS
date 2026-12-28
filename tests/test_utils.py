import math
import os
import re
import string
import subprocess
import sys
import threading
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import pytest

from anyts.constants import MESSAGES
from anyts.document import get_tree, to_document
from anyts.exceptions import ParameterError, SourceError, SourceTypeError
from anyts.utils import (
    _PUNCTUATION_CATEGORIES,
    check_bool,
    check_callable,
    check_count_params,
    check_counts,
    check_integer,
    check_number,
    check_sequence,
    check_word,
    check_words,
    count_letters,
    count_words_by_spans,
    find_phrases,
    has_feature,
    has_words,
    in_order,
    is_finite_verb,
    is_infinitive,
    is_number,
    is_punctuation,
    safe_divide,
    safe_mean,
    shannon_entropy,
)
from tests.documents import parsed


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        (".", True),
        ("?!", True),
        ("!..", True),
        ("--", True),
        ("…", True),
        ("¿", True),
        ("¡", True),
        ("«", True),
        ("”", True),
        ("„", True),
        ("·", True),
        ("€", True),
        ("%", True),
        ("№", True),
        ("°", True),
        ("\u200b", True),
        ("\ufeff", True),
        ("\u200d", True),
        ("\ufe0f", True),
        ("\u0301", True),
        ("\u200b\u200b", True),
        ("", True),
        ("a", False),
        ("ñ", False),
        ("3", False),
        ("º", False),
        ("ʼ", False),
        ("no.", False),
        ("well-known", False),
        ("e\u0301", False),
        ("\ufeffStart", False),
        ("\ud83d", True),
        ("a\ud83d", False),
        ("٣", False),
    ],
)
def test_is_punctuation(token, expected):
    assert is_punctuation(token) is expected


def test_punctuation_categories():
    categories = {unicodedata.category(chr(code)) for code in range(sys.maxunicode + 1)}
    assert {category for category in categories if category[0] in "PSM"} | {"Cf", "Cs"} == (
        _PUNCTUATION_CATEGORIES
    )


def test_is_punctuation_ascii():
    assert is_punctuation(string.punctuation)
    assert not any(is_punctuation(char) for char in string.ascii_letters + string.digits)


@pytest.mark.parametrize(
    ("word", "expected"),
    [("cat", 3), ("well-known", 9), ("3rd", 2), ("ñu", 2), ("n.º", 2), ("", 0), ("42", 0)],
)
def test_count_letters(word, expected):
    assert count_letters(word) == expected


def test_count_letters_cached():
    count_letters.cache_clear()
    assert count_letters("cats") == count_letters("cats") == 4
    assert count_letters.cache_info().hits == 1
    assert count_letters.cache_info().misses == 1


def test_safe_divide():
    assert safe_divide(1, 4) == 0.25
    assert safe_divide(1, 0) == 0
    assert safe_divide(0, 0) == 0
    assert safe_divide(1.5, 0.0, default=-1) == -1
    assert math.isnan(safe_divide(1, 0, default=math.nan))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The cat sleeps", True),
        ("5 %", True),
        ("?!", False),
        ("...", False),
        ("«»", False),
        ("€ + %", False),
        ("   ", False),
        ("\u200b \ufeff", False),
        ("\u200b a", True),
        # Characters of no class: a bullet of private use, a control character
        ("\uf0b7 \x07", False),
        ("\uf0b7a", True),
        ("", False),
    ],
)
def test_has_words(text, expected):
    assert has_words(text) is expected


@pytest.mark.parametrize("value", [["the", "cat"], ("the",), []])
def test_check_sequence(value):
    assert check_sequence(value) is None


@pytest.mark.parametrize(("value", "name"), [(None, "NoneType"), (42, "int")])
def test_check_sequence_not_iterable(value, name):
    with pytest.raises(SourceTypeError, match=rf"^A list of words is expected, not {name}$"):
        check_sequence(value)
    with pytest.raises(SourceTypeError, match=rf"^A list of words is expected, not {name}$"):
        check_words(value)


def test_check_sequence_errors():
    with pytest.raises(SourceTypeError, match=r"^A list of texts is expected, not a string$"):
        check_sequence("the cat", "texts")
    for value in (b"the cat", bytearray(b"the")):
        with pytest.raises(SourceTypeError, match=r"^A list of words is expected, not a string$"):
            check_sequence(value)


@pytest.mark.parametrize("value", [iter([]), (word for word in "ab"), map(str.lower, "ab")])
def test_check_sequence_iterators(value):
    with pytest.raises(
        SourceTypeError, match=r"^A list of stopwords is expected, not an iterator$"
    ):
        check_sequence(value, "stopwords")


@pytest.mark.parametrize("value", [["the", "cat"], ("the",), []])
def test_check_words(value):
    assert check_words(value) is None


@pytest.mark.parametrize(
    ("value", "name"),
    [
        ({"the", "cat"}, "set"),
        (frozenset({"the"}), "frozenset"),
        ({"the": 1}, "dict"),
        (Counter(["the"]), "Counter"),
        ({"the": 1}.keys(), "dict_keys"),
    ],
)
def test_check_sequence_unordered(value, name):
    message = rf"^A list of words is expected, not {name}$"
    with pytest.raises(SourceTypeError, match=message):
        check_sequence(value)
    with pytest.raises(SourceTypeError, match=message):
        check_words(value)
    assert check_sequence(value, ordered=False) is None
    assert check_words(value, ordered=False) is None
    with pytest.raises(SourceTypeError, match=r"^The stopwords must be strings, not int$"):
        check_words({1}, "stopwords", ordered=False)


@pytest.mark.parametrize(
    ("value", "name"),
    [
        (np.array([["the", "cat"]]), "2-dimensional ndarray"),
        (np.array("the"), "0-dimensional ndarray"),
        (pd.DataFrame({"word": ["the", "cat"]}), "2-dimensional DataFrame"),
    ],
)
def test_check_sequence_tables(value, name):
    with pytest.raises(SourceTypeError, match=rf"^A list of words is expected, not a {name}$"):
        check_sequence(value, ordered=False)
    assert check_words(np.array(["the", "cat"])) is None
    assert check_words(pd.Series(["the", "cat"])) is None


def test_check_counts():
    assert check_counts(Counter(["the", "cat", "the"])) is None
    assert check_counts({"the": 2.5, "cat": np.int64(1)}) is None
    with pytest.raises(SourceTypeError, match=r"^A mapping of frequencies is expected, not list$"):
        check_counts(["the", "cat"])
    with pytest.raises(SourceTypeError, match=r"^The words must be strings, not int$"):
        check_counts({1: 2})
    for count, name in (("2", "str"), (None, "NoneType"), (True, "bool")):
        with pytest.raises(
            SourceTypeError, match=rf"^The frequencies must be numbers, not {name}$"
        ):
            check_counts({"the": count})
    for count in (-1, float("nan"), float("inf"), np.float64("-inf")):
        with pytest.raises(SourceError, match=r"^The frequencies must be finite and not negative"):
            check_counts({"the": count})
    assert check_counts({"the": 0}) is None


@pytest.mark.parametrize("value", [0.95, 1, np.float64(0.5), -3])
def test_check_number(value):
    assert check_number(value, "confidence level") is None


@pytest.mark.parametrize(
    ("value", "name"), [("0.95", "str"), (None, "NoneType"), (True, "bool"), ([0.5], "list")]
)
def test_check_number_errors(value, name):
    with pytest.raises(
        ParameterError, match=rf"^The confidence level must be a number, not {name}$"
    ):
        check_number(value, "confidence level")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -np.inf])
def test_check_number_not_finite(value):
    with pytest.raises(ParameterError, match=r"^The confidence level must be a finite number"):
        check_number(value, "confidence level")


def test_check_callable():
    assert check_callable(str.lower, "normalization") is None
    with pytest.raises(SourceTypeError, match=r"^The normalization must be callable, not int$"):
        check_callable(42, "normalization")


def test_check_words_errors():
    with pytest.raises(SourceTypeError, match=r"^The texts must be strings, not int$"):
        check_words(["the", 1], "texts")
    with pytest.raises(SourceTypeError, match=r"not a string$"):
        check_words("the cat")
    with pytest.raises(SourceTypeError, match=r"not an iterator$"):
        check_words(iter(["the"]))


@pytest.mark.parametrize("value", [5, 0, -3, np.int64(5)])
def test_check_integer(value):
    assert check_integer(value, "window size") is None


@pytest.mark.parametrize(
    ("value", "name"),
    [(5.0, "float"), (True, "bool"), ("5", "str"), (None, "NoneType"), (math.nan, "float")],
)
def test_check_integer_errors(value, name):
    with pytest.raises(ParameterError, match=rf"^The window size must be an integer, not {name}$"):
        check_integer(value, "window size")


def test_checks_with_a_message():
    """A message of a class takes the place of the English one, with the type of the value"""
    message = "Own: {type}"
    with pytest.raises(SourceTypeError, match=r"^Own: str$"):
        check_sequence("the cat", message=message)
    with pytest.raises(SourceTypeError, match=r"^Own: list_iterator$"):
        check_words(iter(["the"]), message=message)
    with pytest.raises(SourceTypeError, match=r"^Own: int$"):
        check_words(["the", 1], message=message)
    with pytest.raises(ParameterError, match=r"^Own: float$"):
        check_integer(5.0, "window size", message=message)
    with pytest.raises(ParameterError, match=r"^Own: int$"):
        check_bool(1, "flag", message=message)
    assert check_words(["the"], message=message) is None


def test_count_words_by_spans():
    starts = [0, 4, 10, 14, 20]
    assert count_words_by_spans(starts, [(0, 9), (10, 19), (20, 24)]) == [2, 2, 1]
    # A span without words is skipped, a word out of the spans is not counted
    assert count_words_by_spans(starts, [(0, 9), (9, 10), (20, 24)]) == [2, 1]
    assert count_words_by_spans([], [(0, 5)]) == []
    assert count_words_by_spans(starts, []) == []


def test_count_words_by_spans_of_an_array():
    spans = [(0, 9), (10, 19), (20, 24)]
    gapped = pd.Series([-5, 0, 4, 10, 14, 20]).iloc[1:]
    for starts in (np.array([0, 4, 10, 14, 20]), gapped):
        lengths = count_words_by_spans(starts, spans)
        assert lengths == [2, 2, 1]
        assert all(type(length) is int for length in lengths)


@pytest.mark.parametrize(("starts", "spans"), [(iter([0]), [(0, 5)]), ([0], "0-5"), (None, [])])
def test_count_words_by_spans_errors(starts, spans):
    with pytest.raises(SourceTypeError):
        count_words_by_spans(starts, spans)


def test_find_phrases_of_a_string():
    with pytest.raises(SourceTypeError, match="phrases"):
        find_phrases(["in", "fact"], "in fact")


def test_numbers():
    assert is_number("2020") and is_number("-5") and is_number("10%")
    assert not is_number("cat")
    # Thousands apart by a space, as in a token of anySeg, but no other spaced digits
    assert all(map(is_number, ["3 500", "1 000 000", "3\u00a0500", "3\u202f500", "-1 000,5"]))
    assert not any(map(is_number, ["35 00", "3 5", "10 %"]))
    roman = re.compile(r"[ivxlcdm]+")
    assert is_number("XIV", pattern=roman) and not is_number("2020", pattern=roman)


def test_in_order():
    assert in_order({"b", "a"}) == ("a", "b")
    assert in_order(["b", "a"]) == ("b", "a")
    assert in_order({"b": 1, "a": 2}) == ("a", "b")


def test_numbers_of_two_patterns_are_cached_apart():
    roman = re.compile(r"[ivxlcdm]+")
    assert not is_number("mix")
    assert is_number("mix", pattern=roman)
    assert not is_number("mix")


def test_has_feature():
    document = parsed(
        ["Children", "play", "who"],
        morphs=["Number=Plur", "Mood=Ind|VerbForm=Fin", "PronType=Int,Rel"],
    )
    children, play, who = get_tree(document).words
    assert has_feature(play, "VerbForm", "Fin")
    assert not has_feature(play, "VerbForm", "Inf")
    assert not has_feature(children, "Mood", "Ind")
    # A feature the word lacks has no value, not even an empty one
    assert not has_feature(children, "Mood", "")
    # One value of several
    assert has_feature(who, "PronType", "Rel") and not has_feature(who, "PronType", "Re")


def test_verb_forms():
    document = parsed(
        ["They", "will", "go", "to", "swim"],
        morphs=["Case=Nom", "VerbForm=Fin", "VerbForm=Fin", "", "VerbForm=Inf"],
        pos=["PRON", "AUX", "VERB", "PART", "VERB"],
    )
    words = get_tree(document).words
    assert [is_finite_verb(word) for word in words] == [False, False, True, False, False]
    assert [is_infinitive(word) for word in words] == [False, False, False, False, True]


def test_safe_mean():
    assert safe_mean([1, 2, 4]) == 7 / 3
    assert math.isnan(safe_mean([]))
    assert safe_mean([], default=0) == 0
    assert safe_mean(iter([1, 2])) == safe_mean(np.array([1.0, 2.0])) == 1.5
    assert safe_mean(iter([]), default=0) == safe_mean(np.array([]), default=0) == 0


def test_shannon_entropy():
    assert shannon_entropy({"a": 2, "b": 2}) == 1.0
    assert shannon_entropy(Counter("aab")) == -(
        2 / 3 * math.log2(2 / 3) + 1 / 3 * math.log2(1 / 3)
    )
    assert shannon_entropy({"a": 5}) == 0.0
    assert math.isnan(shannon_entropy({})) and math.isnan(shannon_entropy({"a": 0}))
    # A zero count is left out, as 0 log 0 = 0
    assert shannon_entropy({"a": 0, "b": 2}) == 0.0
    counts = Counter("aab")
    counts.subtract("aa")
    assert shannon_entropy(counts) == 0.0


@pytest.mark.parametrize("count", [-1, math.nan, math.inf])
def test_shannon_entropy_of_bad_counts(count):
    with pytest.raises(
        SourceError, match=r"^The frequencies must be finite and not negative, not "
    ):
        shannon_entropy({"a": count, "b": 2})


def test_check_word():
    check_word("cat")
    with pytest.raises(SourceTypeError, match=r"^The word must be a string, not list$"):
        check_word(["cat"])
    with pytest.raises(SourceTypeError, match=r"^The syllable must be a string, not int$"):
        check_word(1, "syllable")


class OnlyIterable:
    """Iterable again and again, with no length"""

    def __iter__(self):
        return iter(["the", "cat"])


def test_check_sequence_requires_a_length():
    with pytest.raises(SourceTypeError, match=r"^A list of words is expected, not OnlyIterable$"):
        check_sequence(OnlyIterable())
    check_sequence(range(3))


def test_find_phrases_checks_the_normalization():
    with pytest.raises(SourceTypeError, match=r"^The normalize must be callable, not int$"):
        find_phrases(["in", "fact"], ["in fact"], normalize=42)


def test_find_marks():
    from anyts.utils import find_marks

    words = ["So", "it", "is", "late", "very", "late"]
    assert find_marks("So, it is late - very late", words) == {1, 4}
    assert find_marks("So it is late very late", words) == frozenset()
    # A word the text does not hold is passed over
    assert find_marks("So, it is late", ["So", "cat", "it"]) == {2}
    # A word inside a longer one is no occurrence of it, a word glued to its neighbour is
    assert find_marks("Therefore, here we go", ["therefore", "here", "we", "go"]) == {1}
    assert find_marks("Anyway, way out", ["way", "out"]) == frozenset()
    assert find_marks("the wayside, way out", ["the", "way", "out"]) == {1}
    assert find_marks("I don't know, really", ["I", "do", "n't", "know", "really"]) == {4}
    # The hyphen of a hyphenated word is no mark, a dash is
    assert find_marks("The so-called experts", ["The", "so", "called", "experts"]) == frozenset()
    assert find_marks("The so - called experts", ["The", "so", "called", "experts"]) == {2}
    # Quotes and apostrophes are no marks, a comma beside a quote is
    title = ["after", "The", "Inspector", "a", "play"]
    assert find_marks("after «The Inspector», a play", title) == {3}
    assert find_marks('after "The Inspector" a play', title) == frozenset()
    assert find_marks("after „The Inspector“ a play", title) == frozenset()
    assert find_marks("l’homme", ["l", "homme"]) == frozenset()
    # The invisible separators are no marks
    for separator in "\u00ad\u200b\u2060\ufeff":
        assert find_marks(f"before{separator} the end", ["before", "the", "end"]) == frozenset()
    with pytest.raises(SourceTypeError):
        find_marks(5, words)
    with pytest.raises(SourceTypeError):
        find_marks("So", "So")


def test_find_paragraph_starts():
    from anyts.utils import find_paragraph_starts

    words = ["Notes", "It", "rains", "We", "stay"]
    for gap in ("\n\n", "\n \t\n", "\r\n\r\n", "\r\r", "\u2029", "\u2028\u2028", "\n\u200b\n"):
        text = f"Notes{gap}It rains.{gap}We stay"
        assert find_paragraph_starts(text, words) == {1, 3}, repr(gap)
        assert find_paragraph_starts(text, words, blank_lines=True) == {1, 3}, repr(gap)
    # A line break alone starts a paragraph unless blank_lines asks for a blank line
    for gap in ("\n", "\r\n", "\r", "\x85", "\u2028"):
        text = f"Notes{gap}It rains.{gap}We stay"
        assert find_paragraph_starts(text, words) == {1, 3}, repr(gap)
        assert find_paragraph_starts(text, words, blank_lines=True) == frozenset(), repr(gap)
    # A word the text does not hold starts no paragraph
    assert find_paragraph_starts("Notes\n\nIt rains.", ["Notes", "snows", "It"]) == {2}
    assert find_paragraph_starts("", []) == frozenset()
    with pytest.raises(SourceTypeError):
        find_paragraph_starts(5, words)
    with pytest.raises(SourceTypeError):
        find_paragraph_starts("Notes", "Notes")
    with pytest.raises(ParameterError, match=r"^The blank_lines must be a bool, not int$"):
        find_paragraph_starts("Notes", ["Notes"], blank_lines=1)


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_check_bool(value):
    check_bool(True, "switch")
    check_bool(np.True_, "switch")
    with pytest.raises(ParameterError, match=r"^The switch must be a bool"):
        check_bool(value, "switch")


def test_messages_are_read_only():
    with pytest.raises(TypeError):
        MESSAGES["no_words"] = "No words"  # type: ignore[index]


def test_check_tree_word():
    from anyts.utils import check_tree_word

    check_tree_word(get_tree(to_document("The cat")).words[0])
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not str$"):
        check_tree_word("cat")
    with pytest.raises(SourceTypeError, match=r"^Own: int$"):
        check_tree_word(5, message="Own: {type}")


def test_takes_word():
    from anyts.utils import takes_word, takes_words, unchecked

    word = get_tree(to_document("cat")).words[0]

    @takes_word
    def form(word, *, upper=False):
        return word.form.upper() if upper else word.form

    @takes_words
    def forms(words):
        return [word.form for word in words]

    assert (form(word), form(word, upper=True), forms(iter([word]))) == ("cat", "CAT", ["cat"])
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not str$"):
        form("cat")
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not str$"):
        forms([word, "cat"])
    with pytest.raises(SourceTypeError, match="words"):
        forms(5)
    assert unchecked(form) is not form and unchecked(forms)([]) == []


def test_messages_of_takes_word():
    from anyts.utils import takes_word, takes_words

    def form(word, *, messages=None):
        return word.form

    own = {"tree_word_type": "Не слово: {type}", "list_param": "Не список: {type}"}
    with pytest.raises(SourceTypeError, match=r"^Не слово: str$"):
        takes_word(form, messages=own)("cat")
    with pytest.raises(SourceTypeError, match=r"^Не список: int$"):
        takes_words(form, messages=own)(5)
    # The messages of a call come first
    with pytest.raises(SourceTypeError, match=r"^No word$"):
        takes_word(form, messages=own)("cat", messages={"tree_word_type": "No word"})
    with pytest.raises(SourceTypeError, match=r"^Не слово: str$"):
        takes_word(form, messages=own)("cat", messages={"list_param": "No list"})


def test_word_cache():
    from anyts.utils import word_cache

    calls = []

    @word_cache(2)
    def size(word):
        calls.append(word)
        return len(word)

    assert [size("cat"), size("cat"), size("dog")] == [3, 3, 3]
    assert calls == ["cat", "dog"] and size.cache_info().hits == 1
    size.cache_clear()
    assert size("cat") == 3 and calls == ["cat", "dog", "cat"]
    with pytest.raises(SourceTypeError, match=r"^The word must be a string, not list$"):
        size(["cat"])
    with pytest.raises(SourceTypeError, match=r"^Не строка: list$"):
        word_cache(2, message="Не строка: {type}")(len)(["cat"])


def test_load_once():
    from anyts.utils import load_once

    loads = []
    barrier = threading.Barrier(8)

    @load_once
    def load(name):
        loads.append(name)
        time.sleep(0.01)
        return [name]

    def first_use(name):
        barrier.wait()
        return load(name)

    with ThreadPoolExecutor(8) as pool:
        first, *others = pool.map(first_use, ["a"] * 8)
    assert all(other is first for other in others)
    assert load("b") == load(name="b") == ["b"]
    assert load(name="c") == ["c"]
    assert loads == ["a", "b", "b", "c"]
    load.cache_clear()
    assert load("a") is not first


def test_load_once_during_another_load():
    # What is loaded comes back at once while another thread loads
    from anyts.utils import load_once

    started, go = threading.Event(), threading.Event()

    @load_once
    def load(name):
        if name == "slow":
            started.set()
            go.wait(10)
        return [name]

    fast = load("fast")
    with ThreadPoolExecutor(2) as pool:
        slow = pool.submit(load, "slow")
        started.wait(10)
        try:
            assert pool.submit(load, "fast").result(5) is fast
        finally:
            go.set()
        assert slow.result(10) == ["slow"]


def test_load_once_calls_itself():
    from anyts.utils import load_once

    @load_once
    def load(size):
        return {"cat"} if size == "small" else load("small") | {"dog"}

    assert load("large") == {"cat", "dog"}


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_load_once_in_a_fork():
    # A process forked while another thread loads the resource loads its own
    script = """
import os, threading
from anyts.utils import load_once

started, go = threading.Event(), threading.Event()

@load_once
def load():
    if threading.current_thread() is not threading.main_thread():
        started.set()
        go.wait()
    return 7

thread = threading.Thread(target=load)
thread.start()
started.wait()
child = os.fork()
if not child:
    os._exit(load())
go.set()
thread.join()
print(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]))
"""
    command = [sys.executable, "-W", "ignore", "-c", script]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True)
    assert done.stdout == "7\n"


def test_unchecked():
    from anyts.syntax_stats import base_dep, get_words
    from anyts.utils import unchecked

    word = get_tree(to_document("The cat")).words[0]
    assert unchecked(base_dep)(word) == base_dep(word)
    assert unchecked(get_words)([word]) == get_words([word])
    # A value that is no TreeWord passes the unchecked function to the attribute it lacks
    with pytest.raises(AttributeError):
        unchecked(base_dep)("cat")
    assert unchecked(len) is len


def test_check_count_params():
    assert check_count_params(n_words=0, n_sents=np.int64(3)) is None
    with pytest.raises(ParameterError, match=r"^The n_sents cannot be negative$"):
        check_count_params(n_words=2, n_sents=-1)
    for count in (2.0, "2", True, None):
        with pytest.raises(ParameterError, match=r"^The n_words must be an integer, not "):
            check_count_params(n_words=count)
