# Word tree

<!-- --8<-- [start:wordtree] -->
``` {.python .signature}
wordtree(texts, keyword, *, max_n=5, max_per_n=8, messages=None, **kwargs)
```

Building a [word tree](https://www.weblyzard.com/word-tree/) of the contexts of a keyword: the N-grams of up to `max_n` words that start or end with the keyword are counted in every list of words, such as a sentence. Every level keeps the `max_per_n` most frequent N-grams that continue a kept shorter one, alphabetically when equal; they are joined into two trees, after the keyword and before it, the size of the font by frequency ([Wattenberg and Viégas 2008](https://www.cg.tuwien.ac.at/courses/InfoVis/HallOfFame/2011/Gruppe05/Homepage/Paper/wordtree-paper-wattenberg.pdf)). Rendering needs the executables of [Graphviz](https://graphviz.org/download/).
<!-- --8<-- [end:wordtree] -->

``` python
from anyts.visualizers import wordtree

sentences = [
    ["the", "cat", "sleeps"],
    ["the", "cat", "eats", "fish"],
    ["a", "black", "cat", "sleeps"],
]
tree = wordtree(sentences, "cat", max_n=3)
tree.render("wordtree")
```

## Parameters

<!-- --8<-- [start:wordtree-parameters] -->
| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `texts` | `list[list[str]]` | - | List of lists of words |
| `keyword` | `str` | - | Keyword whose contexts are shown |
| `max_n` | `int` | `5` | Largest size of the context |
| `max_per_n` | `int` | `8` | Largest number of examples for every size of the context |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |
| `**kwargs` | - | - | Drawing parameters: `max_font_size` (default `30`), `min_font_size` (`12`), `font_interp` - a function of the relative frequency of a node (its frequency over the greatest one, in (0, 1]) giving the share of the range from `min_font_size` to `max_font_size`, from 0 to 1; the cube root by default |

The function returns a `Digraph` of graphviz. Texts that are not a list of lists of strings and a keyword that is not a string raise `SourceTypeError`; no texts, or a keyword with no word next to it in any of them, `SourceError`; a `max_n` that is not an integer of at least 2 and a `max_per_n` that is not an integer of at least one `ParameterError`.
<!-- --8<-- [end:wordtree-parameters] -->
