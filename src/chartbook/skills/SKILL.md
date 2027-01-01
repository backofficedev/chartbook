---
name: chartbook
description: Help users work with ChartBook - package management for data science projects, with pipelines that declare their dataframes, charts and models, a lockfile, lineage and a catalog
metadata:
  chartbook-version: "0.9.2.dev0"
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

Seven commands cover most of what people do. The middle five are typed in a pipeline's folder, and `chartbook run` runs the script that `chartbook.toml` names as `build` under `[scripts]`. Reach for these first, and for the long list below only when one of these does not do it. Two of them are a person's: `chartbook init` asks its questions at a terminal, and `chartbook catalog open` opens a browser. As an agent, read the catalog with `chartbook ls --json` and `chartbook get-docs ID`, and build its site with `chartbook catalog build`:

| You type | It does |
|---|---|
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook run` | Builds this pipeline: locks inputs and outputs, runs its build script, and checks declared assets |
| `chartbook lock inputs` | Locks unlocked upstream dependencies in `chartbook.lock` (`--update` moves existing locks forward) |
| `chartbook lock outputs` | Updates or clears this pipeline's own output data hashes in `chartbook.lock` |
| `chartbook snapshot` | Puts that build in your store, labelled with its commit, where other pipelines read it and the catalog shows it. Commit first |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |

## Key CLI Commands

```bash
# A command of a project may be typed in any folder inside it: it finds the project above, and says which. --project-dir FOLDER is that folder and no other
chartbook init              # Scaffold new project from the cookiecutter template (--name NAME asks nothing). The author is git's user.name and user.email; with none, it is left out
chartbook init --git        # ...and git init + initial commit
chartbook init --github     # ...and create a private GitHub repo with gh, then push (--public to override)
chartbook docs build     # Render the HTML documentation website. Warns once of broken `cb:` links and still builds; `run --check` lists each
chartbook docs build --watch  # ...again on every file change (Ctrl-C to stop). It replaces what it wrote before and keeps other files in docs/; where it asks before it replaces a site, ask the person before you add -f
chartbook docs open         # Open project docs in default browser
# every build also writes docs/index.json: one record per pipeline, dataframe, column,
# chart, notebook and note, each with an ID (scope/pipeline:kind/name) and a content hash,
# and docs/llms.txt: one line per pipeline, dataframe, chart, model and files asset with its ID and a
# link to its page (a catalog's also links every version's own llms.txt). To find your way
# around a built site or catalog, read its llms.txt first
chartbook run --check       # CI gate, runs NOTHING: missing metadata, broken paths, dependencies that cannot be found, expiring licenses (--within DAYS, --policy CATALOG). An output that is not built is listed (`not built yet`) and is no problem.
# A number that the pages or the paper cite and that is not the stored one is listed as `file:line: ...`, in the same words by
# `run`, `run --check`, `claims check-tex` and `audit`. To bring a paper up to date after its data moved: `chartbook run --check --json`;
# each of result.problems with a `fault` has `file`, `line`, `position`, `cited` (the text as written) and `expected` (the stored value
# written the same way: `61 bps`, `4.37\%`, `March 31, 2026`). Put `expected` for `cited` at each place (from the right on a line),
# READ every sentence you changed (a slope that changed sign needs new words; ChartBook rewrites none), and run the check again.
# `expected` is null where no number would be right: `fault` and the message say why.
# `missing_unit`: the value has no unit. Read in the script that makes it whether it is a share or a percent, and store that with it, never by the text
# A unit typed right after the number is held to the stored one: `[341.2](#hy) percent`, `\cbcheck{341.2}{...}\%` and `\cbval{...}{hy}\%` fail for a
# stored 341.2 bps. Change the words, or ask for the unit: `[3.41](#hy?as=pct) percent`
# After `chartbook lock inputs --update` type `chartbook run`: until then `run --check` and `audit` fail, since the numbers are of the pins before
# `chart/x is older than its data`: a build changed the rows of a dataframe in its depends_on and did not write the chart again. `run --check`,
# `audit` and `snapshot` fail until it is written: delete the file and `chartbook run`, or add its script to the build. `--as-is` is no fix
# Right as it is? Take data it does not use out of its depends_on. `keep = true` (left while the data changes) is the person's to decide: ask
# No check reads a number typed without a link (in a title, a caption): `chartbook claims unlinked`, before you correct the linked ones and again
# after, lists those beside a cited value. One that `differs from` it is an old copy or another quantity: read its sentence, then correct and link it, or leave it
# A number is checked only where its link names a value: `[4.26%](#key)` in a claim's own body, `[4.26%](cb:claim/NAME#KEY)` in a note or
# notebook, `[4.26%](cb:PIPELINE:claim/NAME#KEY)` for a dependency's (in a claim's body too). A link that reads as one and is none fails,
# with the form to write: `[9.9%](year_ago)` (no #), `[9.9%](claim/growth#latest)` (no cb:), `[8.8%](#latest)` in a note,
# `[9.9%](cb:claim/growth)` (a whole claim, no #KEY). `<a href="cb:claim/NAME#KEY">4.26%</a>` is checked as the Markdown link is.
# A new claim: write its sentence with placeholders, `[0.0%](#key)` and `[January 1, 2000](#as_of)`; after the first `chartbook run`,
# `chartbook run --check` says the value to write for each. A round figure takes a tolerance: `[2,300](#jobs?tol=50)` for 2344.
# A page that cannot be read (a notebook cut short, a note that is no UTF-8 text) fails `run --check` and `audit`, and so does one that still has git's conflict marks from a merge.
chartbook trust             # Say this folder's pipeline is yours to build (at a terminal, the first `run` or `docs build` asks instead: y trusts, Enter stops; `docs build` also offers r, which renders without its code). Until then `docs` renders it as a store build (no query run, nothing read from outside the folder, a warning) and `run` REFUSES to run its script. A project `chartbook init` made is trusted already; CI trusts its checkout; CHARTBOOK_TRUST=all trusts every folder. A git worktree of a trusted folder is trusted with it, at the same level (a clone or a copy of the folder is not)
chartbook trust --render    # ...to render only: queries run and files it names are read, no build script
chartbook path dataframe/<name>  # Print the path chartbook.toml declares for a dataframe (the kind is always named)
chartbook path chart/<name> # ...for a chart (also notebook/<name>, note/<name>, model/<name>, file/<name>)
chartbook path file/<name> --files  # the asset's files, one per line, sorted: a folder's files, a glob's matches
chartbook path model/<name>@<version>  # a version of a model, in the store: by the start of its hash (@7f3a9c2e41b0) or by a label (@champion)
chartbook path <dep>:model/<name>@champion  # another pipeline's labelled version: the label as pinned in chartbook.lock; `chartbook lock inputs --update` moves it
chartbook path <pipeline>:dataframe/<name>  # another pipeline's asset: the pinned copy (needs [dependencies] + chartbook lock inputs)
chartbook publish           # Stage the files that may be shared into _output/to_be_published (or --publish-dir DIR); sends nothing. Stops where a declared file is not built, or a published page links to a `publish = false` asset (--allow-unpublished-links stages the words without the link)
chartbook create-data-glimpses  # Create data summary report
chartbook run --snapshot    # The build and `chartbook snapshot` in one command, for a script that MUST end with a snapshot: refuses BEFORE building if anything in its folder is uncommitted, exits 1 where no snapshot can be made, and records that the build ran in the same command. `--complete` keeps its snapshot complete
chartbook snapshot          # ASK the person before running it: it puts the build where others read it. In a pipeline OTHERS depend on, when a build is ready: copies its built assets to the store, labelled with the commit, which is what other pipelines read. `chartbook run` does NOT do this. Builds nothing: holds what is committed and what is on disk against the note the last `chartbook run` left (`these differ from what it was built from: …` means build again with `chartbook run`; `--as-is` takes the files as they are, and is for files a run did not build: ask the person before typing it; the snapshot then says why it would have been refused, in `ls versions` and on the site). Warns, and makes the snapshot all the same, where numbers cited in the pages or the paper are not the stored ones: `chartbook run --check` lists each; fix them, commit, and snapshot again. Refuses with anything uncommitted (chartbook.lock too), and unless its pins account for every dependency (run `chartbook lock inputs` first). The store keeps it complete (every file of it in its own folder) or, where little changed since an earlier one, as an increment (only the files that differ), and it says so: `2 of 5 files new, 409.6 KB (the rest is in the one made …)`. To whatever reads or pins it, it is a snapshot either way. `chartbook snapshot --complete` makes a complete one and prints its folder: use it only when a folder that stands by itself is asked for In a store others use too, it says when the commit is not pushed: they cannot check out its code until it is.
# A source this computer cannot pull (a Bloomberg Terminal, a licensed login, a key it lacks): never make up data, and never try a login again (a few failed
# ones can lock the person's account). Read the README and the build script BEFORE you run anything. Files of an earlier pull on disk: skip the pull the way
# the script offers (a variable such as SKIP_BLOOMBERG=1), then `chartbook run`: all the rest is built from them, and the snapshot needs no `--as-is`. No way
# offered: propose one (the pull runs only when asked to). Files not here: try `chartbook restore dataframe/NAME`; without them, lock and snapshot nothing.
# If the pull step's own code changed since the files were pulled, no command notices: say so, and ask before a snapshot.
# `--as-is` is for a build that cannot run here at all, where EVERY declared output is on disk (one that is not is left out of the snapshot) and THIS commit's
# code made it: ask the person, then `chartbook lock outputs --as-is`, commit chartbook.lock, `chartbook snapshot --as-is`.
# Each time, tell the person how old the pulled files are, and what is still to be pulled and where
chartbook restore           # The mirror of snapshot: puts this pipeline's assets back on disk from its snapshots. With no names, every asset marked `keep = true` that is missing; `chartbook restore dataframe/embeddings model/forecaster` puts those back, kept or not. Takes the newest version that passes `chartbook.lock` (newer rows pass), else the newest. Never writes over a file: after a switch of branches a kept file on disk is still the other branch's, `run` warns and `snapshot` refuses, so delete the files it names (a model's scores too), then restore. After a `git rebase` the branch's own version still comes back, and `store gc` keeps it; snapshot the branch again before someone clones it fresh. In a shallow clone (CI's `fetch-depth: 1`) type `git fetch --unshallow` first. Exits 0 on a first build with nothing to restore. Exits 1 where the store cannot say whether it has the asset: the folder that `CHARTBOOK_STORE`, the settings or the catalog names is not there (only for a new store, type the `mkdir` line it prints), is there and empty after this project's snapshots went there (a drive not mounted), or a snapshot with no record may hold it
chartbook lineage           # Every snapshot upstream of this pipeline, walked through the pins and checked by hash; --check for CI, --rehash to re-hash the bytes. One pipeline read at two versions with different data is said, with what brings them together, and fails nothing (`versions_apart` in --json; `chartbook audit` says it of each claim made from both). `chartbook snapshot --deep` refuses on an upstream gap
chartbook add acme/rates    # Declare a dependency by its ID ("acme/rates" = {} under [dependencies]) and pin its newest snapshot from the store: no folder of it, no clone; --as NAME, --commit C; a bare name (rates) writes the one stored ID ending in it, else nothing
chartbook lock               # Manage chartbook.lock (chartbook/lock/v4): separate `inputs` (upstream deps) and `outputs` (this pipeline's own dataframe hashes, verifiable with no store)
chartbook lock --check       # Write nothing. Exit 1 unless every input lock is met and every built output matches; an output not built or not locked yet is said, and is no failure (optional: --strict-dates, --strict-bytes)
chartbook lock inputs        # Freeze what [dependencies] have: each one's newest snapshot (never its folder); hashes and commit into chartbook.lock `inputs` (commit it); clones git dependencies
chartbook lock inputs --check       # Write nothing. Exit 1 unless chartbook.lock `inputs` is complete and every pin is met: its file is in the store, or (the store does not have the pinned snapshot: no shared store) a build of YOUR OWN of the pinned commit meets every pin of that dependency, a dataframe by the same rows up to the pin's last date ("read from your own build of 0db8051, made 2026-11-17 09:22 UTC"). When it says a pin is not in the store, it says how to build that dependency yourself: `git checkout <commit>` in its folder, then `chartbook run --snapshot`. For CI and a read-only shared store (`run --frozen` builds from the lockfile and leaves the store's note that keeps these pins from gc elsewhere)
chartbook index diff BEFORE AFTER  # What changed between two builds from their index.json (or site folders): data, pins, versions, labels, staleness. --exit-code
chartbook lock inputs --update [dep...]   # Move `inputs` locks forward to each dependency's newest snapshot (`lock inputs` alone asks at a terminal before it moves an existing lock, and elsewhere leaves it). Says of each dataframe "24 new rows, through 2026-11-11; earlier rows unchanged" or "earlier rows changed: the rows of … differ", and of a column "the unit of 'hy' was pct and is bps"; `chartbook snapshot` says the same beside the snapshot before it
chartbook lock outputs       # Record this pipeline's own declared file-backed dataframe hashes (`outputs` in chartbook.lock, matched by local (kind, name) for fork/ZIP safety, zero store access). Prompts if an existing output lock changed; --update (-y) accepts without prompting; --as-is locks files not built by `chartbook run`
chartbook lock outputs --update   # ASK the person first: it accepts changed data. Updates changed output hashes without prompting (also reports sample-extension drift via local `depends_on`)
chartbook lock outputs --clear    # Remove the `outputs` half of chartbook.lock (or the entries named) without touching `inputs`
chartbook lock outputs --check    # Verify outputs on disk against `chartbook.lock`; here a locked output that is not built exits 1 too (optional: --strict-dates, --strict-bytes)
# A git merge conflict in chartbook.lock: never edit it by hand. Take one side (git checkout --ours chartbook.lock, or --theirs), then chartbook lock inputs, chartbook run, chartbook lock outputs --update, git add chartbook.lock. Before that `git add`, `lock inputs` (and `run`) also takes the pins that only the other side moved, and says so; of a dependency that both moved it keeps this side's, names the other's commit and prints the lines that take that one: ask the person which. Until `lock inputs` has taken them, `lock --check` and `run --check` fail and name each (`other_side`). Where git merged it with no conflict and both sides had updated a dependency: chartbook run, chartbook lock outputs --update
chartbook run --no-output-lock    # Run build without auto-locking unlocked outputs (still verifies already-locked outputs, warning without failing)
chartbook run               # Build. Pin what has no pin, run this pipeline's [scripts] build, FAIL (exit 1) if the build did not write something chartbook.toml declares with a path, or the file of a DuckDB source in [sources], or left a dataframe that cannot be read as a table (cut short, HTML saved as parquet, a CSV that is not UTF-8). Makes NO snapshot, committed or not: its last lines say `Built <id>.` and `Commit, then put it in your catalog, where other projects can read it too:` with `chartbook snapshot` on the next line (`To put it in your catalog, ...` where nothing is left to commit; in a folder that is not in git: put it in git, commit, `chartbook run` once more, then snapshot) (nothing under --frozen). Where the build's code reads a pipeline that [dependencies] does not declare and the store has it, a run AT A TERMINAL asks `Add it to [dependencies] and build again? [Y/n]` (what `chartbook add` does); elsewhere the read's error stands, and you run `chartbook add <id>`. Where pipelines it reads are NOT IN THE STORE (a new machine, no shared store) it builds nothing and prints `Error: <id> cannot be built yet: N pipelines it reads are not in the store at <path>.`, then a numbered list in the order to build, each with the commands to paste, one per line and none entering a folder (`git clone …`, `git -C <folder> checkout <commit>`, `chartbook run --snapshot --project-dir <folder>`; a clone already beside the project is used where it is; one in this project's own repository is built in a `git worktree`), then `chartbook run --project-dir <here>`: type them one at a time, in order, or point CHARTBOOK_STORE at a shared store that has them. Never moves a pin. NEVER builds in a folder it depends on
chartbook run --frozen      # Pin nothing, fetch nothing, write nothing but the store's note for gc; build only if every pin is in the store and every output is locked, and exit 1 if one then differs (CI). Not with --snapshot
chartbook run <script>      # ...or another named script, e.g. `chartbook run test` (pins nothing)
chartbook run --force       # Also rebuild git dependencies (each is built once, in a clean copy); refreshes data they pull from outside
chartbook run --remake      # Build even though a `keep = true` asset is missing while the store has a version of it, or the store is not there. Without it, `run` STOPS before the build script and says `chartbook restore` or `--remake`. It stops too where a kept folder has lost some of its files, and names them: `chartbook restore` puts them back beside the others. To remake one on purpose: delete the file, then --remake
chartbook store ls [ID]     # Every snapshot in the store, each complete (its folder, under snapshots/, holds every file of its version, and can be read or copied as it is) or an increment (its folder, under increments/, holds the files that the complete one it builds on does not have), with what its folder holds. Remove snapshots with `store gc`, never by hand.
chartbook store info        # The catalog's stores: where each is, whose it is, how many snapshots it holds; with no catalog, or under CHARTBOOK_STORE, the one store in use and what set it (CHARTBOOK_STORE, your settings, the organization's, or the default); check it on each machine that shares a store (a synced folder, a shared disk)
chartbook store verify      # Re-hash everything in the store (~/.chartbook/store, `[store] url` in settings, or CHARTBOOK_STORE; a folder, never a bucket); exit 1 if an object changed
chartbook store gc          # Clear old snapshots out of the stores you own, into each store's trash for 30 days: looks at every store in the catalog, shows one screen, asks once (--dry-run, --yes, --verbose: who uses each). Kept: used by a project, newest of its pipeline, made in the last 7 days (--keep-days) or dated after today (a clock is wrong), named by a git branch, tag or model label (not with --aggressive), a version of a `keep = true` asset, needed by one that stays (--keep-lineage: everything upstream too). It goes by the notes that run, lock inputs and reads leave in a store (person's git email, project, last used), in every store; a store that cannot be reached stops it. --undo puts the last gc back, and exits 1 naming a pipeline that lacks files because they were moved to another store since
chartbook store own NAME    # Make a store yours (its owner is whoever made it): only the owner's gc, and only the owner's `store move`, take anything out
chartbook store forget EMAIL [PROJECT]  # Take a person's notes out of the stores you own, when they have moved on; the next gc can then move what only they used
chartbook store migrate     # Move a store of ChartBook 0.5 to this version's layout (snapshots/ and increments/), once, on one machine, after every machine that uses it has this ChartBook; --dry-run first: it says what is missing and how much is copied (a store made by 0.2 takes two runs)
chartbook store export ID --to DIR  # Write one pipeline's snapshots into DIR, laid out as a store, to send someone: complete ones under DIR/snapshots/<pipeline>/, one kept as an increment under DIR/increments/<pipeline>/; its last line says which folder to send (--latest: the newest alone, complete; --snapshot COMMIT[@MADE_AT])
chartbook store import DIR  # Copy the snapshots DIR holds (an export, or a pipeline's folder copied by hand) into this store, every file checked; nothing is copied twice or written over
chartbook config            # Configure default catalog path (interactive)
chartbook install agents                  # In a pipeline's folder: install THIS skill user-level AND write a ChartBook section into the project's AGENTS.md (between `<!-- chartbook:start … -->` and `<!-- chartbook:end -->`; run again after an upgrade to replace it; notes of the project's own go outside those lines, and a section somebody wrote in is replaced only at a yes or with -f, which you do not add on your own). Outside a project: the skill only
chartbook install claude-skill            # Install THIS skill user-level (~/.claude/skills/chartbook, or $CLAUDE_CONFIG_DIR); the front matter above names the ChartBook it is for
chartbook install claude-skill --project  # ...into ./.claude/skills/chartbook, to commit with a repo. A copy for an older ChartBook is replaced and said; any command at a terminal, and `chartbook run --check`, say when a copy is stale
chartbook catalog init      # Make ~/.chartbook/catalog.toml ahead of time; the first command that needs the catalog (ls once there is a snapshot, get-docs, catalog build, a snapshot) makes it over the machine's store, asking at a terminal; `store add` makes it without asking
chartbook catalog migrate   # Upgrade an old folder catalog, keeping a backup
chartbook store add team /path/to/shared/store --pipelines acme/rates
chartbook store remove team # Remove the definition; keep the files. With `store add` after it, starts a store again where its folder is empty (an empty folder counts as a drive that is not mounted)
chartbook store move acme/rates --to team --dry-run
chartbook ls stores
chartbook ls versions
chartbook link acme/rates ../rates # Local working-copy override; delete chartbook.links.toml to restore pins
chartbook catalog disable <id>   # Disable a pipeline (skip during builds)
chartbook catalog enable <id>    # Re-enable a disabled pipeline
chartbook catalog build       # Render the global catalog's site
chartbook catalog open           # Open the global catalog's site in the browser. AT A TERMINAL it first asks `The catalog's site is behind your stores: N snapshots are not in it yet. Build it before opening? [Y/n]` when the stores have moved on since the last build (or `has not been built yet`); Enter builds then opens. Off a terminal it opens the site as it is and says how far behind on stderr; run `chartbook catalog build` first in a script
chartbook ls                # List all pipelines, and every asset of each
chartbook ls pipelines      # List pipelines only
chartbook ls dataframes     # One kind, of every pipeline, as its newest snapshot has it. In a project its own come first, as chartbook.toml declares them now, by KIND/NAME and marked `this folder`
chartbook ls charts         # The same for each kind: chartbook ls notebooks, chartbook ls notes, chartbook ls models, chartbook ls files
chartbook ls claims         # Every pipeline's claims, to cite; this project's own first
# Every command takes --json, after the command: standard output is then one JSON document, {ok, result, warnings}, or {ok, error: {code, message, hint}, warnings} where it failed; what a command says on the way is on standard error; `ok` is true exactly where the exit code is 0, and nothing is asked
chartbook ls --json         # Every pipeline and asset: result.dataframes, result.charts, ... a list for each kind, each with id, kind, pipeline, name, description, commit, made_at; `ls dataframes --json` has the columns too
chartbook search <query>    # Search names, claims, columns, sources, series codes, maintainers and write-ups (--type, --pipeline, --tag)
chartbook claims show <ref>                  # Show a claim's prose body, values, depends_on, and hashes
chartbook claims get <ref>#<part> [--as U]   # Print a single #part value with optional dimensional unit conversion
chartbook claims write <name> --set k=v      # Atomically write a claim's TOML data_path (--from-json PATH)
chartbook claims check-tex [PATHS...]        # Verify \cbcheck{val}{ref} LaTeX citations (--appendix PATH). LaTeX source only: a Word file or
                                             # PDF is refused; a file with no \cbcheck answers "nothing was checked" (exit 1 when you named it,
                                             # 0 for tex_files); \cbchek and other near-miss macros fail
chartbook claims unlinked [PATHS...]         # List the numbers typed WITHOUT a link beside a cited value (a title that kept the old number after a refresh): each
                                             # `matches` or `differs from` the value stored now. A report, exit 0; --all lists every number with no link
# A git-tracked .tex file that uses \cbcheck or \cbval must be in [project] tex_files or be read in by one of them (\input): else
# `chartbook run --check`, `run` and `audit` fail with the tex_files line to write, since its numbers are not checked. Sections that a
# build puts together into a file the paper reads in are checked in that file, and need not be listed
chartbook claims audit [REF]                 # `chartbook audit` over claims alone (--impact REF, --run-verifiers, --auditor NAME, --policy PATH)
chartbook ls tables         # Every pipeline's tables; this project's own first (`no data`: a file to show, with no value to cite)
chartbook tables show <ref>                  # Show a table's tier, files, hashes, and values or rows
chartbook tables get <ref>#<part> [--as U]   # Print one cell (#row/column) or value (#group/value) of a table
chartbook tables write <name> --set k=v      # Atomically write a table's .toml or keyed .csv data (--from-json PATH)
chartbook audit [KIND/NAME]                  # Audit any asset (table/x, claim/y, ...) or every claim and table; exits 1 where it prints FAILED
                                             # `chartbook run` exits 0 beside reviews out of date or a review rule not met, and says so in one line after `Built` (`2 reviews are out of date, and 1 review rule is not met. To see what is to review:`, then `chartbook review ls`); `run --json` has reviews_out_of_date_count and review_rules_not_met_count in each of `ran`
chartbook audit --impact REF                 # What rests on REF: this project's assets and its paper's citations, then the assets of the catalog's other pipelines, by the newest snapshot of each (no newer, and no paper of theirs). Type it in the project that makes REF before changing it; outside any project, `--impact PIPELINE:KIND/NAME` answers from the catalog alone
chartbook export tex <out.tex>               # Write \cbval{claim/x}{part}, \cbtable{name}, \cbchart{name}, \cbfigure{name}, \cbnotes{name} macros for a paper (--relative-to DIR; --catalog-url URL --underline-links: each number links to the catalog, and is seen to; the paper needs \usepackage{hyperref}). URL begins with http:// or https://; for a folder, the refusal prints the lines that serve the site locally
chartbook review ls                          # What is left to review: typed numbers that are not the stored ones (first), what changed since it was approved, what a [[policy.reviews]] rule asks for, and what was rejected, with the reason. Who reviewed what is in `chartbook audit`
chartbook review add <asset> --scope method|text --verdict approved --set reviewer=NAME --set reviewer_type=ai  # Append a [[review]] entry under your own name (--set k=v, --set-toml k=lit, --file PATH; the date is now unless --set reviewed_at=2026-12-01)
                                             # method: how it is made (depends_on, units, bounds, tests, write-up, and the files `code = [...]` names). It holds through a data refresh, since the method makes the numbers
                                             # text: what is written, in a claim, a note or a file. It ends when a word or a typed number changes, and does not count while a typed number is not the stored one (an approval is refused then). A claim takes both: say which
                                             # Never record a review in a person's name: not with reviewer_type=human, not by writing in reviews/*.toml, and do not run `chartbook review add` with no asset, which a person answers. Away from a terminal a review with no reviewer named is refused, and so is one in the name git has; it is marked reviewer_type=ai unless you say another word
                                             # An approval begins with an approving word and has nothing that negates or qualifies it: `Approved: all good` is one, `approved in principle` and `checked and wrong` are none
                                             # one out of date says what was what (`it said “175,000” and says “142,000”`, `src/payrolls.py changed since`), here and on the sites. Reviews from before 0.9.2 (`definition`, `value`) are still read: record none again for the upgrade
chartbook get-docs <pipeline>                # A pipeline's README
chartbook get-docs <pipeline>:<dataframe>    # A dataframe's page: sources, license, rows, dates, write-up, columns and types
chartbook get-docs <pipeline>:chart/<name>   # Any other asset's page: name, ID, snapshot, write-up (a claim's values; a notebook's file), by the id `chartbook ls` prints
chartbook get-docs --pipeline <id> --model <name>  # ...or with keywords (--dataframe, --chart, --model, --file, --note)
chartbook data get-path --pipeline <id> --dataframe <id>   # Get parquet path
chartbook data get-docs --pipeline <id> --dataframe <id>   # Print the dataframe's page
chartbook data get-docs-path --pipeline <id> --dataframe <id>  # Get docs path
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

A simple line chart needs no script. Write it in `chartbook.toml`, and `chartbook run` draws it (HTML for the site, PDF for a paper):

```toml
[project]
sources_last = "Authors' analysis"      # ends the line of sources under every chart

[charts.yields]
name = "Treasury yields"                # the title, and the figure's caption in LaTeX
caption = "Daily, constant maturity."   # printed as "Note: ..."
data = "dataframe/treasury_yields"      # no depends_on, path or preview_path: ChartBook fills them in
y = ["dgs10", "dgs2"]                   # columns; or a row each: y.dgs10 = { label = "10-year" }
```

Line names and units come from `series.dgs10 = { name = "...", unit = "pct" }` on the dataframe; the `Sources:` line from the dataframe's `sources`. Cite a point by line and date: `[4.18%](cb:chart/yields#dgs10/2026-12-31)`, `\cbcheck{4.18}{chart/yields\#dgs10/2026-12-31}`. Read one with `chartbook charts get "chart/yields#dgs10/2026-12-31"`; `chartbook charts draw` draws the charts without a build. In LaTeX `\cbfigure{yields}` is the whole figure; `\cbchart` the picture, `\cbnotes` its note and sources. After the data change, `chartbook run` or `chartbook charts draw`: until then `run --check` fails. No formulas, second axis, bars or filters yet: make the column in the build, or draw with a script.

Every chart names its dataframes: `depends_on = ["dataframe/x"]` (`data` does it for a chart written as text), or `depends_on = []` for one drawn from no data. `chartbook run --check` fails without it.

For any other chart, generate it with your preferred library (`matplotlib`, `plotly`, `seaborn`, `ggplot2`, etc.) and declare `path` (`.html`, `.png`, `.jpg`, `.svg`, or `.pdf`) in `[charts.<name>]`. For `.html` charts, an optional `preview_path` (`.pdf`, `.png`, `.eps`, `.jpg`) enables `chartbook export tex` (`\cbchart`) in LaTeX. A Quarto or R Markdown report is a chart too: write it as ONE file (`embed-resources: true`, `self_contained: true`), since a catalog has only the declared file and not the folder beside it.

## Quick Start Configuration

```toml
[project]
name = "My Pipeline"
description = "Description"
maintainer = "Your Name"
# id = "myorg/my_pipeline"       # Optional: scoped ID (default derived from git remote + dirname)
requires_chartbook = ">=0.8.0"   # Optional: an older ChartBook stops and says how to upgrade (`chartbook init` writes it; `chartbook lock inputs` raises it with the lockfile)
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
