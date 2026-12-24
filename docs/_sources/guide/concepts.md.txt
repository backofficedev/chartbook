# Concepts

> A manifest asks, a lockfile records what was got, a snapshot records what was made, and a catalog shows it all.

Six words cover the whole model:

| Word | What it is | Where it lives |
|---|---|---|
| **Pipeline** | A git folder with a `chartbook.toml` that builds datasets, charts, tables, claims, or models. | Your repository |
| **Asset** | One declared output of a pipeline (`dataframe/...`, `chart/...`, `table/...`, `claim/...`, `model/...`, `notebook/...`, `note/...`, `file/...`). | Declared in `chartbook.toml` |
| **Snapshot** | An immutable, content-hashed copy of a committed pipeline's outputs. | Your store |
| **Store** | A folder (on your computer, Google Drive, Dropbox, or a network share) that holds snapshots. It has one owner, whoever made it. | `~/.chartbook/store` or a shared folder |
| **Lockfile** | `chartbook.lock`, in two halves: `inputs` says exactly which snapshots of other pipelines this one reads, and `outputs` holds fingerprints of the dataframes it makes itself. | Committed in git |
| **Catalog** | One searchable site built across every pipeline and version in your stores. | `chartbook catalog open` |

```text
  Pipeline A (git)                    Store (snapshots)                    Pipeline B (git)
  chartbook.toml ──snapshot──▶  a/1234abcd (data, charts)  ◀──add/lock──   chartbook.lock (inputs)
  chartbook.lock (outputs)                                                 chartbook.lock (outputs)
                                          │
                                    catalog open
                                          ▼
                                  Catalog site + llms.txt
```

`chartbook lock inputs` manages upstream dependency locks, and `chartbook lock outputs` manages the fingerprints of this pipeline's own dataframes, which can be checked without a store. For the full glossary and document formats, see {doc}`../reference/vocabulary`.
