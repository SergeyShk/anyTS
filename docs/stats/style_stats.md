# Style metrics

``` {.python .signature}
StyleStats(source, *, words_extractor=None, stopwords=None, top_n=10, cliches=None, nausea_stopwords=None)
```

<!-- --8<-- [start:StyleStats] -->
The style metrics of a text: the SEO metrics of Advego and Text.ru and the markers of the officialese style. The services publish no formulas, so the common definitions are taken. The data source is a text or a `Document` of [anySeg](https://github.com/SergeyShk/anySeg).

The SEO metrics are counted on the words of the [document](https://sergeyshk.github.io/anyTS/document/) of the source folded by `fold_form` (`doc_words`), or on those of an extractor passed explicitly, used on the text. The markers are counted on the words of the document (`forms`), whatever the extractor.

Raises:

- `SourceTypeError` - a source that is neither a string nor a `Document`, a `parse` that returns no `Document`, a `doc_words` that returns no sequence of strings, an extractor of another type, a list that is not a list of strings;
- `SourceError` - a source without words;
- `ParameterError` - a `top_n` that is not an integer of at least one.
<!-- --8<-- [end:StyleStats] -->

=== "Code"

    ``` python
    from anyts.style_stats import StyleStats


    class Style(StyleStats):
        cliches_list = ("make a decision",)
        parentheticals_list = ("of course",)

        def is_stopword(self, word):
            return word in {"the", "and", "a", "to", "will", "of"}


    style = Style("Of course the board will make a decision and the board will vote")
    style.print_stats()
    ```

=== "Result"

    ```
                      Metric                  |  Value
    -----------------------------------------------------
    Classic nausea                            |   1.41
    Academic nausea (%)                       |  46.15
    Water content (%)                         |  53.85
    Spam score (%)                            |  23.08
    Naturalness by Zipf's law (%)             |   0.00
    Verbal nouns (% of nouns)                 |   nan
    Compound prepositions (per 100 words)     |   0.00
    Parenthetical expressions (per 100 words) |   7.69
    Officialese cliches (per 100 words)       |   7.69
    ```

## Parameters

<!-- --8<-- [start:StyleStats-parameters] -->
| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `source` | `str` / `Document` | - | Data source |
| `words_extractor` | `WordsExtractor` | `None` | Word extraction tool, used on the text in place of the words of the document |
| `stopwords` | `list[str]` | `None` | Words of water; without them `is_water_word` decides |
| `top_n` | `int` | `10` | Number of the most frequent words of the academic nausea and the naturalness by Zipf's law (`NAUSEA_TOP_N`) |
| `cliches` | `list[str]` | `None` | Cliches; `cliches_list` of the class by default |
| `nausea_stopwords` | `list[str]` | `None` | Stopwords of the academic nausea; without them `is_stopword` decides |

A set of words is taken in sorted order.
<!-- --8<-- [end:StyleStats-parameters] -->

## Attributes

<!-- --8<-- [start:StyleStats-attributes] -->
| Attribute | Type | Description |
| :-------- | :--- | :---------- |
| `words` | `tuple[str]` | Words of the SEO metrics |
| `forms` | `tuple[str]` | Word forms folded by `fold_form`, of the markers |

The metrics are properties computed on each access.
<!-- --8<-- [end:StyleStats-attributes] -->

## Metrics

<!-- --8<-- [start:StyleStats-metrics] -->
`get_stats` gives all the metrics. A metric is computed by the function of its card on `words` or `forms` with the hooks of the class.

| Metric | Measures | Range | Higher means |
| :----- | :------- | :---- | :----------- |
| [`classic_nausea`](#classic_nausea) | Repetition of the most frequent word | 0 and above, grows with the text | One word pressed harder |
| [`academic_nausea`](#academic_nausea) | Share of the most frequent significant words | 0-100 % | A narrower vocabulary |
| [`water`](#water) | Share of the words without content | 0-100 % | Less content per word |
| [`spam`](#spam) | Share of the repeated words | 0-100 % | More repetition |
| [`zipf_naturalness`](#zipf_naturalness) | Agreement of the top frequencies with Zipf's law | 0-100 %, `nan` without ranks to compare | Closer to a natural text |
| [`verbal_nouns`](#verbal_nouns) | Share of the verbal nouns among the nouns | 0-100 %, `nan` without nouns | A more nominal style |
| [`compound_prepositions`](#phrase_density) | Compound prepositions per 100 words | 0-100 | More officialese |
| [`parentheticals`](#parentheticals) | Parenthetical expressions per 100 words | 0-100 | More insertions |
| [`cliches`](#phrase_density) | Cliches per 100 words | 0-100 | More cliches |
<!-- --8<-- [end:StyleStats-metrics] -->

<div class="metric-card" markdown>

### Classic nausea { #classic_nausea }

`classic_nausea` · [Advego](https://advego.com/text/seo/)
{ .metric-meta }

<!-- --8<-- [start:calc_classic_nausea] -->
``` {.python .signature}
calc_classic_nausea(text, *, messages=None)
```

How much one word is pressed: the square root of the occurrences $f_1$ of the most frequent word. The value is not corrected for the length of the text, so it grows with the text; no words give 0.

$$
\sqrt{f_1}
$$

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:calc_classic_nausea] -->

</div>

<div class="metric-card" markdown>

### Academic nausea { #academic_nausea }

`academic_nausea` · `nausea_words()` · [Advego](https://advego.com/text/seo/)
{ .metric-meta }

<!-- --8<-- [start:calc_academic_nausea] -->
``` {.python .signature}
calc_academic_nausea(text, *, top_n=10, stopwords=None, is_stopword=None, flags=None, normalize=fold_form, messages=MESSAGES)
```

The share of the occurrences of the `top_n` most frequent significant words among all the words, in percent. Without the stopwords the most frequent words of any text would be its conjunctions and prepositions.

$$
100 \cdot \frac{\sum_{w \in \textrm{top}_n} f_w}{\textrm{Number of words}}
$$

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `top_n` | `int` | `10` | Number of the most frequent words (`NAUSEA_TOP_N`) |
| `stopwords` | `list[str]` | `None` | Stopwords |
| `is_stopword` | `Callable` | `None` | Whether a word is a stopword, without the list |
| `flags` | `list[bool]` | `None` | Whether every word is a stopword, in place of `is_stopword` |
| `normalize` | `Callable` | `fold_form` | Normalized form of a word |
| `messages` | `dict[str, str]` | `MESSAGES` | Messages of the errors by key |

A `top_n` that is not an integer of at least one raises `ParameterError`.
<!-- --8<-- [end:calc_academic_nausea] -->

<!-- --8<-- [start:find_nausea_words] -->
``` {.python .signature}
find_nausea_words(text, *, top_n=10, stopwords=None, is_stopword=None, flags=None, normalize=fold_form, messages=MESSAGES)
```

The `top_n` most frequent words without the stopwords, those the academic nausea counts, with their occurrences: the most frequent first, words of equal frequency in the order of the text. A stopword is a word of `stopwords` by its normalized form or, without the list, a word of the `flags` or `is_stopword` accepts; without them there are no stopwords.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `top_n` | `int` | `10` | Number of the most frequent words (`NAUSEA_TOP_N`) |
| `stopwords` | `list[str]` | `None` | Stopwords |
| `is_stopword` | `Callable` | `None` | Whether a word is a stopword, without the list |
| `flags` | `list[bool]` | `None` | Whether every word is a stopword, in place of `is_stopword` |
| `normalize` | `Callable` | `fold_form` | Normalized form of a word |
| `messages` | `dict[str, str]` | `MESSAGES` | Messages of the errors by key |

A `top_n` that is not an integer of at least one raises `ParameterError`.
<!-- --8<-- [end:find_nausea_words] -->

</div>

<div class="metric-card" markdown>

### Water content { #water }

`water` · [Text.ru](https://text.ru/seo)
{ .metric-meta }

<!-- --8<-- [start:calc_water] -->
``` {.python .signature}
calc_water(text, *, stopwords=None, is_water_word=None, flags=None, normalize=fold_form, messages=None)
```

The share of the words without content, in percent: the words of `stopwords` by their normalized forms or, without the list, those the `flags` or `is_water_word` accept.

$$
100 \cdot \frac{\textrm{Number of water words}}{\textrm{Number of words}}
$$

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `stopwords` | `list[str]` | `None` | Words of water |
| `is_water_word` | `Callable` | `None` | Whether a word is water, without the list |
| `flags` | `list[bool]` | `None` | Whether every word is water, in place of `is_water_word` |
| `normalize` | `Callable` | `fold_form` | Normalized form of a word |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:calc_water] -->

</div>

<div class="metric-card" markdown>

### Spam score { #spam }

`spam`
{ .metric-meta }

<!-- --8<-- [start:calc_spam] -->
``` {.python .signature}
calc_spam(text, *, messages=None)
```

The share of the repeated words in percent: every occurrence of a word after the first.

$$
100 \cdot \left(1 - \frac{\textrm{Number of lexemes}}{\textrm{Number of words}}\right)
$$

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:calc_spam] -->

</div>

<div class="metric-card" markdown>

### Naturalness by Zipf's law { #zipf_naturalness }

`zipf_naturalness`
{ .metric-meta }

<!-- --8<-- [start:calc_zipf_naturalness] -->
``` {.python .signature}
calc_zipf_naturalness(text, *, top_n=10, messages=MESSAGES)
```

The agreement of the frequencies of the most frequent words with Zipf's law $f_r = C / r$, where $r$ is the rank and the constant $C$ is free: under the law the products $r \cdot f_r$ are equal. The value compares the standard deviation $\sigma$ of their logarithms with the one that equal frequencies would give, over the ranks from 1 to $R = \min(\textrm{top\_n}, V, f_1)$. The law itself gives 100 and equal frequencies give 0; negative values are cut to 0. A text in Russian, Spanish or English usually gives 35-80 from about 300 words; the values of a shorter one are less stable, and where $f_1 = 2$, as in one or two sentences, only 0 and 100 are possible. Without ranks to compare - all the words hapaxes, one lexeme or `top_n` below 2 - the value is `nan`.

$$
100 \cdot \left(1 - \frac{\sigma(\ln (r \cdot f_r))}{\sigma(\ln r)}\right)
$$

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `top_n` | `int` | `10` | Number of the most frequent words (`NAUSEA_TOP_N`) |
| `messages` | `dict[str, str]` | `MESSAGES` | Messages of the errors by key |

A `top_n` that is not an integer of at least one raises `ParameterError`.
<!-- --8<-- [end:calc_zipf_naturalness] -->

</div>

<div class="metric-card" markdown>

### Verbal nouns { #verbal_nouns }

`verbal_nouns`
{ .metric-meta }

<!-- --8<-- [start:StyleStats-verbal_nouns] -->
The share of the nouns whose lemma is a verbal noun (`is_verbal_noun`) among the nouns of the hook `nouns`, in percent. Without the hooks of a language there are no nouns, and the value is `nan`.
<!-- --8<-- [end:StyleStats-verbal_nouns] -->

<!-- --8<-- [start:find_nouns] -->
``` {.python .signature}
find_nouns(document, *, messages=None)
```

The nouns of a document with parts of speech and lemmas: the words tagged `NOUN`, folded by `fold_form`, with their lemmas; a mark or a symbol so tagged (`%`) is no noun.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `document` | `Document` | - | Document with parts of speech and lemmas |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A source that is not a `Document` raises `SourceTypeError`, and words without parts of speech or lemmas `SourceError`.
<!-- --8<-- [end:find_nouns] -->

</div>

<div class="metric-card" markdown>

### Compound prepositions and cliches { #phrase_density }

`compound_prepositions` · `cliches`
{ .metric-meta }

<!-- --8<-- [start:calc_phrase_density] -->
``` {.python .signature}
calc_phrase_density(text, phrases, *, expand=None, normalize=fold_form, is_match=None, messages=None)
```

The occurrences of the phrases of a list (`find_phrases`) per 100 words. The hook `expand` spells the phrases out in the forms of the text - the forms of a verb, contractions - every variant with its phrase, and an occurrence counts where `is_match` accepts it; the words of a rejected one stay free for the other phrases. `StyleStats` counts its compound prepositions and cliches this way, on `forms` with `expand_phrases` and `is_phrase_match`.

$$
100 \cdot \frac{\textrm{Number of phrases found}}{\textrm{Number of words}}
$$

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `phrases` | `list[str]` | - | Phrases, words separated by spaces |
| `expand` | `Callable` | `None` | Variants of the phrases in the text, by the words and the phrases |
| `normalize` | `Callable` | `fold_form` | Normalized form of a word |
| `is_match` | `Callable` | `None` | Whether an occurrence - the words, the phrase of the list, the bounds of the occurrence - counts in its context; every one if not set |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:calc_phrase_density] -->

</div>

<div class="metric-card" markdown>

### Parenthetical expressions { #parentheticals }

`parentheticals`
{ .metric-meta }

<!-- --8<-- [start:find_parentheticals] -->
``` {.python .signature}
find_parentheticals(text, *, phrases=(), is_parenthetical=None, flags=None, expand=None, normalize=fold_form, is_match=None, messages=None)
```

The parenthetical expressions of a text: the phrases of the list, spelled out by `expand` and accepted by `is_match` as in `calc_phrase_density`, and the single words accepted by the `flags` or `is_parenthetical` outside the phrases found. The result is their bounds as slices of the words, in order. `StyleStats` counts its `parentheticals` and finds their markers this way, with its hooks.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `phrases` | `list[str]` | `()` | Parenthetical phrases, words separated by spaces |
| `is_parenthetical` | `Callable[[str], bool]` | `None` | Whether a word is a parenthetical expression by itself; none by default |
| `flags` | `list[bool]` | `None` | Whether every word is a parenthetical expression by itself, in place of `is_parenthetical` |
| `expand` | `Callable` | `None` | Variants of the phrases in the forms of the text with the phrase of each; the phrases as they are by default |
| `normalize` | `Callable[[str], str]` | `fold_form` | Normalized form of a word and of a phrase |
| `is_match` | `Callable` | `None` | Whether an occurrence of a phrase counts in its context, as in `calc_phrase_density`; every one if not set |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:find_parentheticals] -->

<!-- --8<-- [start:calc_parentheticals] -->
``` {.python .signature}
calc_parentheticals(text, *, phrases=(), is_parenthetical=None, flags=None, expand=None, normalize=fold_form, is_match=None, messages=None)
```

The expressions of `find_parentheticals` with the same arguments per 100 words.
<!-- --8<-- [end:calc_parentheticals] -->

</div>

<div class="metric-card" markdown>

### Keyword density { #keyword_density }

`keyword_density(*keywords)` · [Text.ru](https://text.ru/seo)
{ .metric-meta }

<!-- --8<-- [start:calc_keyword_density] -->
``` {.python .signature}
calc_keyword_density(text, keywords, *, normalize=fold_form, messages=None)
```

The occurrences of every keyword per 100 words. A keyword of several words separated by spaces is a sequence of words whose occurrences may overlap. The words and the keywords are compared by their normalized forms, and the keywords of a set come in sorted order.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `list[str]` | - | List of words |
| `keywords` | `list[str]` | - | Keywords or phrases |
| `normalize` | `Callable[[str], str]` | `fold_form` | Normalized form of a word and of a keyword |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
<!-- --8<-- [end:calc_keyword_density] -->

</div>

The functions check their words: words, stopwords, keywords and phrases that are not a list of strings, flags that are not a list of booleans and hooks that cannot be called raise `SourceTypeError`, flags that are not one per word - `ParameterError`.

## Methods

<!-- --8<-- [start:StyleStats-keyword_density] -->
`keyword_density(*keywords)` gives the density of keywords and phrases in percent (`calc_keyword_density` with `normalize` of the class), `nausea_words()` the most frequent significant words of the academic nausea with their occurrences (`find_nausea_words`).
<!-- --8<-- [end:StyleStats-keyword_density] -->

<!-- --8<-- [start:StyleStats-markers] -->
`markers()` returns the markers of the officialese found by metric - `verbal_nouns`, `compound_prepositions`, `parentheticals`, `cliches` - as the forms write them, in the order of the text.
<!-- --8<-- [end:StyleStats-markers] -->

=== "Code"

    ``` python
    style.markers()
    style.keyword_density("board")
    ```

=== "Result"

    ```
    {'verbal_nouns': (), 'compound_prepositions': (), 'parentheticals': ('of course',), 'cliches': ('make a decision',)}
    {'board': 15.384615384615385}
    ```

The other methods - `get_stats`, `to_dataframe`, `print_stats` and `describe` - are those of the [statistics interface](stats.md).

## For library developers { #hooks }

<details class="library-hooks" markdown>
<summary>Language hooks of a subclass</summary>

<!-- --8<-- [start:StyleStats-hooks] -->
A language library subclasses `StyleStats`; by default the hooks know no language, so there are no stopwords, water, markers or verbal nouns:

| Hook | Kind | Description |
| :--- | :--- | :---------- |
| `compound_prepositions_list`, `parentheticals_list`, `cliches_list` | class attributes | Compound prepositions, parenthetical expressions and cliches, checked as lists of strings when the class is defined; the parameter `cliches` replaces the last |
| `normalize(word)` | method | Normalized form of a word or a phrase, by which the lists and the keywords are compared; `fold_form` of `anyts.utils` by default |
| `doc_words(document)` | method | Words of a document folded by `fold_form`; those of `document_words` by default, overridden to normalize the forms of the words of a language; a result that is not a sequence of strings raises `SourceTypeError` |
| `doc_flags(document)` | method | Flags of the words of `doc_words` by position as `WordFlags` - `stopword`, `water`, `parenthetical`, a tuple of booleans or `None` each; they replace the predicates below on the forms and on the words, when the words are the forms. None by default; a library with a parse in context gives them. A result that is not `WordFlags` of a boolean per word raises `SourceTypeError` |
| `is_stopword(word)` | method | Whether a word is a stopword of the academic nausea, when `nausea_stopwords` is not given |
| `is_water_word(word)` | method | Whether a word is water, when `stopwords` is not given; `is_stopword` by default |
| `is_parenthetical(word)` | method | Whether a word is a parenthetical expression by itself, outside the phrases of `parentheticals_list` |
| `expand_phrases(text, phrases)` | method | Variants of the phrases in the forms of a text (the forms of a verb, contractions), each with its phrase |
| `is_phrase_match(text, phrase, start, end)` | method | Whether an occurrence of a compound preposition, a parenthetical phrase or a cliche, the words `text[start:end]`, counts in its context by a rule of the library; every one by default |
| `parenthetical_spans()` | method | Bounds of the parenthetical expressions in the forms, those of `find_parentheticals` by default; overridden where `is_phrase_match`, which is not told the list of a phrase, does not serve |
| `nouns()` | method | Word forms of the nouns with their lemmas: those of `find_nouns` in the document annotated by `language`; none without a language or with empty `annotations`, so the share of the verbal nouns is `nan` |
| `is_verbal_noun(lemma)` | method | Whether the lemma of a noun is a verbal noun |
| `level_scales` | class attribute | Norms of the services by metric for `describe` |
| `stats_desc`, `stats_headers` | class attributes | Metrics of `get_stats` with their descriptions (`anyts.constants.STYLE_STATS_DESC` by default), headers of the columns for `print_stats` |
| `language`, `annotations` | class attributes | From `Stats`; the columns of `annotations`, the parts of speech and the lemmas, are annotated when `nouns` or an overridden `doc_flags` first needs them, not by `parse`; a library that finds the nouns and the flags by analyses of its own sets them to `()` |
| `parse(source)`, `parts_document(source)` | methods | Document of the source and the one whose parts `by_parts` counts, from `Stats` |
| `messages` | class attribute | Messages of the errors by key; `MESSAGES` by default |
<!-- --8<-- [end:StyleStats-hooks] -->

<!-- --8<-- [start:StyleStats-check_params] -->
``` {.python .signature}
check_params(top_n, *, messages=MESSAGES)
```

Checks the number of the most frequent words: one that is not an integer of at least one raises `ParameterError`.
<!-- --8<-- [end:StyleStats-check_params] -->

</details>
