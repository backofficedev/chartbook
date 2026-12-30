# Upgrading to 0.7.0

This page is for a project on 0.6 or earlier. When you are done, go on to {doc}`upgrading-to-0.8.0`.

ChartBook 0.7.0 unifies the `chartbook.toml` manifest grammar across all asset kinds and adds claims, tables, LaTeX checking, and hash-bound reviews. Old manifest keys are refused with a clear message telling you what to write or to run `chartbook upgrade`.

## Upgrade a manifest with `chartbook upgrade`

Preview the diff for your project's `chartbook.toml`:

```bash
chartbook upgrade
```

Apply the changes:

```bash
chartbook upgrade --write
```

If your `chartbook.toml` has `[notebooks.*]` sections that do not set `publish` or `publishable`, `--write` asks you to choose explicitly—because in 0.7.0, **every asset defaults to `publish = true`** (including notebooks, which previously defaulted to `publishable = false`):

```bash
chartbook upgrade --write --private-notebooks
```

That writes `publish = false` on each notebook without the key. To write `publish = true` instead:

```bash
chartbook upgrade --write --publish-notebooks
```

## What changed in 0.7.0

- **`publish` replaces `publishable`:** All asset kinds (`dataframes`, `charts`, `tables`, `claims`, `models`, `notebooks`, `notes`, `files`) use `publish = true | false` and default to `true`.
- **`depends_on` replaces `dataframe`, `dataframes`, `inputs`, `trained_on`, and `derived_from`:** Dependencies on local or upstream assets use explicit kinds: `depends_on = ["dataframe/yields"]` or `depends_on = ["acme/rates:dataframe/yields"]`.
- **`mode = "results"` replaces `mode = "claims"`:** In `[dependencies]`, pin another pipeline's committed claims and tables with `mode = "results"`.
- **Reviews move to `./reviews/*.toml`:** If you used a pre-0.7.0 development build that wrote `./claims/reviews/*.toml`, move them with `git mv claims/reviews/*.toml reviews/` and re-record any review whose `definition_hash` was replaced by `spec_hash`.
- **Stores:** Stores from 0.6 work unchanged. A store from 0.5 must be moved once, or `chartbook snapshot` stops: when everyone who uses it has upgraded, type `chartbook store migrate --dry-run` and then `chartbook store migrate`, on one computer. See {doc}`changelog` for the full list of changes.
