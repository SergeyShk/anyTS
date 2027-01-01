# Datasets

The bases of the datasets - of any one, of a dataset in one archive, of a frequency dictionary and of a collection of literature - and the functions that download, verify and extract an archive and filter the records.

## Dataset

``` {.python .signature}
Dataset(name, *, meta=None)
```

<!-- --8<-- [start:Dataset] -->
An abstract dataset: a name, a dictionary of reference information `meta` and the methods a dataset implements - iteration over the records, `check_data`, `get_texts`, `get_records` and `download(force=False)`. `repr` gives the name of the class and the name of the dataset, `<repr_name>('<name>')`, and the property `info` is the name under the key `name_key` followed by `meta`.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `name` | `str` | - | Name of the dataset |
| `meta` | `dict` | `None` | Reference information about the dataset |
<!-- --8<-- [end:Dataset] -->

## Dataset in an archive { #ArchiveDataset }

``` {.python .signature}
ArchiveDataset(*, data_dir=None)
```

<!-- --8<-- [start:ArchiveDataset] -->
The base of a dataset that a library keeps in one archive. `download(force=False)` downloads the archive into the data directory, verifies its checksum and extracts it into the directory of its name without the extensions ([`fetch_archive`](#fetch_archive)); `check_data()` returns `True` when the files are in place and raises `DatasetNotFoundError` otherwise, with the versions of the dataset the directory has and the way to download the one the library reads. The attribute `data_dir` is the directory of the data, the property `dirpath` that of the extracted files, and `filepath` the path to the file of the dataset as a string, `None` before the download.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `data_dir` | `str` / `Path` | `None` | Directory of the data; the directory of the library by default |

A directory that is neither a string nor a `Path` raises `SourceTypeError`.
<!-- --8<-- [end:ArchiveDataset] -->

## Frequency dictionary { #FreqDict }

``` {.python .signature}
FreqDict(*, data_dir=None)
```

<!-- --8<-- [start:FreqDict] -->
The base of a frequency dictionary of lemmas, the [`ArchiveDataset`](#ArchiveDataset) of a table: lemma, part of speech, frequency per million words, range, dispersion and number of texts. Iterating over it gives a record (`dict`) for every row; for a lookup the parts of speech of a lemma are merged into an `Entry`, the frequencies summed and the range, the dispersion and the number of texts the greatest ones. The table is read once for all the objects of a class, so making a dictionary for every text is cheap.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `data_dir` | `str` / `Path` | `None` | Directory of the dictionary; the directory of the library by default |

| Attribute | Type | Description |
| :-------- | :--- | :---------- |
| `entries` | `Mapping[str, Entry]` | Entries by lemma |
| `min_ipm` | `float` | Minimum frequency of an entry |
| `word_ipm` | `Mapping[str, float]` | Frequencies by the key a word form reaches without a part of speech, the reference of `keyness` |

| Method | Description |
| :----- | :---------- |
| `lookup(lemma)` | `Entry(lemma, pos, ipm, range, dispersion, docs)` of a lemma in any case, `None` for one out of the dictionary; `in` and `len` count the entries |
| `ipm(lemma)` | Frequency of a lemma, 0 for one out of the dictionary |
| `get_records(*, pos=None, min_ipm=None, limit=None)` | Records of a part of speech (one of `pos_tags`), with the least frequency `min_ipm`, at most `limit` |
| `get_texts(*, pos=None, min_ipm=None, limit=None)` | Lemmas of these records |

A lemma that is not a string raises `SourceTypeError`, an unknown part of speech, a frequency that is not a number and a `limit` that is not a non-negative integer `ParameterError`, and reading a dictionary that is not downloaded `DatasetNotFoundError`.
<!-- --8<-- [end:FreqDict] -->

=== "Code"

    ``` python
    from pathlib import Path
    from tempfile import mkdtemp

    from anyts.datasets.freq_dict import FreqDict


    class Words(FreqDict):
        name = "words"
        archive = "words_v1.tar.xz"
        filename = "words.tsv"
        pos_tags = ("NOUN", "VERB")


    words = Words(data_dir=mkdtemp())
    words.dirpath.mkdir()
    _ = Path(words.dirpath, words.filename).write_text(
        "lemma\tpos\tipm\trange\tdispersion\tdocs\n"
        "run\tVERB\t310.5\t100\t97\t5120\n"
        "run\tNOUN\t45.25\t98\t91\t2017\n"
        "cat\tNOUN\t46.6\t99\t90\t1318\n",
        encoding="utf-8",
    )
    words.lookup("Run")
    words.ipm("cat"), words.ipm("ran")
    list(words.get_texts(pos="NOUN"))
    ```

=== "Result"

    ```
    Entry(lemma='run', pos=('VERB', 'NOUN'), ipm=355.75, range=100, dispersion=97, docs=5120)
    (46.6, 0.0)
    ['run', 'cat']
    ```

## Collection of literature { #Literature }

``` {.python .signature}
Literature(*, data_dir=None)
```

<!-- --8<-- [start:Literature] -->
The base of a collection of literary works, an [`ArchiveDataset`](#ArchiveDataset) whose directory has the list of the works, `metadata.tsv`, and the text of every work in its file; `filepath` is that directory. Iterating over it gives the records in the order of the list, a text read when its record is reached; a record is a `dict` with the keys `id`, `genre`, `author`, `title`, `year_from`, `year_to`, `country`, `text` and `file`. The attributes `genres` and `authors` are the genres and the names of the authors by the names of their folders.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `data_dir` | `str` / `Path` | `None` | Directory of the data; the directory of the library by default |

`get_records` and `get_texts` give the records and the texts alone, filtered by keyword: `genre` - one of `genres`; `author` - words of the name, such as the surname alone, or the name with initials; `title` and `country` - a substring, regardless of case, accents and punctuation; `year_from` and `year_to` - bounds of the years of the first publication; `min_len` and `max_len` - bounds of the length of the text in characters; `limit` - the number of records. An unknown genre and a filter of a wrong type or with its bounds in the wrong order raise `ParameterError`, and reading a collection that is not downloaded `DatasetNotFoundError`.
<!-- --8<-- [end:Literature] -->

## Fetching an archive { #fetch_archive }

<!-- --8<-- [start:fetch_archive] -->
``` {.python .signature}
fetch_archive(url, filepath, checksum, missing, *, force=False, user_agent='anyTS', messages=None)
```

Downloads the archive of a dataset, verifies it and extracts the files, unless `missing` says they are all in place and `force` is off; an archive left next to them is then only removed. The SHA-256 checksum may be in upper or lower case; an archive that fails it is removed and downloaded again once. The files are extracted aside, next to the archive, and replace the directory of the dataset (or a link in its place) only once complete, the earlier directory removed only once they are in place: an interrupted extraction or a failed replacement leaves the earlier files intact, and concurrent calls do not share partial files. The archive is removed once the files are in place. The name of the archive needs an extension, since the directory is named after the archive without it.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `url` | `str` | - | Address of the archive |
| `filepath` | `str` / `Path` | - | Path to the archive; the files are extracted into its directory, under the name of the archive without its extensions |
| `checksum` | `str` | - | SHA-256 checksum of the archive |
| `missing` | `bool` | - | Whether the extracted files are missing |
| `force` | `bool` | `False` | Download and extract the archive even if the files are in place |
| `user_agent` | `str` | `USER_AGENT` | User-Agent header of the request, the name of the library |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A name of the archive without an extension raises `ParameterError` before the download, an archive that cannot be downloaded or fails the checksum twice `DownloadError`, an archive that cannot be extracted or files that cannot replace the directory of the dataset `DataFileError`, and a path of the archive that is neither a string nor a `Path` `SourceTypeError`.
<!-- --8<-- [end:fetch_archive] -->

## Downloading a file { #download_file }

<!-- --8<-- [start:download_file] -->
``` {.python .signature}
download_file(url, dirpath, *, filename=None, force=False, user_agent='anyTS', messages=None)
```

Downloads a file into a directory and returns its path, or an empty string if the file is already there and `force` is off. The name of the file is the decoded last part of the path of the address; an address without one needs `filename`. The file is written under a temporary name and renamed once complete: a broken, interrupted or cut download (shorter than the announced length) leaves no partial file, and concurrent downloads do not share partial files. Every attempt waits for the server for at most `DOWNLOAD_TIMEOUT` (60) seconds.

A download that fails for a temporary reason is tried again, twice at most, after 1 and then 4 seconds (`DOWNLOAD_PAUSES`), with a warning in the log. The temporary reasons are the statuses 429, 500, 502, 503 and 504, a broken or refused connection, a timeout and a cut file. Any other error, such as the status 404, a certificate that is not valid or no network, is raised at once.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `url` | `str` | - | Address of the file |
| `dirpath` | `str` / `Path` | - | Directory for the downloaded file |
| `filename` | `str` | `None` | Name of the downloaded file; the last part of the address by default |
| `force` | `bool` | `False` | Download the file even if it is already there |
| `user_agent` | `str` | `USER_AGENT` | User-Agent header of the request, the name of the library |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A directory that cannot be created, an address without a name of a file and no `filename`, a name that is not a plain name of a file, such as one with a drive or a separator, and a broken, interrupted or cut download raise `DownloadError`, and a directory that is neither a string nor a `Path` `SourceTypeError`.
<!-- --8<-- [end:download_file] -->

A language library passes its own name as `user_agent`.

## Extracting an archive { #extract_archive }

<!-- --8<-- [start:extract_archive] -->
``` {.python .signature}
extract_archive(archive_file, *, extract_dir=None, messages=None)
```

Extracts a ZIP or TAR archive and returns the directory with the files. Paths leading outside the directory (absolute, with a drive or a network share, or with `..`) and links are refused before anything is written, on any version of Python. The archive is extracted aside and put in place once complete: a single root directory takes the name of the archive without its extensions (`corpus_v1.tar.xz` - `corpus_v1`), replacing an earlier extraction; otherwise the files go into the directory, replacing those of the same names and keeping the others. A file in the place of a directory or the other way round, or in the place of the archive itself, is refused before anything is replaced.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `archive_file` | `str` / `Path` | - | Path to the archive |
| `extract_dir` | `str` / `Path` | `None` | Directory for the extracted files; the directory of the archive by default |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A refused path, link or file, a missing file, a file that is not an archive, a corrupted or empty archive, a directory that cannot be created and files that cannot be replaced raise `DataFileError`, and a path that is neither a string nor a `Path` `SourceTypeError`.
<!-- --8<-- [end:extract_archive] -->

## Checksum of a file { #sha256 }

<!-- --8<-- [start:sha256] -->
``` {.python .signature}
sha256(path)
```

Computes the SHA-256 checksum of a file as a hexadecimal string in lower case; a missing file gives an empty string.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `path` | `str` / `Path` | - | Path to the file |

A path that is neither a string nor a `Path` raises `SourceTypeError`.
<!-- --8<-- [end:sha256] -->

## Other versions of a dataset { #other_versions }

<!-- --8<-- [start:other_versions] -->
``` {.python .signature}
other_versions(data_dir, name, version, filename, *, messages=None)
```

Returns the names of the directories `<name>_v<N>` of the data directory that hold the file of the dataset, `N` a number other than `version`, in the order of the versions: a library names them in its message when the dataset of its version is not found. A directory without the file or with a suffix that is not a number is left out, and a missing data directory gives an empty list.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `data_dir` | `str` / `Path` | - | Directory of the data |
| `name` | `str` | - | Name of the dataset |
| `version` | `int` | - | Version of the dataset that the library reads |
| `filename` | `str` | - | Name of the file of the dataset in its directory |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A directory that is neither a string nor a `Path` raises `SourceTypeError`.
<!-- --8<-- [end:other_versions] -->

## Conversion into a path { #to_path }

<!-- --8<-- [start:to_path] -->
``` {.python .signature}
to_path(path, *, messages=None)
```

Converts a string or a `Path` into a `Path`, expanding a leading `~`, alone or before a separator, into the home directory.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `path` | `str` / `Path` | - | Path as a string or a Path |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

Any other value raises `SourceTypeError`.
<!-- --8<-- [end:to_path] -->

## Filters of the records

<!-- --8<-- [start:check_limit] -->
``` {.python .signature}
check_limit(limit, *, messages=None)
```

Checks the number of records to take: `None` or a non-negative integer.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `limit` | `int` | - | Number of records; `None` - no limit |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

Any other value raises `ParameterError`.
<!-- --8<-- [end:check_limit] -->

<!-- --8<-- [start:length_filters] -->
``` {.python .signature}
length_filters(min_len, max_len, *, messages=None)
```

Returns the predicates that keep the records whose field `text` is at least `min_len` and at most `max_len` characters long.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `min_len` | `int` | - | Minimum length of the text in characters; `None` - no bound |
| `max_len` | `int` | - | Maximum length of the text in characters; `None` - no bound |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A bound that is not an integer or is below one, or a minimum greater than the maximum, raises `ParameterError`.
<!-- --8<-- [end:length_filters] -->

<!-- --8<-- [start:year_filters] -->
``` {.python .signature}
year_filters(year_from, year_to, *, messages=None)
```

Returns the predicates that keep the records whose field `year_from` is at least `year_from` and whose field `year_to` is at most `year_to`; a record without a year (`None`) passes no bound.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `year_from` | `int` | - | Earliest year; `None` - no bound |
| `year_to` | `int` | - | Latest year; `None` - no bound |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

A year that is not an integer, or an earliest year greater than the latest one, raises `ParameterError`.
<!-- --8<-- [end:year_filters] -->

``` {.python .signature}
substring_filter(field, value, *, fold=fold_diacritics, messages=None)
```

<!-- --8<-- [start:substring_filter] -->
Returns the predicate that keeps the records whose field holds the substring `value`. Both are folded by `fold`, so the differences of case and diacritics a language ignores do not count; with any `fold`, every punctuation mark is a space and the runs of spaces one: `De tal palo tal astilla` finds `De tal palo, tal astilla`. The substring is plain text, not a regular expression; a field that is not a string does not match. A value that is not a string raises `ParameterError`, and a `fold` that cannot be called `SourceTypeError`.
<!-- --8<-- [end:substring_filter] -->

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `field` | `str` | - | Name of the field of a record |
| `value` | `str` | - | Substring to look for |
| `fold` | `Callable` | `fold_diacritics` | Folding of a string before the comparison |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

``` {.python .signature}
name_filter(field, value, *, fold=fold_diacritics, skip_middle=True, messages=None)
```

<!-- --8<-- [start:name_filter] -->
Returns the predicate that keeps the records whose field names the person `value`: the field holds it as whole words, folded by `fold`, or every word of `value` is a word of the field of its own in any order, an initial or an abbreviation with a dot (`Вяч.`) matching a capitalized word that starts with it, and at least one word of `value` that is not an initial is a word of the field. With `skip_middle`, a word of `value` may be absent from the field when it is an initial after a matched initial or a full word between two matched words, as a patronymic or a second name, and every capitalized word of the field is matched. An initial of the field is a capital letter, not the conjunction `y` or `и`, and stands for a word of `value` only when no capitalized word of the field longer than a letter is left unmatched. So `Лев Толстой`, `Л. Толстой`, `Толстой Лев`, `Л. Н. Толстой` and `Лев Николаевич Толстой` find one another, and `Federico García Lorca` finds `Federico Lorca`, while `Pedro Bermúdez` does not find `Pedro B. Palacios`, `Г. Иванов` does not find `Вячеслав Иванов`, `А. К. Толстой` does not find `Алексей Николаевич Толстой`, `Лев Толстой` does not find `Алексей Толстой`, `Р. Рождественский` does not find `Всеволод Рождественский`, `Lope de Vega` does not find `Antonio López de Vega`, and `Маршак` does not find `М. Пришвин`. The errors are those of `substring_filter`.
<!-- --8<-- [end:name_filter] -->

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `field` | `str` | - | Name of the field of a record |
| `value` | `str` | - | Name or a part of it |
| `fold` | `Callable` | `fold_diacritics` | Folding of a string before the comparison |
| `skip_middle` | `bool` | `True` | Let a patronymic or a second name of `value` be absent from the field |
| `messages` | `dict[str, str]` | `None` | Messages of the errors by key, in place of those of the library |

<!-- --8<-- [start:fold_diacritics] -->
``` {.python .signature}
fold_diacritics(value)
```

Lower-cases a string (`str.casefold`), decomposes it (NFD) and drops the combining marks, so `Galdós` and `galdos` are the same. A letter that Unicode decomposes into a base letter and a mark is folded too (`й` gives `и`); a language where such a letter is a letter of its own passes another `fold`.

| Parameter | Type | Default | Description |
| :-------- | :--- | :------ | :---------- |
| `value` | `str` | - | String |
<!-- --8<-- [end:fold_diacritics] -->

=== "Code"

    ``` python
    from anyts.datasets import fold_diacritics, length_filters, name_filter, substring_filter

    records = [
        {"author": "Benito Pérez Galdós", "text": "A long text of the novel"},
        {"author": "Rubén Darío", "text": "A poem"},
    ]
    filters = [substring_filter("author", "galdos"), *length_filters(10, None)]
    [record["author"] for record in records if all(f(record) for f in filters)]
    [record["author"] for record in records if name_filter("author", "R. Darío")(record)]
    fold_diacritics("Pérez Galdós")
    ```

=== "Result"

    ```
    ['Benito Pérez Galdós']
    ['Rubén Darío']
    'perez galdos'
    ```

## For library developers { #hooks }

<details class="library-hooks" markdown>
<summary>Language hooks of a subclass</summary>

<!-- --8<-- [start:Dataset-hooks] -->
The class attributes `repr_name` and `name_key` are the name of the class in `repr` and the key of the name in `info`; a subclass overrides them.
<!-- --8<-- [end:Dataset-hooks] -->

In the core `repr_name` is `"Dataset"` and `name_key` is `"name"`.

<!-- --8<-- [start:ArchiveDataset-hooks] -->
A subclass of `ArchiveDataset` describes its archive and reads the files (`__iter__`, `get_records` and `get_texts`):

| Hook | Kind | Description |
| :--- | :--- | :---------- |
| `name`, `meta` | class attribute | Name of the dataset and the reference information about it |
| `url`, `archive`, `checksum` | class attribute | Address, name and SHA-256 checksum of the archive; the archive of a dataset with versions is `<name>_v<N>` with an extension |
| `filename` | class attribute | Name of the file of the dataset in its directory; empty by default, for a dataset of many files, whose `filepath` is the directory |
| `dirpath` | property | Directory the files are read from, that of the extracted archive by default; a library returns another one for the files its earlier version left there |
| `is_complete()` | method | Whether the files are in place: the file `filename` of `dirpath` by default |
| `default_dir` | class attribute | Directory of the data by default; without it `data_dir` must be given |
| `command` | class attribute | Command that downloads the dataset into the default directory, for the message of `DatasetNotFoundError`; none by default |
| `user_agent` | class attribute | User-Agent header of the request, the name of the library |
| `messages` | class attribute | Messages of the errors by key; `MESSAGES` by default |
<!-- --8<-- [end:ArchiveDataset-hooks] -->

<!-- --8<-- [start:FreqDict-hooks] -->
Besides those of `ArchiveDataset`, a subclass of `FreqDict` sets:

| Hook | Kind | Description |
| :--- | :--- | :---------- |
| `pos_tags` | class attribute | Parts of speech of the table |
| `fold(lemma)` | class method | Folding of a lemma for its lookup; `fold_form` of `anyts.utils` by default |
| `word_key(lemma, pos)` | class method | Key of `word_ipm` for a row: the lemma by default, or the key a form reaches without a part of speech, for a table that keeps the form of a proper noun |
<!-- --8<-- [end:FreqDict-hooks] -->

<!-- --8<-- [start:Literature-hooks] -->
Besides those of `ArchiveDataset`, a subclass of `Literature` sets the class attributes `genres`, `authors` and `skip_middle_names`, whether a second name of the author asked for may be absent from the record (`skip_middle` of `name_filter`), as it is by default. The list of the works is a UTF-8 table with a heading, separated by tabs: `file`, the path of the text in the directory, `genre`, `author`, `title`, `year_from`, `year_to` and `country`.
<!-- --8<-- [end:Literature-hooks] -->

</details>
