from collections.abc import Mapping
from types import MappingProxyType

# Lexical diversity: the conventions of koRpus and lexical-diversity
MATTR_WINDOW_LEN = 50
MTLD_TTR_THRESHOLD = 0.72
MTLD_MIN_LEN = 10
HDD_SAMPLE_SIZE = 42
DIVERSITY_LOG_BASE = 10
BRUNET_W_EXPONENT = 0.172
# Smallest frequency of a lexeme whose burstiness is measured
BURSTINESS_MIN_FREQ = 5
DIVERSITY_STATS_DESC = {
    "ttr": "Type-Token Ratio (TTR)",
    "rttr": "Root Type-Token Ratio (RTTR)",
    "cttr": "Corrected Type-Token Ratio (CTTR)",
    "httr": "Herdan Type-Token Ratio (HTTR)",
    "sttr": "Summer Type-Token Ratio (STTR)",
    "mttr": "Maas Type-Token Ratio (MTTR)",
    "dttr": "Dugast Type-Token Ratio (DTTR)",
    "mattr": "Moving Average Type-Token Ratio (MATTR)",
    "msttr": "Mean Segmental Type-Token Ratio (MSTTR)",
    "mtld": "Measure of Textual Lexical Diversity (MTLD)",
    "mamtld": "Moving Average Measure of Textual Lexical Diversity (MA-MTLD)",
    "mtldw": "Moving Average Measure of Textual Lexical Diversity with Wrap (MTLD-W)",
    "hdd": "Hypergeometric Distribution D (HD-D)",
    "simpson_index": "Simpson's index (D)",
    "inverse_simpson_index": "Inverse Simpson's index (1/D)",
    "gini_simpson_index": "Gini-Simpson index (1-D)",
    "hapax_index": "Hapax index (Honoré's R)",
    "yule_k": "Yule's characteristic K",
    "yule_i": "Yule's inverse characteristic I",
    "herdan_vm": "Herdan's Vm",
    "sichel_s": "Sichel's S",
    "michea_m": "Michéa's M",
    "brunet_w": "Brunet's W",
    "dugast_k": "Dugast's k",
    "baayen_p": "Baayen's P",
    "orlov_z": "Orlov's Z (words)",
    "hapax_ratio": "Hapax ratio",
    "alpha2": "Exponent α₂",
    "entropy": "Shannon entropy (bits)",
    "evenness": "Evenness",
    "perplexity": "Perplexity",
    "zipf_alpha": "Zipf's law slope (α)",
    "heaps_beta": "Heaps' law exponent (β)",
    "burstiness": "Burstiness of the frequent lexemes",
}

# Relations that are not arguments of a word: coordination, parataxis, punctuation
VALENCY_IGNORED_DEPS = frozenset({"cc", "conj", "parataxis", "punct"})
# Relations of the homogeneous phrases of a word, which get_phrase leaves out
PHRASE_SKIPPED_DEPS = frozenset({"cc", "conj"})
# Relations of a preposition and a determiner of a word used as a noun
NOMINAL_FUNCTION_DEPS = frozenset({"case", "det"})
# Relations of an auxiliary and of a copula of Universal Dependencies; ClearNLP has no
# copula relation, its copula heads the clause
AUXILIARY_DEPS = frozenset({"aux", "cop"})
# Relations of the head of a clause and of a subordinate clause, of a subject and of a noun
# modifier, shared by Universal Dependencies and ClearNLP; a subtype counts as its base one
CLAUSE_DEPS = frozenset({"acl", "advcl", "ccomp", "csubj", "parataxis"})
SUBORDINATE_CLAUSE_DEPS = frozenset({"acl", "advcl", "ccomp", "csubj"})
SUBJECT_DEPS = frozenset({"csubj", "nsubj"})
NOUN_MODIFIER_DEPS = frozenset({"acl", "amod", "det", "nmod", "nummod"})
# Relations of the dependents that mark a passive and of its agent, by Universal
# Dependencies and by ClearNLP
PASSIVE_DEPS = frozenset(
    {"aux:pass", "auxpass", "csubj:pass", "csubjpass", "nsubj:pass", "nsubjpass"}
)
AGENT_DEPS = frozenset({"agent", "obl:agent"})
# Relations of a complement with a preposition of Universal Dependencies, the links of a
# prepositional chain, and of a direct object by Universal Dependencies and by ClearNLP
PREP_COMPLEMENT_DEPS = frozenset({"nmod", "obl"})
OBJECT_DEPS = frozenset({"dobj", "obj"})
# Relations of a nominal subject by Universal Dependencies (nsubj:pass is a subtype) and by
# ClearNLP
NOMINAL_SUBJECT_DEPS = frozenset({"nsubj", "nsubjpass"})
# Relations of the units of L2SCA: a main clause joined to another, a modifier that makes a
# noun a complex nominal and a nominal clause, by Universal Dependencies and by ClearNLP
MAIN_CLAUSE_DEPS = frozenset({"conj", "parataxis"})
COMPLEX_NOMINAL_DEPS = frozenset({"acl", "amod", "appos", "nmod", "poss", "prep", "relcl"})
NOMINAL_CLAUSE_DEPS = frozenset({"ccomp", "csubj", "csubjpass"})
# Verb forms whose clauses are counted apart from the clauses of a finite verb
NONFINITE_CLAUSE_FORMS = frozenset({"Conv", "Ger", "Part"})

# Syntactic statistics of a text by its dependency tree
SYNTAX_STATS_DESC = {
    "mean_dependency_distance": "Mean dependency distance",
    "std_dependency_distance": "Standard deviation of the dependency distance",
    "max_dependency_distance": "Mean of the longest dependencies of the sentences",
    "p_adjacent_dependencies": "Share of adjacent dependencies",
    "tree_depth": "Depth of the dependency tree",
    "leaves_per_sent": "Leaves per sentence",
    "subtrees_per_sent": "Subtrees per sentence",
    "nodes_per_leaf": "Mean of the nodes per leaf of the sentences",
    "words_before_root": "Mean number of words before the root of a sentence",
    "verb_valency": "Valency of the finite verbs",
    "coordination_chains_per_sent": "Coordination chains per sentence",
    "mean_coordination_chain_len": "Mean length of a coordination chain",
    "clauses_per_sent": "Clauses per sentence",
    "mean_clause_len": "Mean length of a clause (words)",
    "subordinate_clauses_per_sent": "Subordinate clauses per sentence",
    "p_complex_sents": "Share of sentences with a subordinate clause",
    "infinitive_clauses_per_sent": "Infinitive clauses per sentence",
    "t_units_per_sent": "T-units per sentence",
    "mean_t_unit_len": "Mean length of a T-unit (words)",
    "clauses_per_t_unit": "Clauses per T-unit",
    "p_complex_t_units": "Share of T-units with a subordinate clause",
    "verb_phrases_per_t_unit": "Verb phrases per T-unit",
    "coordinate_phrases_per_clause": "Coordinate phrases per clause",
    "complex_nominals_per_clause": "Complex nominals per clause",
    "modifiers_per_noun": "Modifiers per noun phrase",
    "prep_chains_per_sent": "Prepositional chains per sentence",
    "max_prep_chain_len": "Maximum length of a prepositional chain",
    "participle_clauses_per_sent": "Participial clauses per sentence",
    "mean_participle_clause_len": "Mean length of a participial clause (words)",
    "p_passive": "Share of passive forms among the verbs",
    "p_agentless_passive": "Share of agentless forms among the passive ones",
    "infinitives_per_sent": "Infinitives per sentence",
    "negations_per_sent": "Words of negation per sentence",
    "split_predicates_per_sent": "Split predicates per sentence",
    "p_preverbal_subjects": "Share of nominal subjects before their head",
    "p_preverbal_objects": "Share of nominal objects before their head",
    "pos_edit_distance": "Edit distance of the parts of speech of adjacent sentences",
    "syntax_similarity": "Syntactic similarity of adjacent sentences",
    "noun_verb_ratio": "Ratio of nouns to verbs",
}

# Classes and kinds of the connectors (discourse markers) and the parts of speech of
# Universal Dependencies of a one-word connector
CONNECTOR_CLASSES = (
    "causal",
    "adversative",
    "concessive",
    "temporal",
    "additive",
    "conditional",
    "reformulative",
)
CONNECTOR_KINDS = ("primary", "secondary")
# Densities of the connectors by place in CohesionStats, names no class or kind may take
CONNECTOR_PLACES = ("inter", "intra")
CONNECTOR_POS = frozenset({"ADP", "ADV", "CCONJ", "INTJ", "PART", "SCONJ", "X"})
# Parts of speech of Universal Dependencies of a content word, and the features of a verb
# whose repetition in adjacent sentences the temporal cohesion reads
CONTENT_UD_POS = frozenset({"ADJ", "ADV", "NOUN", "PROPN", "VERB"})
TEMPORAL_FEATURES = ("tense", "mood", "aspect")

# Cohesion statistics of a text in the manner of Coh-Metrix
COHESION_STATS_DESC = {
    "noun_overlap_adjacent": "Noun overlap in adjacent sentences",
    "noun_overlap_all": "Noun overlap in all pairs of sentences",
    "argument_overlap_adjacent": "Argument overlap in adjacent sentences",
    "argument_overlap_all": "Argument overlap in all pairs of sentences",
    "content_overlap_adjacent": "Content word overlap in adjacent sentences",
    "content_overlap_all": "Content word overlap in all pairs of sentences",
    "content_overlap_prop_adjacent": "Share of shared content words in adjacent sentences",
    "content_overlap_prop_all": "Share of shared content words in all pairs of sentences",
    "noun_overlap_2_sent": "Share of the nouns of a sentence repeated in the next two",
    "argument_overlap_2_sent": "Share of the arguments of a sentence repeated in the next two",
    "content_overlap_2_sent": "Share of the content words of a sentence repeated in the next two",
    "noun_overlap_para": "Share of the nouns of a paragraph repeated in the next one",
    "argument_overlap_para": "Share of the arguments of a paragraph repeated in the next one",
    "content_overlap_para": "Share of the content words of a paragraph repeated in the next one",
    "p_pronouns": "Share of pronouns",
    "pronoun_noun_ratio": "Ratio of pronouns to nouns",
    "p_demonstratives": "Share of demonstratives",
    "p_given": "Share of content words seen before",
    "tense_repetition": "Repetition of the tense in adjacent sentences",
    "aspect_repetition": "Repetition of the aspect in adjacent sentences",
    "temporal_cohesion": "Temporal cohesion",
    "connectors": "Connectors per 1000 words",
    "connectors_inter": "Connectors linking a sentence to the ones before per 1000 words",
    "connectors_intra": "Connectors linking the parts of a sentence per 1000 words",
    "connectors_causal": "Causal connectors per 1000 words",
    "connectors_adversative": "Adversative connectors per 1000 words",
    "connectors_concessive": "Concessive connectors per 1000 words",
    "connectors_temporal": "Temporal connectors per 1000 words",
    "connectors_additive": "Additive connectors per 1000 words",
    "connectors_conditional": "Conditional connectors per 1000 words",
    "connectors_reformulative": "Reformulative connectors per 1000 words",
    "connectors_primary": "Primary connectors per 1000 words",
    "connectors_secondary": "Secondary connectors per 1000 words",
}

# Marks at a window boundary of split_windows: an opening one goes with the next window;
# symmetric ones (a straight quote, the dash of an aside) close the previous window when
# glued to its last word, or after a closing mark when whitespace follows them
OPENING_MARKS = frozenset("«\"'„“‘([{—–―-")
SYMMETRIC_MARKS = frozenset("\"'—–―-")
CLOSING_MARKS = frozenset(".!?…,;)]}»”’")

# Measures of keyness, of association of collocations, of dispersion of words and of stylometry
KEYNESS_MEASURES = {
    "log_likelihood": "Log-likelihood G²",
    "chi2": "Chi-square with Yates's correction",
    "diff": "Difference of normalized frequencies %DIFF",
    "log_ratio": "Binary logarithm of the ratio of normalized frequencies",
    "bic": "Bayesian information criterion",
    "ell": "Effect size for the log-likelihood",
    "odds_ratio": "Odds ratio",
}
# Critical values of G² with one degree of freedom, by the level of significance
G2_CRITICAL_VALUES = {0.05: 3.84, 0.01: 6.63, 0.001: 10.83, 0.0001: 15.13}
COLLOCATION_MEASURES = {
    "mi": "Mutual information MI",
    "mi3": "Cubic mutual information MI³",
    "t_score": "t-score",
    "dice": "Dice coefficient",
    "logdice": "logDice",
    "log_likelihood": "Log-likelihood G²",
    "npmi": "Normalized pointwise mutual information",
    "min_sensitivity": "Minimum sensitivity",
}
DISPERSION_STATS_DESC = {
    "dp": "Deviation of proportions DP of Gries",
    "dp_norm": "Normalized DP",
    "juilland_d": "Juilland's D",
    "carroll_d2": "Carroll's D2",
    "rosengren_s": "Rosengren's S",
    "kl_divergence": "Kullback-Leibler divergence",
}
DELTA_VARIANTS = {
    "burrows": "Burrows's Delta - Manhattan distance of the z-scores divided by the number of units",
    "quadratic": "Argamon's quadratic Delta - Euclidean distance of the z-scores divided by the number of units",
    "eder": "Eder's Delta - Manhattan distance of the z-scores weighted by rank",
    "cosine": "Cosine Delta - cosine distance of the z-scores",
}

# Error messages of the classes of statistics by key; those with fields in braces are format
# strings, and a language library passes its own over these
MESSAGES: Mapping[str, str] = MappingProxyType(
    {
        "source_type": "The data source cannot be of type {type}",
        "bool_param": "The {param} must be a bool, not {type}",
        "integer_param": "The {param} must be an integer, not {type}",
        "number_param": "The {param} must be a finite number, not {type}",
        "words_param": "The {param} must be a list of strings, not {type}",
        "list_param": "The {param} must be a list, not {type}",
        "item_list": "An item of the {param} must be a list, not {type}",
        "item_words": "An item of the {param} must be a list of strings, not {type}",
        "hashable_items": "The items of a sentence must be hashable, not {type}",
        "no_words": "The data source has no words",
        "document_tokens": "The tokens of the data source cannot make a document: {error}",
        "hook_bounds": (
            "The {hook} must give triples of integer bounds inside the text and a string, "
            "ascending for tokenize, not {span}"
        ),
        "hook_spans": (
            "The {hook} must give ascending triples of integer bounds inside the text and a "
            "string, not {span}"
        ),
        "no_sentences": "The data source has no sentences",
        "sents_extractor_type": "The sentence extractor must be a SentsExtractor",
        "words_extractor_type": "The word extractor must be a WordsExtractor",
        "complex_syl_factor": "The minimum number of syllables in a complex word must be greater than 0",
        "long_word_letter_factor": "The minimum number of letters in a long word must be greater than 0",
        "empty_conjunction": "A conjunction must not be empty",
        "marks_type": "The marks must be a mapping, not {type}",
        "dash_pattern_type": "The dashes must be a compiled regular expression, not {type}",
        "punctuation_mark": "A punctuation mark must be a single character, not {mark}",
        "punctuation_type": "Unknown type of the mark {mark}: {kind}. Available types: {types}",
        "preset_type": "The preset must be a string, not {type}",
        "unknown_preset": "Unknown coefficient preset: {preset}. Available presets: {presets}",
        "basic_stats_type": "The basic statistics must be a {expected} object, not {type}",
        "basic_filter_nums": "filter_nums={filter_nums} does not match the basic statistics given, "
        "counted with filter_nums={basic}: count them with filter_nums={filter_nums} or leave "
        "the parameter out",
        "no_basic_stats_class": (
            "{cls} has no basic_stats_class, the data source must be a BasicStats object"
        ),
        "not_grade_formula": "The metric {stat} is not a grade formula. Grade formulas: {grade_stats}",
        "no_scale": "The metric {stat} has no scale of bands",
        "scale_type": "The {param} must be a list of pairs of a lower bound and a band",
        "empty_scale": "The {param} is empty",
        "scale_order": "The lower bounds of the {param} must descend, not {bounds}",
        "levels_type": (
            "The {param} must be a list of the first and the last year, the stage and the age"
        ),
        "levels_strings": "The stage and the age of the {param} must be strings",
        "levels_order": "The years of the {param} must ascend",
        "above_level": "The stage above the last one must be a pair of strings",
        "no_grades": "The list of grade formulas is empty",
        "document_type": "A Document of anySeg is expected, not {type}: make it with to_document",
        "tree_document_type": "A Document of anySeg is expected, not {type}",
        "tree_word_type": "A TreeWord is expected, not {type}",
        "part_bounds": (
            "The part must lie within the text of {size} characters, its start before its end, "
            "not {start} and {end}"
        ),
        "part_no_sentences": "The part from {start} to {end} overlaps no sentence",
        "parts_kind": "The parts must be one of {kinds}, not {parts}",
        "no_part_kinds": "{cls} counts a whole text, not its parts",
        "stats_objects": "A list of objects of statistics is expected, not {type}",
        "unknown_stat": "Unknown statistic: {stat}. Available statistics: {stats}",
        "unknown_norm": "Unknown reading speed norm: {norm}. Available norms: {norms}",
        "negative_words": "The number of words cannot be negative",
        "reading_speed": "The reading speed must be greater than 0",
        "window_len": "The window size must be greater than 0",
        "window_step": "The window step must be greater than 0",
        "window_metric": "The metric must be a function, not {type}",
        "confidence": "The confidence level must lie in the interval (0, 1)",
        "mtld_threshold": "The TTR threshold of MTLD must lie in the interval (0, 1)",
        "mtld_min_len": "The minimum factor length of MTLD cannot be negative",
        "hdd_sample_size": "The HD-D sample size must be greater than 0",
        "log_base": "The logarithm base must be greater than 1",
        "burstiness_min_freq": "The smallest number of occurrences must be at least 2, not {value}",
        "layers_type": "The layers must be a list of names or a string",
        "unknown_layer": "Unknown layer of the highlighting: {layer}. Available layers: {available}",
        "layer_unavailable": "The layer {layer} is not available",
        "layer_annotations": "The layer {layer} needs a document with the annotations: {annotations}",
        "annotations": "The annotations must be a list of columns of a document, not {columns}",
        "layer_columns": "The layer {layer} of {cls} needs columns a document has not: {columns}",
        "fragment_layer": "A fragment of the layer {found} is found for {layer}",
        "fragment_outside": (
            "A fragment of the layer {layer} is empty or lies outside the text: {start}-{end}"
        ),
        "long_sent_word_factor": "The number of words of a long sentence must be greater than 0",
        "alliteration_threshold": "The threshold of the alliteration must lie in the interval (0, 1]",
        "sent_len_bounds": "The sentence length bounds cannot be negative",
        "sent_len_order": "The minimum sentence length is greater than the maximum",
        "word_len_bounds": "The word length bounds cannot be negative",
        "word_len_order": "The minimum word length is greater than the maximum",
        "ngram_range": "The N-gram range must be a pair of integers",
        "ngram_lower": "The lower N-gram bound must be greater than 0",
        "ngram_order": "The lower N-gram bound is greater than the upper",
        "ngram_len": "The N-gram length must be greater than 0",
        "top_words": "The number of words must be greater than 0",
        "top_ngrams": "The number of N-grams must be greater than 0",
        "text_type": "A text string is expected, not {type}",
        "min_words": "The smallest number of words in a window must be greater than 0",
        "min_words_window": "The smallest number of words in a window cannot be greater than the window",
        "mark_length": "A mark of the {param} must be one character, not {mark}",
        "flags_size": "The flags must be one per word: {count} for {size} words",
        "flags_type": "The flags must be a list of booleans, not {type}",
        "sentence_lengths": "The sentence lengths must be integers",
        "negative_lengths": "The sentence lengths cannot be negative",
        "top_n": "The number of the most frequent words must be greater than 0",
        "freq_dict_type": "The frequency dictionary must be a {expected}",
        "no_freq_dict_class": "{cls} has no frequency dictionary of its own: pass freq_dict",
        "min_ipm": "The lowest frequency of the dictionary must be positive, not {value}",
        "bands_type": "The bounds of the bands must be a list, not {type}",
        "band_bound": "A bound of a band must be an integer from 1 to {size}, not {band}",
        "phon_window_len": "The size of a window must be at least 2",
        "phon_classes": "The sounds of {first} and {second} of {cls} overlap: {sounds}",
        "no_parse": (
            "The data source has no dependency parse: give a document with the columns head and "
            "deprel"
        ),
        "no_lemmas": "The data source has no lemmas: give a document with the column lemma",
        "no_pos": "The data source has no parts of speech: give a document with the column upos",
        "temporal_features": (
            "The temporal features of {cls} must be one or more distinct features of {features}, "
            "not {value}"
        ),
        "tokenizer": "The tokenizer is set incorrectly",
        "tokenizer_iterable": "The tokenizer must return an iterable object",
        "tokenizer_strings": "The tokenizer must return strings, not {type}",
        "hook_document": "The {hook} of {cls} must return a Document, not {type}",
        "hook_lexical_words": "The {hook} of {cls} must return LexicalWord objects, not {type}",
        "hook_cohesion_words": (
            "The {hook} of {cls} must return sentences of CohesionWord objects, not {type}"
        ),
        "hook_words": "The {hook} of {cls} must return a sequence of strings, not {type}",
        "hook_flags": (
            "The {hook} of {cls} must return WordFlags of {size} booleans in every check, "
            "not {value}"
        ),
        "hook_flags_check": (
            "The {hook} of {cls} must return WordFlags of {size} booleans in every check, "
            "not {value} in {check}"
        ),
        "hook_word_pairs": "The {hook} of {cls} must return pairs of TreeWord objects, not {type}",
        "hook_string": "The {hook} of {cls} must return a string, not {type}",
        "hook_sounds": "The {hook} of {cls} must return a string or strings, not {type}",
        "hook_highlights": "The {hook} of {cls} must return Highlight objects, not {type}",
        "hook_morph_words": "The {hook} of {cls} must return MorphWord objects, not {type}",
        "connector_dict": "The connectors must be a dictionary of a phrase and its class and kind",
        "connector_words": "The words must be a list of strings, not {type}",
        "connector_sent_index": "The number of the sentence must be an integer, not {type}",
        "connector_pos_list": "The parts of speech must be a list, not {type}",
        "connectors_line": "Line {line} of {path} must be a connector, its class and its kind separated by tabs",
        "connector_entry": "A connector must be a phrase with a pair of its class and kind: {connector}",
        "connector_class": "Unknown class or kind of a connector: {cls}, {kind}",
        "connector_pos_type": "A part of speech must be a string or None, not {type}",
        "connector_pos": "The parts of speech must be as many as the words",
        "connector_breaks_type": (
            "The positions of the marks must be a collection of integers, not {type}"
        ),
        "connector_breaks": (
            "A position of a mark must be between 1 and {last}, the positions of the words after "
            "the first, not {position}"
        ),
        "connector_breaks_short": (
            "A sentence of fewer than two words has no positions of the marks, not {position}"
        ),
        "connector_blocked_type": (
            "The positions of the words that start no connector must be a collection of "
            "integers, not {type}"
        ),
        "connector_blocked": (
            "A position of a word that starts no connector must be between 0 and {last}, "
            "not {position}"
        ),
        "connector_blocked_empty": (
            "A sentence without words has no positions of the words, not {position}"
        ),
        "connector_type": "A Connector is expected, not {type}",
        "matcher_class": (
            "The connector_matcher_class of {cls} must be a subclass of ConnectorMatcher, "
            "not {value}"
        ),
        "morph_features": (
            "The feature_names of {cls} must map the names of new statistics, identifiers "
            "other than pos, tags, words and the names of the class, to the names of their "
            "features, not {value}"
        ),
        "morph_markers": "The get_markers of {cls} gives no values of the markers {markers}",
        "morph_stats_desc": (
            "The stats_desc of {cls} must name pos and the statistics of feature_names, "
            "not {stats}"
        ),
        "morph_values_desc": (
            "The values_desc of {cls} must map statistics to the descriptions of their "
            "values, all of them strings, not {value}"
        ),
        "texts_type": "A list of texts is expected, not {type}",
        "text_words": "A text of the {param} must be a list of strings, not {type}",
        "words_texts": "Most words of the {param} hold a space: split its texts into words",
        "callable_param": "The {param} must be callable, not {type}",
        "negative_param": "The {param} cannot be negative",
        "positive_param": "The {param} must be greater than 0",
        "monosyllable_words": "The monosyllabic words cannot outnumber the words",
        "wiener_variant": "The variant of the Wiener Sachtextformel must be from 1 to 4, not {variant}",
        "counts_type": "A mapping of frequencies is expected, not {type}",
        "counts_words": "The words must be strings, not {type}",
        "frequency_type": "The frequencies must be numbers, not {type}",
        "frequency_value": "The frequencies must be finite and not negative, not {value}",
        "keyword_type": "The keyword must be a string, not {type}",
        "no_keyword": "The keyword has no words",
        "concordances_type": "An iterable of concordances is expected, not {type}",
        "association_measure": (
            "Unknown measure of association: {measure}. Available measures: {available}"
        ),
        "node_type": "The node must be a string, not {type}",
        "collocation_side": "The side must be left or right, not {side}",
        "side_node": "A side needs a node",
        "word_type": "The word must be a string, not {type}",
        "parts_number": "There must be at least two parts and no more parts than words",
        "parts_type": "The number of parts must be an integer and the sizes of the parts a list of integers",
        "parts_sizes": "The sizes of the parts must be positive and add up to the words",
        "keyness_measure": "Unknown measure of keyness: {measure}. Available measures: {available}",
        "reference_ngrams": "A FrequencyReference holds words: the n-grams need lists of words, and frequencies of n-grams go with n=1",
        "ngram_frequencies": "The n-grams need the words of the corpora: frequencies of n-grams go with n=1, not n={n}",
        "no_kept_words": "The data source has no words the reference keeps",
        "short_texts": "The data source has no n-grams: its texts are shorter than {n} words",
        "reference_counts": "The frequencies of the reference must be a mapping, not {type}",
        "reference_keys": "The keys of the reference must be a string for each of the {size} words of a text, not {value}",
        "target_counts": "The frequencies of the target corpus must be whole numbers",
        "corpus_type": "The {param} must be a mapping of the names of the texts to their units, not {type}",
        "corpus_texts": "There are no {param} texts",
        "corpus_empty_text": "One of the {param} texts has no units",
        "corpus_short_text": "One of the {param} texts is shorter than a window",
        "culling_share": "The share of texts for culling must lie between 0 and 1",
        "culled_units": "No unit is left after culling",
        "delta_variant": "Unknown variant of Delta: {variant}. Available variants: {available}",
        "delta_texts": "The distances need at least three texts",
        "scaling_texts": "The statistics of the scaling need at least three texts",
        "scaling_windows": "The statistics of the scaling need at least three windows",
        "step_window": "The step must not exceed the size of a window",
        "rolling_texts": "The rolling Delta needs at least two reference texts",
        "short_text": "The text is shorter than a window",
        "corpora_type": "The corpora must be a mapping of their names to their words, not {type}",
        "no_corpora": "There are no corpora",
        "param_words": "There are no {param} words",
        "corpus_words": "The corpus {name} has no words",
        "features_type": "The features must be a DataFrame, not {type}",
        "frequency_table_type": "The table of frequencies must be a DataFrame, not {type}",
        "feature_names": "The names of the features must be distinct",
        "feature_numeric": "The feature {name} must be numeric",
        "feature_values": "The features must give a mapping of numbers by name, not {value}",
        "corpus_text": "An item of {param} must be a text, not {type}: give the texts as strings",
        "no_window": "The data source has no window of {min_words} words or more: decrease {param}",
        "corpus_error": "Corpus {name}: {error}",
        "corpus_labels": "The names of the corpora must be two strings that give distinct columns",
        "values_type": "The {param} must be a flat list of numbers",
        "texts_values": "The texts must match the values one to one: {texts} texts, {values} values",
        "texts_labels": "The texts must be labels of one type",
        "p_values": "The p-values must lie within [0, 1]",
        "archive_extension": "The name of the archive {name} has no extension",
        "checksum": (
            "The file {path} failed the checksum verification and was removed, download it again"
        ),
        "replace_directory": "Cannot replace the directory {path}: {error}",
        "filter_value": "The {field} must be a string, not {type}",
        "text_len_order": "The minimum length of the text is greater than the maximum one",
        "year_order": "The earliest year is greater than the latest one",
        "unknown_pos": "Unknown part of speech: {pos}. Available parts of speech: {available}",
        "unknown_genre": "Unknown genre: {genre}. Available genres: {available}",
        "no_dataset": "The dataset {name} is not found or is incomplete in {path}",
        "dataset_versions": "The directory has {found}, but this version of the library reads {expected}",
        "dataset_download": (
            "Download it in Python:\n>>> from {module} import {cls}\n>>> {cls}({arguments}).download()"
        ),
        "dataset_command": (
            "Download it with the command {command} or in Python:\n"
            ">>> from {module} import {cls}\n>>> {cls}().download()"
        ),
        "path_type": "The path must be a string or a Path, not {type}",
        "create_directory": "Cannot create the directory {path}: {error}",
        "no_file_name": "The address {url} names no file: give the name of the file",
        "file_name": "The name of the file {name} is not a plain name",
        "download_file": "Cannot download the file {url}: {error}",
        "download_length": "Cannot download the file {url}: received {received} of {length} bytes",
        "no_archive": "The archive {path} is not found",
        "not_archive": "The file {path} is not a ZIP or TAR archive",
        "extract_archive": "Cannot extract the archive {path}: {error}",
        "empty_archive": "The archive {path} has no files",
        "archive_paths": "The archive {path} has paths outside the directory or links",
        "archive_directory": "The archive {path} would put a directory in the place of {destination}",
        "archive_file": "The archive {path} would put a file in the place of {destination}",
        "archive_itself": (
            "The files of the archive {path} would replace it: give the archive an extension or "
            "extract it into another directory"
        ),
        "report_stats_classes": (
            "The classes of statistics must be a dictionary of classes of statistics by name, "
            "not {type}"
        ),
        "axes_type": "The axes must be a matplotlib Axes, not {type}",
        "viz_package": "Plots need {package}: install the extra viz",
        "labels_type": "The labels must be a mapping, not {type}",
        "unknown_labels": "Unknown labels: {labels}. Available labels: {available}",
        "labels_strings": "The labels must be strings",
        "label_format": "The label {key} is not a format string: {error}",
        "label_fields": "The label {key} has unknown fields {fields}; available fields: {available}",
        "label_values": "The label {key} does not format its fields: {error}",
        "keywords_type": "A list of keywords is expected, not {type}",
        "legend_labels": "The labels of the legend must be a pair of strings",
        "keyword_field": "Unknown field of a keyword: {field}. Available fields: {available}",
        "undefined_measure": "The measure is undefined",
        "collocations_type": "A list of collocations is expected, not {type}",
        "no_collocations": "The data source has no collocations",
        "drawing_area": (
            "The half width of the drawing area must be greater than {margin} and the half "
            "height greater than 0"
        ),
        "unknown_cmap": "Unknown colour map: {cmap}",
        "no_lines": "The rhythm needs at least one line",
        "stressed_syllable": "The stressed syllable must be one character, not {stressed}",
        "context_size": "The size of the context must be at least 2",
        "keyword_context": "The keyword is not found or has no word next to it",
        "heaps_words": "The growth of the vocabulary needs at least two words",
        "linkage_method": "Unknown method of linkage: {method}. Available methods: {available}",
        "distances_type": "The distances must be a DataFrame, not {type}",
        "distances_square": "The distances need a square matrix of at least two texts",
        "distances_names": "The distances need the same texts in the rows and the columns",
        "distances_numbers": "The distances must be numbers",
        "distances_finite": "The distances must be finite",
        "distances_symmetric": "The distances need a symmetric matrix",
        "distances_diagonal": "The distances need zeros on the diagonal",
        "pca_texts": "The principal components need at least three texts",
        "max_bins": "The number of bins must be at most {limit}, not {bins}",
        "authors_type": (
            "The authors must be a mapping of the names of the texts to their authors, not {type}"
        ),
        "no_authors": "The texts have no authors: {texts}",
        "same_author": "The histogram of the distances needs two texts by one author",
        "different_authors": "The histogram of the distances needs texts by different authors",
        "rolling_empty": "The rolling Delta needs a window and a reference text",
        "rolling_numbers": "The positions of the windows and the distances must be numbers",
        "window_positions": "The positions of the windows must be finite",
        "segments_type": "The segments must be a DataFrame of zeta_segments, not {type}",
        "segments_columns": "The segments have no columns {columns}",
        "segments_repeated": "The segments have repeated columns {columns}",
        "no_segments": "The plot needs at least one segment",
        "shares_type": "The shares of the markers must be numbers",
        "shares_finite": "The plot needs every share to be finite",
        "counter_type": (
            "The counter of the frequencies of words must be a Counter object, not {type}"
        ),
        "consonant_type": "The consonant must be a string, not {type}",
        "consonant_frequency": (
            "The frequency of a consonant must lie in the interval [0, 1], not {frequency}"
        ),
    }
)

# Keys of MESSAGES the core no longer reads: the messages of a library may still hold them
RETIRED_MESSAGES: frozenset[str] = frozenset()

# Plot labels by the name of the visualizer; those with fields in braces are format
# strings, and a language library passes its own over these
VISUALIZER_LABELS = {
    "zipf": {
        "title": "Zipf's law",
        "xlabel": "Rank of the word",
        "ylabel": "Frequency of the word",
        "experimental": "Experimental law",
        "theoretical": "Theoretical law",
        "fit": "Zipf-Mandelbrot: q={q:.2f}, s={s:.2f}",
    },
    "zipf_theory": {"theoretical": "Theoretical law"},
    "rhythm_plot": {
        "title": "Rhythm of the lines",
        "xlabel": "Syllable",
        "ylabel": "Line",
        "stressed": "Stressed syllable",
        "unstressed": "Unstressed syllable",
    },
    "heaps_plot": {
        "title": "Heaps' law",
        "xlabel": "Length of the text, words",
        "ylabel": "Size of the vocabulary",
        "growth": "Vocabulary growth",
        "fit": "K·N^β: K={k:.2f}, β={beta:.2f}",
    },
    "frequency_spectrum_plot": {
        "title": "Frequency spectrum",
        "xlabel": "Frequency of a word type m",
        "ylabel": "Number of word types V(m)",
    },
    "sentence_lengths_plot": {
        "title": "Sentence lengths",
        "xlabel": "Number of the sentence",
        "ylabel": "Words in the sentence",
        "length": "Sentence length",
        "average": "Moving average ({window})",
        "distribution": "Distribution",
    },
    "fingerprinting": {"title": "Literature fingerprinting"},
    "dispersion_plot": {
        "title": "Lexical dispersion",
        "xlabel": "Position of the word in the text",
    },
    "keyness_plot": {
        "title": "Keywords",
        "xlabel": "|{field}|",
        "xlabel_log": "|log2({field})|",
        "target": "target corpus",
        "reference": "reference corpus",
    },
    "dendrogram_plot": {"title": "Clustering of the texts", "xlabel": "Distance"},
    "pca_plot": {
        "title": "Principal components",
        "xlabel": "Component 1 ({share:.1%})",
        "ylabel": "Component 2 ({share:.1%})",
    },
    "mds_plot": {
        "title": "Multidimensional scaling",
        "xlabel": "Dimension 1",
        "ylabel": "Dimension 2",
    },
    "delta_histogram_plot": {
        "title": "Distances within and between authors",
        "xlabel": "Distance",
        "ylabel": "Density",
        "within": "Same author",
        "between": "Different authors",
    },
    "rolling_delta_plot": {
        "title": "Rolling Delta",
        "xlabel": "Middle of the window",
        "ylabel": "Distance",
    },
    "zeta_scatter_plot": {
        "title": "Zeta markers in the segments",
        "xlabel": "Share of the avoided words",
        "ylabel": "Share of the preferred words",
    },
    "mendenhall_plot": {
        "title": "Mendenhall curves",
        "xlabel": "Length of the word, characters",
        "ylabel": "Share of the words",
    },
}

# Texts of the command line of a library by key: the help of the command and its options, its
# headings and usage, and the messages of its errors; a language library passes its own over
# these
CLI_TEXTS: Mapping[str, str] = MappingProxyType(
    {
        "description": "Statistics of texts",
        "usage": "usage: ",
        "commands": "commands",
        "positionals": "positional arguments",
        "options": "options",
        "help_option": "show this help message and exit",
        "version_option": "show the versions of the library, of the core and of its suppliers and exit",
        "stats_command": "Print the statistics of texts",
        "files": "Text files; the standard input without them or for -",
        "files_metavar": "files",
        "stats_option": (
            "Classes of statistics, by name and separated by commas: {names}; all by default, "
            "those that count the parts with --parts"
        ),
        "stats_option_default": (
            "Classes of statistics, by name and separated by commas: {names}; {defaults} by "
            "default, those of them that count the parts with --parts"
        ),
        "stats_metavar": "STATS",
        "parts_option": "Statistics of every sentence, line or paragraph",
        "format_option": "Output: a table, JSON or CSV",
        "output_option": "File of the output; the standard output by default or for -",
        "output_metavar": "OUTPUT",
        "encoding_option": "Encoding of the files; the output is in UTF-8",
        "encoding_metavar": "ENCODING",
        "error": "{prog}: error: {message}",
        "unknown_stats": "unknown statistics {name}; available: {names}",
        "unknown_encoding": "unknown encoding {encoding}",
        "no_parts": "{name} counts no {parts}",
        "parts_classes": "no class counts {parts}",
        "file_error": "{source}: {error}",
        "decode_error": "{source}: {error}; give its encoding with -e",
        "no_file": "{source}: no such file or directory",
        "is_directory": "{source}: is a directory",
        "no_access": "{source}: permission denied",
        "stats_error": "{source}, {name}: {error}",
        "report_command": "Write the HTML report of a text",
        "file": "Text file; the standard input without it or for -",
        "file_metavar": "file",
        "title_option": "Title of the report",
        "title_metavar": "TITLE",
        "report_encoding_option": "Encoding of the file; the report is in UTF-8",
        "report_stats_option": (
            "Classes of statistics, by name and separated by commas: {names}; all by default"
        ),
        "report_stats_option_default": (
            "Classes of statistics, by name and separated by commas: {names}; {defaults} by default"
        ),
        "download_command": "Download the datasets the statistics need",
        "datasets_option": "Datasets: {names}; all by default",
        "datasets_metavar": "datasets",
        "force_option": "Download a dataset even if it is already there",
        "downloaded": "{name}: ready",
        "unknown_dataset": "unknown dataset {name}; available: {names}",
        "output_input": (
            "the output {output} is also the text {source}, which a table would replace before "
            "it is read: name another output"
        ),
    }
)
# Headings of the classes of statistics in the report by the name of the class
STATS_TITLES: Mapping[str, str] = MappingProxyType(
    {
        "basic": "Basic statistics",
        "readability": "Readability metrics",
        "unadapted_readability": "Formulas of other languages",
        "diversity": "Lexical diversity metrics",
        "morph": "Morphological statistics",
        "lexical": "Lexical sophistication statistics",
        "style": "Style metrics",
        "phon": "Phonostatistics",
        "cohesion": "Cohesion statistics",
        "syntax": "Syntactic statistics",
        "verse": "Verse statistics",
    }
)
# Headings and labels of the HTML report of a text by key; a language library passes its own
# over these
REPORT_TEXTS: Mapping[str, str] = MappingProxyType(
    {
        "lang": "en",
        "title": "Text statistics",
        "statistics": "Statistics",
        "left_out": "Not counted: {names}",
        "statistic": "Statistic",
        "value": "Value",
        "reading": "Reading",
        "sentences": "Sentences",
        "sentence": "Sentence",
        "top_sentences": "The {shown} sentences of {total} with the highest {stat}, in their order",
        "highlight": "Highlighted text",
        "plots": "Plots",
        "sentence_lengths": "Lengths of the sentences in words",
        "undefined": "-",
    }
)

# Basic statistics: the least syllables of a complex word and letters of a long one (the
# bounds of Gunning's fog and of LIX)
COMPLEX_SYL_FACTOR = 3
LONG_WORD_LETTER_FACTOR = 7
# Spaces of BasicStats: the space separators of Unicode (category Zs) and the tab
SPACES = (
    " ",
    "\u00a0",
    "\u1680",
    *map(chr, range(0x2000, 0x200B)),
    "\u202f",
    "\u205f",
    "\u3000",
    "\t",
)
BASIC_STATS_DESC = {
    "n_sents": "Sentences",
    "n_words": "Words",
    "n_unique_words": "Unique words",
    "n_long_words": "Long words",
    "n_complex_words": "Complex words",
    "n_simple_words": "Simple words",
    "n_monosyllable_words": "Monosyllabic words",
    "n_polysyllable_words": "Polysyllabic words",
    "n_chars": "Characters",
    "n_letters": "Letters",
    "n_spaces": "Spaces",
    "n_syllables": "Syllables",
    "n_punctuations": "Punctuation marks",
    "letters_entropy": "Entropy of the word lengths in letters (bits)",
    "syllables_entropy": "Entropy of the word lengths in syllables (bits)",
}
PUNCTUATION_TYPES = {
    "comma": "Commas",
    "period": "Periods",
    "question": "Question marks",
    "exclamation": "Exclamation marks",
    "ellipsis": "Ellipses",
    "colon": "Colons",
    "semicolon": "Semicolons",
    "dash": "Dashes",
    "hyphen": "Hyphens",
    "angle_quotes": "Guillemets",
    "quotes": "Straight and curly quotes",
    "parentheses": "Parentheses",
    "other": "Other marks",
}

# Phonetic statistics of a text: its sounds, consonant clusters, syllables and repetitions
PHON_STATS_DESC = {
    "p_vowels": "Share of vowels",
    "p_sonorants": "Share of sonorant consonants",
    "p_voiced": "Share of voiced obstruents",
    "p_voiceless": "Share of voiceless obstruents",
    "consonant_vowel_ratio": "Ratio of consonants to vowels",
    "p_heavy_clusters": "Share of clusters of 3 consonants or more",
    "hiatuses_per_word": "Hiatuses per word",
    "p_junction_hiatus": "Share of junctions of words with a hiatus",
    "p_junction_clusters": "Share of junctions of words with 4 consonants or more",
    "cv_entropy": "Entropy of the CV patterns of words (bits)",
    "hardness": "Hardness",
    "alliteration": "Alliteration index",
    "assonance": "Assonance index",
    "p_open_syllables": "Share of open syllables",
    "mean_syllable_len": "Mean length of a syllable (sounds)",
}
# Window in words of the alliteration and the assonance
PHON_WINDOW_LEN = 3
# Consonants in a row across a junction of two words that make it heavy
JUNCTION_CLUSTER_LEN = 4
# Highlighting of the alliteration: the probability below which a repetition of a consonant
# counts, and the word length below which words are transparent
ALLITERATION_THRESHOLD = 0.001
ALLITERATION_MIN_WORD_LEN = 3

# Morphological statistics: the feature of Universal Dependencies by statistic, the names of
# the statistics and the descriptions of their values
MORPH_FEATURES = {
    "animacy": "Animacy",
    "aspect": "Aspect",
    "case": "Case",
    "definite": "Definite",
    "degree": "Degree",
    "gender": "Gender",
    "mood": "Mood",
    "num_type": "NumType",
    "number": "Number",
    "person": "Person",
    "polarity": "Polarity",
    "polite": "Polite",
    "poss": "Poss",
    "pron_type": "PronType",
    "reflex": "Reflex",
    "tense": "Tense",
    "verb_form": "VerbForm",
    "voice": "Voice",
}
MORPH_STATS_DESC = {
    "pos": "Part of speech",
    "animacy": "Animacy",
    "aspect": "Aspect",
    "case": "Case",
    "definite": "Definiteness",
    "degree": "Degree",
    "gender": "Gender",
    "mood": "Mood",
    "num_type": "Numeral type",
    "number": "Number",
    "person": "Person",
    "polarity": "Polarity",
    "polite": "Politeness",
    "poss": "Possessive",
    "pron_type": "Pronoun type",
    "reflex": "Reflexive",
    "tense": "Tense",
    "verb_form": "Verb form",
    "voice": "Voice",
}
MORPH_VALUES_DESC = {
    "pos": {
        "NOUN": "Noun",
        "PROPN": "Proper noun",
        "ADJ": "Adjective",
        "ADV": "Adverb",
        "VERB": "Verb",
        "AUX": "Auxiliary verb",
        "PRON": "Pronoun",
        "DET": "Determiner",
        "NUM": "Numeral",
        "ADP": "Adposition",
        "CCONJ": "Coordinating conjunction",
        "SCONJ": "Subordinating conjunction",
        "PART": "Particle",
        "INTJ": "Interjection",
        "PUNCT": "Punctuation",
        "SYM": "Symbol",
        "X": "Other",
    },
    "animacy": {"Anim": "Animate", "Inan": "Inanimate", "Hum": "Human", "Nhum": "Non-human"},
    "aspect": {
        "Imp": "Imperfective",
        "Perf": "Perfective",
        "Prog": "Progressive",
        "Prosp": "Prospective",
        "Hab": "Habitual",
        "Iter": "Iterative",
    },
    "case": {
        "Nom": "Nominative",
        "Acc": "Accusative",
        "Gen": "Genitive",
        "Dat": "Dative",
        "Ins": "Instrumental",
        "Loc": "Locative",
        "Voc": "Vocative",
        "Abl": "Ablative",
        "Com": "Comitative",
        "Par": "Partitive",
    },
    "definite": {"Def": "Definite", "Ind": "Indefinite", "Spec": "Specific", "Cons": "Construct"},
    "degree": {
        "Pos": "Positive",
        "Cmp": "Comparative",
        "Sup": "Superlative",
        "Abs": "Absolute superlative",
        "Equ": "Equative",
    },
    "gender": {"Masc": "Masculine", "Fem": "Feminine", "Neut": "Neuter", "Com": "Common"},
    "mood": {
        "Ind": "Indicative",
        "Sub": "Subjunctive",
        "Imp": "Imperative",
        "Cnd": "Conditional",
        "Opt": "Optative",
        "Pot": "Potential",
    },
    "num_type": {
        "Card": "Cardinal",
        "Ord": "Ordinal",
        "Frac": "Fraction",
        "Mult": "Multiplicative",
        "Sets": "Collective",
        "Dist": "Distributive",
    },
    "number": {"Sing": "Singular", "Plur": "Plural", "Dual": "Dual", "Ptan": "Plurale tantum"},
    "person": {"1": "First", "2": "Second", "3": "Third"},
    "polarity": {"Pos": "Positive", "Neg": "Negative"},
    "polite": {"Form": "Formal", "Infm": "Informal"},
    "poss": {"Yes": "Possessive"},
    "pron_type": {
        "Art": "Article",
        "Prs": "Personal",
        "Rcp": "Reciprocal",
        "Dem": "Demonstrative",
        "Ind": "Indefinite",
        "Int": "Interrogative",
        "Rel": "Relative",
        "Neg": "Negative",
        "Tot": "Total",
        "Exc": "Exclamative",
        "Emp": "Emphatic",
    },
    "reflex": {"Yes": "Reflexive"},
    "tense": {
        "Pres": "Present",
        "Past": "Past",
        "Fut": "Future",
        "Imp": "Imperfect",
        "Pqp": "Pluperfect",
    },
    "verb_form": {
        "Fin": "Finite",
        "Inf": "Infinitive",
        "Part": "Participle",
        "Ger": "Gerund",
        "Conv": "Converb",
        "Sup": "Supine",
        "Vnoun": "Verbal noun",
    },
    "voice": {
        "Act": "Active",
        "Pass": "Passive",
        "Mid": "Middle",
        "Rcp": "Reciprocal",
        "Cau": "Causative",
    },
}

# Lexical sophistication by a frequency dictionary, in the manner of TAALES
LEXICAL_STATS_DESC = {
    "coverage": "Share of words found in the frequency dictionary",
    "mean_ipm": "Mean frequency (ipm)",
    "mean_ipm_content": "Mean frequency of content words (ipm)",
    "mean_log_ipm": "Mean log frequency (lg ipm)",
    "mean_log_ipm_content": "Mean log frequency of content words",
    "mean_range": "Mean range",
    "mean_dispersion": "Mean dispersion (D)",
    "surprisal": "Mean surprisal (bits)",
    "perplexity": "Unigram perplexity",
    "p_top1000": "Share of words in the top 1000",
    "p_top2000": "Share of words in the top 2000",
    "p_top5000": "Share of words in the top 5000",
    "p_top10000": "Share of words in the top 10000",
    "p_beyond_top10000": "Share of words beyond the top 10000",
    "lexical_density": "Lexical density",
    "p_proper_nouns": "Share of proper nouns",
    "p_abbreviations": "Share of abbreviations",
}
# Bounds of the frequency bands - the sizes of the lists of the most frequent lemmas
FREQUENCY_BANDS = (1000, 2000, 5000, 10000)

# Style statistics: the SEO metrics of the services and the markers of the officialese
STYLE_STATS_DESC = {
    "classic_nausea": "Classic nausea",
    "academic_nausea": "Academic nausea (%)",
    "water": "Water content (%)",
    "spam": "Spam score (%)",
    "zipf_naturalness": "Naturalness by Zipf's law (%)",
    "verbal_nouns": "Verbal nouns (% of nouns)",
    "compound_prepositions": "Compound prepositions (per 100 words)",
    "parentheticals": "Parenthetical expressions (per 100 words)",
    "cliches": "Officialese cliches (per 100 words)",
}
# Number of the most frequent words of the academic nausea and the naturalness by Zipf's law
NAUSEA_TOP_N = 10

# Readability statistics: the least syllables of a polysyllabic word of SMOG and Gunning's
# fog and letters of a long word of LIX and RIX
SMOG_COMPLEX_SYL_FACTOR = 3
LIX_LONG_WORD_LETTER_FACTOR = 7
READABILITY_STATS_DESC = {
    "flesch_reading_ease": "Flesch reading ease",
    "flesch_kincaid_grade": "Flesch-Kincaid grade",
    "coleman_liau_index": "Coleman-Liau index",
    "automated_readability_index": "Automated readability index",
    "smog_index": "SMOG index",
    "gunning_fog_index": "Gunning fog index",
    "lix": "LIX readability index",
    "rix": "RIX readability index",
    "mu_index": "Legibilidad µ",
    "consensus_grade": "Consensus grade",
    "reading_time": "Reading time (min)",
}
# Readability formulas of other languages taken with their original coefficients: the
# largest number of letters of a mini word of EFLAW
EFLAW_MINI_WORD_LETTERS = 3
UNADAPTED_READABILITY_STATS_DESC = {
    "forcast": "FORCAST grade",
    "linsear_write": "Linsear Write grade",
    "powers_sumner_kearl": "Powers-Sumner-Kearl grade",
    "eflaw": "McAlpine EFLAW score",
    "wiener_sachtextformel_1": "Wiener Sachtextformel 1",
    "wiener_sachtextformel_2": "Wiener Sachtextformel 2",
    "wiener_sachtextformel_3": "Wiener Sachtextformel 3",
    "wiener_sachtextformel_4": "Wiener Sachtextformel 4",
    "dickes_steiwer": "Dickes-Steiwer index",
    "gulpease": "Gulpease index",
    "fucks": "Fucks index",
    "strain_index": "Strain index",
    "elf": "Easy listening formula (ELF)",
    "wheeler_smith": "Wheeler-Smith index",
}
READABILITY_GRADE_STATS = (
    "flesch_kincaid_grade",
    "coleman_liau_index",
    "automated_readability_index",
    "smog_index",
    "gunning_fog_index",
)
# Coefficients of the formulas fitted on English: Flesch (1948), Kincaid et al. (1975),
# Coleman and Liau (1975), Smith and Senter (1967), McLaughlin (1969), Gunning (1952)
READABILITY_PRESETS: dict[str, dict[str, tuple[float, ...]]] = {
    "original": {
        "flesch_reading_ease": (1.015, 84.6, 206.835),
        "flesch_kincaid_grade": (0.39, 11.8, 15.59),
        "coleman_liau_index": (0.0588, 0.296, 15.8),
        "automated_readability_index": (4.71, 0.5, 21.43),
        "smog_index": (1.043, 30, 3.1291),
        "gunning_fog_index": (0.4,),
    }
}
# Lower bounds of the Flesch reading ease and the years of schooling they give, as
# text_standard of textstat reads the table of Flesch (1948); below the last bound - 13
READING_EASE_GRADES: tuple[tuple[float, float], ...] = (
    (90, 5),
    (80, 6),
    (70, 7),
    (60, 8.5),
    (50, 10),
    (40, 11),
    (30, 12),
)
# Scales of describe_level: lower bounds in descending order, the lowest band open below.
# The reading ease by the school levels of Flesch (How to Write Plain English, 1979)
READING_EASE_LEVELS: tuple[tuple[float, str], ...] = (
    (90, "5th grade"),
    (80, "6th grade"),
    (70, "7th grade"),
    (60, "8th and 9th grade"),
    (50, "10th to 12th grade"),
    (30, "college"),
    (10, "college graduate"),
    (0, "professional"),
)
# LIX by the text types of Björnsson (1968)
LIX_LEVELS: tuple[tuple[float, str], ...] = (
    (60, "very hard texts, laws and bureaucratic language"),
    (50, "hard texts, popular science, official texts"),
    (40, "texts of medium difficulty, magazine articles"),
    (30, "easy texts, fiction, newspaper articles"),
    (0, "very easy texts, children's books"),
)
# RIX by the grades of Anderson (1983), whose table ends with college
RIX_LEVELS: tuple[tuple[float, str], ...] = (
    (7.2, "college and above"),
    (6.2, "12th grade"),
    (5.3, "11th grade"),
    (4.5, "10th grade"),
    (3.7, "9th grade"),
    (3.0, "8th grade"),
    (2.4, "7th grade"),
    (1.8, "6th grade"),
    (1.3, "5th grade"),
    (0.8, "4th grade"),
    (0.5, "3rd grade"),
    (0.2, "2nd grade"),
    (0, "1st grade"),
)
# RIX as years of schooling by Anderson (1983), college as 13
RIX_GRADES: tuple[tuple[float, float], ...] = (
    (7.2, 13),
    (6.2, 12),
    (5.3, 11),
    (4.5, 10),
    (3.7, 9),
    (3.0, 8),
    (2.4, 7),
    (1.8, 6),
    (1.3, 5),
    (0.8, 4),
    (0.5, 3),
    (0.2, 2),
    (0, 1),
)
# Years of schooling of the school stages of the United States and the age of the reader
GRADE_AGE_LEVELS: tuple[tuple[int, int, str, str], ...] = (
    (1, 5, "elementary school, grades 1-5", "6-11 years"),
    (6, 8, "middle school, grades 6-8", "11-14 years"),
    (9, 12, "high school, grades 9-12", "14-18 years"),
    (13, 16, "college", "18-22 years"),
)
POSTGRADUATE_LEVEL = ("graduate school", "over 22 years")
# Readings of a feature by the norms of a school stage (describe_level_norm)
LEVEL_NORM_BANDS = (
    "below the norm of the stage",
    "within the norm of the stage",
    "above the norm of the stage",
)
# Silent reading speed of adults in English, words per minute, and the speeds (aloud,
# silent) of the norms: Brysbaert (2019)
READING_SPEED_WPM = 238
READING_SPEED_NORMS: dict[str, tuple[int, ...]] = {"adult": (183, 238)}
