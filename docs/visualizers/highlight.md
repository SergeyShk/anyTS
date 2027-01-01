# Text highlighting

``` {.python .signature}
HighlightedText(source, *, layers=None, long_sent_word_factor=None, complex_syl_factor=None, stopwords=None, cliches=None, alliteration_threshold=None)
```

<!-- --8<-- [start:HighlightedText] -->
Highlighting of a text by layers, in the manner of the style checkers: every layer marks the fragments of a text that a statistic counts - long sentences, complex words, the passive. The data source is a text or a `Document` of [anySeg](https://github.com/SergeyShk/anySeg), read through its [document](https://sergeyshk.github.io/anyTS/document/). The result shows in Jupyter as HTML with styles and a legend; `to_html` returns the markup, and `highlights` keeps the fragments for a rendering of one's own. Fragments of different layers may overlap.

Raises:

- `SourceTypeError` - a source that is neither a string nor a `Document`, a `parse` that returns no `Document`, stopwords or cliches that are not a list or a set of strings;
- `SourceError` - a source without words;
- `ParameterError` - layers that are not a name or a list of names, a layer that is unknown or one that needs an annotation the source lacks, a number of words or syllables that is not an integer of at least one, a threshold outside the interval (0, 1].
<!-- --8<-- [end:HighlightedText] -->

A layer of the long sentences in a subclass.

=== "Code"

    ``` python
    from anyts.visualizers import Highlight, HighlightedText


    class Highlighter(HighlightedText):
        layers_desc = {"long_sents": "long sentence"}
        default_layers = ("long_sents",)
        layer_styles = {"long_sents": "background: #fef9c3;"}
        css_prefix = "demo"

        def find(self, layer, words, sents, document):
            return [
                Highlight(sent.start, sent.end, layer, f"{sent.n_words} words")
                for sent in sents
                if sent.n_words >= 8
            ]


    ht = Highlighter("The cat sleeps. The dog barks at the cat that sleeps on the mat.")
    ht.highlights
    ```

=== "Result"

    ```
    (Highlight(start=16, end=64, layer='long_sents', note='11 words'),)
    ```

## Parameters

<!-- --8<-- [start:HighlightedText-parameters] -->
| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `source` | `str` / `Document` | - | Data source |
| `layers` | `list[str]` / `str` | `None` | Layers of the highlighting; if not given, the default layers the source allows; `"all"` - every layer allowed |
| `long_sent_word_factor` | `int` | `None` | Minimum number of words of a long sentence |
| `complex_syl_factor` | `int` | `None` | Minimum number of syllables of a complex word |
| `stopwords` | `list[str]` / `set[str]` | `None` | Words of water |
| `cliches` | `list[str]` / `set[str]` | `None` | Cliches |
| `alliteration_threshold` | `float` | `None` | Probability below which a repetition of a consonant is alliteration |
<!-- --8<-- [end:HighlightedText-parameters] -->

## Attributes

<!-- --8<-- [start:HighlightedText-attributes] -->
| Attribute | Type | Description |
| :-------- | :--- | :---------- |
| `text` | `str` | Text of the data source |
| `layers` | `tuple[str]` | Layers turned on, in the order of drawing |
| `annotations` | `frozenset[str]` | Columns of the document the layers asked for need |
| `highlights` | `tuple[Highlight]` | Highlighted fragments, sorted by their start and then by descending end |
| `counts` | `dict[str, int]` | Number of fragments of every layer |
<!-- --8<-- [end:HighlightedText-attributes] -->

<!-- --8<-- [start:Highlight] -->
``` {.python .signature}
Highlight(start, end, layer, note='')
```

A fragment of the highlighting: an immutable object with the parameters as its fields.

| Field | Type | Default | Description |
| :---- | :--- | :------ | :---------- |
| `start` | `int` | - | Position of the first character of the fragment in the text |
| `end` | `int` | - | Position after the last character of the fragment |
| `layer` | `str` | - | Layer of the highlighting |
| `note` | `str` | `''` | Explanation of the fragment for the tooltip |
<!-- --8<-- [end:Highlight] -->

## Methods

<!-- --8<-- [start:HighlightedText-to_html] -->
`to_html(legend=True, css=True)` returns the HTML markup of the highlighted text: a `div` of the class `<prefix>-highlight` with the legend, its counts and the text, where a highlighted segment is a `span` of the classes `<prefix>-hl` and `<prefix>-hl-<layer>` with the notes in its `title`; `<prefix>` is `css_prefix`. Overlapping fragments of different layers give segments with several classes, in the order of drawing. Line breaks (`LINE_BREAK`: `\n`, `\r\n`, `\r`, the vertical tab, the form feed, U+0085, U+2028, U+2029) become character references, one per break, so the markup can go into Markdown; the control characters HTML cannot hold, such as NUL, are left out.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `legend` | `bool` | `True` | Add the legend with the counts of the fragments |
| `css` | `bool` | `True` | Add the styles of the layers |
<!-- --8<-- [end:HighlightedText-to_html] -->

<!-- --8<-- [start:HighlightedText-css] -->
The class method `css()` returns the styles `to_html` adds: the container, the legend and the text under the classes of `css_prefix`, the declarations of `layer_styles` for every layer, and a dark colour of the text on the layers with a background.
<!-- --8<-- [end:HighlightedText-css] -->

=== "Code"

    ``` python
    ht.to_html(legend=False, css=False)
    ```

=== "Result"

    ```
    '<div class="demo-highlight"><div class="demo-highlight-text">The cat sleeps. <span class="demo-hl demo-hl-long_sents" title="11 words">The dog barks at the cat that sleeps on the mat.</span></div></div>'
    ```

## Helpers of the layers

The helpers and the finders of the layers are in `anyts.visualizers.highlight`.

<!-- --8<-- [start:Word] -->
``` {.python .signature}
Word(start, end, text, pos=None, lemma=None)
```

A word with its position in the text and, when known, its part of speech and lemma.
<!-- --8<-- [end:Word] -->

<!-- --8<-- [start:Sent] -->
``` {.python .signature}
Sent(start, end, n_words)
```

A sentence with its position and number of words.
<!-- --8<-- [end:Sent] -->

<!-- --8<-- [start:get_doc_words] -->
``` {.python .signature}
get_doc_words(document)
```

The words of a document with their positions: its tokens with a letter or a digit, with the part of speech and the lemma of their first word of Universal Dependencies when the document has them (Spanish `del` reads those of `de`).
<!-- --8<-- [end:get_doc_words] -->

<!-- --8<-- [start:iter_doc_sents] -->
``` {.python .signature}
iter_doc_sents(document)
```

The sentences of a document as triples of the start, the end and the text; a sentence spans its tokens, without the whitespace at its edges.
<!-- --8<-- [end:iter_doc_sents] -->

<!-- --8<-- [start:get_text_sents] -->
``` {.python .signature}
get_text_sents(spans, words)
```

The sentences given by their positions with their numbers of words; a word belongs to the sentence of its first character.
<!-- --8<-- [end:get_text_sents] -->

<!-- --8<-- [start:group_words_by_sents] -->
``` {.python .signature}
group_words_by_sents(words, sents)
```

The words of every sentence; the words out of the sentences are skipped.
<!-- --8<-- [end:group_words_by_sents] -->

<!-- --8<-- [start:tokens_span] -->
``` {.python .signature}
tokens_span(words, *, messages=None)
```

The positions of the fragment that covers some words of the tree of a document (`TreeWord`): from the start of the first to the end of the last token of the words with a letter or a digit, so the punctuation marks and the symbols at its edges are left out. Words without a letter or a digit among them raise `SourceError`, and a word that is no `TreeWord` - `SourceTypeError`.
<!-- --8<-- [end:tokens_span] -->

<!-- --8<-- [start:split_segments] -->
``` {.python .signature}
split_segments(length, highlights)
```

The segments of a text with the same set of fragments: their bounds are the starts and the ends of all the fragments, and overlapping or nested fragments give segments with several layers.
<!-- --8<-- [end:split_segments] -->

## Finders of the layers { #finders }

<!-- --8<-- [start:highlight-finders] -->
The layers the languages share are found by functions that take the language as parameters: the notes of the fragments (callables where they read a number, so a language writes its plural forms; English by default), the counts of syllables, the normalized forms of the words, the stems, the matcher of the connectors. A subclass calls them from its `find`. A value that cannot be called for a parameter that takes a function, such as `count_syllables`, `normalize` or `stem`, raises `SourceTypeError`.
<!-- --8<-- [end:highlight-finders] -->

### Long sentences { #find_long_sents }

<!-- --8<-- [start:find_long_sents] -->
``` {.python .signature}
find_long_sents(sents, long_sent_word_factor, *, note=None, messages=None)
```

The layer `long_sents`: the sentences of `long_sent_word_factor` words or more.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `sents` | `list[Sent]` | - | Sentences with their positions and numbers of words |
| `long_sent_word_factor` | `int` | - | Minimum number of words of a long sentence |
| `note` | `Callable[[int], str]` | `None` | Note of a sentence by its number of words |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A `long_sent_word_factor` that is not an integer of at least one raises `ParameterError`.
<!-- --8<-- [end:find_long_sents] -->

### Complex words { #find_complex_words }

<!-- --8<-- [start:find_complex_words] -->
``` {.python .signature}
find_complex_words(words, complex_syl_factor, count_syllables, *, note=None, messages=None)
```

The layer `complex_words`: the words of `complex_syl_factor` syllables of `count_syllables` or more.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `words` | `list[Word]` | - | Words with their positions |
| `complex_syl_factor` | `int` | - | Minimum number of syllables of a complex word |
| `count_syllables` | `Callable[[str], int]` | - | Number of the syllables of a word |
| `note` | `Callable[[int], str]` | `None` | Note of a word by its number of syllables |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A `complex_syl_factor` that is not an integer of at least one raises `ParameterError`.
<!-- --8<-- [end:find_complex_words] -->

### Single words { #find_words }

<!-- --8<-- [start:find_words] -->
``` {.python .signature}
find_words(words, is_match, layer, *, note='', messages=None)
```

A layer of single words, such as stopwords, rare words or verbal nouns: the words the check `is_match` of a language accepts.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `words` | `list[Word]` | - | Words with their positions, parts of speech and lemmas |
| `is_match` | `Callable[[Word], bool]` | - | Whether a word is a fragment of the layer |
| `layer` | `str` | - | Layer of the highlighting |
| `note` | `str` | `''` | Note of every fragment |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:find_words] -->

### Phrases { #find_phrase_highlights }

<!-- --8<-- [start:find_phrase_highlights] -->
``` {.python .signature}
find_phrase_highlights(words, phrases, layer, *, note=None, normalize=fold_form, is_match=None, messages=None)
```

A layer of the phrases of a list, such as compound prepositions, clichés or parentheticals. The phrases are matched by the normalized forms of their words, each normalized alone as in the text (`find_phrases`). A mapping gives their variants - contractions, forms of verbs - with the phrase each stands for; of the variants that normalize alike the first wins. A set of phrases is read in order (`in_order`). A fragment spans the phrase in the text; its note reads the phrase of the list, in quotes by default. An occurrence counts where `is_match` accepts it, as the hook `is_phrase_match` of `StyleStats`; the words of a rejected one stay free for the other phrases.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `words` | `list[Word]` | - | Words with their positions |
| `phrases` | `list[str]` / `dict[str, str]` | - | Phrases, words separated by spaces, or their variants with the phrase of each |
| `layer` | `str` | - | Layer of the highlighting |
| `note` | `Callable[[str], str]` | `None` | Note of a fragment by its phrase |
| `normalize` | `Callable[[str], str]` | `fold_form` | Normalized form of a word |
| `is_match` | `Callable[[list[str], str, int, int], bool]` | `None` | Whether an occurrence - the words of the text, the phrase of the list, the bounds of the occurrence - counts in its context; every one if not set |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

Phrases that are not a collection of strings or a mapping of strings raise `SourceTypeError`.
<!-- --8<-- [end:find_phrase_highlights] -->

### Connectors { #find_connector_highlights }

<!-- --8<-- [start:find_connector_highlights] -->
``` {.python .signature}
find_connector_highlights(words, sents, matcher, *, note=None, pos=None, text=None, blocked=None, messages=None)
```

The layer `connectors`: the connectors of a `ConnectorMatcher` of the language inside every sentence, in the whole text when the sentences are `None`; a one-word connector is checked by its part of speech when a word of the sentence has one - its own, or that of the hook `pos`. With the `text`, a character of `is_punctuation` between two words is a punctuation mark, which the rules of the matcher do not read through; a quote, an apostrophe, an invisible separator (the soft hyphen, zero-width characters, the byte order mark) and the hyphen that joins two parts of a word are none. No connector starts at a word the hook `blocked` rules out, such as one its parse makes no connector. The note gives the text, the class and the kind of the connector by default.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `words` | `list[Word]` | - | Words with their positions and parts of speech |
| `sents` | `list[Sent]` | - | Sentences with their positions |
| `matcher` | `ConnectorMatcher` | - | Matcher of the connectors of a language |
| `note` | `Callable[[Connector], str]` | `None` | Note of a connector |
| `pos` | `Callable[[Word], str]` | `None` | Part of speech of a word for the matcher |
| `text` | `str` | `None` | Text of the words, for the punctuation marks between them |
| `blocked` | `Callable[[Word], bool]` | `None` | Whether no connector starts at a word |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A hook that cannot be called or a `text` that is not a string raises `SourceTypeError`.
<!-- --8<-- [end:find_connector_highlights] -->

### Split predicates { #find_split_predicate_highlights }

<!-- --8<-- [start:find_split_predicate_highlights] -->
``` {.python .signature}
find_split_predicate_highlights(pairs, *, note=None, messages=None)
```

The layer `split_predicates`: a fragment for every pair of a light verb and its noun a language finds, words of the tree of a document, from the first word of the pair to the last; by default the note reads their lemmas, or the forms of the words without them, in lower case.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `pairs` | `list[tuple[TreeWord, TreeWord]]` | - | Light verb and noun of every split predicate |
| `note` | `Callable[[TreeWord, TreeWord], str]` | `None` | Note of a pair |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:find_split_predicate_highlights] -->

### Chains of modifiers { #find_chain_highlights }

<!-- --8<-- [start:find_chain_highlights] -->
``` {.python .signature}
find_chain_highlights(words, is_modifier, layer, *, note=None, messages=None)
```

A layer of the chains of nested modifiers of a language, those `calc_modifier_chains` counts: a fragment covers the head of the chain and all its modifiers, *the growth of the efficiency of the use of resources*; by default the note reads the length of the chain.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `words` | `list[TreeWord]` | - | Words of the tree of a document |
| `is_modifier` | `Callable[[TreeWord], bool]` | - | Whether a word is a modifier of the chain |
| `layer` | `str` | - | Name of the layer |
| `note` | `Callable[[int], str]` | `None` | Note of a chain by its length |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:find_chain_highlights] -->

### Runs of alliteration { #calc_alliteration_runs }

<!-- --8<-- [start:calc_alliteration_runs] -->
``` {.python .signature}
calc_alliteration_runs(words, frequencies, *, threshold=0.001, stem=list, is_transparent=None, messages=None)
```

The runs of two or more neighbouring words with a consonant of `frequencies` in the stem of each (the stem of a language leaves out the endings that repeat by agreement) and a probability below the threshold. The probability under an independent spread of the consonants is the product over the words of $1 - (1 - f)^n$, $f$ the frequency of the consonant and $n$ the length of the stem. A transparent word - by default one shorter than `ALLITERATION_MIN_WORD_LEN` (3) letters, a stopword for a language - neither breaks nor continues a run; the words are folded by `fold_form`. A run is a triple of the index of its first word, the index after its last word and its consonant, in the order of the text.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `words` | `list[str]` | - | Words of a sentence |
| `frequencies` | `dict[str, float]` | - | Consonants to look for with their frequencies |
| `threshold` | `float` | `0.001` | Probability threshold (`anyts.constants.ALLITERATION_THRESHOLD`) |
| `stem` | `Callable[[str], list[str]]` | `list` | Sounds or letters of the stem of a word; the letters of the word by default |
| `is_transparent` | `Callable[[str], bool]` | `None` | Whether a word neither breaks nor continues a run |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

Words that are not a list of strings and frequencies that are not a mapping of strings to numbers raise `SourceTypeError`, a frequency outside [0, 1] `SourceError`, and a threshold outside (0, 1] `ParameterError`.
<!-- --8<-- [end:calc_alliteration_runs] -->

### Alliteration { #find_alliteration }

<!-- --8<-- [start:find_alliteration] -->
``` {.python .signature}
find_alliteration(words, sents, frequencies, *, threshold=0.001, stem=list, is_transparent=None, note=None, messages=None)
```

The layer `alliteration`: the runs of `calc_alliteration_runs` inside every sentence, in the whole text when the sentences are `None`.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `words` | `list[Word]` | - | Words with their positions |
| `sents` | `list[Sent]` | - | Sentences with their positions |
| `frequencies` | `dict[str, float]` | - | Consonants to look for with their frequencies, as in `calc_alliteration_runs` |
| `threshold` | `float` | `0.001` | Probability threshold (`anyts.constants.ALLITERATION_THRESHOLD`) |
| `stem` | `Callable[[str], list[str]]` | `list` | Sounds or letters of the stem of a word; the letters of the word by default |
| `is_transparent` | `Callable[[str], bool]` | `None` | Whether a word neither breaks nor continues a run |
| `note` | `Callable[[str], str]` | `None` | Note of a run by its consonant |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

The frequencies and the threshold raise the errors of `calc_alliteration_runs`.
<!-- --8<-- [end:find_alliteration] -->

## For library developers { #hooks }

<details class="library-hooks" markdown>
<summary>Language hooks of a subclass</summary>

<!-- --8<-- [start:HighlightedText-hooks] -->
The core has no layers of its own: a language library subclasses `HighlightedText` and sets its layers and their search.

| Hook | Kind | Description |
| :--- | :--- | :---------- |
| `layers_desc` | class attribute | The layers in the order of drawing with their names in the legend, `dict[str, str]` |
| `default_layers` | class attribute | The layers on by default, among those the source allows, `tuple[str]` |
| `layer_annotations` | class attribute | The columns of the document a layer needs (`deprel`, `upos`, `lemma`, `feats`...), `dict[str, tuple[str]]`, checked when the class is defined; a layer without them is always available |
| `layer_styles` | class attribute | The CSS declarations of every layer, `dict[str, str]`; the text of a layer with a background keeps a dark colour on it |
| `css_prefix` | class attribute | The prefix of the CSS classes, `str` |
| `find(layer, words, sents, document)` | method | The fragments of a layer: a list of `Highlight` from the words and the sentences of the text and its document; the layers share the tree of the document (`get_tree`), whose words it keeps none of |
| `language` | class attribute | [Input of the language](https://sergeyshk.github.io/anyTS/language/) that segments and annotates a source; none by default |
| `parse(source)` | method | Document of the source: that of `language` with the columns of `annotations`, set before it, or `to_document` without a language |
| `doc_words(document)` | method | The words of the document; by default `get_doc_words` |
| `annotation_names` | class attribute | Names of the columns in the message of a layer a source does not allow, `dict[str, str]`; English by default |
| `messages` | class attribute | Messages of the errors by key; `MESSAGES` by default |

The words and the sentences are those of the document of `parse` (`doc_words`, `iter_doc_sents`), so a blank line always ends a sentence; a sentence holds the words that start in it. `find` runs in `__init__`: the parameters of the common layers are its attributes by then, those not given `None`; a subclass passes its defaults to the `__init__` of the base, stores its own parameters before calling it, and may find its layers with the finders of the layers. A fragment of another layer, an empty one or one outside the text raises `ParameterError`, and so does, when the class is defined, a layer that needs a column a document has not; a `find` that does not return `Highlight` objects and a `parse` that returns no `Document`, `SourceTypeError`.
<!-- --8<-- [end:HighlightedText-hooks] -->

In the core the layers are empty and `css_prefix` is `anyts`.

<!-- --8<-- [start:HighlightedText-check_params] -->
``` {.python .signature}
check_params(long_sent_word_factor, complex_syl_factor, alliteration_threshold, *, messages=MESSAGES)
```

Checks the parameters of the highlighting: a number of words or syllables that is not an integer of at least one, or a threshold outside the interval (0, 1], raises `ParameterError`.
<!-- --8<-- [end:HighlightedText-check_params] -->

</details>
