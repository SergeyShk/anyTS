# Caches and loaders

The decorators of the functions of a language library that keep what they return.

## Heavy resources { #load_once }

<!-- --8<-- [start:load_once] -->
``` {.python .signature}
load_once(function)
```

Decorator of a loader of a heavy resource, such as a dictionary or an analyzer: the resource is loaded on the first call with its arguments and kept. Threads that meet the first use wait for one load, while with `functools.cache` each of them loads its own. `cache_clear()` of the function drops what is loaded.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `function` | `Callable` | - | Function that loads the resource; its arguments are hashable |
<!-- --8<-- [end:load_once] -->

=== "Code"

    ``` python
    from anyts.utils import load_once


    @load_once
    def load_words(language):
        print("loading", language)
        return {"cat", "dog"}


    load_words("en") is load_words("en")
    ```

=== "Result"

    ```
    loading en
    True
    ```

## Functions of a word { #word_cache }

<!-- --8<-- [start:word_cache] -->
``` {.python .signature}
word_cache(maxsize, *, message=None)
```

Decorator of a function of a word that keeps its last results as `functools.lru_cache` does and checks the word first: a word that is not a string raises `SourceTypeError`, not the `TypeError` of hashing it. `cache_info()` and `cache_clear()` of the function are those of the cache.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `maxsize` | `int` | - | Number of results kept |
| `message` | `str` | `None` | Message of the error with the fields `{type}`, the type of the value, and `{param}`, as in `check_word` |
<!-- --8<-- [end:word_cache] -->

=== "Code"

    ``` python
    from anyts.utils import word_cache


    @word_cache(1024)
    def ending(word, *, size=2):
        return word[-size:]


    ending("walking", size=3), ending("walking", size=3), ending.cache_info().hits
    ```

=== "Result"

    ```
    ('ing', 'ing', 1)
    ```
