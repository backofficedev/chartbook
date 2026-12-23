# {py:mod}`chartbook.transfer`

```{py:module} chartbook.transfer
```

```{autodoc2-docstring} chartbook.transfer
:allowtitles:
```

## Module Contents

### Functions

````{list-table}
:class: autosummary longtable
:align: left

* - {py:obj}`copy_snapshot <chartbook.transfer.copy_snapshot>`
  - ```{autodoc2-docstring} chartbook.transfer.copy_snapshot
    :summary:
    ```
* - {py:obj}`move <chartbook.transfer.move>`
  - ```{autodoc2-docstring} chartbook.transfer.move
    :summary:
    ```
````

### API

````{py:exception} NotWholeThere(taken, store, record, problems: list)
:canonical: chartbook.transfer.NotWholeThere

Bases: {py:obj}`chartbook.store.StoreError`

```{autodoc2-docstring} chartbook.transfer.NotWholeThere
```

```{rubric} Initialization
```

```{autodoc2-docstring} chartbook.transfer.NotWholeThere.__init__
```

````

````{py:function} copy_snapshot(taken, source, target, complete=False, whole=None, decides=False)
:canonical: chartbook.transfer.copy_snapshot

```{autodoc2-docstring} chartbook.transfer.copy_snapshot
```
````

````{py:function} move(pipeline, stores, to, *, keep=False, dry_run=False, route=True)
:canonical: chartbook.transfer.move

```{autodoc2-docstring} chartbook.transfer.move
```
````
