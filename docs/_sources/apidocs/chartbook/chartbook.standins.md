# {py:mod}`chartbook.standins`

```{py:module} chartbook.standins
```

```{autodoc2-docstring} chartbook.standins
:allowtitles:
```

## Module Contents

### Classes

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`Found <chartbook.standins.Found>`
  - ```{autodoc2-docstring} chartbook.standins.Found
    :summary:
    ```
* - {py:obj}`Met <chartbook.standins.Met>`
  - ```{autodoc2-docstring} chartbook.standins.Met
    :summary:
    ```
* - {py:obj}`Unmet <chartbook.standins.Unmet>`
  - ```{autodoc2-docstring} chartbook.standins.Unmet
    :summary:
    ```
````

### Functions

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`build_said <chartbook.standins.build_said>`
  - ```{autodoc2-docstring} chartbook.standins.build_said
    :summary:
    ```
* - {py:obj}`candidates <chartbook.standins.candidates>`
  - ```{autodoc2-docstring} chartbook.standins.candidates
    :summary:
    ```
* - {py:obj}`compare <chartbook.standins.compare>`
  - ```{autodoc2-docstring} chartbook.standins.compare
    :summary:
    ```
* - {py:obj}`find <chartbook.standins.find>`
  - ```{autodoc2-docstring} chartbook.standins.find
    :summary:
    ```
* - {py:obj}`reads_here <chartbook.standins.reads_here>`
  - ```{autodoc2-docstring} chartbook.standins.reads_here
    :summary:
    ```
* - {py:obj}`rows_compared <chartbook.standins.rows_compared>`
  - ```{autodoc2-docstring} chartbook.standins.rows_compared
    :summary:
    ```
* - {py:obj}`said <chartbook.standins.said>`
  - ```{autodoc2-docstring} chartbook.standins.said
    :summary:
    ```
* - {py:obj}`since <chartbook.standins.since>`
  - ```{autodoc2-docstring} chartbook.standins.since
    :summary:
    ```
````

### Data

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`REMEMBERED_AS <chartbook.standins.REMEMBERED_AS>`
  - ```{autodoc2-docstring} chartbook.standins.REMEMBERED_AS
    :summary:
    ```
````

### API

`````{py:class} Found
:canonical: chartbook.standins.Found

```{autodoc2-docstring} chartbook.standins.Found
```

````{py:attribute} met
:canonical: chartbook.standins.Found.met
:type: dict
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.standins.Found.met
```

````

````{py:attribute} snapshot
:canonical: chartbook.standins.Found.snapshot
:type: object
:value: >
   None

```{autodoc2-docstring} chartbook.standins.Found.snapshot
```

````

````{py:property} stands_in
:canonical: chartbook.standins.Found.stands_in
:type: bool

```{autodoc2-docstring} chartbook.standins.Found.stands_in
```

````

````{py:attribute} unmet
:canonical: chartbook.standins.Found.unmet
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.standins.Found.unmet
```

````

`````

`````{py:class} Met
:canonical: chartbook.standins.Met

```{autodoc2-docstring} chartbook.standins.Met
```

````{py:attribute} as_of
:canonical: chartbook.standins.Met.as_of
:type: typing.Optional[str]
:value: >
   None

```{autodoc2-docstring} chartbook.standins.Met.as_of
```

````

````{py:attribute} asset
:canonical: chartbook.standins.Met.asset
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.standins.Met.asset
```

````

````{py:attribute} by
:canonical: chartbook.standins.Met.by
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.standins.Met.by
```

````

````{py:attribute} newer
:canonical: chartbook.standins.Met.newer
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.standins.Met.newer
```

````

````{py:attribute} record
:canonical: chartbook.standins.Met.record
:type: typing.Optional[dict]
:value: >
   None

```{autodoc2-docstring} chartbook.standins.Met.record
```

````

`````

````{py:data} REMEMBERED_AS
:canonical: chartbook.standins.REMEMBERED_AS
:value: >
   'chartbook/rows-met/v2'

```{autodoc2-docstring} chartbook.standins.REMEMBERED_AS
```

````

`````{py:class} Unmet
:canonical: chartbook.standins.Unmet

```{autodoc2-docstring} chartbook.standins.Unmet
```

````{py:attribute} asset
:canonical: chartbook.standins.Unmet.asset
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.standins.Unmet.asset
```

````

````{py:attribute} index_column
:canonical: chartbook.standins.Unmet.index_column
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.standins.Unmet.index_column
```

````

````{py:attribute} label
:canonical: chartbook.standins.Unmet.label
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.standins.Unmet.label
```

````

````{py:attribute} lost
:canonical: chartbook.standins.Unmet.lost
:type: bool
:value: >
   False

```{autodoc2-docstring} chartbook.standins.Unmet.lost
```

````

````{py:attribute} why
:canonical: chartbook.standins.Unmet.why
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.standins.Unmet.why
```

````

`````

````{py:function} build_said(taken) -> str
:canonical: chartbook.standins.build_said

```{autodoc2-docstring} chartbook.standins.build_said
```
````

````{py:function} candidates(entry: typing.Mapping, snapshots: list, folder=None) -> list
:canonical: chartbook.standins.candidates

```{autodoc2-docstring} chartbook.standins.candidates
```
````

````{py:function} compare(taken, records: typing.Mapping, store, *, pinned_pipeline: typing.Optional[str] = '') -> chartbook.standins.Found
:canonical: chartbook.standins.compare

```{autodoc2-docstring} chartbook.standins.compare
```
````

````{py:function} find(entry: typing.Mapping, records: typing.Mapping, store, snapshots: list, folder=None) -> chartbook.standins.Found
:canonical: chartbook.standins.find

```{autodoc2-docstring} chartbook.standins.find
```
````

````{py:function} reads_here(store) -> bool
:canonical: chartbook.standins.reads_here

```{autodoc2-docstring} chartbook.standins.reads_here
```
````

````{py:function} rows_compared(pinned: typing.Mapping, theirs: typing.Mapping, taken, store, read: bool = True, at_hand=None) -> chartbook.rowhash.Compared
:canonical: chartbook.standins.rows_compared

```{autodoc2-docstring} chartbook.standins.rows_compared
```
````

````{py:function} said(compared: chartbook.rowhash.Compared, record: typing.Mapping, than: str = 'the pin', yours: str = "your build's table") -> str
:canonical: chartbook.standins.said

```{autodoc2-docstring} chartbook.standins.said
```
````

````{py:function} since(before: typing.Mapping, after: typing.Mapping, taken, store, read: bool = True, at_hand=None) -> typing.Optional[str]
:canonical: chartbook.standins.since

```{autodoc2-docstring} chartbook.standins.since
```
````
