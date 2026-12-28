import copy
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from anyseg import Segmenter

from anyts.exceptions import SourceError, SourceTypeError
from anyts.language import Language

TEXT = "Salió del cine. Nieva."


class Analyzer:
    """An analyzer that fills the document or returns a copy of it, and counts its calls"""

    def __init__(self, *, returns=False):
        self.returns, self.calls = returns, 0

    def annotate(self, document):
        self.calls += 1
        if self.returns:
            document = copy.copy(document)
        document.set_columns(
            lemma=[word.form.lower() for word in document.words], upos=["X"] * len(document.words)
        )
        return document if self.returns else None


class Parser:
    calls = 0

    def annotate(self, document):
        self.calls += 1
        heads = [0 if word.id == 1 else 1 for word in document.words]
        document.set_columns(head=heads, deprel=["dep" if head else "root" for head in heads])


@pytest.fixture(params=[False, True], ids=["fills", "returns"])
def language(request):
    return Language(Segmenter("es"), lambda: Analyzer(returns=request.param), Parser)


def test_strings(language):
    tokens = list(language.iter_tokens(TEXT))
    assert [token for *_, token in tokens] == ["Salió", "del", "cine", ".", "Nieva", "."]
    assert all(TEXT[start:end] == token for start, end, token in tokens)
    words = [word for *_, word in language.iter_text_words(TEXT)]
    assert words == ["Salió", "del", "cine", "Nieva"]
    assert list(language.iter_text_sents(TEXT)) == [
        (0, 15, "Salió del cine."),
        (16, 22, "Nieva."),
    ]


def test_forms_of_a_library():
    class Marked(Language):
        def token_form(self, token):
            return token.replace("\u0301", "").removeprefix("#")

        def word_form(self, token):
            return token.removesuffix(".")

    language = Marked(Segmenter("es"), Analyzer, Parser)
    text = "El ga\u0301to vio al Sr. Pérez # 5"
    tokens = [token for *_, token in language.iter_tokens(text)]
    assert tokens == ["El", "gato", "vio", "al", "Sr.", "Pérez", "5"]
    words = list(language.iter_text_words(text))
    assert words[1] == (3, 8, "gato") and words[4] == (16, 19, "Sr")


def test_annotate_document(language):
    document = language.annotate_document(TEXT)
    assert set(document.column("upos")) == {"X"} and not any(document.column("deprel"))
    assert language.annotate_document(document) is document
    raw = language.get_document(TEXT)
    annotated = language.annotate_document(raw)
    assert annotated.column("lemma") == document.column("lemma")
    assert not any(raw.column("upos"))
    # The copy of the last document is kept
    calls = language.analyzer.calls
    assert language.annotate_document(raw) is annotated
    assert language.analyzer.calls == calls


def test_annotation_of_the_user(language):
    """A document with both columns is kept, one with a single column gets the other"""
    document = language.get_document("Sí")
    document.set_columns(upos=["INTJ"])
    annotated = language.annotate_document(document)
    assert (annotated.column("upos"), annotated.column("lemma")) == (["X"], ["sí"])
    document.set_columns(upos=[None], lemma=["sí"])
    assert language.annotate_document(document).column("upos") == ["X"]
    document.set_columns(upos=["INTJ"])
    assert language.annotate_document(document) is document


def test_parse_document(language):
    document = language.parse_document(TEXT)
    assert document.column("deprel").count("root") == 2
    assert language.parse_document(document) is document
    annotated = language.annotate_document(TEXT)
    parsed = language.parse_document(annotated)
    assert parsed.column("head") == document.column("head")
    assert not any(annotated.column("deprel"))
    calls = language.parser.calls
    assert language.parse_document(annotated) is parsed
    assert language.parser.calls == calls
    # A sentence of one word has only the head 0
    document = language.parse_document("Sí")
    assert language.parse_document(document) is document


def test_a_document_is_analyzed_once(language):
    raw = language.get_document(TEXT)
    annotated = language.annotate_document(raw)
    parsed = language.parse_document(raw)
    assert language.analyzer.calls == 1
    assert not any(annotated.column("deprel"))
    assert parsed.column("lemma") == annotated.column("lemma")


def test_get_tree(language):
    tree = language.get_tree(language.parse_document("El gato duerme"))
    assert [word.deprel for word in tree.words] == ["root", "dep", "dep"]
    assert language.get_tree(language.get_document("")).words == ()
    with pytest.raises(SourceError, match="no dependency parse"):
        language.get_tree(language.annotate_document(TEXT))


def test_errors(language):
    for method in ("iter_tokens", "iter_text_words", "iter_text_sents"):
        with pytest.raises(SourceTypeError, match=r"^A text string is expected, not list$"):
            getattr(language, method)(["cat"])
    for method in ("get_document", "annotate_document", "parse_document", "get_tree"):
        with pytest.raises(SourceTypeError, match="list"):
            getattr(language, method)(["cat"])
    for args in ((None, Parser), (Analyzer, "parser")):
        with pytest.raises(SourceTypeError, match="must be callable"):
            Language(Segmenter("es"), *args)


def test_messages():
    messages = {"text_type": "Нужна строка, а не {type}", "no_parse": "Нет разбора"}
    language = Language(Segmenter("ru"), Analyzer, Parser, messages=messages)
    with pytest.raises(SourceTypeError, match=r"^Нужна строка, а не int$"):
        language.iter_tokens(1)
    with pytest.raises(SourceError, match=r"^Нет разбора$"):
        language.get_tree(language.get_document("Кот спит"))
    # A message not given is that of the core
    with pytest.raises(SourceTypeError, match="Document"):
        language.get_tree("Кот спит")


def test_loaded_once_in_threads():
    loads = []

    def load():
        loads.append(1)
        time.sleep(0.01)
        return Analyzer()

    language = Language(Segmenter("es"), load, Parser)
    assert not loads
    barrier = threading.Barrier(8)

    def first_use(_):
        barrier.wait()
        return language.analyzer

    with ThreadPoolExecutor(8) as pool:
        first, *others = pool.map(first_use, range(8))
    assert all(other is first for other in others)
    assert len(loads) == 1
