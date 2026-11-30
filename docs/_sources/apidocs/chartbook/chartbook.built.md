# {py:mod}`chartbook.built`

```{py:module} chartbook.built
```

```{autodoc2-docstring} chartbook.built
:allowtitles:
```

## Module Contents

### Classes

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`Building <chartbook.built.Building>`
  - ```{autodoc2-docstring} chartbook.built.Building
    :summary:
    ```
````

### Functions

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`began <chartbook.built.began>`
  - ```{autodoc2-docstring} chartbook.built.began
    :summary:
    ```
* - {py:obj}`built_files <chartbook.built.built_files>`
  - ```{autodoc2-docstring} chartbook.built.built_files
    :summary:
    ```
* - {py:obj}`check <chartbook.built.check>`
  - ```{autodoc2-docstring} chartbook.built.check
    :summary:
    ```
* - {py:obj}`finished <chartbook.built.finished>`
  - ```{autodoc2-docstring} chartbook.built.finished
    :summary:
    ```
* - {py:obj}`folder <chartbook.built.folder>`
  - ```{autodoc2-docstring} chartbook.built.folder
    :summary:
    ```
* - {py:obj}`held <chartbook.built.held>`
  - ```{autodoc2-docstring} chartbook.built.held
    :summary:
    ```
* - {py:obj}`never_started <chartbook.built.never_started>`
  - ```{autodoc2-docstring} chartbook.built.never_started
    :summary:
    ```
* - {py:obj}`note_manifest_written <chartbook.built.note_manifest_written>`
  - ```{autodoc2-docstring} chartbook.built.note_manifest_written
    :summary:
    ```
* - {py:obj}`note_path <chartbook.built.note_path>`
  - ```{autodoc2-docstring} chartbook.built.note_path
    :summary:
    ```
* - {py:obj}`pipeline_of <chartbook.built.pipeline_of>`
  - ```{autodoc2-docstring} chartbook.built.pipeline_of
    :summary:
    ```
* - {py:obj}`read <chartbook.built.read>`
  - ```{autodoc2-docstring} chartbook.built.read
    :summary:
    ```
* - {py:obj}`said <chartbook.built.said>`
  - ```{autodoc2-docstring} chartbook.built.said
    :summary:
    ```
* - {py:obj}`source_files <chartbook.built.source_files>`
  - ```{autodoc2-docstring} chartbook.built.source_files
    :summary:
    ```
* - {py:obj}`would_hold <chartbook.built.would_hold>`
  - ```{autodoc2-docstring} chartbook.built.would_hold
    :summary:
    ```
````

### Data

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`AS_IS <chartbook.built.AS_IS>`
  - ```{autodoc2-docstring} chartbook.built.AS_IS
    :summary:
    ```
* - {py:obj}`FOLDER <chartbook.built.FOLDER>`
  - ```{autodoc2-docstring} chartbook.built.FOLDER
    :summary:
    ```
* - {py:obj}`MOST_NAMED <chartbook.built.MOST_NAMED>`
  - ```{autodoc2-docstring} chartbook.built.MOST_NAMED
    :summary:
    ```
* - {py:obj}`SCHEMA <chartbook.built.SCHEMA>`
  - ```{autodoc2-docstring} chartbook.built.SCHEMA
    :summary:
    ```
````

### API

````{py:data} AS_IS
:canonical: chartbook.built.AS_IS
:value: >
   '--as-is'

```{autodoc2-docstring} chartbook.built.AS_IS
```

````

`````{py:class} Building
:canonical: chartbook.built.Building

```{autodoc2-docstring} chartbook.built.Building
```

````{py:attribute} before
:canonical: chartbook.built.Building.before
:type: typing.Optional[dict]
:value: >
   None

```{autodoc2-docstring} chartbook.built.Building.before
```

````

````{py:attribute} began_at
:canonical: chartbook.built.Building.began_at
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.built.Building.began_at
```

````

````{py:attribute} directory
:canonical: chartbook.built.Building.directory
:type: pathlib.Path
:value: >
   None

```{autodoc2-docstring} chartbook.built.Building.directory
```

````

````{py:attribute} hashed_at
:canonical: chartbook.built.Building.hashed_at
:type: int
:value: >
   None

```{autodoc2-docstring} chartbook.built.Building.hashed_at
```

````

````{py:attribute} kept
:canonical: chartbook.built.Building.kept
:type: bool
:value: >
   True

```{autodoc2-docstring} chartbook.built.Building.kept
```

````

````{py:attribute} pipeline
:canonical: chartbook.built.Building.pipeline
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.built.Building.pipeline
```

````

````{py:attribute} source
:canonical: chartbook.built.Building.source
:type: dict
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.built.Building.source
```

````

````{py:attribute} token
:canonical: chartbook.built.Building.token
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.built.Building.token
```

````

`````

````{py:data} FOLDER
:canonical: chartbook.built.FOLDER
:value: >
   'built'

```{autodoc2-docstring} chartbook.built.FOLDER
```

````

````{py:data} MOST_NAMED
:canonical: chartbook.built.MOST_NAMED
:value: >
   10

```{autodoc2-docstring} chartbook.built.MOST_NAMED
```

````

````{py:exception} NotHeld(why: str, source: tuple = (), outputs: tuple = (), detail: str = '')
:canonical: chartbook.built.NotHeld

Bases: {py:obj}`Exception`

```{autodoc2-docstring} chartbook.built.NotHeld
```

```{rubric} Initialization
```

```{autodoc2-docstring} chartbook.built.NotHeld.__init__
```

````

````{py:data} SCHEMA
:canonical: chartbook.built.SCHEMA
:value: >
   'chartbook/built/v1'

```{autodoc2-docstring} chartbook.built.SCHEMA
```

````

````{py:function} began(directory: typing.Union[str, pathlib.Path], pipeline: str) -> typing.Optional[chartbook.built.Building]
:canonical: chartbook.built.began

```{autodoc2-docstring} chartbook.built.began
```
````

````{py:function} built_files(directory: typing.Union[str, pathlib.Path]) -> dict
:canonical: chartbook.built.built_files

```{autodoc2-docstring} chartbook.built.built_files
```
````

````{py:function} check(directory: typing.Union[str, pathlib.Path], pipeline: str) -> bool
:canonical: chartbook.built.check

```{autodoc2-docstring} chartbook.built.check
```
````

````{py:function} finished(building: chartbook.built.Building) -> dict
:canonical: chartbook.built.finished

```{autodoc2-docstring} chartbook.built.finished
```
````

````{py:function} folder() -> pathlib.Path
:canonical: chartbook.built.folder

```{autodoc2-docstring} chartbook.built.folder
```
````

````{py:function} held(directory: typing.Union[str, pathlib.Path], note: dict) -> None
:canonical: chartbook.built.held

```{autodoc2-docstring} chartbook.built.held
```
````

````{py:function} never_started(building: chartbook.built.Building) -> None
:canonical: chartbook.built.never_started

```{autodoc2-docstring} chartbook.built.never_started
```
````

````{py:function} note_manifest_written(directory: typing.Union[str, pathlib.Path], before_text: str) -> None
:canonical: chartbook.built.note_manifest_written

```{autodoc2-docstring} chartbook.built.note_manifest_written
```
````

````{py:function} note_path(directory: typing.Union[str, pathlib.Path]) -> pathlib.Path
:canonical: chartbook.built.note_path

```{autodoc2-docstring} chartbook.built.note_path
```
````

````{py:function} pipeline_of(directory: typing.Union[str, pathlib.Path], otherwise: str = '') -> str
:canonical: chartbook.built.pipeline_of

```{autodoc2-docstring} chartbook.built.pipeline_of
```
````

````{py:function} read(directory: typing.Union[str, pathlib.Path]) -> typing.Optional[dict]
:canonical: chartbook.built.read

```{autodoc2-docstring} chartbook.built.read
```
````

````{py:function} said(refusal: chartbook.built.NotHeld, pipeline: str, here: str = '', with_options: str = '') -> list[str]
:canonical: chartbook.built.said

```{autodoc2-docstring} chartbook.built.said
```
````

````{py:function} source_files(directory: typing.Union[str, pathlib.Path], built: typing.Optional[dict] = None) -> typing.Optional[dict]
:canonical: chartbook.built.source_files

```{autodoc2-docstring} chartbook.built.source_files
```
````

````{py:function} would_hold(directory: typing.Union[str, pathlib.Path], pipeline: str) -> bool
:canonical: chartbook.built.would_hold

```{autodoc2-docstring} chartbook.built.would_hold
```
````
