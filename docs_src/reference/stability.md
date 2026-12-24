# Stability

**ChartBook is experimental.** It is in early development and anything can change from one release to the next: the `chartbook.toml` format, the commands, the Python functions, and the files it writes.

Breaking changes are listed in the {doc}`changelog <../changelog>`, marked **breaking**, with what to do about each. To move a project to this version, see {doc}`../upgrading-to-0.8.0`.

If you depend on ChartBook for something that must keep working, pin the version you tested with:

```text
chartbook==0.8.0
```

A real stability promise will come with 1.0.

## Removed so far

| What | Removed in | Use instead |
|---|---|---|
| `pin`, the command | 0.8.0 | `chartbook lock inputs`; `chartbook lock inputs --update` for `pin --update`; `chartbook lock --check` for `pin --check` |
| `chartbook store gc --store`, `--forget-missing`, `--forget-note` | 0.8.0 | `chartbook store gc` covers every store; `chartbook store forget EMAIL [PROJECT]` takes notes out |
| The `[all]`, `[data]` and `[plotting]` install extras | 0.2.0 | `pip install chartbook` (Sphinx was later split into `chartbook[sphinx]` in 0.7.0, alongside `chartbook[mkdocs]`) |
| The v1 `chartbook.toml` format (`[config]` / `[site]` / `[pipeline]`) | 0.1.0 | Format v2; `chartbook upgrade --write` rewrites a v1 file |
