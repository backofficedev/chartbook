# Configuration Guide

chartbook uses a TOML configuration file (`chartbook.toml`) to define your project metadata, charts, dataframes, and pipelines. This page is the reference for **format v2**; the reasoning behind the design lives in {design}`toml-format-v2`.

## Configuration File Structure

A **pipeline** manifest has one metadata table plus entity sections:

```toml
[project]          # Project metadata (all fields optional)
[charts]           # Chart definitions
[dataframes]       # Dataframe definitions
[tables]           # Tables: a display file, its data, or both
[notebooks]        # Jupyter notebook references
[notes]            # Additional documentation notes
[models]           # Trained models
[files]            # Files that are not tables: archives, text, PDFs, images
[claims]           # Statements and numbers checked against your prose
[dependencies]     # Other pipelines this one reads from
```

A **catalog**, in `catalog.toml`, has project metadata and stores:

```toml
[project]          # Project metadata
[stores]           # Named store locations
[pipelines]        # Optional disabled/repository notes
[policy]           # Optional: metadata policy for snapshot diagnostics
```

Each of these files, and `~/.chartbook/settings.toml`, `chartbook.lock` and `chartbook.links.toml`, is UTF-8 text. A byte-order mark at its start ("UTF-8 with BOM", as Windows PowerShell 5.1's `-Encoding utf8` and Visual Studio save) is read past. A file saved in another encoding (PowerShell 5.1's `>` and `Out-File` write UTF-16) is refused by every command, in one line that names the file and says to save it as UTF-8. A project's `.env`, which `chartbook.env` reads, is taken the same way, and is said only where a value is asked of it.

## Project Types

The file's name says what it is:

- `catalog.toml` → **catalog**
- `chartbook.toml` → **pipeline**

A `chartbook.toml` with a `[pipelines]` or `[stores]` table, or `type = "catalog"`, is a catalog from before 0.4, and is refused. Where it holds nothing of a pipeline's, the refusal gives the line to run: `chartbook catalog migrate`. An explicit `type` in `[project]` is allowed where it agrees with the file's name; `type = "pipeline"` in a `catalog.toml` is refused.

## The `[project]` Table

Every field is optional. Types and defaults:

| Key | Type | Default |
|-----|------|---------|
| `type` | `"pipeline"` or `"catalog"` | from the file's name (see above) |
| `id` | `scope/name` or bare `name` | derived from the git remote and the folder (see [Pipeline Identity](#pipeline-identity)) |
| `name` | string | directory name |
| `description` | string | `""` |
| `maintainer` | string | first entry of `contributors` |
| `contributors` | array of strings | `[]` |
| `repo_url` | string | the repo's git `origin` remote, as a web address; `""` if there is none |
| `site_url` | string | `file://` path to the local built docs |
| `readme` | path | `"./README.md"` |
| `copyright` | string | current year |
| `logo` | path | bundled default |
| `favicon` | path | bundled default |
| `os_compatibility` | array of strings | `[]` |
| `build` | string (multi-line allowed). The same as `build` in {ref}`[scripts] <scripts>` | `""` |
| `requires_chartbook` | a version specifier, as a pip requirement has it after the name: `">=0.5.0"`, `">=0.5,<0.7"`. Every command that acts on the manifest (renders, builds, runs, pins, snapshots, restores, checks, reads data) stops first when the ChartBook running does not meet it, and says how to install one that does; in a catalog, a member's stops the catalog, and the message names `chartbook catalog disable` to leave it out meanwhile. `chartbook trust`, `store gc` and `init` do not read it. A bare version (`"0.3.0"`) or the whole requirement (`"chartbook>=0.3"`) is refused with the specifier to write. `chartbook init` writes it. `chartbook pin`, `pin --update` and `add` raise it when they leave a `chartbook.lock` that an earlier ChartBook cannot read (version 2, which began with 0.6.0): `">=0.5.0"` becomes `">=0.6.0"`, and `">=0.5,<0.7"` becomes `">=0.6.0,<0.7"`, in place, with the rest of the file as it was; the command says so. `chartbook run` and a read write no manifest, and say that `chartbook pin` raises it; `chartbook run --check` fails on such a lockfile under a line that admits an earlier one. A manifest without the key is left without it, and so is one whose lockfile git ignores while it does not ignore the manifest. A ChartBook older than 0.2.0 does not know it and warns of an unknown key | `""` (any) |
| `site_dir` | path | `"./docs_src/site/"` when that directory exists |
| `scratch` | path inside the pipeline: where `data.scratch()` puts throwaway files, which are not assets and ignore themselves in git. Not at or inside a declared dataset, files asset or model, nor where a glob's folders reach (`./_data/**/*.parquet` reaches `_data/_scratch`), whose files it would join and go to the store with; and not holding one, which deleting the scratch folder would delete. Such a value is refused, and so is `data.scratch()` when the default would be there (name one outside, e.g. `"./_scratch"`) | `"./_data/_scratch"` |
| `enable_data_download` | bool | `false` |
| `includes` | list of paths or globs: more files of asset tables, of any kind (`[claims.*]`, `[tables.*]`, `[charts.*]`, …). Paths inside them are relative to the pipeline's folder. An included file holds asset tables only (no `[project]`, no `[[review]]`, no `includes` of its own), and a name may not be declared twice. `claims = [...]`, its name before 0.7.0, is refused with a message to rename it | `[]` |
| `reviews` | list of paths or globs: the review files to read ({doc}`../guide/reviews`) | `["./reviews/*.toml"]` when that folder exists |
| `tex_files` | list of paths or globs: LaTeX files whose `\cbcheck` citations `chartbook run --check` checks, in this order ({doc}`../guide/claims`) | `[]` |

Each field has the one type the table gives, and a value of another type is refused by `chartbook run --check` and `chartbook docs build` (a `catalog build` leaves that version's site out, with a warning): the error names the file, the table and the key, says what the value is, and shows the form to write. Nothing is guessed. `chartbook run` builds such a pipeline and then fails, saying its checks were not run and why (an upstream that `--upstream` builds on the way gets a `warning:` line instead); a read does not check it; and a snapshot of such a manifest is made with its bytes and documents but records no index, and says so (`index not recorded: …`); what this page says "does not load" below is refused in the same places. A list is written in brackets even with one item: `contributors = "Alice Smith"` is refused, not read as a list of one (it would otherwise be read letter by letter); write `contributors = ["Alice Smith"]`. The same holds in every table below: `path`, every `*_path` and `docs` are strings, and `tags`, `sources`, `providers` and `provider_links` are lists of strings.

Unknown keys in `[project]` produce a warning naming the closest known key, so typos don't silently become dead metadata.

`name`, `maintainer` and `copyright` are written into the site's Sphinx configuration, so each is one line of letters of any script (`Jiří Novák`, `Łukasz`, `金利`), digits, spaces, the punctuation `-_.,!?&:'` and the copyright sign `©`, at most 200 characters. `chartbook docs build` refuses anything else, a line break, a quotation mark or a parenthesis included, before it builds anything, and names the file, the field and the first character it does not take. A catalog's `name` is held to the same rule, and so is `chartbook catalog init --title`.

A fully populated pipeline:

```toml
[project]
name = "CRSP Treasury"
description = "Treasury Securities Data from CRSP"
maintainer = "Jeremy Bejarano"
contributors = ["Jeremy Bejarano"]
repo_url = "https://github.com/ftsfr/crsp_treasury"
os_compatibility = ["Windows", "Linux", "macOS"]

[scripts]
build = "doit"
```

The **minimal** valid pipeline manifest is an empty file beside a `README.md` (the default of `[project] readme`, which `chartbook run --check` looks for) — its presence alone marks a directory as a chartbook pipeline. In practice you'll usually want at least:

```toml
[project]
name = "My Pipeline"
```

### Build commands

`build` is the command that builds the pipeline. It is a single string with **shell-script semantics**: a multi-line value is one script, so environment state carries across lines:

```toml
[scripts]
build = """
module load anaconda3/2024.02
conda activate myenv
doit
"""
```

On Windows the lines go in a batch file, and a line that runs another batch file, as `conda activate` does (`conda.bat`), must begin with `call`, or the lines after it do not run: `call conda activate myenv`.

It is shown on the pipeline's documentation page, and {ref}`chartbook run <chartbook-run>` executes it. `build` in `[project]` means the same and is still read; {ref}`[scripts] <scripts>` is where it and any other named command go.

(pipeline-identity)=
## Pipeline Identity

Every pipeline has a canonical ID, ideally scoped: `scope/name` (e.g. `ftsfr/crsp_treasury`). An explicit `id` in `[project]` always wins. Otherwise the ID is derived from the pipeline's repository, by one rule:

- **At the top of a git repository with a remote**, the pipeline is named after the repository: its `repo_url`, or else its git `origin` remote, `https://github.com/ftsfr/crsp_treasury`, gives `ftsfr/crsp_treasury`, whatever the folder it is in is called. A clone from that address into another folder, a git worktree of it and a renamed folder are the same pipeline.
- **In a subfolder of such a repository**, the scope comes from the remote and the name from the subfolder: `yield-curve/` in `github.com/acme/monorepo` is `acme/yield_curve`.
- **With no remote**, the folder's name, bare: `first-pipeline/` is `first_pipeline`. A clone of a folder on disk has that folder's path for its remote, which names no repository, so it takes its own folder's name too. A folder outside any git repository that sets `repo_url` takes the scope from `repo_url` and the name from the folder: `scope/folder`.

The remote may be written in any form git takes (`https://`, `ssh://`, `git@host:path`, `host:path`, with any user), and gives one ID however it is written: the scope in lowercase, and the name written as a folder's is, in lowercase with `_` for `-` and spaces (`github.com/Acme/CRSP-Treasury` is `acme/crsp_treasury`). The ID is the last two parts of the address's path, so a GitLab subgroup gives its last group (`gitlab.com/grp/sub/rates` is `sub/rates`), an Azure DevOps address `_git/<repository>` (https) or `<project>/<repository>` (ssh), and a name of nothing but dots gives the folder's; set `id` for any of these. An SSH host alias from `~/.ssh/config` (`git@github.com-work:acme/rates.git`) is another host: the ID is the same, `acme/rates`, but its address is not `github.com`'s, so snapshots made through it are taken for another repository's wherever a dependency keeps to one.

**What a changed ID is not followed through.** `chartbook pin --update` and `chartbook run --check` say when a dependency's ID has newer snapshots under another ID of the same repository, and name the entry to write. They do not follow it when the repository moved to another address while a folder on this machine is still checked out at the old one, or when a pipeline in a subfolder of a repository moved to another subfolder; give the dependency's new ID by hand then. On the command line, `chartbook run --check` and `chartbook ls` read a catalog from its folder as you named it, links and all; other commands read it from the folder links lead to.

`repo_url` comes before the remote (one that names no host, such as `"TBD"`, gives way to it), so a fork whose manifest names its upstream's repository keeps the upstream's ID. So does a project copied into a new repository with its manifest, which then claims the original's ID; `chartbook run --check` warns when `repo_url` and the git remote name two repositories, and says what the ID would be without it.

So adding a remote to a pipeline that had none changes its ID, from `first_pipeline` to `testorg/first_pipeline`, and its next snapshot is made under the new one. Whatever goes by the ID goes with it: a catalog's Versions page and a model's versions list the snapshots of each ID apart, and the pipeline's pages in a site move, since their path holds its ID (`cb/pipelines/testorg--first_pipeline_README.html`). A dependency named by the old ID stays at the last snapshot made under it: `chartbook pin` and `chartbook pin --update` say when the store has newer snapshots of the same repository (by its address, or by its first commit where a snapshot records no address, or a clone of it whose remote was set to a new address, as when the repository moves to another owner) and folder under another ID, and name the entry to write, `"first_pipeline" = { id = "testorg/first_pipeline" }`; `chartbook run --check` warns when a catalog's key, or a dependency named by its ID, is not what the pipeline's folder calls itself now. Set `id` to keep one ID whatever happens to the folder or the remote.

Two checkouts of one repository share an ID. Catalogs show the snapshots published to their stores, independently of checkout folders.

Each part of an ID is letters, digits, `.`, `_` and `-`, and names folders on every machine that builds or reads the pipeline (its store folder, its site pages, a cache), so a pipeline's folder is refused an ID with a part Windows cannot name (a snapshot, store or lockfile that already names one is read and built as it is, and `chartbook init` refuses such a project name before it makes anything): one ending in `.`, which Windows drops (`acme/foo.` would share `acme/foo`'s folders), and a device name (`con`, `aux`, `nul`, `prn`, `com0`–`com9`, `lpt0`–`lpt9`, with or without an extension). An ID is at most 200 characters, so that every folder named after it fits the 255 characters a folder's name may have.

A scope derived from a remote is in lowercase, and a reference must be too: `Acme/rates`, as a web page shows the owner, does not find `acme/rates`, and the error suggests it.

Anywhere a pipeline reference is accepted (`data.load`, `chartbook data get-path`, `chartbook data get-docs`), three forms work:

```python
data.load(pipeline="crsp_treasury", ...)                          # bare, if unambiguous
data.load(pipeline="ftsfr/crsp_treasury", ...)                    # canonical
data.load(pipeline="https://github.com/ftsfr/crsp_treasury", ...) # URL, normalized
```

If a bare name matches pipelines in more than one scope, chartbook errors and lists the candidates. See {design}`toml-format-v2` for why identity works this way.

Two extensions of the ID grammar are **reserved**: the parser recognizes them and refuses them with a "not yet supported" error, so they can be given meaning later without changing what any existing ID means.

| Reserved form | Example | For |
|---|---|---|
| `scope/name@rev` | `ftsfr/crsp_treasury@a1b2c3d` | Pinning a revision |
| `registry/scope/name` | `charthub.example/ftsfr/crsp_treasury` | Naming the registry that resolves an ID |

A registry prefix is the first of exactly three components, and looks like a host — it contains `.` or `:`, or is `localhost` (the rule Docker uses). `acme/rates` therefore means the same thing whether or not a registry ever exists, and a two-component ID is always `scope/name`, even if the scope contains a dot. See {design}`asset-graph`.

## `catalog.toml` and several stores

A catalog lists stores, independently of pipeline manifests. See {doc}`../guide/catalogs-and-data` for routing and migration.

```toml
[project]
name = "My Catalog"

[stores.mine]
url = "~/data/chartbook"

[stores.team]
url = { unix = "/shared/chartbook", windows = "T:/chartbook" }
pipelines = ["acme/rates"]

[stores.archive]
url = "/mnt/archive/chartbook-store"
read_only = true

[pipelines."acme/hidden"]
disabled = true

[pipelines."acme/rates"]
repository = "https://github.com/acme/rates"
```

The first store is the default destination. A pipeline in one or several `pipelines` lists is written to those stores; reads always search all stores, with newest snapshots chosen within a repository. `read_only` prevents writes. A relative URL names a folder relative to this file. Duplicate locations are rejected. `CHARTBOOK_STORE` overrides the catalog with one isolated store. Without catalog stores the settings' `[store] url`, then `~/.chartbook/store`, remain the fallback.

`[pipelines."ID"]` accepts only `disabled`, `repository` and `first_commit`. One ID is one pipeline: where snapshots from several repositories claim an ID, `chartbook ls` and `chartbook catalog build` stop and print, for each of them, the line that says which the catalog shows. The same note says which one a read from no pipeline means (`data.load("acme/rates:yields")` in a script outside any pipeline, or `chartbook path`); inside a pipeline, its `[dependencies]` entry says it. A repository with a remote is named by its address (`repository = "https://github.com/acme/rates"`). One with no remote is told from another by its first commit alone, so it is named by that, in full: `first_commit = "4f2a91c…"`, which `git rev-list --max-parents=0 HEAD` prints in the pipeline's folder. Amending the first commit of a pipeline with no remote, or running `git init` in its folder anew, makes its next snapshot one of another repository, and `chartbook snapshot` says so when it makes it, with the line to write. Working-folder paths and member globs are replaced by snapshots. Use `chartbook catalog migrate` to upgrade a former catalog file. `chartbook.links.toml` beside a consumer's manifest supplies explicit local working-copy overrides; never commit it. The `.gitignore` that `chartbook init` writes lists it; in a pipeline made another way, add `/chartbook.links.toml` to its `.gitignore`.

(config-policy)=
## `[policy]` — What a Pipeline Must Say

The format itself is permissive. **What a pipeline must say is a policy**, and usually your
catalog's. A policy has two lists of fields per kind of asset:

```toml
[policy.required]                 # missing → `chartbook run --check` fails
project    = ["maintainer", "repo_url"]
models     = ["name", "depends_on", "docs"]

[policy.recommended]              # missing → a warning
charts     = ["units", "frequency"]
```

What a policy writes is all it asks. Nothing is required that a `[policy.required]` list does not
name. A kind left out of `[policy.recommended]` keeps ChartBook's recommended fields
(`maintainer`, `sources`, `units` and so on); `charts = []` turns them off for charts. Without a
`[policy]` section nothing is required and ChartBook's recommended fields are warnings.

Each list is a list of field names, in brackets; `project = "description"` is refused, not read as
one name (nor as its letters), and the error shows the form to write. In a list, `docs` means "a
write-up", and is satisfied by either `docs` or `docs_path`. In the `project` list, `build` means
the build script: `[scripts] build`, or `[project] build`, the old place, which is still read. A
missing one is named `[scripts] build`. `[policy] mode`, from earlier versions, is no longer read;
ChartBook warns once and ignores it.

A pipeline may have a `[policy]` section of its own. It says what that pipeline holds itself to
when it is checked by itself. Inside a catalog, the catalog's policy applies and the pipeline's is
ignored: whoever gathers the pipelines together decides what they must say.

**Review and unit rules.** `[[policy.reviews]]` says which current reviews a kind of asset needs,
and `[policy.units] require_units = true` asks for a unit on every numeric claim and table value
and declared series (a list, `["claims", "tables", "series"]`, picks which). Like a required field,
a rule a policy writes is a requirement: `chartbook run --check` and `chartbook audit --check` fail
on any finding.

```toml
[[policy.reviews]]
kinds = ["claim", "chart"]        # asset kinds the rule covers
scope = "value"                   # "value" or "definition"
min_count = 1
match = { reviewer_type = "human", role = ["ivv", "lead"], verdict = "approved" }
label = "Human sign-off on the current numbers"
```

`match` compares the free-form fields of current reviews: equal values, or any entry of a list. A
rule covers the pipeline's own assets and the dependency assets `chartbook.lock` pins.

**Reviews of a dependency.** `[policy.dependencies] reviews` says whose reviews count for a
dependency's assets:

```toml
[policy.dependencies]
reviews = "own"     # default: only reviews in this repository count
# reviews = "adopt" # the reviews each dependency commits of its own assets count too
```

With `"adopt"`, a dependency's reviews are read at the commit `chartbook.lock` pins, and judged
against the pinned assets. A review of the whole dependency (`chartbook review add acme/rates`)
counts under either setting. See {doc}`../guide/reviews`.

To enforce a pipeline's policy in CI, run {doc}`chartbook run --check <cli>`. `chartbook run
--check --policy FILE` replaces its own policy; otherwise the machine catalog's policy supplies a
fallback. Catalogs compare stored metadata with their `[policy]` on the Diagnostics page. A catalog
never checks working folders, and building the docs never stops on a policy.

(config-universal)=
## Keys Every Asset Takes

Every kind of asset, `[dataframes]`, `[charts]`, `[tables]`, `[notebooks]`, `[notes]`, `[models]`, `[files]` and `[claims]`, takes these keys:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | left out (a notebook's is its first heading) | Display title |
| `description` | string | left out | One line |
| `tags` | list of strings | `[]` | For filtering and grouping |
| `depends_on` | list of references | `[]` | What the asset was made from. Each reference names its kind: `"dataframe/yields"`, `"chart/curve"`, `"claim/peak_10y"`, or `"acme/rates:dataframe/yields"` for an asset of a pipeline in {ref}`[dependencies] <dependencies>`. Whole assets only, no `#part`; a local name must be declared, and a cycle is an error |
| `verified_by` | list of tables | `[]` | Tests that back the asset: `{ tool = "pytest", target = "…" }`, `{ tool = "command", run = "…" }`, `{ tool = "lean", file = "…", theorem = "…" }` ({doc}`../guide/reviews`) |
| `publish` | `true` or `false` | `true` | `false` leaves the asset out of `chartbook publish` and of a catalog's site. It is still snapshotted, so your own pipelines can read it, and it is on the pipeline's own site. A published page that draws it with `![...](cb:...)` fails `chartbook run --check` |
| `keep` | `true` | left out | Keep every version in the store ({doc}`../guide/keeping-costly-outputs`) |
| `lock` | `true` | left out | A pipeline that depends on this one pins it in its `chartbook.lock` ({ref}`lock = true <lock-true>`) |

Keys from before 0.7.0 are refused in a working folder, each with the line to write instead: `dataframe` on a chart, `trained_on` on a model, `inputs` on a dataframe and `derived_from` on a claim are all `depends_on` (`dataframe = "yields"` becomes `depends_on = ["dataframe/yields"]`), and a notebook's `publishable` is `publish`. A snapshot made by an earlier ChartBook is still read.

## `[charts]` — Chart Definitions

```toml
[charts.revenue_trend]
name = "Revenue Trend Analysis"
description = "Monthly revenue trends with seasonal adjustments"
depends_on = ["dataframe/revenue_data"]   # what it is drawn from
tags = ["Revenue", "Financial", "Monthly"]
frequency = "Monthly"
observation_period = "Month-end"
release_lag = "15 days"
release_timing = "Mid-month"
seasonal_adjustment = "X-13ARIMA-SEATS"
units = "USD Millions"
series = ["Gross Revenue", "Net Revenue"]
start_date = "1/1/2020"
mnemonic = "REV_TREND"
publications = [
    "[Q4 Report 2024, p15](https://example.com/reports/q4-2024)",
]
date_cleared_by_iv_and_v = "2025-01-15"
last_legal_clearance_date = "2025-01-15"
last_cleared_by = "Legal Team"
path = "./_output/revenue_trend.html"        # the chart's HTML file
excel_path = "./excel/revenue_trend.xlsx"    # optional Excel version
docs_path = "./docs_src/charts/revenue_trend.md"
```

A chart's `depends_on` names the data it draws (see {ref}`config-universal`), and one of `docs_path` (a markdown file) or `docs` (inline markdown, usually a multi-line string) gives its write-up; not both.

`keep = true` says every version of the chart is kept in the store; it is the one value the key takes, and it is left out otherwise. The same key goes on an asset of any kind: {doc}`../guide/keeping-costly-outputs`.

(lock-true)=
`lock = true` says a pipeline that depends on this one pins the chart in its `chartbook.lock`. It is the one value the key takes, and it is left out otherwise. A dataframe, a model, a claim and a table with data (a `.csv`, a `.toml` or `data`) are in a lockfile whatever the key says, since they are what code reads. A chart, a display-only table, a notebook, a note or a files asset is in it only with the key: each is drawn from the data, and drawn anew by every build, so a pin of its bytes can be met only by someone who shares a store with whoever pinned it. Without the key it is read from the snapshot the lockfile names, and not pinned ({ref}`chartbook pin <chartbook-pin>`). (A pipeline that depends on this one as a `git` repository pins every asset of it, with the key or without.) Use it for a file that is an input and not an output, a spreadsheet of parameters kept by hand, say:

```toml
[files.parameters]
path = "./_data/parameters.xlsx"
lock = true
```

There is no setting for a whole kind.

## `[dataframes]` — Dataframe Definitions

A dataframe is in one place: a file (`path`), or a table or a query in one of the pipeline's {ref}`[sources] <sources>` (`source` with `table` or `query`). `path` points at the file — a single file, a folder of parts, or a glob pattern for hive-partitioned data — stored as parquet, CSV, JSON lines or Arrow IPC ({ref}`formats`):

```toml
[dataframes.revenue_data]
name = "Revenue Dataset"
description = "Comprehensive revenue data with geographic breakdowns"
sources = ["Internal Sales System", "Finance Database"]
providers = ["Sales Team", "Finance Team"]
provider_links = ["https://internal.company.com/sales"]
access_types = ["Internal"]
contact_required = "No"
pre_approved = "Yes"
license = "Internal Use Only"
license_expiration = "2025-12-31"
provider_contact = "data-team@company.com"
restrictions = "Internal analytics only"
pull_method = "SQL query via Python"
tags = ["Revenue", "Sales", "Financial"]
date_col = "date"
path = "./_data/revenue_data.parquet"
excel_path = "./_data/revenue_data.xlsx"
docs_path = "./docs_src/dataframes/revenue_data.md"
```

Hive-partitioned data:

```toml
path = "./_data/revenue_data/**/*.parquet"
```

A dataset kept as one file a period is a glob too, so that a new year's file is part of it:

```toml
path = "./_data/transcripts_*.parquet"
```

`chartbook run --check` warns when a `path` names one such file (`transcripts_2026.parquet`) and no asset declares the rest ({ref}`chartbook run --check <chartbook-check>`, "One file of a set").

A glob, like a folder, is one dataframe, and `data.load` reads it in every `format=` it offers. As with charts, exactly one of `docs_path` / `docs` is required.

(formats)=
### The file's format: `format` and `read_options`

A dataframe's file is parquet, CSV or TSV, JSON lines (NDJSON, gzipped or not) or Arrow IPC (Feather). The ending of its `path` says which:

| `format` | Endings |
|---|---|
| `"parquet"` | `.parquet` |
| `"csv"` | `.csv`, `.tsv`, `.csv.gz`, `.tsv.gz` |
| `"jsonl"` | `.jsonl`, `.ndjson`, `.jsonl.gz`, `.ndjson.gz` |
| `"ipc"` | `.arrow`, `.feather`, `.ipc` |

A dataset of many files is declared as a folder, `path = "./_data/articles"`: polars writes it with `write_parquet(data.path("articles"), partition_by="year")`, and `data.path` gives the folder to write into, made if it is not there yet. A glob, `./_data/articles/**/*.parquet`, reads the same, for a layout that needs one, but is not a place to write. A path whose ending names none (a folder, Hive's `000000_0`, a `.txt`) is parquet, unless `format` says otherwise. A folder is read as the files in it of its format, passing over any named with a leading `.` or `_`. When its entry gives `format` and none of its files has that format's ending, it is read as the files with the ending most of its files have, passing over what is plainly not a table (a `README`, a `schema.json`, a `.md`): a folder of `.dat` files is read as CSV. A folder of parquet with nothing else in it is handed to polars whole, as it always was. A folder's Hive `key=value` folders become columns for parquet and Arrow IPC: those below it that every file has, and none above it, with the types and values polars gives them (`year=2024` a whole number, `date=2024-01-01` a date), in both engines. A filter on a key reads only the files it names, unless a `key=value` folder is above the one declared: its files are then read whole and given their keys one by one, and a file's own column of that key's name is kept as it is. A file or folder below a declared path is itself, whatever its name holds: a `[`, `*` or `?` in it (`tag=[draft]`, `a[1].parquet`) is not a glob. A declared path whose own parts name one (`./_data/[raw]`) is refused: `chartbook run --check` fails it, and `chartbook snapshot` stops on it, each saying to rename it. Polars reads no such columns from CSV or JSON lines, and DuckDB is told to read none either.

`read_options` gives the reader of a CSV or JSON lines file its options. `data.load()`, the page and the index pass them to polars (`pl.scan_csv`, `pl.scan_ndjson`) by these names, and `data.sql()` passes them to DuckDB under its own, each so that it means the same there:

```toml
[dataframes.vendor_prices]
path = "./_data/vendor/prices.txt"     # delivered as it is, with an ending that says nothing
format = "csv"
read_options = { separator = ";", skip_lines = 1, schema_overrides = { zip = "String" }, null_values = ["NA"] }
docs = "The vendor's daily drop, kept as delivered, with a line about the delivery above its header."

[dataframes.earnings_releases]
path = "./_data/archive/EARNINGS_RELEASE_*.jsonl.gz"   # a field a later quarter brings is kept
read_options = { schema_overrides = { event_id = "String" } }
docs = "One nested record per event, a file per quarter."
```

| Option | For | What it is |
|---|---|---|
| `separator` | CSV | One character; `,` by default, a tab for `.tsv` |
| `has_header` | CSV | `true` (the default) or `false`; with none, the columns are `column_1`, `column_2`, …, in both engines and in every polars (an empty name in a header is named so too) |
| `quote_char` | CSV | One character, `"` by default; written twice inside a quoted field, it stands for itself |
| `skip_lines` | CSV | Lines to skip before the header, as lines: a quote in them is not read as one |
| `null_values` | CSV | A string, or a list of strings, read as null besides an empty field; a quoted empty field (`""`) is empty text. One of them in quotes (`"NA"`) is null to polars and text to DuckDB |
| `decimal_comma` | CSV | `true` for `1,5` meaning one and a half |
| `schema_overrides` | CSV, JSON lines | A table of columns and their types: `String`, `Boolean`, `Int8` to `Int64`, `UInt8` to `UInt64`, `Float32`, `Float64`, `Date`, `Datetime`, `Time`. A CSV file's columns are read as these types by both engines, `true` or `false` from the same words (`yes`, `t`, `1`, …). A JSON lines file's are cast to them by polars after the read (text trimmed, a date as `YYYY-MM-DD`, a time with an offset made UTC; a struct or a list is refused), and `data.sql()` hands DuckDB that frame, so that they mean the same there; such a file has no text for `data.ref()`, and DuckDB reads it whole, into memory, for each query, however little the query asks for. A column the file does not have is refused |
| `infer_schema_length` | CSV, JSON lines | How many rows the types are inferred from, in both engines; 20480 by default, DuckDB's own |

A parquet or Arrow IPC file keeps its own schema and takes none. Polars' `comment_prefix` and `skip_rows` are not taken: DuckDB reads a comment, and skips rows, otherwise than polars does. A `format` ChartBook does not read, an option it does not pass on, or one of the wrong type stops the manifest from loading, and `chartbook run --check` says which. Each JSON lines file of a glob or a folder has its types inferred from its own lines, and the files are joined by their columns' names, so a field the later ones bring is kept. What is left to inference is each engine's own: DuckDB finds dates and times in text, keeps the zeros of `00123` as text, and reads a JSON field of numbers and text as JSON, where polars leaves text, reads a number and reads text; give a column its type with `schema_overrides` where the two must agree. A gzipped file is decompressed whole, in memory, each time it is read. A file that is not a table at all is not a dataframe: `[files]`, planned for this release ({design}`plan-0.3.0`), is for it.

`keep = true` marks a dataframe that cost something to make, the output of a paid API run over a corpus, say: every version of it is kept in the store, `chartbook restore` puts it back on disk, and a build that would make it again stops first ({doc}`../guide/keeping-costly-outputs`). It is the one value the key takes.

`date_col` must be the column's name exactly as it is in the data, capitals included. The build warns when the data has no such column.

(sources)=
## `[sources]` — Where Data Lives Besides a File

A dataframe does not have to be a file. It can be a table, or a query, in a **source**: a database the pipeline names.

```toml
[sources.local]
backend = "duckdb"
url = "duckdb:///./_data/local.duckdb"

[dataframes.curve]
name = "Yield Curve"
source = "local"
table = "fed_yield_curve"                 # a table or view that already exists
docs = "The Fed's zero-coupon curve, as a table."

[dataframes.slopes]
name = "Yield Curve Slopes"
source = "local"
query = "select Date, SVENY10 - SVENY02 as slope from fed_yield_curve"   # a view ChartBook names
docs = "The 10-year yield less the 2-year, computed when read."
```

**The rule.** A name resolves to a location. The engine runs the query. Arrow comes back. Polars wraps it. ChartBook never parses, plans or rewrites SQL: it knows *where* a name lives and *which* engine lives there, and puts the name in. The SQL is yours.

| Field | Meaning |
|---|---|
| `backend` | The engine: `duckdb`, or `databricks` (a SQL warehouse, after `pip install chartbook[databricks]`). Another name is refused, unless a plugin provides it, so that nothing guesses |
| `url` | Where the engine's data is, public part only. `duckdb:///./_data/x.duckdb` is a file relative to the pipeline's root; `duckdb:////abs/path.duckdb` is absolute; `duckdb:///:memory:` is nothing on disk. A DuckDB url names the file and nothing else: no host, no user, no options after it. A Databricks url is `databricks://<host>?http_path=<path>&catalog=<c>&schema=<s>`, every part optional; see below |

| On a dataframe | Meaning |
|---|---|
| `source` | Which source it is in. Needed with `table` or `query`; not allowed with `path` |
| `table` | A table or view that already exists there: one to three dot-separated parts |
| `query` | SQL the engine runs when the dataframe is read, in the engine's dialect |

Exactly one of `path`, `table` and `query`. A dataframe in a source has no file, so `data.path()` and `chartbook path` refuse it and say what to use instead.

**Reading one.** `data.load("slopes")` gives a Polars LazyFrame, as for a file. The engine binds the query at once, so a name it does not know is refused then; collecting the frame runs it, and an error only running can find (a cast that fails on one value) is raised then, with the engine's message in it. A warehouse sends the rows a batch at a time when the frame is collected, and `head(n)` with nothing filtered asks it for `n` rows. `data.sql()` runs your own SQL with dataframes named in braces, `data.ref()` gives a dataframe's name in SQL for a query you run yourself, and `data.connect()` is the raw connection. See {doc}`../guide/catalogs-and-data`, "Loading data".

**Credentials never enter the manifest.** A `url` with a user name or a password in it does not load. The machine supplies the rest, in this order: the environment variable `CHARTBOOK_SOURCE_<NAME>_URL` holding a complete URL (`CHARTBOOK_SOURCE_LOCAL_URL` for `local`); `url` under `[local]` in `~/.chartbook/sources.toml`; the manifest's URL alone, which is all a DuckDB file needs. The machine says where the engine is, not which it is: a machine URL for another engine than `backend` is refused. The index and the pages record the manifest's URL only.

**A Databricks source**, an early experiment ({doc}`../roadmap`), takes its workspace and token from the machine: the machine's URL for the source above (`databricks://token:<token>@<host>?http_path=…`), or else `DATABRICKS_HOST` and `DATABRICKS_TOKEN`, Databricks' own variables; `DATABRICKS_HTTP_PATH` gives the warehouse when no URL does, and `auth=oauth` in the machine's URL signs in through the browser instead of a token, once per process. A manifest's URL names no user, no token and no way of signing in. The manifest's host is a check: if the machine names another, the read stops, so that a token is never sent to a host a manifest or another pipeline's record chose. {doc}`../guide/reading-a-warehouse` walks through it, with Databricks Free Edition.

**No writes.** ChartBook runs only `select` in a warehouse, and the SQL you run with `data.sql()` or `data.connect()` is yours. A DuckDB file is opened read-only, afresh for each load, so a rebuilt file is seen on the next call. The pipeline's own tools make the tables (`src/build_duckdb.py` in the `yield_curve` example); ChartBook names them. A LazyFrame from a DuckDB source keeps its own connection while it lives, and DuckDB locks the file against writers for that long: drop the frame before rebuilding the file in the same process. A `:memory:` source is the one exception: it holds nothing but what you put in it through `data.connect()`, so it is one writable connection for the life of the process.

**In the index and on the page.** The dataframe's `location` is `{ "kind": "table", "source", "backend", "identifier" }` or `{ "kind": "query", "source", "backend", "sql" }`. There is no `content_hash`, since a table is not bytes on disk; `definition_hash` hashes the identifier or the SQL, the source it is in, and the described columns, so a changed definition, place or schema shows. A table the engine cannot describe (not built yet, a typo in `table`, SQL that does not bind) gets a warning when the index is built and a record without columns. The page shows the columns, the first rows and, with `date_col`, the first and last date, read from the engine when the site is built; what cannot be read is said on the page, and the site is still built.

**What it does not do.**

- **DuckDB and Databricks.** Snowflake and Postgres are not built. A manifest that names one is refused.
- **A table is pinned as parquet.** A snapshot holds files, so `chartbook snapshot` writes a table or query in a DuckDB file out as a parquet file into the store, and another pipeline reads that copy by name, as it reads any pinned dataframe. A query's rows are written sorted on every column, so that the same rows give the same bytes. A table in `:memory:`, or one whose DuckDB file is not there, is recorded as not built, and the snapshot says why. A table or a query that cannot be read from a DuckDB file that is there stops the snapshot ({ref}`chartbook snapshot <chartbook-snapshot>`). A table or query in Databricks is recorded and not copied, and another pipeline cannot pin it yet.
- **One source per query.** `data.sql()` runs in one engine: the source its tables and queries are in, with any files it names read alongside, if the engine reads files; DuckDB does and a warehouse does not. A query that names two sources is refused.
- A catalog has no `[sources]`.

### Naming columns

Give columns code-friendly names: letters, digits and underscores, starting with a letter, such as `spread_10y_2y` or `dgs10`. Lowercase is safest. Such a name works unquoted in SQL, as an attribute in Python and R, and as part of an address (`term_premium#spread_10y_2y`).

A name for people to read, such as "10Y-2Y Spread", is metadata. Put it in a series table (next section), not in the data. A column called `10Y 2Y Spread` still loads and is still listed, but it has no address of its own until a series table gives it one.

### Documenting a column: `[dataframes.<id>.series.<key>]`

A dataframe with a date column and several value columns holds several time series. To give one of them a name, units and a write-up of its own, add a series table under the dataframe:

```toml
[dataframes.treasury_rates.series.dgs10]
name = "10-Year Treasury Constant Maturity"
column = "DGS10"              # the column in the data; defaults to the key
unit = "pct"
range = { min = 0, max = 25 }
frequency = "Daily"
docs_path = "./docs_src/series/dgs10.md"
```

**Units and bounds.** `unit` takes a unit ChartBook converts (`pct`, `bps`, `decimal`, `USD:M`, `pct/mo`, …; the table is in {doc}`../guide/claims`), or any other text, which is kept as a label. A known unit over something other than a time period (`GBP/USD`, `USD/bbl`) is a label too. The older `units` key is still read, and a known name in it (`"Percent"`) is understood as that unit; give one of the two, not both. `bounds` is `"probability"`, `"correlation"` or `"nonnegative"`, and `range = { min = …, max = … }` gives limits in the column's unit, either end optional. `chartbook run --check` and the check after `chartbook run` test the built data against them: missing values are skipped, and `NaN` or an infinity fails. A chart's `units` stays free text.

The key (`dgs10`) is the series' address inside the dataframe, `treasury_rates#dgs10`, so it may only contain letters, digits, `.`, `_` and `-`. If the column already has a code-friendly name, use it as the key and leave `column` out:

```toml
[dataframes.term_premium.series.spread_10y_2y]
name = "10Y-2Y Spread"
unit = "pp"
```

The column a table names may be spelled any way at all, which is how one called `10Y 2Y Spread` gets an address when the data cannot be changed. Every field is optional, and you may add fields of your own.

You do not have to declare a series for it to exist. Every column except the `date_col` is listed in the build's `index.json` whether or not it has a table; a table only documents one. Series are not shown on the dataframe's page yet.

**A series address is for documentation, not for loading.** `treasury_rates#dgs10` names the column so that a name, units and a write-up can be attached to it. It does not load it: `data.load("treasury_rates#dgs10")` is refused, on purpose. ChartBook says where a dataframe is and which copy you get; picking columns and rows is for polars or SQL.

```python
rates = data.load("treasury_rates").select("date", "DGS10")     # polars
path = data.path("treasury_rates")                              # or the file, for anything else
```

A series' `docs_path` that points at no file is reported by `chartbook run --check`.

(config-claims)=
## `[claims]` — Numbers and Statements Checked Against Your Prose

A claim is a statement, with optional values, committed in git as plain text. Links to its values in prose and LaTeX are checked. The guide is {doc}`../guide/claims`.

```toml
[claims.peak_10y]
name = "The 10-year yield's peak"
body = "The 10-year yield peaked at [4.98%](#peak) on [October 19, 2023](#peak_date)."
depends_on = ["dataframe/yields"]
data_path = "./claims/data/peak_10y.toml"
tags = ["Rates"]
```

| Field | Meaning |
|---|---|
| `body` or `body_path` | The statement, in Markdown with `$…$` math; `#key` links name the claim's own values and `cb:` links any asset. Required; one of the two |
| `name`, `description`, `tags`, `depends_on`, `verified_by`, `publish`, `docs`/`docs_path` | As for every asset ({ref}`config-universal`). `depends_on` is what the claim was made from: dataframes, charts, tables, models, notebooks, files, other claims, here or in a dependency |
| `data_path` | A TOML file of the claim's values, which `claims.write` or `chartbook claims write` writes |
| `data` | A `[claims.<name>.data]` table, for a few fixed values written in place |

`data_path` and `data` exclude one another; a claim with neither is a statement only. Every file a claim names must be tracked by git: `chartbook run --check` fails otherwise, unless given `--allow-untracked`. A keyed CSV is a table, not a claim: `table_path`, `key_col` and `key_cols` on a claim are refused with a message to declare `[tables.<name>]` instead ({ref}`config-tables`). From before 0.7.0, `values` (now `data`) and `provenance_path` (removed: what a claim came from is its `depends_on`) are refused too.

**Values in TOML.** A plain value (`n_obs = 14200`, `peak_date = 2023-10-19`), a value with a unit and, if you like, its statistics (`alpha = { value = -0.0034, unit = "decimal", se = 0.0014, p_value = 0.016, n = 348 }`), or a vector (`irf = { values = [0.0, -0.12], unit = "pct" }`, or `values` as a table of labels). A value's table takes `value`, `unit`, `se`, `ci`, `p_value`, `n`, `bounds`, `range` and `note`, and any other key is refused. Values can be grouped, `[ols]` holding `beta = …`. `#alpha/se`, `#irf/1`, `#curve/10y` and `#ols/beta` address one entry. A `#part` always names a value, never a field like `name` or `body`.

**Claims in other files.** `[project] includes = ["./claims/*.toml"]` reads `[claims.*]` tables, and asset tables of any other kind, from those files as well. A name may not be used twice.

(config-tables)=
## `[tables]` — Tables in a Paper or a Report

A table is an exhibit your own script writes, its numbers, or both. ChartBook does not lay a table out. What an entry declares decides which of three it is:

```toml
# A display file only: .tex, .html, .md, .png, .svg or .pdf
[tables.summary]
path = "./_output/summary.tex"
preview_path = "./_output/summary.png"

# The data is the table: a keyed .csv, or a .toml of values
[tables.table6]
path = "./tables/table6.csv"
key_col = "portfolio"
units = { alpha = "pct/mo", t_alpha = "stat", r2 = "decimal" }

# A display file, and the data behind it
[tables.returns]
path = "./_output/returns.tex"
data_path = "./tables/returns.toml"
depends_on = ["dataframe/crsp_monthly"]
```

| Field | Meaning |
|---|---|
| `path` | Required. A display file (`.tex`, `.html`, `.htm`, `.md`, `.png`, `.svg`, `.pdf`), or a `.csv` or `.toml` of the table's data |
| `preview_path` | A picture of the table, for a page or a LaTeX file that cannot show `path` |
| `data_path` or `data` | Beside a display file: a `.toml` or `.csv` of its numbers, or a `[tables.<name>.data]` table written in place. Not with a `path` that is already a `.csv` or `.toml` |
| `key_col` or `key_cols` | A CSV's key: the column whose values name its rows, or a list of columns that do together. One is required on a CSV table, and neither is taken on any other |
| `units`, `bounds` | A CSV's unit and bound for each column, e.g. `units = { alpha = "pct/mo", r2 = "decimal" }`. In a `.toml`, each value carries its own (`{ value = 0.42, unit = "pct" }`) |
| `name`, `description`, `tags`, `depends_on`, `verified_by`, `publish`, `keep`, `lock`, `docs`/`docs_path` | As for every asset ({ref}`config-universal`) |

A table's data files, a `.csv` or `.toml` `path` and a `data_path`, must be tracked by git, as a claim's are; `--allow-untracked` lets you draft. A CSV's key cells are letters, digits, `.`, `_` and `-`. `table/table6#S1B1/alpha` is one cell (with `key_cols`, the row key is the key cells joined by `/`); `table/returns#ols/beta` is one value of a `.toml`. `\cbcheck` in LaTeX checks a table's cell as it checks a claim's value, and `chartbook run --check` reads the `\cbcheck` citations in a `.tex` table as it does those in `[project] tex_files`.

A table with data is pinned by a pipeline that depends on this one, and by a `mode = "results"` dependency; a display-only table follows a chart's rule (`lock = true`).

```python
from chartbook import tables

tables.load("table/table6")["S1B1/alpha"].value
tables.get("table/table6#S1B1/alpha", as_unit="bps/mo")
tables.path("table/returns")           # the display file
tables.data_path("table/returns")      # the data file
tables.write("returns", {"n_obs": 240})
```

`tables.write` writes a `.toml` table, or a `.csv` keyed by one `key_col`; a `.csv` keyed by
several `key_cols` is refused, and is written by your own script (`df.write_csv(tables.path("table6"))`).

The guide is {doc}`../guide/tables`; the commands are `chartbook ls tables` and `chartbook tables show/get/write` ({doc}`cli`).

(config-notebooks)=
## `[notebooks]` — Jupyter Notebooks

`name` is inferred from the notebook's first `# Heading`; set it explicitly to override. A notebook is in `chartbook publish` output unless it says `publish = false`, as any asset ({ref}`config-universal`); `publishable`, its key before 0.7.0, is refused with a message. `keep = true` keeps every version of the executed notebook in the store, as for a dataframe ({doc}`../guide/keeping-costly-outputs`).

```toml
[notebooks.exploratory_analysis]
description = "Initial exploration of revenue patterns and anomalies"
path = "_output/01_exploratory_analysis.ipynb"
publish = false
```

## `[notes]` — Additional Documentation

```toml
[notes.methodology]
path = "./docs_src/methodology.md"
```

`path` is required: the markdown file the note's page is made from. A note without one does not load, and the error says what to write. `keep = true` keeps every version of it in the store, as for a dataframe.

A note's page in the site is `cb/<its name>.md`. One name is taken: `charts`, the site's own list of its charts, in any letter case. A note of that name does not load, and the error says so: it would otherwise be left out of the site without a word. A snapshot in a store that was made before this, and holds such a manifest, keeps its site in a catalog: it is built as it was, without that note, and the catalog's build says so in one line.

## `[models]` — Trained Models

A model is a file, or a directory of files, that the pipeline's own code produces. ChartBook records where it is, what it was trained on and how it scores, and gives it a page. It never loads, runs or serves a model.

```toml
[models.rate_forecaster]
name = "Rate Forecaster"
description = "Forecasts the 10-year Treasury yield one month ahead."
path = "./_models/rate_forecaster.joblib"
depends_on = ["dataframe/treasury_rates"]
metrics_path = "./_output/rate_forecaster_metrics.json"
docs_path = "./docs_src/models/rate_forecaster.md"
tags = ["Forecast", "Treasury"]
```

| Field | Required | Meaning |
|---|---|---|
| `path` | yes | The model file, or the directory that holds its files |
| `depends_on` | no | What it was trained on, each with its kind: one of this pipeline's dataframes is `dataframe/name`; another pipeline's is `pipeline:dataframe/name` or `scope/pipeline:dataframe/name` ({ref}`config-universal`). `trained_on`, its key before 0.7.0, is refused with the line to write |
| `metrics_path` | no | A JSON file of scores, written by your training code (below) |
| `docs_path` or `docs` | no | The model's write-up: what it is for, how it was built, where not to use it. Recommended: `chartbook run --check` warns of a model without one, and fails when your policy requires it |
| `keep` | no | `true` keeps every version of the model in the store, for one that cost GPU hours to train: `store gc` keeps the newest snapshot holding each, `chartbook restore` puts the newest back on disk, and a build that would train it again stops first ({doc}`../guide/keeping-costly-outputs`). The one value the key takes |
| `name`, `description`, `tags` | no | As for dataframes and charts. You may add fields of your own |

The key (`rate_forecaster`) is the model's address, `model/rate_forecaster`, so it may only contain letters, digits, `.`, `_` and `-`.

**The metrics file** is one flat JSON object. Values are numbers, strings or `true`/`false`:

```json
{ "rmse": 0.214, "mae": 0.171, "n_train": 5120, "n_test": 1280 }
```

Scores live in a file, not in `chartbook.toml`, because they are an output: they change every time the model is retrained. A table or a curve does not belong here; declare it as a dataframe or a chart.

**Getting the path.** Training code asks where to write, and anything that uses the model asks where to read:

```python
import joblib
from chartbook import models

joblib.dump(model, models.path("rate_forecaster"))       # in the training script
model = joblib.load(models.path("rate_forecaster"))      # anywhere else in the pipeline
```

```console
$ chartbook path model/rate_forecaster
```

There is no `models.load()`: loading is one line of your own code, and keeping it there keeps every machine-learning library out of ChartBook.

**Training data in another pipeline.** A model is often trained on data another pipeline produces. Say so:

```toml
depends_on = ["ftsfr/fed_yield_curve:dataframe/treasury_rates", "dataframe/local_features"]
```

Then say where that pipeline is, in {ref}`[dependencies] <dependencies>`:

```toml
[dependencies]
"ftsfr/fed_yield_curve" = { path = "../fed_yield_curve" }
```

With that, `chartbook run --check` opens the other pipeline's `chartbook.toml` and reports a dataframe it does not declare. The training data is recorded in `index.json`, listed on the model's page, and linked to the dataframe's page when both pipelines are in the same catalog. Without the `[dependencies]` entry the manifest does not load, and the error shows the line to add.

Then pin it, and train on the pinned copy:

```console
$ chartbook pin
```

```python
from chartbook import data

rates = data.load("fed_yield_curve:treasury_rates", format="pandas")   # as pinned
```

The model's record in `index.json` then says which bytes that was, under `pinned_inputs`:

```json
"inputs": ["ftsfr/fed_yield_curve:treasury_rates"],
"pinned_inputs": { "ftsfr/fed_yield_curve:treasury_rates": "sha256:4b1f…" }
```

`pinned_inputs` says what `chartbook.lock` pins, which is what your training code is handed. It is not yet a record of what one particular training run read; that comes with build records.

**What you get.** A page for the model with its write-up, a table of its scores, links to the dataframes it was trained on, and its files if it is a directory. A `Model` record in `index.json` with its content hash. And `chartbook run --check` reports a missing write-up, a metrics file that is not a flat object, and (by default) a model with no `name`, `description`, `depends_on` or write-up. A model file or a metrics file that is not built is listed as `not built yet` and is no problem there: training produces them, and `chartbook run` fails where its build did not.

A model in another pipeline is read the same way as its data: `models.path("forecasting:rate_forecaster")` is the pinned copy of a declared dependency's model.

(model-versions)=
### Versions and labels

**A version of a model is made by a snapshot.** Retrain twenty times in an afternoon and there are no new versions: a build makes no snapshot. Commit and `chartbook snapshot`, and if the model's bytes are new, that is a version:

```console
$ chartbook snapshot
ftsfr/rate_forecast at 4f2a91c: 1 asset(s) in the store
  model/rate_forecaster: new version 7f3a9c2e41b0
Snapshot made: 4 files, 2.4 MB.
A pipeline that depends on this one gets it with `chartbook pin --update`.
```

**A version is named by the start of its content hash**, as git names a commit. The name is worked out from the model's bytes and nothing else, so it is the same on every machine and every branch, and two branches that each retrain never fight over a number.

The whole hash is what is stored and compared. The name is its first 12 digits, which is what Docker shows and what the Linux kernel asks for. Among 10,000 versions of one model, two share 12 digits about once in five million; if two ever do, both are shown with more digits, and a start that matches two versions is refused, never guessed at. You can type any start of four or more digits that names one version.

**A label is a name people use**, and it points at a version:

```toml
[models.rate_forecaster.aliases]
champion = "7f3a9c2e41b0"
challenger = "b2c91d0a77f3"
```

Promoting a model is changing one line, in a pull request like any other. There is no "promote" button and no service behind one.

| You write | You get |
|---|---|
| `models.path("rate_forecaster")` | The file in your folder: what you are working on |
| `models.path("rate_forecaster@7f3a9c2e41b0")` | That version, in the store. It never changes. For a model that is a folder, see the next row but one |
| `models.path("rate_forecaster@champion")` | The version the label points at |
| `assets.files("model/rate_forecaster@champion")`, `with assets.gathered("model/rate_forecaster@champion") as folder:` | A model that is a folder: its files, where the store keeps them (a bucket, and a store that ChartBook 0.5 laid out, keep each file once, and a snapshot kept as an increment keeps an unchanged file in the complete snapshot it builds on, so a version's may sit in several snapshot folders), or laid out in a temporary folder for a loader that takes a directory. `models.path` of such a model raises `NoSinglePathError` |
| `models.versions("rate_forecaster")` | Every version, oldest first, each with its commit, its scores and what it was trained on |

The same names work on a command line: `chartbook path model/rate_forecaster@champion`.

Each version keeps, from the snapshot that made it: the commit (which code), what the pipeline was pinned to (which data), and the scores as the metrics file had them then. The model's page lists them in a table, newest first, and `index.json` has them under `versions`.

| Rule for `aliases` | Example |
|---|---|
| A label is letters, digits, `.`, `_` and `-` | `champion`, `last-quarter` |
| A label may not look like the start of a hash | `beef = "…"` does not load; `@beef` is read as a hash |
| It points at the start of a content hash, at least 12 digits, or all of it | `champion = "7f3a9c2e41b0"` |

A label that breaks a rule is refused by `chartbook run --check` and `chartbook docs build`; `chartbook snapshot` refuses the pipeline until it is put right, and `chartbook path` and `models.path()` refuse to read it by that name, so that a read and a snapshot agree (a name that reads as the start of a hash, as `beef` does, is read as one). `chartbook run --check` warns about a label whose version is not on this machine. It may still be right: the version may be in the store of the machine that made it.

**Out of date.** A snapshot records what each model was trained on, input by input, as the hash of each at the time. When a model file's bytes are a version and an input has since moved (a local dataframe rebuilt, another pipeline's pinned elsewhere by `chartbook pin --update`), the model's page says so and lists the inputs, `index.json` has them under `stale_inputs`, and `chartbook run --check` warns. `chartbook run` retrains it, and the next snapshot makes the new bytes a version that is up to date.

**A version of another pipeline's model.** `forecasting:rate_forecaster@champion` is the version that label named when you pinned `forecasting`: `chartbook pin` reads the labels from the snapshot it pins (a snapshot records the labels its manifest had), and writes each as its own record in `chartbook.lock`, `forecasting:model/rate_forecaster@champion`, with the version's hash. So a build that serves the champion is repeatable until `chartbook pin --update` moves the label with the owner's manifest. `forecasting:rate_forecaster@7f3a9c2e41b0` is that version: the one a label of your lockfile pins, if one does, else found among the pipeline's snapshots in the store. A label the owner gave after you pinned is not in your lockfile, and the error says so: `chartbook pin --update` pins it. Nothing of the other pipeline's folder is read.

Not yet:

- **Versions that travel.** A version is in the store of the machine that made its snapshot, or in a store a team shares (see {doc}`cli`, "A store a team shares"). A label pinned across pipelines needs the version's bytes in the store; one whose version is not there is pinned without them, and `chartbook pin --check` reports it.
- **Versions of anything but a model.** A dataframe has snapshots, and no version names.
- One file inside a directory model (`model/x#weights.pt`).

(files)=
## `[files]` — Files That Are Not Tables

A files asset is a file, a folder of files or a glob of them that the pipeline keeps whatever is inside: gzipped JSON lines, text or HTML, PDFs, images, NumPy arrays, a SQLite or DuckDB file, a vendor's zip kept byte for byte. ChartBook moves, versions and documents the bytes, as for a model, and never treats them as a table. Reading them is one line of your own code.

```toml
[files.earnings_releases]
name = "Earnings Releases"
description = "The data API's earnings releases since 2014, one file a quarter, as the API sends them."
path = "./_data/archive/EARNINGS_RELEASE_*.jsonl.gz"
sources = ["Vendor API"]
providers = ["Vendor"]
license = "Licensed to the department"
restrictions = "Research use only"
tags = ["Earnings", "Raw"]
docs_path = "./docs_src/files/earnings_releases.md"
keep = true
```

| Field | Required | Meaning |
|---|---|---|
| `path` | yes | A file, a folder (every file under it), or a glob (`*`, `?`, `[...]`, `**` for any depth) |
| `docs_path` or `docs` | no | Its write-up: what is in the files, and how to read them. Recommended by the default policy |
| `keep` | no | `true` keeps every version of it in the store, as for a dataframe ({doc}`../guide/keeping-costly-outputs`): an archive that cost an API budget to build, or embeddings that cost GPU hours |
| `lock` | no | `true` has a pipeline that depends on this one pin it in its `chartbook.lock`; without it a files asset is read from the snapshot the lockfile names, and not pinned ({ref}`lock = true <lock-true>`). For a file that code reads as an input |
| `name`, `description`, `tags`, `sources`, `providers`, `provider_links`, `license`, `license_expiration`, `restrictions`, `pull_method` | no | As for a dataframe. You may add fields of your own, but for `files`, `file_count` and `extensions`, which the index uses for what it says of the files, and leaves out of the record with a warning |

The key (`earnings_releases`) is its address, `file/earnings_releases`, and another pipeline's is `pipeline:file/earnings_releases`. A file's own name may be anything; a folder's or glob's files are those its hash is made of, so `.DS_Store`, `Thumbs.db`, `desktop.ini` and `._*` files are never among them.

**Reading them.**

```python
from chartbook import assets
import polars as pl

assets.path("file/earnings_releases")      # the path as declared (a glob stays a glob)
assets.files("file/earnings_releases")     # the files, sorted: [Path(".../EARNINGS_RELEASE_2014Q1.jsonl.gz"), ...]
index = assets.index("file/earnings_releases")   # a LazyFrame: path, size_bytes, sha256, and a column per key=value folder

recent = index.filter(pl.col("path").str.contains("2025")).collect()
```

`assets.files` returns the file itself, a folder's files, or a glob's matches, sorted by their path inside the asset; it works for a dataframe of many parts and a model that is a folder too, so a large dataset can be read a file at a time. `assets.index` has one row per file, in the same order: `path` (the file), `size_bytes`, `sha256` (the file's hash, in hex), and, for files in `key=value` folders (`year=2024/q=1/x.htm`), a column for each key, as text. Pick files with polars before opening any. Of another pipeline's files, every size and hash comes from the record the store keeps, and nothing is read; of your own, the files are hashed, and a file is read again only when it has changed. On the command line, `chartbook path file/earnings_releases --files` prints the files, one per line.

**What you get.** A page for it with its write-up, how many files it has and how large they are, how many of each type, a list of the first 50 with their sizes, the keys of any `key=value` folders, and a preview: the first lines of a text or JSON-lines file, gzip included (at most 4 KB is decompressed and shown, a line of JSON pretty-printed), or a thumbnail of an image (PNG, JPEG, GIF or WebP, up to 2 MB). A `File` record in `index.json` with its content hash, its file count, its count by type and its first 1000 files. `chartbook snapshot`, `pin`, `pin --update`, `restore`, `lineage` and `store gc` treat it as any other asset. `chartbook run --check` lists a path that matches no file (a folder with nothing in it included) as `not built yet`, which is no problem there and fails a `chartbook run` whose build left it so; it reports a write-up that is not there, and a license that has expired or soon will.

Nothing reads the files beyond the preview: there is no `files.load()`, and no format of yours is ever parsed. A `#part` of a files asset (`file/x#one.pdf`) is not an address; use `assets.files` and pick the one you want.

(dependencies)=
## `[dependencies]` — Other Pipelines This One Reads From

A pipeline that uses another pipeline's data says so. Naming it by its ID is enough:

```toml
[dependencies]
"ftsfr/rates" = {}                                            # its snapshots in the store
yields = { id = "ftsfr/yield_curve", commit = "3f2a9c1" }     # a short name, and one commit's snapshots
"ftsfr/fed_yield_curve" = { path = "../fed_yield_curve" }     # a folder on this machine
"ftsfr/crsp_compustat"  = { git = "https://gitlab.example.org/ftsfr/crsp_compustat", rev = "a1b2c3d" }
```

`chartbook add ftsfr/rates` writes the first line for you and pins it ({doc}`cli`).

The **key** is the name this pipeline knows the other one by. It is a pipeline ID, `name` or `scope/name`, and a key with a `/` in it must be quoted. The **value** says where to get it:

| Field | Meaning |
|-------|---------|
| (none) | The pipeline is named by its ID alone, the key, and pinned from its snapshots in the store: no folder of it here, no clone. A store a team shares, or a folder synced between your machines, makes this the way to read a colleague's pipeline, or your own from another machine. When the store has no snapshot of it at all and a default host is set (`[resolve] default_host`, below), its repository there is cloned, pinned from and built, as a `git` dependency is |
| `id` | With neither `path` nor `git`: the pipeline's ID, when the key is a shorter name for it |
| `commit` | With neither `path` nor `git`: the start of a commit (7 to 40 hex digits); the newest snapshot at that commit is pinned, rather than the newest of all |
| `repository` | With neither `path` nor `git`: the repository its snapshots must have been made in, as a web address (`https://github.com/acme/rates`, or the `git@github.com:acme/rates` form of it), when more than one repository claims the ID. A path on disk is not taken: it is not the same on another machine |
| `first_commit` | With neither `path` nor `git`: the same for a repository with no remote, which only its first commit tells from another: that commit in full (40 hex digits), as `git rev-list --max-parents=0 HEAD` prints it there, and as `chartbook pin` prints it when it asks which is meant. Not with `repository` |
| `path` | A directory holding the other pipeline's `chartbook.toml`. Relative to this pipeline's root, or absolute |
| `git` | A git repository holding it. Any host: an `https://` or `ssh://` URL, `git@host:owner/name`, or a path on disk (relative to this pipeline's root) |
| `mode` | `"results"`, with `git` or `path`: pin only the dependency's committed claims and tables with data (a `.csv`, a `.toml` or `data`), read from git at that commit, with no build, no store and no trust asked. Any other asset of it is refused, with a message. `"claims"`, its name before 0.7.0, is refused with a message to write `"results"`. See {doc}`../guide/claims` |
| `rev` | With `git`: the branch, tag or commit to use. Optional; without it, the repository's default branch. With neither `path` nor `git`: a branch or tag of the pipeline's repository (the one `repository` names, or on `[resolve] default_host`); pin asks the repository what commit it is, and takes the newest snapshot of that repository at or before it, or, with none, the repository at that commit. Not with `commit` |

An entry has `path` or `git`, not both, or neither. Named by its ID alone, "newest" means the snapshot made last, by its owner's clock, on any branch; one dated after now (more than ten minutes ahead of this machine's clock) is never taken.

**Which repository.** Each snapshot records the repository it was made in: the web address of its `origin` remote, and the repository's first commit, which is the same in every full clone and needs no remote. Two snapshots are of one repository when they name one address or one first commit, so a repository that moved, one whose history was rewritten, and a clone whose remote is a path on disk are each still the same repository; two ways of writing one address (`git@github.com:Acme/Rates.git` and `https://github.com/acme/rates`) are one address. A fork has its original's first commit, and counts as the same repository, as another branch does. A dependency named by its ID is pinned from one repository's snapshots: the one it was first pinned from, which `chartbook.lock` records and every later `pin` and `pin --update` keeps to, or the one `repository` names, which is then matched by its address alone, and by clones with no address that share a first commit with it (so a fork's clone with a path remote cannot be told from the original's). `store gc` keeps what says which repository the snapshots it keeps are of: where removing snapshots would leave them looking like two repositories, the newest that names each address and first commit together; for a kept snapshot from a clone with a path remote, those that name its first commit with an address, so that a dependency naming any of those addresses still takes it; and where it keeps a snapshot that names no repository, those that name an address and first commit together (or, failing those, the newest that names the repository). An old address no kept snapshot needs keeps nothing. A newer snapshot of the ID from another repository is not taken, and `pin` and `pin --update` say so when they choose. With nothing pinned yet, an ID that snapshots from two repositories claim (a copied `[project] id`, two folders of one name, or a pipeline with no remote whose first commit was amended) is not pinned until `repository` says which, or `first_commit` does for a repository with no remote, or `commit` names a commit of one of them; `chartbook pin` prints the line for each. Snapshots made by a ChartBook from before snapshots recorded a repository name none: they count as the repository's when only one repository claims the ID, and are not pinned when more than one does, though `store gc` keeps what any of their labels points at in them. This guards against an accident only. A store's records are written by whoever can write to it, and what a record says of its repository is its word, so share a store only with people whose snapshots you would pin.

**The name and the place are separate on purpose.** Your code, your lineage and `index.json` say `ftsfr/fed_yield_curve`. Only this table says where that is. When a repository moves, one line changes.

**The key is your name for it.** It usually matches what the other pipeline calls itself, and it does not have to. In a reference you may leave the scope off when only one dependency has that name: with the table above, `fed_yield_curve:treasury_rates` and `ftsfr/fed_yield_curve:treasury_rates` are the same dataframe.

**What it does today.**

- `chartbook run --check` reports a `path` that is not there, has no `chartbook.toml`, is a catalog, or is the pipeline's own directory. It warns when a `path` is in another git repository than the pipeline's own, since that works on this machine only, and shows the line that names it by its ID instead. Two pipelines in one repository are the place for a `path`. A `path` whose folder is not on this machine (a clone on another machine, say) is only a warning when `chartbook.lock` pins it from there and a store that is a folder has every pin whole, or the store is a bucket, which a check does not ask: the pipeline builds there with `chartbook run --frozen`, and the warning shows the line that names it by its ID, which `chartbook pin --update` needs on a machine without the folder. Otherwise it is a problem, with the same line.
- `chartbook run --check` reports a `depends_on` that names an asset a dependency does not declare (`depends_on = ["fed_yield_curve:dataframe/no_such_table"]`).
- `index.json` lists them, under `dependencies` in the pipeline's record.
- A model's training data in another pipeline is written by the dependency's name, so `fed_yield_curve:treasury_rates` becomes `ftsfr/fed_yield_curve:treasury_rates`.

- `data.load` of a dependency that is declared and not pinned pins it, from its newest snapshot, on the first read, and says so; of a pipeline not declared, it reads its newest snapshot with a warning; of one with no snapshot, it requires a snapshot or an explicit `chartbook link`. In a build under `chartbook run` (`CHARTBOOK_BATCH=1`) only pins are read. See {doc}`../guide/depending-on-pipelines`.
- `chartbook pin` freezes what each dependency was declared ready with. A pipeline named by its ID alone is pinned from its newest **snapshot** in the store, found by that ID. A folder (`path`) is pinned from its newest snapshot at or before the commit the folder is on, which its owner makes there with `chartbook snapshot`; the folder itself is never read, so it can be half-way through a change. A repository (`git`) is pinned from a clean copy of a commit. The content hash of every asset, and the commit, are written to `chartbook.lock`, which you commit. `chartbook pin --update` moves the pins forward. See {doc}`cli`.
- **Your code reads the pinned copy.** `data.path("fed_yield_curve:treasury_rates")`, `data.load(…)`, `assets.path(…)`, `models.path(…)` and `chartbook path …` all resolve a reference to another pipeline's asset through `chartbook.lock` into the store, not to that pipeline's working directory. No catalog is needed. An asset of several files (a Hive folder, a glob, a model that is a folder) has no one path there, since a store may keep each file once (a bucket does, and a store that ChartBook 0.5 laid out), a snapshot's files then sitting in other snapshots' folders: `data.load(…)` and `data.sql(…)` read a dataframe's files where they are, `data.files(…)`, `assets.files(…)` and `chartbook path … --files` list them, and `assets.gathered(…)` lays a model's out in a temporary folder for a loader that needs one. Before it is pinned, a read in a notebook pins it, or reads a pipeline not declared here with a warning, or follows an explicit `chartbook.links.toml` link; a build under `chartbook run` refuses all but the pin (see {doc}`../guide/depending-on-pipelines`).
- A reference to a pipeline that is not in this table is read from its newest snapshot with a warning that names the `chartbook add` command that declares it; in a build under `chartbook run` it fails.

**What it does not do yet.**

- **A `git` dependency has only what its repository commits, until it is built.** `chartbook pin` clones it and pins the declared files that are in git, and only files inside the repository: a path in its manifest that reaches outside is not pinned. `chartbook run` builds it, which runs that repository's code with your environment, so depend on repositories you would run code from. Data the other pipeline builds and git-ignores is not in a clone, and `pin` does not run another pipeline's build, so those assets are listed as not built. `chartbook run` does build it, in a copy of its checkout, and then they can be pinned. An entry with neither is read from the store, and, when the store has no snapshot of it and a default host is set, from its repository on that host. A `rev` with no `git` asks the repository what it means, so it needs `repository` or a default host; a read never asks.
- `data.load(pipeline=…, dataframe=…)`, with two arguments, finds the pipeline in a catalog and reads it by the same rules: its pin, if this table declares it; otherwise its newest snapshot; with no snapshot, an error, since a catalog reads no working folder. In Python, which pipeline the call is in is found from the calling file, then the working directory, as for a reference; `chartbook data get-path` is in the working directory's pipeline.

- `chartbook run` pins what has no pin yet, and then builds this pipeline. It never builds in a `path` dependency's folder, and never reads one: that folder is its owner's to build and to declare ready; with `--upstream`, one with no snapshot to pin is built and snapshotted first. It builds a `git` dependency once, in a clean copy. See {ref}`chartbook run <chartbook-run>`.

A catalog has no `[dependencies]`. It reads from no pipeline; it lists them in `[pipelines]`. The design is {design}`asset-graph`.

(scripts)=
## `[scripts]` — Named Commands

A pipeline names the commands that are run in it:

```toml
[scripts]
build = "doit"
test  = "pytest"
fetch = """
module load python/3.12
python src/pull_wrds.py
"""
```

`chartbook run` runs the first, `chartbook run test` the second. See {ref}`chartbook run <chartbook-run>`.

| Rule | Example |
|------|---------|
| A name is letters, digits, `.`, `_` and `-`, since you type it after `chartbook run` | `build`, `fetch.wrds` |
| A script is one string, and may not be empty | `build = "doit"` |
| A script of several lines is **one** script: what one line sets up, the next can use | `fetch`, above |
| It is run in the pipeline's own directory, and stops at the first command that fails, with that command's exit code. By `bash` (or `sh`), and on Windows by `cmd`, where several lines go in a batch file that stops the same way; there a line that runs another batch file (`conda activate`, which is `conda.bat`) must begin with `call`, or nothing after it runs | |

**`build` is the one name with a meaning.** It is the script that makes this pipeline's data current. It is what `chartbook run` runs when you name no script, and what it runs, once, in a `git` dependency that is not built yet. It is shown on the pipeline's page, and written to `index.json` with the others.

**`build` in `[project]` is the same thing**, and is still read. Give it in one place. A manifest that gives both, with different text, does not load.

```toml
[project]
build = "doit"      # the same as [scripts] build = "doit"
```

```{warning}
`chartbook run` **executes** `build`. Before `chartbook run` existed the field was only shown on a page, and some manifests keep a note there (`build = "module load anaconda3 TeXLive"`) and not the command that builds the pipeline. Make it the command.
```

**Scripts are not tasks.** One does not depend on another, and there is no order among them. What is out of date *inside* a pipeline is for the pipeline's own tool to decide: doit, Make, Snakemake.

A catalog has no `[scripts]`, and runs no code: `chartbook run` in a catalog's folder says so and stops.

## Custom Site Pages

Custom markdown pages merge into the generated site from `./docs_src/site/` — auto-detected, no configuration needed. Set `site_dir` in `[project]` only to use a different directory. Chart and dataframe doc fragments stay outside it (`docs_src/charts/`, `docs_src/dataframes/`) so they aren't published twice. The built HTML output remains `./docs/`.

An `index_toc.md` at the root of the site folder lists the pages, in the order you want, under headings of your own. It is not a page: its toctrees decide the pipeline's page list, and anything else in it is text on the pipeline's front page. Every site writer reads it, Sphinx and React alike; MkDocs takes its order.

````markdown
```{toctree}
:maxdepth: 1
:caption: The paper

plan/index
Reading list <literature>
```

```{toctree}
:maxdepth: 1
:caption: Notes

notes/index
```
````

Entries are page names relative to the site folder, with or without `.md`; `Title <page>` gives a page a title of its own. A page's own toctree (in `notes/index.md`, say) nests its pages under it, and a toctree inside a page is drawn as a list of links. A page `index_toc.md` does not list is still built and opens from a link, but is not in the list. Without `index_toc.md`, every page is listed, by folder.

## Migrating from v1

The old `[config]`/`[site]`/`[pipeline]` format is not supported; loading a v1 file fails and names `chartbook upgrade`, which shows the changes that take it to 0.7.0, comments kept, and makes them with `--write`:

```console
chartbook upgrade --project-dir /path/to/project
chartbook upgrade --write --project-dir /path/to/project
```

The full v1 → v2 field mapping is in the {design}`design doc <toml-format-v2>`.

## Global Configuration

Per-user settings live in `~/.chartbook/settings.toml`, managed by the `chartbook config` command:

```toml
[catalog]
path = "/absolute/path/to/catalog/catalog.toml"
```

A relative `path` is relative to the settings file's own folder, as `[store] url`, `[git] path` and `[cache] path` are, never to the folder a command is run from; `~` is your home. The organization's settings file (below) may name a catalog the same way, read where the user's file names none. A catalog the settings name that is not there (on a synced or network folder not mounted) stops a snapshot, anything else that writes to a store, `chartbook ls stores` and `chartbook store info`, naming it, so that nothing goes to another store meanwhile; a read of what a lockfile pins goes on from the settings' store. A catalog made over a relative `CHARTBOOK_STORE` records the folder it names from where the command ran.

`data.load()` and `data.get_data_path()` work without an explicit `catalog_path` argument: they read the catalog the settings name, or `~/.chartbook/catalog.toml`, which the first command or read that needs it makes over the machine's store ({ref}`chartbook catalog <chartbook-catalog>`):

```python
from chartbook import data
df = data.load(pipeline="yield_curve", dataframe="repo_public")
```

An explicit `catalog_path` argument always takes priority over the global setting. See the {doc}`cli` reference for details.

### Auditors: `[auditors]`

An auditor is a package's addition to `chartbook claims audit`, under the `chartbook.auditors` entry point. The ones named here run on every audit of a trusted folder; `--auditor NAME` runs one once. `[auditors]` is refused in a `chartbook.toml`, so a repository cannot turn one on.

```toml
[auditors]
enabled = ["my_auditor"]

[auditors.options.my_auditor]
threshold = "0.9"
```

### How every site looks: `[site]`

How a site looks is the same for every pipeline and catalog you build, and for every one an
organization builds, so it is set once, here, and never in a `chartbook.toml` or `catalog.toml`.
ChartBook is there to index your projects and their assets, not to make each one a website of its
own: one look, chosen once, keeps all of them alike.

```toml
[site]
writer = "react"          # "react" (the default), "sphinx", or "mkdocs"
theme = "navy"            # the writer's own: see below
accent_color = "#1f6feb"  # the React site's accent; "" (the default) for the look's own
```

| Key | What it says | Default |
|-----|--------------|---------|
| `writer` | The site tool the pages are written for. `"react"` lays the site out for the React shell that comes with ChartBook: no site tool runs, and the pages are drawn in the browser. Sphinx needs `pip install "chartbook[sphinx]"` and MkDocs `pip install "chartbook[mkdocs]"`; the build says so when one is missing | `"react"` |
| `theme` | The writer's look. Sphinx: `"classic"`, or `"report"`, which reads like a research note (serif text, a title page with a numbered list of contents, each chart a figure with its source under it, tables with rules above and below; it shows everything the classic look does). React: `"mono"` (white and neutral greys, black as the accent, flat), `"navy"` (white with a deep navy sidebar), `"slate"` (a faint cool grey under white cards, a blue accent, sans-serif titles), or `"warm"` (an off-white page and warm greys). MkDocs has one, `"material"`. A theme of another writer stops the build, naming the writer's themes. A catalog built with Sphinx or MkDocs has one look whatever the theme; a React catalog takes any React look | the writer's first: `"mono"`, `"classic"`, `"material"` |
| `accent_color` | A CSS hex colour, `#rgb` or `#rrggbb`: the React site's accent, for links, tags and highlights, over any look. The site mixes from it the shades it needs, darker for text in light mode and lighter in dark mode | `""` |

Each key is read in layers, each only where the one above it is silent, as the store is:
`CHARTBOOK_SITE_WRITER`, `CHARTBOOK_SITE_THEME` and `CHARTBOOK_SITE_ACCENT_COLOR` (for one shell or
one CI job, such as one that publishes a site; one that is set decides, and set to nothing it says
the default); the user's `~/.chartbook/settings.toml`, where a key set to `""` says the default too
(`accent_color = ""` is the look's own, over the organization's accent); the
organization's settings file (`/etc/chartbook/settings.toml` on Unix and macOS, `%ProgramData%\chartbook\settings.toml` on
Windows, or the file `CHARTBOOK_SYSTEM_SETTINGS` names); then the defaults. Every build says, in one line, the look it
uses and where each part of it was set. A value that is not one stops the build and names
the layer it came from, except in the organization's file, whose faults never stop a machine's builds:
one there is warned about and passed over, that table alone (a fault in its `[cache]` keeps its `[store]`). `chartbook run --check` says the same before a build does. A
`[site]` table put in a project's own file, rather than the settings, is said to belong in the settings. A theme said in a lower layer than the writer, and of another writer, gives
way to that writer's first: with the organization's `writer = "react"` and `theme = "navy"`,
`CHARTBOOK_SITE_WRITER=sphinx` builds one site in the classic look. A change of look rebuilds every page, and a catalog's sites of its
snapshots, on the next build; `chartbook docs build --watch` rebuilds when a settings file changes.

A `chartbook.toml` or `catalog.toml` whose `[project]` still sets `writer`, `theme` or
`accent_color` stops every build of its site (`chartbook docs build`, a catalog's build), with the
`[site]` lines to put here instead. A read of its data does not stop: it looks at no site.
A snapshot's site, which a catalog builds from the store, passes those lines over: it is history,
and takes the look of whoever builds the catalog. `logo` and `favicon` stay in `[project]`: the
React site shows them when each is a picture (png, jpg, gif, svg, webp, ico; an SVG as a picture,
never as part of the page), and in a catalog only the catalog's own manifest sets them.

**Recently worked on.** A catalog built with `writer = "react"` opens with the pipelines that had commits in the last few days, and the last ten worked on, each a link to its page. The browser counts the days when the page opens, and offers 7, 30 and 90. A catalog is built from the store, which knows only when each snapshot was made; where it can, the build also reads each pipeline's git history, in this order:

1. a folder of the pipeline's repository on this machine: one you have trusted (`chartbook trust`), matched by its first commit or its remote, read on every branch at the pipeline's place in the repository, unpushed work included;
2. with `recent = "remote"`, the repository's remote, as the newest snapshot recorded it, fetched into the git cache (`~/.chartbook/git`, over the network);
3. the snapshots in the store.

A pipeline whose ID changed (it got a remote, or a `[project] id`) is read under its new ID only: its old ID, whose snapshots are older than a snapshot of the same repository and folder under the new one, shows its own snapshots. Two repositories made from one template share a first commit: where one of them has no remote, they are told apart by nothing else, and the older pipeline shows its snapshots too.

Three settings of this machine choose, never of the catalog:

```toml
[catalog]
recent = "local"      # "local" (the default), "remote" (local, then the remote), or "snapshots"
recent_days = 7       # the window the page opens with, 1 to 90
recent_count = 10     # how many pipelines "last worked on" lists, 1 to 100
```

The page shows each commit's date and first line. A catalog you publish therefore shows them too, unpushed branches included; `recent = "snapshots"` shows only what the store already does.

The same file says where the store is, if it is not at `~/.chartbook/store/`:

```toml
[store]
url = "/a/bigger/disk/chartbook-store"
```

The store is a setting of the machine or the organization, never of a pipeline, so it is read in layers, each only where the one above it is silent, key by key: the `CHARTBOOK_STORE` environment variable; the user's `~/.chartbook/settings.toml`; the organization's settings file, `/etc/chartbook/settings.toml` on Unix and macOS, `%ProgramData%\chartbook\settings.toml` on Windows, or the file `CHARTBOOK_SYSTEM_SETTINGS` names; then the default. An organization sets the store once for every machine, and a user keeps their own choices for everything else. The value is a URL: a bare path or `file://` is a folder; `s3://bucket/prefix` is a bucket; another scheme names a kind of store a plugin provides, and the setting says so when none does. `[store] path` is still read as a folder, with a warning.

The store is a folder of files kept under the hash of their content. It is where `chartbook pin` keeps its copies of other pipelines' data, and it is shared by all your projects. The `CHARTBOOK_STORE` environment variable overrides the setting, for one shell or one CI job. `chartbook store verify` checks a store and `chartbook store gc` clears out what no project needs ({doc}`cli`).

**A store in a synced folder.** A folder that a sync service such as Google Drive, Dropbox or OneDrive keeps in step between your machines is a store those machines share: point each machine's `[store] url` at the folder's local path, and check with `chartbook store info` on each that they name it. A pipeline cloned on another machine then reads what its committed `chartbook.lock` pins from the store (`chartbook run --frozen`, `data.load("other:name")`), with no folder of the other pipeline there and no build of it, and a catalog there shows every snapshot. Each of those leaves the store a note that this machine reads those pins, replacing its note of that lockfile with what it pins now, so that `chartbook store gc` on another machine keeps them; where the store is read-only for this machine, `run --frozen` says the note could not be written (`pin --check` only checks, and writes no note), and nothing then keeps those pins but what other machines pin. Under CI (the `CI` environment variable, and no `CHARTBOOK_MACHINE_ID`), `pin`, `pin --update`, `run`, `--frozen` and a read write their note under the lockfile's path alone, with no machine name, so that each run at the same checkout path replaces the last one's note, and `store gc` on a runner whose store lasts reads its lockfile and keeps what it pins. A dependency named by its ID (`"acme/rates" = {}`) is pinned and updated from the store alone too, so that is how a pipeline in another repository is named. A `path` dependency needs its folder to choose a snapshot (the first `chartbook pin`, `chartbook pin --update`), since its snapshots are found by the commit the folder is on; and a `git` dependency is built from its clone. Things to know:

- **Keep the files on this disk**, not online-only (in Google Drive, "Mirror files" rather than "Stream files"). A store is many small files, read often.
- **A project that pinned its dependencies with another store** (the default `~/.chartbook/store`, say) runs `chartbook pin --update` once with the new store, so that `chartbook.lock` names snapshots this store holds; until then, `store gc` there keeps the objects its pins name but not those snapshots.
- **A snapshot made on one machine is whole on another only once all its files have synced.** Every record says which files an asset has and how many bytes, and `chartbook pin`, `chartbook pin --update`, `chartbook pin --check`, every read, and a catalog's build of a version's site compare that with the files on disk (only names and sizes are looked at, so this costs next to nothing). When they differ, the object is not fully synced yet, and the command says to wait for the sync and run it again; `pin --update` does not move to that snapshot meanwhile, and a catalog builds that version's site again next time. An object that is not there at all is most likely a sync not finished as well, on this machine or on the one that made the snapshot. A directory pinned from another pipeline is read as the files its record lists, and nothing else in its folder: a file that is plainly not a table (one ending `.txt`, `.md`, `.rst`, `.json`, `.yaml`, `.yml`, `.csv`, `.tsv`, `.xml`, `.html`, `.log` or `.crc`, such as a `README.txt` or a `schema.json`) is not read, a file named `.parquet` is read, and so is any other that begins or ends as a parquet file does (with `PAR1`; eight bytes are read), such as Hive's `000000_0` or a `.pq`, or one half written (or still zero bytes at its start), so that the read says it is broken rather than its rows going missing, while one that does neither (a `schema.avsc`, a `plot.png`, an Iceberg `snap-1.avro`) is passed over, as DuckDB's read of a folder took only its parquet files; and a Finder `.DS_Store`, Windows' `Thumbs.db` or `desktop.ini`, or any name starting `.` (a Syncthing `.syncthing.*.tmp`) is passed over, by checks and by reads. A name a sync between macOS and Linux wrote in Unicode's other form (`é` as `e` and an accent) is the name its record lists. Any other file there that its record does not list (a sync service's copy, `part-0 (1).parquet`) is said, since `data.path()` gives the folder and a reader of it would read that file as data: remove it. A folder whose listed files are none of them a table (a folder of CSVs, or of a `README.txt` and a `schema.json`) is still what `data.path()` gives, for a reader of what it holds, while `data.load` and `data.sql` say so and read nothing in its place. And since anyone who can write to the store wrote its records, a path a reader would lay onto the object is refused unless it is a plain path inside it: a glob whose part after its wildcard climbs with `..`, or a listed file named with `..` or from the root, makes the snapshot one that is not read, and a lockfile with such a pin is not read either. A folder store does not hash what it reads again; `chartbook store verify` does.
- **A sync service's conflict copies.** A file changed on two machines at once is kept twice, the second under a name of the service's, such as `20261017T163232.294414Z (1).json` or `origins (1)`. A copy of a snapshot record, or of an `origins` note, is passed over: ChartBook lists them by the names it gives them, so such a copy is not counted as another snapshot. A copy of a note of a lockfile under `_chartbook/roots/` is read, as another machine's note is, since it may hold what the note held before the conflict: what it recorded is kept, and `gc` names its file; a note, a record or a copy that cannot be read (half synced, or empty) stops `gc`, which names it and says what to do: run it again once the sync has finished, and remove the file if it stays unreadable. To tidy them away, delete the copies of records under `snapshots/` whose names the service has marked (` (1)`, `conflicted copy`, and the like); a copy of a note once no machine needs what it recorded; and a copy of an `origins` note once its lines are in `origins`, since it may name a folder the note itself lacks and `gc` reads that folder for branches and labels.
- **Each machine's lockfiles are noted apart.** A note under `_chartbook/roots/` names its machine as well as the lockfile's path, since your two machines may have a project at the same path. A machine's name is made once, at random, and kept in `~/.chartbook/machine-id` beside what the operating system calls the machine, so a home folder that reaches another machine (a migration, a restored backup) gets a name of its own there. A cloned virtual machine or an image is told apart the same way if its operating system made its identity anew (`/etc/machine-id`, or Windows' sysprep). Machines are told apart by that identity, or by `CHARTBOOK_MACHINE_ID`, and by nothing else: a note records the host name and a hardware address for you to read, and nothing goes by them. So a clone that kept the operating system's identity, with a copied home, is not told apart from its original: they share a name and one note per path. Each machine that lasts needs an identity of its own, or a `CHARTBOOK_MACHINE_ID` of its own. Never copy `machine-id` between machines, and never keep `~/.chartbook` itself in a synced folder. `CHARTBOOK_MACHINE_ID` also names a machine that comes and goes with a fresh home folder, such as a CI runner, which should check its project out at the same path every run. A note records the snapshots its lockfile pinned, and `chartbook store gc` on one machine keeps those, and their objects, for another machine's lockfile, `--forget-missing` or not; it never opens another machine's path. A note from before notes named their machine is kept the same way until you remove it, since it may be any machine's, except in your own store under `~/.chartbook`, where it can only be this machine's: there its lockfile is read, and `--forget-missing` forgets it when the lockfile is gone. Run `gc` from the machine the snapshots are made on: a label given on another machine is known there only once a snapshot has recorded it.
- **Anyone who can write to the folder can put snapshots in it**, and the store keeps every snapshot until `gc` removes it. What a user put there is theirs to remove where the folder's permissions say so: `store gc` run by another user removes what it can, lists what it could not remove with what to do, and exits `1`.

**A store in S3 is not available in ChartBook 0.6.0.** It has not been brought to this version's store layout yet, and is on the {doc}`roadmap <../roadmap>`: a command that meets one stops and says so, and says to use a store in a folder (one on a network drive or in a synced folder is shared between machines). The bucket is as it was, and ChartBook 0.5 still reads and writes it. The rest of this part describes a store in a bucket as ChartBook 0.5 has it, for a machine that still runs 0.5 against one; none of it works in 0.6.0. There: `pip install chartbook[s3]`, and

```toml
[store]
url = "s3://bucket/prefix"
```

The bucket is laid out as a folder store of ChartBook 0.5 is, under the prefix (`pipelines/`, `roots/`, each file kept once), so `aws s3 sync` of such a store into a bucket is this store. A folder store of this version (`snapshots/`, `increments/` and `_chartbook/`) is not, until a bucket has that layout too. Credentials are the AWS SDK's own, from the environment, `~/.aws` or an instance role; the URL never carries them. A bucket that is not at AWS is named with `?endpoint=https://minio.example.org`, and a region with `?region=`. Everything a pipeline reads from the store is read through a copy on this machine, under `~/.chartbook/cache/` (`[cache] path`, or `CHARTBOOK_CACHE`, moves it; it can be emptied whenever nothing is reading from it): the first `data.load()` of a pinned asset downloads its files, checks that they hash to the object's name, and keeps them; each later read while online is one listing request, so that a name another pipeline added for the same bytes is seen, and the files come from disk; offline, what was read and checked before is served. `data.path()` is the path of that copy. A bucket that is read-only for a machine (`s3:ListBucket` and `s3:GetObject`) serves `chartbook pin`, `chartbook run --frozen` and `data.load()`; a command that would write says that it was refused, and `pin` leaves only its note for `store gc` unwritten. Writing (`chartbook snapshot`, a `git` dependency's first pin) needs `s3:PutObject`, and `store gc` `s3:DeleteObject`. A key under an object's prefix that is not a plain path inside it (a `..`, an empty part or a leading `/`; on Windows also a name Windows cannot hold: a backslash, a colon, any of `<>"|?*`, a name ending in `.` or a space, or a device name such as `con`) is not one of the object's files and is never downloaded, nor is such a key under `snapshots/`: anyone who can write to the bucket chooses its keys, and a reader makes a file of each. An object of several files is uploaded one file at a time, so a snapshot interrupted while uploading leaves a partial object, and one being made has keys still arriving: `chartbook pin`, `chartbook pin --update`, `chartbook pin --check`, every read and a catalog's build of a version's site compare the keys under the object and their sizes with what the record says (one listing request; nothing is downloaded), as they compare a synced folder's files, and say the object is not fully uploaded yet; `pin --update` does not move to that snapshot meanwhile, and making the snapshot again uploads what is missing. A key of another size than the record gives was written over, which no upload mends, and `chartbook store verify` is what checks it. Nothing else changes: the manifest, the lockfile and the snapshots are the same, and so are the commands.

`git` dependencies are cloned into `~/.chartbook/git/`: one clone per repository, and one checkout per commit that something has pinned. A checkout has the commit's own bytes on every machine: your git's `core.autocrlf` (on by default in Git for Windows), `core.eol` and your own file of git attributes change no line ending in it, so a file the repository commits is pinned at one hash everywhere; the repository's own `.gitattributes` is followed. One thing there still depends on the machine: a filter that `.gitattributes` names and your own git defines, as Git LFS does. Where git-lfs is installed the checkout has the file; where it is not, it has the pointer that is committed, and the two are pinned at different hashes. Install the filter on every machine that pins such a repository, or have its build fetch the file. A checkout that ChartBook made before 0.6.0 on a machine whose git changed line endings stays as it is: remove that repository's folders under `checkouts/` and `work/` there, then `chartbook pin --update`. To keep them elsewhere, set `CHARTBOOK_GIT_CACHE`, or:

```toml
[git]
path = "/a/bigger/disk/chartbook-git"
```

Nothing in it is precious. Delete it and the next `chartbook pin` or `chartbook pin --update` that needs a repository fetches it again.

**Trust.** A build of a folder on this machine runs as your own only once you have said the pipeline is yours to build: the first build of it asks you at a terminal, or {ref}`chartbook trust <chartbook-trust>` in its folder says it beforehand. Until then `chartbook docs build` renders it as it renders a version from a store (no query run, no template or file from outside the folder, every template in Jinja's sandbox), and `chartbook run` refuses to run its build script. The record is `~/.chartbook/trust.toml`, this user's, beside `settings.toml`:

```toml
[[pipeline]]
path = "/Users/me/GitRepositories/ftsfr/rates"   # resolved; the folders inside it too
level = "run"                                     # "render" or "run"
id = "ftsfr/rates"                                # for you to read; nothing goes by it
repository = "https://github.com/ftsfr/rates"
since = "2026-10-18T22:14:05Z"

[[repository]]
url = "https://github.com/ftsfr/rates"            # any clone whose origin remote is this
level = "run"
since = "2026-10-18T22:14:05Z"
```

A folder's level is the highest of every entry that covers it: a `[[pipeline]]` entry whose path is the folder or a parent of it (in any letter case, on a disk that does not tell case apart, as macOS's and Windows' do not), and a `[[repository]]` entry whose url is the repository the folder's `origin` remote names (in any spelling: `git@github.com:Acme/Rates.git` is `https://github.com/acme/rates`). Trust a repository only for clones you made yourself: a folder that arrived with a `.git/` inside (an unpacked archive) may name any repository in its `.git/config`, and is trusted by its path. `render` lets queries run and the files the manifest names be read wherever they are; `run` lets the build script run too. The file is read as the settings are: one that cannot be read stops the command, naming the file; an entry of another shape (a relative `path` is one) is passed over with a warning that names it, and kept as it was; a `pipeline` or `repository` key that is a table rather than an array stops a write, which would otherwise drop it. It is written by `chartbook trust`, by a yes to the question a first build asks at a terminal, and by `chartbook init` for the project it makes (at `run`), whole or not at all; a hand edit is read, and the next write rewrites the file without its comments. Two environment variables sit above it. Under `CI` (set to anything but `false`, `0`, `no`, `off` or nothing) the checkout is trusted to run: the top of the git repository the working directory is in, or the working directory itself when it is in none. `CHARTBOOK_TRUST=all` trusts every folder to run, for a container that is nothing but your own code, and is the one value the variable takes. A build of files from a store (`CHARTBOOK_UNTRUSTED_SOURCE=1`) is never trusted, whatever the record says. The reasoning is {design}`trust`.

**Set by ChartBook for its own child processes.** Six more variables are not settings: ChartBook sets them for a process it starts, and a build script may read them. `CHARTBOOK_RUN_DIR` and `CHARTBOOK_RUN_SCRIPT` are set for a script that {ref}`chartbook run <chartbook-run>` runs: the pipeline's directory, and the script's name (`build`, or the one named). They are how `chartbook run`, called from inside the script it is running, tells that it was, and stops with an error rather than run the script again without end, and how `chartbook snapshot` typed into the build refuses, since that build has not ended; `CHARTBOOK_RUN_STACK` is the whole chain of scripts being run, outermost first, as a JSON list of `[directory, script]` pairs. For `build`, `CHARTBOOK_BATCH=1` is set with them, and CI may set that one itself. `CHARTBOOK_RUN_UNDECLARED` is set for `build` as well, and is the run's own: it names a file in which a read of a pipeline that `[dependencies]` does not declare is noted as it is refused, which is how the run comes to {ref}`offer to add it <run-asks-to-add>`. A script has no use for it. `CHARTBOOK_UNTRUSTED_SOURCE=1` is set by a catalog's build for its build of a version laid out from the store, whose files anyone who can write to the store may have written: that build takes no template from the project's folder, copies only pages and pictures of its site folder, runs no table or query, and lets no page take in a file from outside the site (the whole list is under Versions in {doc}`../guide/catalogs-and-data`). `chartbook docs build` sets it for itself, too, in a pipeline folder you have not trusted (above).

**The default host.** A dependency named by its ID alone, `"acme/rates" = {}`, is read from the store. When the store has no snapshot of it at all, its repository is wanted, and the ID says where it is on a git host the machine or the organization sets:

```toml
[resolve]
default_host = "github.com"          # acme/rates is https://github.com/acme/rates
```

`default_host` is a host name, perhaps with a path under it (`github.com`, `gitlab.example.org/group`, cloned over `https`), an address the repositories are under (`https://…`, `ssh://…`, `git@gitlab.example.org:`), or a folder of repositories (`/srv/git`, `~/repos`, or `./repos` relative to the settings file). `default_host = ""` sets none, over the organization's. It is read from the user's settings, then the organization's, and never from a pipeline: the host is not part of a pipeline's identity, so a repository that moves changes this one line. With it set, `chartbook pin` clones a dependency named by its ID that the store has no snapshot of at all (or none at the commit its entry names with `commit`), from that host (or from the repository its entry names with `repository`, as written there, ssh and port included), checks that the clone calls itself by that ID, and pins from it; `chartbook run` checks the same and builds it first, as it does a `git` dependency, except a pipeline the same run builds itself, such as another of a catalog's, which is built before it and never cloned. The lockfile lists it as from its repository (`via: rev`) by the pipeline's ID, with no address, which each machine works out from its own setting. A pin keeps where a dependency was pinned from, the store or its repository, and puts back what the store has lost; an entry with nothing pinned yet, as a failed first read leaves, is looked at afresh. `chartbook pin --update` looks again, takes the store's newest snapshot once there is one, and keeps a pin from the repository when it finds nothing better. Either way it keeps to the repository the dependency was pinned from, by that repository's first commit: a snapshot of another that gives itself the same ID is passed over, and a clone whose history does not begin where the pinned one's did (another repository at the default host, or a history rewritten) is not taken, and is said, as is one that lacks the commit a pin with no first commit recorded was made at; `repository = "..."` names the one to take, or remove the dependency from `chartbook.lock` and update. On a machine with no default host, a pin from its repository is kept as it is, and what the store has lost of it is said. A read never clones: `data.load` of such a dependency before it is pinned says that `chartbook pin` gets it. A pipeline with a bare ID (no scope) has no owner to find it under, and is read from the store only; with no default host, so is every dependency named by its ID.

## Best Practices

1. **Let defaults work**: omit fields whose defaults are right; the file stays small
2. **File paths**: use relative paths from the project root
3. **Scoped IDs**: keep pipelines in git repos with remotes so IDs derive automatically
4. **Tags**: use consistent tags across charts and dataframes
5. **Policy over convention**: encode required metadata in your catalog's `[policy]` rather than in personal habit
6. **Data governance**: fill in licensing and access fields for anything shared

## Validation

chartbook validates the manifest when running commands. Common errors:

- Both `docs_path` and `docs` provided
- A field of another type than its own: a `path`, `docs_path` or `docs` that is not a string; `tags`, `contributors`, `sources`, `providers`, `provider_links` or `os_compatibility` written as a bare string rather than a list; a `[policy.required]` list that is not a list of names; a `[notes.<id>]` with no `path`. The error names the file, the table and the key, and shows what to write
- A file that is not valid TOML, named, a catalog member's included
- A `depends_on` that names an asset not declared, names no kind (`"yields"` for `"dataframe/yields"`), or makes a cycle
- A key from before 0.7.0: `dataframe`, `trained_on`, `inputs`, `derived_from`, `publishable`, `provenance_path`, a claim's `values`, `table_path` or `key_col`, `[project] claims`, or `mode = "claims"`. Each message says what to write instead
- Two names of one kind that differ only in the case of their letters, `[dataframes.Rates]` beside `[dataframes.rates]` (charts, notebooks, notes, models and files assets alike): a name is a file's in a snapshot and a page's in a site, and macOS and Windows tell no letter case apart. `chartbook snapshot` and `chartbook run --snapshot` refuse the pair too, on every system. Rename one
- Explicit `type` contradicting the file's structure
- Referenced files that don't exist (run `chartbook run --check`, or `chartbook docs build`)

Warnings (unknown `[project]` keys, missing policy-required fields) appear during `chartbook docs build` and on the catalog's diagnostics page. `chartbook run --check` turns missing required fields, a `[project]` name, maintainer or copyright that the site's configuration does not take, missing files that are kept in the repository (a write-up, a note, the README) and expiring licenses into a nonzero exit code for CI.
