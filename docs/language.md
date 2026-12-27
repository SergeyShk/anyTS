# Input of a language

``` {.python .signature}
Language(segmenter, analyzer, parser, *, messages=None)
```

<!-- --8<-- [start:Language] -->
The input of the library of a language: the segmenter of anySeg splits a string into tokens and sentences, the morphological analyzer gives the words of a document their lemmas, parts of speech and features, and the dependency parser their tree. The analyzer and the parser are loaded once, on their first use, also when several threads meet it. A document is not changed: one without the annotation asked for is annotated as a copy, and the copy of the last such document is kept, so that the classes that count one document annotate it once.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `segmenter` | `Segmenter` | - | Segmenter of anySeg for the language |
| `analyzer` | `Callable` | - | Class or function that gives the morphological analyzer: an object with `annotate(document)`, which returns the annotated document or `None` if it filled the given one |
| `parser` | `Callable` | - | Class or function that gives the dependency parser: an object with `annotate(document)`, which fills the document |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

The parameters `segmenter` and `messages` are attributes of the object, and its properties `analyzer` and `parser` give the loaded analyzer and parser. An `analyzer` or a `parser` that cannot be called raises `SourceTypeError`.
<!-- --8<-- [end:Language] -->

=== "Code"

    ``` python
    from anyseg import Segmenter

    from anyts.language import Language


    class Analyzer:
        def annotate(self, document):
            names = [word.form.istitle() for word in document.words]
            document.set_columns(upos=["PROPN" if name else "X" for name in names])


    class Parser:
        def annotate(self, document):
            heads = [0 if word.id == 1 else 1 for word in document.words]
            document.set_columns(head=heads, deprel=["dep" if head else "root" for head in heads])


    spanish = Language(Segmenter("es"), Analyzer, Parser)
    ```

## Methods

<!-- --8<-- [start:Language-methods] -->
| Method | Description |
| :----- | :---------- |
| `iter_tokens(text)` | Tokens of a string as triples: the position of the first character, the position after the last one and the text (`token_form`) |
| `iter_text_words(text)` | Words of a string as triples: the tokens without punctuation marks and symbols (`is_punctuation`), as `word_form` gives them |
| `iter_text_sents(text)` | Sentences of a string as triples |
| `get_document(source, *, annotations=())` | Document of a data source: a string is segmented, a `Document` is returned as it is. With the columns that are read in `annotations`, a string is parsed for a column of the tree (`head`, `deprel`, `deps`) and annotated for the others. A `Document` is returned as it is with a tree in the first case, and in the second with those of the parts of speech and the lemmas that are read (the parts of speech for the features alone); one without them is annotated as by `parse_document` or `annotate_document` |
| `annotate_document(source)` | The document with its morphology: a `Document` with both parts of speech and lemmas is returned as it is; one with only one of them or none is annotated as a copy, where the analyzer replaces the one it has |
| `parse_document(source)` | The document with its morphology and its tree: a `Document` with a dependency parse is returned as it is, one without it is annotated and parsed as a copy, whatever its lemmas and parts of speech |
| `get_tree(document)` | [Dependency tree](https://sergeyshk.github.io/anyTS/document/#get_tree) of a parsed document |

A text that is not a string and a source that is neither a string nor a `Document` raise `SourceTypeError`, and a document without a dependency parse given to `get_tree` raises `SourceError`; an empty one has an empty tree.
<!-- --8<-- [end:Language-methods] -->

=== "Code"

    ``` python
    list(spanish.iter_text_words("Salió del cine."))
    document = spanish.parse_document("Salió del cine.")
    [(word.form, word.upos, word.deprel) for word in spanish.get_tree(document).words]
    ```

=== "Result"

    ```
    [(0, 5, 'Salió'), (6, 9, 'del'), (10, 14, 'cine')]
    [('Salió', 'PROPN', 'root'), ('de', 'X', 'dep'), ('el', 'X', 'dep'), ('cine', 'X', 'dep'), ('.', 'X', 'dep')]
    ```

## For library developers { #hooks }

<details class="library-hooks" markdown>
<summary>Language hooks of a subclass</summary>

<!-- --8<-- [start:Language-hooks] -->
| Hook | Kind | Description |
| :--- | :--- | :---------- |
| `token_form(token)` | method | Text of a token of `iter_tokens`: the token as written by default; a library cleans it, for example of stress marks, and an empty string leaves the token out |
| `word_form(token)` | method | Text of a word of `iter_text_words`: the token as it is by default; a library takes, for example, the period of an abbreviation off |
<!-- --8<-- [end:Language-hooks] -->

</details>

## Classes of a library

<!-- --8<-- [start:Language-classes] -->
A library names its input in the attribute `language` of its classes of statistics, of its report and of its highlighting, and their `parse` takes the document from it, with the columns that are read: the `annotations` of a class of statistics, those of all the classes of a report or a command, the `layer_annotations` of the layers turned on; `StyleStats` takes them later, when a metric first needs them. A report and a command without a `language` take that of their classes. A text is thus annotated once and only as far as it is read.
<!-- --8<-- [end:Language-classes] -->

=== "Code"

    ``` python
    from anyts.morph_stats import MorphStats


    class SpanishMorphStats(MorphStats):
        language = spanish


    SpanishMorphStats.annotations, SpanishMorphStats("Salió del Prado").get_stats("pos")
    ```

=== "Result"

    ```
    (('upos', 'feats'), {'pos': {'PROPN': 2, 'X': 2}})
    ```
