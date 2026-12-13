# Concepts

> A manifest asks, a lockfile records what was got, a snapshot records what was made, and an index records what a site shows.

Six words cover the whole model:

| Word | What it is | Where it lives |
|---|---|---|
| **Pipeline** | A git folder with a `chartbook.toml` that builds datasets, charts, tables, claims, or models. | Your repository |
| **Asset** | One declared output of a pipeline (`dataframe/...`, `chart/...`, `table/...`, `claim/...`, `model/...`, `notebook/...`, `note/...`, `file/...`). | Declared in `chartbook.toml` |
| **Snapshot** | An immutable, content-hashed copy of a committed pipeline's outputs. | Your store |
| **Store** | A folder (local, Google Drive, Dropbox, or S3) holding snapshots by hash. | `~/.chartbook/store` or a shared folder |
| **Lockfile** | `chartbook.lock`: records the exact upstream snapshot hashes and commits this pipeline reads. | Committed in git |
| **Catalog** | One searchable site built across every pipeline and version in your stores. | `chartbook catalog open` |

```text
  Pipeline A (git)                    Store (snapshots)                    Pipeline B (git)
  chartbook.toml ──snapshot──▶  a/1234abcd (data, charts)  ◀──add/pin──  chartbook.lock
                                          │
                                    catalog open
                                          ▼
                                  Catalog site + llms.txt
```

For the full glossary and document formats, see {doc}`../reference/vocabulary`.
