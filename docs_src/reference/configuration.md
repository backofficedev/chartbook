# Configuration Guide

chartbook uses a TOML configuration file (`chartbook.toml`) to define your project metadata, charts, dataframes, and pipelines. This page is the reference for **format v2**; the reasoning behind the design lives in {design}`toml-format-v2`.

## Configuration File Structure

A **pipeline** manifest has one metadata table plus entity sections:

```toml
[project]          # Project metadata (all fields optional)
[scripts]          # Build and named scripts (`chartbook run`)
[sources]          # External data sources (DuckDB, Databricks)
[charts]           # Chart definitions
[dataframes]       # Dataframe definitions
[tables]           # Tables: a display file, its data, or both
[notebooks]        # Jupyter notebook references
[notes]            # Additional documentation notes
[models]           # Trained models
[files]            # Files that are not tables: archives, text, PDFs, images
[claims]           # Statements and numbers checked against your prose
[dependencies]     # Other pipelines this one reads from
[policy]           # Metadata, unit, lock, and review policies
```

A **catalog**, in `catalog.toml`, has project metadata and stores:

```toml
[project]          # Project metadata
[stores]           # Named store locations
[pipelines]        # Optional disabled/repository notes
[policy]           # Optional: metadata policy for snapshot diagnostics
```

Each of these files, and `~/.chartbook/settings.toml`, `chartbook.lock` and `chartbook.links.toml`, is UTF-8 text. A byte-order mark at its start ("UTF-8 with BOM", as Windows PowerShell 5.1's `-Encoding utf8` and Visual Studio save) is read past. A file saved in another encoding (PowerShell 5.1's `>` and `Out-File` write UTF-16) is refused by every command, in one line that names the file and says to save it as UTF-8. A project's `.env` is taken the same way, and is said only where a value is asked of it.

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
| `requires_chartbook` | a version specifier, as a pip requirement has it after the name: `">=0.5.0"`, `">=0.5,<0.7"`. Every command that acts on the manifest (renders, builds, runs, locks, snapshots, restores, checks, reads data) stops first when the ChartBook running does not meet it, and says how to install one that does ({ref}`its last line <update-notice>`); `chartbook run` also stops where the one in the project's own environment does not. A catalog leaves out the site of a snapshot whose manifest it does not meet, says so, and builds the rest. `chartbook trust`, `store gc` and `init` do not read it. A bare version (`"0.3.0"`) or the whole requirement (`"chartbook>=0.3"`) is refused with the specifier to write. `chartbook init` writes it. `chartbook lock inputs`, `lock inputs --update`, `lock outputs`, and `add` raise it when they leave a `chartbook.lock` that an earlier ChartBook cannot read (`chartbook/lock/v4`, which began with 0.8.0): `">=0.5.0"` becomes `">=0.8.0"`, in place, with the rest of the file as it was; the command says so. `chartbook run` and a read write no manifest, and say that `chartbook lock inputs` raises it; `chartbook run --check` fails on such a lockfile under a line that admits an earlier one. A manifest without the key is left without it by these, and so is one whose lockfile git ignores while it does not ignore the manifest. `chartbook review add` writes the key, or raises it, with a review that a ChartBook from before 0.9.2 cannot read. A ChartBook older than 0.2.0 does not know it and warns of an unknown key | `""` (any) |
| `lock_outputs` | bool: whether `chartbook run` automatically locks this pipeline's own unlocked dataframes into the `outputs` half of `chartbook.lock` (even when `false`, per-asset `lock_output = true`/`"bytes"` and `[policy.locks] require_outputs = true` still apply) | `true` |
| `site_dir` | path | `"./docs_src/site/"` when that directory exists |
| `scratch` | path inside the pipeline: where `data.scratch()` puts throwaway files, which are not assets and ignore themselves in git. Not at or inside a declared dataset, files asset or model, nor where a glob's folders reach (`./_data/**/*.parquet` reaches `_data/_scratch`), whose files it would join and go to the store with; and not holding one, which deleting the scratch folder would delete. Such a value is refused, and so is `data.scratch()` when the default would be there (name one outside, e.g. `"./_scratch"`) | `"./_data/_scratch"` |
| `enable_data_download` | bool | `false` |
| `show_reviews` | bool: whether sites show the reviews recorded of this pipeline's assets, its own site and every catalog that has it. In a `catalog.toml`: of every pipeline in that catalog. {ref}`More below <config-site>` | `true` |
| `includes` | list of paths or globs: more files of asset tables, of any kind (`[claims.*]`, `[tables.*]`, `[charts.*]`, …). Paths inside them are relative to the pipeline's folder. An included file holds asset tables only (no `[project]`, no `[[review]]`, no `includes` of its own), and a name may not be declared twice. `claims = [...]`, its name before 0.7.0, is refused with a message to rename it | `[]` |
| `reviews` | list of paths or globs: the review files to read ({doc}`../guide/audit-a-result`) | `["./reviews/*.toml"]` when that folder exists |
| `code` | a path, a folder or a glob, or a list of them: code that every asset of this project is made by, added to what each names of its own ({ref}`config-code`) | `[]` |
| `sources_last` | string: what ends the line of sources under every chart, such as `"Authors' analysis"` ({ref}`config-chart-sources`) | `""` |
| `chart_style` | a name, a row of colours, a table or a `.toml` file: the colours and letters of the charts that ChartBook draws, in this project's paper and on its site ({ref}`config-chart-style`). In a `catalog.toml`: on every page of that catalog | `"outlook"` |
| `tex_files` | list of paths or globs: LaTeX files whose `\cbcheck` citations `chartbook run --check` checks, in this order, with the files they read in. A `.tex` file that git tracks, is not reached from here and has a citation that no file read has too fails the check ({doc}`../guide/numbers-in-a-paper`) | `[]` |

Each field has the one type the table gives, and a value of another type is refused by `chartbook run --check` and `chartbook docs build` (a `catalog build` leaves that version's site out, with a warning): the error names the file, the table and the key, says what the value is, and shows the form to write. Nothing is guessed. `chartbook run` builds such a pipeline and then fails, saying its checks were not run and why (an upstream that `--upstream` builds on the way gets a `warning:` line instead); a read does not check it; and a snapshot of such a manifest is made with its bytes and documents but records no index, and says so (`index not recorded: …`); what this page says "does not load" below is refused in the same places. A list is written in brackets even with one item: `contributors = "Alice Smith"` is refused, not read as a list of one (it would otherwise be read letter by letter); write `contributors = ["Alice Smith"]`. The same holds in every table below: `path`, every `*_path` and `docs` are strings, and `tags`, `sources`, `providers` and `provider_links` are lists of strings.

Unknown keys in `[project]` produce a warning naming the closest known key, so typos don't silently become dead metadata.

`name`, `maintainer` and `copyright` are each one line of at most 200 characters. The default React sites take any character that shows: `What Moves the Term Premium? (Working Paper)` is a good name. The Sphinx and MkDocs writers put these values into the site tool's configuration file, so with one of them ({ref}`the look of your sites <config-site>`) a value may hold only letters of any script (`Jiří Novák`, `Łukasz`, `金利`), digits, spaces, the punctuation `-_.,!?&:'` and the copyright sign `©`. `chartbook docs build` and `chartbook run --check` refuse the rest by the writer you have set, before anything is built, and name the file, the field and the first character that is not taken. A catalog's `name` and `chartbook catalog init --title` follow the same rule.

A fully populated pipeline:

```toml
[project]
name = "CRSP Treasury"
description = "Treasury Securities Data from CRSP"
maintainer = "Maya"
contributors = ["Maya", "Sam"]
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

It is shown on the pipeline's documentation page, and {doc}`chartbook run <cli>` executes it. `build` in `[project]` means the same and is still read; {ref}`[scripts] <scripts>` is where it and any other named command go.

(pipeline-identity)=
## Pipeline Identity

Every pipeline has a canonical ID, ideally scoped: `scope/name` (e.g. `ftsfr/crsp_treasury`). An explicit `id` in `[project]` always wins. Otherwise the ID is derived from the pipeline's repository, by one rule:

- **At the top of a git repository with a remote**, the pipeline is named after the repository: its `repo_url`, or else its git `origin` remote, `https://github.com/ftsfr/crsp_treasury`, gives `ftsfr/crsp_treasury`, whatever the folder it is in is called. A clone from that address into another folder, a git worktree of it and a renamed folder are the same pipeline.
- **In a subfolder of such a repository**, the scope comes from the remote and the name from the subfolder: `yield-curve/` in `github.com/acme/monorepo` is `acme/yield_curve`.
- **With no remote**, the folder's name, bare: `first-pipeline/` is `first_pipeline`. A clone of a folder on disk has that folder's path for its remote, which names no repository, so it takes its own folder's name too. A git worktree has the ID of the main checkout, whatever its own folder is called. A folder outside any git repository that sets `repo_url` takes the scope from `repo_url` and the name from the folder: `scope/folder`.

The remote may be written in any form git takes (`https://`, `ssh://`, `git@host:path`, `host:path`, with any user), and gives one ID however it is written: the scope in lowercase, and the name written as a folder's is, in lowercase with `_` for `-` and spaces (`github.com/Acme/CRSP-Treasury` is `acme/crsp_treasury`). The ID is the last two parts of the address's path, so a GitLab subgroup gives its last group (`gitlab.com/grp/sub/rates` is `sub/rates`), an Azure DevOps address `_git/<repository>` (https) or `<project>/<repository>` (ssh), and a name of nothing but dots gives the folder's; set `id` for any of these. An SSH host alias from `~/.ssh/config` (`git@github.com-work:acme/rates.git`) is another host: the ID is the same, `acme/rates`, but its address is not `github.com`'s, so snapshots made through it are taken for another repository's wherever a dependency keeps to one.

**What a changed ID is not followed through.** `chartbook lock inputs --update` and `chartbook run --check` say when a dependency's ID has newer snapshots under another ID of the same repository, and name the entry to write. They do not follow it when the repository moved to another address while a folder on this machine is still checked out at the old one, or when a pipeline in a subfolder of a repository moved to another subfolder; give the dependency's new ID by hand then. On the command line, `chartbook run --check` and `chartbook ls` read a catalog from its folder as you named it, links and all; other commands read it from the folder links lead to.

`repo_url` comes before the remote (one that names no host, such as `"TBD"`, gives way to it), so a fork whose manifest names its upstream's repository keeps the upstream's ID. So does a project copied into a new repository with its manifest, which then claims the original's ID; `chartbook run --check` warns when `repo_url` and the git remote name two repositories, and says what the ID would be without it.

So adding a remote to a pipeline that had none changes its ID, from `first_pipeline` to `testorg/first_pipeline`, and its next snapshot is made under the new one. Whatever goes by the ID goes with it: a catalog's Versions page and a model's versions list the snapshots of each ID apart, and the pipeline's pages in a site move, since their path holds its ID (`cb/pipelines/testorg--first_pipeline_README.html`). A dependency named by the old ID stays at the last snapshot made under it: `chartbook lock inputs` and `chartbook lock inputs --update` say when the store has newer snapshots of the same repository (by its address, or by its first commit where a snapshot records no address, or a clone of it whose remote was set to a new address, as when the repository moves to another owner) and folder under another ID, and name the entry to write, `"first_pipeline" = { id = "testorg/first_pipeline" }`; `chartbook run --check` warns when a catalog's key, or a dependency named by its ID, is not what the pipeline's folder calls itself now. Set `id` to keep one ID whatever happens to the folder or the remote.

Two checkouts of one repository share an ID. Catalogs show the snapshots published to their stores, independently of checkout folders.

Each part of an ID is letters without accents (`zurich`, not `zürich`), digits, `.`, `_` and `-`, and names folders on every machine that builds or reads the pipeline (its store folder, its site pages, a cache), so a pipeline's folder is refused an ID with a part Windows cannot name (a snapshot, store or lockfile that already names one is read and built as it is, and `chartbook init` refuses such a project name before it makes anything): one ending in `.`, which Windows drops (`acme/foo.` would share `acme/foo`'s folders), and a device name (`con`, `aux`, `nul`, `prn`, `com0`–`com9`, `lpt0`–`lpt9`, with or without an extension). An ID is at most 200 characters, so that every folder named after it fits the 255 characters a folder's name may have.

A scope derived from a remote is in lowercase, and a reference must be too: `Acme/rates`, as a web page shows the owner, does not find `acme/rates`, and the error suggests it.

Anywhere a pipeline reference is accepted (`data.load`, `chartbook data get-path`, `chartbook data get-docs`), three forms work:

```python
data.load(pipeline="crsp_treasury", dataframe="prices")                           # bare, if unambiguous
data.load(pipeline="ftsfr/crsp_treasury", dataframe="prices")                     # canonical
data.load(pipeline="https://github.com/ftsfr/crsp_treasury", dataframe="prices")  # URL, normalized
```

If a bare name matches pipelines in more than one scope, chartbook errors and lists the candidates. See {design}`toml-format-v2` for why identity works this way.

Two extensions of the ID grammar are **reserved**: the parser recognizes them and refuses them with a "not yet supported" error, so they can be given meaning later without changing what any existing ID means.

| Reserved form | Example | For |
|---|---|---|
| `scope/name@rev` | `ftsfr/crsp_treasury@a1b2c3d` | Pinning a revision |
| `registry/scope/name` | `charthub.example/ftsfr/crsp_treasury` | Naming the registry that resolves an ID |

A registry prefix is the first of exactly three components, and looks like a host — it contains `.` or `:`, or is `localhost` (the rule Docker uses). `acme/rates` therefore means the same thing whether or not a registry ever exists, and a two-component ID is always `scope/name`, even if the scope contains a dot. See {design}`asset-graph`.

## `catalog.toml` and several stores

A catalog lists stores, independently of pipeline manifests. To share one with co-authors, see {doc}`../guide/catalogs-and-data`. `chartbook store add` writes it for you.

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

A pipeline in one or several `pipelines` lists is written to those stores. For a pipeline in none, `chartbook snapshot` asks once at a terminal, and writes the answer here; where nobody can be asked, and with `chartbook run --snapshot`, which never asks, it goes to the first store that is not `read_only`. `chartbook ls stores` shows which store that is, or, where there are several to write to, the pipelines that go to each. If you cannot write to that first store and it is not marked `read_only`, a snapshot stops before the build, with what to type: it goes to no other store without a word. So one project can be in two stores: one that somebody shared and you only read, and one of yours, where your snapshots go. `chartbook snapshot --store NAME` says it for one snapshot; reads always search all stores, with newest snapshots chosen within a repository. `read_only` prevents writes: a snapshot sent by name to such a store, with `--store` or `pipelines`, is refused. Where every store is read-only, `chartbook snapshot` and `chartbook run --snapshot` ask at a terminal whether to open a store of yours, and add it here; elsewhere they stop, with the command that does. A store that says it is another person's (`chartbook store own`) is not offered. `chartbook store add --read-only` sets `read_only`, and so does a plain `chartbook store add` of a store whose folder you may not write to. The first store added to a catalog that lists none takes new snapshots, unless it is read-only; the store that was in use is listed too if it holds any. Commands write your own store as `~/.chartbook/store`, which is right for each person who reads the file. A relative URL names a folder relative to this file. Duplicate locations are rejected. `CHARTBOOK_STORE` overrides the catalog with one isolated store. Without catalog stores the settings' `[store] url`, then `~/.chartbook/store`, remain the fallback.

`[pipelines."ID"]` accepts only `disabled`, `repository` and `first_commit`. `chartbook catalog disable acme/hidden` writes `disabled = true`: the pipeline is hidden from your catalog, and nothing is deleted. `chartbook catalog enable acme/hidden` shows it again. One ID is one pipeline: where snapshots from several repositories claim an ID, `chartbook ls`, `chartbook search` and `chartbook catalog build` leave that pipeline out, list the rest, and print, for each repository, the line that says which the catalog shows. What reads or pins by that ID stops until you choose. The same note says which one a read from no pipeline means (`data.load("acme/rates:yields")` in a script outside any pipeline, or `chartbook path`); inside a pipeline, its `[dependencies]` entry says it. A repository with a remote is named by its address (`repository = "https://github.com/acme/rates"`). One with no remote is told from another by its first commit alone, so it is named by that, in full: `first_commit = "4f2a91c…"`, which `git rev-list --max-parents=0 HEAD` prints in the pipeline's folder. Amending the first commit of a pipeline with no remote, or running `git init` in its folder anew, makes its next snapshot one of another repository, and `chartbook snapshot` says so when it makes it, with the line to write. Working-folder paths and member globs are replaced by snapshots. Use `chartbook catalog migrate` to upgrade a former catalog file. `chartbook.links.toml` beside a consumer's manifest supplies explicit local working-copy overrides; never commit it. The `.gitignore` that `chartbook init` writes lists it; in a pipeline made another way, add `/chartbook.links.toml` to its `.gitignore`.

**When the ID changes.** An ID that comes from the git remote changes when the repository is renamed, moved, or first given a remote. `chartbook run` then says what the pipeline was called at its last build. To keep its snapshots in one list, write the old name under `[project]`, `id = "acme/rates"`.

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

**One thing is required with no policy: a chart names the dataframes it is drawn from,** in
`depends_on`, or in `data` for {ref}`a chart written as text <config-text-charts>`. Write
`depends_on = []` for a chart that is drawn from no data, such as a diagram. A policy with a
`charts` list of its own replaces this, and `charts = []` under `[policy.required]` asks nothing.

Nothing else is required that a `[policy.required]` list does not name. A kind left out of `[policy.recommended]` keeps ChartBook's recommended fields
(`maintainer`, `sources`, `units` and so on); `charts = []` turns them off for charts. Without a
`[policy]` section, ChartBook's other recommended fields are warnings. A {ref}`chart written as text
<config-text-charts>` whose lines all have units has its `units` already.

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
a rule a policy writes is a requirement: `chartbook run --check` and `chartbook audit` fail
on any finding.

```toml
[[policy.reviews]]
kinds = ["claim", "chart"]        # asset kinds the rule covers
scope = "method"                  # "method" (how it is made) or "text" (what is written)
min_count = 1
match = { reviewer_type = "human", role = ["ivv", "lead"], verdict = "approved" }
label = "A person approved how it is made"
```

`match` compares the free-form fields of current reviews: equal values, or any entry of a list. A
rule counts approvals: a review that rejects, or has no verdict, or approves with changes or conditions
(`accepted with changes`, `approved pending ...`), meets no rule, and the finding names
it as not counted. An approval begins with a word of approval and says nothing that negates or
qualifies it, in a comment behind a colon, a dash or a comma too: `Approved: all good` is one, and
`approved in principle`, `checked and wrong` and `Approved: but fix the unit` are none
(see {doc}`claims-and-tables`). A rule whose `match` has a `verdict` counts the verdicts it names, a word of your
own included. A
rule covers the pipeline's own assets and the dependency assets `chartbook.lock` pins. A kind that takes no
review of that scope is refused: `method` is of dataframes, tables, charts, models, notebooks and claims, `text` of
claims, notes and files. The words from before 0.9.2 are read for each kind, and a warning gives the lines to write
({ref}`upgrading-reviews`).

**Reviews of a dependency.** `[policy.dependencies] reviews` says whose reviews count for a
dependency's assets:

```toml
[policy.dependencies]
reviews = "own"     # default: only reviews in this repository count
# reviews = "adopt" # the reviews each dependency commits of its own assets count too
```

With `"adopt"`, a dependency's reviews are read at the commit `chartbook.lock` pins, and judged
against the pinned assets. The checks read what is on this computer and fetch nothing: where that
commit is not here, they say that its reviews were not read, and name the line that gets it,
`chartbook lock inputs`. A review of the whole dependency (`chartbook review add acme/rates`)
counts under either setting. See {doc}`claims-and-tables`.

**Output lock rules.** `[policy.locks] require_outputs = true` makes `chartbook run --check`,
`chartbook run --frozen`, `chartbook audit`, `chartbook lock --check`,
`chartbook lock outputs --check`, and `chartbook snapshot` fail when any eligible output asset is missing from the `outputs`
half of `chartbook.lock` (even if `[project] lock_outputs = false`). An asset with `lock_output = false` is exempt.

```toml
[policy.locks]
require_outputs = true
```

To enforce a pipeline's policy in CI, run `chartbook run --check` ({doc}`cli`). `--policy FILE` replaces the pipeline's policy; otherwise the machine catalog's policy supplies a fallback. Catalogs compare stored metadata with their `[policy]` on the Diagnostics page. See {doc}`claims-and-tables` for review scopes and `[policy]` examples.

(config-universal)=
## Keys Every Asset Takes

Every kind of asset, `[dataframes]`, `[charts]`, `[tables]`, `[notebooks]`, `[notes]`, `[models]`, `[files]` and `[claims]`, takes these keys:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | left out (a note's or a notebook's is its first `# Heading`) | Display title |
| `description` | string | left out | One line |
| `tags` | list of strings | `[]` | For filtering and grouping. Kept as you write them, and capitals count: `GDP` and `Gdp` are two tags |
| `docs_path` or `docs` | string | left out | The write-up on the asset's page: a Markdown file, or the text itself, not both. Not taken by notebooks and notes |
| `depends_on` | list of references | `[]` | What the asset was made from. Where a build changes the rows of a dataframe named here and does not write the asset again, `chartbook run` says so, and no snapshot is made of it ({ref}`more <older-than-its-data>`). Each reference names its kind: `"dataframe/yields"`, `"chart/curve"`, `"claim/peak_10y"`, or `"acme/rates:dataframe/yields"` for an asset of a pipeline in {ref}`[dependencies] <dependencies>`. Whole assets only, no `#part`; a local name must be declared, and a cycle is an error |
| `code` | a path, a folder or a glob, or a list of them | `[]` | The code that makes the asset. Optional: name it, and a review of its method ends when one of those files changes ({ref}`config-code`) |
| `verified_by` | list of tables | `[]` | Tests that back the asset: `{ tool = "pytest", target = "…" }`, `{ tool = "command", run = "…" }`, `{ tool = "lean", file = "…", theorem = "…" }` ({doc}`claims-and-tables`) |
| `publish` | `true` or `false` | `true` | `false` leaves the asset out of `chartbook publish` and of a catalog's site. It is still snapshotted, so your own pipelines can read it, and it is on the pipeline's own site. A published page that draws it with `![...](cb:...)` fails `chartbook run --check` |
| `keep` | `true` | left out | Keep every version in the store ({doc}`../guide/keeping-costly-outputs`) |
| `lock` | `true` | left out | A pipeline that depends on this one pins it in its `chartbook.lock` ({ref}`lock = true <lock-true>`) |
| `lock_output` | `true`, `false`, or `"bytes"` for a dataframe | `true` for a dataframe in a file, `false` for the rest | Whether **this** pipeline's own `chartbook.lock` holds the asset's fingerprint ({ref}`lock_output <lock-output>`). Not taken by claims and tables |

Keys from before 0.7.0 are refused in a working folder, each with the line to write instead: `dataframe` on a chart, `trained_on` on a model, `inputs` on a dataframe and `derived_from` on a claim are all `depends_on` (`dataframe = "yields"` becomes `depends_on = ["dataframe/yields"]`), and a notebook's `publishable` is `publish`. A snapshot made by an earlier ChartBook is still read.

(config-code)=
### The code that makes an asset

`code` is optional. An asset that names its code gets one more protection: a review of its method covers those files, and ends when one of them changes ({doc}`../guide/audit-a-result`).

```toml
[project]
code = "src/settings.py"                       # of every asset

[tables.payrolls]
code = ["src/payrolls.py", "src/pull_*.py"]    # a file, a folder ("./src") or a glob ("src/**/*.py")
```

- **On the page.** An asset's page says its code, and a chart's page the code of the data it is drawn from too. In a catalog, and on the pages of a snapshot, each path is a link to the file on GitHub at the snapshot's commit, where `repo_url` or the git remote is there.
- **Which files.** Those of the project's folder that git tracks, or would add. A path that leaves the folder is refused, and `chartbook run --check`, `chartbook audit` and `chartbook review add` stop at a path, a folder or a glob that matches no file, a built notebook among them: name its `.py`.
- **What is a change.** Anything in a file but its line endings: a comment and a blank line too. A new file that a folder or a glob takes in is one, and so is a file that is gone.
- **Naming it later** ends the method reviews an asset has, once: nobody had said that they read its code. It changes no pin and no other review.
- **Of what:** dataframes, tables, charts, models, notebooks and claims. A note and a file are text: `code` there is refused, and the project's does not reach them.
- **Not among them:** `chartbook.toml` and `chartbook.lock`, which a folder or a glob passes over, and a symbolic link, which no reader follows. A link whose target is not named too is refused: name the file itself. Nor are the files that an editor or a system leaves beside yours (`.fit.py.swp`, `fit.py~`, `.#fit.py`, `#fit.py#`, `.DS_Store`), unless you name one exactly. In a folder without git, caches and environments (`__pycache__`, `.venv`, `node_modules`) are passed over.
- **To ask for it everywhere,** write `tables = ["code"]` under `[policy.required]`. A `code` under `[project]` meets that too.

## `[charts]` — Chart Definitions

There are two kinds of chart. {ref}`One written as text <config-text-charts>` is a few lines here, and ChartBook draws it. One that your script draws is a file, and its table says where it is:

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
path = "./_output/revenue_trend.html"        # .html, .png, .jpg, .svg, or .pdf
preview_path = "./_output/revenue_trend.pdf" # optional static preview (e.g. for \cbchart in LaTeX)
excel_path = "./excel/revenue_trend.xlsx"    # optional Excel version
docs_path = "./docs_src/charts/revenue_trend.md"
```

A chart's `path` can be an interactive `.html` file (Plotly, Altair, Bokeh, etc.) or a static image/PDF (`.png`, `.jpg`, `.jpeg`, `.webp`, `.svg`, `.pdf`). For `.html` charts, an optional `preview_path` (`.pdf`, `.png`, `.eps`, `.jpg`) lets `chartbook export tex` (`\cbchart`) embed a static graphic in LaTeX while the catalog renders the interactive HTML.

**What a catalog can show.** A pipeline's own site shows every one of these, with the scripts that an `.html` file loads from its own folder (Plotly's `include_plotlyjs="directory"`). A catalog is made from a store that other people may write to, so it is stricter:

| The chart's file | In a catalog |
|---|---|
| `.html` that Plotly wrote | Drawn, interactive. On a Sphinx or MkDocs site, only one with its Plotly in the file (`write_html("x.html")`); the others are as in the third row |
| Other `.html` that holds all it needs | Drawn, in a frame of its own with no access to the web |
| Other `.html` that loads its scripts from the web (Bokeh from its CDN, folium, Altair without `inline=True`), or from a file beside it | Not drawn |
| `.svg`, which can hold a script | Not drawn |
| `.png`, `.jpg`, `.webp`, `.pdf` | Shown |

**A report with files beside it.** Quarto and R Markdown write an `.html` report and a folder of its pictures and styles, `report_files/`. Declare the `.html` alone, as a chart. The project's own site and `chartbook publish` take the files beside it too, and a catalog has only the file that is declared. To have the report whole in both, write it as one file: `embed-resources: true` in Quarto, `self_contained: true` in R Markdown. `chartbook run --check` names a report that needs it, and any file that the report shows and that is not there.

(config-text-charts)=
### A chart written as text

Name a dataframe and the columns to draw. `chartbook run` draws the chart after the build, and `chartbook charts draw` without one. A project that has only such charts, of another project's data, needs no `build` script. In a git dependency without one, a chart is drawn where git has its data, and is otherwise not built:

```toml
[charts.yields]
name = "Treasury yields"
caption = "Daily, constant maturity."
data = "dataframe/treasury_yields"
y = ["dgs10", "dgs2"]
```

| Key | Required | Meaning |
|---|---|---|
| `data` | yes | The dataframe, of this project or of one in `[dependencies]`: `"acme/rates:dataframe/treasury_yields"`. It is the chart's `depends_on` too, so you do not write that |
| `y` | yes | The columns to draw, one line each |
| `y2` | no | The same, read on a second axis, on the right. `y` and `y2` have 8 lines at most together |
| `type` | no | `"bar"` draws `y` as bars. `y2` is always lines |
| `y_scale` | no | `"log"` for a log vertical axis, in a chart of lines with no `y2`. Every value must be positive; the numbers and `cb:` points stay those of the data |
| `shade` | no | Explicit shaded intervals (at most 2 entries): inline `x` bands, inline `y` bands, or a `(start, end)` interval dataframe ({ref}`below <config-text-charts-shade>`) |
| `pivot` | no | Reshape a single-key long table: `{ on = "country", values = "spread" }` ({ref}`below <config-text-charts-pivot>`) |
| `x` | no | The column along the bottom: dates or numbers, and for bars names too. Left out, it is the dataframe's `date_col` |
| `name` | no | The title on the site, and the caption of the figure in a paper |
| `caption` | no | A note under the chart. It is printed as `Note: …` |
| `sources_line` | no | The whole line of sources, in place of the one that ChartBook writes |

The other keys of a chart work as above, but for `path` and `preview_path`. ChartBook writes `_output/charts/yields.html` for the site and `_output/charts/yields.pdf` for a paper. `chartbook docs build` draws the chart too, if its data or its entry changed.

A chart shows all of its dates. To show a part of it, give the limits in the claim that is about that part ({ref}`claims-shown-by`).

**The name and the unit of a line** are those of the column, {ref}`where the dataframe is declared <config-series>`: `series.dgs10 = { name = "10-year Treasury yield", unit = "pct" }`. A column with no name there is shown by its own. For another name in this chart alone, write a row for each line:

```toml
y.dgs10 = { label = "10-year" }
y.two = { column = "dgs2", label = "2-year" }   # `two` is its name in an address
```

**A point has an address:** the chart, the line and the date. `cb:chart/yields#dgs10/2026-12-31` is checked wherever a claim's value is ({doc}`claims-and-tables`). Click a point on the site to see its address, with a button that copies it. A site built with Sphinx shows the chart and no addresses. Along an axis of numbers it is `#rate/2.5`.

**What is refused,** with what to do: lines in two units on one axis, a line with no unit beside one that has one, two rows for one date, a column that is not numbers, and a column that is not there. An infinite value is refused too: leave that row empty. So is an option of a drawing library, such as `stacked` or `legend_position`, which would do nothing. You may add fields of your own, such as `legend_note` or `lag_days`.

**A line is broken where its own series has a hole.** How often a series has a value is read from its own dates, on both sides of each long step: a monthly one is broken where a month is missing, in a table of daily rows too, and a daily one goes on over up to ten days without a value, as over a holiday. A series that is quarterly until 1977 and monthly since is one line. So are dates at no regular step, such as those of meetings or trades: a line is broken only where it is clear that a value is missing. Over numbers, an empty row is a gap. A value with a gap on both sides is a dot.

**A formula** has series of the dataframe, numbers, `+ - * /` and brackets. Its key is the line's name in an address:

```toml
y.dgs10 = { label = "10-year" }
y.slope = { formula = "dgs10 - dgs2", label = "10-year less 2-year" }
y2.policy_rate = "effr"                 # on the right; the legend says so
```

`y.slope = "dgs10 - dgs2"` is the short form, and the line is then called `slope`. ChartBook knows that the difference of two series in `pct` is in `pp`, and draws both on one axis. Where a formula multiplies or divides, it asks for the unit: `{ formula = "100 * (dgs10 - dgs2)", unit = "bps" }`. Nothing is converted unseen. What is certainly wrong is refused: two terms of one thing in two scales, such as a return in `decimal` less `rf / 12` in `pct`, and a result that does not come out in the `unit` you wrote, such as `USD:M` over `USD:B` as a `ratio`. The message has the formula to write where ChartBook could work out that it is the same quantity. Two terms in two scales need the factor between those scales: `bonds + 0.35 * loans / 1000`, with bonds in `USD:B` and loans in `USD:M`, or `1200 * r - rf` for a monthly fraction less a yield in percent. A weight such as `0.35` or `0.25` is no such factor, and neither is one number that has both in it, such as `0.12` for 12 / 100: write the two apart. Of a product or a ratio, where a number may either turn a scale or weigh (`1000`, `0.4`), or the units make another (a price times a number of shares), your `unit` stands as you wrote it. `decimal` is a share (0.05 is 5 percent) and `ratio` is a plain ratio, such as a price over earnings, so each has an axis of its own. A column whose name has a space or a sign in it, begins with a digit, or is a number, goes by a short name in a formula, which you give it on the dataframe: `series.assets = { column = "Total assets" }`. A number in a formula is a number: where a column is called `10` too, `10 - effr` is refused, with a line for each of the two it may mean. A date on which one of the series has no value has none for the formula. Where that leaves fewer than half of a series' dates, as of a weekly series over a quarterly one, `chartbook charts draw`, `run` and `run --check` say at how many the line is drawn: bring the series to one frequency in the script that writes the dataframe.

**Bars** stand over dates, or over names in the order of the rows. Over dates that are one a month, a quarter or a year, each bar stands over its whole month, quarter or year, whichever day of it the data has, and whatever other rows the table has:

```toml
[charts.holders]
name = "Who holds Treasuries"
data = "dataframe/holders"
type = "bar"
x = "holder"
y = ["y2025", "y2026"]
```

In the address of a bar over a name, one dash stands for whatever is not a plain letter, a digit, a dot, `_` or `-`: `cb:chart/holders#y2026/Non-bank-dealers`. A name with no plain letter or digit in it, as one in Chinese, has no address, and the PDF has no letters for it: `chartbook run` names those.

(config-text-charts-pivot)=
**A long (tidy) table** with one entity column (`country`, `unique_id`, `permno`) can be reshaped wide with `pivot`, using Polars' parameter names:

```toml
[charts.cds]
name = "5Y Sovereign CDS"
data = "dataframe/sovereign_cds"
pivot = { on = "country", values = "spread" }
y = ["Italy", "Spain"]
```

Only the requested entities are read from the table, and duplicate `(x, on)` pairs are refused (never aggregated silently). Entity names with spaces or punctuation take a short key: `y.us = { column = "United States" }`. A formula names an entity as it is in the table, or by the short key of its line, so a name with a space or a sign in it, or one that is a number, such as the permno 10107, needs a line of its own: with `y.it = "Italy"`, the difference is `y.gap = "us - it"`. Those lines are drawn too. For the gap alone, give the entities short names in the script that writes the table. Where `values` holds mixed units across entities, leave the unit off the dataframe column and declare `unit` on each line (`y.cpi = { column = "CPI", unit = "index" }`). A formula of those entities knows it.

(config-text-charts-shade)=
**Shaded bands** highlight explicit vertical (`x`) or horizontal (`y`) intervals, or intervals read from a `(start, end)` dataframe such as NBER recessions:

```toml
shade = [
  { label = "Out-of-sample", x = ["2020-01", "2024-12"] },
  { label = "Target band",   y = [1.5, 2.5] },
]
```

One entry takes as many intervals as there are, and `""` is an open end: `x = [["2001-03", "2001-11"], ["2007-12", "2009-06"], ["2020-02", ""]]`.

Or backed by an interval dataframe (automatically added to `depends_on` and `Sources:`; a `null` end shades through the end of the chart):

```toml
shade = [
  { label = "NBER recessions", data = "fred:dataframe/nber_recessions", start = "peak", end = "trough" },
]
```

**A band that begins at a time of day** stands in the chart's time zone. Where the dates of the chart have a zone, write the bound with one too, `2026-01-05T09:30:00-05:00`; where they have none, write it without. One of each is refused, and so it is for the columns of an interval dataframe. A day alone needs no zone.

**Filters, lags, rolling transforms and joins** are not for here: make the column in your build script (linked via `code` and `verified_by`). Colours and letters are the same for all the charts of a project ({ref}`config-chart-style`). For one that looks like no other, use a script.

**If you share the project,** write `requires_chartbook = ">=0.9.3"` under `[project]` with the first such chart, so that an older ChartBook says to upgrade. `chartbook review add` writes it too.

**When the data change,** `chartbook run` draws the chart again. Until then `chartbook run --check` and `chartbook audit` fail on it, and a number that cites it is held to the data as they are now. Where the data cannot be read on this computer, they say which chart was not compared and why, and `run --check` does not say OK. A build script that reads a point with `chartbook.charts.get` reads the chart of the last run: type `chartbook charts draw` before it in the script.

(config-chart-style)=
### Colours and letters

The charts that ChartBook draws have one look, on the site and in a paper. To have your own, for all the charts of a project:

```toml
[project]
chart_style = { colors = ["#1f3a5f", "#b5542b"], font = "serif" }
```

| Key | Meaning | Left out |
|---|---|---|
| `colors` | The colours of the lines and bars, in order, 8 at most. Where a chart has more lines than you name, it goes on with those of ChartBook's own that are least like yours | ChartBook's own |
| `dark_colors` | The same for a site in the dark | Worked out from `colors` |
| `font` | The letters in a paper: `"serif"`, or `"sans"`, which is Inter, as on the site | `"sans"` |
| `font_size` | Their size in a paper, in points | `8`, and `9` with `"serif"` |
| `line_width` | The width of a line in a paper, in points | `1.25`, and `1` in a chart of more than 1,000 points |

There are shorter ways to say it:

- **A name:** `chart_style = "outlook"` is the look they have if you say nothing. `"bright"` has stronger colours.
- **Colours alone:** `chart_style = ["#1f3a5f", "#b5542b"]`, or in one string, `"#1f3a5f,#b5542b"`.
- **A file for several projects:** `chart_style = "house.toml"`, with the same keys in it. The path is read from the folder of `chartbook.toml`. Whoever clones the project needs the file too, so commit it.

To try a look without keeping it, name it in the command. Colours alone leave the letters as they are. The next `chartbook run` goes back to the project's own:

```bash
chartbook charts draw --style bright
```

**In a catalog,** every chart that ChartBook drew has the same colours, whatever each project chose for its paper. Choose them with `chart_style` under `[project]` in your `catalog.toml`. For every site you build, put it under `[site]` in {ref}`your settings <config-site>`: it gives a site its colours where the project or the catalog names none, and leaves papers as they are. A Plotly chart that a script drew with Plotly's own colours takes them too. One whose script chose its colours keeps them. A site built with Sphinx or MkDocs shows each chart as its project drew it.

The two named looks are told apart by people who do not see red or green well. With colours of your own, print the chart in grey once and see.

(config-chart-sources)=
### The line of sources

Every chart has a line under it, on the site and in `\cbfigure` and `\cbnotes`:

```text
Sources: Bloomberg, FRED, Authors' analysis
```

ChartBook writes it from the `sources` of each dataframe the chart depends on, each once and in alphabetical order. It looks at what those dataframes depend on too, also in another project. The end is `sources_last` under `[project]`:

```toml
[project]
sources_last = "Authors' analysis"
```

It begins with `Sources:` also where there is one. To write the line yourself, put `sources_line = "Source: Refinitiv"` on the chart: it is printed as you typed it. Where a chart written as text has no source to name, `chartbook run --check` warns. It warns too where another project does not say the sources of its data, or they are not known here, as of a project that only your dependency reads: the line then has `data of acme/rates`.

Where a chart is not drawn, its page says why. Give it a `preview_path` that is a `.png`, and that picture is shown in its place, on its page and on its card.

A chart's `depends_on` names the data it draws (see {ref}`config-universal`), and one of `docs_path` (a markdown file) or `docs` (inline markdown, usually a multi-line string) gives its write-up; not both.

`keep = true` says every version of the chart is kept in the store; it is the one value the key takes, and it is left out otherwise. The same key goes on an asset of any kind: {doc}`../guide/keeping-costly-outputs`.

(lock-true)=
`lock = true` says a pipeline that depends on this one pins the chart in its `chartbook.lock`. It is the one value the key takes, and it is left out otherwise. A dataframe, a model, a claim and a table with data (a `.csv`, a `.toml` or `data`) are in a lockfile whatever the key says, since they are what code reads. A chart, a display-only table, a notebook, a note or a files asset is in it only with the key: each is drawn from the data, and drawn anew by every build, so a pin of its bytes can be met only by someone who shares a store with whoever pinned it. Without the key it is read from the snapshot the lockfile names, and not pinned (`chartbook lock inputs`, {doc}`cli`). (A pipeline that depends on this one as a `git` repository pins every asset of it, with the key or without.) Use it for a file that is an input and not an output, a spreadsheet of parameters kept by hand, say:

```toml
[files.parameters]
path = "./_data/parameters.xlsx"
lock = true
```

There is no setting for a whole kind.

(lock-output)=
`lock_output` controls whether **this** pipeline's own file-backed asset is recorded in the
`outputs` half of `chartbook.lock` (independent of `lock = true`, which tells *downstream*
pipelines what to pin):

- `lock_output = true` / `false` on any file-backed asset (dataframes default to `true` when
  `[project] lock_outputs = true`; every other kind defaults to `false`). A chart, a model or another
  file is held to its exact bytes, so set it only where a rebuild makes the same file.
- `lock_output = "bytes"` (dataframes only) requires an exact byte-for-byte `content_hash` match.
- Not allowed on `claims` or `tables`.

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
contact_required = ["No", "No"]
pre_approved = ["Yes", "Yes"]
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

`chartbook run --check` warns when a `path` names one such file (`transcripts_2026.parquet`) and no asset declares the rest (`chartbook run --check`, {doc}`cli`).

A glob, like a folder, is one dataframe, and `data.load` reads it in every `format=` it offers. Its write-up is `docs_path` or `docs`, not both, as for a chart.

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

A parquet or Arrow IPC file keeps its own schema and takes none. Polars' `comment_prefix` and `skip_rows` are not taken: DuckDB reads a comment, and skips rows, otherwise than polars does. A `format` ChartBook does not read, an option it does not pass on, or one of the wrong type stops the manifest from loading, and `chartbook run --check` says which. Each JSON lines file of a glob or a folder has its types inferred from its own lines, and the files are joined by their columns' names, so a field the later ones bring is kept. What is left to inference is each engine's own: DuckDB finds dates and times in text, keeps the zeros of `00123` as text, and reads a JSON field of numbers and text as JSON, where polars leaves text, reads a number and reads text; give a column its type with `schema_overrides` where the two must agree. A gzipped file is decompressed whole, in memory, each time it is read. A CSV file with semicolons between its columns, as a European Excel saves one, needs `read_options = { separator = ";", decimal_comma = true }`; `chartbook run --check` says so where it sees one.

An Excel (`.xlsx`), Stata (`.dta`) or pickle file is not one of these formats. Have the build write the table as parquet or CSV too and declare that, or declare the file as it is under {ref}`[files] <files>`, where ChartBook keeps it and does not read it.

`keep = true` marks a dataframe that cost something to make, the output of a paid API run over a corpus, say: every version of it is kept in the store, `chartbook restore` puts it back on disk (the newest version that passes `chartbook.lock`, else the newest), and a build that would make it again stops first ({doc}`../guide/keeping-costly-outputs`; {ref}`case by case <config-keep>`). It is the one value the key takes.

`date_col` must be the column's name exactly as it is in the data, capitals included. The build warns when the data has no such column, and `chartbook run --check` fails. A column of text is read as dates for the page's date range where the year comes first (`2020-01-31`), or comes last in four digits and the column shows which number is the month (`01/31/2020`). Otherwise no range is shown, nor for a number such as `20200131`. Store dates as dates where you can.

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
| `backend` | The engine: `duckdb` or `databricks` (experimental; `uv tool install "chartbook-cli[databricks]"`, and `chartbook[databricks]` in a project whose scripts read it). Another name is refused, unless a plugin provides it, so that nothing guesses |
| `url` | Where the engine's data is, public part only. `duckdb:///./_data/x.duckdb` is a file relative to the pipeline's root; `duckdb:////abs/path.duckdb` is absolute; `duckdb:///:memory:` is nothing on disk. A DuckDB url names the file and nothing else: no host, no user, no options after it |

| On a dataframe | Meaning |
|---|---|
| `source` | Which source it is in. Needed with `table` or `query`; not allowed with `path` |
| `table` | A table or view that already exists there: one to three dot-separated parts |
| `query` | SQL the engine runs when the dataframe is read, in the engine's dialect |

At most one of `path`, `table` and `query`; a dataframe with none is documented only. A dataframe in a source has no file, so `data.path()` and `chartbook path` refuse it and say what to use instead.

**Reading one.** `data.load("slopes")` gives a Polars LazyFrame, as for a file. The engine binds the query at once, so a name it does not know is refused then; collecting the frame runs it, and an error only running can find (a cast that fails on one value) is raised then, with the engine's message in it. `data.sql()` runs your own SQL with dataframes named in braces, `data.ref()` gives a dataframe's name in SQL for a query you run yourself, and `data.connect()` is the raw connection. See {doc}`api`.

**Credentials never enter the manifest.** A `url` with a user name or a password in it does not load. The machine supplies the rest, in this order: the environment variable `CHARTBOOK_SOURCE_<NAME>_URL` holding a complete URL (`CHARTBOOK_SOURCE_LOCAL_URL` for `local`); `url` under `[local]` in `~/.chartbook/sources.toml`; the manifest's URL alone, which is all a DuckDB file needs. The machine says where the engine is, not which it is: a machine URL for another engine than `backend` is refused. The index and the pages record the manifest's URL only.

**Other SQL warehouses.** `backend = "databricks"` is available as an experimental extra (`uv tool install "chartbook-cli[databricks]"`, and `chartbook[databricks]` in a project whose scripts read it). Support for Snowflake, Postgres, and BigQuery is planned; see the {doc}`../roadmap`.

**No writes.** A DuckDB file is opened read-only, afresh for each load, so a rebuilt file is seen on the next call. The pipeline's own tools make the tables (`src/build_duckdb.py` in `us-treasury-curve`); ChartBook names them. A LazyFrame from a DuckDB source keeps its own connection while it lives, and DuckDB locks the file against writers for that long: drop the frame before rebuilding the file in the same process. A `:memory:` source is the one exception: it holds nothing but what you put in it through `data.connect()`, so it is one writable connection for the life of the process.

**In the index and on the page.** The dataframe's `location` is `{ "kind": "table", "source", "backend", "url", "identifier" }` or `{ "kind": "query", "source", "backend", "url", "sql" }`. There is no `content_hash`, since a table is not bytes on disk; `definition_hash` hashes the identifier or the SQL, the source it is in, and the described columns, so a changed definition, place or schema shows. A table the engine cannot describe (not built yet, a typo in `table`, SQL that does not bind) gets a warning when the index is built and a record without columns. The page shows the columns, the first rows and, with `date_col`, the first and last date, read from the engine when the site is built; what cannot be read is said on the page, and the site is still built.

**What it does not do.**

- **Supported backends:** `duckdb` and `databricks` (experimental, with the same extra). Other SQL warehouses (Snowflake, Postgres, BigQuery) are coming soon.
- **A table is pinned as parquet.** A snapshot holds files, so `chartbook snapshot` writes a table or query in a DuckDB file out as a parquet file into the store, and another pipeline reads that copy by name, as it reads any pinned dataframe. A query's rows are written sorted on every column, so that the same rows give the same bytes. A table in `:memory:`, or one whose DuckDB file is not there, is recorded as not built, and the snapshot says why. A table or a query that cannot be read from a DuckDB file that is there stops the snapshot (`chartbook snapshot`, {doc}`cli`).
- **One source per query.** `data.sql()` runs in one engine: the source its tables and queries are in, with any files it names read alongside. A query that names two sources is refused.
- A catalog has no `[sources]`.

### Naming columns

Give columns code-friendly names: letters, digits and underscores, starting with a letter, such as `spread_10y_2y` or `dgs10`. Lowercase is safest. Such a name works unquoted in SQL, as an attribute in Python and R, and as part of an address (`term_premium#spread_10y_2y`).

A name for people to read, such as "10Y-2Y Spread", is metadata. Put it in a series table (next section), not in the data. A column called `10Y 2Y Spread` still loads and is still listed, but it has no address of its own until a series table gives it one.

(config-series)=
### Documenting a column: `[dataframes.<id>.series.<key>]`

A dataframe with a date column and several value columns holds several time series. To give one of them a name, units and a write-up of its own, add a series table under the dataframe:

```toml
[dataframes.treasury_rates.series.dgs10]
name = "10-Year Treasury Constant Maturity"
column = "DGS10"              # the column in the data; defaults to the key
unit = "pct"
range = { min = 0, max = 25 }
frequency = "Daily"
description = "The market yield on ten-year Treasuries"
docs_path = "./docs_src/series/dgs10.md"
```

**Units and bounds.** `unit` takes a unit ChartBook converts (`pct`, `bps`, `decimal`, `USD:M`, `pct/mo`, …; the table is in {doc}`claims-and-tables`), or any other text, which is kept as a label. A known unit over something other than a time period (`GBP/USD`, `USD/bbl`) is a label too. The older `units` key is still read, and a known name in it (`"Percent"`) is understood as that unit; give one of the two, not both. `bounds` is `"probability"`, `"correlation"` or `"nonnegative"`, and `range = { min = …, max = … }` gives limits in the column's unit, either end optional. `chartbook run --check` and the check after `chartbook run` test the built data against them: missing values are skipped, and `NaN` or an infinity fails. A dataframe read from a source is not tested, and a warning says so. A chart's `units` stays free text.

The key (`dgs10`) is the series' address inside the dataframe, `treasury_rates#dgs10`, so it may only contain letters, digits, `.`, `_` and `-`. If the column already has a code-friendly name, use it as the key and leave `column` out:

```toml
[dataframes.term_premium.series.spread_10y_2y]
name = "10Y-2Y Spread"
unit = "pp"
```

The column a table names may be spelled any way at all, which is how one called `10Y 2Y Spread` gets an address when the data cannot be changed. Every field is optional, and you may add fields of your own.

You do not have to declare a series for it to exist. Every column except the `date_col` is listed in the build's `index.json` whether or not it has a table; a table only documents one. The dataframe's page shows each column's `unit` and `description` in its Columns tab. Its `name` is the name of its line in {ref}`a chart written as text <config-text-charts>`, and is in `index.json`.

**A series address is for documentation, not for loading.** `treasury_rates#dgs10` names the column so that a name, units and a write-up can be attached to it. It does not load it: `data.load("treasury_rates#dgs10")` is refused, on purpose. ChartBook says where a dataframe is and which copy you get; picking columns and rows is for polars or SQL.

```python
rates = data.load("treasury_rates").select("date", "DGS10")     # polars
path = data.path("treasury_rates")                              # or the file, for anything else
```

A series' `docs_path` that points at no file is reported by `chartbook run --check`.

(config-claims)=
## `[claims]` — Numbers and Statements Checked Against Your Prose

A claim is a statement, with optional values, committed in git as plain text. Links to its values in prose and LaTeX are checked. The guide is {doc}`../guide/numbers-in-a-paper`.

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
| `name`, `description`, `tags`, `depends_on`, `verified_by`, `publish`, `docs`/`docs_path` | As for every asset ({ref}`config-universal`). `depends_on` is what the claim was made from: dataframes, charts, tables, models, notebooks, files, other claims, here or in a dependency. What it shows, and what it cites a number of, need not be repeated there |
| `shown_by` | The charts and tables to show under the statement, each with limits of its own if you like: `[{ asset = "chart/yields", x_range = ["2024-01", "2026-12"] }]` ({ref}`claims-shown-by`) |
| `data_path` | A TOML file of the claim's values, which `claims.write` or `chartbook claims write` writes. Or a `.json` file of the same |
| `data` | A `[claims.<name>.data]` table, for a few fixed values written in place |

A claim has no `path`: `chartbook run --check` fails for one that names a `.toml`, `.md` or `.csv` file. A claim's data files must be tracked by git (`--allow-untracked` lets you draft). Keyed CSVs belong in `[tables.<name>]` ({ref}`config-tables`), not `[claims.*]`. Legacy keys `values` (now `data`) and `provenance_path` (now `depends_on`) are refused.

**Values in TOML** can be plain scalars (`n_obs = 14200`), tables with units/statistics (`{ value = -0.0034, unit = "decimal", se = 0.0014, p_value = 0.016, n = 348 }`), vectors (`{ values = [0.0, -0.12], unit = "pct" }`), or grouped tables (`[ols] beta = ...`). Address entries with `#alpha/se`, `#irf/1`, or `#ols/beta`.

**Splitting across files:** `[project] includes = ["./claims/*.toml"]` reads asset tables from additional TOML files; duplicate names are errors. See {doc}`claims-and-tables` for units, `cb:` links, and LaTeX checking.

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

Data files (`.csv`/`.toml` `path` or `data_path`) must be tracked by git (`--allow-untracked` while drafting). Address cells via `table/table6#S1B1/alpha` (with `key_cols`, join key values with `/`) or `table/returns#ols/beta`. Tables with data are pinned by downstream dependencies and `mode = "results"`, with the hashes of their display file and preview; display-only tables follow `lock = true`.

A column of codes in a `.csv` stays text, all of it: its cells are digits, letters and dashes alone, and one is written as no number is, as the FIPS code `01001` or the CUSIPs `17275R10` and `912828E4` are. A cell with no digit, such as `n/a`, does not count. A column with a `0.42`, a `-3` or a `5%` in it is of numbers. Prose may cite the cell as `01001` or `1001`. If such a column is of numbers, give it a unit or bounds.

```python
from chartbook import tables

tables.load("table/table6")["S1B1/alpha"].value
tables.get("table/table6#S1B1/alpha", as_unit="bps/mo")
tables.path("table/returns")
tables.write("returns", {"n_obs": 240})  # .toml or single-key_col .csv
```

See {doc}`../guide/numbers-in-a-paper` and {doc}`claims-and-tables` for `.tex` rendering limits, `\cbcheck`, and CLI commands.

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

`path` is required: the Markdown file or the notebook (`.ipynb`) the note's page is made from. A note without one does not load, and the error says what to write. `name` is the page's first `# Heading`; set it to override. `keep = true` keeps every version of it in the store, as for a dataframe.

**Several notes as one.** Notes and notebooks with the same `collection` are one collection on the React site, with a table of contents and links to the previous and the next:

```toml
[notes.overview]
path = "./docs_src/overview.md"
collection = "Methods"
lead = true

[notes.sample]
path = "./docs_src/sample.ipynb"
collection = "Methods"
order = 1
```

| Key | Meaning |
|---|---|
| `collection` | Any text: notes with the same one belong together. The site shows the title of the note that opens it |
| `lead` | `true` for the note that opens it. With none, `index.md`, else the first Markdown file |
| `order` | A number: the place among the rest |

A note's page in the site is `cb/<its name>.md`. Two names are taken: `charts` and `tables`, the site's own lists, in any letter case. A note of either name does not load, and the error says so: it would otherwise be left out of the site without a word. A snapshot in a store that was made before this, and holds such a manifest, keeps its site in a catalog: it is built as it was, without that note, and the catalog's build says so in one line.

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
| `keep` | no | `true` keeps every version of the model in the store, for one that cost GPU hours to train: `store gc` keeps the newest snapshot holding each, `chartbook restore` puts one back on disk (the newest version that passes `chartbook.lock`, else the newest), and a build that would train it again stops first ({doc}`../guide/keeping-costly-outputs`). The one value the key takes |
| `name`, `description`, `tags` | no | As for dataframes and charts. You may add fields of your own |

The key (`rate_forecaster`) is the model's address, `model/rate_forecaster`, so it may only contain letters, digits, `.`, `_` and `-`.

**The metrics file** is one flat JSON object. Values are numbers, strings or `true`/`false`. A `NaN` or `Infinity`, which Python's `json` writes, is read, and is shown and written in `index.json` as that word:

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
$ chartbook lock inputs
```

```python
from chartbook import data

rates = data.load("fed_yield_curve:treasury_rates", format="pandas")   # as pinned
```

`format="pandas"` uses your project's own pandas, at the version it chose. ChartBook does not install one: list pandas in your project's requirements.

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
Snapshot made: ftsfr/rate_forecast at 4f2a91c
  1 asset; 4 files, 2.4 MB
  model/rate_forecaster: new version 7f3a9c2e41b0
In a pipeline that depends on it, move to it with:
  chartbook lock inputs --update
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
| `assets.files("model/rate_forecaster@champion")`, `with assets.gathered("model/rate_forecaster@champion") as folder:` | A model that is a folder: its files, where the store keeps them (a store that ChartBook 0.5 laid out keeps each file once, and a snapshot kept as an increment keeps an unchanged file in the complete snapshot it builds on, so a version's may sit in several snapshot folders), or laid out in a temporary folder for a loader that takes a directory. `models.path` of such a model raises `NoSinglePathError` |
| `models.versions("rate_forecaster")` | Every version, oldest first, each with its commit, its scores and what it was trained on |

The same names work on a command line: `chartbook path model/rate_forecaster@champion`.

Each version keeps, from the snapshot that made it: the commit (which code), what the pipeline was pinned to (which data), and the scores as the metrics file had them then. The model's page lists them in a table, newest first, and `index.json` has them under `versions`.

| Rule for `aliases` | Example |
|---|---|
| A label is letters, digits, `.`, `_` and `-` | `champion`, `last-quarter` |
| A label may not look like the start of a hash | `beef = "…"` does not load; `@beef` is read as a hash |
| It points at the start of a content hash, at least 12 digits, or all of it | `champion = "7f3a9c2e41b0"` |

A label that breaks a rule is refused by `chartbook run --check` and `chartbook docs build`; `chartbook snapshot` refuses the pipeline until it is put right, and `chartbook path` and `models.path()` refuse to read it by that name, so that a read and a snapshot agree (a name that reads as the start of a hash, as `beef` does, is read as one). `chartbook run --check` warns about a label whose version is not on this machine. It may still be right: the version may be in the store of the machine that made it.

**Out of date.** A snapshot records what each model was trained on, input by input, as the hash of each at the time. When a model file's bytes are a version and an input has since moved (a local dataframe rebuilt, another pipeline's pinned elsewhere by `chartbook lock inputs --update`), the model's page says so and lists the inputs, `index.json` has them under `stale_inputs`, and `chartbook run --check` warns. `chartbook run` retrains it (one with `keep = true` once its file is deleted, with `--remake`), and the next snapshot makes the new bytes a version that is up to date. In a React catalog, the model is compared with the newest snapshot of each input too, so its page says "Out of date" as soon as another pipeline has new data, though this one has not moved its pin. A model whose training data was never recorded has no badge.

**A version of another pipeline's model.** `forecasting:rate_forecaster@champion` is the version that label named when you pinned `forecasting`: `chartbook lock inputs` reads the labels from the snapshot it pins (a snapshot records the labels its manifest had), and writes each as its own record in `chartbook.lock`, `forecasting:model/rate_forecaster@champion`, with the version's hash. So a build that serves the champion is repeatable until `chartbook lock inputs --update` moves the label with the owner's manifest. `forecasting:rate_forecaster@7f3a9c2e41b0` is that version: the one a label of your lockfile pins, if one does, else found among the pipeline's snapshots in the store. A label the owner gave after you pinned is not in your lockfile, and the error says so: `chartbook lock inputs --update` pins it. Nothing of the other pipeline's folder is read.

Not yet:

- **Versions that travel.** A version is in the store of the machine that made its snapshot, or in a store a team shares (see {doc}`../guide/catalogs-and-data`). A label pinned across pipelines needs the version's bytes in the store; one whose version is not there is pinned without them, and `chartbook lock inputs --check` reports it.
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
| `path` | yes | A file, a folder (every file under it), or a glob (`*`, `?`, `[...]`, `**` for any depth). Where two entries name one `path` and one of them says `publish = false`, neither is published, and `chartbook run --check` says so. A file kept back by an entry of its own is not staged with a folder or a glob that holds it |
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

**What you get.** A page for it with its write-up, how many files it has and how large they are, how many of each type, a list of the first 50 with their sizes, the keys of any `key=value` folders, and a preview: the first lines of a text or JSON-lines file, gzip included (at most 4 KB is decompressed and shown, a line of JSON pretty-printed), or a thumbnail of an image (PNG, JPEG, GIF or WebP, up to 2 MB). A `File` record in `index.json` with its content hash, its file count, its count by type and its first 1000 files. `chartbook snapshot`, `lock inputs`, `lock inputs --update`, `restore`, `lineage` and `store gc` treat it as any other asset. `chartbook run --check` lists a path that matches no file (a folder with nothing in it included) as `not built yet`, which is no problem there and fails a `chartbook run` whose build left it so; it reports a write-up that is not there, and a license that has expired or soon will.

**A document is offered on its page.** Where the asset is one file that a person reads, the paper as a PDF or a Word or PowerPoint file (`.pdf`, `.docx`, `.pptx`, their older forms and the OpenDocument ones; a spreadsheet is data, and is not copied), up to 40 MB, a React site copies it and the page has a button: `Open` for a PDF, in a new tab, and `Download` for the others. In a catalog the copy is the newest snapshot's. A folder of files, a glob and a file of any other type are data: they are listed and never copied into a site.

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
| `first_commit` | With neither `path` nor `git`: the same for a repository with no remote, which only its first commit tells from another: that commit in full (40 hex digits), as `git rev-list --max-parents=0 HEAD` prints it there, and as `chartbook lock inputs` prints it when it asks which is meant. Not with `repository` |
| `store` | The URL of a store to look in besides your own, for a kind of store that a plugin supplies. A folder is refused (add it with `chartbook store add`), and so is an S3 bucket: ChartBook keeps a store in a folder |
| `path` | A directory holding the other pipeline's `chartbook.toml`. Relative to this pipeline's root, or absolute |
| `git` | A git repository holding it. Any host: an `https://` or `ssh://` URL, `git@host:owner/name`, or a path on disk (relative to this pipeline's root) |
| `mode` | `"results"`, with `git` or `path`: pin only the dependency's committed claims and tables with data (a `.csv`, a `.toml` or `data`), read from git at that commit, with no build, no store and no trust asked. A claim or table added there later is taken by `chartbook lock inputs --update`. Any other asset of it is refused, with a message. `"claims"`, its name before 0.7.0, is refused with a message to write `"results"`. See {doc}`../guide/a-whole-paper` |
| `rev` | With `git`: the branch, tag or commit to use. Optional; without it, the repository's default branch. With neither `path` nor `git`: a branch or tag of the pipeline's repository (the one `repository` names, or on `[resolve] default_host`); `chartbook lock inputs` asks the repository what commit it is, and takes the newest snapshot of that repository at or before it, or, with none, the repository at that commit. Not with `commit` |

An entry has `path` or `git`, not both, or neither. Named by its ID alone, "newest" means the snapshot made last, by its owner's clock, on any branch; one dated after now (more than ten minutes ahead of this machine's clock) is never taken.

**Which repository.** Each snapshot records the repository it was made in: the web address of its `origin` remote, and the repository's first commit, which is the same in every full clone and needs no remote. Two snapshots are of one repository when they name one address or one first commit, so a repository that moved, one whose history was rewritten, and a clone whose remote is a path on disk are each still the same repository; two ways of writing one address (`git@github.com:Acme/Rates.git` and `https://github.com/acme/rates`) are one address. A fork has its original's first commit, and counts as the same repository, as another branch does. A dependency named by its ID is pinned from one repository's snapshots: the one it was first pinned from, which `chartbook.lock` records and every later `lock inputs` and `lock inputs --update` keeps to, or the one `repository` names, which is then matched by its address alone, and by clones with no address that share a first commit with it (so a fork's clone with a path remote cannot be told from the original's). `store gc` keeps what says which repository the snapshots it keeps are of: where removing snapshots would leave them looking like two repositories, the newest that names each address and first commit together; for a kept snapshot from a clone with a path remote, those that name its first commit with an address, so that a dependency naming any of those addresses still takes it; and where it keeps a snapshot that names no repository, those that name an address and first commit together (or, failing those, the newest that names the repository). An old address no kept snapshot needs keeps nothing. A newer snapshot of the ID from another repository is not taken, and `lock inputs` and `lock inputs --update` say so when they choose. With nothing pinned yet, an ID that snapshots from two repositories claim (a copied `[project] id`, two folders of one name, or a pipeline with no remote whose first commit was amended) is not pinned until `repository` says which, or `first_commit` does for a repository with no remote, or `commit` names a commit of one of them; `chartbook lock inputs` prints the line for each. Snapshots made by a ChartBook from before snapshots recorded a repository name none: they count as the repository's when only one repository claims the ID, and are not pinned when more than one does, though `store gc` keeps what any of their labels points at in them. This guards against an accident only. A store's records are written by whoever can write to it, and what a record says of its repository is its word, so share a store only with people whose snapshots you would pin.

**The name and the place are separate on purpose.** Your code, your lineage and `index.json` say `ftsfr/fed_yield_curve`. Only this table says where that is. When a repository moves, one line changes.

**The key is your name for it.** It usually matches what the other pipeline calls itself, and it does not have to. Rename the key, or name the same pipeline by its folder in place of its ID, and `chartbook lock inputs` keeps the pins it had, under the new name. Two keys that are swapped keep each its own. In a reference you may leave the scope off when only one dependency has that name: with the table above, `fed_yield_curve:treasury_rates` and `ftsfr/fed_yield_curve:treasury_rates` are the same dataframe.

**What it does today.**

- `chartbook run --check` reports a `path` that is not there, has no `chartbook.toml`, is a catalog, or is the pipeline's own directory. It warns when a `path` is in another git repository than the pipeline's own, since that works on this machine only, and shows the line that names it by its ID instead. Two pipelines in one repository are the place for a `path`. A `path` whose folder is not on this machine (a clone on another machine, say) is only a warning when `chartbook.lock` pins it from there and the store has every pin whole: the pipeline builds there with `chartbook run --frozen`, and the warning shows the line that names it by its ID, which `chartbook lock inputs --update` needs on a machine without the folder. Otherwise it is a problem, with the same line.
- `chartbook run --check` reports a `depends_on` that names an asset a dependency does not declare (`depends_on = ["fed_yield_curve:dataframe/no_such_table"]`).
- `index.json` lists them, under `dependencies` in the pipeline's record.
- A model's training data in another pipeline is written by the dependency's name, so `fed_yield_curve:treasury_rates` becomes `ftsfr/fed_yield_curve:treasury_rates`.

- `data.load` of a dependency that is declared and not pinned pins it, from its newest snapshot, on the first read, and says so; of a pipeline not declared, it reads its newest snapshot with a warning; of one with no snapshot, it requires a snapshot or an explicit `chartbook link`. In a build under `chartbook run` (`CHARTBOOK_BATCH=1`) only pins are read. See {doc}`../guide/depending-on-pipelines`.
- `chartbook lock inputs` freezes what each dependency was declared ready with. A pipeline named by its ID alone is pinned from its newest **snapshot** in the store, found by that ID. A folder (`path`) is pinned from its newest snapshot at or before the commit the folder is on, which its owner makes there with `chartbook snapshot`; the folder itself is never read, so it can be half-way through a change. A repository (`git`) is pinned from a clean copy of a commit. The content hash of every asset, and the commit, are written to `chartbook.lock`, which you commit. An asset of many files, a folder or a glob, has one hash there; the snapshot in the store lists each file. `chartbook lock inputs --update` moves the pins forward. See {doc}`cli`.
- **Your code reads the pinned copy.** `data.path("fed_yield_curve:treasury_rates")`, `data.load(…)`, `assets.path(…)`, `models.path(…)` and `chartbook path …` all resolve a reference to another pipeline's asset through `chartbook.lock` into the store, not to that pipeline's working directory. No catalog is needed. An asset of several files (a Hive folder, a glob, a model that is a folder) has no one path there, since a store may keep a file once (for a snapshot kept as an increment, or in a store that ChartBook 0.5 laid out), a snapshot's files then sitting in other snapshots' folders: `data.load(…)` and `data.sql(…)` read a dataframe's files where they are, `data.files(…)`, `assets.files(…)` and `chartbook path … --files` list them, and `assets.gathered(…)` lays a model's out in a temporary folder for a loader that needs one. Before it is pinned, a read in a notebook pins it, or reads a pipeline not declared here with a warning, or follows an explicit `chartbook.links.toml` link; a build under `chartbook run` refuses all but the pin (see {doc}`../guide/depending-on-pipelines`).
- A reference to a pipeline that is not in this table is read from its newest snapshot with a warning that names the `chartbook add` command that declares it; in a build under `chartbook run` it fails.

**What it does not do yet.**

- **A `git` dependency has only what its repository commits, until it is built.** `chartbook lock inputs` clones it and pins the declared files that are in git, and only files inside the repository: a path in its manifest that reaches outside is not pinned, nor is a file kept in Git LFS, which ChartBook does not fetch. `chartbook run` builds it, which runs that repository's code with your environment, so depend on repositories you would run code from. Data the other pipeline builds and git-ignores is not in a clone, and `lock inputs` does not run another pipeline's build, so those assets are listed as not built. `chartbook run` does build it, in a copy of its checkout, and then they can be pinned. On another computer, with your lockfile and an empty store, `chartbook run` builds it there too, before `chartbook run --frozen` has anything to read. A table or a query in a source is not pinned from a repository, built or not: to read one, name the pipeline by its ID, and it is read from its snapshots. An entry with neither is read from the store, and, when the store has no snapshot of it and a default host is set, from its repository on that host. A `rev` with no `git` asks the repository what it means, so it needs `repository` or a default host; a read never asks.
- `data.load(pipeline=…, dataframe=…)`, with two arguments, finds the pipeline in a catalog and reads it by the same rules: its pin, if this table declares it; otherwise its newest snapshot; with no snapshot, an error, since a catalog reads no working folder. In Python, which pipeline the call is in is found from the calling file, then the working directory, as for a reference; `chartbook data get-path` is in the working directory's pipeline.

- `chartbook run` pins what has no pin yet, and then builds this pipeline. It never builds in a `path` dependency's folder, and never reads one: that folder is its owner's to build and to declare ready; with `--upstream`, one with no snapshot to pin is built and snapshotted first. It builds a `git` dependency once, in a clean copy. See {doc}`cli`.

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

`chartbook run` runs the first, `chartbook run test` the second. See {doc}`cli`.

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

To show a Jupyter notebook that is in this folder, declare it under {ref}`[notebooks] <config-notebooks>`, with its path. `index_toc.md` can then list it as it does a page.

## Migrating from v1

The old `[config]`/`[site]`/`[pipeline]` format is not supported; loading a v1 file fails and names `chartbook upgrade`, which shows the changes that take it to the current v2 format, comments kept, and makes them with `--write`. A `[pipeline]` with none of v1's keys is a `[project]` under another name, and is renamed:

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

A relative `path` is relative to the settings file's own folder, as `[store] url`, `[git] path` and `[cache] path` are, never to the folder a command is run from; `~` is your home. The organization's settings file (below) may name a catalog the same way, read where the user's file names none. A catalog the settings name that is not there (on a synced or network folder not mounted) stops every command that needs the stores it lists, naming it: what writes to a store, what lists them or their snapshots (`chartbook ls` and its lists, `chartbook store info`, `chartbook search`), and what takes the newest snapshot (a first read of a dependency, `chartbook lock inputs --update`, a read outside a project). No answer comes from another store meanwhile. What a lockfile pins is read by its hash, from the settings' store where that has it, and a project's own build, checks and site go on. Something else in a catalog's place, a folder or a link that leads to no file, where the settings name it or at `~/.chartbook/catalog.toml`, is never read as no catalog: every command that needs the catalog stops and names it. The same holds for `~/.chartbook/settings.toml`, `~/.chartbook/trust.toml` and a store's `store.json`; only a file that is not there is the ordinary state of a new computer. A catalog made over a relative `CHARTBOOK_STORE` records the folder it names from where the command ran.

`data.load()` and `data.get_data_path()` work without an explicit `catalog_path` argument: they read the catalog the settings name, or `~/.chartbook/catalog.toml`, which the first command or read that needs it makes over the machine's store (`chartbook catalog`, {doc}`cli`):

```python
from chartbook import data
df = data.load(pipeline="us_treasury_curve", dataframe="repo_public")
```

An explicit `catalog_path` argument always takes priority over the global setting. See the {doc}`cli` reference for details.

### Auditors: `[auditors]`

An auditor is a package's addition to `chartbook audit` (and `chartbook claims audit`), under the `chartbook.auditors` entry point. The ones named here run on every audit of a trusted folder; `--auditor NAME` runs one once. `[auditors]` is refused in a `chartbook.toml`, so a repository cannot turn one on.

```toml
[auditors]
enabled = ["my_auditor"]

[auditors.options.my_auditor]
threshold = "0.9"
```

(config-site)=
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
chart_style = "bright"    # the colours of the charts: a name, colours or a .toml file
```

| Key | What it says | Default |
|-----|--------------|---------|
| `writer` | `"react"` (default, bundled React shell), `"sphinx"` (`uv tool install "chartbook-cli[sphinx]"`), or `"mkdocs"` (`uv tool install "chartbook-cli[mkdocs]"`) | `"react"` |
| `theme` | React: `"mono"`, `"navy"`, `"slate"`, `"warm"`. Sphinx: `"classic"`, `"report"`. MkDocs: `"material"` | `"mono"` / `"classic"` / `"material"` |
| `accent_color` | CSS hex colour (`#rgb` or `#rrggbb`) for React links, tags, and highlights | `""` |
| `catalog_url` | The address of a catalog's site on the web ({ref}`how to put it there <catalog-on-the-web>`). A pipeline's React site links to it, and opens a dependency's assets there | `""` |
| `chart_style` | The colours of the charts on every React site you build, where the project or the catalog names none itself ({ref}`config-chart-style`). The path of a file is read from the folder of these settings | `"outlook"` |
| `show_reviews` | `true` or `false`: whether the sites you build show the reviews recorded with `chartbook review add` | `true` |

Keys are resolved in order: `CHARTBOOK_SITE_WRITER` / `CHARTBOOK_SITE_THEME` / `CHARTBOOK_SITE_ACCENT_COLOR` / `CHARTBOOK_SITE_CATALOG_URL` / `CHARTBOOK_SITE_SHOW_REVIEWS` / `CHARTBOOK_SITE_CHART_STYLE` env vars → `~/.chartbook/settings.toml` → system settings (`/etc/chartbook/settings.toml` or `%ProgramData%\chartbook\settings.toml` or `CHARTBOOK_SYSTEM_SETTINGS`) → defaults. Putting `[site]` or `writer`/`theme`/`accent_color` inside `chartbook.toml` or `catalog.toml` is refused; `logo` and `favicon` stay in `[project]`.

**Showing reviews.** A pipeline's site and a catalog show the reviews of each asset, with the reviewer's name, verdict and notes. To leave them out, say so in one of three places:

| Where | What it covers |
|---|---|
| `show_reviews = false` under `[project]` in a `chartbook.toml` | That pipeline, on its own site and in every catalog. A catalog reads it from the pipeline's newest snapshot, and leaves the reviews out of its older ones too. A review that another pipeline recorded of it stays on that pipeline's own site |
| `show_reviews = false` under `[project]` in a `catalog.toml` | Everything in that catalog |
| `show_reviews = false` under `[site]` in your settings, or `CHARTBOOK_SITE_SHOW_REVIEWS=false` | Every site you build |

Any one of them is enough. `chartbook publish` then stages no review files either. The files in `reviews/` stay as they are, and `chartbook audit` reads them. Snapshots still hold them: anyone who can read the store can read the reviews.

**Recently worked on.** A React catalog lists pipelines with recent commits (7/30/90 days) from trusted local folders, `remote` (when `recent = "remote"`), or store snapshots, controlled per machine under `[catalog]`:

```toml
[catalog]
recent = "local"      # "local" (default), "remote", or "snapshots"
recent_days = 7       # 1 to 90
recent_count = 10     # 1 to 100
```

### Stores: `[store]`

```toml
[store]
url = "/a/bigger/disk/chartbook-store"
```

Resolved in layers: `CHARTBOOK_STORE` → `~/.chartbook/settings.toml` → system settings → `~/.chartbook/store/`. Values can be a local path, `file://`, or a plugin scheme. `chartbook store verify` checks integrity, and `chartbook store gc` moves the snapshots nothing needs out of the stores you own ({ref}`store-owners`).

A store's owner and its notes name people by their git email (`git config --global user.email`), in plain text that everyone who can open the store can read ({ref}`store-owners`).

**Synced folders (Google Drive, Dropbox, OneDrive):**
- Keep files mirrored locally (not online-only / streamed) and point each machine's `[store] url` at the synced folder.
- ChartBook checks file names and byte sizes before reading or pinning, and skips OS/sync metadata (`.DS_Store`, `Thumbs.db`, `desktop.ini`, dotfiles, conflict copies).
- While a sync has brought the newest snapshot of a pipeline only in part, so that its record is not there or cannot be read, whatever would choose the newest (`chartbook lock inputs`, a first read, `chartbook store export --latest`, `chartbook restore`, and `chartbook run` where a `keep = true` output is missing) stops and says so, and takes no older one. Where the record is not there, they stop for a day at most: once nothing in the folder has changed for that long, they take the older snapshot, and a warning names the folder. A `chartbook snapshot` that was killed on this computer (a kill, the power) is told at once and stops nothing: a warning names what it left, which `chartbook store gc` clears a day later. Make the snapshot again. One case does not end with the day, nor at once on the computer of a killed snapshot: a `keep = true` output that is missing, where no older snapshot holds it. Then `chartbook run` stops and `chartbook restore` exits 1 for as long as the folder is there, and the message ends with `chartbook run --remake`, which makes the output again. `chartbook restore` and `chartbook run` ask only about snapshots of your own branch, where it has one that holds the output. A plain `chartbook store export` leaves such a snapshot out, with a warning. `chartbook store move` stops too. `chartbook store gc` moves nothing of that pipeline where the record is not there, and nothing of any pipeline where a record is there and cannot be read. Wait for the sync to finish, and try again.
- A folder with files and no record is not always on its way: it is also what is left where making a snapshot was stopped. `chartbook store ls` and `chartbook store verify` name it, and `verify` says what to do. Do not remove it by hand, as other snapshots may keep files in it: `chartbook store gc` clears it, if you own the store, a day after its last change. Where a sync gave a folder a second name (`acme+rates (1)`), nothing under that name is read, and `gc` leaves it. With a record in it, a second folder of a snapshot also keeps what it needs, and a second folder of a pipeline stops `gc` for every pipeline, with the line to type next, `chartbook store verify`. A kept output whose only snapshot is in one is never made again without your word, however old the folder is. `chartbook store verify` says where its contents belong. The names known are ` (1)`, ` 2`, `(Case Conflict)` and `(… conflicted copy …)`. A folder that you rename in another way, to withdraw a snapshot (`… BAD`), is passed over without a word.
- An empty folder where a store was counts as a drive that is not mounted: nothing is written there ({ref}`store-away`).
- A store's folder that you named, in `CHARTBOOK_STORE`, in the settings, or in the catalog as the first store or the first that is not read-only, and that is not there, stops `chartbook restore` where a kept output is missing, and a run whose `keep = true` output is missing. `chartbook snapshot` makes a new store there, unless a read-only store is listed before it: then the folder may be on a drive that is away, and the snapshot stops. For a new store, make the folder first: the message has the line that makes it, and `chartbook run --remake`. A folder that `CHARTBOOK_STORE` names and that is there and empty stops them too in a project whose snapshots went there, since a drive that is not mounted leaves such a folder; it stops no project that made no snapshot there.
- The notes of who uses a snapshot are in the store, under `_chartbook/roots/`, one for each clone on each computer. `~/.chartbook/machine-id` (or `CHARTBOOK_MACHINE_ID` in CI) tells computers apart: never copy it, and never sync `~/.chartbook` itself.
- If the store's folder has snapshots in it but no `store.json`, or a drive is not connected, `chartbook store gc` and `chartbook store own` stop and change nothing. Wait for the sync to finish, and try again.

A store that ChartBook 0.5 made is read, and not written. `chartbook store migrate --dry-run` says what moving it to today's layout takes, and `chartbook store migrate` moves it. Do it once, on one computer, after everyone who uses the store has upgraded.

If `chartbook store gc --undo` says that a pipeline lacks files, they were moved to another store since; it names the `chartbook store move` that brings them back.

**A store in S3 is not available.** Use a folder, shared or synced. A command that meets an `s3://` address stops and says so, and `chartbook store remove NAME` takes such a store out of your catalog. A bucket is on the {doc}`roadmap <../roadmap>`.

(store-owners)=
#### Whose store it is, and what a clean-up keeps

`chartbook store gc` ({ref}`how to clean up <clean-up-stores>`) looks at every store in your catalog, and changes only the ones you own. It keeps:

- every snapshot that a project uses, and the newest of each pipeline;
- every snapshot made in the last 7 days;
- those that a git branch, a git tag or a model label names;
- every version of a `keep = true` output ({doc}`../guide/keeping-costly-outputs`).

What your own project uses is counted on each branch and tag of your clone; a branch that is only on GitHub is not. `--dry-run` only shows the screen, and `--verbose` lists each snapshot and who uses it.

- **How it knows what is in use.** When you run a project that reads a snapshot, the store keeps a note: your git email, the project, and the day. A project that was last run with a ChartBook older than 0.8.0 has no such note, so run it once before the first gc.
- **Whose store it is.** A store belongs to whoever made it, which for a shared folder is whoever first runs `chartbook snapshot` into it. A store made before 0.8.0 has no owner: `chartbook store own NAME` makes it yours (`chartbook store info` lists the names). That is a label, not a lock, and it does not change who can open the store.
- **Moving snapshots.** `chartbook store move PIPELINE --to NAME` takes snapshots only out of a store that is yours or has no owner. A store that is somebody else's, or that you only read, stays as it is, and the move says so: `Left in lab, which you only read: 2 snapshots of acme/rates.` Your projects go on reading them there. With `--keep` nothing is taken out: your snapshots are copied, or somebody else's where no other store of yours has the pipeline. When it takes snapshots out, it names the other people's projects that read them, with `--dry-run` too: they need the new store in their catalog.
- **Someone has moved on.** `chartbook store forget sam@example.edu` takes their notes out of your stores. The next gc can then move what only they used.
- **A store you may only read.** ChartBook cannot leave a note there, so its owner cannot see what you use, and `chartbook store gc` there could clear a snapshot you are pinned to. `chartbook run` says so once for each snapshot, with its name and commit. Send the owner the `git tag` line it prints: a clean-up keeps what a tag names, in the owner's clone.

(config-keep)=
#### `keep = true` and `chartbook restore`, case by case

The workflow is in {doc}`../guide/keeping-costly-outputs`.

- **Which versions are held.** All of them, also of an asset that was renamed or taken out of `chartbook.toml`. Taking out `keep = true` and making a snapshot lets them go at the next `chartbook store gc`. A branch whose `chartbook.toml` still has the mark holds the versions its own snapshots made, as long as it is there, in your clone or on a remote, also after a rebase or a merge. So merge the mark before you delete the one branch that has it. `chartbook store gc --verbose` names the branch that holds a version. Branches are read in your clone: someone who clears a shared store with no clone of your repository goes by the newest snapshot alone.
- **What stops a run.** A kept output that is not on disk while a snapshot has it. A folder or a glob that has fewer files than the last build here left, or than the version in the store, and none of another name: a folder that was written again under other names is a new version. After you rename the output, the store has it under its old name until your next snapshot, and both commands find it, by its path or by the bytes that `chartbook.lock` has for it.
- **Which version comes back.** The newest that passes `chartbook.lock`: the locked rows, or those with newer dates after them, in the format the manifest gives now, put at the `path` it gives now. Where that file is missing or damaged in the store, an older one that passes, and the command says so. Where none passes, the newest, and it says so.
- **An output that is not locked,** such as a model, comes back in the version made on your branch, with its scores file. After a rebase that holds in a clone that has the commit the snapshot was made at. A clone made after the rebase has not, so make a snapshot again after a rebase that others will clone.
- **With several stores,** an output that is not locked stays out while the store your catalog sends the pipeline to is away, since it may have a newer version. Where the catalog sends it to none, the newest at hand comes back, and the command says that a store that is away may have a newer one.
- **What is there is not written over.** A scores file of another version is left, and named. A folder gets its lost files back only beside files of the same version: move it away first, or build. A table's picture comes back only from a snapshot of the data that is on disk.
- **A snapshot that was killed** before it ended: type it again. On the same computer `restore` and `run` pass over what it left. On another computer they wait for it, a day at most. Where it is the only one that may hold the output, both stop until its record comes, its store's owner clears it with `chartbook store gc`, or you type `chartbook run --remake`.
- **A shallow clone** lacks the older commits, so their snapshots are not found by them. The run stops, and `git fetch --unshallow` gets the history.
- **After a change of branch** the kept file on disk may be another branch's. `chartbook run` warns, and `chartbook snapshot` stops, where both branches have a snapshot of theirs. The model and its scores file are each named where they are the other's. Where only the scores are, nothing is refused, and the snapshot has the scores of this branch's version.

(store-away)=
#### When a store is away

A drive that is not mounted, a shared folder that has not synced, or a store's folder that you may not open does not stop your work. Reads, `chartbook ls` and `chartbook catalog build` use the stores that are there, and warn which one is not. What could go wrong without it does stop, and names the store: a snapshot into it, `chartbook restore`, `chartbook store gc`, and a run whose `keep = true` output is missing. Connect it and try again.

An empty folder where a store was counts as a drive that is not mounted. So does a folder that `CHARTBOOK_STORE`, your settings or the first store of your catalog names and that is not there, for `chartbook restore` and for a run whose `keep = true` output is missing: if you mean a new store, make its folder first, with the line the message prints. With `CHARTBOOK_STORE`, a folder that is there and empty counts as a drive that is not mounted for a project whose snapshots went there, and as a new store for any other. Where the first store is read-only, the same goes for the first that is not.

To start a store again from nothing at the same place, or to stop using one that is gone (then type only the first line):

```bash
chartbook store remove lab
chartbook store add lab "~/Dropbox/lab-store"
```

`store remove` takes the store off your list and deletes nothing in it.

### Git cache: `[git]`

`git` dependencies are cloned into `~/.chartbook/git/` (override with `CHARTBOOK_GIT_CACHE` or `[git] path = "..."`). You can delete the cache safely; the next `chartbook lock inputs` or `lock inputs --update` re-fetches as needed. What ChartBook works out about files and records is in `~/.chartbook/cache/`, moved by `CHARTBOOK_CACHE` or `[cache] path`, and can be deleted too.

(trust)=
### Trust: `~/.chartbook/trust.toml`

A pipeline's build script runs only after you trust its folder (`chartbook trust` or confirming the first-run prompt; see {design}`trust`). Under `CI`, the working repository is trusted (`CI` set to `0`, `false`, `no`, `off` or nothing is not CI); `CHARTBOOK_TRUST=all` trusts every folder (for isolated containers). Stored-snapshot builds always run untrusted (`CHARTBOOK_UNTRUSTED_SOURCE=1`).

Trust of a folder covers the folders inside it, and the same folders in each git worktree of its repository, at the same level. So an agent that works in a worktree of a project you trust builds there without asking. The repository in the folder you trusted has to list the worktree as its own (`git worktree list` shows them); a clone, a submodule and a copy of a worktree's folder are not covered. Trust of a worktree is of that worktree alone. `chartbook trust --list` names the worktrees that are trusted with a folder, and `chartbook trust --forget` in the folder takes it from them too.

Until you trust it, a folder is shown and not run: `chartbook docs build` makes its site with no query of a database, and reads and writes nothing through a link that leads out of the folder. If a declared file is such a link, the build stops and names it. In a folder you trust, a link to a larger disk is followed.

### Child process environment variables

ChartBook sets `CHARTBOOK_RUN_DIR`, `CHARTBOOK_RUN_SCRIPT`, `CHARTBOOK_RUN_STACK`, `CHARTBOOK_BATCH=1`, `CHARTBOOK_RUN_UNDECLARED`, `CHARTBOOK_WARNED` (what it has warned of, so that a `chartbook` in the build does not say it again), `CHARTBOOK_FROZEN=1` (under `--frozen`, where links are not followed), and (for store/untrusted builds) `CHARTBOOK_UNTRUSTED_SOURCE=1`.

ChartBook also sets `CHARTBOOK_TOOL` for each script, to the `chartbook` command of the environment it runs in, so that a `chartbook` in the script is the same one. Where that environment was made for ChartBook alone (`uv tool install`, `pipx` or `uvx`), its commands come last on the script's `PATH`.

Where ChartBook was installed for itself, a script runs in the project's own `.venv` (in its folder, or at the root of its repository), whether or not that is active: `chartbook run` then says `with the project's .venv`. An environment that you activated yourself is used in its place, with a note, where its Python is the `python` your shell finds, unless it is conda's `base` or another project's `.venv`. A `.venv` with no working Python stops the run. A project with a conda environment has to have it active. Where `chartbook-cli` is installed in an environment beside your own packages, a script runs in that one, and `chartbook run` says so where the project has a `.venv` that is not used.

**Which ChartBook runs a command.** `chartbook-cli` has the `chartbook` command and all that it needs. The small `chartbook` package, in a project's own environment, has a `chartbook` command too, which hands over to the first of these that it finds:

1. The `chartbook` command that `CHARTBOOK_TOOL` names. If that file is not there, it stops and says so.
2. A `chartbook-cli` installed by `uv tool` or `pipx`, in the folder where they keep their tools (`UV_TOOL_DIR` and `PIPX_HOME` move it).
3. The first `chartbook` on your `PATH` whose environment has `chartbook-cli`, as after `pip install chartbook-cli` in conda's base.
4. The one in conda's base, also where another conda environment is active.

Where there is none, it says what to install and exits 1. An environment that has `chartbook-cli` itself always runs its own. In a project, `uv run chartbook --version` shows both versions.

(update-notice)=
**Upgrading ChartBook.** You upgrade the command once for all your projects, with what installed it: `uv tool upgrade chartbook-cli`, `pipx upgrade chartbook-cli`, or `pip install -U chartbook-cli` in its environment. When there is a later one, a command that you type says so when it ends, at most once a day:

```text
ChartBook 0.9.2 is available (you have 0.9.0)
Upgrade: uv tool upgrade chartbook-cli
```

The second line is the one for how yours was installed. ChartBook never upgrades itself. `chartbook --version` says it too.

To know, `chartbook-cli` asks PyPI for its list of releases, at most once a day and in the background, so no command waits for it. It sends what any download sends, and the version you have (`User-Agent: chartbook/0.9.0`): nothing of you, your projects or your computer. The answer is kept in `~/.chartbook/cache/tool-updates/`.

Nothing is asked or said in CI, in a build or a notebook, with `--json`, where the output goes to a file or another program, or for a ChartBook installed from a folder or a file. To turn it off, set `CHARTBOOK_NO_UPDATE_CHECK=1` (`NO_UPDATE_NOTIFIER=1` works too).

The small `chartbook` package in a project stays at the version the project has, and never asks or says that there is a later one. To move a project, type `uv add "chartbook>=0.10"` there, or change its `requirements.txt`. If the project asks for a later ChartBook than you have (`requires_chartbook`), or a file in it was written by a later one, the command stops and its last line is the one to type:

```text
Error: this project needs ChartBook 0.10 or later, and this is 0.9.0.
Upgrade: uv tool upgrade chartbook-cli
```

Name every extra of the command in one line, as in `uv tool install "chartbook-cli[sphinx,databricks]"`: each `uv tool install` replaces what was asked for before.

### Default git host: `[resolve]`

```toml
[resolve]
default_host = "github.com"          # acme/rates resolves to https://github.com/acme/rates
```

When a store has no snapshot for an ID-only dependency (`"acme/rates" = {}`), `chartbook lock inputs` and `chartbook run` clone from `default_host` (or `repository` if set) and verify the repo's first commit and `[project] id`. Set `default_host = ""` to disable.

(the-env-file)=
## The `.env` File: Keys and User Names

A key or a user name that a script needs goes in a file named `.env`, which git leaves out:

```
FRED_API_KEY=...
```

The script asks for it by name:

```python
import chartbook

key = chartbook.env.get("FRED_API_KEY")
```

A variable of the same name in the environment, or `--FRED_API_KEY=...` after the script's name, goes before the file. Otherwise a `.env` is looked for in these folders, and the first that has the name gives it:

1. The folder you are in, and those above it up to the top of the project. The top is that of the git repository. Without git, it is the folder of the `chartbook.toml`, or the one above it where several pipelines stand side by side and share a `.env`.
2. In a git worktree, the same folders in the repository's main checkout. Git leaves the `.env` out of a worktree too, so you need no copy there. From the main checkout no `BASE_DIR` is taken, and no path in that checkout (`DATA_DIR=/home/me/rates/_data`), so a build in the worktree writes in the worktree.
3. The same two for the project of the script that runs, where that is another: `python ../rates/src/pull.py`.

When `chartbook run` builds a git dependency, in ChartBook's own copy, that build gets the keys in your project's `.env` (after its own, if it has one), and none of your project's folders. So keep no key there that the code of a dependency should not have.

With `BASE_DIR` set in the environment, that folder is the project's top, and the third is not looked at. No `.env` is read above a project's top or above ChartBook's installation. Your home folder's is read only if you are in that folder, or the project is (its `chartbook.toml` or `pyproject.toml` is there).

A name that is nowhere stops the script. The message says which files were read, and never what is in them:

```
FRED_API_KEY not found. It is not in the environment, nor in /home/me/rates/.env. Add a line to that file:
  FRED_API_KEY=...
```

## Best Practices

1. **Let defaults work**: omit fields whose defaults are right; the file stays small
2. **File paths**: use relative paths from the project root, with forward slashes; a path with backslashes is refused. One that climbs and stays inside the project, `paper/../a/report.pdf`, is read as `a/report.pdf`
3. **Scoped IDs**: keep pipelines in git repos with remotes so IDs derive automatically
4. **Tags**: use consistent tags across charts and dataframes
5. **Policy over convention**: encode required metadata in your catalog's `[policy]` rather than in personal habit
6. **Data governance**: fill in licensing and access fields for anything shared

## Validation

chartbook validates the manifest when running commands. Common errors:

- Both `docs_path` and `docs` provided
- A field of another type than its own: a `path`, `docs_path` or `docs` that is not a string; `tags`, `contributors`, `sources`, `providers`, `provider_links` or `os_compatibility` written as a bare string rather than a list; a `[policy.required]` list that is not a list of names; a `[notes.<id>]` with no `path`. The error names the file, the table and the key, and shows what to write
- A file that is not valid TOML. The error names it
- A `depends_on` that names an asset not declared, names no kind (`"yields"` for `"dataframe/yields"`), or makes a cycle
- A key from before 0.7.0: `dataframe`, `trained_on`, `inputs`, `derived_from`, `publishable`, `provenance_path`, a claim's `values`, `table_path` or `key_col`, `[project] claims`, or `mode = "claims"`. Each message says what to write instead
- Two names of one kind that differ only in the case of their letters, `[dataframes.Rates]` beside `[dataframes.rates]` (charts, notebooks, notes, models and files assets alike): a name is a file's in a snapshot and a page's in a site, and macOS and Windows tell no letter case apart. `chartbook snapshot` and `chartbook run --snapshot` refuse the pair too, on every system. Rename one
- Two keys of `[dependencies]` that name one pipeline
- Explicit `type` contradicting the file's structure
- Referenced files that don't exist (run `chartbook run --check`, or `chartbook docs build`)

Warnings (unknown `[project]` keys, missing policy-required fields) appear during `chartbook docs build` and on the catalog's diagnostics page. `chartbook run --check` turns missing required fields, a `[project]` name, maintainer or copyright that the site's configuration does not take, missing files that are kept in the repository (a write-up, a note, the README) and expiring licenses into a nonzero exit code for CI.
