# {py:mod}`chartbook.agents`

```{py:module} chartbook.agents
```

```{autodoc2-docstring} chartbook.agents
:allowtitles:
```

## Module Contents

### Classes

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`Found <chartbook.agents.Found>`
  - ```{autodoc2-docstring} chartbook.agents.Found
    :summary:
    ```
````

### Functions

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`body <chartbook.agents.body>`
  - ```{autodoc2-docstring} chartbook.agents.body
    :summary:
    ```
* - {py:obj}`notice <chartbook.agents.notice>`
  - ```{autodoc2-docstring} chartbook.agents.notice
    :summary:
    ```
* - {py:obj}`project_folder <chartbook.agents.project_folder>`
  - ```{autodoc2-docstring} chartbook.agents.project_folder
    :summary:
    ```
* - {py:obj}`read <chartbook.agents.read>`
  - ```{autodoc2-docstring} chartbook.agents.read
    :summary:
    ```
* - {py:obj}`same <chartbook.agents.same>`
  - ```{autodoc2-docstring} chartbook.agents.same
    :summary:
    ```
* - {py:obj}`section <chartbook.agents.section>`
  - ```{autodoc2-docstring} chartbook.agents.section
    :summary:
    ```
* - {py:obj}`stale <chartbook.agents.stale>`
  - ```{autodoc2-docstring} chartbook.agents.stale
    :summary:
    ```
* - {py:obj}`standing <chartbook.agents.standing>`
  - ```{autodoc2-docstring} chartbook.agents.standing
    :summary:
    ```
* - {py:obj}`write <chartbook.agents.write>`
  - ```{autodoc2-docstring} chartbook.agents.write
    :summary:
    ```
* - {py:obj}`written <chartbook.agents.written>`
  - ```{autodoc2-docstring} chartbook.agents.written
    :summary:
    ```
````

### Data

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`END <chartbook.agents.END>`
  - ```{autodoc2-docstring} chartbook.agents.END
    :summary:
    ```
* - {py:obj}`FILE <chartbook.agents.FILE>`
  - ```{autodoc2-docstring} chartbook.agents.FILE
    :summary:
    ```
* - {py:obj}`START <chartbook.agents.START>`
  - ```{autodoc2-docstring} chartbook.agents.START
    :summary:
    ```
````

### API

````{py:data} END
:canonical: chartbook.agents.END
:value: >
   '<!-- chartbook:end'

```{autodoc2-docstring} chartbook.agents.END
```

````

````{py:data} FILE
:canonical: chartbook.agents.FILE
:value: >
   'AGENTS.md'

```{autodoc2-docstring} chartbook.agents.FILE
```

````

`````{py:class} Found
:canonical: chartbook.agents.Found

```{autodoc2-docstring} chartbook.agents.Found
```

````{py:attribute} after
:canonical: chartbook.agents.Found.after
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.agents.Found.after
```

````

````{py:attribute} before
:canonical: chartbook.agents.Found.before
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.agents.Found.before
```

````

````{py:attribute} bom
:canonical: chartbook.agents.Found.bom
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.agents.Found.bom
```

````

````{py:attribute} digest
:canonical: chartbook.agents.Found.digest
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.agents.Found.digest
```

````

````{py:attribute} first
:canonical: chartbook.agents.Found.first
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.agents.Found.first
```

````

````{py:attribute} hashed
:canonical: chartbook.agents.Found.hashed
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.agents.Found.hashed
```

````

````{py:attribute} last
:canonical: chartbook.agents.Found.last
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.agents.Found.last
```

````

````{py:attribute} newline
:canonical: chartbook.agents.Found.newline
:type: str
:value: >
   '\n'

```{autodoc2-docstring} chartbook.agents.Found.newline
```

````

````{py:attribute} own
:canonical: chartbook.agents.Found.own
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.agents.Found.own
```

````

````{py:attribute} untouched
:canonical: chartbook.agents.Found.untouched
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.agents.Found.untouched
```

````

````{py:attribute} version
:canonical: chartbook.agents.Found.version
:type: typing.Optional[str]
:value: >
   None

```{autodoc2-docstring} chartbook.agents.Found.version
```

````

`````

````{py:exception} Malformed()
:canonical: chartbook.agents.Malformed

Bases: {py:obj}`ValueError`

```{autodoc2-docstring} chartbook.agents.Malformed
```

```{rubric} Initialization
```

```{autodoc2-docstring} chartbook.agents.Malformed.__init__
```

````

````{py:exception} NotWritten()
:canonical: chartbook.agents.NotWritten

Bases: {py:obj}`OSError`

```{autodoc2-docstring} chartbook.agents.NotWritten
```

```{rubric} Initialization
```

```{autodoc2-docstring} chartbook.agents.NotWritten.__init__
```

````

````{py:data} START
:canonical: chartbook.agents.START
:value: >
   '<!-- chartbook:start'

```{autodoc2-docstring} chartbook.agents.START
```

````

````{py:exception} Unclosed()
:canonical: chartbook.agents.Unclosed

Bases: {py:obj}`chartbook.agents.Malformed`

```{autodoc2-docstring} chartbook.agents.Unclosed
```

```{rubric} Initialization
```

```{autodoc2-docstring} chartbook.agents.Unclosed.__init__
```

````

````{py:function} body() -> str
:canonical: chartbook.agents.body

```{autodoc2-docstring} chartbook.agents.body
```
````

````{py:function} notice(file: pathlib.Path, version: str) -> str
:canonical: chartbook.agents.notice

```{autodoc2-docstring} chartbook.agents.notice
```
````

````{py:function} project_folder(start: typing.Optional[pathlib.Path | str] = None) -> typing.Optional[pathlib.Path]
:canonical: chartbook.agents.project_folder

```{autodoc2-docstring} chartbook.agents.project_folder
```
````

````{py:function} read(text: str) -> chartbook.agents.Found
:canonical: chartbook.agents.read

```{autodoc2-docstring} chartbook.agents.read
```
````

````{py:function} same(found: chartbook.agents.Found, version: str = __version__) -> bool
:canonical: chartbook.agents.same

```{autodoc2-docstring} chartbook.agents.same
```
````

````{py:function} section(version: str = __version__, text: typing.Optional[str] = None) -> str
:canonical: chartbook.agents.section

```{autodoc2-docstring} chartbook.agents.section
```
````

````{py:function} stale(start: typing.Optional[pathlib.Path | str] = None) -> typing.Optional[tuple[pathlib.Path, str]]
:canonical: chartbook.agents.stale

```{autodoc2-docstring} chartbook.agents.stale
```
````

````{py:function} standing(found: chartbook.agents.Found) -> str
:canonical: chartbook.agents.standing

```{autodoc2-docstring} chartbook.agents.standing
```
````

````{py:function} write(file: pathlib.Path, text: str, *, was: typing.Optional[bytes]) -> None
:canonical: chartbook.agents.write

```{autodoc2-docstring} chartbook.agents.write
```
````

````{py:function} written(found: chartbook.agents.Found, version: str = __version__) -> str
:canonical: chartbook.agents.written

```{autodoc2-docstring} chartbook.agents.written
```
````
