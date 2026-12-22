# {py:mod}`chartbook.migrate_0_5`

```{py:module} chartbook.migrate_0_5
```

```{autodoc2-docstring} chartbook.migrate_0_5
:allowtitles:
```

## Module Contents

### Classes

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`Plan <chartbook.migrate_0_5.Plan>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.Plan
    :summary:
    ```
* - {py:obj}`Step <chartbook.migrate_0_5.Step>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.Step
    :summary:
    ```
````

### Functions

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`check <chartbook.migrate_0_5.check>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.check
    :summary:
    ```
* - {py:obj}`cut_short_said <chartbook.migrate_0_5.cut_short_said>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.cut_short_said
    :summary:
    ```
* - {py:obj}`is_moved <chartbook.migrate_0_5.is_moved>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.is_moved
    :summary:
    ```
* - {py:obj}`journal_of <chartbook.migrate_0_5.journal_of>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.journal_of
    :summary:
    ```
* - {py:obj}`marker_of <chartbook.migrate_0_5.marker_of>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.marker_of
    :summary:
    ```
* - {py:obj}`new_there <chartbook.migrate_0_5.new_there>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.new_there
    :summary:
    ```
* - {py:obj}`old_left <chartbook.migrate_0_5.old_left>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.old_left
    :summary:
    ```
* - {py:obj}`plan <chartbook.migrate_0_5.plan>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.plan
    :summary:
    ```
* - {py:obj}`run <chartbook.migrate_0_5.run>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.run
    :summary:
    ```
* - {py:obj}`temporaries_left <chartbook.migrate_0_5.temporaries_left>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.temporaries_left
    :summary:
    ```
* - {py:obj}`to_move <chartbook.migrate_0_5.to_move>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.to_move
    :summary:
    ```
* - {py:obj}`under <chartbook.migrate_0_5.under>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.under
    :summary:
    ```
````

### Data

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`JOURNAL <chartbook.migrate_0_5.JOURNAL>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.JOURNAL
    :summary:
    ```
* - {py:obj}`JOURNAL_SCHEMA <chartbook.migrate_0_5.JOURNAL_SCHEMA>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.JOURNAL_SCHEMA
    :summary:
    ```
* - {py:obj}`LEFT_ASIDE <chartbook.migrate_0_5.LEFT_ASIDE>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.LEFT_ASIDE
    :summary:
    ```
* - {py:obj}`MOVING <chartbook.migrate_0_5.MOVING>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.MOVING
    :summary:
    ```
* - {py:obj}`OLD_MARK <chartbook.migrate_0_5.OLD_MARK>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.OLD_MARK
    :summary:
    ```
* - {py:obj}`OLD_TOP <chartbook.migrate_0_5.OLD_TOP>`
  - ```{autodoc2-docstring} chartbook.migrate_0_5.OLD_TOP
    :summary:
    ```
````

### API

````{py:data} JOURNAL
:canonical: chartbook.migrate_0_5.JOURNAL
:value: >
   None

```{autodoc2-docstring} chartbook.migrate_0_5.JOURNAL
```

````

````{py:data} JOURNAL_SCHEMA
:canonical: chartbook.migrate_0_5.JOURNAL_SCHEMA
:value: >
   'chartbook/store/move-to-v3'

```{autodoc2-docstring} chartbook.migrate_0_5.JOURNAL_SCHEMA
```

````

````{py:data} LEFT_ASIDE
:canonical: chartbook.migrate_0_5.LEFT_ASIDE
:value: >
   None

```{autodoc2-docstring} chartbook.migrate_0_5.LEFT_ASIDE
```

````

````{py:data} MOVING
:canonical: chartbook.migrate_0_5.MOVING
:value: >
   None

```{autodoc2-docstring} chartbook.migrate_0_5.MOVING
```

````

````{py:exception} MoveError()
:canonical: chartbook.migrate_0_5.MoveError

Bases: {py:obj}`chartbook.store.StoreError`

```{autodoc2-docstring} chartbook.migrate_0_5.MoveError
```

```{rubric} Initialization
```

```{autodoc2-docstring} chartbook.migrate_0_5.MoveError.__init__
```

````

````{py:data} OLD_MARK
:canonical: chartbook.migrate_0_5.OLD_MARK
:value: >
   None

```{autodoc2-docstring} chartbook.migrate_0_5.OLD_MARK
```

````

````{py:data} OLD_TOP
:canonical: chartbook.migrate_0_5.OLD_TOP
:value: >
   ()

```{autodoc2-docstring} chartbook.migrate_0_5.OLD_TOP
```

````

`````{py:class} Plan
:canonical: chartbook.migrate_0_5.Plan

```{autodoc2-docstring} chartbook.migrate_0_5.Plan
```

````{py:attribute} aside
:canonical: chartbook.migrate_0_5.Plan.aside
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.aside
```

````

````{py:attribute} by_pins
:canonical: chartbook.migrate_0_5.Plan.by_pins
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.by_pins
```

````

````{py:attribute} complete
:canonical: chartbook.migrate_0_5.Plan.complete
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.complete
```

````

````{py:attribute} copied
:canonical: chartbook.migrate_0_5.Plan.copied
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.copied
```

````

````{py:attribute} copied_as_is
:canonical: chartbook.migrate_0_5.Plan.copied_as_is
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.copied_as_is
```

````

````{py:attribute} copied_bytes
:canonical: chartbook.migrate_0_5.Plan.copied_bytes
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.copied_bytes
```

````

````{py:attribute} copied_into
:canonical: chartbook.migrate_0_5.Plan.copied_into
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.copied_into
```

````

````{py:attribute} counted
:canonical: chartbook.migrate_0_5.Plan.counted
:type: bool
:value: >
   True

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.counted
```

````

````{py:attribute} doubled
:canonical: chartbook.migrate_0_5.Plan.doubled
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.doubled
```

````

````{py:attribute} elsewhere
:canonical: chartbook.migrate_0_5.Plan.elsewhere
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.elsewhere
```

````

````{py:attribute} elsewhere_under
:canonical: chartbook.migrate_0_5.Plan.elsewhere_under
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.elsewhere_under
```

````

````{py:attribute} in_place
:canonical: chartbook.migrate_0_5.Plan.in_place
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.in_place
```

````

````{py:attribute} increments
:canonical: chartbook.migrate_0_5.Plan.increments
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.increments
```

````

````{py:attribute} kept
:canonical: chartbook.migrate_0_5.Plan.kept
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.kept
```

````

````{py:attribute} late
:canonical: chartbook.migrate_0_5.Plan.late
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.late
```

````

````{py:attribute} missing
:canonical: chartbook.migrate_0_5.Plan.missing
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.missing
```

````

````{py:attribute} missing_in
:canonical: chartbook.migrate_0_5.Plan.missing_in
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.missing_in
```

````

````{py:attribute} moved_in
:canonical: chartbook.migrate_0_5.Plan.moved_in
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.moved_in
```

````

````{py:attribute} no_record
:canonical: chartbook.migrate_0_5.Plan.no_record
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.no_record
```

````

````{py:attribute} not_pipelines
:canonical: chartbook.migrate_0_5.Plan.not_pipelines
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.not_pipelines
```

````

````{py:attribute} pipelines
:canonical: chartbook.migrate_0_5.Plan.pipelines
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.pipelines
```

````

````{py:attribute} renamed
:canonical: chartbook.migrate_0_5.Plan.renamed
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.renamed
```

````

````{py:attribute} renamed_bytes
:canonical: chartbook.migrate_0_5.Plan.renamed_bytes
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.renamed_bytes
```

````

````{py:attribute} second
:canonical: chartbook.migrate_0_5.Plan.second
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.second
```

````

````{py:attribute} second_folders
:canonical: chartbook.migrate_0_5.Plan.second_folders
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.second_folders
```

````

````{py:attribute} set_aside
:canonical: chartbook.migrate_0_5.Plan.set_aside
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.set_aside
```

````

````{py:attribute} snapshots
:canonical: chartbook.migrate_0_5.Plan.snapshots
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.snapshots
```

````

````{py:attribute} steps
:canonical: chartbook.migrate_0_5.Plan.steps
:type: list
:value: >
   'field(...)'

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.steps
```

````

````{py:attribute} store_after
:canonical: chartbook.migrate_0_5.Plan.store_after
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.store_after
```

````

````{py:attribute} store_bytes
:canonical: chartbook.migrate_0_5.Plan.store_bytes
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Plan.store_bytes
```

````

`````

`````{py:class} Step
:canonical: chartbook.migrate_0_5.Step

```{autodoc2-docstring} chartbook.migrate_0_5.Step
```

````{py:attribute} content_hash
:canonical: chartbook.migrate_0_5.Step.content_hash
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.migrate_0_5.Step.content_hash
```

````

````{py:attribute} op
:canonical: chartbook.migrate_0_5.Step.op
:type: str
:value: >
   None

```{autodoc2-docstring} chartbook.migrate_0_5.Step.op
```

````

````{py:attribute} size
:canonical: chartbook.migrate_0_5.Step.size
:type: int
:value: >
   0

```{autodoc2-docstring} chartbook.migrate_0_5.Step.size
```

````

````{py:attribute} source
:canonical: chartbook.migrate_0_5.Step.source
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.migrate_0_5.Step.source
```

````

````{py:attribute} target
:canonical: chartbook.migrate_0_5.Step.target
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.migrate_0_5.Step.target
```

````

````{py:attribute} text
:canonical: chartbook.migrate_0_5.Step.text
:type: str
:value: <Multiline-String>

```{autodoc2-docstring} chartbook.migrate_0_5.Step.text
```

````

`````

````{py:function} check(root: pathlib.Path, found: chartbook.migrate_0_5.Plan) -> None
:canonical: chartbook.migrate_0_5.check

```{autodoc2-docstring} chartbook.migrate_0_5.check
```
````

````{py:function} cut_short_said(root: pathlib.Path) -> str
:canonical: chartbook.migrate_0_5.cut_short_said

```{autodoc2-docstring} chartbook.migrate_0_5.cut_short_said
```
````

````{py:function} is_moved(root: pathlib.Path) -> bool
:canonical: chartbook.migrate_0_5.is_moved

```{autodoc2-docstring} chartbook.migrate_0_5.is_moved
```
````

````{py:function} journal_of(root: pathlib.Path) -> typing.Optional[dict]
:canonical: chartbook.migrate_0_5.journal_of

```{autodoc2-docstring} chartbook.migrate_0_5.journal_of
```
````

````{py:function} marker_of(root: pathlib.Path) -> typing.Optional[str]
:canonical: chartbook.migrate_0_5.marker_of

```{autodoc2-docstring} chartbook.migrate_0_5.marker_of
```
````

````{py:function} new_there(root: pathlib.Path) -> bool
:canonical: chartbook.migrate_0_5.new_there

```{autodoc2-docstring} chartbook.migrate_0_5.new_there
```
````

````{py:function} old_left(root: pathlib.Path) -> list[str]
:canonical: chartbook.migrate_0_5.old_left

```{autodoc2-docstring} chartbook.migrate_0_5.old_left
```
````

````{py:function} plan(root) -> chartbook.migrate_0_5.Plan
:canonical: chartbook.migrate_0_5.plan

```{autodoc2-docstring} chartbook.migrate_0_5.plan
```
````

````{py:function} run(root, echo: typing.Callable[[str], None] = lambda line: None, after_step: typing.Callable[[int], None] = lambda number: None) -> chartbook.migrate_0_5.Plan
:canonical: chartbook.migrate_0_5.run

```{autodoc2-docstring} chartbook.migrate_0_5.run
```
````

````{py:function} temporaries_left(root: pathlib.Path) -> bool
:canonical: chartbook.migrate_0_5.temporaries_left

```{autodoc2-docstring} chartbook.migrate_0_5.temporaries_left
```
````

````{py:function} to_move(root: pathlib.Path) -> bool
:canonical: chartbook.migrate_0_5.to_move

```{autodoc2-docstring} chartbook.migrate_0_5.to_move
```
````

````{py:function} under(paths, so_far: typing.Optional[dict] = None) -> list
:canonical: chartbook.migrate_0_5.under

```{autodoc2-docstring} chartbook.migrate_0_5.under
```
````
