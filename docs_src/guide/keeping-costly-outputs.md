# Protect Costly Outputs

> "An LLM run over ten years of filings cost \$400. An agent cleaned the folder and started it again."

Some outputs—LLM extraction runs, long simulations, GPU training—are too expensive to rebuild by accident. Mark them with `keep = true` in `chartbook.toml`.

## 1. Mark the asset `keep = true`

```toml
[dataframes.filings_extracted]
name = "Extracted 10-K Filings"
path = "./_data/filings_extracted.parquet"
keep = true
```

When `keep = true` is set:

1. **`chartbook run` refuses to overwrite it** if the file already exists on disk—unless you pass `--force` or explicitly opt in.
2. **Snapshots preserve it** in your store just like any other asset.

```console
$ chartbook run
Error: dataframe/filings_extracted has keep = true and already exists at _data/filings_extracted.parquet.
Refusing to overwrite; pass --force to rebuild.
```

## 2. Restore on a fresh clone

When you clone the repository on a new machine (or after cleaning `_data/`), pull the costly output back from your store without re-running the expensive script:

```bash
chartbook restore
```

`chartbook restore` fetches your pipeline's `keep = true` (or missing) outputs from the latest matching snapshot in your store.

For integrating `keep = true` with `doit` `uptodate` checks, see {doc}`../reference/configuration`.
