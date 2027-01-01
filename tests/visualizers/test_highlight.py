import re
import unicodedata
from typing import ClassVar

import pandas as pd
import pytest
from anyseg import Document

from anyts.cohesion_stats import ConnectorMatcher
from anyts.document import get_tree, to_document
from anyts.exceptions import ParameterError, SourceError, SourceTypeError
from anyts.syntax_stats import calc_modifier_chains
from anyts.visualizers import Highlight, HighlightedText
from anyts.visualizers.highlight import (
    Sent,
    Word,
    calc_alliteration_runs,
    check_params,
    find_alliteration,
    find_chain_highlights,
    find_complex_words,
    find_connector_highlights,
    find_long_sents,
    find_phrase_highlights,
    find_split_predicate_highlights,
    find_words,
    get_doc_words,
    get_text_sents,
    group_words_by_sents,
    iter_doc_sents,
    split_segments,
    tokens_span,
)
from tests.documents import parsed

STOPWORDS = {"the", "a", "and"}


class Marks(HighlightedText):
    """A library of four layers: two of the words, one of a parse, one of the tags"""

    layers_desc: ClassVar[dict[str, str]] = {
        "long_sents": "long sentence",
        "stopwords": "stopword & co",
        "subjects": "subject",
        "nouns": "noun",
    }
    default_layers = ("long_sents", "subjects")
    layer_annotations: ClassVar[dict[str, tuple[str, ...]]] = {
        "subjects": ("deprel",),
        "nouns": ("upos", "lemma"),
    }
    layer_styles: ClassVar[dict[str, str]] = {
        "long_sents": "background: #fef9c3;",
        "stopwords": "background: #bae6fd;",
        "subjects": "border-bottom: 2px solid #7c3aed;",
    }
    css_prefix = "xx"

    def find(self, layer, words, sents, document):
        if layer == "long_sents":
            return [
                Highlight(sent.start, sent.end, layer, f"{sent.n_words} words")
                for sent in sents
                if sent.n_words >= 5
            ]
        if layer == "stopwords":
            return [Highlight(w.start, w.end, layer) for w in words if w.text.lower() in STOPWORDS]
        if layer == "subjects":
            return [
                Highlight(token.start, token.end, layer, "subject")
                for token in document.tokens
                if token.words[0].deprel == "nsubj"
            ]
        return [Highlight(w.start, w.end, layer, w.lemma) for w in words if w.pos == "NOUN"]


text = "The old cat sleeps on the mat and the dog eats. A bird sings."


def annotated(tags=True):
    """The text as a document with a parse, the tags and the lemmas made by hand"""
    words = ["The", "old", "cat", "sleeps", "on", "the", "mat", "and", "the", "dog", "eats", "."]
    words += ["A", "bird", "sings", "."]
    spaces = [True] * 10 + [False, True] + [True, True, False, False]
    heads = [2, 2, 3, 3, 3, 6, 4, 10, 9, 10, 3, 3, 13, 14, 14, 14]
    deps = ["det", "amod", "nsubj", "ROOT", "prep", "det", "pobj", "cc", "det", "nsubj", "conj"]
    deps += ["punct", "det", "nsubj", "ROOT", "punct"]
    pos = ["DET", "ADJ", "NOUN", "VERB", "ADP", "DET", "NOUN", "CCONJ", "DET", "NOUN", "VERB"]
    pos += ["PUNCT", "DET", "NOUN", "VERB", "PUNCT"]
    kwargs = {"pos": pos, "lemmas": [word.lower() for word in words]} if tags else {}
    return parsed(words, heads, deps, spaces=spaces, **kwargs)


def spans(ht, layer):
    return [ht.text[h.start : h.end] for h in ht.highlights if h.layer == layer]


def test_string():
    ht = Marks(text, layers="all")
    assert ht.text == text
    assert ht.layers == ("long_sents", "stopwords")
    assert spans(ht, "long_sents") == ["The old cat sleeps on the mat and the dog eats."]
    assert spans(ht, "stopwords") == ["The", "the", "and", "the", "A"]
    assert ht.counts == {"long_sents": 1, "stopwords": 5}
    assert repr(ht) == "Marks(counts={'long_sents': 1, 'stopwords': 5})"
    assert Marks(text).layers == ("long_sents",)


def test_document():
    document = annotated()
    ht = Marks(document, layers="all")
    assert ht.layers == ("long_sents", "stopwords", "subjects", "nouns")
    assert spans(ht, "subjects") == ["cat", "dog", "bird"]
    assert [h.note for h in ht.highlights if h.layer == "nouns"] == ["cat", "mat", "dog", "bird"]
    assert Marks(document).layers == ("long_sents", "subjects")
    # The same sentences from the parse and from the text
    assert spans(ht, "long_sents") == spans(Marks(text), "long_sents")


def test_document_without_the_tags():
    ht = Marks(annotated(tags=False), layers="all")
    assert ht.layers == ("long_sents", "stopwords", "subjects")


@pytest.mark.parametrize(
    ("layer", "requirement"),
    [("subjects", "dependency parse$"), ("nouns", "parts of speech, lemmas$")],
)
def test_layers_unavailable(layer, requirement):
    message = f"^The layer {layer} needs a document with the annotations: {requirement}"
    with pytest.raises(ParameterError, match=message):
        Marks(text, layers=layer)


def test_layers_unknown_column():
    message = r"^The layer subjects of Entities needs columns a document has not: 'DEP', 'ner'$"
    with pytest.raises(ParameterError, match=message):

        class Entities(Marks):
            layer_annotations: ClassVar[dict[str, tuple[str, ...]]] = {
                "subjects": ("DEP", "upos", "ner")
            }

    # The columns of a layer are a sequence of names, not a name alone
    for columns in ("upos", None, 5):
        with pytest.raises(ParameterError, match=rf"has not: {re.escape(repr(columns))}$"):
            type("Columns", (Marks,), {"layer_annotations": {"nouns": columns}})


def test_layers_selection():
    assert Marks(text, layers=["stopwords", "long_sents"]).layers == ("long_sents", "stopwords")
    assert Marks(text, layers=(layer for layer in ["stopwords"])).layers == ("stopwords",)
    with pytest.raises(
        ParameterError, match=r"^Unknown layer of the highlighting: rhymes\. Available layers: \("
    ):
        Marks(text, layers=["stopwords", "rhymes"])
    with pytest.raises(ParameterError, match=r"^Unknown layer"):
        Marks(text, layers=[["stopwords"]])
    with pytest.raises(ParameterError, match="list of names"):
        Marks(text, layers=5)


@pytest.mark.parametrize("source", [666, ["a", "b"], {"a": "b"}])
def test_source_type(source):
    with pytest.raises(SourceTypeError):
        Marks(source)


def test_source_without_words():
    with pytest.raises(SourceError):
        Marks("?! ...")


def test_base_class():
    # The core has no layers of its own: a library implements find
    assert HighlightedText(text).layers == ()

    class Unfinished(HighlightedText):
        layers_desc: ClassVar[dict[str, str]] = {"stopwords": "stopword"}

    with pytest.raises(NotImplementedError):
        Unfinished(text, layers="all")


def test_sentences_count_the_words_of_the_hook():
    class Units(Marks):
        def doc_words(self, document):
            return [word for word in super().doc_words(document) if word.text != "known"]

    sample = "A well-known old cat sleeps. It eats."
    assert Units(sample, layers="long_sents").counts == {"long_sents": 1}
    assert Units(sample, layers="long_sents").highlights[0].note == "5 words"
    assert Marks(sample, layers="long_sents").highlights[0].note == "6 words"


def test_find_of_another_layer():
    class Typo(Marks):
        def find(self, layer, words, sents, document):
            return [Highlight(0, 3, "stopword")]

    with pytest.raises(
        ParameterError, match=r"^A fragment of the layer stopword is found for stopwords$"
    ):
        Typo(text, layers="stopwords")


@pytest.mark.parametrize(("start", "end"), [(3, 3), (5, 2), (-4, 2), (8, 10_000)])
def test_find_outside_the_text(start, end):
    class Astray(Marks):
        def find(self, layer, words, sents, document):
            return [Highlight(start, end, layer)]

    with pytest.raises(ParameterError, match=rf"lies outside the text: {start}-{end}$"):
        Astray(text, layers="stopwords")


def test_defaults_are_read_only():
    with pytest.raises(TypeError):
        HighlightedText.layer_styles["x"] = "color: red;"  # type: ignore[index]
    with pytest.raises(TypeError):
        HighlightedText.layers_desc["x"] = "x"  # type: ignore[index]


def test_layer_requirements_listed():
    class Heavy(Marks):
        layer_annotations: ClassVar[dict[str, tuple[str, ...]]] = {
            "subjects": ("deprel", "upos", "lemma")
        }

    message = r"needs a document with the annotations: dependency parse, parts of speech, lemmas$"
    with pytest.raises(ParameterError, match=message):
        Heavy(text, layers="subjects")

    # Two columns of one annotation name it once
    class Tree(Marks):
        layer_annotations: ClassVar[dict[str, tuple[str, ...]]] = {"subjects": ("deprel", "head")}

    with pytest.raises(ParameterError, match=r"the annotations: dependency parse$"):
        Tree(text, layers="subjects")


def test_highlights_sorted():
    ht = Marks(annotated(), layers="all")
    positions = [(h.start, -h.end) for h in ht.highlights]
    assert positions == sorted(positions)


def test_parse_hook():
    """A library segments and annotates a string in parse"""

    class Parsed(Marks):
        def parse(self, source):
            return annotated() if source == text else super().parse(source)

    assert Parsed(text, layers="all").layers == ("long_sents", "stopwords", "subjects", "nouns")
    assert spans(Parsed(text, layers="subjects"), "subjects") == ["cat", "dog", "bird"]
    document = to_document(" Hi.  Bye! ")
    assert list(iter_doc_sents(document)) == [(1, 4, "Hi."), (6, 10, "Bye!")]
    assert Marks(document, layers="stopwords").text == " Hi.  Bye! "


def test_get_doc_words():
    assert get_doc_words(annotated())[:2] == [
        Word(0, 3, "The", "DET", "the"),
        Word(4, 7, "old", "ADJ", "old"),
    ]
    assert get_doc_words(annotated(tags=False))[0] == Word(0, 3, "The")
    # The part of speech and the lemma are taken each when the document has it
    assert get_doc_words(parsed(["The", "cat"], pos=["DET", "NOUN"])) == [
        Word(0, 3, "The", "DET"),
        Word(4, 7, "cat", "NOUN"),
    ]
    document = parsed(["The", "cats"], lemmas=["the", "cat"])
    assert get_doc_words(document)[1] == Word(4, 8, "cats", None, "cat")
    # A multiword token is one word with the part of speech and the lemma of its first word
    document = Document.from_tokens(
        "Vino del pueblo", [0, 5, 9], [4, 8, 15], words={1: ["de", "el"]}
    )
    document.set_columns(
        upos=["VERB", "ADP", "DET", "NOUN"], lemma=["venir", "de", "el", "pueblo"]
    )
    assert get_doc_words(document)[1] == Word(5, 8, "del", "ADP", "de")


def test_byte_order_mark():
    sample = "\ufeffThe cat and the dog sleep on a mat."
    assert get_doc_words(to_document(sample))[0] == Word(1, 4, "The")
    assert Marks(sample, layers="stopwords").counts == {"stopwords": 4}


def test_iter_doc_sents():
    assert list(iter_doc_sents(to_document("\n\nHello, world.  How are you?"))) == [
        (2, 15, "Hello, world."),
        (17, 29, "How are you?"),
    ]


def test_get_text_sents():
    sample = "Hello, world. How are you?"
    document = to_document(sample)
    sents = get_text_sents(iter_doc_sents(document), get_doc_words(document))
    assert sents == [Sent(0, 13, 2), Sent(14, 26, 3)]
    assert get_text_sents([(0, 6, "Hello.")], []) == [Sent(0, 6, 0)]


def test_group_words_by_sents():
    words = [Word(0, 5, "Hello"), Word(7, 12, "world"), Word(14, 17, "How"), Word(30, 33, "end")]
    sents = [Sent(0, 13, 2), Sent(14, 28, 1)]
    assert group_words_by_sents(words, sents) == [words[:2], [words[2]]]


def test_sentences_of_a_series():
    words = [Word(0, 5, "Hello"), Word(7, 12, "world"), Word(14, 17, "How")]
    sents = [Sent(0, 13, 2), Sent(14, 18, 1)]
    spans = [(0, 13, "Hello, world."), (14, 18, "How?")]
    gapped_words = pd.Series([None, *words]).iloc[1:]
    gapped_sents = pd.Series([None, *sents]).iloc[1:]
    assert get_text_sents(spans, gapped_words) == sents
    assert group_words_by_sents(words, gapped_sents) == [words[:2], [words[2]]]


def test_tokens_span():
    # The punctuation at the edge is left out
    document = annotated()
    start, end = tokens_span(get_tree(document).words[8:12])
    assert document.text[start:end] == "the dog eats"
    with pytest.raises(SourceError, match=r"^The data source has no words$"):
        tokens_span([])
    # A pair of a finder without words raises the message of the finder
    stop = get_tree(document).words[11]
    with pytest.raises(SourceError, match=r"^No words$"):
        find_split_predicate_highlights([(stop, stop)], messages={"no_words": "No words"})


def test_split_segments():
    highlights = [Highlight(0, 4, "a"), Highlight(2, 6, "b")]
    segments = [
        (start, end, [h.layer for h in active])
        for start, end, active in split_segments(8, highlights)
    ]
    assert segments == [(0, 2, ["a"]), (2, 4, ["a", "b"]), (4, 6, ["b"]), (6, 8, [])]
    assert list(split_segments(3, [])) == [(0, 3, [])]


def test_to_html():
    ht = Marks(text, layers="all")
    markup = ht.to_html()
    assert markup.startswith('<div class="xx-highlight"><style>')
    assert '<div class="xx-highlight-legend">' in markup
    assert '<span class="xx-hl xx-hl-stopwords">stopword &amp; co</span>' in markup
    assert '<span class="xx-highlight-count">5</span>' in markup
    assert 'title="11 words"' in markup
    assert ht._repr_html_() == markup
    bare = ht.to_html(legend=False, css=False)
    assert "<style>" not in bare and "xx-highlight-legend" not in bare
    assert bare.startswith('<div class="xx-highlight"><div class="xx-highlight-text">')


def test_to_html_nested_classes():
    # A segment of several layers lists them in the order of drawing, the notes joined
    markup = Marks(annotated(), layers=["nouns", "subjects"]).to_html(legend=False)
    assert (
        '<span class="xx-hl xx-hl-subjects xx-hl-nouns" title="subject; cat">cat</span>' in markup
    )


def test_to_html_escaping():
    markup = Marks("The <cat> & the dog\nsleep.", layers="stopwords").to_html()
    assert "&lt;cat&gt; &amp;" in markup
    assert "&#10;" in markup
    # A line break of Windows or of an old Mac is one break too
    for sample in ("The cat\r\nsleeps.\rThe dog\n", "The cat\nsleeps.\nThe dog\n"):
        markup = Marks(sample, layers="stopwords").to_html()
        assert "\r" not in markup
        assert markup.count("&#10;") == 3
    # Every line break of LINE_BREAK is a break, and the control characters of HTML go
    markup = Marks(
        "The cat\x0csleeps.\u2029The dog\x00 eats\u2028now.", layers="stopwords"
    ).to_html()
    assert markup.count("&#10;") == 3
    assert "\x00" not in markup and "\x0c" not in markup and "\u2029" not in markup


def test_css():
    css = Marks.css()
    assert css.startswith(".xx-highlight { line-height: 1.7; }\n")
    assert (
        ".xx-highlight .xx-hl.xx-hl-long_sents, .xx-highlight .xx-hl.xx-hl-stopwords "
        "{ color: #1f2328; border-radius: 2px; }"
    ) in css
    assert ".xx-hl-subjects { border-bottom: 2px solid #7c3aed; }" in css
    assert "color: #1f2328" not in HighlightedText.css()
    assert HighlightedText.css().startswith(".anyts-highlight")


def final_marks(text):
    """Sentences that end only at a final mark"""
    for match in re.finditer(r"[^.!?\s][^.!?]*[.!?]*", text):
        yield match.start(), match.end(), match.group()


class Lines(Marks):
    """A library whose sentences end only at a final mark"""

    def parse(self, source):
        return to_document(source, sentenize=final_marks)


def test_blank_line_ends_a_sentence_of_parse():
    sample = "Notes without a dot here\n\nThe old cat sleeps on the mat."
    sents = [(h.start, h.end) for h in Lines(sample, layers=["long_sents"]).highlights]
    assert [sample[start:end] for start, end in sents] == [
        "Notes without a dot here",
        "The old cat sleeps on the mat.",
    ]


def test_check_params():
    check_params(30, 4, 0.001)
    check_params(1, 1, 1)
    for args, message in [
        ((0, 4, 0.001), r"^The number of words of a long sentence must be greater than 0$"),
        ((30, 0, 0.001), r"^The minimum number of syllables in a complex word"),
        ((30, 4, 0), r"^The threshold of the alliteration must lie in the interval \(0, 1\]$"),
        ((30, 4, 1.5), r"^The threshold of the alliteration"),
        ((2.5, 4, 0.001), r"^The long_sent_word_factor must be an integer, not float$"),
        ((30, 4, "x"), r"^The alliteration_threshold must be a finite number, not str$"),
    ]:
        with pytest.raises(ParameterError, match=message):
            check_params(*args)


def test_parameters_of_the_common_layers():
    ht = Marks(text)
    assert ht.long_sent_word_factor is ht.complex_syl_factor is ht.alliteration_threshold is None
    assert ht.stopwords is ht.cliches is None
    params = {"long_sent_word_factor": 30, "complex_syl_factor": 4, "alliteration_threshold": 0.01}
    ht = Marks(text, stopwords={"the", "a"}, cliches=["in fact"], **params)
    assert (ht.stopwords, ht.cliches) == (("a", "the"), ("in fact",))
    assert {name: getattr(ht, name) for name in params} == params
    for name in params:
        with pytest.raises(ParameterError):
            Marks(text, **{name: 0})
    for name in ("stopwords", "cliches"):
        with pytest.raises(SourceTypeError, match=f"^The {name} must be a list of strings"):
            Marks(text, **{name: "the"})


def test_parameters_a_subclass_sets_first():
    class Long(Marks):
        def __init__(self, source, *, complex_syl_factor=2, stopwords=("cat",)):
            self.complex_syl_factor, self.stopwords = complex_syl_factor, stopwords
            super().__init__(source)

    ht = Long(text)
    assert (ht.complex_syl_factor, ht.stopwords, ht.cliches) == (2, ("cat",), None)


def test_a_default_layer_the_class_has_not():
    class Trimmed(Marks):
        layers_desc: ClassVar[dict[str, str]] = {"subjects": "subject"}

    ht = Trimmed(annotated())
    assert ht.layers == ("subjects",) and "subject" in ht.to_html()


def words_of(text):
    return [Word(m.start(), m.end(), m.group()) for m in re.finditer(r"\w+", text)]


def test_find_long_sents_and_complex_words():
    sents = [Sent(0, 10, 1), Sent(11, 30, 6)]
    assert find_long_sents(sents, 5) == [Highlight(11, 30, "long_sents", "long sentence, 6 words")]
    assert find_long_sents(sents, 1, note=lambda n: f"{n}")[0] == Highlight(
        0, 10, "long_sents", "1"
    )
    words = words_of("a beautiful extraordinary cat")
    vowels = lambda word: len(re.findall("[aeiouy]+", word))  # noqa: E731
    assert find_complex_words(words, 4, vowels) == [
        Highlight(12, 25, "complex_words", "complex word, 5 syllables")
    ]
    assert find_complex_words(words, 1, vowels, note=str)[0].note == "1"


def test_find_words():
    words = words_of("The cat and the dog")
    stop = lambda word: word.text.lower() in STOPWORDS  # noqa: E731
    assert find_words(words, stop, "stopwords", note="stopword") == [
        Highlight(0, 3, "stopwords", "stopword"),
        Highlight(8, 11, "stopwords", "stopword"),
        Highlight(12, 15, "stopwords", "stopword"),
    ]
    assert find_words(words, lambda word: False, "stopwords") == []


def test_find_phrase_highlights():
    words = words_of("In fact, the cat sat in front of the mat")
    found = find_phrase_highlights(words, ["in front of", "in fact"], "phrases")
    assert [(h.start, h.end, h.note) for h in found] == [
        (0, 7, "\u00abin fact\u00bb"),
        (21, 32, "\u00abin front of\u00bb"),
    ]
    # Variants that stand for a phrase of the list, matched by an own normalization
    variants = {"IN FRONT OF": "in front of", "in   front of": "before"}
    found = find_phrase_highlights(
        words, variants, "phrases", note=lambda p: f"phrase: {p}", normalize=str.upper
    )
    assert [h.note for h in found] == ["phrase: in front of"]
    # An occurrence is_match rejects is no fragment; it gets the words, the phrase and the bounds
    seen = []

    def before_mat(text, phrase, start, end):
        seen.append((phrase, start, end))
        return text[end + 1 : end + 2] == ["mat"]

    found = find_phrase_highlights(
        words, ["in front of", "in fact"], "phrases", is_match=before_mat
    )
    assert [h.note for h in found] == ["\u00abin front of\u00bb"]
    assert seen == [("in fact", 0, 2), ("in front of", 5, 8)]
    # The words of a rejected occurrence are free for a phrase that shares them
    shared = find_phrase_highlights(
        words,
        ["in front of", "front of the"],
        "phrases",
        is_match=lambda text, phrase, start, end: phrase != "in front of",
    )
    assert [h.note for h in shared] == ["\u00abfront of the\u00bb"]
    with pytest.raises(SourceTypeError):
        find_phrase_highlights(words, ["in fact"], "phrases", is_match=5)


class Connectors(ConnectorMatcher):
    pos_tags = frozenset({"ADV", "CCONJ"})


def test_find_connector_highlights():
    matcher = Connectors({"however": ("adversative", "secondary"), "and": ("additive", "primary")})
    words = [
        Word(*w) for w in [(0, 7, "However"), (8, 11, "cat"), (12, 15, "and"), (16, 19, "dog")]
    ]
    found = find_connector_highlights(words, None, matcher)
    assert [(h.start, h.end, h.note) for h in found] == [
        (0, 7, "however: adversative, secondary"),
        (12, 15, "and: additive, primary"),
    ]
    # The parts of speech of the words, or of the hook, check a one-word connector
    tagged = [word._replace(pos="NOUN" if word.text == "and" else "ADV") for word in words]
    assert [h.note.split(":")[0] for h in find_connector_highlights(tagged, None, matcher)] == [
        "however"
    ]
    by_hook = find_connector_highlights(
        words,
        [Sent(0, 19, 4)],
        matcher,
        note=str,
        pos=lambda w: "CCONJ" if w.text == "and" else "NOUN",
    )
    assert [h.note for h in by_hook] == [
        "Connector(sent=0, start=2, end=3, text='and', cls='additive', kind='primary')"
    ]


def test_find_connector_highlights_through_a_mark():
    class Before(Connectors):
        blocked_after: ClassVar = {"before": frozenset({"the"})}

    matcher = Before({"before": ("temporal", "primary")})
    text = "He left before, the end"
    words = [
        Word(0, 2, "He"),
        Word(3, 7, "left"),
        Word(8, 14, "before"),
        Word(16, 19, "the"),
        Word(20, 23, "end"),
    ]
    assert find_connector_highlights(words, None, matcher) == []
    found = find_connector_highlights(words, None, matcher, text=text)
    assert [(h.start, h.end) for h in found] == [(8, 14)]
    # Spaces alone are no mark, nor is the hyphen of a hyphenated word
    assert find_connector_highlights(words, None, matcher, text=text.replace(",", " ")) == []
    hyphenated = [*words[:3], Word(15, 18, "the"), Word(19, 22, "end")]
    assert (
        find_connector_highlights(hyphenated, None, matcher, text="He left before-the end") == []
    )
    # A quote between the words is no mark either
    quoted = [*words[:3], Word(16, 19, "the"), Word(20, 23, "end")]
    assert find_connector_highlights(quoted, None, matcher, text='He left before "the end"') == []
    with pytest.raises(SourceTypeError):
        find_connector_highlights(words, None, matcher, text=5)


def test_find_connector_highlights_blocked():
    matcher = Connectors({"and": ("additive", "primary")})
    words = words_of("cats and dogs and birds")
    found = find_connector_highlights(words, None, matcher, blocked=lambda w: w.start == 5)
    assert [(h.start, h.end) for h in found] == [(14, 17)]
    assert len(find_connector_highlights(words, None, matcher, blocked=lambda w: False)) == 2
    with pytest.raises(SourceTypeError, match=r"^The blocked must be callable, not bool$"):
        find_connector_highlights(words, None, matcher, blocked=True)


def test_find_chain_highlights():
    document = parsed(
        ["use", "water", "river", "town", "color", ",", "roof", "house", "door"],
        [0, 0, 1, 1, 0, 0, 5, 6, 7],
        ["ROOT", "nmod", "nmod", "nmod", "conj", "punct", "nmod", "nmod", "nmod"],
    )
    words = get_tree(document).words

    def is_modifier(word):
        return word.deprel == "nmod"

    # The branches of a chain are all in its fragment; one under a mark starts at its first link
    found = find_chain_highlights(words, is_modifier, "chains")
    assert found == [
        Highlight(0, 20, "chains", "chain of 2 modifiers"),
        Highlight(29, 44, "chains", "chain of 3 modifiers"),
    ]
    assert document.text[0:20] == "use water river town"
    assert document.text[29:44] == "roof house door"
    lengths = [
        highlight.note for highlight in find_chain_highlights(words, is_modifier, "x", note=str)
    ]
    assert lengths == list(map(str, calc_modifier_chains(words, is_modifier)))
    # One word alone is no chain, and one from the root of a sentence has no head to cover
    assert find_chain_highlights(words, lambda word: word.form == "use", "chains") == []
    everything = find_chain_highlights(words, lambda word: True, "chains")
    assert [(found.start, found.end) for found in everything] == [(0, 26), (29, 44)]


@pytest.mark.parametrize(
    ("words", "is_modifier", "note"),
    [(["cat"], bool, None), ([], "nmod", None), ([], bool, "chain")],
)
def test_checks_of_find_chain_highlights(words, is_modifier, note):
    with pytest.raises(SourceTypeError):
        find_chain_highlights(words, is_modifier, "chains", note=note)


def test_find_split_predicate_highlights():
    document = parsed(["They", "made", "a", "decision"], lemmas=["they", "make", "a", "decision"])
    words = get_tree(document).words
    found = find_split_predicate_highlights([(words[1], words[3])])
    assert found == [Highlight(5, 20, "split_predicates", "split predicate: make decision")]
    assert (
        find_split_predicate_highlights([(words[1], words[3])], note=lambda v, n: v.form)[0].note
        == "made"
    )
    # Without lemmas the note reads the forms
    bare = get_tree(parsed(["Made", "Decision"])).words
    assert (
        find_split_predicate_highlights([tuple(bare)])[0].note == "split predicate: made decision"
    )
    assert find_split_predicate_highlights([]) == []
    # The pairs come from the caller: the tokens of a document are refused
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not Token$"):
        find_split_predicate_highlights([(document.tokens[1], document.tokens[3])])


FREQUENCIES = {"s": 0.06, "t": 0.09, "z": 0.001}


def test_calc_alliteration_runs():
    # zoo and zebra repeat the rare z, the frequent t of tall tree is not enough
    words = ["zoo", "zebra", "tall", "tree"]
    assert calc_alliteration_runs(words, FREQUENCIES) == [(0, 2, "z")]
    assert calc_alliteration_runs(words, FREQUENCIES, threshold=1) == [(0, 2, "z"), (2, 4, "t")]
    # A transparent word neither breaks nor continues a run, a word without the consonant breaks it
    assert calc_alliteration_runs(["Zoo", "of", "zebra"], FREQUENCIES) == [(0, 3, "z")]
    assert calc_alliteration_runs(["zoo", "cat", "zebra"], FREQUENCIES) == []
    # A consonant in NFD is the letter of its class (fold_form)
    words = [unicodedata.normalize("NFD", word) for word in ("ñoño", "ñandú", "ñame")]
    assert calc_alliteration_runs(words, {"ñ": 0.002}) == [(0, 3, "ñ")]
    opaque = calc_alliteration_runs(["zoo", "of", "zebra"], FREQUENCIES, is_transparent=bool)
    assert opaque == []
    # The stem of a language: here the first letter alone, so a repetition is less likely
    first = calc_alliteration_runs(
        ["sass", "sits"], FREQUENCIES, threshold=0.01, stem=lambda w: w[0]
    )
    assert first == [(0, 2, "s")]
    assert calc_alliteration_runs(["sass", "sits"], FREQUENCIES, threshold=0.01) == []


def test_find_alliteration():
    text = "Zoo zebra. Zany cat"
    words = words_of(text)
    sents = [Sent(0, 10, 2), Sent(11, 19, 2)]
    assert find_alliteration(words, sents, FREQUENCIES) == [
        Highlight(0, 9, "alliteration", "alliteration on z")
    ]
    whole = find_alliteration(words, None, FREQUENCIES, note=lambda c: c.upper())
    assert whole == [Highlight(0, 15, "alliteration", "Z")]


class Translated(Marks):
    annotation_names: ClassVar[dict[str, str]] = {"upos": "word classes", "lemma": "base forms"}


def test_annotation_names():
    message = r"^The layer nouns needs a document with the annotations: word classes, base forms$"
    with pytest.raises(ParameterError, match=message):
        Translated(text, layers=["nouns"])


def test_empty_sentences_give_no_fragments():
    matcher = Connectors({"and": ("additive", "primary")})
    words = words_of("zoo and zebra")
    assert len(find_connector_highlights(words, None, matcher)) == 1
    assert find_connector_highlights(words, [], matcher) == []
    zoo = words_of("zoo of zebra")
    assert len(find_alliteration(zoo, None, FREQUENCIES)) == 1
    assert find_alliteration(zoo, [], FREQUENCIES) == []


def test_find_phrase_highlights_normalizes_every_word_alone():
    # A normalization of words, such as a lemmatizer, reads the phrases word by word
    lemmas = {"goes": "go", "went": "go"}
    words = words_of("She goes to school and went to work")
    found = find_phrase_highlights(
        words, ["goes to"], "phrases", normalize=lambda w: lemmas.get(w.lower(), w.lower())
    )
    assert [(h.start, h.end, h.note) for h in found] == [
        (4, 11, "\u00abgoes to\u00bb"),
        (23, 30, "\u00abgoes to\u00bb"),
    ]
    # A normalization that is not idempotent is applied once
    stems = find_phrase_highlights(
        words_of("glad to"), ["glad"], "phrases", note=lambda p: p, normalize=lambda w: w[:-1]
    )
    assert [h.note for h in stems] == ["glad"]


def test_find_phrase_highlights_reads_a_set_in_order():
    found = find_phrase_highlights(words_of("In fact"), {"in fact", "In fact"}, "phrases")
    assert [h.note for h in found] == ["\u00abIn fact\u00bb"]


@pytest.mark.parametrize("phrases", ["in fact", ["in fact", 1], {"in fact": 1}])
def test_find_phrase_highlights_checks_the_phrases(phrases):
    with pytest.raises(SourceTypeError):
        find_phrase_highlights(words_of("in fact"), phrases, "phrases")


@pytest.mark.parametrize("words", ["zoo zebra", [Word(0, 3, "zoo")]])
def test_calc_alliteration_runs_checks_the_words(words):
    with pytest.raises(SourceTypeError):
        calc_alliteration_runs(words, FREQUENCIES)


def test_finders_check_their_hooks():
    words = [Word(0, 3, "The"), Word(4, 7, "cat")]
    calls = [
        lambda: find_long_sents([], 5, note=42),
        lambda: find_complex_words(words, 3, 42),
        lambda: find_words(words, 42, "stopwords"),
        lambda: find_phrase_highlights(words, ["the cat"], "x", normalize=42),
        lambda: find_connector_highlights(words, None, ConnectorMatcher({}), pos=42),
        lambda: find_split_predicate_highlights([], note=42),
        lambda: calc_alliteration_runs(["cat", "cot"], {"c": 0.1}, stem=42),
        lambda: find_alliteration(words, None, {"c": 0.1}, is_transparent=42),
    ]
    for call in calls:
        with pytest.raises(SourceTypeError, match=r" must be callable, not int$"):
            call()


@pytest.mark.parametrize(
    ("call", "error", "message"),
    [
        (lambda: find_long_sents([], 0), ParameterError, r"^The number of words of a long"),
        (lambda: find_long_sents([], None), ParameterError, r"^The long_sent_word_factor must"),
        (lambda: find_complex_words([], 0, len), ParameterError, r"^The minimum number of syll"),
        (
            lambda: calc_alliteration_runs(["a"], {"c": 0.1}, threshold=5),
            ParameterError,
            r"^The threshold",
        ),
        (
            lambda: calc_alliteration_runs(["a"], {"c": "0.1"}),
            SourceTypeError,
            r"be numbers, not s",
        ),
        (
            lambda: calc_alliteration_runs(["a"], {"c": -0.1}),
            SourceError,
            r"\[0, 1\], not -0.1",
        ),
        (lambda: calc_alliteration_runs(["a"], {1: 0.1}), SourceTypeError, r"^The consonant must"),
        (
            lambda: find_alliteration([], None, ["c"]),
            SourceTypeError,
            r"^A mapping of frequencies",
        ),
    ],
)
def test_finders_check_their_numbers(call, error, message):
    with pytest.raises(error, match=message):
        call()


def test_finders_take_messages():
    """Messages of some keys only: the others come from MESSAGES"""
    messages = {"long_sent_word_factor": "Few words", "consonant_frequency": "Bad {frequency}"}
    assert find_long_sents([], 5, messages=messages) == []
    with pytest.raises(ParameterError, match=r"^Few words$"):
        find_long_sents([], 0, messages=messages)
    with pytest.raises(SourceError, match=r"^Bad 2$"):
        find_alliteration([], None, {"c": 2}, messages=messages)
    with pytest.raises(SourceTypeError, match=r"^The is_match must be callable, not int$"):
        find_words([], 5, "x", messages=messages)
    # Every finder takes its message from the messages given
    messages = {
        "callable_param": "Not callable: {param}",
        "words_param": "No list: {param}",
        "text_type": "No text: {type}",
        "complex_syl_factor": "Few syllables",
    }
    with pytest.raises(ParameterError, match=r"^Few syllables$"):
        find_complex_words([], 0, len, messages=messages)
    with pytest.raises(SourceTypeError, match=r"^Not callable: is_match$"):
        find_words([], 5, "x", messages=messages)
    with pytest.raises(SourceTypeError, match=r"^No list: phrases$"):
        find_phrase_highlights([], 5, "x", messages=messages)
    with pytest.raises(SourceTypeError, match=r"^No text: int$"):
        find_connector_highlights([], None, None, text=5, messages=messages)


def test_phrase_highlights_of_a_part_normalized_to_nothing():
    words = [Word(0, 2, "in"), Word(3, 7, "fact"), Word(8, 9, ","), Word(10, 12, "it")]
    found = find_phrase_highlights(
        words, ["in fact ,", ","], "x", normalize=lambda w: w.strip(",").lower()
    )
    assert found == [Highlight(0, 7, "x", "\u00abin fact ,\u00bb")]


def test_parse_checked():
    class Bad(Marks):
        def parse(self, source):
            return source

    with pytest.raises(
        SourceTypeError, match=r"^The parse of Bad must return a Document, not str"
    ):
        Bad("The cat")
