import gc
import re
import subprocess
import sys
import unicodedata
import weakref

import numpy as np
import pandas as pd
import pytest

from anyts import CharNgramsExtractor, SentsExtractor, WordsExtractor
from anyts.document import to_document
from anyts.exceptions import ParameterError, SourceTypeError
from anyts.extractors import (
    NUMBER_PATTERN,
    Extractor,
    FixedSentsExtractor,
    FixedWordsExtractor,
    _word_pattern,
    iter_part_sents,
    split_paragraphs,
)
from anyts.utils import BLANK_LINE

TEXT = (
    "Thesauri are a special class of lexicographic resources marked by the following"
    " features: the completeness of the meanings of the vocabulary of a language or of its"
    " segments; the thematic, or ideographic, ordering of the meanings of the words. The"
    " difference between thesauri and formal ontologies lies in the turn to the sphere of"
    " lexical meanings, in the relations not only between the meanings and the words that"
    " express them, but also between the meanings themselves (the record of various semantic"
    " relations inside the dictionary)."
)


def test_extractor_is_abstract():
    with pytest.raises(TypeError):
        Extractor()  # type: ignore[abstract]


@pytest.mark.parametrize(
    "mark", ["\u0301", "\u0903", "\u20dd", "\U000e0100", "\u00ad", "\u200c", "\u200d"]
)
def test_word_pattern_continues_with_marks_and_joiners(mark):
    assert _word_pattern().fullmatch(f"a{mark}b")
    assert _word_pattern().findall(f"{mark}ab") == ["ab"]


@pytest.mark.parametrize("char", ["\u200b", "\ufeff", "-", "'", " "])
def test_word_pattern_breaks_at_other_characters(char):
    assert _word_pattern().findall(f"a{char}b") == ["a", "b"]


def test_word_pattern_built_on_first_use():
    code = (
        "from anyts import extractors; "
        "print(extractors._word_pattern.cache_info().currsize); "
        "extractors.WordsExtractor().extract('cat'); "
        "print(extractors._word_pattern.cache_info().currsize)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.split() == ["0", "1"]


@pytest.mark.parametrize(
    "extractor",
    [
        SentsExtractor,
        WordsExtractor,
        CharNgramsExtractor,
        lambda: CharNgramsExtractor(within_words=True),
    ],
)
def test_extractor_freed_without_gc(extractor):
    gc.disable()
    try:
        instance = extractor()
        instance.extract(TEXT)
        ref = weakref.ref(instance)
        del instance
        assert ref() is None
    finally:
        gc.enable()


class TestSentsExtractor:
    def test_extract(self):
        se = SentsExtractor()
        assert se.extract(TEXT) == se.sents
        assert len(se.sents) == 2
        assert se.sents[0].startswith("Thesauri are")
        assert se.sents[1].startswith("The difference")
        assert se.tokenizer is None

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (
                "It rains. Does it? Yes! Well… Go.",
                ("It rains.", "Does it?", "Yes!", "Well…", "Go."),
            ),
            ('He said "Stop." Then he left.', ('He said "Stop."', "Then he left.")),
            ("(See above.) Next one.", ("(See above.)", "Next one.")),
            ("One.\n\nTwo!?  Three", ("One.", "Two!?", "Three")),
            ("It costs 3.5 units, i.e.nothing.", ("It costs 3.5 units, i.e.nothing.",)),
            ("He paused . . . then left. Fine.", ("He paused . . .", "then left.", "Fine.")),
            ("Really? ! No.", ("Really? !", "No.")),
            ("... So it began. Yes. !", ("... So it began.", "Yes. !")),
            ("\tHello. World\n", ("Hello.", "World")),
            ("?!", ("?!",)),
            ("", ()),
        ],
    )
    def test_extract_default(self, text, expected):
        assert SentsExtractor().extract(text) == expected

    @pytest.mark.parametrize(
        ("tokenizer", "expected"),
        [(None, 2), (re.compile(r"[;.]"), 3), (str.splitlines, 1)],
    )
    def test_extract_tokenizer(self, tokenizer, expected):
        assert len(SentsExtractor(tokenizer=tokenizer).extract(TEXT)) == expected

    def test_extract_drops_empty(self):
        se = SentsExtractor(tokenizer=re.compile(r"[.]"))
        assert se.extract("The cat sleeps. The dog barks.") == ("The cat sleeps", "The dog barks")
        assert se.extract("...") == ()
        assert SentsExtractor(tokenizer=re.compile(r"\n")).extract("Cat.\n\n\nDog.") == (
            "Cat.",
            "Dog.",
        )

    def test_extract_strips(self):
        assert SentsExtractor(max_len=6).extract("\tHello. World\n") == ("Hello.", "World")
        assert SentsExtractor(tokenizer=str.splitlines).extract(" One. \n\t\n Two ") == (
            "One.",
            "Two",
        )

    @pytest.mark.parametrize(("min_len", "expected"), [(300, 0), (250, 1)])
    def test_extract_min_len(self, min_len, expected):
        assert len(SentsExtractor(min_len=min_len).extract(TEXT)) == expected

    @pytest.mark.parametrize(("max_len", "expected"), [(250, 1), (200, 0)])
    def test_extract_max_len(self, max_len, expected):
        assert len(SentsExtractor(max_len=max_len).extract(TEXT)) == expected

    @pytest.mark.parametrize(
        ("min_len", "max_len", "message"),
        [
            (10, 5, "The minimum sentence length is greater than the maximum"),
            (-1, 0, "The sentence length bounds cannot be negative"),
            (0, -1, "The sentence length bounds cannot be negative"),
            (1.5, 0, "The min_len must be an integer, not float"),
            (0, "3", "The max_len must be an integer, not str"),
        ],
    )
    def test_length_bounds(self, min_len, max_len, message):
        with pytest.raises(ParameterError, match=f"^{message}$"):
            SentsExtractor(min_len=min_len, max_len=max_len)

    @pytest.mark.parametrize("tokenizer", [666, ["a", "b"], {"a": "b"}, lambda text: 42])
    def test_extract_type_error(self, tokenizer):
        with pytest.raises(SourceTypeError):
            SentsExtractor(tokenizer=tokenizer).extract(TEXT)

    def test_extract_not_a_string(self):
        with pytest.raises(SourceTypeError, match=r"^A text string is expected, not int$"):
            SentsExtractor().extract(42)  # type: ignore[arg-type]

    def test_tokenizer_returns_strings(self):
        with pytest.raises(SourceTypeError, match=r"^The tokenizer must return strings, not int$"):
            SentsExtractor(tokenizer=lambda text: ["One.", 2]).extract(TEXT)

    def test_tokenizer_errors_propagate(self):
        def failing(text):
            raise KeyError("the tokenizer's own error")

        with pytest.raises(KeyError):
            SentsExtractor(tokenizer=failing).extract(TEXT)

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Notes without a dot\n\nThe cat sleeps", ("Notes without a dot", "The cat sleeps")),
            ("One\n \t\nTwo\r\n\r\nThree\n\n\n\nFour", ("One", "Two", "Three", "Four")),
            ("A list\n- one\n- two", ("A list\n- one\n- two",)),
            ("\n\nOne\n\n", ("One",)),
        ],
    )
    def test_blank_line_ends_a_sentence(self, text, expected):
        assert SentsExtractor().extract(text) == expected

    def test_blank_line_ends_a_sentence_of_any_tokenizer(self):
        parts = []

        def tokenizer(text):
            parts.append(text)
            return [text]

        class Whole(SentsExtractor):
            def sentenize(self, text):
                return [text]

        text = "One, two\n\nthree, four"
        assert SentsExtractor(tokenizer=tokenizer).extract(text) == ("One, two", "three, four")
        assert parts == ["One, two", "three, four"]
        assert SentsExtractor(tokenizer=re.compile(r", ")).extract(text) == (
            "One",
            "two",
            "three",
            "four",
        )
        assert Whole().extract(text) == ("One, two", "three, four")

    def test_closing_marks(self):
        """A sentence ends after a final mark and any closing quotes and brackets"""
        text = 'He said "stop.") Then he left. \u00abYes!\u00bb\u201d Fine.'
        assert SentsExtractor().extract(text) == (
            'He said "stop.")',
            "Then he left.",
            "\u00abYes!\u00bb\u201d",
            "Fine.",
        )

    def test_sentenize_hook(self):
        class LineSents(SentsExtractor):
            def sentenize(self, text):
                return text.splitlines()

        assert LineSents().extract("One. Two.\nThree") == ("One. Two.", "Three")
        assert LineSents(tokenizer=re.compile(r"\. ")).extract("One. Two.\nThree") == (
            "One",
            "Two.\nThree",
        )


class TestWordsExtractor:
    def test_extract(self):
        we = WordsExtractor()
        assert we.extract(TEXT) == we.words
        assert len(we.words) == 85
        assert we.words[:3] == ("Thesauri", "are", "a")
        assert we.tokenizer is None

    def test_extract_default_tokenizer(self):
        text = "A well-known, don't: 3.5% of 1,500 — naïve _x_!"
        assert WordsExtractor().extract(text) == (
            "A",
            "well",
            "known",
            "don",
            "t",
            "3",
            "5",
            "of",
            "1",
            "500",
            "naïve",
            "_x_",
        )

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (unicodedata.normalize("NFD", "naïve café"), ("nai\u0308ve", "cafe\u0301")),
            ("हिन्दी भाषा", ("हिन्दी", "भाषा")),
            ("می\u200cخواهم", ("می\u200cخواهم",)),
            ("hy\u00adphen", ("hy\u00adphen",)),
            ("\ufeffThe cat", ("The", "cat")),
        ],
    )
    def test_extract_default_tokenizer_keeps_marks(self, text, expected):
        assert WordsExtractor().extract(text) == expected

    @pytest.mark.parametrize(
        ("tokenizer", "expected"),
        [(None, 85), (re.compile(r"[^\w]+"), 85), (str.split, 85)],
    )
    def test_extract_tokenizer(self, tokenizer, expected):
        assert len(WordsExtractor(tokenizer=tokenizer).extract(TEXT)) == expected

    @pytest.mark.parametrize("tokenizer", [666, ["a", "b"], {"a": "b"}])
    def test_extract_type_error(self, tokenizer):
        with pytest.raises(TypeError):
            WordsExtractor(tokenizer=tokenizer).extract(TEXT)

    def test_extract_not_a_string(self):
        with pytest.raises(SourceTypeError, match=r"^A text string is expected, not list$"):
            WordsExtractor().extract(["the", "cat"])  # type: ignore[arg-type]

    @pytest.mark.parametrize("filter_punct", [True, False])
    def test_tokenizer_returns_strings(self, filter_punct):
        we = WordsExtractor(
            tokenizer=lambda text: to_document(text).tokens, filter_punct=filter_punct
        )
        with pytest.raises(
            SourceTypeError, match=r"^The tokenizer must return strings, not Token$"
        ):
            we.extract("The cat.")

    @pytest.mark.parametrize(
        ("ngram_range", "message"),
        [
            ((2, 1), "The lower N-gram bound is greater than the upper"),
            ((0, 1), "The lower N-gram bound must be greater than 0"),
            ((-1, 1), "The lower N-gram bound must be greater than 0"),
            (2, "The N-gram range must be a pair of integers"),
            ("12", "The N-gram range must be a pair of integers"),
            ((1, 2, 3), "The N-gram range must be a pair of integers"),
            ((1.0, 2), "The N-gram range must be a pair of integers"),
            ((1, 2.0), "The N-gram range must be a pair of integers"),
        ],
    )
    def test_ngram_range_error(self, ngram_range, message):
        with pytest.raises(ParameterError, match=f"^{message}$"):
            WordsExtractor(ngram_range=ngram_range)

    def test_ngram_range_stored_as_tuple(self):
        we = WordsExtractor(ngram_range=[1, 2])  # type: ignore[arg-type]
        assert we.ngram_range == (1, 2)
        assert we.extract("one two") == ("one", "two", "one_two")

    @pytest.mark.parametrize(
        ("min_len", "max_len", "message"),
        [
            (10, 5, "The minimum word length is greater than the maximum"),
            (-1, 0, "The word length bounds cannot be negative"),
            (0, -3, "The word length bounds cannot be negative"),
            (1.0, 0, "The min_len must be an integer, not float"),
            (0, True, "The max_len must be an integer, not bool"),
        ],
    )
    def test_length_bounds(self, min_len, max_len, message):
        with pytest.raises(ParameterError, match=f"^{message}$"):
            WordsExtractor(min_len=min_len, max_len=max_len)

    def test_stopwords_arrays(self):
        assert WordsExtractor(stopwords=pd.Series(["The"])).stopwords == frozenset({"the"})
        assert WordsExtractor(stopwords=np.array(["the", "a"])).stopwords == {"the", "a"}
        assert WordsExtractor(stopwords=np.array([], dtype=str)).stopwords is None

    def test_stopwords_in_nfd(self):
        # A word in NFD matches the stop words in NFC (fold_form)
        text = unicodedata.normalize("NFD", "Además vino")
        assert WordsExtractor(stopwords=["además"]).extract(text) == ("vino",)

    def test_stopwords_string(self):
        with pytest.raises(SourceTypeError, match=r"^The stopwords must be a list of strings"):
            WordsExtractor(stopwords="the")
        with pytest.raises(SourceTypeError, match=r"not list_iterator$"):
            WordsExtractor(stopwords=iter(["the"]))

    @pytest.mark.parametrize(
        ("stopwords", "message"),
        [
            ([1], "The stopwords must be a list of strings, not int"),
            (5, "The stopwords must be a list of strings, not int"),
        ],
    )
    def test_stopwords_not_strings(self, stopwords, message):
        with pytest.raises(SourceTypeError, match=f"^{message}$"):
            WordsExtractor(stopwords=stopwords)

    def test_stopwords_stored_as_frozenset(self):
        assert WordsExtractor(stopwords=["A", "b"]).stopwords == frozenset({"a", "b"})
        assert WordsExtractor(stopwords={"A", "b"}).stopwords == frozenset({"a", "b"})
        assert WordsExtractor(stopwords={"a": 1}).stopwords == frozenset({"a"})
        assert WordsExtractor(stopwords=[]).stopwords is None
        assert WordsExtractor().stopwords is None

    def test_extract_stopwords_case_insensitive(self):
        text = "The thesauri. A difference between the thesauri."
        assert WordsExtractor(stopwords=["THE", "a"]).extract(text) == (
            "thesauri",
            "difference",
            "between",
            "thesauri",
        )

    def test_extract_stopwords_after_lowercase(self):
        we = WordsExtractor(stopwords=["no", "and"], lowercase=True)
        text = "No money, and no friends. And no more."
        assert we.extract(text) == ("money", "friends", "more")

    @pytest.mark.parametrize(
        ("stopwords", "expected"),
        [(["the", "of", "a", "and"], 56), ({"meanings"}, 80)],
    )
    def test_extract_stopwords(self, stopwords, expected):
        assert len(WordsExtractor(stopwords=stopwords).extract(TEXT)) == expected

    @pytest.mark.parametrize(
        ("token", "is_number"),
        [
            ("100", True),
            ("-5", True),
            ("+7", True),
            ("−5", True),
            ("1990-1995", True),
            ("1,500.50", True),
            ("1.500,50", True),
            ("12/03/2020", True),
            ("3:30", True),
            ("10%", True),
            ("-5.5%", True),
            ("٣", True),
            ("3rd", False),
            ("1990s", False),
            ("x1", False),
            ("−x", False),
            ("5-year", False),
            ("word", False),
        ],
    )
    def test_extract_filter_nums(self, token, is_number):
        we = WordsExtractor(tokenizer=str.split, filter_nums=True)
        expected = ("word", "word") if is_number else ("word", token, "word")
        assert we.extract(f"word {token} word") == expected

    def test_extract_filter_punct(self):
        text = "What?! Yes!!! No... Word -- word … 5 % « quoted » “here” 100 € №"
        expected = ("What?!", "Yes!!!", "No...", "Word", "word", "5", "quoted", "“here”", "100")
        assert WordsExtractor(tokenizer=str.split).extract(text) == expected
        assert len(WordsExtractor(tokenizer=str.split, filter_punct=False).extract(text)) == 16

    def test_extract_drops_empty(self):
        we = WordsExtractor(tokenizer=re.compile(r"\W+"), filter_punct=False)
        assert we.extract("Hello, world.") == ("Hello", "world")
        assert we.extract("") == ()
        we = WordsExtractor(tokenizer=re.compile(" "), filter_punct=False)
        assert we.extract("one two \n three\t") == ("one", "two", "three\t")

    def test_extract_pattern_with_groups(self):
        we = WordsExtractor(tokenizer=re.compile(r"(,)|;"), filter_punct=False)
        assert we.extract("a,b;c") == ("a", ",", "b", "c")
        assert SentsExtractor(tokenizer=re.compile(r"(!)|\.")).extract("One. Two!") == (
            "One",
            "Two",
            "!",
        )

    def test_extract_use_lexemes_default(self):
        assert WordsExtractor(use_lexemes=True).extract("Cats sleep") == ("Cats", "sleep")

    @pytest.mark.parametrize(("min_len", "expected"), [(6, 37), (3, 68)])
    def test_extract_min_len(self, min_len, expected):
        assert len(WordsExtractor(min_len=min_len).extract(TEXT)) == expected

    @pytest.mark.parametrize(("max_len", "expected"), [(6, 53), (3, 39)])
    def test_extract_max_len(self, max_len, expected):
        assert len(WordsExtractor(max_len=max_len).extract(TEXT)) == expected

    def test_extract_ngram_range(self):
        we = WordsExtractor(ngram_range=(1, 3))
        assert len(we.extract(TEXT)) == 85 + 84 + 83
        assert "formal_ontologies_lies" in we.words
        assert WordsExtractor(ngram_range=(2, 2)).extract("one two three") == (
            "one_two",
            "two_three",
        )
        assert WordsExtractor(ngram_range=(2, 3)).extract("one") == ()

    def test_get_most_common(self):
        we = WordsExtractor()
        we.extract(TEXT)
        assert we.get_most_common(top_n=2) == [("the", 15), ("of", 9)]
        with pytest.raises(ParameterError, match=r"^The number of words must be greater than 0$"):
            we.get_most_common(top_n=0)
        with pytest.raises(ParameterError, match=r"^The top_n must be an integer, not float$"):
            we.get_most_common(top_n=2.0)  # type: ignore[arg-type]

    def test_hooks(self):
        class Language(WordsExtractor):
            number_pattern = re.compile(r"\d+(?:st|nd|rd|th)?")

            def tokenize(self, text):
                return text.split()

            def lemmatize(self, word):
                return word.lower().removesuffix("s")

        we = Language(filter_nums=True, use_lexemes=True)
        assert we.extract("The 3rd Cats, 5 dogs") == ("the", "cats,", "dog")
        assert Language(tokenizer=re.compile(r"\W+")).extract("3rd cats") == ("3rd", "cats")
        assert NUMBER_PATTERN.fullmatch("3rd") is None

    def test_static_hooks(self):
        class Upper(WordsExtractor):
            lemmatize = staticmethod(str.upper)

        assert Upper(use_lexemes=True).extract("cat dog") == ("CAT", "DOG")


class TestCharNgramsExtractor:
    text = "The cat slept  on the sill,\nand the dog - on the floor."

    def test_extract(self):
        ce = CharNgramsExtractor()
        ngrams = ce.extract(self.text)
        assert ngrams[:8] == ("Th", "he", "e ", " c", "ca", "at", "t ", " s")
        assert len(ngrams) == len(" ".join(self.text.split())) - 1
        assert ce.ngrams == ngrams
        assert ce.tokenizer is None
        assert CharNgramsExtractor(n=1).extract("ñu") == ("ñ", "u")
        assert CharNgramsExtractor(n=4).extract("ñu") == ()
        assert CharNgramsExtractor().extract("") == ()
        # The invisible separators that join nothing are left out, the joiners stay
        assert CharNgramsExtractor(n=3).extract("\ufeffca\u00adt\u200b \u2060s") == (
            "cat",
            "at ",
            "t s",
        )
        assert CharNgramsExtractor(n=3).extract("a\u200db") == ("a\u200db",)
        # A zero-width space parts the words, inside them too
        assert CharNgramsExtractor(within_words=True).extract("cat\u200bdog") == (
            "ca",
            "at",
            "do",
            "og",
        )
        assert CharNgramsExtractor(n=3).extract("cat\u200bdog")[2:4] == ("t d", " do")

    def test_lowercase(self):
        ce = CharNgramsExtractor(n=3, lowercase=True)
        assert ce.extract(self.text)[:6] == ("the", "he ", "e c", " ca", "cat", "at ")
        assert ce.get_most_common(top_n=2) == [("the", 4), ("he ", 4)]

    def test_within_words(self):
        ce = CharNgramsExtractor(n=4, lowercase=True, within_words=True)
        assert ce.extract(self.text) == ("slep", "lept", "sill", "floo", "loor")
        ce = CharNgramsExtractor(n=2, within_words=True, tokenizer=re.compile(r"[\s,.-]+"))
        assert ce.extract("Cat - ñu") == ("Ca", "at", "ñu")
        ce = CharNgramsExtractor(n=2, within_words=True, tokenizer=str.split)
        assert ce.extract("Cat ?! ñu") == ("Ca", "at", "ñu")
        ce = CharNgramsExtractor(n=3, within_words=True)
        assert ce.extract(unicodedata.normalize("NFD", "café")) == ("caf", "afe", "fe\u0301")

    def test_tokenize_hook(self):
        class Spaces(CharNgramsExtractor):
            def tokenize(self, text):
                return text.split(" ")

        assert Spaces(n=3, within_words=True).extract("don't go") == ("don", "on'", "n't")
        assert CharNgramsExtractor(n=3, within_words=True).extract("don't go") == ("don",)

    def test_errors(self):
        with pytest.raises(ParameterError, match=r"^The N-gram length must be greater than 0$"):
            CharNgramsExtractor(n=0)
        with pytest.raises(
            ParameterError, match=r"^The number of N-grams must be greater than 0$"
        ):
            CharNgramsExtractor().get_most_common(top_n=0)
        with pytest.raises(ParameterError, match=r"^The n must be an integer, not float$"):
            CharNgramsExtractor(n=2.0)  # type: ignore[arg-type]
        with pytest.raises(ParameterError, match=r"^The top_n must be an integer, not float$"):
            CharNgramsExtractor().get_most_common(top_n=1.5)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            CharNgramsExtractor(within_words=True, tokenizer=42).extract(self.text)
        for within_words in (False, True):
            with pytest.raises(SourceTypeError, match=r"^A text string is expected, not int$"):
                CharNgramsExtractor(within_words=within_words).extract(42)  # type: ignore[arg-type]


def test_fixed_extractors():
    sents = FixedSentsExtractor(["It rains.", "Yes!"])
    words = FixedWordsExtractor(("It", "rains"))
    assert sents.extract("any text") == sents.extract("") == ("It rains.", "Yes!")
    assert words.extract("any text") == ("It", "rains")
    assert isinstance(sents, SentsExtractor) and isinstance(words, WordsExtractor)
    with pytest.raises(SourceTypeError):
        FixedWordsExtractor("It rains")
    with pytest.raises(SourceTypeError):
        FixedSentsExtractor([1, 2])


def test_iter_part_sents():
    def by_periods(text):
        return [(m.start(), m.end(), m.group()) for m in re.finditer(r"[^.\s][^.]*\.?", text)]

    text = "One. Two\n\nThree. Four\n \n\n"
    assert list(iter_part_sents(by_periods, text)) == [
        (0, 4, "One."),
        (5, 8, "Two"),
        (10, 16, "Three."),
        (17, 21, "Four"),
    ]
    assert list(iter_part_sents(by_periods, "")) == []


@pytest.mark.parametrize(
    ("iter_sents", "text", "message"),
    [
        (None, "A b", r"^The sentence splitter must be callable, not NoneType$"),
        (lambda text: [], 5, r"^A text string is expected, not int$"),
        (lambda text: 5, "A b", r"^The sentence splitter must return an iterable object$"),
        (lambda text: [1], "A b", r"^The sentence splitter must give triples"),
        (lambda text: [(0, 9, "x")], "A b", r"ascending integer bounds inside the string"),
        (lambda text: [(2, 3, "b"), (0, 1, "A")], "A b", r"ascending integer bounds"),
    ],
)
def test_iter_part_sents_checks_its_arguments(iter_sents, text, message):
    with pytest.raises(SourceTypeError, match=message):
        list(iter_part_sents(iter_sents, text))


@pytest.mark.parametrize("switch", ["filter_punct", "filter_nums", "use_lexemes", "lowercase"])
def test_switches_of_the_words_are_bools(switch):
    with pytest.raises(ParameterError, match=r"must be a bool, not str$"):
        WordsExtractor(**{switch: "yes"})


@pytest.mark.parametrize("switch", ["lowercase", "within_words"])
def test_switches_of_the_ngrams_are_bools(switch):
    with pytest.raises(ParameterError, match=r"must be a bool, not str$"):
        CharNgramsExtractor(**{switch: "yes"})


def test_split_paragraphs():
    assert split_paragraphs("One. Two\n\n \nThree.\n\n\n") == ["One. Two", "Three."]
    assert split_paragraphs("One\nline") == ["One\nline"] and split_paragraphs(" \n\n ") == []
    # A blank line may hold whitespace and end with a carriage return
    assert split_paragraphs("One\n \nTwo") == ["One", "Two"]
    assert split_paragraphs("One\r\n\t\r\nTwo") == ["One", "Two"]
    # The other line breaks of Unicode, a paragraph separator, invisible characters on a blank line
    # as anySeg has them: the vertical tab and the form feed break a line, the separators of
    # anySeg (soft hyphen, joiners, control characters) leave a line blank
    for gap in (
        *("\r\r", "\u2029", "\u2028\u2028", "\x85\x85", "\n\u200b\n", "\n\ufeff\n"),
        *("\n\x0c", "\x0b\x0b", "\n\u00ad\n", "\n\u2060\u200d\x01\n", "\x0c\x0c"),
    ):
        assert split_paragraphs(f"One{gap}Two") == ["One", "Two"], repr(gap)
    for gap in ("\r\n", "\r", "\u2028", "\x85", "\x0c", "\x0b"):
        assert split_paragraphs(f"One{gap}Two") == [f"One{gap}Two"], repr(gap)
    # One match takes a run of blank lines, a line of separators alone among them
    text = "First paragraph.\n\n\u200b\n\n\ufeff\n\u2029Second paragraph."
    assert [match.group() for match in BLANK_LINE.finditer(text)] == [
        "\n\n\u200b\n\n\ufeff\n\u2029"
    ]
    assert SentsExtractor().extract(text) == ("First paragraph.", "Second paragraph.")
    assert SentsExtractor().extract("\ufeffOne.\n\n\u00ad\u2060Two\u200b") == ("One.", "Two")
    # A paragraph is stripped of the separators at its edges and is none without anything else
    assert split_paragraphs("\ufeffOne\u200b\n\n\u00ad\u2060") == ["One"]
    assert SentsExtractor().extract("Notes\u2029It rains") == ("Notes", "It rains")
    with pytest.raises(SourceTypeError, match=r"^A text string is expected, not int$"):
        split_paragraphs(5)


def test_words_with_marks_of_the_direction_of_text():
    assert WordsExtractor().extract("Visita la pa\u200egina\u200f de Ana\u200e.") == (
        "Visita",
        "la",
        "pa\u200egina",
        "de",
        "Ana",
    )
