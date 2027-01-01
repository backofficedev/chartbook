# Roadmap

What ChartBook does now, what is an early experiment, and what may come next. Nothing below the first
section is a promise; it is where the work is pointed.

## Now: catalogs of snapshots across several stores

ChartBook is meant to be useful on one laptop with nothing but `uv tool install chartbook-cli`:

- A pipeline documents its charts, dataframes, notebooks and models in `chartbook.toml`, and
  `chartbook docs build` makes a site of them.
- A catalog lists stores in `catalog.toml` and renders hubs over every pipeline and snapshot in them. New snapshots follow catalog routing; reads search every store.
- One pipeline reads another's data by name, from a **snapshot** in the **store**, pinned in its
  lockfile, so that what it read is recorded and can be read again
  ({doc}`guide/depending-on-pipelines`).

Several machines share by sharing the store: point each one at the same folder, on a network drive
or in a synced folder such as Google Drive, Dropbox or OneDrive (`CHARTBOOK_STORE`, or `[store] url`
in the settings; see {doc}`reference/configuration`).

The work now is to make this smooth from end to end, for one person on one machine first.

## 0.3.0

0.3.0 carries out {design}`plan-0.3.0`. At its centre is a store a person can find their way
around: one folder for each pipeline, which can be sent to someone else and added to their store,
by hand or with `chartbook store export` and `store import`. Inside it, each snapshot has a folder
holding the pipeline's files under their own names, and each file is kept once, however many
snapshots hold it, so a dataset that grows by a file a year no longer stores a full copy each time.
With it come files that are not tables, tables stored as CSV, JSON lines or Arrow IPC, more for
datasets of many files, and a clear message about long paths on Windows. A store made by 0.2 is
moved to it once with `chartbook store migrate` (the {doc}`changelog`, "Read this first").

## 0.4.0

0.4.0 carries out {design}`plan-0.4.0`. A catalog becomes a list of stores, and nothing else:
every pipeline with a snapshot in any of them, every version of each rendered from the store alone,
with the data dictionary as it was then and what changed between versions, and a page for the
stores themselves. A machine may have several stores, one Drive folder per collaborator, say, with
each pipeline's new snapshots routed to the stores that should hold it, and a dependency may name a
public store by URL so that a stranger who clones a downstream repository can fetch what its
lockfile pins. Working folders leave the catalog; a `chartbook.links.toml` beside a pipeline's
manifest is how two pipelines are worked on at once. `chartbook build` goes: `chartbook run` runs
the build script, `chartbook docs build` renders the site.

## 0.5.0: data reads

0.5.0 carries out {design}`plan-data-reads` (proposed 2026-10-31, released 2026-11-02). A version of a dataset whose files are kept
in several snapshot folders is read from where they sit: no gathered copy on each machine, so
nothing under `~/.chartbook` grows with every catalog build. The catalog renders a version from
its snapshot's index and documents alone, reading no data. `data.path` writes your own outputs
and gives one path, `data.load` and `data.sql` read anyone's data in any shape, and `data.files`
lists the files for a build tool. The store says in plain words which snapshot folders stand
alone and which share files, and `store gc` is the one way to remove them. The guide is
rewritten around what a person is trying to do.

## 0.6.0: pins a rebuild can meet, and fewer commands to know

Released 2026-11-30. Two things. Where no store is shared, each person builds the pipelines they
depend on themselves, and what they build now meets a pin: a lockfile holds dataframes and models
only, and a dataframe is pinned by its rows as well as its file ({design}`pins-and-rebuilds`). And
the commands are fewer to learn: `chartbook run` builds and checks what it built; `chartbook
snapshot` puts the build in your store, for other pipelines; `chartbook pin --update` (now
`chartbook lock inputs --update`) takes newer data; `chartbook catalog open` shows it all ({design}`one-command`).

A store in a bucket is withdrawn in this version. 0.6.0 lays a store out anew (complete snapshots
and increments), and a bucket has not been brought to that layout: a command that meets one stops
and says so, and says to use a store in a folder. The bucket is as it was, and 0.5 still reads and
writes it.

## 0.7.0: React sites, units, `cb:` links, claims and tables

Released 2026-12-21, from {design}`plan-0.7.0`. A site is the React site unless your settings say
otherwise, and Sphinx is an extra (`chartbook-cli[sphinx]` from 0.9.0 on). The rest is about numbers and
who checked them:

- **Gradual dimensional units ({design}`units-and-types`):** optional unit and bound declarations
  shared across `[dataframes.x.series.*]` and `[claims.*]` (`decimal`/`pct`/`bps`, scaled
  currencies like `USD:M`/`USD:B`, per-period units without silent compounding), giving exact
  dimensional checks without FRED-vs-CRSP unit errors.
- **Universal `cb:` cross-linking ({design}`cross-links`):** writer-agnostic `[label](cb:<ref>)`
  Markdown links across claim bodies, `[notes]`, `docs_src/site/*.md`, asset write-ups, and
  notebook Markdown cells, validated by `chartbook run --check` and generating automatic **"Cited by"**
  backlinks on every asset page.
- **First-class Claims & `mode = "results"` ({design}`claims`):** git-committed plain-text TOML with co-located `{ value / values, unit }` typing, inline prose number
  checking, the `chartbook.claims` Python/CLI front door (leaving LaTeX `tabular` formatting to
  user scripts), `\cbcheck` `.tex` prose checking, automatic claim pinning in `chartbook.lock`,
  lightweight `mode = "results"` git dependencies (zero Parquet store or upstream build required),
  and version-to-version claim diffs on catalog sites.
- **Append-only reviews, verifiers & Layer 1 audit ({design}`reviews-and-audit`):** free-form,
  hash-bound `[[review]]` logs (`definition` vs. `value` scope) across all asset kinds for repeated
  human and AI-agent reviews, `verified_by` test/proof hooks, deterministic `chartbook claims audit`
  pedigree/open-hole/shared-source/blast-radius reporting, `[policy.reviews]` gates, and the
  opt-in `chartbook.auditors` plugin seam.
- **Tables, live notes and one grammar ({design}`tables-and-unified-grammar-0.7.0`):** a
  `[tables.*]` asset in three tiers, `.tex` tables drawn with no TeX installed, `\cbcheck` read
  as regression packages write numbers, `![caption](cb:...)` live embeds, `chartbook export tex`,
  top-level `chartbook audit`, and `depends_on`, `publish` and `[project] includes` on every kind.

## 0.8.0: output locks and unified `chartbook lock`

`chartbook.lock` moves to `chartbook/lock/v4` with separate `inputs` (upstream dependency snapshots)
and `outputs` (canonical row-period and content hashes of a pipeline's own dataframes, verifiable
directly on disk without a shared store). `chartbook lock` replaces `chartbook pin` with
`chartbook lock inputs`, `chartbook lock outputs`, and `chartbook lock --check`
({design}`output-locks`).

A store has an owner, and its notes say who uses it, which project and when last. One
`chartbook store gc` looks at every store in the catalog and asks once, and moves things only out of
the stores you own ({design}`store-owners-and-gc`).

## Next: ideas, each with the question that holds it

None of these is promised. Each says what it would do, why it would help, and what has to be
decided or found out first. They are roughly in order of how soon they could start.

### Build the pipelines you are missing, for you

- **Today:** `chartbook run` in a pipeline that reads another pipeline your store does not have
  stops with a list: which pipelines to build, in order, and the commands for each (`git clone`,
  `git checkout`, `chartbook run --snapshot`). You type them.
- **The idea:** `chartbook run` does it itself. It clones each missing pipeline into a folder of
  ChartBook's own, shows you its repository, asks whether you trust it, and builds it there.
- **Why:** a new collaborator could clone one project and run one command, without a shared store.
- **The open question: secrets and packages.** A pipeline often needs API keys or passwords (a
  `.env` file). The plan is one place for each pipeline's secrets, `~/.chartbook/envs/<pipeline>/`,
  checked against the pipeline's `.env.example` so that a missing one is named. Not settled: what
  happens when a pipeline renames a variable between versions, and how to build a pipeline whose
  packages differ from yours (easy when it brings its own environment, as `uv run doit` does;
  hard when it assumes yours). Design: {design}`one-command`, "Later".

### Share snapshots with a shorter command

- **Today:** a snapshot goes into your own store, where no one else sees it. To put a pipeline's
  snapshots in a store your team shares, you type `chartbook store move PIPELINE --to NAME --keep`
  once. New snapshots of it go there from then on.
- **The idea:** one command with nothing to remember, which asks which shared store.
- **The open question:** its name. `chartbook publish` already copies the files a pipeline may show
  into a folder.

### Prove a snapshot came from the commit alone: `chartbook run --clean`

- **Today:** `chartbook run` trusts your build tool (doit, make) about what is out of date. If you
  edited a built file by hand and the tool does not rebuild it, the next snapshot holds your edit
  and nothing says so.
- **The idea:** `chartbook run --clean` builds the commit in a fresh copy of the repository, as
  someone who depends on you would.
- **Why:** certainty that a snapshot is exactly what the code at that commit makes.
- **The open question:** cost. A clean build of a large pipeline can take hours. A cheaper first
  step: `chartbook run` names files that changed since the last build without being rebuilt.

### Stores in a cloud bucket (S3), again

- **Today:** a store is a folder: on your disk, on a network drive, or in a synced folder such as
  Google Drive or Dropbox, which is how a team shares one. 0.5 could also keep a store in an S3
  bucket; 0.6 changed how a store is laid out (complete snapshots and increments) and the bucket
  was not brought along, so it is switched off for now.
- **The idea:** bring buckets to the 0.6 layout, with a command that moves an existing bucket.
- **Why:** teams that already keep data in S3.
- **The open question:** none technical; it waited because a store in a shared folder already works
  for one person or a small team.

### SQL warehouses (Databricks, Snowflake, Postgres, BigQuery) — coming soon

- **Today:** DuckDB sources are supported and tested. SQL warehouse backends are untested and not yet enabled in the documentation.
- **The idea:** Adapters for Databricks, Snowflake, Postgres, and BigQuery behind `chartbook.backends`, plus version-based pinning (e.g., Delta table versions or Snowflake time travel) instead of copying rows when retention guarantees hold.
- **The open question:** Whether warehouse time-travel retention (for example, Databricks' 7-day default or Snowflake's 1-day default) stays readable for pinned snapshots, or whether pins should copy rows into the store. Which warehouse comes first depends on what people using ChartBook have; the plugin interface is meant to settle after two warehouses are built.

### A database as the store

- **The idea:** for an organization that keeps everything in one warehouse, snapshots kept as tables
  there rather than as files in a folder.
- **The open question:** how such a store would be laid out ({design}`stores-and-backends` leaves it
  open). Nobody has asked for it yet.

### An MCP server

- **The idea:** a small server an AI assistant (Claude and others) connects to, to browse a catalog
  and read what it describes.
- **Today:** an agent does this through the command line (`chartbook ls --json`,
  `chartbook get-docs`), taught by `chartbook install agents`, and every catalog site publishes an
  `llms.txt`. An MCP server would serve assistants that cannot run commands.

### A build command that names its commit

- **Today:** the list of missing pipelines (above) gives each one's commands on separate lines:
  `git checkout <commit>`, then `chartbook run --snapshot`. Typed one at a time, a failed checkout is seen. If
  someone pastes all the lines at once and the checkout fails, the build still runs, on whatever
  commit the folder was on. Pins protect the reads, since a pin only accepts the same data.
- **The idea:** `chartbook run --snapshot --commit 7802799a41c2`, refused unless the folder is on that
  commit, so that each line is safe on its own.
- **The open question:** whether it is needed. It waits until a list is meant to be pasted whole (by
  a class, say) or someone actually builds the wrong commit this way.

### Without git

- **Today:** ChartBook asks git a lot: which commit a snapshot is of, whether everything is
  committed, what a file was at a commit, where the repository lives.
- **The idea:** work with any version control, or none.
- **The open question:** what a snapshot is labelled with when there is no commit. A first step is
  in already: the note `chartbook run` leaves of what it built is plain hashes in ChartBook's own
  folder, and asks git only which files are source.

## Charts written as text: what comes next

A chart can be a few lines of `chartbook.toml` ({ref}`config-text-charts`). What it cannot do yet:

- Points of the Plotly charts that scripts draw, more than one dataframe in a chart, and the formatting rules of a journal or an office.
- The polars code of a formula. The words are polars' already, and ChartBook works the numbers out itself ({doc}`reference/chart-formulas`). First a command that prints the polars code which gives the same numbers, missing months and all, to check or to put into a script. Then perhaps a line that takes a polars expression as it is. That would run code out of `chartbook.toml`, so it needs the trust that a build script needs, and its unit would have to be said.
- A line at a level, such as a target of 2 percent, a lead, and picks in different units out of one table ({doc}`reference/chart-formulas`).

Known, and left for now:

- A snapshot made before 0.9.3, of a script's chart with a `y`, a `y2` or a `data` of the author's own, has no site in the catalog: the fields are now read as a chart's text, and a snapshot cannot be edited.
- For a project of such charts alone, `chartbook run --upstream` without trust asks for trust to run its script, and `chartbook run` there says that its `build` script was not run. It has no script.
- Once a project has such a chart, a review of any asset there asks for 0.9.3, and the message gives the review as the reason. The reason is the charts.

Joins, and filters other than `pick`, stay out: they are for the build. So is the style of a single chart: a project has one for all of them ({ref}`config-chart-style`).

## Checks to add

These would find more of the bugs ChartBook has had, before a person does. {doc}`contributing` lists the
checks that are made already.

- The type checker on more kinds. CI holds "possibly unbound" at none (`[tool.ty.rules]`). "`None` used as a value" would have
  found about ten past bugs, and says some 700 things of today's code, with no bug among the ten read: most are of a
  dictionary read from a file. Typing what `chartbook.toml` and `chartbook.lock` hold would make it worth asking.
- The handlers in `_PASS_OVER_A_STORE` (`tests/test_source_rules.py`) pass over a store that is away and do not say why. Each
  needs a look: say why, or raise.
- A test that runs commands in a random order against a store, and compares it with a simple model of what it should hold.
- Two commands that answer one question, asked together. Numbers and reviews have such a test; versions, dates and "what
  changed" have none, and most errors of this kind were found by a person who read two screens.
- What a command that writes says it did, held to what it did: "locked 3", "2 snapshots moved". Nothing compares them.
- A test that says `"some words" not in said` passes for ever once the words are changed. Some 50 lines quote words that nothing
  says today; most are old mistakes that must not come back, and no rule tells them from the others.
- An HTML output of a notebook that links a number to a claim is not read by `chartbook run --check`.
- A number linked in the title of a page leads astray in the list of pages of a Sphinx site.
- A sentence that says what another command will do ("the next snapshot asks for it") is held by nothing. A line to type is typed; a promise
  is not.

## Smaller things, noted so they are not lost

Found while 0.9.2 was made:

- A script that is started from another folder (`python ../rates/src/pull.py`, or a scheduled job) gets the `.env` of its own
  project, and `BASE_DIR` and `DATA_DIR` still follow the folder it was started in. They could follow the script too. That
  changes where such a script writes its data, so it needs a decision first.
- Of reviews, left out of 0.9.2 on purpose: the roles and the reviewers of a project declared in `chartbook.toml`, so that a
  role nobody has is a typo; a rule for the assets with a tag; the list of what is left for one document alone; and a sign-off
  that says which lines of the document changed. A sign-off does not notice new numbers in a table or chart that the document
  draws, which their method makes.
- Of reviews, smaller: on macOS, a path of code in another letter case than the file's is found there and not on Linux. Where a file
  listed in `[project] includes` names code that is not there, the message names `chartbook.toml`. A chart or a notebook of a
  dependency that is read from a folder or a store is not in `chartbook.lock`, so it is reviewed in its own project and adopted,
  and cannot be reviewed from here.
- Two people who review the same claims in two clones always get a conflict in git, since both add at the end of one file. One file
  per reviewer, or another layout, should be weighed.
- An agent in a real terminal is recorded as a person. Variables such as `CLAUDECODE` could be looked at.
- A model that is trained again and comes out with the same bytes is called out of date for ever.
- A dependency's claim that changed says "its text changed", and not what was what.
- `chartbook review ls` shows ten of a group, and only `--json` has the rest.
- A `[files.x]` paper in `tex_files` keeps its sign-off when a number in it, a `\cbcheck`, goes wrong. The audit still fails on the number.
- A git pin that moves while its content is the same does not say `moved to`.
- A review of a whole dependency that is out of date is not in `chartbook review ls`.
- On the pages of one snapshot, a badge follows the rules for reviews that the project had at that commit, and not those of a catalog.
- On a site made with Sphinx or MkDocs, a link to a table's cell opens the table's page and not the cell, math in a claim is shown as
  `$x^2$` in a catalog, and a README's link to a file of the repository leads nowhere. With Sphinx, a wide table in a note makes the
  page wider than a phone.
- On a React site, Back from a claim opens the first page of a long list, and a page that is opened by a link is not announced to a
  screen reader.
- An interactive chart with a legend beside it is squeezed on a phone: the plot gets a strip of the width. The page could put the legend
  below where the window is narrow.
- A list of claims that a count opened (`3 not approved`) is whole again after Back from one of them: the filter is not in the address.
- A name of a table that code puts together (`"rates:" + name`) is not seen by `chartbook lock --check`, which says OK of a table with
  no pin. The build stops at it.
- `chartbook audit` goes by ChartBook's default rules, and does not say so, where the catalog that the settings name is away.
- In a column of numbers, whole ones get a comma and others do not: `12,345` and `13579.5`.
- `chartbook store export ID --latest` in the sharing guide needs `--store` for a project in two stores.
- "The commit is not pushed" is said of a commit that came from the remote.
- A claim could point at a view of a chart, a table or a dataset, as it points at a number.
- `chartbook run --snapshot` builds before it finds that its store is away. It could say so before.
- A results file taken back with git (`git checkout claims`) after a build is not made again: `doit` looks at what a step reads, and
  not at what its output holds. The run, the audit and the snapshot then agree on the numbers of before. Delete such a file instead,
  and the next run makes it. ChartBook could notice that a claim's file is not the one the last build left.
- "Why is this number not last month's" has an answer, `chartbook index diff`, that needs the paths of two files in the store. It could
  take two commits from `chartbook ls versions`.
- `chartbook restore` ends with 0 in a shallow clone where it put nothing back.
- A checkout that may not be written to gives a bare `Permission denied` from `docs build`, `publish` and `export tex`.
- A rejected note, chart or dependency's asset that no claim rests on is in `chartbook review ls`, and not in `chartbook audit`.
- `chartbook run` still offers `chartbook snapshot` where this commit has its snapshot already.
- The audit of a project that pins many claims reads each one's files: 150 claims take a second, where 0.9.1 took 0.6.

Found by three reviews of all that changed since 0.9.0, on 2026-12-31:

- `chartbook lock inputs --update` says that a claim or a table changed (`0918be2 -> 4e1ade3`), and not how, as it does for a
  dataframe's unit. `chartbook index diff` has the words. A key that a paper cites and that is gone could hold the pin, as a whole
  claim that is gone does.
- `[$8.1 billion](…)` could be read as it is. It is refused by the grammar, which now says what to write.
- A minus typed before a link, `−[0.31%](…)`, is not read.
- With a `path` dependency, `chartbook run` looks for the name of a claim in the other project's folder as it is now, and not at
  the pin. A claim renamed there stops a project that has not moved. And after `path` is replaced by `{}`, as advised, the audit
  fails until `chartbook lock inputs --update` is typed, which nothing says.
- `chartbook add`, `chartbook path` and `data.load` outside a project take an older snapshot where the store that has the newest is
  away. They warn that the store is away, and not that there may be a newer version, as `chartbook restore` does.
- In a fresh clone with a git dependency whose data is not in git, `run --frozen` and `lock inputs` name each other. `chartbook run`
  is what works.
- With only read-only stores, `chartbook run` builds a git dependency before it says that a store of your own is needed.
- `chartbook store move` could say which of the snapshots it moves were made by somebody else.
- For `[$80.50](…)` and a stored `USD/bbl`, and for `[2.4M](…)` and a count, the message does not give the form that passes.

Found by opening the pages of sites in a browser, on 2026-12-27:

- On a Sphinx or an MkDocs site, a README's link to a file of the repository (`[licence](LICENSE)`) goes nowhere. A React
  site has the file. Such a link could go to the file's page on GitHub, at the commit the site was built from, in every writer.
- A catalog built with Sphinx or MkDocs does not show a table that is a Markdown file; a React one does.
- An MkDocs site shows a formula as it is written, `$a_1$`: it draws none.

Found by a review of 0.8.0:

- A snapshot that a store no longer has can be built again from its commit, and then has today's
  date. It is then the newest of its pipeline: `chartbook lock inputs --update` moves other
  projects back to it, and `store gc` can take the version that was newest before. A build of a
  commit that a newer snapshot's commit follows should not count as the newest.
- Two builds of one Sphinx or MkDocs site at once share their working folders, and one can fail or
  leave pages out.
- Where a pinned snapshot is in the trash of a store that is yours, a run says how to build it
  again, and not that `chartbook store gc --undo` brings it back.
- `chartbook store gc --undo` can refuse for 15 minutes after a gc was killed outright.
- With no terminal, `chartbook lock outputs` keeps a lock that differs and exits 0. A script has to use
  `chartbook lock --check` to be told. `chartbook lock inputs` keeps a pin whose pipeline has a newer
  snapshot, says so and exits 0, and `lock --check` does not mention it.
- The template's `src/settings.py` reads a `.env` in any folder above the project too, where `chartbook.env.get` reads the
  project's own and no other.
- Git LFS files are not fetched for a `git` dependency. They are refused, by name.
- `chartbook run` does not stop for a `keep = true` chart whose `preview_path` alone is missing, as it does for a
  table's picture, though `chartbook restore` puts it back. `lock_output = true` on a chart locks the chart, not its preview.
- A column's write-up (`[dataframes.x.series.y] docs`) is not looked through by `chartbook publish` or `run --check`:
  a link there to a private asset is staged with its name. A public note that links to one leaves its name in a catalog's `site.js`.
- A MkDocs site does not draw `$$` maths. A note with no text is on no Sphinx menu.
- A chart whose ending no site can show (`.eps`, `.xlsx`) passes `chartbook run --check`.

About one project in two stores, one of them only read:

- **A store that is in the catalog already, is not marked `read_only`, and cannot be written to.** A snapshot sent there
  fails with what the system says of a file. It should be passed over as a marked one is, with the same offer to open a store.
- **A command that marks a listed store read-only,** and one that takes the mark off. Today you edit `catalog.toml`, or take the
  store out and add it again.

Found by reviews and by the first runs on Windows, and left for a later version:

- The React writer ({design}`react-writer`) has no HTML per page for a reader without JavaScript.
  A site built again by a newer shell keeps the older shell's scripts in `assets/` (named by their
  hash, so unused, not harmful), and a site that was Sphinx's keeps Sphinx's pages beside it.
- After a run at a pinned commit, the `chartbook.lock` it wrote can stop the next `git checkout` in
  the same clone, where that commit has no lockfile and the next one has.
- Two lists of what is not in your store cannot be followed to their end: a pipeline that is built
  already and another wanted at an older commit, in one repository read by `path`; and a pinned
  `path` folder that is in no git repository.
- The tests that type a list's lines type them in a POSIX shell. On Windows they were typed by
  hand, into Windows PowerShell, `cmd.exe` and Git Bash.
- On Windows the `cruft link` line that `chartbook init` prints holds JSON, which no one way of
  quoting gives to `cmd.exe` and PowerShell alike.
- On Windows the closing line of a run names a pipeline on a connected drive letter by its network
  folder (`\\server\…`), where the letter was typed.
- A pipeline that another one depends on, in a network folder with no drive letter, is refused
  when its build is reached, and not before the run starts.
- In a network folder that git does not trust, a clone that is beside the pipeline is not taken
  for one, and the list of what is not in your store says to clone it again under another name.
  A clone the list has made there is such a folder too: its own build says the command that
  makes git trust it, and a list made again before that is typed says to clone once more.
- `chartbook init` from a source checkout of ChartBook that is on a network share names the
  checkout's own path in its `safe.directory` command, and not the form git writes for a share.
- Kept outputs: two outputs that swap names are restored swapped; a subfolder of a kept folder
  that is a link is left out and nothing says so; an older commit's snapshot that is made later
  counts as the newest; a kept output that is an empty file is built again, where only a missing
  one stops.
- The Sphinx and MkDocs sites show neither how an asset's reviews stand nor "Used by"; the React
  site shows both.
- `chartbook ls` in a project lists the project's own assets only once it has a snapshot.
- A snapshot holds no list of what the paper cites, so the owner of an upstream claim cannot see
  that a paper cites it.
- `chartbook lineage` prints a gap and exits 0; `chartbook audit` exits 1 for one.
- Search: a link's address is searched in two forms by the site and by the command; an excerpt
  can show a raw `<a href>`; the command's excerpt keeps Markdown marks that the site removes.
- An upstream table that nobody reviewed is passed over by the whole audit, where an upstream
  claim is named.
- On Windows a run hashes each source file that git tracks three times.
- A test that builds a catalog and reads a snapshot's site needs the fixture
  `shell_in_other_processes`; a test without it passes only where a site shell is built.
- Past editions of a paper that stay in git with their `\cbcheck` citations fail
  `chartbook run --check`: they are not in `tex_files`, and listed there their numbers would be
  held to today's values. Until a project can name its finished papers, take their macros out or
  do not track them. With many such files, each line repeats the whole `tex_files` list.
- An `\input` that git ignores and no build writes (a `local.tex` of one's own) keeps the check
  from naming a paper that `tex_files` does not reach. After a run, what a paper reads is known.
- A paper in the same repository and outside the pipeline's folder is not mentioned, and
  `tex_files` refuses a path that leaves the folder.
- `chartbook claims unlinked` compares every typed number with every citation: 14 seconds for
  1,800 numbers and 3,800 citations.
- A dependency that a manifest names by a key of its own can be cited by the last part of its ID
  in LaTeX, and not in a note.
- `publish = false` holds a file back from every `[files]` entry that has it, and not from an entry
  of another kind (`[dataframes.x]`) with the same path. A site names the files of a published
  folder that are kept back, without their contents.
- `chartbook trust` typed in a folder inside a project trusts that folder, and not the project
  above it that `chartbook run` would build.
