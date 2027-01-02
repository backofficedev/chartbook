---
name: chartbook
description: Help users work with ChartBook - package management for data science projects, with pipelines that declare their dataframes, charts and models, a lockfile, lineage and a catalog
metadata:
  chartbook-version: "0.9.3.dev0"
---

# ChartBook Assistant

Use this skill when helping users with ChartBook projects: pipelines and their manifests, snapshots, pins, lineage and catalogs.

## What is ChartBook?

ChartBook is package management for data science projects. A pipeline declares what it makes (dataframes, charts, models) and what it depends on. It provides:
- Snapshots and a lockfile (`chartbook.lock`), so one pipeline reads another's data pinned to an exact version
- Lineage: every snapshot records its commit and the pins it was built with, and `chartbook lineage` follows them upstream
- One catalog of every pipeline, asset and version, for people (a website) and for agents (`chartbook ls --json`, `llms.txt`)
- Data governance and licensing tracking
- Programmatic data loading via Python API

## Project Types

1. **Pipeline**: Single analytics project with charts and dataframes
2. **Catalog**: Collection of multiple pipelines in unified documentation

## Start with these

Seven commands cover most of what people do. The middle five are typed in a pipeline's folder, and `chartbook run` runs the script that `chartbook.toml` names as `build` under `[scripts]`. Reach for these first. Two of them are a person's: `chartbook init` asks its questions at a terminal, and `chartbook catalog open` opens a browser. As an agent, read the catalog with `chartbook ls --json` and `chartbook get-docs ID`, and build its site with `chartbook catalog build`:

| You type | It does |
|---|---|
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook run` | Builds this pipeline: locks inputs and outputs, runs its build script, and checks declared assets |
| `chartbook lock inputs` | Locks unlocked upstream dependencies in `chartbook.lock` (`--update` moves existing locks forward) |
| `chartbook lock outputs` | Updates or clears this pipeline's own output data hashes in `chartbook.lock` |
| `chartbook snapshot` | Puts that build in your store, labelled with its commit, where other pipelines read it and the catalog shows it. Commit first |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |

## Daily work

Type a project's commands in its folder, or in any folder inside it. `--project-dir FOLDER` names another.

Every command takes `--json`, after the command: standard output is then one JSON document, `{ok, result, warnings}`, or `{ok, error: {code, message, hint}, warnings}`. `ok` is true exactly where the exit code is 0, and nothing is asked. `chartbook COMMAND --help` has every option.

### Ask the person first

Each of these puts something where others read it, accepts changed data, runs code nobody looked at, or changes their computer:

- `chartbook snapshot`, and `--as-is` on any command;
- `chartbook lock outputs --update`, which accepts data that changed;
- `chartbook trust`, `chartbook run --remake`, `chartbook store gc`, and `-f` or `--force` on any command;
- the line after `Upgrade: `, or an install of `chartbook-cli`;
- a review (below), a `git push`, a login that failed once.

When a command stops, its message says what is wrong and what to type next. Show it to the person, and do not answer for them.

### Build, and add an output

1. Declare the output in `chartbook.toml` first: `[dataframes.NAME]` with `path` and `docs`, or `[charts.NAME]`, `[tables.NAME]`, `[claims.NAME]`, `[notes.NAME]`, `[notebooks.NAME]`, `[models.NAME]`, `[files.NAME]`. Name what it is made from: `depends_on = ["dataframe/yields"]`. For a chart of lines or bars from one dataframe, write `data` and `y` and no script: ChartBook draws it (below). Any other chart is an `.html`, `.png`, `.jpg`, `.svg` or `.pdf` at a `path`. `_data/` and `_output/` stay out of git.
2. Have the build write that path. In Python: `data.path("NAME")` for a dataframe, `assets.path("chart/NAME")` for any other.
3. `chartbook run`, not the script by itself. It pins what has no pin, runs `[scripts] build`, and fails where a declared output was not written, a dataframe cannot be read, or a linked number in the text is not the stored one.
4. `chartbook run --check`. It builds nothing, and lists every problem: missing metadata, broken paths and links, wrong numbers, licenses about to end.
5. Commit, `chartbook.lock` too. Then tell the person that `chartbook snapshot` puts the build where other projects and the catalog find it. A run does not.

- **`chart/x is older than its data`**: the data changed and the chart was not drawn again. Delete the chart's file and `chartbook run`, or add its script to the build. Is it right as it is? Take data that it does not use out of its `depends_on`. `--as-is` is no fix.
- **`these differ from what it was built from`**, from `chartbook snapshot`: build again with `chartbook run`, commit what changed, then `chartbook snapshot`.
- **A `keep = true` output is missing**: `chartbook restore` puts it back. Do not make it again: it cost money or days.

### When a number in the text is wrong

ChartBook finds wrong numbers and rewrites none, since the sentence around a number may be wrong too.

1. `chartbook run`, if the data, the script or the pins moved. It stores the new values, and then stops with exit 1 at each number in the text that is not the stored one. That is expected.
2. `chartbook run --check --json`. Each of `result.problems` with a `fault` has `file`, `line`, `position`, `cited` (the text as it is) and `expected` (the stored value, written the same way: `61 bps`, `4.37\%`, `March 31, 2026`).
3. `chartbook claims unlinked`, **before you correct anything**. It lists the numbers typed with no link beside a cited value: a title or a caption that no check reads. Keep the ones that `differ`, which are old. It knows an old number by the linked ones, so once those are corrected it says nothing. It does not read code: look yourself for a number in the title that a script gives a chart.
4. Put `expected` in place of `cited`, from the right on a line. Where `expected` is null, no number would be right: `message` says why. With `missing_unit`, read in the script whether the value is a share or a percent, and store the unit with it. Then correct the numbers from step 3 by hand.
5. **Read every sentence you changed.** "A strong month" may no longer be one, and a slope that changed sign needs other words. Change the words, and tell the person which.
6. `chartbook run`, then `chartbook run --check`. No number is left. What may be left is the person's: a review that a rule asks for, and `chartbook.lock`, which still has the data of before.
7. Commit the text and the data, and tell the person what is theirs, in this order: read what `chartbook review ls` lists (`chartbook review add`, at a terminal), accept the changed data (`chartbook lock outputs --update`), commit `reviews/` and `chartbook.lock`, and then `chartbook snapshot`.

Typing a number again is not a review. Record none for it.

Never change the stored value, a bound or a test to make the text pass.

How a number is linked, so that it is checked:

- `[4.26%](#key)` in a claim's own `body`; `[4.26%](cb:claim/NAME#KEY)` in a note, a notebook or a write-up; `[4.26%](cb:PIPELINE:claim/NAME#KEY)` for a dependency's. `<a href="cb:claim/NAME#KEY">4.26%</a>` is the same.
- `\cbcheck{4.26\%}{claim/NAME\#KEY}` in LaTeX. Every `.tex` file that uses it is in `tex_files` under `[project]`, or is read in by one that is.
- A table's cell is `table/NAME#ROW/COLUMN`.
- A link with no `cb:`, no `#`, or no key after the claim's name fails, with the form to write.
- A unit typed after the number is held to the stored one: `[341.2](#hy) percent` fails for a stored 341.2 bps. Ask for the unit instead: `[3.41](#hy?as=pct) percent`.
- A round figure takes a tolerance: `[2,300](#jobs?tol=50)` for 2344.
- For a new claim, write `[0.0%](#key)` and `[January 1, 2000](#as_of)`. After a run, the check says what to write.

### Reviews

A review says that somebody looked at an asset and what they found. There are two kinds:

| `--scope` | What you checked | It ends when |
|---|---|---|
| `method` | How it is made: the code, `depends_on`, units, bounds, tests, the write-up; of a chart written as text, the names and units that it prints too. So it covers the numbers | One of those changes (code only where `code = [...]` names it). Never at a data refresh |
| `text` | What is written in a claim, a note or a file, the typed numbers included | A word or a typed number changes, or a typed number is not the stored one |

A dataframe, table, chart, model or notebook has a method. A note or a file is text. A claim takes both, each a review of its own.

`chartbook review ls` lists what is left to review: wrong numbers first, then what changed since it was approved, what a rule (`[[policy.reviews]]`) asks for, and what was rejected, with the reason. `chartbook audit` says who reviewed what.

**Record one only when the person asks you to review.** First do the work: read the script for a method, and the sentence beside its values for a text. Then name yourself:

```bash
chartbook review add claim/NAME --scope text --verdict approved --set reviewer=YOUR-NAME --set reviewer_type=ai
chartbook review add table/NAME --scope method --verdict rejected --set reviewer=YOUR-NAME --set reviewer_type=ai --set note="wrong unit"
```

- **Never sign as a person**: not with the name git has, not with `reviewer_type=human`, not by writing in `reviews/*.toml`.
- Do not type `chartbook review add` with no asset. It asks a person, one at a time.
- A rule for `human`, or for a role (`signoff`, `lead`), is the person's to meet. They type `chartbook review add` at a terminal, and it takes them through the list.
- A rejected text is changed first and then read again. Change it only where you are asked to.
- Record no review of a text you wrote or changed yourself: say that it is for the person to read.
- A claim you read has a method too. Say which of the two nobody has reviewed.
- Where a script and its write-up disagree (the unit, the series, seasonal adjustment), reject the method, or tell the person, and change neither.
- An asset with no `code` keeps its method review when its script changes. Propose `code = ["src/NAME.py"]` to the person. It is optional.
- An approval is a plain `approved`. `approved in principle` counts as none.
- Reviews from before 0.9.2 (`definition`, `value`) are still read. Record none again for the upgrade.

### Another pipeline's data

```bash
chartbook ls --json               # every pipeline and asset in the catalog
chartbook search "10-year yield"  # by name, claim, column, source, write-up
chartbook get-docs acme/rates:yields
chartbook add acme/rates          # declares it in [dependencies] and pins its newest snapshot
```

Then `data.load("acme/rates:yields")`, which gives the pinned copy. Never read a file in the other project's folder. A pin moves only on `chartbook lock inputs --update`, which says what changed; type `chartbook run` after it. Before you change something that others read: `chartbook audit --impact table/NAME`.

Where a pipeline it reads is not in the store, `chartbook run` builds nothing and prints a numbered list of commands. Type them one at a time, in order, or ask whether someone shares a store that has it.

### A source this computer cannot pull

A Bloomberg Terminal, a licensed login, a key it lacks. Never make up data, and never try a login again: a few failed ones can lock the person's account. Read the README and the build script before you run anything.

- **Files of an earlier pull are on disk:** skip the pull the way the script offers (a variable such as `SKIP_BLOOMBERG=1`), then `chartbook run`. The rest is built from them, and the snapshot needs no `--as-is`. Where the script offers no way, propose one: the pull runs only when asked to.
- **They are not:** try `chartbook restore dataframe/NAME`. Without them, lock and snapshot nothing.
- **The pull step's own code changed since:** no command notices. Say so, and ask before a snapshot.
- **The build cannot run here at all:** only where every declared output is on disk and this commit's code made it, ask the person, then `chartbook lock outputs --as-is`, commit `chartbook.lock`, `chartbook snapshot --as-is`.

Each time, tell the person how old the pulled files are, and what is still to be pulled and where.

### A merge conflict in `chartbook.lock`

Never edit it by hand. Take one side, and let ChartBook write the rest:

```bash
git checkout --ours chartbook.lock     # or --theirs
chartbook lock inputs                  # adds the pins that only the other side moved
chartbook run
chartbook lock outputs --update
git add chartbook.lock
```

Of a dependency that both sides moved it keeps this side's, and prints the lines that take the other: ask the person which. If `lock outputs` says that data changed, ask before you accept it. Where git merged the file with no conflict and both sides had updated something, type `chartbook run` and `chartbook lock outputs --update` too.

## Every command

```bash
# Build and check
chartbook run                 # Pin, run [scripts] build, check the outputs. At its end it says in one line whether reviews are out of date, and still exits 0
chartbook run NAME            # Another script of [scripts], such as `chartbook run test`; pins nothing
chartbook run --check         # Builds nothing. Exit 1 on a problem (--within DAYS: licenses; --policy CATALOG)
chartbook run --frozen        # For CI: pins and fetches nothing, and fails where something is not locked or differs
chartbook run --snapshot      # The build and the snapshot in one, for a script. Everything has to be committed
chartbook run --upstream      # First builds and snapshots a pipeline it reads that has no snapshot
chartbook run --remake        # Makes a missing `keep = true` output again
chartbook run --no-output-lock   # Locks no new outputs (--force: rebuilds git dependencies too)
chartbook trust               # Says that this folder's build may run as the person's (--render, --repository, --list, --forget). A git worktree of a trusted folder is trusted with it

# Lock: chartbook.lock has `inputs` (other pipelines' data) and `outputs` (hashes of this one's dataframes)
chartbook lock --check        # Writes nothing. Exit 1 unless the locks are met (--strict-dates, --strict-bytes)
chartbook lock inputs         # Pins what has no pin (--check, --update [DEPENDENCY...])
chartbook lock outputs        # Records the hashes, asking where one changed (--check, --update, --clear, --as-is)
chartbook add ID              # Declares a dependency and pins it (--as NAME, --commit C)
chartbook link ID FOLDER      # Reads that folder in place of the pin, while you develop both. Delete chartbook.links.toml to end it

# Keep and share
chartbook snapshot            # Copies the committed build into the store (--complete, --as-is, --deep, --store NAME)
chartbook restore [KIND/NAME...]   # Puts outputs back on disk from this pipeline's snapshots; never over a file
chartbook publish             # Copies the files that may be shared into _output/to_be_published (--publish-dir DIR). Sends nothing
chartbook lineage             # Every snapshot upstream, by commit and hash (--check exits 1 on a gap, --rehash)

# Look
chartbook ls                  # Every pipeline and its assets. One kind: chartbook ls dataframes, chartbook ls charts, chartbook ls tables, chartbook ls claims,
                              # chartbook ls notes, chartbook ls notebooks, chartbook ls models, chartbook ls files. Also: chartbook ls pipelines, chartbook ls versions, chartbook ls stores
chartbook search WORDS        # --type, --pipeline, --tag
chartbook get-docs ID         # A snapshotted asset's page (`acme/rates:yields`, `acme/rates:chart/curve`), or a pipeline's README (`acme/rates`)
chartbook path KIND/NAME      # Where an asset is on disk; `PIPELINE:KIND/NAME` is the pinned copy, `model/NAME@champion` a version; --files lists a folder's
chartbook data get-path --pipeline ID --dataframe NAME   # The same by option, as chartbook data get-docs and chartbook data get-docs-path
chartbook create-data-glimpses     # A summary of each dataframe

# Claims, tables, papers, reviews
chartbook claims show REF     # A claim's sentence and values. One value: chartbook claims get REF#KEY [--as UNIT]
chartbook claims write NAME --set KEY=VALUE     # Writes the claim's data file (--from-json PATH)
chartbook claims check-tex [PATHS...]           # Checks each \cbcheck of a LaTeX paper (--appendix PATH: a list for a reviewer)
chartbook claims unlinked [PATHS...]            # Numbers typed with no link, beside a cited value (--all)
chartbook claims audit [REF]                    # `chartbook audit` of claims alone
chartbook tables show REF     # A table's values. One cell: chartbook tables get REF#ROW/COLUMN; write its data: chartbook tables write NAME --set KEY=VALUE
chartbook charts draw [NAME...]    # Draws the charts written as text again, without a build (`chartbook run` draws them after it)
chartbook charts get REF#LINE/PLACE   # One point of such a chart (--as UNIT)
chartbook export tex OUT.tex  # Macros for a paper: \cbval, \cbtable, \cbchart, \cbfigure, \cbnotes (--catalog-url URL --underline-links: each number links to the catalog)
chartbook review ls           # What is left to review
chartbook review add ASSET --scope method|text --verdict WORD --set KEY=VALUE   # Records one (--set-toml, --file PATH)
chartbook audit [KIND/NAME]   # Every check, review and rule, and what each result rests on. Exit 1 where it prints FAILED (--run-verifiers, --auditor NAME, --policy PATH)
chartbook audit --impact REF  # What rests on REF, here and in the catalog's other pipelines

# Sites
chartbook docs build          # This project's site, in docs/ (--watch). Also writes docs/llms.txt and docs/index.json, which a program can read
chartbook docs open           # A person's: opens a browser
chartbook catalog build       # The catalog's site, over every store; chartbook catalog open opens it
chartbook catalog init        # Makes ~/.chartbook/catalog.toml ahead of time; chartbook catalog migrate upgrades an old folder catalog
chartbook catalog disable ID  # Leaves a pipeline out of the builds; chartbook catalog enable ID takes it in again
chartbook index diff BEFORE AFTER   # What changed between two builds of a site (--exit-code)

# Stores
chartbook store add NAME FOLDER     # Reads, and may write, another store (--read-only, --pipelines ID); chartbook store remove NAME takes it off the list and deletes nothing
chartbook store info          # Where each store is and whose it is
chartbook store ls [ID]       # Every snapshot, each complete (every file in its own folder) or an increment (the files that differ from a complete one). To a reader it is a snapshot either way
chartbook store verify        # Hashes every file again
chartbook store gc            # Clears old snapshots from the stores you own, to a trash for 30 days. Keeps what a project uses, the newest of each pipeline, the last 7 days, tags, branches and `keep = true` (--dry-run, --verbose, --undo)
chartbook store own NAME      # Makes a store yours to clear; chartbook store forget EMAIL drops the notes of someone who left
chartbook store move ID --to NAME   # To another store (--dry-run, --keep)
chartbook store export ID --to DIR  # To send someone; they type chartbook store import DIR
chartbook store migrate       # Once, for a store that ChartBook 0.5 made (--dry-run first)

# Set up
chartbook init --name NAME    # A new project from the template, with no questions (--git, --github)
chartbook install agents      # This skill for the user, and a ChartBook section in the project's AGENTS.md. Again after an upgrade
chartbook install claude-skill      # The skill alone (--project: into ./.claude/skills)
chartbook upgrade             # Shows a chartbook.toml of an older ChartBook in today's grammar (--write)
chartbook config              # The default catalog path
```

For detailed catalog management commands, browsing, and data access workflows, see **catalog_system.md**.

## Global Config Directory (`~/.chartbook/`)

```
~/.chartbook/
├── settings.toml        # User settings: [catalog] path, [store] url, [git] path, [cache] path, [resolve] default_host
├── catalog.toml         # Default global catalog; [stores] lists named stores
├── sources.toml         # This machine's urls and credentials for a pipeline's [sources]
├── trust.toml           # Pipelines and repositories this user trusts a build of (chartbook trust); CI trusts the checkout, CHARTBOOK_TRUST=all every folder
├── machine-id           # What tells this machine's notes in a store from another's (or CHARTBOOK_MACHINE_ID)
├── store/               # The store: snapshots and pinned copies, by content hash ([store] url or CHARTBOOK_STORE moves it)
├── cache/               # What was read from a remote store, and each version's built site ([cache] path, CHARTBOOK_CACHE)
├── git/                 # Clones of git dependencies ([git] path, CHARTBOOK_GIT_CACHE)
├── artifacts/           # Auxiliary files (e.g. cached data)
├── docs/                # Rendered catalog HTML (from `catalog build`)
└── _docs/, _docs_src/   # The build's own, cleaned by it
```

**Catalog path resolution order:**
1. Explicit `--catalog` flag on CLI commands
2. `catalog.path` from `~/.chartbook/settings.toml`
3. `~/.chartbook/catalog.toml` if it exists
4. Made over the machine's store the first time a command needs it: asked at a terminal (Enter says yes), made with one line on stderr elsewhere

## Configuration File

Projects use `chartbook.toml` with these sections (all `[project]` keys are optional — an empty file is a valid pipeline manifest):

- `[project]`: All project metadata — name, description, maintainer, contributors, repo_url, copyright, logo/favicon, os_compatibility, `site_dir` (custom site pages, defaults to `./docs_src/site/` when it exists), `enable_data_download`, `lock_outputs` (bool, default `true`; when `false`, `chartbook run` skips auto-locking outputs unless overridden by per-asset `lock_output = true`/`"bytes"`, or `[policy.locks] require_outputs = true`). Not `writer`, `theme` or `accent_color`: how a site looks is `[site]` in the settings, and a manifest that sets one stops a build of its site (below). `build` here is the old place for `[scripts] build`, still read
- `[scripts]`: Named commands, one string each; `build` is what `chartbook run` runs
- Every kind of asset takes `depends_on` (what it was made from; each reference names its kind: `["dataframe/yields", "chart/curve", "dep:dataframe/x"]`), `publish = false` (left out of `chartbook publish` and shared catalogs, still snapshotted), `verified_by`, `keep = true`, `lock = true` (downstream pin), `lock_output` (`true`/`false` on file-backed assets, `"bytes"` on dataframes only; disallowed on claims/tables — own output lock in `chartbook.lock`; only dataframes are locked without it, and `lock = true` does not lock an output), `name`, `description`, `tags`. The pre-0.7.0 keys `dataframe` (charts), `trained_on` (models), `inputs` (dataframes), `derived_from` (claims) and `publishable` (notebooks) are refused with the line to write; `chartbook upgrade` shows every change for the whole manifest (a v1 one too) and `chartbook upgrade --write` makes them, comments kept
- `[models]`: Trained models (`path`, `depends_on`, `metrics_path`, a write-up), with `[models.<id>.aliases]` for labelled versions
- `[files]`: Files that are not tables, whatever is inside (gzipped JSON lines, text, HTML, PDFs, images, arrays, a SQLite file, a vendor's zip): `path` (a file, a folder or a glob) and a dataframe's governance fields (`description`, a write-up, `sources`, `providers`, `license`, `restrictions`, `tags`, `keep`). Addressed `file/<name>`. One file that is a document (`.pdf`, `.docx`, `.xlsx`, `.pptx`; up to 40 MB) is copied into a React site and opened or downloaded from its page; a folder, a glob or any other type is listed and never copied.
- `[dependencies]`: Other pipelines this one reads from, by ID: `"acme/rates" = {}` (its snapshots in the store), `{ path = "../x" }` (a folder, for two pipelines in one repository) or `{ git = "…" }` (a repository). Add `mode = "results"` to pin committed plain-text claims and tables with data directly from a bare git repo or store without running upstream builds or reading restricted data (`mode = "claims"`, its old name, is refused). `run` and `lock inputs` say `changed upstream` of it only where a store has a newer snapshot; they never ask the network
- `[sources]`: Named database connections (DuckDB; Databricks, experimental) that a dataframe's `table` or `query` is read from
- `[charts]`: Chart definitions with metadata: one that a script drew (`path`), or one written as text that ChartBook draws (`data`, `y`; see Charts below)
- `[dataframes]`: Data source definitions with governance info and optional `[dataframes.<id>.series.<col>]` dimensional units
- `[claims]`: Finished empirical assertions, summary numbers and vectors committed as plain text in git: `body` (or `body_path`), and `data_path` (a TOML file) or an inline `[claims.<name>.data]` table. A keyed CSV is a `[tables.*]`, never a claim (`table_path`/`key_col`/`values` on a claim are refused). Append-only hash-bound `[[review]]` logs live in `./reviews/*.toml` (or `[project] reviews`)
- `[tables]`: A paper's or report's table. `path` is a display file (`.tex`, `.html`, `.md`, `.png`, `.svg`, `.pdf`; optional `preview_path`), or its data: a `.csv` with `key_col`/`key_cols` (and `units`, `bounds`) or a `.toml` of values; a display file can add `data_path` (`.toml`/`.csv`) or inline `data`. Data files are committed to git. Read with `chartbook.tables` (`load`, `get("table/x#row/col")`, `path`, `data_path`, `write`); ChartBook never lays a table out
- `[project] includes = ["./manifests/*.toml"]`: more files of asset tables, any kind, their paths relative to the pipeline's folder (was `[project] claims`). Never let the glob match data files (a table's `./tables/*.toml`, a claim's `data_path`): an included file holds asset tables only
- `[notebooks]`: Jupyter notebook references
- `[notes]`: Markdown (`.md`) and notebook (`.ipynb`) notes (supports `cb:kind/name` cross-links with automatic backlinks; `![Caption](cb:chart/x)` alone on a line draws a chart, table or claim in place; `collection`, `lead`, and `order` group multi-part notes into a Note Collection)
- `[pipelines."ID"]`: in a `catalog.toml` only: `disabled`, `repository` and `first_commit` notes about a pipeline, never its folder
- `[policy]`: Fields that fail the check (`[policy.required]`) or warn (`[policy.recommended]`), review gates (`[[policy.reviews]]` with `scope = "method"` or `"text"`, covering pinned dependency assets too), whose reviews count for a dependency (`[policy.dependencies] reviews = "own" | "adopt"`), output lock enforcement (`[policy.locks] require_outputs = true`), and unit rules (`[policy.units]`). `chartbook review add DEP` vouches for a whole dependency at its pinned commit. `[auditors]` is allowed only in `~/.chartbook/settings.toml`, never in `chartbook.toml`

A pipeline uses `chartbook.toml`; a catalog uses `catalog.toml` with `[stores]`. An explicit `type = "pipeline"`/`"catalog"` in `[project]` is allowed; contradictions with the file structure are errors. There is no format version key.

For complete TOML field references, required fields, and full configuration examples, see **manifest_files.md**.


## Data Loading API

```python
from chartbook import data

# Load a dataframe (returns Polars LazyFrame by default) — bare pipeline name
lf = data.load(pipeline="crsp_treasury", dataframe="my_data")

# Scoped pipeline name (canonical; required when a bare name is ambiguous)
lf = data.load(pipeline="ftsfr/crsp_treasury", dataframe="my_data")

# Load as Polars eager DataFrame
df = data.load(pipeline="crsp_treasury", dataframe="my_data", format="polars_eager")

# Load as pandas DataFrame (list pandas in the project's own requirements)
df = data.load(pipeline="crsp_treasury", dataframe="my_data", format="pandas")

# Load with explicit catalog path
lf = data.load(pipeline="crsp_treasury", dataframe="my_data", catalog_path="/path/to/catalog")
# Through a catalog, it is the pipeline's NEWEST SNAPSHOT in the store (its pin, in a pipeline
# that declares it). With no snapshot, make one or explicitly link the dependency.

# Get data file path (through the catalog). A dataset of one file only: one of several files
# (a Hive folder or a glob) raises NoSinglePathError; read it with data.load, or list data.files
path = data.get_data_path(pipeline="crsp_treasury", dataframe="my_data")

# Inside a pipeline: the path its own chartbook.toml declares for a dataframe.
# No catalog needed; the file need not exist yet, so use it for dodo.py targets
# and for writing outputs. Its folder is made for you. A dataset declared as a
# folder is written with partition_by.
df.to_parquet(data.path("my_data"))
pl_df.write_parquet(data.path("articles"), partition_by="year")  # path = "./_data/articles"

# The same for any other asset: put its kind in front of the name
# (chart/, notebook/, note/). data.path(x) is assets.path(x, kind="dataframe").
from chartbook import assets
fig.write_html(assets.path("chart/my_chart"))

# A trained model is declared in [models.<id>] (path, depends_on, metrics_path,
# docs_path) and gets a page with its scores and lineage. ChartBook never loads
# a model; it hands out the path.
from chartbook import models
joblib.dump(model, models.path("my_model"))
# A VERSION of a model is made by a snapshot (`chartbook run --snapshot`), named by
# the start of its content hash, and labelled in chartbook.toml:
#   [models.my_model.aliases]
#   champion = "7f3a9c2e41b0"
# models.path("my_model@champion") is that version in the store (read-only) when the model is
# one file; a model that is a folder has files, not a path: assets.files("model/my_model@champion"),
# or `with assets.gathered("model/my_model@champion") as folder:` for a loader that takes a directory.
# models.versions("my_model") lists them with their scores and commits.

# Files that are not tables (an archive of .jsonl.gz, a corpus of HTML, PDFs, images,
# .npy arrays) are declared in [files.<id>] with a path (file, folder or glob) and get
# a page: file count, sizes, types, a listing and a short preview. ChartBook never
# reads them; your code does. NEVER declare them under [dataframes]: data.load reads tables.
paths = assets.files("file/filings")          # the files, sorted (a folder's, a glob's matches)
table = assets.index("file/filings")          # LazyFrame: path, size_bytes, sha256, key=value folder keys
# assets.files() works for a dataframe of many parts too: read a big glob a file at a time.

# Another pipeline this one reads from is declared in chartbook.toml:
#   [dependencies]
#   "ftsfr/fed_yield_curve" = { path = "../fed_yield_curve" }
# The other pipeline's owner declares a build ready there: `chartbook snapshot`
# (everything committed first). Then here: `chartbook lock inputs` (writes chartbook.lock;
# commit it), or `chartbook run`, which pins what has no pin and builds THIS pipeline,
# or just a first data.load(), which pins it and says so on stderr. Before a pin:
#   declared, not pinned      -> pinned now to its newest snapshot (a git one: `chartbook lock inputs`)
#   not in [dependencies]     -> its newest snapshot + UnrecordedReadWarning; `chartbook add <id>`
#   no snapshot              -> snapshot required, or explicit `chartbook link ID FOLDER`
#   no chartbook.toml at all  -> its newest snapshot, silently
# Explicit links override pins for development, warn, and prevent snapshots. CI and --frozen ignore them.
# In a build under `chartbook run` (CHARTBOOK_BATCH=1), unrecorded reads are refused. After that,
# "pipeline:name" is that pipeline's asset AS PINNED: a frozen copy in the store,
# not its working directory. It changes only on `chartbook lock inputs --update`. Read-only.
rates = data.load("fed_yield_curve:treasury_rates")           # LazyFrame, pinned copy
path = data.path("fed_yield_curve:treasury_rates")            # its path in the store (one file)
last = data.as_of("fed_yield_curve:treasury_rates")           # the pin's last date (a date or datetime; None if it has none)
# chartbook.lock pins what code reads: dataframes, models, claims and tables with data. A chart, notebook, note or plain
# file is NOT pinned (no rebuild gives its bytes again) unless its owner marks it `lock = true`;
# it is read from the snapshot the lockfile names. A git dependency is pinned whole.
# NO SHARED STORE (a class, two laptops): each person builds the upstream at the pinned commit
# (`git checkout <commit>`, `chartbook run --snapshot` there). That build STANDS IN, for the
# dependency whole, when it holds the pinned rows of every dataframe (and the same file of every
# model); new rows after the pin's last date are fine, a revised old value is not
# ("some rows between 2024-01-02 and 2024-12-31 differ"; `chartbook lock inputs --update <dep>` pins your build).
# Then data.load()/data.sql() give the PINNED rows (nothing after data.as_of); data.path() is
# the file as it is, newer rows and all. A store that HAS the pinned snapshot (a shared store)
# has the pin itself: a missing file of it is lost or still syncing, and nothing stands in. For this the upstream declares date_col on each
# dataframe and writes parquet with index=False (a pandas index of row positions breaks it;
# `chartbook snapshot` and `chartbook run --check` say when a file has one).
files = data.files("news_headlines:articles")                 # a Hive folder or glob: its files, wherever kept
chart = assets.path("fed_yield_curve:chart/curve_today")      # any kind of asset
mine = data.load("my_data")                                   # this pipeline's own, live
# Another pipeline's dataset of several files has NO one path: a store may keep a file once
# (in a store ChartBook 0.5 laid out, or for a snapshot kept as an increment), its files in several snapshots' folders. data.path() raises
# NoSinglePathError; data.load()/data.sql() read the files where they are, data.files() lists
# them (for a dodo.py file_dep). A model that is a folder: `with assets.gathered(ref) as folder:`.
# ChartBook NEVER selects columns or rows. "my_data#col" is an address for
# documenting a column and is refused by data.load()/data.path(). Load or locate
# the whole dataframe, then use polars or SQL:
one = data.load("my_data").select("date", "DGS10")
# SQL: name dataframes in braces; ChartBook substitutes names and the engine runs the rest
# (DuckDB for files and DuckDB sources; the warehouse for a databricks source).
# A file is read_parquet('…'), read_csv('…', …) or read_json('…', …) by its format, a [sources]
# table its identifier, a query a sub-select. An Arrow IPC file is handed to DuckDB as a dataset.
joined = data.sql("select a.date, a.x, b.y from {my_data} a join {other} b using (date)")
# A literal brace is written twice: data.sql("select {{'a': 1}} s from {my_data}")
data.ref("my_data")        # the name to paste into SQL you run yourself
data.connect("local")      # the raw connection to [sources.local]: read-only duckdb, or the Databricks connector's
# A dataframe may live in a source instead of a file (then it has no path):
#   [sources.local]            backend = "duckdb"   url = "duckdb:///./_data/x.duckdb"
#   (or backend = "databricks", url = "databricks://<host>?http_path=...", with DATABRICKS_HOST + DATABRICKS_TOKEN set)
#   [dataframes.slopes]        source = "local"     query = "select ... from t"   # or table = "t"
# A model's depends_on = ["fed_yield_curve:dataframe/treasury_rates"] must name a declared
# dependency; `chartbook run --check` verifies the dataframe exists there.

# An output that cost money or compute to make (a paid API run over a corpus, a trained
# PyTorch or language model, a vendor pull under a quota, a scrape that cannot be redone):
#   [dataframes.embeddings]   path = "./_data/embeddings.parquet"   keep = true
# keep = true (the only value) on any dataframe, chart, notebook, note, model or files asset: every
# version stays in the store; `chartbook restore` puts it back after a clean or a clone;
# `chartbook run` stops before remaking it (`--remake` to go on). For doit, give the costly
# task `targets` and `uptodate: [True]` and NO file_dep: it then runs only when its file is missing.

# A throwaway directory for intermediates (<pipeline>/_data/_scratch/, or
# [project] scratch = "./_tmp"): not an asset, git-ignored, safe to delete
tmp = data.scratch() / "raw_download.csv"

# Get documentation content as a string
docs = data.get_docs(pipeline="crsp_treasury", dataframe="my_data")

# Get path to documentation source file
docs_path = data.get_docs_path(pipeline="crsp_treasury", dataframe="my_data")

# Any asset's write-up, by kind/name, or the pipeline's README with none
from chartbook import assets
chart_docs = assets.get_docs("crsp_treasury", "chart/my_chart")
readme = assets.get_docs("crsp_treasury")
page = assets.get_docs_page("crsp_treasury", "dataframe/my_data")  # what `chartbook get-docs` prints

# Claims API: read/write git-committed claims and convert dimensional units.
# Keep LaTeX tabular formatting in your own Python scripts reading claims.load().
from chartbook import claims
c = claims.load("claim/headline_alpha")                   # local or pinned dep:claim/name
val = claims.get("claim/headline_alpha#alpha_bps")        # strict #part address
pct = val.as_unit("pct")                                  # dimensional unit conversion
claims.write("headline_alpha", {"alpha_bps": {"value": 42.0, "unit": "bps"}})
# A share stored as 0.05 and written `[5%](#share)`: claims.val(0.05, unit="decimal"), or the check fails
```

The `pipeline` argument accepts a bare name (resolved against the catalog when unambiguous), a scoped name (`scope/name`), or a repo URL (normalized to a scoped name). An `@rev` suffix and a registry prefix (`registry.example/scope/name`) are reserved but not yet supported.

For advanced loading options, format details, and catalog setup, see **catalog_system.md**.

### Hive-Partitioned Data

Use glob patterns in the dataframe `path` field for hive-partitioned datasets:

```toml
[dataframes.my_data]
path = "./_data/hive_dataset/**/*.parquet"
docs = "Hive-partitioned dataset."
```

Polars `scan_parquet` handles glob patterns natively with automatic hive partitioning. Every `format=` of `data.load` reads a glob (`"pandas"` and `"polars_eager"` collect the LazyFrame).

A dataframe's file may be parquet, CSV/TSV, JSON lines (gzipped or not) or Arrow IPC. The path's ending says which (`.csv`, `.tsv`, `.csv.gz`, `.jsonl`, `.ndjson`, `.jsonl.gz`, `.arrow`, `.feather`, `.ipc`); anything else, a folder included, is parquet unless `format = "parquet" | "csv" | "jsonl" | "ipc"` says otherwise. `read_options` (polars' names: `separator`, `has_header`, `quote_char`, `skip_lines`, `null_values`, `decimal_comma`, `schema_overrides`, `infer_schema_length`) go to the CSV or JSON lines reader, in `data.load` and, under DuckDB's names and meaning the same, in `data.sql`; polars' `comment_prefix` and `skip_rows` are not taken. `.xlsx`, `.dta` and pickle are not among them: have the build write the table as parquet too, or declare the file under `[files]`, as any file that is not a table. A CSV with semicolons: `read_options = { separator = ";", decimal_comma = true }`.

## Directory Structure

```
my-pipeline/
├── chartbook.toml       # Configuration
├── _data/               # Parquet data files
├── _output/             # Generated HTML charts
├── docs_src/            # Markdown documentation
│   ├── charts/
│   ├── dataframes/
│   └── site/            # (Optional) Custom site pages (site_dir)
│       ├── index_toc.md # Controls toctree injection into index page
│       └── *.md         # Custom markdown pages
└── src/                 # Python source code
```

## Charts

A chart of lines or bars needs no script. Write it in `chartbook.toml`, and `chartbook run` draws it (HTML for the site, PDF for a paper):

```toml
[project]
sources_last = "Authors' analysis"      # ends the line of sources under every chart

[charts.yields]
name = "Treasury yields"                # the title, and the figure's caption in LaTeX
caption = "Monthly averages."           # printed as "Note: ..."
data = "dataframe/treasury_yields"      # no depends_on, path or preview_path: ChartBook fills them in
y.dgs10 = { label = "10-year" }         # a column; without a label, its name on the dataframe
y.slope = "dgs10 - dgs2"                # a formula: series, numbers, + - * / and brackets
y2.policy_rate = "effr"                 # read on a second axis, on the right
# type = "bar"                          # draws `y` as bars, over dates or names (x = "country")
# y_scale = "log"                       # log left axis (refuses y <= 0, bars, and y2)
# pivot = { on = "country", values = "spread" }  # reshape a single-key long table
# shade = [{ label = "Recession", x = ["2020-02", "2020-04"] }]  # several in one entry: x = [["2001-03", "2001-11"], ["2020-02", ""]], "" for an open end; or y = [1.5, 2.5], or { data = "dataframe/nber", start = "peak", end = "trough" }
```

- Plain columns are a list: `y = ["dgs10", "dgs2"]`. Names and units come from `series.dgs10 = { name = "...", unit = "pct" }` on the dataframe (`pct`, `pp`, `bps`, `decimal` for a fraction, `ratio`, `USD:M` and `USD:B` for any currency, `count:k`, a rate such as `USD:B/yr`; any other word, such as `index`, is a label that nothing converts), and the `Sources:` line from the dataframe's `sources`.
- One axis has one unit. Where a formula multiplies or divides, say its unit: `y.bps = { formula = "100 * (dgs10 - dgs2)", unit = "bps" }`. What comes out in another scale than its unit says (`USD:M` over `USD:B` as a `ratio`) is refused, with the formula to write where it is known.
- A name with a space or a sign in it, or that begins with a digit (`10Y`, the permno `10107`), goes by a short one in a formula. With `pivot`, by the key of its line: `y.us = { column = "United States" }`, then `y.gap = "Germany - us"`. Else by a name on the dataframe: `series.us = { column = "United States" }`.
- A line is broken where its own series has a hole: a monthly one where a month is missing, also in a table of daily rows, and a daily one after ten days without a value.
- A lag, a filter, a join or an average by group is made in the build, as a column.
- All the charts of a project have one look, on the site and in a paper: `chart_style` under `[project]`, a name (`"outlook"`, the default, or `"bright"`), colours (`["#1f3a5f", "#b5542b"]`), a table (`colors`, `dark_colors`, `font` `"serif"` or `"sans"`, `font_size`, `line_width`) or a `.toml` file. In `catalog.toml` it is for every chart of the catalog. Try one with `chartbook charts draw --style bright`. Do not choose colours the person did not ask for.
- Cite a point by its line and its place along the axis: `[4.18%](cb:chart/yields#dgs10/2026-12-31)`, `\cbcheck{4.18}{chart/yields\#dgs10/2026-12-31}`. In the address of a bar over a name, a dash stands for a space: `#y2026/United-States`. Read one with `chartbook charts get "chart/yields#dgs10/2026-12-31"`.
- A claim shows the chart with limits of its own: `shown_by = [{ asset = "chart/yields", x_range = ["2024-01", "2026-12"] }]` (`y_range`, `y2_range`, and `caption`, which stands in place of the chart's title and is no note). The claim comes from the chart, with no `depends_on`. In a note or a README: `![](cb:chart/yields?x_range=2024-01..2026-12)`. New limits reopen the review of the claim's text. `chartbook run --check` warns where they leave out a point that the claim cites. Ask the person before you choose limits that change what the eye sees.
- In LaTeX, `\cbfigure{yields}` is the whole figure, `\cbchart{yields}` the picture, `\cbnotes{yields}` its note and sources. `\cbfigure{claim/NAME}` prints the chart as that claim shows it. `\cbval{claim/fit}{r2}` prints a stored value with every digit it has (`1.5040694469812044`): in a sentence, type the number and have it checked, `\cbcheck{1.50}{claim/fit\#r2}`, or round it with siunitx, `\num[round-mode=places,round-precision=2]{\cbval{claim/fit}{r2}}`. The paper needs `\usepackage{graphicx}`, and the build runs `chartbook export tex` before LaTeX, with the file beside the paper (`chartbook export tex reports/chartbook-values.tex`): the paths of the figures are from its folder. Another project's chart is printed through a claim of this project that shows it.
- After the data change, `chartbook run` or `chartbook charts draw` draws it again. Until then `chartbook run --check` fails.
- In a shared project, the first such chart comes with `requires_chartbook = ">=0.9.3"` under `[project]`: an older ChartBook misreads it.

Every chart names its dataframes: `depends_on = ["dataframe/x"]` (`data` does it for a chart written as text), or `depends_on = []` for one drawn from no data. `chartbook run --check` fails without it.

For any other chart, generate it with your preferred library (`matplotlib`, `plotly`, `seaborn`, `ggplot2`, etc.) and declare `path` (`.html`, `.png`, `.jpg`, `.svg`, or `.pdf`) in `[charts.<name>]`. For `.html` charts, an optional `preview_path` (`.pdf`, `.png`, `.eps`, `.jpg`) enables `chartbook export tex` (`\cbchart`) in LaTeX. A Quarto or R Markdown report is a chart too: write it as ONE file (`embed-resources: true`, `self_contained: true`), since a catalog has only the declared file and not the folder beside it.

## Quick Start Configuration

```toml
[project]
name = "My Pipeline"
description = "Description"
maintainer = "Your Name"
# id = "myorg/my_pipeline"       # Optional: scoped ID (default derived from git remote + dirname)
requires_chartbook = ">=0.9.0"   # Optional: an older ChartBook stops and says how to upgrade (`chartbook init` writes it; `chartbook lock inputs` raises it with the lockfile, and the first `chartbook review add` writes it)
# site_dir = "./docs_src/site/"  # Optional: default when the directory exists
```

How a site looks (`writer`, `theme`, `accent_color`) is not in `chartbook.toml`: it is `[site]` in
`~/.chartbook/settings.toml` or the organization's settings, the same for every project
(see manifest_files.md).

## Troubleshooting

- **`The chartbook command is now a package of its own`**: the project has the small `chartbook` package, and the command is `chartbook-cli`. Tell the person, and give them the line it says, such as `uv tool install chartbook-cli` (once per computer); do not run it unasked
- **`Upgrade: ` and a command**: the project, or a file in it, needs a later ChartBook, or there is one (said at most once a day, at a terminal; `CHARTBOOK_NO_UPDATE_CHECK=1` turns that off). The line is the right one for how this one was installed. Tell the person, and give them the line as it is; do not run it unasked: it changes the ChartBook of all their projects, or this project's pin. A project's own `chartbook` stays as pinned until someone moves it
- **`No module named 'pandas'`** (or pyarrow, numpy, duckdb): the project's own scripts need it, and ChartBook does not bring it: `uv add pandas`. For `data.sql()`, `uv add "chartbook[sql]"`
- **`python: command not found`, or a module the project has is not found, under `chartbook run`**: a build runs in the project's `.venv`, active or not, and otherwise in the environment that is active. Make the `.venv` (`uv sync`), or activate the conda environment, and list the module among the project's requirements
- **Which ChartBook answers**: `uv run chartbook --version`, in the project, names the project's and the tool's
- **Anything in `chartbook.toml`, a link, or a file that is not there**: `chartbook run --check` names it, a misspelled key too
- **`is not a pipeline you trust`**: the site is made with no query run and nothing read through a link out of the folder. Ask the person; `chartbook trust` is theirs to type
- **`not moved: its newest snapshot, at …, no longer has what this project uses`**, from `lock inputs --update`: change the lines it names, or take the citation out of them, then type the update again. The other pins have moved.
- **`The store team cannot be reached`**: a drive not mounted or a sync not finished. Reads go on; a snapshot into it, `restore`, `store gc`, and a run whose `keep = true` output is missing stop. **`No store is at …`**, from `restore` and from that run, is of a folder that `CHARTBOOK_STORE`, the settings or the catalog's first entry name: not mounted, or misspelled; `snapshot` would make a new store there. **`The store at … has nothing in it, and a snapshot of this folder went there before`** is the empty folder a drive leaves when it is not mounted. Ask the person to connect it. Only for a new store, type the `mkdir` line the message prints. Do not type `--remake`, and do not remove the store
- **`the newest snapshot … is being made now`**, from `restore` or from a run whose `keep = true` output is missing: a `chartbook snapshot` is running, here or on a computer that shares the store. Wait for it. One that was killed on this computer is passed over with a warning, and typed again. **`a snapshot … has files and no record yet, and may hold it`**: the only snapshot of a kept output has no record, as while a sync brings it or after its maker stopped; wait, or ask the person. Do not type `--remake`
- **`this pipeline was acme/rates at its last build`**: its git remote gave it another ID. To keep one history, write `id = "acme/rates"` under `[project]`
- **site_dir errors**: Ensure the directory exists and does not contain a `cb/` subdirectory (reserved namespace)
