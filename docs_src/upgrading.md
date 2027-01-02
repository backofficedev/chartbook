# Upgrading

Type `chartbook --version` in your project's environment, and start at the line for what it says:

- **0.9:** [To the newest 0.9](#to-the-newest-09), three lines.
- **0.8:** [Upgrading to 0.9.0](#upgrading-to-090).
- **0.7:** [Upgrading to 0.8.0](#upgrading-to-080), then 0.9.0.
- **0.6 or earlier:** [Upgrading to 0.7.0](#upgrading-to-070), then 0.8.0, then 0.9.0.

Everything that changed in each version is in the {doc}`changelog`.

## To the newest 0.9

Once on your computer:

```bash
uv tool upgrade chartbook-cli
```

With pipx: `pipx upgrade chartbook-cli`. If you installed it with pip, `pip install --upgrade chartbook-cli`.

Then in each project, for its own `chartbook` package and for what your coding agent reads:

```bash
uv add "chartbook>=0.9.3"
chartbook install agents
chartbook run --check
```

A project that installs with pip: `pip install --upgrade chartbook`. The second line is for a project that has ChartBook's files for agents already. Commit what the two changed. Snapshots, stores and pins stay as they are.

The third line finds what 0.9.3 asks of your charts. A project without charts has nothing to do.

### If a chart does not name its data

`chartbook run --check` fails on a chart with no `depends_on`. Name the dataframes it is drawn from, or say that there are none:

```toml
[charts.curve]
depends_on = ["dataframe/yields"]

[charts.diagram]
depends_on = []
```

To ask nothing of charts, as before, write `charts = []` under `[policy.required]`.

### If a chart has a `y`, a `y2` or a `data` of your own

These three now say what ChartBook draws ({ref}`config-text-charts`). If a script draws the chart and you had given it one of them, every command stops and names the chart. Give your field another name, such as `axis_title`. That changes what a review of the chart's method covers, so such a review is given again.

### If a script answers ChartBook's questions

`yes | chartbook store gc` stops now: a question is asked only at a terminal. Write the option that the message names, here `chartbook store gc --yes`. In CI, nothing waits for an answer any more.

### If your reports read what ChartBook prints

- `chartbook run --check` ends with `no problem found, but not all of it could be checked`, and not with `OK`, where something could not be looked at, such as a dependency whose snapshot is not on this computer. It still exits 0.
- With `--json`, `to_type` of `chartbook review ls` is null where a rule asks for a person's review.

### If you would like the old colours

The charts on a site have new ones. `chart_style = "bright"` under `[site]` in {ref}`your settings <config-site>` gives the old ones back.

(upgrading-reviews)=
### If you have reviews

A review is now of one of two things ({doc}`guide/audit-a-result`): of the **method**, how an asset is made, or of the **text**, what is written. The reviews you have are read as they were given, so there is nothing to record again:

| Recorded before 0.9.2 | Is read as |
|---|---|
| `definition` | `method` |
| `value` of a claim, a note or a file | `text` |
| `value` of a dataframe, a table, a chart or a model | `numbers reviewed`: it is shown, and ends at the next refresh, as it did |

What you may have to change:

- **A rule in the old words.** None is refused. A `[[policy.reviews]]` rule that says `value`, or has no `scope`, asks for the `text` of claims, notes and files, and for the `method` of every other kind. One that says `definition` asks for the `method`, and for the `text` of notes and files. A warning gives the lines to write. A review of a table's numbers does not meet such a rule: `chartbook audit` says that it is not met until somebody reviews the method.
- **A review of another project's model, pinned by its commit.** 0.9.1 pinned no scores with it. After the next `chartbook lock inputs --update` the review is out of date: `its pin had no scores when it was reviewed`.
- **A script that records reviews.** With nobody at a terminal, `chartbook review add` is refused unless the line names the reviewer: `--set reviewer=NAME`. It is then marked `reviewer_type = "ai"` unless the line gives another word, and the name that git has for you is refused, so a script of yours names itself. A review of a claim has to say `--scope method` or `--scope text`.
- **A number that a refresh moved.** Until it is typed again, no review of its text counts. `chartbook review ls` begins with such numbers.
- **What reads `--json`.** `chartbook audit` and `chartbook review ls` have new names for some keys: {doc}`changelog`.

An older ChartBook cannot read the two words. So the first review that you record writes `requires_chartbook = ">=0.9.2"` in `chartbook.toml`, or raises the line that is there, and says so. An older ChartBook then stops and says how to upgrade.

To have the review of a method end when its code changes, name the code: {ref}`config-code`. Naming it ends the method reviews the asset has, once.

### If you share a project and only one of you has upgraded

Both versions read the same snapshots, stores and lockfiles, so you can go on working. Reviews that your co-author records with 0.9.1 count as in the table above. Then, in this order:

1. Your co-author upgrades, with the lines above. Until then, record no review and leave the old words in the rules: either would stop them.
2. One of you types `chartbook lock inputs --update`, and commits `chartbook.lock`. It now says what a review of another project's asset is held to. Without it, you can review what is pinned from a snapshot while you have its store, and nothing that is pinned by a commit.
3. Record reviews, and commit `chartbook.toml` with the first one.
4. Write the new words in the project's rules. In the rules of a catalog that you share, write them once everyone who uses it has 0.9.2.

Charts written as text and `shown_by` are read from 0.9.3 on. Before you commit the first one in a project that you share, write `requires_chartbook = ">=0.9.3"` under `[project]`: an older ChartBook then says to upgrade, and `chartbook run --check` warns where the line is missing. Otherwise the older one calls the links to its points broken, and says that reviews are out of date.

## Upgrading to 0.9.0

ChartBook is now two packages. **`chartbook-cli`** is the `chartbook` command, which you install once. **`chartbook`** is a small package for a project's own environment, which its scripts read data with. A project no longer takes ChartBook's versions of polars, DuckDB and the rest.

Stores and `chartbook.toml` need no change. Coming from 0.7 or earlier, do [Upgrading to 0.8.0](#upgrading-to-080) first.

### Once on your computer

Install the command. The first line is only for someone who had installed ChartBook as a tool before:

```bash
uv tool uninstall chartbook
uv tool install chartbook-cli
```

With pipx: `pipx uninstall chartbook`, then `pipx install chartbook-cli`. Uninstall the old one first, since both have a command called `chartbook`. If you upgraded the old one already, with the line that 0.8.0 gives, the next `chartbook` command says what to type.

Then open a new terminal, activate nothing, and look at which one answers:

```bash
chartbook --version
```

- **It says 0.8.0:** another environment, often conda's base, has an old one that comes first on your `PATH`. In that environment, type `pip uninstall chartbook`, or `pip install -U chartbook` if something there uses it.
- **The command is not found:** type `uv tool update-shell` (with pipx, `pipx ensurepath`), and open a new terminal. If you uninstalled the old one last, it took the new one's command with it: `uv tool install --force chartbook-cli` puts it back (with pipx, `pipx reinstall chartbook-cli`).

Later, `uv tool upgrade chartbook-cli` or `pipx upgrade chartbook-cli` brings a newer one. From 0.9.0 on, `chartbook` tells you when there is one, at most once a day ({ref}`how, and how to turn it off <update-notice>`). The `chartbook` in a project stays as it is pinned there.

### Once in each project

**1. List what your scripts use.** ChartBook used to bring these. Add yours before you upgrade:

| Your scripts | Add |
|---|---|
| import pandas, or call `data.load(..., format="pandas")` | `pandas` and `pyarrow` |
| import numpy, pyarrow, duckdb, openpyxl, requests or jinja2 | the same name |
| import yaml | `pyyaml` |
| import dateutil | `python-dateutil` |
| call pandas' `to_latex()` or `.style` | `jinja2` |
| call `data.sql()`, or read a DuckDB source | `"chartbook[sql]"`, in place of `chartbook` |

```bash
uv add pandas pyarrow
```

Without uv, add them to `requirements.txt`.

If you miss one, the build stops with a message such as `No module named 'pandas'`, once the old packages are gone. With uv, the `uv sync` below takes them out. pip leaves them where they are, so with pip you see it only in a new environment: make one and build there to be sure.

**2. Install 0.9.0, build, and commit.** A build of `python …` or `doit` runs in the project's `.venv`, whether or not it is active. If the project uses a conda environment, or a virtual environment by another name, activate it first. Where `pip` put `chartbook-cli` in an environment you work in, such as conda's base, a build runs in whichever environment is active, and so in base if you do not activate the project's.

::::{tab-set}
:sync-group: installer

:::{tab-item} uv
:sync: uv
```bash
uv add "chartbook>=0.9.0"
uv sync
chartbook run
git add -A
git commit -m "Move to ChartBook 0.9"
```
:::

:::{tab-item} pip
:sync: pip
Write `chartbook>=0.9.0` in `requirements.txt`, in place of the line for `chartbook` there. Activate the project's environment first, so that `pip` is its own. On Windows the first line is another one: `.venv\Scripts\Activate.ps1` in PowerShell, `source .venv/Scripts/activate` in Git Bash, `.venv\Scripts\activate.bat` in cmd. If it fails, stop there, since `pip` would install into another Python. If PowerShell says that running scripts is disabled on this system, type `Set-ExecutionPolicy -Scope Process RemoteSigned` first, which holds for that window alone.

```bash
source .venv/bin/activate
pip install -r requirements.txt
chartbook run
git add -A
git commit -m "Move to ChartBook 0.9"
```
:::

::::

If you call `data.sql()`, keep the extra in that line: `chartbook[sql]>=0.9.0`. `chartbook.lock` may not have changed, and a project with no dataframes and no dependencies has none.

With conda, the line for `chartbook` is in `environment.yml` or `requirements.txt`; with pixi, in `pixi.toml`. Change it there, bring the environment up to date as you do for any package, and build with it active.

**3. Bring the agent files up to date,** if the project has them. A project made by `chartbook init` has its own copy of the Claude skill:

```bash
chartbook install claude-skill --project
```

If you ran `chartbook install agents` there, run that again too. Then commit, and type `chartbook run` before the next `chartbook snapshot`, which asks for a build of the commit it is made from.

If the project reads a folder or a table from another pipeline, `chartbook run` writes `chartbook.lock` once more in a new form and says so. A folder has one hash in place of a list of its files, so git may show many deleted lines. No pin has moved.

### In CI

Add a line that installs the command, before the first `chartbook`:

```yaml
- run: pipx install chartbook-cli
```

GitHub's runners have pipx. Where the job installs uv first, `uv tool install chartbook-cli` works too.

### To keep everything in one environment

Install `chartbook-cli` in the project's environment where you had `chartbook`, and change the name in `pyproject.toml` or `requirements.txt`. It brings `chartbook` at the same version, and DuckDB, pyarrow, numpy and openpyxl as 0.8.0 did. pyarrow must now be 23.0.1 or newer, where 0.8.0 took 16: if your `requirements.txt` names an older one, raise it. It does not bring pandas: list that yourself.

An Arrow or Feather file built again with a newer pyarrow can have other bytes for the same rows, and `chartbook snapshot` then stops at the output lock. If the data is what you expect, type `chartbook lock outputs --update`. Parquet files are not affected.

If you later go back to `chartbook` alone, uninstalling the other one takes the `chartbook` command out of that environment. `uv sync --reinstall-package chartbook`, or `pip install --force-reinstall chartbook`, puts it back. To go back to 0.8.0, uninstall `chartbook-cli` first, then type `pip install chartbook==0.8.0`.

### If a CSV of `[tables.*]` has codes in it

A column that has a code such as `01001` or `912828E4` is text now, every cell of it, so `claims.get` and `tables.get` give `"48001"` where 0.8.0 gave the number 48001. No hash changes and no review has to be made again: both are of the file's own bytes.

### If a script reads `--json`

Every command has the flag now, and all of them answer in one form: what was printed before is under `result`, beside `ok` and `warnings`. `chartbook ls --json` has a list for each kind of asset, as `result.dataframes`. `chartbook ls claims` and `chartbook ls tables` list those of every pipeline in the catalog, after the project's own. A few keys have another name: the {doc}`changelog` lists them, and {doc}`reference/json` has the keys of every command.

### If you build sites with Sphinx or MkDocs

The extra belongs to the command now: `uv tool install "chartbook-cli[sphinx]"`, or `"chartbook-cli[mkdocs]"`. Name every extra you use in that one line, as in `"chartbook-cli[sphinx,databricks]"`: each install replaces the one before. Take `[sphinx]` out of the project's own line for `chartbook`: pip and uv only warn about it, and install no Sphinx.

`chartbook docs build` has no `--publish-dir` any more. It did nothing: take it out of a script. `chartbook publish --publish-dir` is the one that stages files.

### If you publish a site

Build it again with `chartbook docs build`, and publish that. In a site that 0.8.0 built, a Plotly chart has a button that sends the chart and its data to Plotly's servers when a reader clicks it. The first build over such a site asks before it replaces it: type `y`.

### If you work with others

Upgrade together. ChartBook 0.8.0 reads the new lockfile, but its `chartbook lock inputs --update` writes the long lists back and takes out the hashes of display files. A site or a catalog that 0.8.0 builds shows the reviews that `show_reviews = false` leaves out, and for a catalog it does not say so.

### If you use `cruft update`

ChartBook no longer brings cruft either. Install it once, as a tool:

```bash
uv tool install cruft
```

Without uv: `pipx install cruft`.

### If you have reviews from before 0.9.0

*0.9.2 changed the names of the scopes: see [To the newest 0.9](#to-the-newest-09).*

A `--scope definition` review now stands when the data is refreshed: the text of a number that the check holds to the data, `4.26%` in `[4.26%](#ten_year)`, is no longer part of a definition's hash ({doc}`guide/audit-a-result`). So the hash is new for every claim whose body cites a number, and for a table, a chart or another asset whose write-up cites one.

The reviews you have go on counting, with one exception. A review recorded before 0.9.0 is of the words and of the numbers its reviewer saw, and it counts while both are as they were. When a refresh moves one of those numbers and you type it again, the review is out of date, and its reviewer looks again. A `--scope definition` review recorded since stands through the refresh. If you review a dependency's claim while the snapshot you pin was made with 0.8.0, that review is of the numbers too.

It is the same for a review of your own asset, for one you keep of a dependency's claim and for one you adopt from its owner (`[policy.dependencies] reviews = "adopt"`), and a catalog says the same of each.

The exception is a review of the numbers of a model that has scores. That one no longer counts: see below.

ChartBook 0.9.0 and 0.9.1 called every older review of an asset that cites a number out of date, and printed lines to record them again under this one:

```text
10 reviews were recorded before 0.9.0, which leaves the checked numbers out of a definition's hash.
```

If you see it, type none of the lines under it. Take a newer version, which counts those reviews: `uv tool upgrade chartbook-cli`.

`chartbook.lock` holds as it is: no `content_hash` changed. A claim's or a table's new `spec_hash` is in it once you pin a snapshot that 0.9.0 or later made. `chartbook index diff` between a site built with 0.8.0 and one built since lists a chart, a dataframe or another asset whose write-up cites a number with a new `spec_hash`, though nothing of it changed. ChartBook 0.8.0 reads a review recorded with 0.9.0 as out of date, so upgrade together with those you share reviews with.

### Tags, units and reviews

- **Tags keep the capitals you write.** 0.8.0 changed `GDP` to `Gdp` and `repo` to `Repo`. If you wrote one tag in two ways, `chartbook run --check` names them. Write them one way, and commit. Build your catalog again: it then shows the tags of older snapshots as you wrote them too.
- **Two units of your own that differ only in capitals no longer match.** `MW` and `mW` were taken for one unit. If a check now stops on such a pair and they are one unit, write both the same way.
- **A review of a model is of its scores too, and those you have are out of date.** A review recorded with 0.8.0 names the model's file and says nothing of its scores (`metrics_path`), so nothing says which scores it approved. Of a model that has scores it no longer counts, and `chartbook audit` says why. Record one of how the model is made, `chartbook review add model/forecaster --scope method --verdict approved`, which a model scored again leaves standing.
- **A site made from `chartbook publish` shows its reviews,** with the reviewer's name and notes, as other sites do. To leave them out, write `show_reviews = false` under `[project]`.

### If you audit in CI, or record reviews

- **`chartbook audit` exits 1 where it prints `FAILED`.** Take `--check` off the line: it is refused, with these words. A job that ran `chartbook audit` with no option and went on after a failure now stops there.
- **`chartbook review add ASSET` needs a verdict:** `chartbook review add claim/peak --scope text --verdict approved`. The reviewer is the name git has for you, unless `--set reviewer=NAME` names another. A script that added reviews with `--set verdict=approved` works as before.
- **A `[[policy.reviews]]` rule counts approvals.** A review with no verdict, a rejection, or a verdict in a word of your own met a rule that named no verdict. If your reviews say `validated`, or nothing, either give them a verdict or name yours in the rule: `match = { verdict = "validated" }`. The finding names each review that was not counted.
- **Which verdicts are approvals is read from the whole verdict.** `approved in principle`, `checked and wrong` and `verified incorrect` were counted as approvals, and `Approved: all good` was not. An approval is a verdict that begins with a word of approval (`approved`, `accepted`, `passed`, `verified`, `confirmed`, `checked`, `replicated`, `reproduced`, `cleared`, `signed off`, `ok`, `lgtm`) and says nothing that negates or qualifies it. `Approved: all good` and `approved (second pass)` are approvals: what follows a colon, a dash or a comma, or stands in brackets, is a comment, and is read by the same rule. `approved in principle`, `approved pending the fix`, `Approved: but fix the unit`, `checked and wrong` and `approved - not the footnote` are none. In doubt, a verdict is no approval. If a rule of yours was met by a qualified approval, it is not met now: `chartbook audit` and `chartbook review ls` name each such verdict once, with the words that take it back. Record a plain `--verdict approved` once the reviewer does approve, or name the verdict in the rule: `match = { verdict = "approved in principle" }`.
- **A review's date has to be a date.** A review file with `reviewed_at = "yesterday"` is refused, and no review is counted until it is mended: write the day, `2026-12-01`, or a time with its zone, `2026-12-01T10:00:00Z`, or take the line out.
- **A review of an asset that is not there fails the audit.** Of an asset the project no longer declares, of one `chartbook.lock` does not pin from a dependency, or of one of a pipeline that is no dependency, the audit names the file: the review counts for nothing. Correct the name in the file, or take the entry out.
- **The audit's lines read differently.** A tick is for checks that pass and reviews that hold; `!` marks a review out of date and `·` what nobody reviewed, and each line says `numbers match` before the reviews. The fact-check workbook's column `Current Reviews` is `Reviews`, with the audit's words.

### If a check now fails

`chartbook run --check` and `chartbook audit` now fail what they passed over:

- **A number linked to a whole claim,** `[4.26%](cb:claim/curve)`. It looked checked and was held to nothing. The message lists the claim's keys and has the link to write, `[4.26%](cb:claim/curve#ten_year)`. If the number is a name and not a value, put words in the brackets.
- **A link written in HTML,** `<a href="cb:claim/curve#ten_year">4.26%</a>`, whose number is not the stored one, or whose address cannot be read. It is checked as the Markdown link is.
- **A link that cannot be read,** `[4.26%](cb:claims/curve#ten_year)`, in a note, a page, the README or a notebook. `chartbook run --check` failed it already; `chartbook audit` passed it.
- **A unit after a cited number that is not the stored one,** `[341.2](cb:claim/credit#hy) percent` for a stored 341.2 bps. The line has the words to write, or the link that converts the number.
- **An output that is older than its data.** The build changed the rows of a dataframe that the output names in `depends_on`, and did not write the output again, as when the script of a chart was renamed. `chartbook run` warns of it and `chartbook snapshot` refuses too. Delete the file if your build makes it, and type `chartbook run` ({ref}`more <older-than-its-data>`). It counts from your first build with 0.9.0.
- **A claim that names its file under `path`.** The file was read by nothing, and the check said OK. Write `data_path` for the claim's values, or `body_path` for its text.
- **A page that cannot be read:** a notebook cut short, or a note, a write-up or a README that is no UTF-8 text. Its links and numbers were checked by nothing. The line names the file and why.

`chartbook run` itself fails, and locks nothing, where the build leaves a dataframe that nobody can read: a parquet file cut short, a page of HTML saved as one, or a CSV that is empty, is not UTF-8 or is separated by semicolons. It said `Built`. The message has what the reader said of the file.

`chartbook lineage --check` exits 1 when the store has lost the display file of a table you pinned, such as its `.tex`. So does `chartbook lock --check` if the pinned file can still be put back; otherwise it warns. The line names the file and what brings it back. A lockfile that 0.8.0 wrote may not name the file, and then only `chartbook lineage --check` says so. If you have another build of the same commit, its file is read instead, and the read says so. `chartbook run` prints a warning and goes on, since the table's data is there.

`chartbook run --check`, `chartbook run` and `chartbook audit` fail on a `.tex` file that git tracks, that uses `\cbcheck`, `\cbval`, `\cbtable` or `\cbchart`, and that is neither in `[project] tex_files` nor read in by a file there: none of its numbers was checked. The message gives the `tex_files` line to write. Sections that your build puts together into a file the paper reads in are checked in that file, and need no change. An old draft stays out of it where git does not track it, or where it has no such macro ({doc}`guide/numbers-in-a-paper`).

If your settings name a catalog on a drive or a synced folder that is not there, `chartbook ls versions`, a read outside a project and a first read of a dependency stop and name it. They answered from the store of your settings. Mount the drive, or name another catalog with `chartbook config`.

`chartbook lock inputs` stops on an emptied `chartbook.toml` where `chartbook.lock` has pins. To let them go, write `[project]` in the file.

If you wrote a store plugin, `Store.listing` takes one more argument, `pipeline=None`.

The {doc}`changelog` has the rest.

## Upgrading to 0.8.0

ChartBook 0.8.0 locks what your project makes as well as what it reads, and gives every store an owner. Stores from 0.7 work as they are, and `chartbook.toml` keeps its format. Coming from 0.6 or earlier, do [Upgrading to 0.7.0](#upgrading-to-070) first.

### Once in each project

Install 0.8.0 in the project's environment (`uv add "chartbook==0.8.0"`, or `pip install "chartbook==0.8.0"`), build, and commit:

```bash
chartbook run
chartbook lock inputs
git add chartbook.lock chartbook.toml
git commit -m "Move to ChartBook 0.8"
chartbook snapshot
```

- `chartbook run` writes `chartbook.lock` in the new format, adds the hashes of your dataframes to it, and tells each store you read from that this project uses it.
- `chartbook lock inputs` moves no pin unless you say yes. If your `chartbook.toml` has a `requires_chartbook` line, it raises it, so that an older ChartBook says to upgrade and does not stumble on the lockfile.
- Everyone who works on the project needs 0.8.0 from then on, since 0.7 cannot read the new lockfile. If the `chartbook` you type is not the one in the project's environment (one installed with `uv tool`, say), upgrade both.

If a build takes hours, or the project has no build script, lock what is on disk instead of running it. This tells the stores too:

```bash
chartbook lock inputs
chartbook lock outputs --as-is
git add chartbook.lock chartbook.toml
git commit -m "Move to ChartBook 0.8"
chartbook snapshot --as-is
```

If you ran `chartbook install agents` in the project, run it again, so that your agent learns the new commands. A project made by `chartbook init` also has its own copy of the Claude skill: `chartbook install claude-skill --project` brings that one up to date. Commit what they change.

### Once for each store

After your projects have run once, take the stores that are yours:

```bash
chartbook store info
chartbook store own default
chartbook store gc
```

The first lists your stores, and who owns each. The second takes the one named `default`: use the name from the list. The third shows what can go, and asks. With only one store, `chartbook store own` needs no name. A store made before 0.8.0 has no owner, and `gc` skips it until someone takes it. Do not skip the first part: `gc` keeps what the store's notes say is in use, and a project that you have not moved to 0.8.0 may have no note yet.

`store own` may list old notes it could not change, because their projects are not on this computer or have no `chartbook.lock` there, and ask to remove them. Answer no if any of them may still be in use. Until they are removed, they keep their snapshots.

Everyone who uses a shared store should upgrade, and run their own projects once, before its owner's first gc. ChartBook 0.7 knows nothing of owners, and its `store gc` stops at the new notes: do not remove a note because it says so.

A mistake can be put back with `chartbook store gc --undo` for 30 days. See {ref}`clean-up-stores`.

### Commands that changed

Look for these in your scripts, CI and READMEs:

| Before | Now |
|---|---|
| `chartbook pin` | `chartbook lock inputs` |
| `chartbook pin --update` | `chartbook lock inputs --update` |
| `chartbook pin --check` | `chartbook lock --check` |
| `chartbook store gc --store NAME` | `chartbook store gc`: one gc for all your stores |
| `chartbook store gc --forget-missing`, `--forget-note` | `chartbook store forget EMAIL [PROJECT]` |

### What you may notice

- **CI that runs `chartbook run --frozen` fails until the outputs are locked.** Commit the new `chartbook.lock` first.
- **`chartbook snapshot` stops when your data no longer matches the lockfile.** If you meant the change, run `chartbook lock outputs`, commit `chartbook.lock`, and snapshot again. Newer rows alone are not a mismatch where the dataframe has a `date_col`.
- **A project that should not lock its outputs** sets `lock_outputs = false` under `[project]`, and runs `chartbook lock outputs --clear` if some are locked already.
- **`chartbook.plotting` is removed.** Projects that called `chartbook.plotting.line(...)` should generate `.html`, `.png`, `.svg`, or `.pdf` files directly with `plotly`, `matplotlib`, or any other plotting library and declare `path` (and optional `preview_path` for LaTeX) in `[charts.<name>]`.
- **ChartBook no longer brings `plotly`, `matplotlib`, `kaleido`, `fredapi` or `pandas-datareader` with it.** A project that imports one of them and does not list it stops with `ModuleNotFoundError` in a fresh environment: add it to the project's own `pyproject.toml` or `requirements.txt` (`uv add plotly`).

See {doc}`guide/depending-on-pipelines` for how output locks work, and {doc}`changelog` for everything else.

## Upgrading to 0.7.0

This part is for a project on 0.6 or earlier. When you are done, go on to [Upgrading to 0.8.0](#upgrading-to-080).

ChartBook 0.7.0 unifies the `chartbook.toml` manifest grammar across all asset kinds and adds claims, tables, LaTeX checking, and hash-bound reviews. Old manifest keys are refused with a clear message telling you what to write or to run `chartbook upgrade`.

### Upgrade a manifest with `chartbook upgrade`

Install 0.7.0 in the project's environment first (`uv add "chartbook==0.7.0"`, or `pip install "chartbook==0.7.0"`). Earlier versions have no `chartbook upgrade`.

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

### What changed in 0.7.0

- **`publish` replaces `publishable`:** All asset kinds (`dataframes`, `charts`, `tables`, `claims`, `models`, `notebooks`, `notes`, `files`) use `publish = true | false` and default to `true`.
- **`depends_on` replaces `dataframe`, `dataframes`, `inputs`, `trained_on`, and `derived_from`:** Dependencies on local or upstream assets use explicit kinds: `depends_on = ["dataframe/yields"]` or `depends_on = ["acme/rates:dataframe/yields"]`.
- **`mode = "results"` replaces `mode = "claims"`:** In `[dependencies]`, pin another pipeline's committed claims and tables with `mode = "results"`.
- **Reviews move to `./reviews/*.toml`:** If you used a pre-0.7.0 development build that wrote `./claims/reviews/*.toml`, move them with `git mv claims/reviews/*.toml reviews/` and re-record any review whose `definition_hash` was replaced by `spec_hash`.
- **Stores:** Stores from 0.6 work unchanged. A store from 0.5 must be moved once, or `chartbook snapshot` stops: when everyone who uses it has upgraded, type `chartbook store migrate --dry-run` and then `chartbook store migrate`, on one computer. See {doc}`changelog` for the full list of changes.
