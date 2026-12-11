import copy
import pickle
import re
from math import isnan, nan
from statistics import fmean, pstdev
from typing import ClassVar

import pytest
from anyseg import Document

import anyts.syntax_stats
from anyts.constants import MESSAGES, SYNTAX_STATS_DESC
from anyts.document import TreeWord, get_tree, to_document
from anyts.exceptions import SourceError, SourceTypeError
from anyts.syntax_stats import (
    SyntaxStats,
    base_dep,
    calc_coordination_chains,
    calc_dependency_distances,
    calc_edit_distance,
    calc_modifier_chains,
    calc_multiset_similarity,
    calc_tree_depth,
    calc_valency,
    count_children,
    count_noun_modifiers,
    dependency_triples,
    get_children,
    get_phrase,
    get_subtree,
    get_words,
    has_agent,
    is_agentless,
    is_clause_head,
    is_infinitive_clause,
    is_infinitive_clause_head,
    is_parenthetical_parataxis,
    is_participle_clause,
    is_passive,
    is_predicate,
    is_prep_complement,
    is_root,
    is_subordinate_clause_head,
    is_subordinating_mark,
    phrase_len,
    predicate_form,
    subtree_len,
)
from anyts.utils import has_feature, is_finite_verb, is_infinitive
from anyts.visualizers.highlight import tokens_span
from tests.documents import parsed


def parse(words, heads, deps, morphs=None, spaces=None, pos=None):
    """A document with a hand-made dependency tree: heads are the indices of the head tokens"""
    return parsed(words, heads, deps, spaces=spaces, morphs=morphs, pos=pos)


def tree(doc):
    """Words of the tree of a document: without whitespace tokens the word i is the token i"""
    return get_tree(doc).words


def document(words, heads, deps, upos=None, feats=None):
    """A Document of one sentence with a hand-made tree: heads are the IDs of the head words
    from 1, 0 at the root, and every label stays as given"""
    starts = [sum(len(word) + 1 for word in words[:i]) for i in range(len(words))]
    ends = [start + len(word) for start, word in zip(starts, words, strict=True)]
    source = Document.from_tokens(" ".join(words), starts, ends)
    columns = {"head": heads, "deprel": deps}
    if upos:
        columns["upos"] = upos
    if feats:
        columns["feats"] = [value or None for value in feats]
    source.set_columns(**columns)
    return source


def forms(words):
    return [word.form for word in words]


@pytest.fixture
def house():
    # The white house , by the way , is nice %
    return parse(
        ["The", "white", "house", ",", "is", "nice", "%"],
        [2, 2, 5, 2, 5, 5, 5],
        ["det", "amod", "nsubj", "punct", "cop", "ROOT", "punct"],
        pos=["DET", "ADJ", "NOUN", "PUNCT", "AUX", "ADJ", "PUNCT"],
    )


def test_get_words(house):
    assert forms(get_words(tree(house))) == ["The", "white", "house", "is", "nice"]


def test_invisible_characters_are_not_words():
    # The zero-width space and the left-to-right mark are no tokens of the document
    words = tree(parse(["one", "​", "two", "‎"], [2, 2, 2, 2], ["dep", "dep", "ROOT", "dep"]))
    assert forms(words) == ["one", "two"]
    assert forms(get_words(words)) == ["one", "two"]


def test_is_root(house):
    words = tree(house)
    assert [word.form for word in words if is_root(word)] == ["nice"]
    assert words[5].head is None and words[2].head is words[5]


def test_base_dep():
    words = tree(parse(["It", "was", "built"], [2, 2, 2], ["nsubj:pass", "aux:pass", "ROOT"]))
    assert [base_dep(word) for word in words] == ["nsubj", "aux", "root"]
    # A word without a relation
    assert base_dep(get_tree(to_document("Hello")).words[0]) == ""


def test_children_and_subtree(house):
    words = tree(house)
    noun = words[2]
    assert forms(get_children(noun)) == ["The", "white"]
    assert count_children(noun) == 2
    assert subtree_len(noun) == 3
    assert subtree_len(words[5]) == 5
    # The subtree in the order of the text, punctuation marks included
    assert forms(get_subtree(noun)) == ["The", "white", "house", ","]
    assert get_subtree(words[5]) == list(words)


def test_dependency_distances(house):
    words = tree(house)
    # Positions of the words: The 0, white 1, house 2, is 3, nice 4
    assert calc_dependency_distances(words) == [2, 1, 2, 1]
    assert calc_dependency_distances(words[4:]) == [1]
    assert calc_dependency_distances(tree(parse(["Hello"], [0], ["ROOT"]))) == []


def test_tree_depth(house):
    words = tree(house)
    assert calc_tree_depth(words) == 2
    assert calc_tree_depth(words[4:6]) == 1
    assert calc_tree_depth(tree(parse(["Hello"], [0], ["ROOT"]))) == 0
    assert calc_tree_depth(tree(parse(["!"], [0], ["ROOT"]))) == 0


def predicate(words, deps, morphs):
    """The last word with every other word attached to it"""
    last = len(words) - 1
    return tree(parse(words, [last] * len(words), [*deps, "ROOT"], morphs))[last]


@pytest.mark.parametrize(
    ("words", "deps", "morphs", "form"),
    [
        (["arrived"], [], ["VerbForm=Part"], "Part"),
        (["house"], [], ["Number=Sing"], ""),
        (["had", "arrived"], ["aux"], ["VerbForm=Fin", "VerbForm=Part"], "Fin"),
        (["to", "have", "gone"], ["mark", "aux"], ["", "VerbForm=Inf", "VerbForm=Part"], "Inf"),
        (["being", "chosen"], ["aux:pass"], ["VerbForm=Ger", "VerbForm=Part"], "Ger"),
        (["been", "chosen"], ["aux:pass"], ["VerbForm=Part", "VerbForm=Part"], "Fin"),
        (["is", "nice"], ["cop"], ["VerbForm=Fin", "Degree=Pos"], "Fin"),
        (["will", "have", "gone"], ["aux", "aux"], ["VerbForm=Fin", "VerbForm=Inf", ""], "Fin"),
        (["had", "gone"], ["aux"], ["", "VerbForm=Part"], "Part"),
        (["not", "gone"], ["advmod"], ["VerbForm=Fin", "VerbForm=Part"], "Part"),
        (["having", "eaten"], ["aux"], ["Tense=Pres|VerbForm=Part", "VerbForm=Part"], "Part"),
        (["been", "eaten"], ["aux"], ["Tense=Past|VerbForm=Part", "VerbForm=Part"], "Fin"),
        (["to", "be", "eaten"], ["mark", "aux"], ["", "VerbForm=Inf", "VerbForm=Part"], "Inf"),
        # The first of several forms
        (["went"], [], ["VerbForm=Fin,Inf"], "Fin"),
    ],
)
def test_predicate_form(words, deps, morphs, form):
    assert predicate_form(predicate(words, deps, morphs)) == form


def test_predicate_form_of_a_finite_auxiliary_after_another():
    # A verb-final clause: dass er gekommen sein wird, every auxiliary on the participle
    words = tree(
        parse(
            ["dass", "er", "gekommen", "sein", "wird"],
            [2, 2, 2, 2, 2],
            ["mark", "nsubj", "ROOT", "aux", "aux"],
            morphs=["", "Case=Nom", "VerbForm=Part", "VerbForm=Inf", "VerbForm=Fin"],
        )
    )
    assert predicate_form(words[2]) == "Fin"


def test_predicate_form_by_the_hook():
    # The hook reads every form: an auxiliary the model leaves without one, a form read otherwise
    word = predicate(["habéis", "llegado"], ["aux"], ["", "VerbForm=Part"])
    assert predicate_form(word, verb_form=finite_by_ending) == "Fin"
    assert predicate_form(word, verb_form=infinitive_by_form) == "Part"
    word = predicate(["á", "haber", "llegado"], ["aux", "aux"], ["", "VerbForm=Inf", ""])
    assert predicate_form(word, verb_form=finite_by_ending) == "Inf"
    short = predicate(["построен"], [], ["VerbForm=Part|Variant=Short"])
    assert predicate_form(short) == "Part"
    assert predicate_form(short, verb_form=short_is_finite) == "Fin"


def test_predicate_form_hook_must_be_callable():
    with pytest.raises(SourceTypeError, match=r"^The verb_form must be callable, not str$"):
        predicate_form(predicate(["arrived"], [], ["VerbForm=Part"]), verb_form="Fin")


def test_valency():
    # The director made a review and signed
    words = tree(
        parse(
            ["The", "director", "made", "a", "review", "and", "signed", "."],
            [1, 2, 2, 4, 2, 6, 2, 2],
            ["det", "nsubj", "ROOT", "det", "obj", "cc", "conj", "punct"],
        )
    )
    assert calc_valency(words[2]) == 2
    assert count_children(words[2]) == 3


# apples , pears and plums
COORDINATION = ["apples", ",", "pears", "and", "plums"]


@pytest.mark.parametrize(
    ("heads", "expected"),
    [
        # Universal Dependencies: every conjunct hangs on the first one
        ([0, 2, 0, 4, 0], [3]),
        # ClearNLP: every conjunct hangs on the previous one
        ([0, 2, 0, 4, 2], [3]),
    ],
    ids=["ud", "clearnlp"],
)
def test_coordination_chains_schemes(heads, expected):
    words = tree(parse(COORDINATION, heads, ["ROOT", "punct", "conj", "cc", "conj"]))
    assert calc_coordination_chains(words) == expected


def test_coordination_chains_nested():
    # cats and dogs , or birds: the nested coordination is one chain of three
    words = tree(
        parse(
            ["cats", "and", "dogs", ",", "or", "birds"],
            [0, 2, 0, 5, 5, 2],
            ["ROOT", "cc", "conj", "punct", "cc", "conj"],
        )
    )
    assert calc_coordination_chains(words) == [3]


def test_coordination_chains_order_and_part():
    # red , green and blue cars , fast and slow trains
    words = tree(
        parse(
            ["red", ",", "green", "and", "blue", "cars", ",", "fast", "and", "slow", "trains"],
            [5, 2, 0, 4, 0, 5, 10, 10, 9, 7, 5],
            ["amod", "punct", "conj", "cc", "conj", "ROOT", "punct", "amod", "cc", "conj", "conj"],
        )
    )
    assert calc_coordination_chains(words) == [3, 2, 2]
    # The head of blue lies outside the words, so blue is in no chain
    assert calc_coordination_chains(words[4:]) == [2, 2]
    assert calc_coordination_chains(words[:5]) == [3]


def test_coordination_chains_none(house):
    assert calc_coordination_chains(tree(house)) == []
    # A conjunct hanging on punctuation starts no chain
    words = tree(parse(["a", ",", "b"], [0, 0, 1], ["ROOT", "punct", "conj"]))
    assert calc_coordination_chains(words) == []


def test_hyphenated_word_of_one_token():
    # a well-known poet: the tokens of the document decide what a word is
    words = tree(
        parse(
            ["a", "well-known", "poet"],
            [2, 2, 2],
            ["det", "amod", "ROOT"],
            pos=["DET", "ADJ", "NOUN"],
        )
    )
    assert forms(get_words(words)) == ["a", "well-known", "poet"]
    assert dependency_triples(words) == [
        ("NOUN", "det", "DET"),
        ("NOUN", "amod", "ADJ"),
        ("", "root", "NOUN"),
    ]
    # He lives in north-west of the city: the word of one token is a link of the chain
    source = document(
        ["He", "lives", "in", "north-west", "of", "the", "city"],
        [2, 0, 4, 2, 7, 7, 4],
        ["nsubj", "root", "case", "obl", "case", "det", "nmod"],
        upos=["PRON", "VERB", "ADP", "NOUN", "ADP", "DET", "NOUN"],
    )
    assert is_prep_complement(get_tree(source).words[3])
    stats = SyntaxStats(source)
    assert (stats.n_words, stats.n_prep_chains, stats.max_prep_chain_len) == (7, 1, 2)


def test_tree_depth_through_tokens_outside_the_words():
    # well known , new - "new" hangs on the comma, and the comma on "known"
    words = tree(
        parse(["well", "known", ",", "new"], [1, 1, 1, 2], ["advmod", "ROOT", "punct", "dep"])
    )
    assert calc_tree_depth(words) == 1
    # A word whose head is outside the words is the head of its tree
    assert calc_tree_depth([words[0], words[3]]) == 0


def test_subtree_of_a_loop():
    words = tree(parse(["a", "b", "c"], [1, 0, 1], ["dep", "dep", "dep"]))
    assert subtree_len(words[0]) == 3
    assert forms(get_subtree(words[2])) == ["c"]
    assert forms(get_subtree(words[0])) == ["a", "b", "c"]


def test_tree_depth_of_a_loop():
    # a, b and c hang on each other in a document of ten tokens
    words = tree(parse(list("abcdefghij"), [1, 2, 0] + [3] * 7, ["dep"] * 10))
    assert calc_tree_depth(words[:3]) == 2


def test_loop_through_a_mark():
    # a-b of three tokens: a hangs on b, b on the hyphen and the hyphen on a
    words = tree(
        parse(["a", "-", "b"], [2, 0, 1], ["dep", "punct", "dep"], spaces=[False, False, False])
    )
    assert calc_tree_depth(words) == 1
    assert calc_coordination_chains(words) == []
    assert calc_dependency_distances(words) == [1]


# The house built by workers was sold . She said that he did not want to leave and left .
TWO_SENTS = [
    ("The", 1, "det", "", "DET"),
    ("house", 6, "nsubj:pass", "", "NOUN"),
    ("built", 1, "acl", "VerbForm=Part|Voice=Pass", "VERB"),
    ("by", 4, "case", "", "ADP"),
    ("workers", 2, "obl:agent", "", "NOUN"),
    ("was", 6, "aux:pass", "VerbForm=Fin", "AUX"),
    ("sold", 6, "ROOT", "VerbForm=Part|Voice=Pass", "VERB"),
    (".", 6, "punct", "", "PUNCT"),
    ("She", 9, "nsubj", "", "PRON"),
    ("said", 9, "ROOT", "VerbForm=Fin", "VERB"),
    ("that", 14, "mark", "", "SCONJ"),
    ("he", 14, "nsubj", "", "PRON"),
    ("did", 14, "aux", "VerbForm=Fin", "AUX"),
    ("not", 14, "advmod", "Polarity=Neg", "PART"),
    ("want", 9, "ccomp", "VerbForm=Inf", "VERB"),
    ("to", 16, "mark", "", "PART"),
    ("leave", 14, "xcomp", "VerbForm=Inf", "VERB"),
    ("and", 18, "cc", "", "CCONJ"),
    ("left", 9, "conj", "VerbForm=Fin", "VERB"),
    (".", 9, "punct", "", "PUNCT"),
]


TWO_SENTS_POS = (
    ["DET", "NOUN", "VERB", "ADP", "NOUN", "AUX", "VERB"],
    ["PRON", "VERB", "SCONJ", "PRON", "AUX", "PART", "VERB", "PART", "VERB", "CCONJ", "VERB"],
)


def levenshtein(first, second):
    """Edit distance by the full table, the reference of the bit-parallel one"""
    row = list(range(len(second) + 1))
    for i, item in enumerate(first, 1):
        previous, row[0] = row[0], i
        for j, other in enumerate(second, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (item != other))
    return row[-1]


def two_sents():
    words, heads, deps, morphs, pos = (list(column) for column in zip(*TWO_SENTS, strict=True))
    return parse(words, heads, deps, morphs, pos=pos)


def test_syntax_stats_counts():
    stats = SyntaxStats(two_sents())
    assert [forms(sent) for sent in stats.sents] == [
        ["The", "house", "built", "by", "workers", "was", "sold"],
        ["She", "said", "that", "he", "did", "not", "want", "to", "leave", "and", "left"],
    ]
    assert all(isinstance(word, TreeWord) for sent in stats.sents for word in sent)
    assert (stats.n_sents, stats.n_words, stats.n_leaves, stats.n_subtrees) == (2, 18, 10, 8)
    assert stats.c_children == {0: 10, 1: 4, 2: 2, 3: 1, 5: 1}
    # The heads of the sentences have the relation root of the document
    assert stats.c_deps["nsubj"] == 2 and stats.c_deps["root"] == 2
    assert "punct" not in stats.c_deps and "ROOT" not in stats.c_deps
    # Clauses: sold; said, want (ccomp, subordinate), leave (xcomp, infinitive) and left
    assert (stats.n_clauses, stats.n_subordinate_clauses, stats.n_complex_sents) == (5, 1, 1)
    assert stats.n_infinitive_clauses == 1
    assert stats.n_coordination_chains == 1
    # built by workers is a participial clause, and both participles are passive
    assert (stats.n_nouns, stats.n_verbs, stats.n_participle_clauses) == (2, 6, 1)
    assert (stats.n_passive, stats.n_agentless_passive) == (2, 1)
    assert (stats.n_infinitives, stats.n_negations, stats.n_split_predicates) == (2, 1, 0)
    assert stats.split_predicates == ()


def test_syntax_stats_metrics():
    stats = SyntaxStats(two_sents())
    # The distances of the first sentence, then of the second
    distances = [1, 5, 1, 1, 2, 1, 1, 4, 3, 2, 1, 5, 1, 2, 1, 9]
    assert stats.get_stats() == {
        "mean_dependency_distance": fmean(distances),
        "std_dependency_distance": pstdev(distances),
        "max_dependency_distance": 7.0,
        "p_adjacent_dependencies": 0.5,
        "tree_depth": 3.5,
        "leaves_per_sent": 5.0,
        "subtrees_per_sent": 4.0,
        "nodes_per_leaf": fmean([7 / 3, 11 / 7]),
        # sold is the seventh word of its sentence, said the second
        "words_before_root": 3.5,
        "verb_valency": 1.0,
        "coordination_chains_per_sent": 0.5,
        "mean_coordination_chain_len": 2.0,
        "clauses_per_sent": 2.5,
        "mean_clause_len": 3.6,
        "subordinate_clauses_per_sent": 0.5,
        "p_complex_sents": 0.5,
        "infinitive_clauses_per_sent": 0.5,
        # T-units: sold; said, with left that shares its subject and the subordinate want
        "t_units_per_sent": 1.0,
        "mean_t_unit_len": 9.0,
        # Clauses of L2SCA: sold, said and want, without left and the infinitive leave
        "clauses_per_t_unit": 1.5,
        "p_complex_t_units": 0.5,
        # sold, said, want, leave and left: the participle built is an attribute of house
        "verb_phrases_per_t_unit": 2.5,
        # said and left: predicates with one subject; house with built, and want under ccomp
        "coordinate_phrases_per_clause": 1 / 3,
        "complex_nominals_per_clause": 2 / 3,
        "modifiers_per_noun": 1.0,
        # by workers is one complement with a preposition, no chain
        "prep_chains_per_sent": 0.0,
        "max_prep_chain_len": 0,
        "participle_clauses_per_sent": 0.5,
        "mean_participle_clause_len": 3.0,
        "p_passive": 1 / 3,
        "p_agentless_passive": 0.5,
        "infinitives_per_sent": 1.0,
        "negations_per_sent": 0.5,
        "split_predicates_per_sent": 0.0,
        # house is the only nominal subject, before sold; there is no nominal object
        "p_preverbal_subjects": 1.0,
        "p_preverbal_objects": nan,
        "pos_edit_distance": levenshtein(*TWO_SENTS_POS) / 11,
        # The two sentences share the auxiliary under a verb and the verb at the root
        "syntax_similarity": 2 / 16,
        "noun_verb_ratio": 1 / 3,
    }
    assert list(stats.get_stats()) == list(SYNTAX_STATS_DESC)


def test_syntax_stats_without_constructions(house):
    stats = SyntaxStats(house)
    assert stats.n_words == 5 and stats.n_clauses == 1
    for name in ("verb_valency", "mean_coordination_chain_len", "mean_participle_clause_len"):
        assert isnan(getattr(stats, name))
    assert isnan(stats.p_passive) and isnan(stats.p_agentless_passive)
    assert isnan(stats.noun_verb_ratio)
    one_word = SyntaxStats(parse(["Yes", "."], [0, 0], ["ROOT", "punct"], pos=["INTJ", "PUNCT"]))
    assert isnan(one_word.mean_dependency_distance) and isnan(one_word.max_dependency_distance)
    assert isnan(one_word.std_dependency_distance) and isnan(one_word.p_adjacent_dependencies)
    assert one_word.tree_depth == 0 and one_word.nodes_per_leaf == 1.0


class Default(SyntaxStats):
    pass


DEFAULT = Default.__new__(Default)


@pytest.mark.parametrize(
    ("words", "heads", "deps", "pos", "morphs", "heads_of_clauses"),
    [
        # A parenthetical word under parataxis is no clause, a predicate is
        (
            ["Well", ",", "he", "came", ",", "I", "think"],
            [3, 3, 3, 3, 6, 6, 3],
            ["parataxis", "punct", "nsubj", "ROOT", "punct", "nsubj", "parataxis"],
            ["INTJ", "PUNCT", "PRON", "VERB", "PUNCT", "PRON", "VERB"],
            None,
            ["came", "think"],
        ),
        # An infinitive under acl and a gerund under advcl are no clauses
        (
            ["the", "wish", "to", "leave", "came", "smiling"],
            [1, 4, 3, 1, 4, 4],
            ["det", "nsubj", "mark", "acl", "ROOT", "advcl"],
            ["DET", "NOUN", "PART", "VERB", "VERB", "VERB"],
            ["", "", "", "VerbForm=Inf", "VerbForm=Fin", "VerbForm=Ger"],
            ["came"],
        ),
        # A subtype counts as its base relation; a conjunct must be a predicate
        (
            ["the", "man", "who", "came", "and", "Ann"],
            [1, 1, 3, 1, 5, 1],
            ["det", "ROOT", "nsubj", "acl:relcl", "cc", "conj"],
            ["DET", "NOUN", "PRON", "VERB", "CCONJ", "PROPN"],
            None,
            ["man", "came"],
        ),
        # A nominal conjunct with a subject of its own is a predicate
        (
            ["He", "came", "and", "she", "glad"],
            [1, 1, 4, 4, 1],
            ["nsubj", "ROOT", "cc", "nsubj", "conj"],
            ["PRON", "VERB", "CCONJ", "PRON", "ADJ"],
            None,
            ["came", "glad"],
        ),
    ],
)
def test_default_clause_heads(words, heads, deps, pos, morphs, heads_of_clauses):
    found = tree(parse(words, heads, deps, morphs, pos=pos))
    assert [word.form for word in found if DEFAULT.is_clause_head(word)] == heads_of_clauses


def test_default_subordinate_clauses():
    # He said that she came and left: left is a conjunct of a subordinate clause
    words = tree(
        parse(
            ["He", "said", "that", "she", "came", "and", "left", "and", "slept"],
            [1, 1, 4, 4, 1, 6, 4, 8, 1],
            ["nsubj", "ROOT", "mark", "nsubj", "ccomp", "cc", "conj", "cc", "conj"],
            pos=["PRON", "VERB", "SCONJ", "PRON", "VERB", "CCONJ", "VERB", "CCONJ", "VERB"],
        )
    )
    assert [word.form for word in words if DEFAULT.is_subordinate_clause_head(word)] == [
        "came",
        "left",
    ]


def test_default_participle_clauses():
    words = tree(
        parse(
            ["the", "letters", "written", "has", "written", "sent", "written", "home"],
            [1, 5, 1, 4, 5, 5, 5, 6],
            ["det", "nsubj", "acl", "aux", "advcl", "ROOT", "advcl", "obl"],
            ["", "", "VerbForm=Part", "", "VerbForm=Part", "VerbForm=Part", "VerbForm=Part", ""],
            pos=["DET", "NOUN", "VERB", "AUX", "VERB", "VERB", "VERB", "NOUN"],
        )
    )
    # No dependent, an auxiliary, the head of the sentence: only written home is a clause
    assert [word.index for word in words if DEFAULT.is_participle_clause(word)] == [6]


@pytest.mark.parametrize(
    ("deps", "passive", "agentless"),
    [
        (["nsubj:pass", "aux:pass", "ROOT", "case", "obl:agent"], True, False),
        (["nsubjpass", "auxpass", "ROOT", "prep", "agent"], True, False),
        (["nsubjpass", "auxpass", "ROOT", "prep", "obl"], True, True),
        (["nsubj", "aux", "ROOT", "case", "obl"], False, False),
    ],
)
def test_default_passive_by_both_schemes(deps, passive, agentless):
    words = tree(
        parse(
            ["It", "was", "built", "by", "them"],
            [2, 2, 2, 4, 2],
            deps,
            pos=["PRON", "AUX", "VERB", "ADP", "PRON"],
        )
    )
    assert DEFAULT.is_passive(words[2]) is passive
    assert DEFAULT.is_agentless(words[2]) is agentless
    assert not DEFAULT.is_passive(words[1])


def test_default_passive_by_voice():
    word = tree(parse(["built"], [0], ["ROOT"], ["Voice=Pass"], pos=["VERB"]))[0]
    assert DEFAULT.is_passive(word) and DEFAULT.is_agentless(word)


def test_default_negations():
    doc = parse(
        ["Neither", "he", "nor", "she", "never", "came"],
        [1, 5, 3, 1, 5, 5],
        ["cc:preconj", "nsubj", "cc", "conj", "advmod", "ROOT"],
        ["Polarity=Neg", "", "Polarity=Neg", "", "", ""],
        pos=["CCONJ", "PRON", "CCONJ", "PRON", "ADV", "VERB"],
    )
    assert not any(DEFAULT.is_negation(word) for word in tree(doc))

    class Negations(SyntaxStats):
        negation_words = frozenset({"never"})

    assert Negations(doc).n_negations == 1

    # A form in NFD matches the list in NFC (fold_form)
    class Spanish(SyntaxStats):
        negation_words = frozenset({"jamás"})

    doc = parse(["Jama\u0301s", "vino"], [1, 1], ["advmod", "ROOT"], pos=["ADV", "VERB"])
    assert Spanish(doc).n_negations == 1


class Hooked(SyntaxStats):
    """A language with split predicates, its own statistic and a parser of strings"""

    requires_lemmas = True
    stats_desc: ClassVar[dict[str, str]] = {
        **SYNTAX_STATS_DESC,
        "chains_per_sent": "Chains of nmod per sentence",
    }

    def __init__(self, source):
        super().__init__(source)
        chains = [
            length for sent in self.sents for length in calc_modifier_chains(sent, self.is_chain)
        ]
        self.chains_per_sent = len(chains) / self.n_sents

    @staticmethod
    def is_chain(word):
        return word.deprel == "nmod"

    def parse(self, source):
        if isinstance(source, str):
            words = source.split()
            source = parsed(
                words,
                heads=[1, 1, 3, 1, 5, 3],
                deps=["det", "ROOT", "det", "nmod", "det", "nmod"],
                lemmas=[word.lower() for word in words],
                pos=["DET", "VERB", "DET", "NOUN", "DET", "NOUN"],
            )
        return super().parse(source)

    def find_split_predicates(self, words):
        return [(words[1], words[3])]


def test_hooks():
    stats = Hooked("The use the water the river")
    assert stats.split_predicates == ("use water",)
    assert stats.n_split_predicates == 1 and stats.split_predicates_per_sent == 1.0
    assert stats.get_stats()["chains_per_sent"] == 1.0
    assert list(stats.get_stats())[-1] == "chains_per_sent"


@pytest.mark.parametrize(
    ("source", "error", "message"),
    [
        # A string of the default parse has no dependency parse
        ("The house", SourceError, MESSAGES["no_parse"]),
        (5, SourceTypeError, MESSAGES["source_type"].format(type="int")),
        (parsed(["The", "house"]), SourceError, MESSAGES["no_parse"]),
        (parse(["The", "house"], [1, 1], ["det", "ROOT"]), SourceError, MESSAGES["no_pos"]),
        (
            parse([",", "."], [1, 1], ["punct", "ROOT"], pos=["PUNCT", "PUNCT"]),
            SourceError,
            MESSAGES["no_words"],
        ),
    ],
)
def test_syntax_stats_errors(source, error, message):
    with pytest.raises(error, match=f"^{re.escape(message)}$"):
        SyntaxStats(source)


def test_lemmas_required():
    class Lemmas(SyntaxStats):
        requires_lemmas = True

    doc = parse(["Yes"], [0], ["ROOT"], pos=["INTJ"])
    assert SyntaxStats(doc).n_words == 1
    with pytest.raises(SourceError, match=f"^{re.escape(MESSAGES['no_lemmas'])}$"):
        Lemmas(doc)


def test_is_predicate():
    words = tree(
        parse(
            ["She", "is", "tall", ",", "surely"],
            [2, 2, 2, 2, 2],
            ["nsubj", "cop", "ROOT", "punct", "parataxis"],
            ["", "VerbForm=Fin", "", "", ""],
            pos=["PRON", "AUX", "ADJ", "PUNCT", "ADV"],
        )
    )
    assert [word.form for word in words if is_predicate(word)] == ["is", "tall"]
    # An auxiliary without a verb form is none: the conditional particle б of ВКП(б) a model
    # attaches as a parataxis
    doc = parse(
        ["ВКП", "(", "б", ")", "росла"],
        [4, 2, 0, 2, 4],
        ["nsubj", "punct", "parataxis", "punct", "ROOT"],
        ["", "", "Mood=Cnd", "", "VerbForm=Fin"],
        pos=["PROPN", "PUNCT", "AUX", "PUNCT", "VERB"],
    )
    words = tree(doc)
    assert not is_predicate(words[2]) and not is_clause_head(words[2])
    assert is_predicate(words[2], verb_form=lambda word: "Fin")
    assert SyntaxStats(doc).n_verb_phrases == 1
    # An auxiliary with a non-finite form is one: the copula of ClearNLP heads its clause
    words = tree(
        parse(
            ["He", "left", "to", "be", "safe"],
            [1, 1, 3, 1, 3],
            ["nsubj", "ROOT", "aux", "advcl", "acomp"],
            ["", "VerbForm=Fin", "", "VerbForm=Inf", ""],
            pos=["PRON", "VERB", "PART", "AUX", "ADJ"],
        )
    )
    assert is_predicate(words[3]) and is_clause_head(words[3])
    # A short form is a predicate by the hook of the language: упитаны
    word = tree(parse(["упитаны"], [0], ["ROOT"], ["Variant=Short"], pos=["ADJ"]))[0]
    assert not is_predicate(word) and is_predicate(word, verb_form=short_is_finite)


def test_is_parenthetical_parataxis():
    """A parenthetical verb of parataxis:discourse is no clause, a parenthetical clause with a
    mark or a subject of its own is one"""
    words = tree(
        document(
            ["He", ",", "seems", ",", "left", ",", "as", "said", ",", "I", "think", "."],
            [5, 3, 5, 3, 0, 8, 8, 5, 11, 11, 5, 5],
            [
                "nsubj", "punct", "parataxis:discourse", "punct", "root", "punct", "mark",
                "parataxis:discourse", "punct", "nsubj", "parataxis:discourse", "punct",
            ],
            upos=[
                "PRON", "PUNCT", "VERB", "PUNCT", "VERB", "PUNCT", "SCONJ", "VERB", "PUNCT",
                "PRON", "VERB", "PUNCT",
            ],
        )
    )  # fmt: skip
    assert [word.form for word in words if is_parenthetical_parataxis(word)] == ["seems"]
    assert [word.form for word in words if is_clause_head(word)] == ["left", "said", "think"]


def test_count_noun_modifiers():
    words = tree(
        parse(
            ["the", "two", "old", "houses", "of", "Ann", "and", "flats", ",", "sold"],
            [3, 3, 3, 3, 5, 3, 7, 3, 9, 3],
            ["det", "nummod", "amod", "ROOT", "case", "nmod:poss", "cc", "conj", "punct", "acl"],
        )
    )
    assert count_noun_modifiers(words[3]) == 5
    assert count_noun_modifiers(words[5]) == 0


def nmod(word):
    return word.deprel == "nmod"


def test_modifier_chains():
    # the use of the water of the river of the town, and the color of the sky
    words = tree(
        parse(
            ["use", "water", "river", "town", "color", "sky", "x"],
            [0, 0, 1, 2, 1, 4, 6],
            ["ROOT", "nmod", "nmod", "nmod", "nmod", "nmod", "ROOT"],
        )
    )
    # One chain from water: its longest branch is water - river - town
    assert calc_modifier_chains(words, nmod) == [3]
    assert calc_modifier_chains(words, lambda word: False) == []
    # Every word a modifier: the head of the sentence starts the only chain, x is alone
    assert calc_modifier_chains(words, lambda word: True) == [4]


# Yesterday the cat of the neighbour slept on the mat of the house of the mayor . Came the
# spring , and the guests it saw the city .
ORDER = [
    ("Yesterday", 6, "advmod", "ADV"),
    ("the", 2, "det", "DET"),
    ("cat", 6, "nsubj", "NOUN"),
    ("of", 5, "case", "ADP"),
    ("the", 5, "det", "DET"),
    ("neighbour", 2, "nmod", "NOUN"),
    ("slept", 6, "ROOT", "VERB"),
    ("on", 9, "case", "ADP"),
    ("the", 9, "det", "DET"),
    ("mat", 6, "obl", "NOUN"),
    ("of", 12, "case", "ADP"),
    ("the", 12, "det", "DET"),
    ("house", 9, "nmod", "NOUN"),
    ("of", 15, "case", "ADP"),
    ("the", 15, "det", "DET"),
    ("mayor", 12, "nmod", "NOUN"),
    (".", 6, "punct", "PUNCT"),
    ("Came", 17, "ROOT", "VERB"),
    ("the", 19, "det", "DET"),
    ("spring", 17, "nsubj", "NOUN"),
    (",", 25, "punct", "PUNCT"),
    ("and", 25, "cc", "CCONJ"),
    ("the", 23, "det", "DET"),
    ("guests", 25, "nsubj", "NOUN"),
    ("it", 25, "obj", "PRON"),
    ("saw", 17, "conj", "VERB"),
    ("the", 27, "det", "DET"),
    ("city", 25, "obj", "NOUN"),
    (".", 17, "punct", "PUNCT"),
]


def order_doc():
    words, heads, deps, pos = (list(column) for column in zip(*ORDER, strict=True))
    starts = [i in (0, 17) for i in range(len(words))]
    return parsed(words, heads, deps, pos=pos, sent_starts=starts)


def test_prepositional_chains_and_the_order_of_the_members():
    stats = SyntaxStats(order_doc())
    # of the neighbour is a single complement; on the mat of the house of the mayor starts at
    # the complement of the verb (obl) and holds three
    assert stats.n_prep_chains == 1 and stats.max_prep_chain_len == 3
    assert stats.prep_chains_per_sent == 0.5
    # slept is the seventh word, Came the first
    assert stats.words_before_root == 3.0
    # cat and guests stand before their verbs, spring after; the pronoun it is no nominal object
    assert (stats.n_nominal_subjects, stats.n_preverbal_subjects) == (3, 2)
    assert stats.p_preverbal_subjects == 2 / 3
    assert (stats.n_nominal_objects, stats.n_preverbal_objects) == (1, 0)
    assert stats.p_preverbal_objects == 0.0


def test_prepositional_complements():
    assert [word.form for word in tree(order_doc()) if is_prep_complement(word)] == [
        "neighbour",
        "mat",
        "house",
        "mayor",
    ]
    # A complement without an adposition (a case of its own) is none
    bare = tree(
        parse(
            ["the", "use", "water"],
            [1, 1, 1],
            ["det", "ROOT", "nmod"],
            pos=["DET", "NOUN", "NOUN"],
        )
    )
    assert not is_prep_complement(bare[2])
    # A subtype is the base relation; a possessive marker is no adposition
    sub = tree(
        parse(
            ["went", "to", "town", "John", "'s"],
            [0, 2, 0, 0, 3],
            ["ROOT", "case", "obl:to", "nmod:poss", "case"],
            pos=["VERB", "ADP", "NOUN", "PROPN", "PART"],
        )
    )
    assert is_prep_complement(sub[2]) and not is_prep_complement(sub[3])


def test_hook_of_the_prepositional_complements():
    class OnlyNmod(SyntaxStats):
        def is_prep_complement(self, word):
            return word.deprel == "nmod" and super().is_prep_complement(word)

    # Without the obl of the verb the chain is of the house of the mayor
    stats = OnlyNmod(order_doc())
    assert stats.n_prep_chains == 1 and stats.max_prep_chain_len == 2


def test_prepositional_complements_of_several_words_and_of_a_copula():
    # sat close to the door of the house: close begins the preposition, to is fixed to it
    doc = parse(
        ["sat", "close", "to", "the", "door", "of", "the", "house"],
        [0, 4, 1, 4, 0, 7, 7, 4],
        ["ROOT", "case", "fixed", "det", "obl", "case", "det", "nmod"],
        pos=["VERB", "ADV", "ADP", "DET", "NOUN", "ADP", "DET", "NOUN"],
    )
    assert is_prep_complement(tree(doc)[4]) and SyntaxStats(doc).max_prep_chain_len == 2
    # was in the house of the mayor: the predicate with a copula is the first link
    doc = parse(
        ["was", "in", "the", "house", "of", "the", "mayor"],
        [3, 3, 3, 3, 6, 6, 3],
        ["cop", "case", "det", "ROOT", "case", "det", "nmod"],
        pos=["AUX", "ADP", "DET", "NOUN", "ADP", "DET", "NOUN"],
    )
    assert is_prep_complement(tree(doc)[3]) and SyntaxStats(doc).max_prep_chain_len == 2
    # talked about the house that was by the river: the predicate of the relative clause is
    # no link of the chain of house
    doc = parse(
        ["talked", "about", "the", "house", "that", "was", "by", "the", "river"],
        [0, 3, 3, 0, 8, 8, 8, 8, 3],
        ["ROOT", "case", "det", "obl", "nsubj", "cop", "case", "det", "acl:relcl"],
        pos=["VERB", "ADP", "DET", "NOUN", "PRON", "AUX", "ADP", "DET", "NOUN"],
    )
    assert not is_prep_complement(tree(doc)[8]) and SyntaxStats(doc).n_prep_chains == 0
    # A conjunct of a complement starts no chain of its own
    doc = parse(
        ["lived", "in", "town", "and", "in", "the", "centre", "of", "the", "city"],
        [0, 2, 0, 6, 6, 6, 2, 9, 9, 6],
        ["ROOT", "case", "obl", "cc", "case", "det", "conj", "case", "det", "nmod"],
        pos=["VERB", "ADP", "NOUN", "CCONJ", "ADP", "DET", "NOUN", "ADP", "DET", "NOUN"],
    )
    assert SyntaxStats(doc).n_prep_chains == 0


def test_prepositional_chain_of_a_predicate_without_a_copula():
    # he in the house of the mayor: a language that drops the copula of the present tense
    doc = parse(
        ["he", "in", "the", "house", "of", "the", "mayor"],
        [3, 3, 3, 3, 6, 6, 3],
        ["nsubj", "case", "det", "ROOT", "case", "det", "nmod"],
        pos=["PRON", "ADP", "DET", "NOUN", "ADP", "DET", "NOUN"],
    )
    assert is_prep_complement(tree(doc)[3]) and SyntaxStats(doc).max_prep_chain_len == 2


# The man and the woman came ; she was tired , and he said that they left .
L2SCA = [
    ("The", 1, "det", "DET"),
    ("man", 5, "nsubj", "NOUN"),
    ("and", 4, "cc", "CCONJ"),
    ("the", 4, "det", "DET"),
    ("woman", 1, "conj", "NOUN"),
    ("came", 5, "ROOT", "VERB"),
    (";", 9, "punct", "PUNCT"),
    ("she", 9, "nsubj", "PRON"),
    ("was", 9, "cop", "AUX"),
    ("tired", 5, "parataxis", "ADJ"),
    (",", 13, "punct", "PUNCT"),
    ("and", 13, "cc", "CCONJ"),
    ("he", 13, "nsubj", "PRON"),
    ("said", 9, "conj", "VERB"),
    ("that", 16, "mark", "SCONJ"),
    ("they", 16, "nsubj", "PRON"),
    ("left", 13, "ccomp", "VERB"),
    (".", 5, "punct", "PUNCT"),
]


def l2sca_doc():
    words, heads, deps, pos = (list(column) for column in zip(*L2SCA, strict=True))
    return parsed(words, heads, deps, pos=pos)


def test_t_units_and_phrases():
    stats = SyntaxStats(l2sca_doc())
    # came, tired by parataxis and said by conj are main clauses; left is subordinate
    assert (stats.n_clauses, stats.n_t_units, stats.n_complex_t_units) == (4, 3, 1)
    assert stats.t_units_per_sent == 3.0 and stats.mean_t_unit_len == 15 / 3
    assert stats.clauses_per_t_unit == 4 / 3 and stats.p_complex_t_units == 1 / 3
    # the man and the woman is a coordinate phrase; three verbs and a predicate with a copula
    assert stats.n_coordinate_phrases == 1 and stats.coordinate_phrases_per_clause == 0.25
    assert stats.n_verb_phrases == 4 and stats.verb_phrases_per_t_unit == 4 / 3
    # left under ccomp is a nominal clause; no noun has a modifier of a complex nominal
    assert stats.n_complex_nominals == 1 and stats.complex_nominals_per_clause == 0.25


def test_coordinated_subordinate_clauses_make_no_t_unit():
    # he said that they came and that they left: left is a conjunct of a subordinate clause
    doc = parse(
        ["he", "said", "that", "they", "came", "and", "that", "they", "left"],
        [1, 1, 4, 4, 1, 8, 8, 8, 4],
        ["nsubj", "ROOT", "mark", "nsubj", "ccomp", "cc", "mark", "nsubj", "conj"],
        pos=["PRON", "VERB", "SCONJ", "PRON", "VERB", "CCONJ", "SCONJ", "PRON", "VERB"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_complex_t_units) == (1, 1)


def test_clauses_of_l2sca():
    fin, inf = "VerbForm=Fin", "VerbForm=Inf"
    # he took the bucket and went for water: one clause of L2SCA with a coordinate phrase
    stats = SyntaxStats(
        parse(
            ["he", "took", "the", "bucket", "and", "went", "for", "water"],
            [1, 1, 3, 1, 5, 1, 7, 5],
            ["nsubj", "ROOT", "det", "obj", "cc", "conj", "case", "obl"],
            ["", fin, "", "", "", fin, "", ""],
            pos=["PRON", "VERB", "DET", "NOUN", "CCONJ", "VERB", "ADP", "NOUN"],
        )
    )
    assert (stats.n_clauses, stats.n_l2sca_clauses, stats.n_t_units) == (2, 1, 1)
    assert stats.clauses_per_t_unit == 1.0 and stats.coordinate_phrases_per_clause == 1.0
    # he wants to leave: the infinitive clause is no clause of L2SCA
    stats = SyntaxStats(
        parse(
            ["he", "wants", "to", "leave"],
            [1, 1, 3, 1],
            ["nsubj", "ROOT", "mark", "xcomp"],
            ["", fin, "", inf],
            pos=["PRON", "VERB", "PART", "VERB"],
        )
    )
    assert (stats.n_clauses, stats.n_l2sca_clauses, stats.clauses_per_t_unit) == (2, 1, 1.0)


def test_attributive_participles_are_no_verb_phrases():
    part = "VerbForm=Part"
    # the singing and dancing bird sang: the participles are attributes of the noun
    doc = parse(
        ["the", "singing", "and", "dancing", "bird", "sang"],
        [4, 4, 3, 1, 5, 5],
        ["det", "amod", "cc", "conj", "nsubj", "ROOT"],
        ["", part, "", part, "", "VerbForm=Fin"],
        pos=["DET", "VERB", "CCONJ", "VERB", "NOUN", "VERB"],
    )
    assert SyntaxStats(doc).n_verb_phrases == 1
    # the house built and the house being built: an auxiliary makes a verb phrase of it
    for words, heads, deps, morphs, pos, phrases in (
        (
            ["the", "house", "built"],
            [1, 1, 1],
            ["det", "ROOT", "acl"],
            ["", "", part],
            ["DET", "NOUN", "VERB"],
            0,
        ),
        (
            ["the", "house", "being", "built"],
            [1, 1, 3, 1],
            ["det", "ROOT", "aux", "acl"],
            ["", "", "VerbForm=Ger", part],
            ["DET", "NOUN", "AUX", "VERB"],
            1,
        ),
    ):
        assert SyntaxStats(parse(words, heads, deps, morphs, pos=pos)).n_verb_phrases == phrases
    # дом , который построен: a participle with a subject of its own is a predicate
    doc = parse(
        ["дом", ",", "который", "построен"],
        [0, 3, 3, 0],
        ["ROOT", "punct", "nsubj:pass", "acl:relcl"],
        ["", "", "", part],
        pos=["NOUN", "PUNCT", "PRON", "VERB"],
    )
    assert SyntaxStats(doc).n_verb_phrases == 1
    # slamming the door: a converb under advcl is a verb phrase
    doc = parse(
        ["slamming", "the", "door", "he", "left"],
        [4, 2, 0, 4, 4],
        ["advcl", "det", "obj", "nsubj", "ROOT"],
        ["VerbForm=Ger", "", "", "", "VerbForm=Fin"],
        pos=["VERB", "DET", "NOUN", "PRON", "VERB"],
    )
    assert SyntaxStats(doc).n_verb_phrases == 2


class Marked(SyntaxStats):
    subordinating_marks: ClassVar[frozenset[str]] = frozenset({"for", "so that"})


def test_subordinating_marks():
    fin = "VerbForm=Fin"
    # he left , for he was tired and she slept: the model attaches the clause of for as conj
    doc = parse(
        ["he", "left", ",", "for", "he", "was", "tired", "and", "she", "slept"],
        [1, 1, 6, 6, 6, 6, 1, 9, 9, 6],
        ["nsubj", "ROOT", "punct", "mark", "nsubj", "cop", "conj", "cc", "nsubj", "conj"],
        ["", fin, "", "", "", fin, "", "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ", "CCONJ", "PRON", "VERB"],
    )
    words = tree(doc)
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses, stats.n_complex_t_units) == (3, 0, 0)
    # slept, a conjunct with a subject of its own, belongs to the marked clause
    stats = Marked(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses, stats.n_complex_t_units) == (1, 2, 1)
    assert is_subordinate_clause_head(words[6], subordinating_marks={"for"})
    assert not is_subordinate_clause_head(words[6], subordinating_marks={"because"})
    assert is_subordinate_clause_head(words[9], subordinating_marks={"for"})
    # he left , for he was tired and cried: a conjunct sharing the subject may be a predicate of
    # the main clause, which a model attaches to the marked one too
    shared = parse(
        ["he", "left", ",", "for", "he", "was", "tired", "and", "cried"],
        [1, 1, 6, 6, 6, 6, 1, 8, 6],
        ["nsubj", "ROOT", "punct", "mark", "nsubj", "cop", "conj", "cc", "conj"],
        ["", fin, "", "", "", fin, "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ", "CCONJ", "VERB"],
    )
    assert not is_subordinate_clause_head(tree(shared)[8], subordinating_marks={"for"})
    assert Marked(shared).n_subordinate_clauses == 1
    # he left , for he was tired , she slept: a conjunct with a subject of its own and without a
    # conjunction of its own is a main clause a model attaches to the marked one
    asyndetic = parse(
        ["he", "left", ",", "for", "he", "was", "tired", ",", "she", "slept"],
        [1, 1, 6, 6, 6, 6, 1, 9, 9, 6],
        ["nsubj", "ROOT", "punct", "mark", "nsubj", "cop", "conj", "punct", "nsubj", "conj"],
        ["", fin, "", "", "", fin, "", "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ", "PUNCT", "PRON", "VERB"],
    )
    assert not is_subordinate_clause_head(tree(asyndetic)[9], subordinating_marks={"for"})
    stats = Marked(asyndetic)
    assert (stats.n_t_units, stats.n_subordinate_clauses, stats.n_complex_t_units) == (2, 1, 1)
    # he left , for he was tired , she slept and they ate: ate is coordinated to slept, a main
    # clause, so it takes no mark either
    chain = parse(
        [
            "he",
            "left",
            ",",
            "for",
            "he",
            "was",
            "tired",
            ",",
            "she",
            "slept",
            "and",
            "they",
            "ate",
        ],
        [1, 1, 6, 6, 6, 6, 1, 9, 9, 6, 12, 12, 9],
        [
            *["nsubj", "ROOT", "punct", "mark", "nsubj", "cop", "conj", "punct", "nsubj"],
            *["conj", "cc", "nsubj", "conj"],
        ],
        ["", fin, "", "", "", fin, "", "", "", fin, "", "", fin],
        pos=[
            *["PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ", "PUNCT", "PRON", "VERB"],
            *["CCONJ", "PRON", "VERB"],
        ],
    )
    assert not is_subordinate_clause_head(tree(chain)[12], subordinating_marks={"for"})
    stats = Marked(chain)
    assert (stats.n_t_units, stats.n_subordinate_clauses, stats.n_complex_t_units) == (3, 1, 1)
    # he said that I left , for I was tired , he slept: slept takes the kind of left, a nominal
    # clause
    nominal = parse(
        ["he", "said", "that", "I", "left", ",", "for", "I", "was", "tired", ",", "he", "slept"],
        [1, 1, 4, 4, 1, 9, 9, 9, 9, 4, 12, 12, 9],
        [
            *["nsubj", "ROOT", "mark", "nsubj", "ccomp", "punct", "mark", "nsubj", "cop", "conj"],
            *["punct", "nsubj", "conj"],
        ],
        ["", fin, "", "", fin, "", "", "", fin, "", "", "", fin],
        pos=[
            *["PRON", "VERB", "SCONJ", "PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ"],
            *["PUNCT", "PRON", "VERB"],
        ],
    )
    assert is_subordinate_clause_head(tree(nominal)[12], subordinating_marks={"for"})
    stats = Marked(nominal)
    assert (stats.n_t_units, stats.n_subordinate_clauses, stats.n_complex_nominals) == (1, 3, 2)
    # he came , to help and she stayed, the infinitive attached to the comma: the clause stayed
    # joins is none
    comma = parse(
        ["he", "came", ",", "to", "help", "and", "she", "stayed"],
        [1, 1, 1, 4, 2, 7, 7, 4],
        ["nsubj", "ROOT", "punct", "mark", "advcl", "cc", "nsubj", "conj"],
        ["", fin, "", "", "VerbForm=Inf", "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "PART", "VERB", "CCONJ", "PRON", "VERB"],
    )
    stats = SyntaxStats(comma)
    assert (stats.n_t_units, stats.n_complex_nominals) == (1, 0)

    class HookOnly(SyntaxStats):
        def is_subordinating_mark(self, word):
            return word.form.lower() == "for"

    # The hook alone, without subordinating_marks, marks the clause for every count
    stats = HookOnly(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses, stats.n_complex_t_units) == (1, 2, 1)
    # A check of the mark word instead of the set
    assert is_subordinate_clause_head(words[6], is_subordinating_mark=lambda mark: mark.index == 3)
    assert not is_subordinate_clause_head(words[6], is_subordinating_mark=lambda mark: False)

    class Contextual(Marked):
        def is_subordinating_mark(self, word):
            return super().is_subordinating_mark(word) and word.head.form != "tired"

    stats = Contextual(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses) == (3, 0)
    # he left , for tired: a marked conjunct sharing the subject is a clause, no coordination
    doc = parse(
        ["he", "left", ",", "for", "tired"],
        [1, 1, 4, 4, 1],
        ["nsubj", "ROOT", "punct", "mark", "conj"],
        ["", fin, "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "VERB"],
    )
    for cls, counts in ((SyntaxStats, (1, 1, 0)), (Marked, (2, 0, 1))):
        stats = cls(doc)
        assert (
            stats.n_l2sca_clauses,
            stats.n_coordinate_phrases,
            stats.n_subordinate_clauses,
        ) == counts
    # we left , so that they slept: a parataxis with a mark of a fixed expression
    doc = parse(
        ["we", "left", ",", "so", "that", "they", "slept"],
        [1, 1, 6, 6, 3, 6, 1],
        ["nsubj", "ROOT", "punct", "mark", "fixed", "nsubj", "parataxis"],
        ["", fin, "", "", "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "ADV", "SCONJ", "PRON", "VERB"],
    )
    assert (SyntaxStats(doc).n_subordinate_clauses, Marked(doc).n_subordinate_clauses) == (0, 1)
    assert (SyntaxStats(doc).n_t_units, Marked(doc).n_t_units) == (2, 1)
    # we came , for work: a marked infinitive is an infinitive clause and no T-unit
    doc = parse(
        ["we", "came", ",", "for", "work"],
        [1, 1, 4, 4, 1],
        ["nsubj", "ROOT", "punct", "mark", "parataxis"],
        ["", fin, "", "", "VerbForm=Inf"],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "VERB"],
    )
    stats = Marked(doc)
    assert (stats.n_t_units, stats.n_l2sca_clauses, stats.n_infinitive_clauses) == (1, 1, 1)
    assert stats.clauses_per_t_unit == 1.0 and stats.n_subordinate_clauses == 0
    # we came , for work and slept: the finite conjunct of the marked infinitive is neither an
    # infinitive clause nor a subordinate one
    doc = parse(
        ["we", "came", ",", "for", "work", "and", "slept"],
        [1, 1, 4, 4, 1, 6, 4],
        ["nsubj", "ROOT", "punct", "mark", "parataxis", "cc", "conj"],
        ["", fin, "", "", "VerbForm=Inf", "", fin],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "VERB", "CCONJ", "VERB"],
    )
    stats = Marked(doc)
    assert (stats.n_infinitive_clauses, stats.n_subordinate_clauses) == (1, 0)
    # we came , for work and rest: an infinitive conjunct belongs to the marked infinitive
    doc = parse(
        ["we", "came", ",", "for", "work", "and", "rest"],
        [1, 1, 4, 4, 1, 6, 4],
        ["nsubj", "ROOT", "punct", "mark", "parataxis", "cc", "conj"],
        ["", fin, "", "", "VerbForm=Inf", "", "VerbForm=Inf"],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "VERB", "CCONJ", "VERB"],
    )
    assert Marked(doc).n_infinitive_clauses == 2
    # he left and ran , for he was tired and slept: two coordinations, left and tired
    doc = parse(
        ["he", "left", "and", "ran", ",", "for", "he", "was", "tired", "and", "slept"],
        [1, 1, 3, 1, 8, 8, 8, 8, 1, 10, 8],
        ["nsubj", "ROOT", "cc", "conj", "punct", "mark", "nsubj", "cop", "conj", "cc", "conj"],
        ["", fin, "", fin, "", "", "", fin, "", "", fin],
        pos=[
            "PRON",
            "VERB",
            "CCONJ",
            "VERB",
            "PUNCT",
            "SCONJ",
            "PRON",
            "AUX",
            "ADJ",
            "CCONJ",
            "VERB",
        ],
    )
    assert (SyntaxStats(doc).n_coordinate_phrases, Marked(doc).n_coordinate_phrases) == (1, 2)
    # he left , for he was tired , she said: a clause under a subordinate one is no T-unit
    doc = parse(
        ["he", "left", ",", "for", "he", "was", "tired", ",", "she", "said"],
        [1, 1, 6, 6, 6, 6, 1, 9, 9, 6],
        ["nsubj", "ROOT", "punct", "mark", "nsubj", "cop", "conj", "punct", "nsubj", "parataxis"],
        ["", fin, "", "", "", fin, "", "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ", "PUNCT", "PRON", "VERB"],
    )
    assert (SyntaxStats(doc).n_t_units, Marked(doc).n_t_units) == (3, 1)
    words = tree(doc)
    # A mark in NFD matches the list in NFC (fold_form)
    mark = tree(parse(["Segu\u0301n", "vino"], [1, 1], ["mark", "ROOT"], pos=["SCONJ", "VERB"]))[0]
    assert is_subordinating_mark(mark, subordinating_marks={"según"})
    with pytest.raises(SourceTypeError):
        is_subordinating_mark(words[3], subordinating_marks="so that")
    with pytest.raises(SourceTypeError):
        is_subordinate_clause_head(words[6], is_subordinating_mark="so that")
    with pytest.raises(SourceTypeError):
        is_subordinate_clause_head(words[6], subordinating_marks="so that")
    with pytest.raises(SourceTypeError):
        is_infinitive_clause_head(words[6], subordinating_marks=[1])
    with pytest.raises(SourceTypeError):

        class Wrong(SyntaxStats):
            subordinating_marks: ClassVar = frozenset({1})


def test_is_subordinating_mark():
    # we left , so that they slept: the mark with the words of its fixed expression
    words = tree(
        parse(
            ["we", "left", ",", "so", "that", "they", "slept"],
            [1, 1, 6, 6, 3, 6, 1],
            ["nsubj", "ROOT", "punct", "mark", "fixed", "nsubj", "parataxis"],
            pos=["PRON", "VERB", "PUNCT", "ADV", "SCONJ", "PRON", "VERB"],
        )
    )
    assert is_subordinating_mark(words[3], subordinating_marks={"so that"})
    assert not is_subordinating_mark(words[3], subordinating_marks={"so"})
    # A word of another relation and no marks are none
    assert not is_subordinating_mark(
        words[4], subordinating_marks={"that"}
    ) and not is_subordinating_mark(words[3])


def test_finite_conjunct_of_an_infinitive_clause():
    # he wants to leave and leaves: a model attaches the finite verb to the infinitive, which
    # makes it neither an infinitive clause nor a subordinate one
    fin, inf = "VerbForm=Fin", "VerbForm=Inf"
    words = tree(
        parse(
            ["he", "wants", "to", "leave", "and", "leaves"],
            [1, 1, 3, 1, 5, 3],
            ["nsubj", "ROOT", "mark", "xcomp", "cc", "conj"],
            ["", fin, "", inf, "", fin],
            pos=["PRON", "VERB", "PART", "VERB", "CCONJ", "VERB"],
        )
    )
    assert is_infinitive_clause_head(words[3]) and not is_infinitive_clause_head(words[5])
    assert not is_subordinate_clause_head(words[5])
    # I know that he left and stay: an infinitive conjunct of a finite subordinate clause is an
    # infinitive clause, not a subordinate one
    words = tree(
        parse(
            ["I", "know", "that", "he", "left", "and", "stay"],
            [1, 1, 4, 4, 1, 6, 4],
            ["nsubj", "ROOT", "mark", "nsubj", "ccomp", "cc", "conj"],
            ["", fin, "", "", fin, "", inf],
            pos=["PRON", "VERB", "SCONJ", "PRON", "VERB", "CCONJ", "VERB"],
        )
    )
    assert is_infinitive_clause_head(words[6]) and not is_subordinate_clause_head(words[6])
    # he came to help and she stayed: a finite conjunct with a subject of its own of the
    # infinitive joins the clause of came, a T-unit of its own
    doc = parse(
        ["he", "came", "to", "help", "and", "she", "stayed"],
        [1, 1, 3, 1, 6, 6, 3],
        ["nsubj", "ROOT", "mark", "advcl", "cc", "nsubj", "conj"],
        ["", fin, "", inf, "", "", fin],
        pos=["PRON", "VERB", "PART", "VERB", "CCONJ", "PRON", "VERB"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_l2sca_clauses, stats.clauses_per_t_unit) == (2, 2, 1.0)
    stayed = tree(doc)[6]
    assert not stats.is_infinitive_clause_head(stayed)
    assert not stats.is_subordinate_clause_head(stayed)
    # I know that he wants to leave and she leaves: under a subordinate clause it is one too
    doc = parse(
        ["I", "know", "that", "he", "wants", "to", "leave", "and", "she", "leaves"],
        [1, 1, 4, 4, 1, 6, 4, 9, 9, 6],
        ["nsubj", "ROOT", "mark", "nsubj", "ccomp", "mark", "xcomp", "cc", "nsubj", "conj"],
        ["", fin, "", "", fin, "", inf, "", "", fin],
        pos=["PRON", "VERB", "SCONJ", "PRON", "VERB", "PART", "VERB", "CCONJ", "PRON", "VERB"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses, stats.n_infinitive_clauses) == (1, 2, 1)
    # he wants to try to leave and she leaves: the clause the chain of infinitives completes
    doc = parse(
        ["he", "wants", "to", "try", "to", "leave", "and", "she", "leaves"],
        [1, 1, 3, 1, 5, 3, 8, 8, 5],
        ["nsubj", "ROOT", "mark", "xcomp", "mark", "xcomp", "cc", "nsubj", "conj"],
        ["", fin, "", inf, "", inf, "", "", fin],
        pos=["PRON", "VERB", "PART", "VERB", "PART", "VERB", "CCONJ", "PRON", "VERB"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses) == (2, 0)
    # he came to try to leave and she left: the chain of infinitives up to the finite came
    doc = parse(
        ["he", "came", "to", "try", "to", "leave", "and", "she", "left"],
        [1, 1, 3, 1, 5, 3, 8, 8, 5],
        ["nsubj", "ROOT", "mark", "advcl", "mark", "xcomp", "cc", "nsubj", "conj"],
        ["", fin, "", inf, "", inf, "", "", fin],
        pos=["PRON", "VERB", "PART", "VERB", "PART", "VERB", "CCONJ", "PRON", "VERB"],
    )
    stats = SyntaxStats(doc)
    assert not stats.is_subordinate_clause_head(tree(doc)[8]) and stats.n_t_units == 2
    # I know that he came to try to leave and she left: under a subordinate clause
    doc = parse(
        ["I", "know", "that", "he", "came", "to", "try", "to", "leave", "and", "she", "left"],
        [1, 1, 4, 4, 1, 6, 4, 8, 6, 11, 11, 8],
        [
            "nsubj",
            "ROOT",
            "mark",
            "nsubj",
            "ccomp",
            "mark",
            "advcl",
            "mark",
            "xcomp",
            "cc",
            "nsubj",
            "conj",
        ],
        ["", fin, "", "", fin, "", inf, "", inf, "", "", fin],
        pos=[
            "PRON",
            "VERB",
            "SCONJ",
            "PRON",
            "VERB",
            "PART",
            "VERB",
            "PART",
            "VERB",
            "CCONJ",
            "PRON",
            "VERB",
        ],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses) == (1, 2)
    # A loop of infinitives above the conjunct leaves it without a kind
    cycle = tree(
        parse(
            ["go", "leave", "and", "she", "leaves"],
            [1, 0, 4, 4, 1],
            ["xcomp", "xcomp", "cc", "nsubj", "conj"],
            [inf, inf, "", "", fin],
            pos=["VERB", "VERB", "CCONJ", "PRON", "VERB"],
        )
    )
    assert not is_subordinate_clause_head(cycle[4], is_clause_head=lambda word: True)
    # An infinitive at the head of the sentence leaves the conjunct without a kind
    root = tree(
        parse(
            ["leave", "and", "she", "leaves"],
            [0, 3, 3, 0],
            ["ROOT", "cc", "nsubj", "conj"],
            [inf, "", "", fin],
            pos=["VERB", "CCONJ", "PRON", "VERB"],
        )
    )
    assert not is_subordinate_clause_head(root[3], is_clause_head=lambda word: True)


def test_infinitive_clauses_of_the_subordinate_relations():
    fin, inf = "VerbForm=Fin", "VerbForm=Inf"
    # he came to help, to read is to live: infinitive clauses, not subordinate ones
    for words, heads, deps, morphs, pos in (
        (
            ["he", "came", "to", "help"],
            [1, 1, 3, 1],
            ["nsubj", "ROOT", "mark", "advcl"],
            ["", fin, "", inf],
            ["PRON", "VERB", "PART", "VERB"],
        ),
        (
            ["to", "read", "is", "to", "live"],
            [1, 4, 4, 4, 4],
            ["mark", "csubj", "cop", "mark", "ROOT"],
            ["", inf, fin, "", inf],
            ["PART", "VERB", "AUX", "PART", "VERB"],
        ),
    ):
        stats = SyntaxStats(parse(words, heads, deps, morphs, pos=pos))
        assert (stats.n_clauses, stats.n_subordinate_clauses, stats.n_infinitive_clauses) == (
            2,
            0,
            1,
        )
        assert stats.p_complex_sents == 0.0 and stats.p_complex_t_units == 0.0


def test_t_units_without_a_word_at_the_root():
    stats = SyntaxStats(parse(["Well", "!"], [1, 1], ["discourse", "ROOT"], pos=["INTJ", "PUNCT"]))
    assert stats.n_t_units == 0 and stats.n_clauses == 0
    for name in ("mean_t_unit_len", "clauses_per_t_unit", "coordinate_phrases_per_clause"):
        assert isnan(getattr(stats, name))
    assert stats.t_units_per_sent == 0.0


def test_t_units_through_broken_links():
    # A conjunct whose head is a mark, and conjuncts linked in a loop, head no T-unit
    doc = parse(
        ["came", ";", "went", "ran", "saw"],
        [0, 0, 1, 4, 3],
        ["ROOT", "punct", "conj", "conj", "conj"],
        pos=["VERB", "PUNCT", "VERB", "VERB", "VERB"],
    )
    stats = SyntaxStats(doc)
    assert stats.n_t_units == 1
    # A subordinate clause under a loop belongs to no T-unit
    loop = parse(
        ["came", "said", "left", "that", "won"],
        [0, 2, 1, 4, 2],
        ["ROOT", "conj", "conj", "mark", "advcl"],
        pos=["VERB", "VERB", "VERB", "SCONJ", "VERB"],
    )
    assert SyntaxStats(loop).n_complex_t_units == 0


def test_coordinated_predicates_share_a_t_unit():
    # I came and left: one T-unit with a coordinate verb phrase, as in L2SCA
    stats = SyntaxStats(
        parse(
            ["I", "came", "and", "left", "because", "it", "rained"],
            [1, 1, 3, 1, 6, 6, 3],
            ["nsubj", "ROOT", "cc", "conj", "mark", "nsubj", "advcl"],
            pos=["PRON", "VERB", "CCONJ", "VERB", "SCONJ", "PRON", "VERB"],
        )
    )
    assert (stats.n_clauses, stats.n_t_units, stats.n_coordinate_phrases) == (3, 1, 1)
    # The subordinate clause of left belongs to the T-unit of came
    assert stats.n_complex_t_units == 1
    # I came and he left: two T-units; a passive subject of ClearNLP is a subject too
    for words, deps in (
        (["I", "came", "and", "he", "left"], ["nsubj", "ROOT", "cc", "nsubj", "conj"]),
        (["I", "came", "and", "he", "left"], ["nsubj", "ROOT", "cc", "nsubjpass", "conj"]),
    ):
        stats = SyntaxStats(
            parse(words, [1, 1, 4, 4, 1], deps, pos=["PRON", "VERB", "CCONJ", "PRON", "VERB"])
        )
        assert (stats.n_t_units, stats.n_coordinate_phrases) == (2, 0)


def test_coordinated_predicates_agree():
    # llegamos y nos esperabas: another person in the ending is another subject
    pos = ["VERB", "CCONJ", "PRON", "VERB"]
    for morphs, t_units in (
        (["Person=1|Number=Plur", "", "", "Person=2|Number=Sing"], 2),
        (["Person=3|Number=Sing", "", "", "Person=3|Number=Sing"], 1),
        # A participle takes the person of its auxiliary: hemos llegado y nos esperabas
        (["VerbForm=Part", "", "", "Person=2|Number=Sing"], 1),
        # The past of Russian: пришёл и ушла
        (["Gender=Masc|Number=Sing", "", "", "Gender=Fem|Number=Sing"], 2),
    ):
        doc = parse(
            ["llegamos", "y", "nos", "esperabas"],
            [0, 3, 3, 0],
            ["ROOT", "cc", "obj", "conj"],
            morphs,
            pos=pos,
        )
        assert SyntaxStats(doc).n_t_units == t_units
    # The auxiliary or copula agrees with the subject, not the participle or the noun of
    # the predicate with their own number and gender: hemos llegado y comemos
    for second, t_units in (("Person=1|Number=Plur", 1), ("Person=2|Number=Sing", 2)):
        auxiliary = parse(
            ["hemos", "llegado", "y", "comemos"],
            [1, 1, 3, 1],
            ["aux", "ROOT", "cc", "conj"],
            ["Person=1|Number=Plur", "Gender=Masc|Number=Sing|VerbForm=Part", "", second],
            pos=["AUX", "VERB", "CCONJ", "VERB"],
        )
        assert SyntaxStats(auxiliary).n_t_units == t_units


def test_existential_there_is_a_subject():
    # It was late and there was no bus: ClearNLP labels there expl and bus attr
    doc = parse(
        ["It", "was", "late", "and", "there", "was", "no", "bus"],
        [1, 1, 1, 1, 5, 1, 7, 5],
        ["nsubj", "ROOT", "acomp", "cc", "expl", "conj", "det", "attr"],
        pos=["PRON", "AUX", "ADJ", "CCONJ", "PRON", "VERB", "DET", "NOUN"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_coordinate_phrases) == (2, 0)


def test_long_chains_of_clauses():
    # Every clause the complement of the one before: one T-unit, in linear time
    n = 3000
    doc = parse(
        ["said"] * n,
        [0, *range(n - 1)],
        ["ROOT"] + ["ccomp"] * (n - 1),
        pos=["VERB"] * n,
    )
    stats = SyntaxStats(doc)
    assert (stats.n_t_units, stats.n_complex_t_units) == (1, 1)


def test_deep_prepositional_chain():
    # use of water of water ...: a chain deeper than the limit of recursion
    n = 5000
    words, heads, deps, pos = ["use"], [0], ["ROOT"], ["NOUN"]
    for _ in range(n):
        noun = len(words) - 1
        words += ["of", "water"]
        heads += [len(words) - 1, noun]
        deps += ["case", "nmod"]
        pos += ["ADP", "NOUN"]
    stats = SyntaxStats(parse(words, heads, deps, pos=pos))
    assert (stats.n_prep_chains, stats.max_prep_chain_len) == (1, n)


def test_new_statistics_on_first_use():
    class Earlier(SyntaxStats):
        stats_desc: ClassVar = {
            key: SYNTAX_STATS_DESC[key] for key in ("tree_depth", "clauses_per_sent")
        }

    stats = Earlier(two_sents())
    stats.get_stats()
    lazy = {"_l2sca", "_prep_chains", "pos_edit_distance", "syntax_similarity"}
    # A class that does not name the statistics does not compute them
    assert not lazy & set(vars(stats))
    assert stats.t_units_per_sent == 1.0 and stats.max_prep_chain_len == 0
    assert {"_l2sca", "_prep_chains"} <= set(vars(stats))


def test_phrases_of_predicates_without_a_verb():
    # the house is big and nice: the nominal predicate heads a clause, its conjunct does not
    doc = parse(
        ["the", "house", "is", "big", "and", "nice"],
        [1, 3, 3, 3, 5, 3],
        ["det", "nsubj", "cop", "ROOT", "cc", "conj"],
        pos=["DET", "NOUN", "AUX", "ADJ", "CCONJ", "ADJ"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_clauses, stats.n_coordinate_phrases, stats.n_verb_phrases) == (1, 1, 1)
    # A predicate tagged AUX, a copula tagged VERB and a predicate without a copula
    for words, heads, deps, pos in (
        (
            ["there", "is", "trouble"],
            [1, 1, 1],
            ["expl", "ROOT", "nsubj"],
            ["PRON", "AUX", "NOUN"],
        ),
        (["he", "is", "present"], [2, 2, 2], ["nsubj", "cop", "ROOT"], ["PRON", "VERB", "ADJ"]),
        (["he", "doctor"], [1, 1], ["nsubj", "ROOT"], ["PRON", "NOUN"]),
    ):
        assert SyntaxStats(parse(words, heads, deps, pos=pos)).n_verb_phrases == 1


def test_verb_phrases_of_a_periphrasis():
    """An infinitive of one predicate with its head is no verb phrase of its own, nor its
    infinitive conjunct; a finite conjunct is"""

    class Modal(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return word.head is not None and word.head.form.lower() == "must"

    inf, fin = "VerbForm=Inf", "VerbForm=Fin"
    # he must leave and stay / he must leave and stays
    for last, morph, phrases in (("stay", inf, (3, 1)), ("stays", fin, (3, 2))):
        doc = parse(
            ["he", "must", "leave", "and", last],
            [1, 1, 1, 4, 2],
            ["nsubj", "ROOT", "xcomp", "cc", "conj"],
            morphs=["", fin, inf, "", morph],
            pos=["PRON", "VERB", "VERB", "CCONJ", "VERB"],
        )
        assert (SyntaxStats(doc).n_verb_phrases, Modal(doc).n_verb_phrases) == phrases
    # he must leave, with the infinitive attached to the modal as a conjunct
    doc = parse(
        ["he", "must", "leave"],
        [1, 1, 1],
        ["nsubj", "ROOT", "conj"],
        morphs=["", fin, inf],
        pos=["PRON", "VERB", "VERB"],
    )
    assert (SyntaxStats(doc).n_verb_phrases, Modal(doc).n_verb_phrases) == (2, 1)
    # The head of a sentence labelled conj in a Document ends the walk up the conjuncts
    source = document(["leave"], [0], ["conj"], upos=["VERB"], feats=[inf])
    assert Modal(source).n_verb_phrases == 1
    # Infinitive conjuncts linked in a loop end it too
    doc = parse(["go", "leave"], [1, 0], ["conj", "conj"], morphs=[inf, inf], pos=["VERB"] * 2)
    assert Modal(doc).n_verb_phrases == 2
    # to leave is a must: an infinitive subject of a modal word
    doc = parse(
        ["to", "leave", "must"],
        [1, 2, 2],
        ["mark", "csubj", "ROOT"],
        morphs=["", inf, ""],
        pos=["PART", "VERB", "NOUN"],
    )
    assert (SyntaxStats(doc).n_verb_phrases, Modal(doc).n_verb_phrases) == (2, 1)


def test_conjunction_of_a_conjunct_where_clearnlp_attaches_it():
    """ClearNLP attaches cc to the first conjunct: a conjunction between the marked clause and
    its conjunct is the conjunct's own"""
    fin = "VerbForm=Fin"
    # he left , for he was tired and she slept: was heads its clause, and hangs on it
    doc = parse(
        ["he", "left", ",", "for", "he", "was", "tired", "and", "she", "slept"],
        [1, 1, 1, 5, 5, 1, 5, 5, 9, 5],
        ["nsubj", "ROOT", "punct", "mark", "nsubj", "conj", "acomp", "cc", "nsubj", "conj"],
        ["", fin, "", "", "", fin, "", "", "", fin],
        pos=["PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ", "CCONJ", "PRON", "VERB"],
    )
    assert is_subordinate_clause_head(tree(doc)[9], subordinating_marks={"for"})
    stats = Marked(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses) == (1, 2)


def test_conjunct_of_a_marked_parataxis_under_a_subordinate_clause():
    """A conjunct that takes no mark of a marked parataxis takes the kind of the clause the
    parataxis hangs on"""
    fin = "VerbForm=Fin"
    # I said that he left , because he was tired , she slept
    doc = parse(
        [
            "I",
            "said",
            "that",
            "he",
            "left",
            ",",
            "because",
            "he",
            "was",
            "tired",
            ",",
            "she",
            "slept",
        ],
        [1, 1, 4, 4, 1, 9, 9, 9, 9, 4, 12, 12, 9],
        [
            *["nsubj", "ROOT", "mark", "nsubj", "ccomp", "punct", "mark", "nsubj", "cop"],
            *["parataxis", "punct", "nsubj", "conj"],
        ],
        ["", fin, "", "", fin, "", "", "", fin, "", "", "", fin],
        pos=[
            *["PRON", "VERB", "SCONJ", "PRON", "VERB", "PUNCT", "SCONJ", "PRON", "AUX", "ADJ"],
            *["PUNCT", "PRON", "VERB"],
        ],
    )
    assert is_subordinate_clause_head(tree(doc)[12], subordinating_marks={"because"})

    class Because(SyntaxStats):
        subordinating_marks: ClassVar[frozenset[str]] = frozenset({"because"})

    stats = Because(doc)
    assert (stats.n_t_units, stats.n_subordinate_clauses) == (1, 3)
    # I said , because he slept , because she ate , they left: the parataxis of ate, or its
    # conjunct, hangs on another marked clause, so left is subordinate as that clause is
    for dep in ("parataxis", "conj"):
        doc = parse(
            [
                *["I", "said", ",", "because", "he", "slept", ","],
                *["because", "she", "ate", ",", "they", "left"],
            ],
            [1, 1, 5, 5, 5, 1, 9, 9, 9, 5, 12, 12, 9],
            [
                *["nsubj", "ROOT", "punct", "mark", "nsubj", dep, "punct"],
                *["mark", "nsubj", dep, "punct", "nsubj", "conj"],
            ],
            ["", fin, "", "", "", fin, "", "", "", fin, "", "", fin],
            pos=[
                *["PRON", "VERB", "PUNCT", "SCONJ", "PRON", "VERB", "PUNCT"],
                *["SCONJ", "PRON", "VERB", "PUNCT", "PRON", "VERB"],
            ],
        )
        stats = Because(doc)
        assert (stats.n_t_units, stats.n_subordinate_clauses) == (1, 3)


def test_head_of_a_sentence_labelled_conj():
    """The head of a sentence heads a clause and a T-unit whatever its relation"""
    source = document(["Left", "early"], [0, 1], ["conj", "advmod"], upos=["VERB", "ADV"])
    stats = SyntaxStats(source)
    assert (stats.n_clauses, stats.n_t_units, stats.n_l2sca_clauses) == (1, 1, 1)


def test_finite_conjunct_with_a_subject_on_a_periphrasis():
    """A finite conjunct with a subject of its own that hangs on the infinitive of a periphrasis
    is a clause and a T-unit of its own, no coordinate phrase"""

    class Modal(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return word.head is not None and word.head.form.lower() == "must"

    inf, fin = "VerbForm=Inf", "VerbForm=Fin"
    # he must leave and she stayed, with leave attached to must as a conjunct
    doc = parse(
        ["he", "must", "leave", "and", "she", "stayed"],
        [1, 1, 1, 5, 5, 2],
        ["nsubj", "ROOT", "conj", "cc", "nsubj", "conj"],
        ["", fin, inf, "", "", fin],
        pos=["PRON", "VERB", "VERB", "CCONJ", "PRON", "VERB"],
    )
    stats = Modal(doc)
    assert stats.is_clause_head(tree(doc)[5])
    assert (stats.n_clauses, stats.n_t_units, stats.n_l2sca_clauses) == (2, 2, 2)
    assert stats.n_coordinate_phrases == 0
    # he must leave and she stayed and slept: slept shares the subject of stayed, a clause
    doc = parse(
        ["he", "must", "leave", "and", "she", "stayed", "and", "slept"],
        [1, 1, 1, 5, 5, 2, 7, 5],
        ["nsubj", "ROOT", "conj", "cc", "nsubj", "conj", "cc", "conj"],
        ["", fin, inf, "", "", fin, "", fin],
        pos=["PRON", "VERB", "VERB", "CCONJ", "PRON", "VERB", "CCONJ", "VERB"],
    )
    assert [Modal(doc).is_clause_head(word) for word in tree(doc)[1::2]] == [
        True,
        False,
        True,
        True,
    ]
    assert Modal(doc).n_clauses == 3

    class Had(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return word.head is not None and word.head.form == "Tuve"

    # Tuve que salirme y dejarle solo: an infinitive conjunct whose features differ from those
    # of its head, as with an enclitic, is no predicate of a subject of its own
    doc = parse(
        ["Tuve", "que", "salirme", "y", "dejarle", "solo"],
        [0, 2, 0, 4, 2, 4],
        ["ROOT", "mark", "conj", "cc", "conj", "obj"],
        ["Person=1|" + fin, "", "Person=1|" + inf, "", "Person=3|" + inf, ""],
        pos=["VERB", "SCONJ", "VERB", "CCONJ", "VERB", "ADJ"],
    )
    stats = Had(doc)
    assert not stats.is_clause_head(tree(doc)[4])
    assert (stats.n_clauses, stats.n_t_units) == (1, 1)


def test_finite_conjunct_of_a_periphrasis_under_xcomp():
    """A finite conjunct that hangs on the infinitive of a periphrasis under xcomp is a clause
    coordinated to the verb of the periphrasis; an infinitive conjunct belongs to the predicate"""

    class Modal(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return word.head is not None and word.head.form.lower() == "must"

    inf, fin = "VerbForm=Inf", "VerbForm=Fin"
    # he must leave and stays / he must leave and she stayed / he must leave and stay
    for words, heads, deps, morphs, units in (
        (
            ["he", "must", "leave", "and", "stays"],
            [1, 1, 1, 4, 2],
            ["nsubj", "ROOT", "xcomp", "cc", "conj"],
            ["", fin, inf, "", fin],
            (2, 1),
        ),
        (
            ["he", "must", "leave", "and", "she", "stayed"],
            [1, 1, 1, 5, 5, 2],
            ["nsubj", "ROOT", "xcomp", "cc", "nsubj", "conj"],
            ["", fin, inf, "", "", fin],
            (2, 2),
        ),
        (
            ["he", "must", "leave", "and", "stay"],
            [1, 1, 1, 4, 2],
            ["nsubj", "ROOT", "xcomp", "cc", "conj"],
            ["", fin, inf, "", inf],
            (1, 1),
        ),
    ):
        doc = parse(words, heads, deps, morphs, pos=["VERB"] * len(words))
        stats = Modal(doc)
        assert stats.is_clause_head(tree(doc)[-1]) is (units[0] == 2)
        assert not stats.is_clause_head(tree(doc)[2])
        assert (stats.n_clauses, stats.n_t_units) == units
        assert stats.n_subordinate_clauses == 0


def test_conjunct_sharing_the_copula_of_a_periphrasis():
    """A finite conjunct without a copula of its own, unless it is a finite verb, takes the
    infinitive copula of the periphrasis it hangs on and belongs to its predicate; one with its
    own copula and a finite verb are clauses"""

    class Modal(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return word.head is not None and word.head.form.lower() == "must"

    inf, fin, part = "VerbForm=Inf", "VerbForm=Fin", "VerbForm=Part"
    # he must be calm and content (может быть спокоен и доволен) / he must be calm and is
    # content / he must be chosen and resigned (acababa de ser elegido y renunció)
    for words, heads, deps, morphs, pos, clauses in (
        (
            ["he", "must", "be", "calm", "and", "content"],
            [1, 1, 3, 1, 5, 3],
            ["nsubj", "ROOT", "cop", "xcomp", "cc", "conj"],
            ["", fin, inf, "", "", fin],
            ["PRON", "VERB", "AUX", "ADJ", "CCONJ", "ADJ"],
            1,
        ),
        (
            ["he", "must", "be", "calm", "and", "is", "content"],
            [1, 1, 3, 1, 6, 6, 3],
            ["nsubj", "ROOT", "cop", "xcomp", "cc", "cop", "conj"],
            ["", fin, inf, "", "", fin, fin],
            ["PRON", "VERB", "AUX", "ADJ", "CCONJ", "AUX", "ADJ"],
            2,
        ),
        (
            ["he", "must", "be", "chosen", "and", "resigned"],
            [1, 1, 3, 1, 5, 3],
            ["nsubj", "ROOT", "aux:pass", "xcomp", "cc", "conj"],
            ["", fin, inf, part, "", fin],
            ["PRON", "VERB", "AUX", "VERB", "CCONJ", "VERB"],
            2,
        ),
    ):
        stats = Modal(parse(words, heads, deps, morphs, pos=pos))
        assert (stats.n_clauses, stats.n_t_units) == (clauses, 1)


def test_subtypes_of_the_relations_of_valency_and_chains():
    """A subtype counts as its base relation in the valency and in the coordination chains"""
    source = document(
        ["said", "well", "cats", "and", "dogs"],
        [0, 1, 1, 5, 3],
        ["root", "parataxis:discourse", "obj", "cc", "conj:and"],
        upos=["VERB", "INTJ", "NOUN", "CCONJ", "NOUN"],
    )
    said, _, cats, _, dogs = get_tree(source).words
    assert calc_valency(said) == 1
    assert calc_coordination_chains([said, cats, dogs]) == [2]


def test_coordinate_phrases_of_a_periphrasis():
    """An infinitive of one predicate with its head is no member of a coordination when a model
    attaches it as a conjunct; the infinitives of a periphrasis may be coordinated"""

    class Modal(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return word.head is not None and word.head.form.lower() == "must"

    inf, fin = "VerbForm=Inf", "VerbForm=Fin"
    # he must leave, with the infinitive attached to the modal as a conjunct
    doc = parse(
        ["he", "must", "leave"],
        [1, 1, 1],
        ["nsubj", "ROOT", "conj"],
        morphs=["", fin, inf],
        pos=["PRON", "VERB", "VERB"],
    )
    assert (SyntaxStats(doc).n_coordinate_phrases, Modal(doc).n_coordinate_phrases) == (1, 0)
    # he must leave and stay
    doc = parse(
        ["he", "must", "leave", "and", "stay"],
        [1, 1, 1, 4, 2],
        ["nsubj", "ROOT", "xcomp", "cc", "conj"],
        morphs=["", fin, inf, "", inf],
        pos=["PRON", "VERB", "VERB", "CCONJ", "VERB"],
    )
    assert Modal(doc).n_coordinate_phrases == 1


def test_coordinated_nominal_clauses():
    # he said that she came and that he left: both clauses are nominal ones
    doc = parse(
        ["he", "said", "that", "she", "came", "and", "that", "he", "left"],
        [1, 1, 4, 4, 1, 8, 8, 8, 4],
        ["nsubj", "ROOT", "mark", "nsubj", "ccomp", "cc", "mark", "nsubj", "conj"],
        pos=["PRON", "VERB", "SCONJ", "PRON", "VERB", "CCONJ", "SCONJ", "PRON", "VERB"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_complex_nominals, stats.n_coordinate_phrases) == (2, 0)


def test_complex_nominals_of_both_schemes():
    doc = parse(
        ["a", "house", "of", "stone", "the", "man", "'s", "dog", "slept"],
        [1, 8, 1, 2, 5, 7, 5, 8, 8],
        ["det", "nsubj", "prep", "pobj", "det", "poss", "case", "nsubj", "ROOT"],
        pos=["DET", "NOUN", "ADP", "NOUN", "DET", "NOUN", "PART", "NOUN", "VERB"],
    )
    # house with prep and dog with poss of ClearNLP are complex nominals; stone and man are not
    assert SyntaxStats(doc).n_complex_nominals == 2


def test_words_before_a_root_out_of_the_words():
    # The root of the sentence is a mark, so the sentence gives no position
    doc = parse(["Well", "!"], [1, 1], ["discourse", "ROOT"], pos=["INTJ", "PUNCT"])
    assert isnan(SyntaxStats(doc).words_before_root)


def test_word_without_a_relation():
    # Only a has a relation: a heads the sentence, b has no relation and no head
    doc = parse(["a", "b"], [0, 1], ["nsubj", ""], pos=["NOUN", "NOUN"])
    stats = SyntaxStats(doc)
    assert stats.c_deps == {"": 1, "root": 1}
    assert [word.head for word in stats.sents[0]] == [None, None]
    assert stats.n_clauses == 2 and stats.words_before_root == 0.0


def test_dependency_triples():
    first = get_tree(two_sents()).sentences[0]
    assert dependency_triples(first) == [
        ("NOUN", "det", "DET"),
        ("VERB", "nsubj", "NOUN"),
        ("NOUN", "acl", "VERB"),
        ("NOUN", "case", "ADP"),
        ("VERB", "obl", "NOUN"),
        ("VERB", "aux", "AUX"),
        ("", "root", "VERB"),
    ]
    # The head of a sentence is root whatever its label; punctuation gives no triple
    source = document(["Yes", "!"], [0, 1], ["discourse", "punct"], upos=["INTJ", "PUNCT"])
    assert dependency_triples(get_tree(source).words) == [("", "root", "INTJ")]


def test_edit_distance_against_the_full_table():
    import random

    rng = random.Random(0)
    for _ in range(3000):
        # Past 64 items the masks of the pattern need more than one machine word
        first = [rng.choice("ABCD") for _ in range(rng.randint(0, 80))]
        second = [rng.choice("ABCDE") for _ in range(rng.randint(0, 80))]
        expected = levenshtein(first, second) / max(len(first), len(second), 1)
        assert calc_edit_distance([first, second]) == expected


def test_edit_distance():
    assert calc_edit_distance([["a", "b"], ["a", "b"], ["b", "a"]]) == 0.5
    assert calc_edit_distance([[], []]) == 0.0 and calc_edit_distance([[], ["a"]]) == 1.0
    assert isnan(calc_edit_distance([["a"]])) and isnan(calc_edit_distance([]))
    # The order of the pair does not matter
    assert calc_edit_distance([["a", "b", "c"], ["c"]]) == calc_edit_distance(
        [["c"], ["a", "b", "c"]]
    )
    for sents in ("ab", ["ab"], iter([["a"]])):
        with pytest.raises(SourceTypeError):
            calc_edit_distance(sents)


def test_multiset_similarity():
    assert calc_multiset_similarity([["a", "a", "b"], ["a", "b", "b"]]) == 0.5
    assert calc_multiset_similarity([["a"], ["a"], ["b"]]) == 0.5
    assert (
        calc_multiset_similarity([[], []]) == 1.0
        and calc_multiset_similarity([{"a"}, set()]) == 0.0
    )
    assert isnan(calc_multiset_similarity([["a"]]))
    for sents in ("ab", ["ab"], [iter(["a"])]):
        with pytest.raises(SourceTypeError):
            calc_multiset_similarity(sents)


def test_similarity_of_arrays_and_mappings():
    import numpy as np
    import pandas as pd

    tags = [np.array(["DET", "NOUN"]), np.array(["DET", "ADJ", "NOUN"])]
    assert calc_edit_distance(tags) == calc_edit_distance([list(tag) for tag in tags]) == 1 / 3
    assert calc_edit_distance([pd.Series([0, 5]), pd.Series([0])]) == 0.5
    # A mapping is read by its keys, as calc_overlap reads it
    assert calc_multiset_similarity([{"a": 1, "b": 5}, ["a", "b"]]) == 1.0
    assert calc_multiset_similarity([{"a": "x"}, ["a"]]) == 1.0


def test_triples_through_punctuation():
    # use « water »: water hangs on the opening quote, the quote on use
    words = tree(
        parse(
            ["use", "«", "water", "»"],
            [0, 0, 1, 0],
            ["ROOT", "punct", "nmod", "punct"],
            pos=["NOUN", "PUNCT", "NOUN", "PUNCT"],
        )
    )
    assert words[2].head.index == 1
    assert dependency_triples(words) == [("", "root", "NOUN"), ("NOUN", "nmod", "NOUN")]
    # A word under a mark at the root has no word above it
    marked = tree(parse(["!", "Yes"], [0, 0], ["ROOT", "discourse"], pos=["PUNCT", "INTJ"]))
    assert dependency_triples(marked) == [("", "root", "INTJ")]
    # Marks above a word linked in a loop end the climb
    loop = tree(
        parse(
            ["Stop", "go", ",", ";"],
            [0, 2, 3, 2],
            ["ROOT", "dep", "punct", "punct"],
            pos=["VERB", "VERB", "PUNCT", "PUNCT"],
        )
    )
    assert dependency_triples(loop) == [("", "root", "VERB"), ("", "root", "VERB")]


def test_parts_of_speech_required():
    # The units of L2SCA, the chains and the similarity read the parts of speech
    words, heads, deps, _, _ = (list(column) for column in zip(*TWO_SENTS, strict=True))
    bare = parse(words, heads, deps)
    with pytest.raises(SourceError, match=f"^{re.escape(MESSAGES['no_pos'])}$"):
        SyntaxStats(bare)
    # A whitespace token is no token of the document, nor its SPACE a part of speech
    spaced = parsed(
        ["The", "house", "\n\n", "stands"],
        spaces=[True, False, False, False],
        heads=[1, 3, 3, 3],
        deps=["det", "nsubj", "dep", "ROOT"],
        pos=["", "", "SPACE", ""],
    )
    assert forms(tree(spaced)) == ["The", "house", "stands"]
    with pytest.raises(SourceError, match=f"^{re.escape(MESSAGES['no_pos'])}$"):
        SyntaxStats(spaced)


def test_similarity_of_one_sentence(house):
    stats = SyntaxStats(house)
    assert isnan(stats.pos_edit_distance) and isnan(stats.syntax_similarity)


def test_items_must_be_hashable():
    with pytest.raises(
        SourceTypeError, match=r"^The items of a sentence must be hashable, not list$"
    ):
        calc_edit_distance([[["a"]], [["b"]]])
    with pytest.raises(SourceTypeError, match=r"must be hashable, not set$"):
        calc_multiset_similarity([[{"a"}], [{"b"}]])


@pytest.mark.parametrize(
    "words", [None, "the cat", [1, 2], 5, parse(["Yes"], [0], ["ROOT"]).words]
)
def test_dependency_triples_need_tree_words(words):
    with pytest.raises(SourceTypeError):
        dependency_triples(words)


def test_dependency_triples_of_sequences():
    words = tree(two_sents())
    assert (
        dependency_triples(words[:8])
        == dependency_triples(list(words[:8]))
        == [dependency_triples(words)[i] for i in range(7)]
    )


def test_modifier_chains_skip_punctuation():
    words = tree(parse(["use", "«", "water"], [0, 0, 1], ["ROOT", "nmod", "nmod"]))
    assert calc_modifier_chains(words, nmod) == []


def test_modifier_check_must_be_callable():
    with pytest.raises(SourceTypeError, match=r"^The is_modifier must be callable, not str$"):
        calc_modifier_chains(tree(parse(["Yes"], [0], ["ROOT"])), "nmod")


def test_default_clause_heads_by_the_form_of_the_predicate():
    # He said that it has been built: a participle with a finite auxiliary is finite
    doc = parse(
        ["He", "said", "that", "it", "has", "been", "built", "."],
        [1, 1, 6, 6, 6, 6, 1, 1],
        ["nsubj", "ROOT", "mark", "nsubj:pass", "aux", "aux:pass", "ccomp", "punct"],
        ["", "VerbForm=Fin", "", "", "VerbForm=Fin", "VerbForm=Part", "VerbForm=Part", ""],
        pos=["PRON", "VERB", "SCONJ", "PRON", "AUX", "AUX", "VERB", "PUNCT"],
    )
    stats = SyntaxStats(doc)
    assert (stats.n_clauses, stats.n_subordinate_clauses, stats.n_complex_sents) == (2, 1, 1)
    assert stats.n_participle_clauses == 0
    # the fear to have been robbed: an infinitive auxiliary keeps the clause out
    words = tree(
        parse(
            ["fear", "to", "have", "been", "robbed"],
            [0, 4, 4, 4, 0],
            ["ROOT", "mark", "aux", "aux:pass", "acl"],
            ["", "", "VerbForm=Inf", "VerbForm=Part", "VerbForm=Part"],
            pos=["NOUN", "PART", "AUX", "AUX", "VERB"],
        )
    )
    assert not DEFAULT.is_clause_head(words[4])


def finite_by_ending(word):
    """Verb form of a word: VerbForm, and habéis, which the model leaves without one, finite"""
    return word.feats.get("VerbForm", "") or ("Fin" if word.form == "habéis" else "")


def short_is_finite(word):
    """Verb form of a word as Russian reads it: a short form is finite"""
    return "Fin" if word.feats.get("Variant") == "Short" else word.feats.get("VerbForm", "")


def test_clause_heads_by_the_form_of_an_auxiliary():
    # Sé que os habéis posado: the model leaves habéis without a form
    doc = parse(
        ["Sé", "que", "os", "habéis", "posado", "."],
        [0, 4, 4, 4, 0, 0],
        ["ROOT", "mark", "obj", "aux", "ccomp", "punct"],
        ["VerbForm=Fin", "", "", "", "VerbForm=Part", ""],
        pos=["VERB", "SCONJ", "PRON", "AUX", "VERB", "PUNCT"],
    )
    words = tree(doc)
    assert not is_clause_head(words[4]) and not is_subordinate_clause_head(words[4])
    assert is_clause_head(words[4], verb_form=finite_by_ending)
    assert is_subordinate_clause_head(words[4], verb_form=finite_by_ending)
    assert is_subordinate_clause_head(
        words[4], is_clause_head=lambda word: is_clause_head(word, verb_form=finite_by_ending)
    )

    class Spanish(SyntaxStats):
        def verb_form(self, word):
            return finite_by_ending(word)

    assert DEFAULT.verb_form(words[3]) == ""
    assert (SyntaxStats(doc).n_clauses, SyntaxStats(doc).n_subordinate_clauses) == (1, 0)
    assert (Spanish(doc).n_clauses, Spanish(doc).n_subordinate_clauses) == (2, 1)


def infinitive_by_form(word):
    """Verb form of a word: VerbForm, and haber, which the model leaves without one, an infinitive"""
    return word.feats.get("VerbForm", "") or ("Inf" if word.form == "haber" else "")


def test_infinitive_clauses_by_the_form_of_an_auxiliary():
    # Quiere haber llegado: the model leaves haber without a form
    words = tree(
        parse(
            ["Quiere", "haber", "llegado"],
            [0, 2, 0],
            ["ROOT", "aux", "xcomp"],
            ["VerbForm=Fin", "", "VerbForm=Part"],
            pos=["VERB", "AUX", "VERB"],
        )
    )
    assert not is_infinitive_clause(words[2]) and not is_infinitive_clause_head(words[2])
    assert is_infinitive_clause(words[2], verb_form=infinitive_by_form)
    assert is_infinitive_clause_head(words[2], verb_form=infinitive_by_form)
    assert is_clause_head(words[2], verb_form=infinitive_by_form)
    # a complement of a non-finite complement: llegado completes the word above it
    words = tree(
        parse(
            ["Dijo", "querer", "haber", "llegado"],
            [0, 0, 3, 1],
            ["ROOT", "xcomp", "aux", "xcomp"],
            ["VerbForm=Fin", "VerbForm=Inf", "", "VerbForm=Part"],
            pos=["VERB", "VERB", "AUX", "VERB"],
        )
    )
    assert is_infinitive_clause(words[3], verb_form=infinitive_by_form)
    # Sé que habéis querido ir: ir completes querido, finite by habéis without a form
    words = tree(
        parse(
            ["Sé", "que", "habéis", "querido", "ir"],
            [0, 3, 3, 0, 3],
            ["ROOT", "mark", "aux", "ccomp", "xcomp"],
            ["VerbForm=Fin", "", "", "VerbForm=Part", "VerbForm=Inf"],
            pos=["VERB", "SCONJ", "AUX", "VERB", "VERB"],
        )
    )
    assert not is_infinitive_clause(words[4]) and not is_infinitive_clause_head(words[4])
    assert is_infinitive_clause(words[4], verb_form=finite_by_ending)
    assert is_infinitive_clause_head(words[4], verb_form=finite_by_ending)
    # ir completes querido under xcomp of a participle, finite by habéis without a form
    words = tree(
        parse(
            ["Vio", "hombres", "dispuestos", "habéis", "querido", "ir"],
            [0, 0, 1, 4, 2, 4],
            ["ROOT", "obj", "acl", "aux", "xcomp", "xcomp"],
            ["VerbForm=Fin", "", "VerbForm=Part", "", "VerbForm=Part", "VerbForm=Inf"],
            pos=["VERB", "NOUN", "VERB", "AUX", "VERB", "VERB"],
        )
    )
    assert not is_infinitive_clause(words[5]) and not is_clause_head(words[5])
    assert is_infinitive_clause(words[5], verb_form=finite_by_ending)
    assert is_clause_head(words[5], verb_form=finite_by_ending)


def test_infinitive_clauses_by_the_hook_of_the_class():
    # Quiere haber llegado: an infinitive clause by the form of haber, not a subordinate one
    doc = parse(
        ["Quiere", "haber", "llegado"],
        [0, 2, 0],
        ["ROOT", "aux", "xcomp"],
        ["VerbForm=Fin", "", "VerbForm=Part"],
        pos=["VERB", "AUX", "VERB"],
    )
    assert not is_subordinate_clause_head(tree(doc)[2], verb_form=infinitive_by_form)

    class Hooked(SyntaxStats):
        def verb_form(self, word):
            return infinitive_by_form(word)

    stats = Hooked(doc)
    assert (stats.n_clauses, stats.n_subordinate_clauses, stats.n_infinitive_clauses) == (2, 0, 1)


@pytest.mark.parametrize(
    "check",
    [
        lambda word: is_clause_head(word, verb_form="Fin"),
        lambda word: is_infinitive_clause(word, verb_form="Fin"),
        lambda word: is_subordinate_clause_head(word, verb_form="Fin"),
        lambda word: is_infinitive_clause_head(word, verb_form="Fin"),
    ],
)
def test_form_of_an_auxiliary_must_be_callable(check):
    with pytest.raises(SourceTypeError, match=r"^The verb_form must be callable, not str$"):
        check(tree(parse(["Yes"], [0], ["ROOT"]))[0])


def listing(n, pos, dep):
    """He listed w0, w1, ...: every conjunct hangs on the previous one, as in ClearNLP"""
    return parse(
        ["He", "listed"] + [f"w{i}" for i in range(n)],
        [1, 1, 1] + [i + 2 for i in range(n - 1)],
        ["nsubj", "ROOT", dep] + ["conj"] * (n - 1),
        pos=["PRON", "VERB"] + [pos] * n,
    )


def test_long_chains_of_conjuncts():
    nouns = SyntaxStats(listing(2000, "NOUN", "obj"))
    assert (nouns.n_clauses, nouns.n_subordinate_clauses) == (1, 0)
    verbs = SyntaxStats(listing(50, "VERB", "ccomp"))
    assert (verbs.n_clauses, verbs.n_subordinate_clauses) == (51, 50)


def test_a_loop_of_conjuncts():
    words = tree(parse(["a", "b", "c"], [1, 0, 1], ["conj", "conj", "dep"], pos=["VERB"] * 3))
    assert not any(DEFAULT.is_clause_head(word) for word in words)
    assert not any(DEFAULT.is_subordinate_clause_head(word) for word in words)


@pytest.mark.parametrize("mark", ["punct", "nmod"])
def test_modifier_chains_under_punctuation(mark):
    # use << water river: the chain below the mark is the same whatever its label
    words = tree(
        parse(["use", "«", "water", "river"], [0, 0, 1, 2], ["ROOT", mark, "nmod", "nmod"])
    )
    assert calc_modifier_chains(words, nmod) == [2]


def test_negation_words_checked_at_class_definition():
    with pytest.raises(
        SourceTypeError, match=r"^A list of negation_words is expected, not a string$"
    ):
        type("Negated", (SyntaxStats,), {"negation_words": "not"})


def test_predicates_of_the_module_match_the_hooks():
    words = tree(
        parse(
            ["He", "said", "that", "it", "was", "built", "and", "left", "by", "them"],
            [1, 1, 5, 5, 5, 1, 7, 5, 9, 7],
            [
                "nsubj",
                "ROOT",
                "mark",
                "nsubj:pass",
                "aux:pass",
                "ccomp",
                "cc",
                "conj",
                "case",
                "obl:agent",
            ],
            pos=["PRON", "VERB", "SCONJ", "PRON", "AUX", "VERB", "CCONJ", "VERB", "ADP", "PRON"],
        )
    )
    for word in words:
        assert is_clause_head(word) is DEFAULT.is_clause_head(word)
        assert is_subordinate_clause_head(word) is DEFAULT.is_subordinate_clause_head(word)
        assert is_passive(word) is DEFAULT.is_passive(word)
        assert is_agentless(word) is DEFAULT.is_agentless(word)
    assert [word.form for word in words if is_subordinate_clause_head(word)] == ["built", "left"]
    assert has_agent(words[7]) and not has_agent(words[5])
    assert is_agentless(words[5]) and not is_agentless(words[7])


def test_subordinate_clause_head_by_a_hook():
    came = tree(
        parse(
            ["He", "said", "that", "she", "came"],
            [1, 1, 4, 4, 1],
            ["nsubj", "ROOT", "mark", "nsubj", "ccomp"],
            pos=["PRON", "VERB", "SCONJ", "PRON", "VERB"],
        )
    )[4]
    assert is_subordinate_clause_head(came)
    assert not is_subordinate_clause_head(came, is_clause_head=lambda word: False)
    with pytest.raises(SourceTypeError):
        is_subordinate_clause_head(came, is_clause_head="clause")


# He can come and go . She wants to leave and rest , seems happy and said he came
INFINITIVES = [
    ("He", 1, "nsubj", "", "PRON"),
    ("can", 1, "ROOT", "VerbForm=Fin", "VERB"),
    ("come", 1, "xcomp", "VerbForm=Inf", "VERB"),
    ("and", 4, "cc", "", "CCONJ"),
    ("go", 2, "conj", "VerbForm=Inf", "VERB"),
    ("She", 6, "nsubj", "", "PRON"),
    ("wants", 6, "ROOT", "VerbForm=Fin", "VERB"),
    ("to", 8, "mark", "", "PART"),
    ("leave", 6, "xcomp", "VerbForm=Inf", "VERB"),
    ("and", 10, "cc", "", "CCONJ"),
    ("rest", 8, "conj", "VerbForm=Inf", "VERB"),
    ("seems", 6, "conj", "VerbForm=Fin", "VERB"),
    ("happy", 11, "xcomp", "", "ADJ"),
    ("said", 6, "conj", "VerbForm=Fin", "VERB"),
    ("he", 15, "nsubj", "", "PRON"),
    ("came", 13, "xcomp", "VerbForm=Fin", "VERB"),
]


def infinitives():
    words, heads, deps, morphs, pos = (list(column) for column in zip(*INFINITIVES, strict=True))
    return parse(words, heads, deps, morphs, pos=pos)


def is_modal(word):
    return word.head.form == "can"


@pytest.mark.parametrize(
    ("periphrasis", "heads_of_clauses", "infinitive"),
    [
        # Without periphrases every infinitive complement is a clause
        (
            None,
            ["can", "come", "go", "wants", "leave", "rest", "seems", "said", "came"],
            ["come", "go", "leave", "rest"],
        ),
        # can come and go is one predicate, conjunct included
        (
            is_modal,
            ["can", "wants", "leave", "rest", "seems", "said", "came"],
            ["leave", "rest"],
        ),
    ],
)
def test_infinitive_clauses(periphrasis, heads_of_clauses, infinitive):
    words = tree(infinitives())

    def is_head(word):
        return is_clause_head(word, is_infinitive_periphrasis=periphrasis)

    assert [word.form for word in words if is_head(word)] == heads_of_clauses
    # came is finite under xcomp: a complement clause, subordinate
    assert [
        word.form for word in words if is_subordinate_clause_head(word, is_clause_head=is_head)
    ] == ["came"]
    assert [
        word.form for word in words if is_infinitive_clause_head(word, is_clause_head=is_head)
    ] == infinitive
    assert is_infinitive_clause(
        words[8], is_infinitive_periphrasis=periphrasis
    ) and not is_infinitive_clause(words[12])
    assert is_infinitive_clause(words[2], is_infinitive_periphrasis=periphrasis) is (
        periphrasis is None
    )
    assert not is_infinitive_clause(words[4]) and not is_infinitive_clause(words[15])


def test_infinitive_clause_by_the_hooks_of_its_clause_head():
    # Debe salir y querer, pide cantar: pide hangs on querer, a conjunct of the periphrasis,
    # so the clause of pide is the one of the periphrasis
    words = tree(
        parse(
            ["Debe", "salir", "y", "querer", "pide", "cantar"],
            [0, 0, 3, 0, 3, 4],
            ["ROOT", "xcomp", "cc", "conj", "conj", "xcomp"],
            ["VerbForm=Fin", "VerbForm=Inf", "", "VerbForm=Inf", "VerbForm=Fin", "VerbForm=Inf"],
            pos=["AUX", "VERB", "CCONJ", "VERB", "VERB", "VERB"],
        )
    )

    def periphrasis(word):
        return word.head.form == "Debe"

    assert not is_infinitive_clause(words[5], is_infinitive_periphrasis=periphrasis)
    assert is_infinitive_clause(
        words[5], is_infinitive_periphrasis=periphrasis, is_clause_head=is_clause_head
    )


@pytest.mark.parametrize(("verb", "dep"), [("Tiene", "conj"), ("Hay", "csubj")])
def test_infinitive_clause_under_a_periphrasis_attached_as_conj_or_csubj(verb, dep):
    # Tiene que intentar salir, Hay que intentar salir: the models attach intentar to the
    # verb of the periphrasis as conj or csubj
    words = tree(
        parse(
            [verb, "que", "intentar", "salir"],
            [0, 2, 0, 2],
            ["ROOT", "mark", dep, "xcomp"],
            ["VerbForm=Fin", "", "VerbForm=Inf", "VerbForm=Inf"],
            pos=["VERB", "SCONJ", "VERB", "VERB"],
        )
    )

    def periphrasis(word):
        return word.head.form == verb

    assert not is_clause_head(words[2], is_infinitive_periphrasis=periphrasis)
    assert is_infinitive_clause(words[3], is_infinitive_periphrasis=periphrasis)
    assert is_clause_head(words[3], is_infinitive_periphrasis=periphrasis)


def test_infinitive_under_a_conjunct_of_a_periphrasis():
    # we are ready to come and help you live: help shares the periphrasis of come, live is
    # an infinitive clause of its own
    fin, inf = "VerbForm=Fin", "VerbForm=Inf"
    words = tree(
        parse(
            ["we", "are", "ready", "to", "come", "and", "help", "you", "live"],
            [2, 2, 2, 4, 2, 6, 4, 6, 6],
            ["nsubj", "cop", "ROOT", "mark", "xcomp", "cc", "conj", "obj", "xcomp"],
            ["", fin, "", "", inf, "", inf, "", inf],
            pos=["PRON", "AUX", "ADJ", "PART", "VERB", "CCONJ", "VERB", "PRON", "VERB"],
        )
    )

    def periphrasis(word):
        return word.head.form == "ready"

    def is_head(word):
        return is_clause_head(word, is_infinitive_periphrasis=periphrasis)

    assert [word.form for word in words if is_head(word)] == ["ready", "live"]
    assert is_infinitive_clause(words[8], is_infinitive_periphrasis=periphrasis)
    assert [
        word.form for word in words if is_infinitive_clause_head(word, is_clause_head=is_head)
    ] == ["live"]


def is_has(word):
    return word.head.form == "has"


@pytest.mark.parametrize(
    ("words", "heads", "deps", "morphs", "periphrasis", "heads_of_clauses", "infinitive"),
    [
        # A participial phrase and an infinitive under acl hold their infinitives
        (
            ["Trying", "to", "leave", "he", "fell"],
            [4, 2, 0, 4, 4],
            ["advcl", "mark", "xcomp", "nsubj", "ROOT"],
            ["VerbForm=Ger", "", "VerbForm=Inf", "", "VerbForm=Fin"],
            None,
            ["fell"],
            [],
        ),
        (
            ["He", "had", "the", "wish", "to", "try", "to", "leave"],
            [1, 1, 3, 1, 5, 3, 7, 5],
            ["nsubj", "ROOT", "det", "obj", "mark", "acl", "mark", "xcomp"],
            ["", "VerbForm=Fin", "", "", "", "VerbForm=Inf", "", "VerbForm=Inf"],
            None,
            ["had"],
            [],
        ),
        # An infinitive under a periphrasis completes its verb
        (
            ["He", "can", "try", "to", "leave"],
            [1, 1, 1, 4, 2],
            ["nsubj", "ROOT", "xcomp", "mark", "xcomp"],
            ["", "VerbForm=Fin", "VerbForm=Inf", "", "VerbForm=Inf"],
            is_modal,
            ["can", "leave"],
            ["leave"],
        ),
        # An infinitive completes the word above its non-finite complements
        (
            ["He", "kept", "trying", "to", "leave"],
            [1, 1, 1, 4, 2],
            ["nsubj", "ROOT", "xcomp", "mark", "xcomp"],
            ["", "VerbForm=Fin", "VerbForm=Ger", "", "VerbForm=Inf"],
            None,
            ["kept", "leave"],
            ["leave"],
        ),
        (
            ["He", "seemed", "able", "to", "leave"],
            [1, 1, 1, 4, 2],
            ["nsubj", "ROOT", "xcomp", "mark", "xcomp"],
            ["", "VerbForm=Fin", "", "", "VerbForm=Inf"],
            None,
            ["seemed", "leave"],
            ["leave"],
        ),
        # The form comes from the auxiliaries: to be chosen is an infinitive
        (
            ["She", "wants", "to", "be", "chosen"],
            [1, 1, 4, 4, 1],
            ["nsubj", "ROOT", "mark", "aux:pass", "xcomp"],
            ["", "VerbForm=Fin", "", "VerbForm=Inf", "VerbForm=Part"],
            None,
            ["wants", "chosen"],
            ["chosen"],
        ),
        # A model may attach the infinitive of a periphrasis to its verb as conj
        (
            ["He", "has", "to", "leave"],
            [1, 1, 3, 1],
            ["nsubj", "ROOT", "cc", "conj"],
            ["", "VerbForm=Fin", "", "VerbForm=Inf"],
            is_has,
            ["has"],
            [],
        ),
        (
            ["He", "has", "to", "leave"],
            [1, 1, 3, 1],
            ["nsubj", "ROOT", "cc", "conj"],
            ["", "VerbForm=Fin", "", "VerbForm=Inf"],
            None,
            ["has", "leave"],
            [],
        ),
    ],
)
def test_infinitive_clause_cases(
    words, heads, deps, morphs, periphrasis, heads_of_clauses, infinitive
):
    found = tree(parse(words, heads, deps, morphs, pos=["VERB"] * len(words)))

    def is_head(word):
        return is_clause_head(word, is_infinitive_periphrasis=periphrasis)

    assert [word.form for word in found if is_head(word)] == heads_of_clauses
    assert not any(is_subordinate_clause_head(word, is_clause_head=is_head) for word in found)
    assert [
        word.form for word in found if is_infinitive_clause_head(word, is_clause_head=is_head)
    ] == infinitive


def is_need(word):
    return word.head.form == "Need"


@pytest.mark.parametrize(
    ("periphrasis", "heads_of_clauses"), [(None, ["Need", "leave"]), (is_need, ["Need"])]
)
def test_infinitive_subject_of_a_modal_word(periphrasis, heads_of_clauses):
    # Need to leave: a model may hang the infinitive on the modal word as csubj
    words = tree(
        parse(
            ["Need", "to", "leave"],
            [0, 2, 0],
            ["ROOT", "mark", "csubj"],
            ["", "", "VerbForm=Inf"],
            pos=["ADJ", "PART", "VERB"],
        )
    )

    def is_head(word):
        return is_clause_head(word, is_infinitive_periphrasis=periphrasis)

    assert [word.form for word in words if is_head(word)] == heads_of_clauses
    # An infinitive subject that is a clause is an infinitive clause, not a subordinate one
    assert not any(is_subordinate_clause_head(word, is_clause_head=is_head) for word in words)
    assert [
        word.form for word in words if is_infinitive_clause_head(word, is_clause_head=is_head)
    ] == (heads_of_clauses[1:])


def test_infinitive_clause_head_by_a_hook():
    words = tree(infinitives())
    assert is_infinitive_clause_head(words[8]) and not is_infinitive_clause_head(words[6])
    assert not is_infinitive_clause_head(words[8], is_clause_head=lambda word: False)
    with pytest.raises(SourceTypeError):
        is_infinitive_clause_head(words[8], is_clause_head="clause")


def test_infinitive_clause_by_a_check_of_a_clause_head():
    leave = tree(
        parse(
            ["She", "wants", "to", "leave"],
            [1, 1, 3, 1],
            ["nsubj", "ROOT", "mark", "xcomp"],
            ["", "VerbForm=Fin", "", "VerbForm=Inf"],
        )
    )[3]
    assert is_infinitive_clause(leave)
    assert not is_infinitive_clause(leave, is_clause_head=lambda word: False)
    with pytest.raises(SourceTypeError):
        is_infinitive_clause(leave, is_clause_head="clause")


def test_infinitive_clause_in_a_loop():
    # leave completes go, a conjunct of leave: the checks would go round
    words = tree(
        parse(
            ["She", "go", "leave"],
            [1, 2, 1],
            ["nsubj", "conj", "xcomp"],
            ["", "VerbForm=Fin", "VerbForm=Inf"],
            pos=["PRON", "VERB", "VERB"],
        )
    )
    assert not is_infinitive_clause(words[2]) and not is_clause_head(words[2])
    assert not is_clause_head(words[1])


def test_infinitive_complement_without_a_head():
    # The head of a sentence labelled xcomp in a Document completes no word
    source = document(["leave"], [0], ["xcomp"], upos=["VERB"], feats=["VerbForm=Inf"])
    leave = get_tree(source).words[0]
    assert is_clause_head(leave) and not is_infinitive_clause(leave)


def test_long_chain_of_infinitives_and_conjuncts():
    # Each infinitive completes a conjunct of the infinitive before it
    n = 1001
    words = tree(
        parse(
            ["go"] * n,
            [0, *range(n - 1)],
            ["ROOT", *("xcomp" if i % 2 else "conj" for i in range(1, n))],
            ["VerbForm=Fin", *["VerbForm=Inf"] * (n - 1)],
            pos=["VERB"] * n,
        )
    )
    assert is_clause_head(words[n - 1]) and is_clause_head(words[n - 2])


def test_infinitive_periphrasis_hook():
    class Modal(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return is_modal(word)

    doc = infinitives()
    words = tree(doc)
    assert not DEFAULT.is_infinitive_periphrasis(words[2])
    assert (SyntaxStats(doc).n_clauses, Modal(doc).n_clauses) == (9, 7)
    assert (Modal(doc).n_subordinate_clauses, Modal(doc).n_infinitive_clauses) == (1, 2)
    assert SyntaxStats(doc).n_infinitive_clauses == 4
    for check in (is_clause_head, is_infinitive_clause):
        with pytest.raises(SourceTypeError):
            check(words[2], is_infinitive_periphrasis="modal")


def test_clause_head_of_a_loop_of_conjuncts():
    words = tree(
        parse(
            ["He", "came", "left", "slept"],
            [1, 1, 3, 2],
            ["nsubj", "ROOT", "conj", "conj"],
            pos=["PRON", "VERB", "VERB", "VERB"],
        )
    )
    assert not is_clause_head(words[2]) and not is_subordinate_clause_head(words[2])


def test_pickle_and_copy():
    doc = parse(
        ["He", "came", "and", "left", ".", "She", "slept"],
        [1, 1, 3, 1, 1, 6, 6],
        ["nsubj", "ROOT", "cc", "conj", "punct", "nsubj", "ROOT"],
        pos=["PRON", "VERB", "CCONJ", "VERB", "PUNCT", "PRON", "VERB"],
    )
    stats = SyntaxStats(doc)
    data = pickle.dumps(stats)
    for clone in (pickle.loads(data), copy.deepcopy(stats), copy.copy(stats)):
        assert repr(clone.get_stats()) == repr(stats.get_stats())
        assert [forms(sent) for sent in clone.sents] == [
            ["He", "came", "and", "left"],
            ["She", "slept"],
        ]
        he, came = clone.sents[0][:2]
        assert came.deprel == "root" and came.head is None and he.head is came
    bare = copy.deepcopy(SyntaxStats.__new__(SyntaxStats))
    assert not hasattr(bare, "sents")


@pytest.mark.parametrize(("dep", "form"), [("conj", "Fin"), ("xcomp", "Inf")])
def test_clauses_of_a_long_chain(dep, form, monkeypatch):
    """Every word of a chain of conjuncts or of infinitive complements climbs it once for all the
    checks of a clause, so their work grows with the length of the chain and not its square"""
    n = 400
    doc = parse(
        ["left"] + ["go"] * (n - 1),
        [0, *range(n - 1)],
        ["ROOT"] + [dep] * (n - 1),
        morphs=["VerbForm=Fin"] + [f"VerbForm={form}"] * (n - 1),
        pos=["VERB"] * n,
    )
    calls = 0
    predicate_form = anyts.syntax_stats._predicate_form

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return predicate_form(*args, **kwargs)

    monkeypatch.setattr(anyts.syntax_stats, "_predicate_form", counted)
    stats = SyntaxStats(doc)
    assert stats.n_clauses == n
    assert stats.get_stats()["clauses_per_t_unit"] > 0
    assert calls < 20 * n
    # The memo of the climbs belongs to one count
    assert not hasattr(stats, "_climbs")


def test_clause_kind_through_a_loop():
    """A conjunct past a marked parataxis climbs into a loop of conjuncts and takes the relation of
    the word it stops at, the same within SyntaxStats, which keeps no climb into a loop, as alone"""
    source = document(
        ["came", "if", "rang", "went", "left"],
        [4, 3, 1, 1, 3],
        ["conj", "mark", "parataxis", "conj", "conj"],
        upos=["VERB", "SCONJ", "VERB", "VERB", "VERB"],
    )

    class Marks(SyntaxStats):
        subordinating_marks = ("if",)

    stats = Marks(source)
    heads = [word for word in get_tree(source).words if stats.is_clause_head(word)]
    assert [word.form for word in heads] == ["rang", "left"]
    assert stats.n_subordinate_clauses == sum(
        is_subordinate_clause_head(word, subordinating_marks=("if",)) for word in heads
    )


def test_pickle_of_a_long_text():
    """A tree goes as its columns, so pickle and copy follow no chain of the links of its words"""
    n = 5000
    doc = parse(
        ["w"] * n,
        [5 * (i // 5) + 1 for i in range(n)],
        ["ROOT" if i % 5 == 1 else "obj" for i in range(n)],
        pos=["VERB" if i % 5 == 1 else "NOUN" for i in range(n)],
    )
    stats = SyntaxStats(doc)
    for clone in (pickle.loads(pickle.dumps(stats)), copy.deepcopy(stats)):
        assert repr(clone.get_stats()) == repr(stats.get_stats())
        first, last = clone.sents[0][0], clone.sents[-1][-1]
        assert first.tree is last.tree and len(first.tree.words) == n
        assert last.head is clone.sents[-1][1] and last.head.children[-1] is last


def test_copula_makes_a_predicate():
    # y estaba cansado: a nominal predicate without a subject of its own
    words = tree(
        parse(
            ["Lo", "pensó", "y", "estaba", "cansado"],
            [1, 1, 4, 4, 1],
            ["obj", "ROOT", "cc", "cop", "conj"],
            pos=["PRON", "VERB", "CCONJ", "AUX", "ADJ"],
        )
    )
    assert is_predicate(words[4]) and not is_predicate(words[0])
    assert is_clause_head(words[4])


@pytest.mark.parametrize(
    "check",
    [
        is_clause_head,
        is_infinitive_clause,
        is_subordinate_clause_head,
        is_infinitive_clause_head,
        predicate_form,
        is_predicate,
        is_passive,
        has_agent,
        is_agentless,
        is_prep_complement,
        is_root,
        base_dep,
        get_children,
        count_children,
        subtree_len,
        get_subtree,
        calc_valency,
        count_noun_modifiers,
        has_feature,
        is_finite_verb,
        is_infinitive,
    ],
)
def test_checks_of_a_word(check):
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not NoneType$"):
        check(None)
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not str$"):
        check("came")
    # A word of the document is none, a leaf without dependents too
    leaf = parse(["came"], [0], ["ROOT"]).words[0]
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not Word$"):
        check(leaf)


@pytest.mark.parametrize(
    "check",
    [get_words, calc_dependency_distances, calc_tree_depth, calc_coordination_chains, tokens_span],
)
def test_checks_of_words(check):
    """A sequence with an item that is no word of the tree, such as a word of anySeg, is refused"""
    doc = parse(["He", "came"], [1, 1], ["nsubj", "ROOT"])
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not Word$"):
        check(doc.words)
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not str$"):
        check("he came")
    # An iterator of words is read once
    words = tree(doc)
    assert check(iter(words)) == check(words)


def test_checks_of_modifier_chains():
    doc = parse(["He", "came"], [1, 1], ["nsubj", "ROOT"])
    with pytest.raises(SourceTypeError, match=r"^A TreeWord is expected, not Word$"):
        calc_modifier_chains(doc.words, lambda word: False)


def test_error_of_a_hook_on_a_word():
    # An AttributeError of a hook on a word of the tree is no error of the argument
    leave = tree(
        parse(
            ["Wants", "to", "leave"],
            [0, 2, 0],
            ["ROOT", "mark", "xcomp"],
            ["", "", "VerbForm=Inf"],
        )
    )[2]
    with pytest.raises(AttributeError):
        is_clause_head(leave, is_infinitive_periphrasis=lambda word: word.missing)


def test_phrase_leaves_out_the_homogeneous_phrases():
    """Each of the homogeneous participial clauses counts alone, without the conjunct and its cc"""
    doc = document(
        ["Letters", "written", "at", "home", "and", "sent", "by", "mail", "arrived", "."],
        [9, 1, 4, 2, 6, 2, 8, 6, 0, 9],
        ["nsubj", "acl", "case", "obl", "cc", "conj", "case", "obl", "root", "punct"],
        ["NOUN", "VERB", "ADP", "NOUN", "CCONJ", "VERB", "ADP", "NOUN", "VERB", "PUNCT"],
        ["", "VerbForm=Part", "", "", "", "VerbForm=Part", "", "", "VerbForm=Fin", ""],
    )
    words = tree(doc)
    written, sent = words[1], words[5]
    assert (subtree_len(written), phrase_len(written), phrase_len(sent)) == (7, 3, 3)
    assert [word.form for word in get_phrase(written)] == ["written", "at", "home"]
    assert SyntaxStats(doc).mean_participle_clause_len == 3.0


def test_short_forms_by_the_hook():
    # Они бегают и упитаны, дом, построенный в лесу: a short form heads a clause of its own and no
    # participial clause, by the verb form the language reads
    words = tree(
        document(
            ["Они", "бегают", "и", "упитаны", "дом", "построенный", "в", "лесу"],
            [2, 0, 4, 2, 2, 5, 8, 6],
            ["nsubj", "root", "cc", "conj", "obj", "acl", "case", "obl"],
            upos=["PRON", "VERB", "CCONJ", "ADJ", "NOUN", "VERB", "ADP", "NOUN"],
            feats=[
                "Case=Nom",
                "VerbForm=Fin",
                "",
                "Variant=Short",
                "Case=Acc",
                "VerbForm=Part",
                "",
                "",
            ],
        )
    )
    assert not is_clause_head(words[3]) and is_clause_head(words[3], verb_form=short_is_finite)
    assert is_participle_clause(words[5]) and is_participle_clause(
        words[5], verb_form=short_is_finite
    )
    short = tree(
        document(
            ["дом", "построен", "в", "лесу"],
            [0, 1, 4, 2],
            ["root", "acl", "case", "obl"],
            upos=["NOUN", "VERB", "ADP", "NOUN"],
            feats=["Case=Nom", "Variant=Short|VerbForm=Part", "", ""],
        )
    )
    assert is_participle_clause(short[1]) and not is_participle_clause(
        short[1], verb_form=short_is_finite
    )
    assert not is_clause_head(short[1]) and is_clause_head(short[1], verb_form=short_is_finite)
    with pytest.raises(SourceTypeError, match=r"^The verb_form must be callable"):
        is_participle_clause(short[1], verb_form="Fin")


def test_finite_complement_of_a_periphrasis():
    # Давай пойдём: a finite form under xcomp heads a clause unless the hook of periphrases takes it
    doc = document(
        ["Давай", "пойдём"],
        [0, 1],
        ["root", "xcomp"],
        upos=["VERB", "VERB"],
        feats=["VerbForm=Fin", "VerbForm=Fin"],
    )
    words = tree(doc)
    assert is_clause_head(words[1])
    assert not is_clause_head(
        words[1], is_infinitive_periphrasis=lambda word: word.head.form == "Давай"
    )

    class Russian(SyntaxStats):
        def is_infinitive_periphrasis(self, word):
            return word.head.form == "Давай"

    stats = Russian(doc)
    assert (stats.n_clauses, stats.n_verb_phrases) == (1, 1)
    stats = SyntaxStats(doc)
    assert (stats.n_clauses, stats.n_verb_phrases) == (2, 2)


@pytest.mark.parametrize(("dep", "clauses"), [("acl:relcl", 2), ("acl", 1)])
def test_infinitive_relative_clause(dep, clauses):
    # Busca un sitio donde dormir: an infinitive relative clause is a clause, unlike an acl
    doc = document(
        ["Busca", "un", "sitio", "donde", "dormir", "."],
        [0, 3, 1, 5, 3, 1],
        ["root", "det", "obj", "advmod", dep, "punct"],
        upos=["VERB", "DET", "NOUN", "ADV", "VERB", "PUNCT"],
        feats=["VerbForm=Fin", "", "", "", "VerbForm=Inf", ""],
    )
    dormir = tree(doc)[4]
    assert is_clause_head(dormir) is is_infinitive_clause_head(dormir) is (clauses == 2)
    assert SyntaxStats(doc).n_clauses == clauses


def test_short_forms_of_a_parataxis_and_an_adverbial_clause():
    # Не могу: высок очень; пришёл, хоть и болен: a short form is a predicate by the hook
    words = tree(
        document(
            ["Не", "могу", "высок", "пришёл", "хоть", "болен"],
            [2, 0, 2, 2, 6, 4],
            ["advmod", "root", "parataxis", "conj", "mark", "advcl"],
            upos=["PART", "VERB", "ADJ", "VERB", "SCONJ", "ADJ"],
            feats=["", "VerbForm=Fin", "Variant=Short", "VerbForm=Fin", "", "Variant=Short"],
        )
    )
    assert not is_clause_head(words[2]) and is_clause_head(words[2], verb_form=short_is_finite)
    assert not is_clause_head(words[5]) and is_clause_head(words[5], verb_form=short_is_finite)


def test_participle_clauses_by_the_hook_of_the_class():
    class Russian(SyntaxStats):
        def verb_form(self, word):
            return short_is_finite(word)

    doc = document(
        ["дом", "построен", "в", "лесу"],
        [0, 1, 4, 2],
        ["root", "acl", "case", "obl"],
        upos=["NOUN", "VERB", "ADP", "NOUN"],
        feats=["Case=Nom", "Variant=Short|VerbForm=Part", "", ""],
    )
    assert (SyntaxStats(doc).n_participle_clauses, Russian(doc).n_participle_clauses) == (1, 0)


def test_participle_used_as_a_noun_is_no_clause():
    """A participle with only a preposition and a determiner is a noun, with an argument a clause"""
    words = tree(
        document(
            ["He", "chose", "between", "the", "dying", "of", "hunger", "."],
            [2, 0, 5, 5, 2, 7, 5, 2],
            ["nsubj", "root", "case", "det", "obl", "case", "obl", "punct"],
            ["PRON", "VERB", "ADP", "DET", "VERB", "ADP", "NOUN", "PUNCT"],
            ["", "VerbForm=Fin", "", "", "VerbForm=Part", "", "", ""],
        )
    )
    assert DEFAULT.is_participle_clause(words[4])
    noun = tree(
        document(
            ["He", "chose", "between", "the", "dying", "."],
            [2, 0, 5, 5, 2, 2],
            ["nsubj", "root", "case", "det", "obl", "punct"],
            ["PRON", "VERB", "ADP", "DET", "VERB", "PUNCT"],
            ["", "VerbForm=Fin", "", "", "VerbForm=Part", ""],
        )
    )
    assert not DEFAULT.is_participle_clause(noun[4])


def test_attribute_under_acl_is_no_clause():
    """An attribute or a comparison under acl or advcl without a subject or a copula is no clause,
    a relative clause is one"""
    worthy = tree(
        document(
            ["events", "worthy", "of", "the", "revolution", "happened"],
            [6, 1, 5, 5, 2, 0],
            ["nsubj", "acl", "case", "det", "obl", "root"],
            ["NOUN", "ADJ", "ADP", "DET", "NOUN", "VERB"],
        )
    )[1]
    peas = tree(
        document(
            ["they", "scattered", "like", "peas"],
            [2, 0, 4, 2],
            ["nsubj", "root", "mark", "advcl"],
            ["PRON", "VERB", "SCONJ", "NOUN"],
        )
    )[3]
    relative = tree(
        document(
            ["skiers", "whom", "cramped", "came"],
            [4, 3, 1, 0],
            ["nsubj", "obl", "acl:relcl", "root"],
            ["NOUN", "PRON", "ADJ", "VERB"],
        )
    )[2]
    assert (is_clause_head(worthy), is_clause_head(peas), is_clause_head(relative)) == (
        False,
        False,
        True,
    )
