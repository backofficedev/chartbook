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

1. **Every version stays in your store** across snapshots.
2. **If the output is missing on disk** (for example, after someone cleaned `_data/` or cloned fresh) while a snapshot exists in the store, **`chartbook run` stops before running the build script** and prompts you to restore it instead of remaking it:

```console
$ chartbook run
Error: dataframe/filings_extracted is marked keep = true and is missing on disk,
but a snapshot exists in your store.
Run `chartbook restore` to put it back, or `chartbook run --remake` to rebuild it.
```

## 2. Restore on a fresh clone

```bash
chartbook restore
```

`chartbook restore` puts your pipeline's `keep = true` outputs back on disk from the matching snapshot in your store—no expensive script re-run needed. Pass `--remake` to `chartbook run` only when you genuinely intend to recompute them.

For integrating `keep = true` with `doit` `uptodate` checks, see {doc}`../reference/configuration`.
