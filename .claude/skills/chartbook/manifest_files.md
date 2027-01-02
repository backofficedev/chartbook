# Manifest Files (`chartbook.toml`) Configuration

Complete reference for configuring `chartbook.toml` manifest files — both pipeline and catalog types.

## Installation

```bash
# The `chartbook` command, once per computer
uv tool install chartbook-cli      # without uv: pipx install chartbook-cli

# A project whose scripts import chartbook: the small package, in the project's own environment.
# It brings polars and no pandas, pyarrow, numpy or DuckDB: list what the scripts import
uv add chartbook                   # without a pyproject.toml: uv pip install chartbook, or pip install chartbook
uv add "chartbook[sql]"            # ...with DuckDB, for data.sql() and a DuckDB source

# Development (in a clone of the ChartBook repository, with uv)
uv sync
```

## Format Overview

- All project metadata lives in a single `[project]` table. **Every key is
  optional** with a sensible default — there are no required project fields.
- Two names of one kind may not differ only in letter case (`[dataframes.Rates]`
  beside `[dataframes.rates]`; charts, notebooks, notes, models, files alike):
  the loader and `chartbook snapshot` refuse the pair, since macOS and Windows
  would keep the two as one file and one page. Rename one.
- There is **no format version key**. (Legacy v1 files — recognizable by a
  top-level `config` section — are rejected by the loader; `chartbook
  upgrade --write` rewrites one. Never write the old v1 section names or prefixed
  field names.)
- **The file's name says what it is**: `chartbook.toml` is a **pipeline**,
  `catalog.toml` a **catalog**. `type` in `[project]` is not needed; one that
  contradicts the file is an error. A `chartbook.toml` with a `[pipelines]`
  table is a catalog from before 0.4 and is refused: `chartbook catalog
  migrate` moves it.
- The minimal valid pipeline manifest is an **empty file** — its presence
  alone marks a directory as a ChartBook pipeline. Defaults cover everything
  else (name from the directory name, copyright from the current year, and so
  on).
- Unknown keys in `[project]` produce a warning naming the closest known key.

## The `[project]` Table

All keys are optional:

| Key | Type | Default |
|-----|------|---------|
| `type` | `"pipeline"` or `"catalog"` | inferred from structure (see above) |
| `id` | string: `scope/name` or bare `name` | derived (see [Pipeline Identity](#pipeline-identity)) |
| `name` | string | directory name (doubles as the site title) |
| `description` | string | `""` |
| `maintainer` | string | `""` (also rendered as the site author) |
| `contributors` | array of strings | `[]` |
| `repo_url` | string | git remote `origin` if available, else `""` |
| `site_url` | string | `file://` path to local built docs |
| `readme` | string (path) | `"./README.md"` |
| `copyright` | string | current year |
| `logo` | string (path) | bundled default asset |
| `favicon` | string (path) | bundled default asset |
| `os_compatibility` | array of strings | `[]` |
| `build` | string (multi-line allowed); the same as `[scripts] build` | `""` |
| `requires_chartbook` | a version specifier, as a pip requirement has it after the name (`">=0.5.0"`); every command that acts on the manifest stops first, saying how to install a ChartBook that meets it; a bare version, or the name with it, is refused with the specifier to write. `chartbook lock inputs` and `lock inputs --update` raise it in place when they leave a `chartbook.lock` an earlier ChartBook cannot read, and say so: commit both files (`chartbook run` writes no manifest, and says that `chartbook lock inputs` does). `chartbook review add` writes it, or raises it, to `">=0.9.2"`, since an older ChartBook cannot read the review: commit `chartbook.toml` | `""` (any) |
| `lock_outputs` | bool: whether `chartbook run` auto-locks this pipeline's own file-backed dataframes in `chartbook.lock`'s `outputs` half (even when `false`, per-asset `lock_output = true`/`"bytes"` and `[policy.locks] require_outputs = true` still apply) | `true` |
| `site_dir` | string (path) | `"./docs_src/site/"` when that directory exists, else disabled |
| `enable_data_download` | bool | `false` |
| `show_reviews` | bool: whether sites show the reviews of this pipeline's assets (in a `catalog.toml`: of every pipeline in the catalog) | `true` |
| `code` | a path, a folder or a glob, or a list of them: code every asset is made by. Also a key of each data-bearing asset and claim, whose files are added to these. Optional: with it, a `method` review ends when one of the files changes | `[]` |
| `scratch` | string (path inside the pipeline): where `data.scratch()` puts throwaway files; refused inside, holding, or where a glob reaches, a declared asset | `"./_data/_scratch"` |

`writer`, `theme` and `accent_color` are not keys of a project: a manifest that has one stops a build of its site
with the line to put in the settings instead (a read of its data goes on; a snapshot built from the store
passes them over).

### The site's look: `[site]` in the settings

How a site looks is the same for every pipeline and catalog one person or one organization builds, so it is
set once, in `~/.chartbook/settings.toml` or the organization's settings file, never in a `chartbook.toml` or
`catalog.toml`. `CHARTBOOK_SITE_WRITER`, `CHARTBOOK_SITE_THEME` and `CHARTBOOK_SITE_ACCENT_COLOR` override it
for one shell or one CI job.

```toml
[site]
writer = "react"        # "react" (default), "sphinx" (uv tool install "chartbook-cli[sphinx]") or "mkdocs" (uv tool install "chartbook-cli[mkdocs]")
theme = "navy"          # react: "mono" (default), "navy", "slate", "warm"; sphinx: "classic" (its default), "report"
accent_color = "#1f6feb" # the React site's accent, a CSS hex colour; "" for the look's own
chart_style = "bright"  # the colours of the charts, where a project or catalog names none itself (SKILL.md, Charts)
```

A theme of another writer stops the build and names the writer's themes. A Sphinx or MkDocs catalog has one
look; a React catalog takes any React look. `logo` and `favicon` stay in `[project]`: the React site shows
them when each is a picture, and in a catalog only the catalog's own manifest sets them.

### Scripts

`[scripts]` names the commands that are run in a pipeline. `chartbook run <name>`
runs one, in this pipeline.

```toml
[scripts]
build = "doit"
test = "pytest"
fetch = """
module load anaconda3/2024.02
conda activate myenv
python src/pull.py
"""
```

- `build` is the one reserved name: the command that makes the pipeline's data
  current. `chartbook run` with no name runs it. It MUST be a command that builds
  the pipeline, not a note: `chartbook run` executes it.
- A script is a single string with **shell-script semantics**: a multi-line value
  is one script, so state (e.g. `conda activate`) carries across lines. It runs in
  the pipeline's directory under `bash -e` and stops at the first failing command.
- A name matches `[A-Za-z0-9._-]+`. An empty script does not load.
- `[project] build = "..."` is the same thing as `[scripts] build` and is still
  read. Give it in one place; two different values do not load.
- Scripts are not tasks: no dependencies between them, no retries, no schedule.
- A catalog cannot have this table.

## Complete Pipeline Configuration

```toml
[project]
name = "Sales Analytics Pipeline"
description = "End-to-end sales analytics and reporting"
maintainer = "Jane Doe"
contributors = ["Jane Doe", "John Smith"]
repo_url = "https://github.com/org/sales-analytics"
os_compatibility = ["Windows", "Linux", "macOS"]
site_dir = "./docs_src/site/"

[scripts]
build = "doit"

[charts.monthly_sales]
name = "Monthly Sales Overview"
description = "Total sales by month with YoY comparison"
depends_on = ["dataframe/sales_data"]
tags = ["Sales", "Monthly", "Revenue"]
frequency = "Monthly"
observation_period = "Month-end"
release_lag = "5 days"
seasonal_adjustment = "None"
units = "USD"
series = ["Gross Sales", "Net Sales"]
mnemonic = "SALES_MO"
date_cleared_by_iv_and_v = "2025-01-15"
last_legal_clearance_date = "2025-01-10"
last_cleared_by = "Legal Team"
publications = [
    "[Q4 Report 2024, p15](https://example.com/q4)",
]
path = "./_output/monthly_sales.html"
excel_path = "./excel/monthly_sales.xlsx"
docs_path = "./docs_src/charts/monthly_sales.md"

[dataframes.sales_data]
name = "Sales Transactions"
description = "Detailed sales transaction data"
sources = ["CRM System", "ERP System"]
providers = ["Sales Team", "Finance Team"]
provider_links = [
    "https://internal.company.com/crm",
    "https://internal.company.com/erp"
]
access_types = ["Internal", "Internal"]
contact_required = ["No", "No"]
pre_approved = ["Yes", "Yes"]
license = "Internal Use Only"
license_expiration = "2025-12-31"
provider_contact = "data-team@company.com"
restrictions = "Internal analytics only"
pull_method = "SQL query via Python"
tags = ["Sales", "Transactions", "Revenue"]
date_col = "transaction_date"
path = "./_data/sales_data.parquet"
excel_path = "./_data/sales_data.xlsx"
docs_path = "./docs_src/dataframes/sales_data.md"

[notebooks.exploratory]
description = "Initial exploration of sales patterns"
path = "_output/01_exploratory.ipynb"

[notes.methodology]
path = "./docs_src/methodology.md"

# Other pipelines this one reads from: a name, and where to find it
[dependencies]
"myorg/fed_yield_curve" = { path = "../fed_yield_curve" }
```

### Sources

A dataframe is in one place: a file (`path`), or a table or query in a source.

```toml
[sources.local]
backend = "duckdb"                          # or "databricks"; others are refused
url = "duckdb:///./_data/local.duckdb"      # public part only; NEVER credentials

[dataframes.curve]
source = "local"
table = "fed_yield_curve"                   # one to three dot-separated parts
[dataframes.slopes]
source = "local"
query = "select Date, SVENY10 - SVENY02 as slope from fed_yield_curve"
```

- At most one of `path`, `table`, `query` (with none, the dataframe is documented only). `table`/`query` need `source`; `path` forbids it.
- A table/query dataframe has no file: `data.path()`/`chartbook path` refuse it; use
  `data.load()`, `data.sql()`, `data.ref()`. `chartbook snapshot` writes one that is in a
  DuckDB file out as parquet, and other pipelines pin and read that copy.
- The URL is relative to the pipeline root (`duckdb:///./x.duckdb`), absolute with four
  slashes, or `duckdb:///:memory:`. Credentials come from `CHARTBOOK_SOURCE_<NAME>_URL`,
  then `~/.chartbook/sources.toml`, then the manifest URL. Connections are read-only and
  opened afresh per load; a `:memory:` source is one writable connection for the process.
  A DuckDB url is the file alone: no host, user or `?options`.
- `backend = "databricks"` (EXPERIMENTAL; needs `"chartbook-cli[databricks]"` for the command, `"chartbook[databricks]"` in a project that reads it) is a SQL warehouse:
  `url = "databricks://<host>?http_path=<path>&catalog=<c>&schema=<s>"`, every part optional.
  The machine signs in with `DATABRICKS_HOST` + `DATABRICKS_TOKEN` (or the machine URL
  `databricks://token:<t>@<host>?http_path=…`, or `?auth=oauth` in the machine URL; never in the
  manifest, which names no user or token either). A token goes only to the host
  the machine names: a manifest host that differs stops the read. Rows come when the lazy frame
  is collected. A query in a warehouse cannot name a file of the pipeline. Another pipeline
  cannot pin a warehouse table yet.
- ChartBook never parses or rewrites SQL. The index records `location` kind
  `table`/`query` with a `definition_hash` instead of a `content_hash`.
- A catalog cannot have `[sources]`.

### Dependencies

`[dependencies]` names the other pipelines a pipeline reads from. The key is a
pipeline ID (`name` or `scope/name`; quote a key that has a `/`). The value is a
table that says where to get it. Empty, `"acme/rates" = {}`, names the pipeline
by its ID alone: it is pinned from its newest snapshot in the store, with no
folder of it here and no clone (`chartbook add acme/rates` writes the line; `id`
gives the full ID when the key is a shorter name, `commit` takes the newest
snapshot at that commit, `rev` a branch or tag of its repository, `repository`
says which repository when more than one claims the ID). `path` is a directory
holding that pipeline's `chartbook.toml`, for two pipelines in one repository.
`git` is a repository URL, optionally with `rev`. Never `path` and `git` both.

- `chartbook run --check` reports a `path` that is missing, has no `chartbook.toml`, is
  a catalog, or is the pipeline itself, and a `depends_on` that names an
  asset the dependency does not declare.
- `index.json` lists them under `dependencies` in the pipeline's record.
- A `depends_on = ["fed_yield_curve:dataframe/treasury_rates"]` must name a
  declared dependency (the scope may be left off when unambiguous). If it does
  not, the manifest does not load, and the error shows the line to add.
- A `path` dependency is read through **snapshots**, never through its folder
  (people and agents work on different pipelines at the same time, and a folder
  may be half-way through a change). In the OTHER pipeline, its owner builds
  (`chartbook run`), commits, and runs `chartbook snapshot`: everything in that
  folder must be committed, `chartbook.lock` too, and its built assets are
  copied to the store, labelled with the commit. It is made on purpose, not by
  every build. (`chartbook run --snapshot` is the build and the snapshot in one command.)
  A snapshot never contains anything from `.env`,
  so a setting that changes results (a data window, a cutoff date) lives in a
  committed file, never in `.env`: two people with different `.env` files who
  build the same commit must get the same bytes.
- `chartbook lock inputs` pins each dependency's newest snapshot (the newest at the
  commit its folder is on, else at the nearest earlier commit that has one) and
  writes the content hashes and the commit to `chartbook.lock`, which is
  committed. With no snapshot it fails and says so. It does not move an existing
  pin unless a person says yes; `chartbook lock inputs --update [dep...]` does, to the newest snapshot. A rebuild with
  no new snapshot is not seen at all.
- To see a change in a pipeline you are changing too: commit it, run
  `chartbook snapshot` there, then `chartbook lock inputs --update` here. A lockfile never
  records a read of a working folder. For local development, `chartbook link ID FOLDER` makes
  reads follow an explicit working copy and warn that pins are not in use.
  Snapshots refuse links; CI and `--frozen` ignore them.
- Code then reads the pinned copy by reference: `data.load("fed_yield_curve:treasury_rates")`,
  `data.path(...)`, `assets.path("fed_yield_curve:chart/x")`, `models.path(...)`,
  or `chartbook path fed_yield_curve:dataframe/treasury_rates` from a shell. It never
  resolves to the other pipeline's working directory, and is read-only. An asset of
  several files (a Hive folder, a glob, a model that is a folder) has no one path there,
  since a store may keep each file once (a store ChartBook 0.5 laid out, a snapshot kept as an increment):
  `data.files(...)`, `assets.files(...)` and
  `chartbook path REF --files` list the files where they are kept, `data.load`/`data.sql`
  read them, and `assets.gathered(...)` lays them out in a temporary folder for a loader.
- A `git` dependency (`{ git = "https://…", rev = "v1.2" }`; `rev` optional) is
  cloned by `chartbook lock inputs` into `~/.chartbook/git/` and pinned like a directory.
  It has ONLY what its repository commits: git-ignored, built data is "not built".
  The lockfile records the commit; `chartbook lock inputs --update` re-fetches and follows a branch.
  A catalog cannot have this table.
- `chartbook run` pins whatever has no pin yet and then runs THIS pipeline's
  `build`. It never moves a pin (`chartbook lock inputs --update` does). It NEVER builds in a
  `path` dependency's folder: that folder is somebody's work, and is its owner's
  to build (run `chartbook run` there). It builds a `git` dependency once per
  commit, in a clean writable copy of its checkout (`~/.chartbook/git/work/`),
  so its built data can be pinned; `chartbook run --force` builds it again.
  To move a git dependency to a newer commit: `chartbook lock inputs --update`, then
  `chartbook run` (update lets go of data built at the old commit).

A minimal — but complete and valid — pipeline manifest:

```toml
[project]
name = "Sales Analytics Pipeline"
```

as is an empty file.

## Pipeline Identity

The canonical pipeline identity is a **scoped name**: `scope/name`, e.g.
`ftsfr/crsp_treasury`. Each component matches `[A-Za-z0-9._-]+`; lowercase is
recommended. The scope is conventionally the hosting org/user (GitHub org). A
bare unscoped `name` is also legal for local-only projects.

**Derivation precedence** (highest first):

1. Explicit `id` in `[project]` (e.g. `id = "ftsfr/crsp_treasury"`).
2. At the top of a git repository with a remote (`repo_url`, or else the
   git `origin` remote): scope and name from the remote, whatever the folder
   is called. `github.com/ftsfr/crsp_treasury` cloned into `crsp-copy/`, or
   checked out in a git worktree, is still `ftsfr/crsp_treasury`.
3. In a subfolder of such a repository: scope from the remote, name from the
   subfolder (`yield-curve/` in `github.com/acme/monorepo` is
   `acme/yield_curve`).
4. With no remote: the folder's name, unscoped.

A derived scope is lowercase, and a derived name lowercase with `_` for `-`
and spaces, however the remote is written (`https://`, `ssh://`,
`user@host:path`); write references in lowercase too (`acme/rates`, not
`Acme/rates`). A clone of a folder on disk (a path remote) takes its own
folder's name. An SSH host alias (`git@github.com-work:acme/rates.git`) gives
the same ID and counts as another repository's address. `repo_url` comes before the remote, and `chartbook run --check` warns
when the two name different repositories. Adding a remote to a pipeline that
had none changes its ID (`first_pipeline` becomes `testorg/first_pipeline`),
and its snapshots are made under the new one; `chartbook lock inputs`/`lock inputs --update` say
when a dependency named by the old ID has newer snapshots of the same
repository under another, and name the entry to write
(`"first_pipeline" = { id = "testorg/first_pipeline" }`); `chartbook run --check`
warns when a catalog key or such a dependency no longer matches what the
folder calls itself. Two checkouts of one repository (a worktree, a second
clone) are one pipeline: a catalog lists it once. Set `[project] id` to pin
the ID down.

**Resolution** for `data.load(pipeline=...)`, `chartbook ls`, and friends:

```python
data.load(pipeline="crsp_treasury", dataframe="prices")                           # bare name
data.load(pipeline="ftsfr/crsp_treasury", dataframe="prices")                     # canonical scoped name
data.load(pipeline="https://github.com/ftsfr/crsp_treasury", dataframe="prices")  # URL, normalized
```

- A scoped name matches its catalog key exactly.
- A bare name matches any catalog entry whose name component equals it; if
  several entries match, ChartBook errors and lists the candidates so the
  caller can qualify with a scope.
- A URL is normalized to a scoped name (last two path segments, `.git`
  stripped).
- The `@rev` suffix (e.g. `ftsfr/crsp_treasury@a1b2c3d`) is **reserved but not
  yet supported** — the parser rejects it with a "not yet supported" error.
- A registry prefix (e.g. `charthub.example/ftsfr/crsp_treasury`) is likewise
  **reserved but not yet supported**: the first of three components, when it
  looks like a host (contains `.` or `:`, or is `localhost`). Write
  `ftsfr/crsp_treasury`.

## Catalog Configuration

A catalog is `catalog.toml`, a list of stores. It shows every pipeline and version published there, without working folders.

```toml
[project]
name = "Company Analytics Catalog"

[stores.mine]
url = "~/data/chartbook"

[stores.team]
url = "~/team-drive/chartbook"
pipelines = ["acme/rates"]

[stores.shared]
url = { unix = "/shared/chartbook", windows = "T:/chartbook" }
read_only = true

[pipelines."acme/hidden"]
disabled = true

[policy.required]
project = ["description", "maintainer", "repo_url"]
```

The first store that is not `read_only` is the default destination. `pipelines` routes writes, including writes to several stores; reads choose newest snapshots across all stores, within a repository. `snapshot --store NAME` overrides the destination once. `read_only` prevents writes; `chartbook store add` sets it by itself for a store whose folder the user may not write to. Relative folders are relative to this file. Missing named folders are stores that cannot be reached, never silently created. Duplicate locations are rejected. `CHARTBOOK_STORE` means exactly one isolated store.

`[pipelines."ID"]` accepts only `disabled`, `repository` and `first_commit`. There are no member globs or working-folder entries. A pipeline enters by snapshot; a store enters with `chartbook store add NAME URL`. Use `catalog migrate` for the old format. Diagnostics compare snapshots' indexes against the catalog policy.

For local development, `chartbook.links.toml` in a consumer explicitly maps upstream IDs to working folders. Reads warn, the build records link provenance, and snapshots refuse until the file is removed and the build has made its files again without it (delete what the linked build made first: doit leaves a file that is there as it is). Frozen runs and CI ignore it. Never commit it.

## Required Fields

The v2 format makes everything optional. One rule: **a write-up is `docs_path`
(a markdown file) or `docs` (inline markdown), never both**. Give each chart and
each dataframe one; ChartBook recommends it. Anything required comes from a `[policy]` section, the catalog's or a lone pipeline's
own, not the format. `[policy.required]` lists fail `chartbook run --check`;
`[policy.recommended]` lists (ChartBook's recommended fields for a kind it leaves
out) are warnings. `[policy] mode` is no longer read. One thing is required with no
policy: a chart names its dataframes in `depends_on` (`depends_on = []` for one drawn
from no data; `charts = []` under `[policy.required]` asks nothing).

Practical notes:

- A dataframe needs `path` (its parquet file) for `data.load` and the data
  glimpse tooling to work.
- A chart needs `path` (its HTML file) to render on the site, or `data` and `y`:
  then ChartBook draws it.

**Minimal dataframe example:**

```toml
[dataframes.my_data]
name = "My Dataset"
description = "Brief description"
path = "_data/my_data.parquet"
docs = "Detailed documentation about this dataset, its columns, and usage."
```

**Minimal chart example:**

```toml
[charts.my_chart]
name = "My Chart"
description = "Brief description"
depends_on = ["dataframe/my_data"]
path = "./_output/my_chart.html"
docs_path = "./docs_src/charts/my_chart.md"
```

**A chart written as text, which ChartBook draws:**

```toml
[charts.yields]
name = "Treasury yields"
caption = "Daily, constant maturity."
data = "dataframe/treasury_yields"
y = ["dgs10", "dgs2"]
```

- `x` is the dataframe's `date_col` unless written. It holds dates or numbers; bars stand over names too.
- `y` is a list of columns of one unit, or a row each: `y.two = { column = "dgs2", label = "2-year" }`.
  A row may be a formula: `y.slope = "dgs10 - dgs2"`, or `{ formula = "100 * (dgs10 - dgs2)", unit = "bps" }`.
  A name with a space, a sign or a digit at its start goes by a short one in it (SKILL.md, Charts).
- `y2` takes the same, and is read on a second axis, on the right. `y` and `y2` have at most 8 lines together.
- `type = "bar"` draws `y` as bars. `y2` is always lines.
- `y_scale = "log"` draws a log vertical axis (lines only, no `y2`, refuses values `<= 0`).
- `pivot = { on = "country", values = "spread" }` reshapes a single-key long table wide before drawing.
- `shade = [...]` draws explicit vertical (`x`), horizontal (`y`), or `(start, end)` dataframe bands (at most 2 entries).
  A time of day has a zone (`2026-01-05T09:30:00-05:00`) where the chart's dates have one, and none where they have none.
- `sources_line = "..."` replaces the line of sources.

**A claim that shows a chart, with limits of its own:**

```toml
[claims.slope]
body = "The curve steepened through 2026."
shown_by = [{ asset = "chart/yields", x_range = ["2024-01", "2026-12"] }]
```

`shown_by` adds the chart to the end of the claim's text. It takes `y_range = [-1, 1]`, `y2_range` and
`caption` (in place of the chart's title) too, and a plain name for a chart or a table that is shown whole: `shown_by = ["chart/yields"]`.

### Notebooks

The notebook name is automatically inferred from the first `# Heading` in the
notebook. Set `name` explicitly to override. Set `publish = false` (on any
asset) to keep it out of `chartbook publish` and shared catalogs.

```toml
[notebooks.my_notebook]
description = "What this notebook does"
path = "_output/my_notebook.ipynb"
```

## Chart Field Reference

| Field | Description |
|-------|-------------|
| `name` | Human-readable chart name |
| `description` | Brief description |
| `depends_on` | Assets this chart depends on, e.g. `["dataframe/sales_data"]` |
| `tags` | List of topic tags |
| `frequency` | Daily, Weekly, Monthly, Quarterly, Annual |
| `observation_period` | When measurement taken |
| `release_lag` | Delay until data available |
| `release_timing` | When data is typically released |
| `seasonal_adjustment` | None, X-13ARIMA-SEATS, etc. |
| `units` | Units of measurement |
| `series` | List of data series names |
| `start_date` | Start date of the data series |
| `mnemonic` | Short identifier |
| `date_cleared_by_iv_and_v` | Internal validation date |
| `last_legal_clearance_date` | Legal review date |
| `last_cleared_by` | Approver name |
| `publications` | List of previous uses |
| `path` | Path to the HTML chart file (none for a chart written as text, nor a `preview_path`) |
| `preview_path` | A picture of it that LaTeX reads: `.pdf`, `.png`, `.eps` or `.jpg` |
| `caption` | The note under the chart, printed as `Note: ...` |
| `sources_line` | The whole line of sources, in place of the one that ChartBook writes |
| `keep` | `true` keeps every version of it in the store; `chartbook restore` puts it back (the only value; leave it out otherwise) |
| `excel_path` | Path to Excel file |
| `docs_path` | Path to documentation file (mutually exclusive with `docs`) |
| `docs` | Inline markdown documentation (mutually exclusive with `docs_path`) |

## Dataframe Field Reference

| Field | Description |
|-------|-------------|
| `name` | Human-readable name |
| `description` | Brief description |
| `sources` | List of data sources |
| `providers` | List of providers |
| `provider_links` | Provider URLs |
| `access_types` | Access types per source |
| `contact_required` | Contact requirements per source |
| `pre_approved` | Pre-approval status per source |
| `license` | License agreement |
| `license_expiration` | License expiry |
| `provider_contact` | Contact information |
| `restrictions` | Usage restrictions |
| `pull_method` | Data collection method |
| `tags` | List of topic tags |
| `date_col` | Date column name |
| `path` | Path to Parquet file or glob pattern (e.g., `_data/**/*.parquet` for hive-partitioned data) |
| `keep` | `true` for an output that cost money or compute to make: every version stays in the store, `chartbook restore` puts it back on disk, and `chartbook run` stops before remaking it. Also on notebooks, notes, models (a trained model's weights) and files assets |
| `lock_output` | `true`/`false` to opt any file-backed asset in or out of `chartbook.lock`'s `outputs` half, or `"bytes"` (dataframes only) for an exact byte-for-byte `content_hash` match; only dataframes are locked without it, and `lock = true` (what pipelines that depend on this one pin) does not change that; disallowed on `claims` and `tables` |
| `excel_path` | Path to Excel file |
| `docs_path` | Path to documentation file (mutually exclusive with `docs`) |
| `docs` | Inline markdown documentation (mutually exclusive with `docs_path`) |

## Files Assets: `[files]`

Files that are not tables, whatever is inside: an archive of gzipped JSON
lines kept in its source's format, a corpus of text or HTML, PDFs, images,
`.npy` arrays, a SQLite or DuckDB file, a vendor's zip kept byte for byte.
ChartBook moves, versions and documents the bytes and never reads them, but
for a short preview on the page. Do not declare such files under
`[dataframes]`: a dataframe is a table `data.load` reads.

```toml
[files.earnings_releases]
name = "Earnings Releases"
description = "The API's earnings releases, one file a quarter, as it sends them."
path = "./_data/archive/EARNINGS_RELEASE_*.jsonl.gz"   # a file, a folder, or a glob
sources = ["Vendor API"]
providers = ["Vendor"]
license = "Licensed to the department"
restrictions = "Research use only"
tags = ["Earnings"]
docs_path = "./docs_src/files/earnings_releases.md"
keep = true
```

| Field | Description |
|-------|-------------|
| `path` | Required. A file, a folder (every file under it) or a glob |
| `docs_path` / `docs` | Its write-up: what is in the files and how to read them (one or the other) |
| `name`, `description`, `tags`, `sources`, `providers`, `provider_links`, `license`, `license_expiration`, `restrictions`, `pull_method` | As for a dataframe |
| `keep` | `true` keeps every version in the store, as for a dataframe |

Its address is `file/<name>` (another pipeline's: `<dep>:file/<name>`).
`assets.path("file/x")` is the path as declared; `assets.files("file/x")` the
files, sorted; `assets.index("file/x")` a LazyFrame of them (`path`,
`size_bytes`, `sha256`, and a column per `key=value` folder). Both work for a
dataframe of many parts too. `chartbook path file/x --files` prints the
files. `chartbook run` fails when its build leaves the path matching no file;
`chartbook run --check` lists it as `not built yet`, which is no problem there.

## Site Directory (Custom Pages)

The `site_dir` field in `[project]` adds custom markdown pages alongside
auto-generated ChartBook documentation. It defaults to `./docs_src/site/` and
is auto-enabled when that directory exists — no configuration needed.

### Configuration

```toml
[project]
name = "My Pipeline"
site_dir = "./docs_src/site/"   # optional — this is the default when the directory exists
```

### Directory Layout

```
docs_src/
├── charts/                # Chart doc fragments (docs_path targets)
├── dataframes/            # Dataframe doc fragments (docs_path targets)
└── site/                  # Custom site pages (site_dir)
    ├── index_toc.md       # Controls how pages appear in the index toctree
    ├── methodology.md     # Custom page
    ├── data-sources.md    # Custom page
    ├── guides_toc.md      # Sub-toctree for nested pages
    └── guides/
        ├── getting-started.md
        └── faq.md
```

Convention: chart/dataframe doc fragments live in `docs_src/charts/` and
`docs_src/dataframes/`; custom site pages live in `docs_src/site/`. The
`site_dir` default is deliberately not `./docs_src/` itself, because
`site_dir` auto-discovers every `.md` file recursively and would publish each
fragment twice.

### How It Works

1. **`index_toc.md`**: If present, its content is injected into the generated index page as a toctree block. Example:

   ````markdown
   ```{toctree}
   :maxdepth: 1
   :caption: Project Documentation

   methodology
   data-sources
   guides_toc.md
   ```
   ````

2. **Auto-discovery fallback**: If `index_toc.md` is absent, ChartBook auto-discovers all `.md` files in the site directory and generates a toctree automatically.

3. **Reserved namespace**: The site directory must not contain a `cb/` subdirectory, as `cb/` is reserved for auto-generated ChartBook content (charts, dataframes, pipelines, notebooks, diagnostics).

4. **File placement**: Site pages are copied to the root of the built docs directory, alongside the `cb/` directory containing auto-generated content.

### `cb/` Namespace

All auto-generated ChartBook content is placed under a `cb/` subdirectory in the built documentation:

```
docs/                        # Built output
├── cb/                      # ChartBook auto-generated content
│   ├── charts/              # Individual chart pages
│   ├── dataframes/          # Dataframe documentation
│   ├── pipelines/           # Pipeline README pages
│   ├── notebooks/           # Rendered notebooks
│   └── diagnostics.md       # Metadata diagnostics
├── methodology.md           # Custom site pages (from site_dir)
└── index.md                 # Landing page
```

## Hive-Partitioned Data Configuration

Use glob patterns in the dataframe `path` field for hive-style partitioned
datasets:

```toml
[dataframes.partitioned_data]
name = "Partitioned Dataset"
description = "Data partitioned by year and month"
path = "./_data/partitioned/**/*.parquet"
date_col = "date"
docs = "Hive-partitioned dataset with year/month partitions."
```

Polars `scan_parquet` handles glob patterns natively with automatic hive partitioning. Partition columns (e.g., `year`, `month`) are automatically added to the LazyFrame. Every `format=` of `data.load` reads a glob: `"pandas"` and `"polars_eager"` collect the LazyFrame. The dataframe's page lists its parts, each with its size and rows, and the partition keys and their values; `assets.files("dataframe/partitioned_data")` gives the files, to read one at a time.

## The File's Format

A dataframe's file is parquet, CSV/TSV, JSON lines (NDJSON, gzipped or not) or Arrow IPC (Feather). The path's ending says which: `.parquet`; `.csv`, `.tsv`, `.csv.gz`, `.tsv.gz`; `.jsonl`, `.ndjson`, `.jsonl.gz`, `.ndjson.gz`; `.arrow`, `.feather`, `.ipc`. Anything else, a folder included, is parquet unless `format` says otherwise:

```toml
[dataframes.vendor_prices]
path = "./_data/vendor/prices.txt"
format = "csv"                                   # "parquet" | "csv" | "jsonl" | "ipc"
read_options = { separator = ";", schema_overrides = { zip = "String" } }
docs = "The vendor's daily drop, kept as delivered."
```

- `read_options` are for CSV and JSON lines, by polars' names: `separator`, `has_header`, `quote_char`, `skip_lines`, `null_values`, `decimal_comma` (CSV), and `schema_overrides`, `infer_schema_length` (both; 20480 rows by default in both engines). `data.sql` gives DuckDB the same ones under its own names, meaning the same; polars' `comment_prefix` and `skip_rows` are not taken. A parquet or Arrow IPC file takes none.
- An unknown `format`, an option not in that list, or one of the wrong type stops the manifest from loading; an override of a column the file lacks is refused when it is read.
- A JSON lines file's `schema_overrides` are cast by polars after the read, and `data.sql` hands DuckDB that frame (so `data.ref` of such a file, like an Arrow IPC one, raises). A CSV file with no header has columns `column_1`, `column_2`, … in both engines.
- A folder's Hive keys are those below it that every file has; a file's own column of a key's name is kept. Each JSON lines file of a glob is inferred from its own lines, and the files read under all their columns. With `format` given, a folder whose files lack its endings is read as the files with its most common ending, a `README` or `schema.json` passed over.
- `data.load` reads the schema when called: a file not built raises `FileNotFoundError`, and a file that is not its format raises `UnreadableTableError` naming the format and the reader's reason.
- A file that is not a table belongs under `[files]`, not `[dataframes]`.
