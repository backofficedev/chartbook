# Use Another Project's Data

> "My forecast reads the yield curve another project cleaned. When that project changes, my numbers move and I don't know why."

Reading files directly from another project's folder (`../us-treasury-curve/_data/...`) breaks whenever that project is mid-edit or refreshed. With ChartBook, you read a **frozen snapshot** from your store, never the other folder's working tree. `chartbook.lock` records the exact content hash and commit in git, so nothing moves until you run `chartbook lock inputs --update`, which shows you what changed.

## 1. Snapshot the upstream pipeline (`us_treasury_curve`)

In `us-treasury-curve`, build the data, commit your code, and freeze a snapshot into your store:

```bash
cd us-treasury-curve
chartbook run
git add -A && git commit -m "Build yield curve"
chartbook snapshot
```

`chartbook snapshot` copies the committed build's declared outputs into your store (`~/.chartbook/store` by default) and labels it with the git commit.

## 2. Add the dependency in the downstream pipeline (`treasury_rate_forecasts`)

In `treasury-rate-forecasts`, declare the dependency with `chartbook add`:

```console
$ chartbook add backofficedev/us_treasury_curve
Added dependency "backofficedev/us_treasury_curve" to chartbook.toml.
Pinned backofficedev/us_treasury_curve at 4f2a91c (2026-12-08T21:14:03Z) in chartbook.lock.
```

`chartbook add` adds `"backofficedev/us_treasury_curve" = {}` to `[dependencies]` in `chartbook.toml` and writes its pinned snapshot hash and commit to `chartbook.lock` (commit both files in git).

## 3. Load the pinned data in Python

```python
from chartbook import data

yields = data.load("us_treasury_curve:fed_yield_curve")
```

`data.load()` returns a Polars `LazyFrame` pointing to the exact snapshot pinned in `chartbook.lock`. When `chartbook run` executes `treasury_rate_forecasts`, it reads that frozen snapshot—even if `us_treasury_curve` is later edited or rebuilt on disk.

| Context | How `data.load()` resolves |
|---|---|
| Inside a pipeline with `chartbook.lock` | Reads the exact snapshot pinned in `chartbook.lock` |
| In an ad-hoc notebook or REPL (no `chartbook.toml`) | Reads the newest snapshot in your configured stores |

Set `lock = true` under `[dependencies]` in `chartbook.toml` if you want `chartbook run` to fail whenever a dependency is unpinned (`--frozen` on `chartbook run`, or `chartbook lock --check`, enforces the same in CI).

## 4. Update on your schedule

When `us_treasury_curve` publishes a new snapshot, `treasury_rate_forecasts` stays on its old pin until you ask for the update:

```console
$ chartbook lock inputs --update
backofficedev/us_treasury_curve: 4f2a91c -> 9b3e10a
  dataframe/fed_yield_curve: sha256:a1b2… -> sha256:c3d4… (rows: 15,820 -> 15,842)
Updated chartbook.lock.
```

The diff in `chartbook.lock` shows the exact upstream commit and hash change in git.

Each downstream asset page in the catalog records the pinned upstream inputs, commit, and content hash it was built from:

```{image} ../_static/screenshots/tutorial-model-light.png
:alt: A model page showing the pinned upstream dataframe, commit, and verified content hash
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-model-dark.png
:alt: A model page showing the pinned upstream dataframe, commit, and verified content hash
:class: only-dark cb-screenshot
:align: center
```

## Cloning without a shared store

If a teammate clones `treasury-rate-forecasts` on a fresh machine without your store, `chartbook run` stops and prints the exact commands—in dependency order—to fetch and build the missing upstream snapshots:

```console
$ chartbook run
Missing pinned snapshot(s) for:
  backofficedev/us_treasury_curve (commit 4f2a91c)
Run:
  chartbook run --project-dir ... && chartbook snapshot --project-dir ...
```

## Verify a pipeline's own pulled outputs (no store needed)

A standalone pipeline that pulls its own data (for example, from WRDS, FRED, or a licensed vendor) cannot always share its store. `chartbook.lock` also has an `outputs` half holding canonical row-period hashes, schemas, row counts, and date ranges for this pipeline's own dataframes — no data bytes ever enter git.

- `chartbook run` locks any unlocked output automatically and verifies every already-locked output after the build (warning without failing so long runs are never lost; pass `--no-output-lock` to skip auto-locking, or set `[project] lock_outputs = false` to opt out).
- `chartbook lock --check` (or `chartbook lock outputs --check`) verifies fresh pulls on any machine against the committed hashes, distinguishing exact byte match, canonical row match through the locked `as_of` date, post-sample appended rows, schema or historical value drift, and unbuilt outputs.
- `chartbook lock outputs --update` moves changed output hashes forward when you intend to, and `chartbook lock outputs --clear` removes the `outputs` half without touching `inputs`.
- `chartbook snapshot` requires every output lock to match cleanly (and git to be clean).

## Working on two pipelines at once

If you are editing `us_treasury_curve` and `treasury_rate_forecasts` side by side and want `treasury_rate_forecasts` to read `us_treasury_curve`'s local working files temporarily without snapshotting every edit:

```bash
chartbook link backofficedev/us_treasury_curve ../us-treasury-curve
```

Remove `chartbook.links.toml` (or run `chartbook link --clear`) when you are done so `treasury_rate_forecasts` returns to its pinned snapshot.

For incremental/partitioned datasets, model aliases, and `mode = "results"` dependencies, see {doc}`../reference/configuration` and {doc}`numbers-in-a-paper`.

## Next

- {doc}`catalogs-and-data` — share one store across your team
- {doc}`audit-a-result` — trace a result's full upstream lineage
