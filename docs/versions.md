# Versions and compatibility

From 1.0 anyTS follows [semantic versioning](https://semver.org/): what a version promises depends on who uses the part of the API.

## API for users

The statistics, the corpus measures, the extractors, the plots and the highlighting, the document model, the datasets, the exceptions, the command line and the report: what a script or a notebook calls. The document model is the functions of `anyts.document` and the `Document` of anySeg, whose Python API changes only by addition. A minor or a patch version does not break:

- the public names: a name documented here without a leading underscore, defined in its module or re-exported as `X as X`;
- the parameters: the data are passed by position and the options by name, so a new option comes with a default;
- the values of the options that name something: a measure, a preset, a variant, a kind of parts;
- the keys of the statistics, the columns of the tables and the keys and fields of the labels of the plots;
- the records of the command in JSON and its columns in CSV;
- the class of the exception a call raises.

The fields of a result (`Keyword`, `ZetaScore`, `Highlight`) are added at the end; unpacking a result by position is not covered. The numbers of a statistic may change in a minor version, with a better segmentation, a corrected rule or a new version of a dependency; the release notes say which. The supported Python versions and the bounds of the dependencies change only in a minor version, except that a patch may admit a new version of a dependency that leaves the numbers of the core as they are.

Not covered: the names of the data parameters; the texts of the descriptions, of the bands, of the messages and of the help; the table format of the command; the HTML of the report but the documented classes of the highlighting; the order of the records of a dataset; the type annotations; an exception for input that gave a meaningless number. The constants are read-only: changing one is not supported.

## Deprecation

A public name or option of the API for users that is renamed or removed in 1.x keeps working until 2.0 with a `FutureWarning`, and the release notes name what replaces it.

## API for language libraries

The hooks of the classes, the input of a language (`anyts.language`), the utilities (`anyts.utils`), the checks of its tests (`anyts.testing`), the helpers of the datasets, of the highlighting and of the tree, the sets of the features of the windows (`REDUNDANT_FEATURES`, `WINDOW_UNSTABLE_DIVERSITY`), and the keys of the messages and of the texts of the command line and the report are made for language libraries. They may change in a minor version, with a note in the release notes, and a library pins the core to its minor version (`anyts>=1.2,<1.3`). Within that, the core keeps them compatible where it can:

- the core calls a hook by position only, so a library names its arguments as it likes; a hook gets no new argument, and new context comes through a new hook with a default or a public attribute;
- a key of the messages the core no longer reads stays accepted in the messages of a library (`RETIRED_MESSAGES`), so its translation does not fail.
