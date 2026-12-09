# Words and tokens

Checks of the words of a text and the counts of their letters.

## Punctuation { #is_punctuation }

<!-- --8<-- [start:is_punctuation] -->
``` {.python .signature}
is_punctuation(token)
```

Checks whether a token consists only of punctuation marks and symbols: the characters of the Unicode categories P (punctuation), S (symbols), M (combining marks) and Cf (invisible format characters such as the zero-width space `U+200B`, the byte order mark `U+FEFF` and the zero-width joiner `U+200D`). So `?!`, `--`, `€`, `№`, a lone invisible character and an empty token are punctuation, and a token with a letter or a digit is not (`e` with a combining acute accent is a word). The results are cached by token, so the function is meant for tokens, not whole texts.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `token` | `str` | - | Token |
<!-- --8<-- [end:is_punctuation] -->

=== "Code"

    ``` python
    from anyts.utils import is_punctuation

    is_punctuation("?!"), is_punctuation("€"), is_punctuation("no.")
    ```

=== "Result"

    ```
    (True, True, False)
    ```

## Comparison of forms { #fold_form }

<!-- --8<-- [start:fold_form] -->
``` {.python .signature}
fold_form(word)
```

The form of a word for its comparisons with other forms and with lists: the composed form (NFC) in lower case. A text in NFD, as the names of the files of macOS and some PDF give it, writes a letter with a mark as two characters, so without it the words with marks miss the lists of a language. The checks of the core compare their words by it.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `word` | `str` | - | Word or phrase |
<!-- --8<-- [end:fold_form] -->

=== "Code"

    ``` python
    import unicodedata

    from anyts.utils import fold_form

    decomposed = unicodedata.normalize("NFD", "Además")
    decomposed.lower() == "además", fold_form(decomposed) == "además"
    ```

=== "Result"

    ```
    (False, True)
    ```

## Numbers { #is_number }

<!-- --8<-- [start:is_number] -->
``` {.python .signature}
is_number(word, *, pattern=NUMBER_PATTERN)
```

Checks whether a word is a number by a pattern matched against the whole lower-cased word; a language passes its own (ordinals, Roman numerals).

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `word` | `str` | - | Word |
| `pattern` | `Pattern` | `NUMBER_PATTERN` | Pattern of a number; by default the numbers of `WordsExtractor` |
<!-- --8<-- [end:is_number] -->

=== "Code"

    ``` python
    import re

    from anyts.utils import is_number

    is_number("2020"), is_number("10%"), is_number("3rd"), is_number("XIV", pattern=re.compile(r"[ivxlcdm]+"))
    ```

=== "Result"

    ```
    (True, True, False, True)
    ```

## Letters { #count_letters }

<!-- --8<-- [start:count_letters] -->
``` {.python .signature}
count_letters(word)
```

Counts the letters of a word: the characters of any alphabet (`str.isalpha`), without digits, hyphens and marks. The results are cached by word form, so the function is meant for words, not whole texts.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `word` | `str` | - | Word form |
<!-- --8<-- [end:count_letters] -->

=== "Code"

    ``` python
    from anyts.utils import count_letters

    count_letters("well-known"), count_letters("3rd")
    ```

=== "Result"

    ```
    (9, 2)
    ```

## Texts with words { #has_words }

<!-- --8<-- [start:has_words] -->
``` {.python .signature}
has_words(text)
```

Checks whether a text holds a word - a letter or a digit (`str.isalnum`): an empty text or one of whitespace, punctuation marks, symbols and characters of no class alone, such as a bullet of private use from a PDF, holds none. The words of a [document](https://sergeyshk.github.io/anyTS/document/) follow the same rule.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `str` | - | Text |
<!-- --8<-- [end:has_words] -->

=== "Code"

    ``` python
    from anyts.utils import has_words

    has_words("The cat sleeps"), has_words("?!"), has_words("")
    ```

=== "Result"

    ```
    (True, False, False)
    ```

## Marks between the words of a text { #find_marks }

<!-- --8<-- [start:find_marks] -->
``` {.python .signature}
find_marks(text, words, *, messages=None)
```

Finds the punctuation marks between the words of a text: the words are found in the text in their order, a word inside a longer one not counting, and a word with a character of `is_punctuation` between it and the word before gets its position; a quote, an apostrophe, an invisible separator (the soft hyphen, zero-width characters, the byte order mark) and the hyphen that joins two parts of a word are no marks. A word the text does not hold is passed over. The positions go to `ConnectorMatcher.find`, whose rules do not read a word across a mark.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `str` | - | Text |
| `words` | `list[str]` | - | Words of the text in their order |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A text that is not a string and words that are not a list of strings raise `SourceTypeError`.
<!-- --8<-- [end:find_marks] -->

=== "Code"

    ``` python
    from anyts.utils import find_marks

    sorted(find_marks("So, it is late - very late", ["So", "it", "is", "late", "very", "late"]))
    ```

=== "Result"

    ```
    [1, 4]
    ```

## Paragraph starts between the words of a text { #find_paragraph_starts }

<!-- --8<-- [start:find_paragraph_starts] -->
``` {.python .signature}
find_paragraph_starts(text, words, *, blank_lines=False, messages=None)
```

Finds the words of a text that start a paragraph: the words are found in the text in their order, as by `find_marks`, and a word that a line break (`LINE_BREAK`: `\n`, `\r\n`, `\r`, the vertical tab, the form feed, U+0085, U+2028 or the paragraph separator U+2029) separates from the word before gets its position, or a blank line (`BLANK_LINE`) with `blank_lines`, for a text whose lines are wrapped inside its paragraphs. A word the text does not hold is passed over. A library that builds the words of `CohesionStats` from a string sets their `paragraph_start` by these positions.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `text` | `str` | - | Text |
| `words` | `list[str]` | - | Words of the text in their order |
| `blank_lines` | `bool` | `False` | Start the paragraphs after the blank lines alone |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A text that is not a string and words that are not a list of strings raise `SourceTypeError`, a `blank_lines` that is not a `bool` - `ParameterError`.
<!-- --8<-- [end:find_paragraph_starts] -->

=== "Code"

    ``` python
    from anyts.utils import find_paragraph_starts

    text = "It rains.\nWe stay\nhome.\n\nIt stops."
    words = ["It", "rains", "We", "stay", "home", "It", "stops"]
    sorted(find_paragraph_starts(text, words)), sorted(find_paragraph_starts(text, words, blank_lines=True))
    ```

=== "Result"

    ```
    ([2, 4, 5], [5])
    ```
