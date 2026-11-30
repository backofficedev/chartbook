# {py:mod}`chartbook.missing`

```{py:module} chartbook.missing
```

```{autodoc2-docstring} chartbook.missing
:allowtitles:
```

## Module Contents

### Classes

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`Listing <chartbook.missing.Listing>`
  - ```{autodoc2-docstring} chartbook.missing.Listing
    :summary:
    ```
* - {py:obj}`Wanted <chartbook.missing.Wanted>`
  - ```{autodoc2-docstring} chartbook.missing.Wanted
    :summary:
    ```
````

### Functions

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`after_pin <chartbook.missing.after_pin>`
  - ```{autodoc2-docstring} chartbook.missing.after_pin
    :summary:
    ```
* - {py:obj}`find <chartbook.missing.find>`
  - ```{autodoc2-docstring} chartbook.missing.find
    :summary:
    ```
* - {py:obj}`said <chartbook.missing.said>`
  - ```{autodoc2-docstring} chartbook.missing.said
    :summary:
    ```
* - {py:obj}`typed <chartbook.missing.typed>`
  - ```{autodoc2-docstring} chartbook.missing.typed
    :summary:
    ```
````

### Data

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`DEEPEST <chartbook.missing.DEEPEST>`
  - ```{autodoc2-docstring} chartbook.missing.DEEPEST
    :summary:
    ```
* - {py:obj}`MOST_MANIFESTS <chartbook.missing.MOST_MANIFESTS>`
  - ```{autodoc2-docstring} chartbook.missing.MOST_MANIFESTS
    :summary:
    ```
* - {py:obj}`NOT_AT_THE_TOP <chartbook.missing.NOT_AT_THE_TOP>`
  - ```{autodoc2-docstring} chartbook.missing.NOT_AT_THE_TOP
    :summary:
    ```
* - {py:obj}`NOT_TEXT <chartbook.missing.NOT_TEXT>`
  - ```{autodoc2-docstring} chartbook.missing.NOT_TEXT
    :summary:
    ```
* - {py:obj}`SLOWEST_FETCH <chartbook.missing.SLOWEST_FETCH>`
  - ```{autodoc2-docstring} chartbook.missing.SLOWEST_FETCH
    :summary:
    ```
````

### API

````{py:data} DEEPEST
:canonical: chartbook.missing.DEEPEST
:value: >
   64

```{autodoc2-docstring} chartbook.missing.DEEPEST
```

````

`````{py:class} Listing
:canonical: chartbook.missing.Listing

```{autodoc2-docstring} chartbook.missing.Listing
```

````{py:attribute} directory
:canonical: chartbook.missing.Listing.directory
:type: pathlib.Path
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Listing.directory
```

````

````{py:attribute} keys
:canonical: chartbook.missing.Listing.keys
:type: set
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.missing.Listing.keys
```

````

````{py:attribute} root
:canonical: chartbook.missing.Listing.root
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Listing.root
```

````

````{py:attribute} stores
:canonical: chartbook.missing.Listing.stores
:type: list[str]
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.missing.Listing.stores
```

````

````{py:attribute} top
:canonical: chartbook.missing.Listing.top
:type: typing.Optional[pathlib.Path]
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Listing.top
```

````

````{py:attribute} wanted
:canonical: chartbook.missing.Listing.wanted
:type: list[chartbook.missing.Wanted]
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.missing.Listing.wanted
```

````

`````

````{py:data} MOST_MANIFESTS
:canonical: chartbook.missing.MOST_MANIFESTS
:value: >
   200

```{autodoc2-docstring} chartbook.missing.MOST_MANIFESTS
```

````

````{py:data} NOT_AT_THE_TOP
:canonical: chartbook.missing.NOT_AT_THE_TOP
:value: >
   'if it is not at the top of its repository, give its folder there to `--project-dir`'

```{autodoc2-docstring} chartbook.missing.NOT_AT_THE_TOP
```

````

````{py:data} NOT_TEXT
:canonical: chartbook.missing.NOT_TEXT
:value: >
   'ITS-NAME-HOLDS-A-SIGN-A-SHELL-READS'

```{autodoc2-docstring} chartbook.missing.NOT_TEXT
```

````

````{py:exception} NoOrder(root: str, said: str)
:canonical: chartbook.missing.NoOrder

Bases: {py:obj}`Exception`

```{autodoc2-docstring} chartbook.missing.NoOrder
```

```{rubric} Initialization
```

```{autodoc2-docstring} chartbook.missing.NoOrder.__init__
```

````

````{py:data} SLOWEST_FETCH
:canonical: chartbook.missing.SLOWEST_FETCH
:value: >
   None

```{autodoc2-docstring} chartbook.missing.SLOWEST_FETCH
```

````

`````{py:class} Wanted
:canonical: chartbook.missing.Wanted

```{autodoc2-docstring} chartbook.missing.Wanted
```

````{py:attribute} absent
:canonical: chartbook.missing.Wanted.absent
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.absent
```

````

````{py:attribute} builds
:canonical: chartbook.missing.Wanted.builds
:type: bool
:value: >
   True

```{autodoc2-docstring} chartbook.missing.Wanted.builds
```

````

````{py:attribute} built
:canonical: chartbook.missing.Wanted.built
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.built
```

````

````{py:attribute} by_path
:canonical: chartbook.missing.Wanted.by_path
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.by_path
```

````

````{py:attribute} clone
:canonical: chartbook.missing.Wanted.clone
:type: typing.Optional[pathlib.Path]
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Wanted.clone
```

````

````{py:attribute} commit
:canonical: chartbook.missing.Wanted.commit
:type: typing.Optional[str]
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Wanted.commit
```

````

````{py:attribute} expected
:canonical: chartbook.missing.Wanted.expected
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.missing.Wanted.expected
```

````

````{py:attribute} folder
:canonical: chartbook.missing.Wanted.folder
:type: typing.Optional[pathlib.Path]
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Wanted.folder
```

````

````{py:attribute} given
:canonical: chartbook.missing.Wanted.given
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.given
```

````

````{py:attribute} lacks
:canonical: chartbook.missing.Wanted.lacks
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.lacks
```

````

````{py:attribute} not_trusted
:canonical: chartbook.missing.Wanted.not_trusted
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.missing.Wanted.not_trusted
```

````

````{py:attribute} on_commit
:canonical: chartbook.missing.Wanted.on_commit
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.on_commit
```

````

````{py:attribute} pipeline
:canonical: chartbook.missing.Wanted.pipeline
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Wanted.pipeline
```

````

````{py:attribute} placed
:canonical: chartbook.missing.Wanted.placed
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.placed
```

````

````{py:attribute} read_at
:canonical: chartbook.missing.Wanted.read_at
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.missing.Wanted.read_at
```

````

````{py:attribute} reads
:canonical: chartbook.missing.Wanted.reads
:type: list[int]
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.missing.Wanted.reads
```

````

````{py:attribute} repository
:canonical: chartbook.missing.Wanted.repository
:type: typing.Optional[str]
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Wanted.repository
```

````

````{py:attribute} shallow
:canonical: chartbook.missing.Wanted.shallow
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.missing.Wanted.shallow
```

````

````{py:attribute} subdirectory
:canonical: chartbook.missing.Wanted.subdirectory
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.missing.Wanted.subdirectory
```

````

````{py:attribute} top
:canonical: chartbook.missing.Wanted.top
:type: typing.Optional[pathlib.Path]
:value: >
   None

```{autodoc2-docstring} chartbook.missing.Wanted.top
```

````

````{py:attribute} trust
:canonical: chartbook.missing.Wanted.trust
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.missing.Wanted.trust
```

````

````{py:attribute} unknown
:canonical: chartbook.missing.Wanted.unknown
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.missing.Wanted.unknown
```

````

`````

````{py:function} after_pin(project_dir: typing.Union[str, pathlib.Path], pins: chartbook.lock.PinReport, store: typing.Optional[chartbook.store.Store] = None, git_cache: typing.Optional[chartbook.gitcache.GitCache] = None, echo: typing.Callable[[str], None] = lambda line: None) -> typing.Optional[chartbook.missing.Listing]
:canonical: chartbook.missing.after_pin

```{autodoc2-docstring} chartbook.missing.after_pin
```
````

````{py:function} find(project_dir: typing.Union[str, pathlib.Path] = '.', store: typing.Optional[chartbook.store.Store] = None, git_cache: typing.Optional[chartbook.gitcache.GitCache] = None, only: typing.Optional[typing.Iterable[str]] = None, echo: typing.Callable[[str], None] = lambda line: None) -> chartbook.missing.Listing
:canonical: chartbook.missing.find

```{autodoc2-docstring} chartbook.missing.find
```
````

````{py:function} said(listing: chartbook.missing.Listing, again: str = 'chartbook run', done: str = 'built', here: typing.Optional[typing.Union[str, pathlib.Path]] = None, windows: typing.Optional[bool] = None) -> list[str]
:canonical: chartbook.missing.said

```{autodoc2-docstring} chartbook.missing.said
```
````

````{py:function} typed(words: typing.Iterable[typing.Union[str, pathlib.Path]], windows: typing.Optional[bool] = None) -> str
:canonical: chartbook.missing.typed

```{autodoc2-docstring} chartbook.missing.typed
```
````
