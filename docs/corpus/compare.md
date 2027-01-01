# Corpus comparison

<!-- --8<-- [start:compare_features] -->
``` {.python .signature}
compare_features(table_a, table_b, *, labels=('A', 'B'), n_bootstrap=1000, seed=0, messages=None)
```

Compares two corpora feature by feature. Each corpus is a table of the features of its windows, parts of the texts of about equal size, so the features do not depend on text length. The result has one row per column, by descending absolute Cliff's delta: first the features that differ after Holm's correction (`p_holm` below 0.05), so that a rare feature with a large chance delta does not come before them, then the others, and the features without statistics last. The bootstrap resamples whole texts by the index level `text`; without it every row is a text of its own. Every feature has a generator of its own, from the seed and the name of the feature, so its interval does not change with the other columns. A column missing from one table gives `nan`.
<!-- --8<-- [end:compare_features] -->

=== "Code"

    ``` python
    import pandas as pd

    from anyts.corpus import compare_features

    short = pd.DataFrame({"length": [14.0, 15.0, 13.0, 16.0]})
    long = pd.DataFrame({"length": [33.0, 35.0, 31.0, 29.0]})
    result = compare_features(short, long, labels=("short", "long"), n_bootstrap=200)
    result.loc[
        "length", ["mean_short", "mean_long", "median_diff", "ci_low", "ci_high", "cliff_delta"]
    ].round(2).tolist()
    ```

=== "Result"

    ```
    [14.5, 32.0, -17.5, -20.5, -14.99, -1.0]
    ```

## Parameters

<!-- --8<-- [start:compare_features-parameters] -->
| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `table_a` | `DataFrame` | - | Features of the windows of the first corpus, one row per window |
| `table_b` | `DataFrame` | - | Features of the windows of the second corpus |
| `labels` | `tuple[str, str]` | `('A', 'B')` | Names of the corpora for the columns, two strings that give distinct columns |
| `n_bootstrap` | `int` | `1000` | Number of bootstrap samples |
| `seed` | `int` / `Generator` | `0` | Seed of the random number generator, a non-negative integer, or a numpy `Generator`; `None` - a random one |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A table that is not a `DataFrame`, repeats the name of a column or has a column that is not numeric raises `SourceTypeError`; the other parameters are checked by `check_comparison_params`.
<!-- --8<-- [end:compare_features-parameters] -->

<!-- --8<-- [start:check_comparison_params] -->
``` {.python .signature}
check_comparison_params(*, labels=('A', 'B'), n_bootstrap=1000, seed=0, messages=None)
```

Checks the parameters of `compare_features` before the texts are processed: it raises `ParameterError` unless the labels are two strings that give distinct columns (`("diff", "B")` would repeat `median_diff`), the number of bootstrap samples is an integer of at least one and the seed is `None`, a non-negative integer or a numpy `Generator`.
<!-- --8<-- [end:check_comparison_params] -->

## Statistics

<!-- --8<-- [start:compare_features-statistics] -->
For a feature with the values $x_1 \dots x_{n_A}$ in corpus A and $y_1 \dots y_{n_B}$ in corpus B (undefined and infinite values dropped; with fewer than two values on a side - `nan`):

| Column | Description |
| :----- | :---------- |
| `mean_A`, `mean_B`, `median_A`, `median_B` | means and medians |
| `median_diff`, `ci_low`, `ci_high` | the difference of the medians and its 95% percentile bootstrap interval: both sets are resampled `n_bootstrap` times (`bootstrap_median_diff`) |
| `cohen_d` | $d = (\bar{x} - \bar{y}) / s$, $s$ - the pooled standard deviation; 0.2 - a small effect, 0.5 - medium, 0.8 - large (`calc_cohen_d`) |
| `cliff_delta` | $\delta = P(x > y) - P(x < y)$ from −1 to 1; $\lvert\delta\rvert$ < 0.147 - a negligible effect, < 0.33 - small, < 0.474 - medium, large otherwise (Romano et al. 2006; `calc_cliff_delta`) |
| `auc` | the feature as a classifier: the share of the pairs of windows with the value in A greater than in B, ties counted as half; $\delta = 2 \cdot AUC - 1$, 0.5 - the feature does not tell the corpora apart |
| `u`, `p_value` | the Mann-Whitney U statistic and the two-sided p-value: exact for few windows and for rare features, the normal approximation with the correction for ties otherwise (`scipy.stats.mannwhitneyu`); with all the values of both corpora equal there is no test, and the p-value is `nan` |
| `p_holm` | the p-value with Holm's correction for the number of features with a p-value (`holm_correction`) |
| `n_A`, `n_B` | number of windows with a defined value |
| `n_texts_A`, `n_texts_B` | number of texts behind those windows |

The columns are `anyts.corpus.COMPARISON_COLUMNS` with the suffixes `a` and `b` replaced by the labels of the corpora. Cliff's delta and the AUC come from the same U statistic and agree; Cohen's d is sensitive to outliers and non-normality, so it is best read next to the delta. Values equal to about 12 significant digits are ties.

The exact p-value is the share of the divisions of the windows between the corpora that give a U at least as far from its mean ([Hothorn et al. 2008](https://doi.org/10.18637/jss.v028.i08)). It is taken when the smaller side has at most 8 windows, and with ties also when $n \cdot k / N < 5$, where $n$ is the number of windows on the smaller side, $N$ the number of all the windows and $k$ the number of those with a value other than the most frequent one. There the normal approximation fails: for a feature that is not 0 in two windows of three and is 0 in sixty others it gives 3·10⁻¹⁰, and the exact p-value is 0.0015.

!!! warning "Windows of one text are not independent"
    The test and the effect sizes take the windows for independent observations, which the windows of one text are not: with few texts the p-values are too small and reflect the chosen texts as much as the corpora. The bootstrap resamples whole texts (a cluster bootstrap), so its interval covers the spread between texts; it needs at least two texts on each side and is rough with few.
<!-- --8<-- [end:compare_features-statistics] -->

## Functions of the statistics

<!-- --8<-- [start:calc_cohen_d] -->
``` {.python .signature}
calc_cohen_d(values_a, values_b, *, messages=None)
```

Cohen's d with the pooled sample variances (ddof=1); `nan` with fewer than two values on a side or without spread.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `values_a` | `list[float]` | - | Values in the first corpus |
| `values_b` | `list[float]` | - | Values in the second corpus |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A value that is neither a number nor a missing one (`None`, `NA`) and values that are not a flat list raise `SourceTypeError`.
<!-- --8<-- [end:calc_cohen_d] -->

<!-- --8<-- [start:calc_cliff_delta] -->
``` {.python .signature}
calc_cliff_delta(values_a, values_b, *, messages=None)
```

Cliff's delta, the share of the pairs where the first value is greater minus the share where it is smaller; `nan` for an empty set or an undefined value. Values equal to about 12 significant digits are ties. Computed by sorting, in $O((n_A + n_B) \log n_B)$ time and linear memory.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `values_a` | `list[float]` | - | Values in the first corpus |
| `values_b` | `list[float]` | - | Values in the second corpus |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A value that is neither a number nor a missing one (`None`, `NA`) and values that are not a flat list raise `SourceTypeError`.
<!-- --8<-- [end:calc_cliff_delta] -->

<!-- --8<-- [start:bootstrap_median_diff] -->
``` {.python .signature}
bootstrap_median_diff(values_a, values_b, *, n_bootstrap=1000, seed=0, confidence=0.95, texts_a=None, texts_b=None, messages=None)
```

The percentile bootstrap interval of the difference of the medians. With `texts_a` and `texts_b` whole texts are resampled, the median of a draw taken over the values of its texts; with fewer than two texts on a side the interval is `nan`.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `values_a` | `list[float]` | - | Values in the first corpus |
| `values_b` | `list[float]` | - | Values in the second corpus |
| `n_bootstrap` | `int` | `1000` | Number of bootstrap samples |
| `seed` | `int` / `Generator` | `0` | Seed of the random number generator, a non-negative integer, or a numpy `Generator`; `None` - a random one |
| `confidence` | `float` | `0.95` | Confidence level |
| `texts_a` | `list` | `None` | Texts of the values in the first corpus; `None` - every value is resampled on its own |
| `texts_b` | `list` | `None` | Texts of the values in the second corpus |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A value that is neither a number nor a missing one, values that are not a flat list and texts that are not labels of one type raise `SourceTypeError`; an `n_bootstrap` that is not an integer of at least one, a `confidence` that is not a number in (0, 1), texts not as many as the values and a `seed` that is neither `None`, a non-negative integer nor a `Generator` raise `ParameterError`.
<!-- --8<-- [end:bootstrap_median_diff] -->

<!-- --8<-- [start:holm_correction] -->
``` {.python .signature}
holm_correction(p_values, *, messages=None)
```

Holm's correction for multiple comparisons: the p-values are sorted in ascending order, the i-th is multiplied by (m − i + 1), where m is the number of defined values, then the running maximum is taken and capped at one; `nan` stays `nan`.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `p_values` | `list[float]` | - | p-values |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A p-value that is neither a number nor a missing one and p-values that are not a flat list raise `SourceTypeError`, and a p-value outside [0, 1] `SourceError`.
<!-- --8<-- [end:holm_correction] -->

=== "Code"

    ``` python
    from anyts.corpus import calc_cliff_delta, calc_cohen_d, holm_correction

    round(calc_cohen_d([2, 4, 6, 8], [1, 3, 5, 7]), 3)
    calc_cliff_delta([2, 4, 6, 8], [1, 3, 5, 7])
    holm_correction([0.01, 0.04, 0.03]).round(3).tolist()
    ```

=== "Result"

    ```
    0.387
    0.25
    [0.03, 0.06, 0.06]
    ```

## Windows of a text { #split_windows }

``` {.python .signature}
split_windows(text, *, window=1000, min_words=None, tokenize=None, opening_marks=OPENING_MARKS, symmetric_marks=SYMMETRIC_MARKS, closing_marks=CLOSING_MARKS, messages=None)
```

<!-- --8<-- [start:split_windows] -->
Cuts a text into consecutive windows of exactly `window` words, so the features that depend on length are comparable between texts. The rest is a window only with at least `min_words` words (by default a whole window, so it is dropped). A boundary goes before the first word of a window and its opening marks; symmetric marks, such as a straight quote or the dash of an aside, close the previous window when glued to its last word, or after a closing mark when whitespace follows them; a dash glued to the next word opens a line of dialogue, and a run of such marks goes as a whole. Windows are stripped of whitespace; `window=None` gives the whole text. The words and their positions come from `tokenize`, by default the words of `WordsExtractor`.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `str` | - | Text string |
| `window` | `int` | `1000` | Size of a window in words; `None` - the whole text |
| `min_words` | `int` | `None` | Smallest number of words in a window; `None` - a whole window, or one word without a window |
| `tokenize` | `Callable` | `None` | Words of a text with their start and end positions |
| `opening_marks` | `Collection[str]` | `OPENING_MARKS` | Marks that open a phrase |
| `symmetric_marks` | `Collection[str]` | `SYMMETRIC_MARKS` | Opening marks that close a phrase as well |
| `closing_marks` | `Collection[str]` | `CLOSING_MARKS` | Marks that close a phrase |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A text that is not a string, a tokenizer that is not callable or does not give the words in order as triples or spans of integer bounds within the text and a string, and marks that are not a collection of strings raise `SourceTypeError`, a window or `min_words` that is not an integer of at least one, `min_words` above the window and a mark of more than one character `ParameterError`. A text without words or shorter than `min_words` gives an empty list.
<!-- --8<-- [end:split_windows] -->

The marks of the core are those of `anyts.constants`: quotes, brackets and dashes open a phrase, the straight quotes and the dashes are symmetric, and the final marks, the comma, the semicolon, the closing brackets, guillemet and quotes close one.

=== "Code"

    ``` python
    from anyts.corpus import split_windows

    split_windows("One two three four five", window=2, min_words=1)
    split_windows('He said: "Go home." Then he left the room', window=4)
    ```

=== "Result"

    ```
    ['One two', 'three four', 'five']
    ['He said: "Go home."', 'Then he left the']
    ```

## Features of the windows { #corpus_features }

``` {.python .signature}
corpus_features(texts, features, *, window=1000, min_words=None, split=split_windows, skip=None, messages=None)
```

<!-- --8<-- [start:corpus_features] -->
Splits every text of a corpus into windows and computes their features: the table `compare_features` takes, a row per window with the index `text`, `window` and a column per feature.
<!-- --8<-- [end:corpus_features] -->

=== "Code"

    ``` python
    from anyts import DiversityStats
    from anyts.corpus import corpus_features


    def features(text):
        return DiversityStats(text.lower().split()).get_stats()


    texts = ["The cat sees the dog and the dog sees the cat", "It rains and it rains"]
    corpus_features(texts, features, window=5)[["ttr", "mttr"]].round(3)
    ```

=== "Result"

    ```
                 ttr   mttr
    text window
    0    0       0.8  0.198
         1       0.8  0.198
    1    0       0.6  0.454
    ```

<!-- --8<-- [start:corpus_features-parameters] -->
| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `texts` | `list[str]` | - | Texts of the corpus |
| `features` | `Callable` | - | Function of the features of a text: numbers by name, `None` for an undefined one |
| `window` | `int` | `1000` | Size of a window in words; `None` - the whole texts |
| `min_words` | `int` | `None` | Smallest number of words in a window; `None` - a whole window, or one word without a window |
| `split` | `Callable` | `split_windows` | Function that splits a text into windows by `window` and `min_words` |
| `skip` | `Callable` | `None` | Function that tells whether a window is left out |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

Texts that are not a list of strings, a function that is not callable and features that are not a mapping of numbers by name raise `SourceTypeError`, a corpus without words or without a window of `min_words` words `SourceError`, a wrong `window` or `min_words` `ParameterError`.
<!-- --8<-- [end:corpus_features-parameters] -->

## Comparison of the texts { #compare_corpora }

``` {.python .signature}
compare_corpora(a, b, features, *, window=1000, min_words=None, labels=('A', 'B'), n_bootstrap=1000, seed=0, split=split_windows, skip=None, messages=None)
```

<!-- --8<-- [start:compare_corpora] -->
Gives the `compare_features` of the tables of `corpus_features` of two corpora.
<!-- --8<-- [end:compare_corpora] -->

=== "Code"

    ``` python
    from anyts.corpus import compare_corpora

    short = ["The cat sleeps.", "It rains a lot.", "The dog eats."]
    long = ["The cat sleeps on the big bed.", "The dog eats meat in the kitchen."]
    result = compare_corpora(short, long, lambda text: {"chars": len(text)}, window=None)
    result.loc["chars", ["mean_A", "mean_B", "cliff_delta"]].round(1).tolist()
    ```

=== "Result"

    ```
    [14.3, 31.5, -1.0]
    ```

<!-- --8<-- [start:compare_corpora-parameters] -->
| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `a` | `list[str]` | - | Texts of the first corpus |
| `b` | `list[str]` | - | Texts of the second corpus |
| `features` | `Callable` | - | Function of the features of a text, as in `corpus_features` |
| `window` | `int` | `1000` | Size of a window in words; `None` - the whole texts |
| `min_words` | `int` | `None` | Smallest number of words in a window; `None` - a whole window, or one word without a window |
| `labels` | `tuple[str, str]` | `('A', 'B')` | Names of the corpora for the columns, two strings that give distinct columns |
| `n_bootstrap` | `int` | `1000` | Number of bootstrap samples |
| `seed` | `int` / `Generator` | `0` | Seed of the random number generator, a non-negative integer, or a numpy `Generator`; `None` - a random one |
| `split` | `Callable` | `split_windows` | Function that splits a text into windows, as in `corpus_features` |
| `skip` | `Callable` | `None` | Function that tells whether a window is left out |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

The errors are those of `corpus_features`, a `SourceError` with the name of the corpus, and those of `check_comparison_params`, raised before the features are computed.
<!-- --8<-- [end:compare_corpora-parameters] -->

## Rhythm of the sentences { #sentence_rhythm }

``` {.python .signature}
sentence_rhythm(lengths, *, messages=None)
```

<!-- --8<-- [start:sentence_rhythm] -->
Gives the rhythm of the sentences from their lengths in words: the mean `sents_mean`, the standard deviation `sents_std`, the coefficient of variation `sents_cv` and the lag-1 autocorrelation of neighbouring lengths `sents_autocorr` (Yule, 1939). The deviation needs two sentences, the autocorrelation three of unequal lengths, the coefficient of variation a mean above zero; otherwise, and without sentences, a feature is `nan`.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `lengths` | `list[int]` | - | Lengths of the sentences in words |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

Lengths that are not a list of integers raise `SourceTypeError`, a negative length `SourceError`.
<!-- --8<-- [end:sentence_rhythm] -->

=== "Code"

    ``` python
    from anyts.corpus import sentence_rhythm

    {key: round(value, 3) for key, value in sentence_rhythm([4, 8, 2, 7]).items()}
    ```

=== "Result"

    ```
    {'sents_mean': 5.25, 'sents_std': 2.754, 'sents_cv': 0.525, 'sents_autocorr': -0.794}
    ```

## For library developers { #hooks }

<details class="library-hooks" markdown>
<summary>Features of the windows</summary>

<!-- --8<-- [start:window-features] -->
A function of the features of the windows names a feature by its source and statistic, as `diversity_ttr` or `morph_pos_NOUN`, and leaves out `anyts.corpus.WINDOW_UNSTABLE_DIVERSITY`, the diversity measures a window makes unstable (`diversity_orlov_z`, `diversity_mamtld`, `diversity_mtldw`), and `anyts.corpus.REDUNDANT_FEATURES`, the features with the same ranks as another or constant on a window: the reading time, the Simpson indices, CTTR, DTTR, the perplexity, Michéa's M and the shares of `PUNCT` and `SYM`. A library adds the values of its own features of one value or of two, one of which gives the other.
<!-- --8<-- [end:window-features] -->

</details>
