# Roadmap

What ChartBook does now, what is an early experiment, and what may come next. Nothing below the first
section is a promise; it is where the work is pointed.

## Now: catalogs of snapshots across several stores

ChartBook is meant to be useful on one laptop with nothing but `pip install chartbook`:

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
snapshot` puts the build in your store, for other pipelines; `chartbook pin --update` takes newer
data; `chartbook catalog open` shows it all ({design}`one-command`).

A store in a bucket is withdrawn in this version. 0.6.0 lays a store out anew (complete snapshots
and increments), and a bucket has not been brought to that layout: a command that meets one stops
and says so, and says to use a store in a folder. The bucket is as it was, and 0.5 still reads and
writes it.

## 0.7.0 (planned): React default, units, `cb:` links, claims, tables and one asset grammar

0.7.0 carries out {design}`plan-0.7.0` (design settled 2026-12-07), lumping everything since
0.6.0 into one release across five phased slices:

### 1. The React site by default, Sphinx as an extra (Slice 0)

- **Today:** a site is built with Sphinx unless the user's or the organization's settings say
  `[site] writer = "react"`, and `pip install chartbook` brings the whole Sphinx stack (Sphinx,
  pydata-sphinx-theme, sphinx-book-theme, myst-nb, ablog, sphinx_design and the rest).
- **The plan:** the default of the `[site] writer` setting becomes `"react"`, and Sphinx moves to
  an extra: `pip install "chartbook[sphinx]"`. The Sphinx site keeps working, with both of its
  themes (`[site] theme = "classic"` and `"report"`), for anyone who installs the extra and sets
  `[site] writer = "sphinx"`.
- **Why:** the React site already looks like the catalog and needs none of those packages. The
  gain is fewer packages that pin one another (pydata-sphinx-theme, sphinx-book-theme and Sphinx
  have to agree on versions) more than size: tried on 2026-12-04 with the Sphinx stack uninstalled,
  the install went from 714 MB to 636 MB and about 30 packages fewer, and a React site built.

The steps, in order:

1. **The Sphinx check runs only for the Sphinx writer.** `_check_sphinx_installed()` in `cli.py`
   runs before every docs build, whatever the writer, and is the only thing that stopped a React
   build without Sphinx. Ask it only when the writer is `sphinx`, and keep every Sphinx import
   inside the Sphinx path (`build_docs.py` imports docutils inside a function today). A test builds
   a React site with Sphinx made unimportable. This step can ship in any release.
2. **Check the fleet for what only Sphinx does.** Build each pipeline and catalog with
   `CHARTBOOK_SITE_WRITER=react` and list what is lost: `docs_src` pages written for Sphinx (MyST directives,
   `toctree`, cross-references), ablog posts, notebooks with outputs only Sphinx renders. Each is
   made to work in React or named in the release notes: a project that needs Sphinx is not the
   point of ChartBook, which indexes assets, and is pointed at a site tool of its own.

   **Done 2026-12-04.** Every pipeline with a current (v2) manifest built with React: 44 of 44 in
   the research repositories and 29 of 31 in the course ones (`hw2` and `hw3` fail with Sphinx
   too: notebooks missing). Nothing a manifest declares went missing. What React drew less than
   Sphinx was fixed in one change: a `{toctree}` in a page, `index_toc.md` (its page list and
   captions, which had become one tab per page), a bare `@word`, `{glue:text}`, an `align` with
   several `\tag`, an unknown `{ref}` or a bare `{doc}`, and a warning that names, by page and
   line, the Sphinx syntax it still does not draw. About 58 folders still have a v1 manifest and
   build with neither writer; that is unrelated to React.
3. **The extra and the new default, in one release (0.7.0).** Move the Sphinx packages to a
   `sphinx` extra (keeping `markdown-it-py`, `Jinja2`, and `pandas` in core), make `"react"` the
   default of `[site] writer`, and have a build with `[site] writer = "sphinx"` and no Sphinx stop
   with the command to install it. Settings that set a Sphinx theme without a writer stop with a
   message saying to add `writer = "sphinx"`. Changelog, the configuration reference, the
   installation page and the skill's `manifest_files.md` say so. The `[sphinx]` name was an old
   alias removed earlier; it comes back as a real extra.

To confirm before 0.7.0: that step 2 finds nothing that blocks, and that `chartbook init`'s
template and the examples build with React.

### 2. Dimensional units, universal `cb:` links, Claims, and reviews (Slices 1–4)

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
  Built on the 0.7.0 branch (2026-12-11).

## Experimental: Databricks

A dataframe can be a table or a query in a Databricks SQL warehouse
({doc}`guide/reading-a-warehouse`). It is an early experiment, more so than the rest of ChartBook: it
has been tested against a stand-in for the warehouse, not yet against a real workspace, and how it
works may change. It is here to make sure ChartBook can grow adapters for other warehouses: the
engine behind a source is a plugin (`chartbook.backends`), as a kind of store is
(`chartbook.stores`).

Reading works: `data.load()`, `data.sql()`, `data.ref()`, and the site's pages for such a dataframe.
What another pipeline cannot do yet is pin a Databricks table.

## Next: ideas, each with the question that holds it

None of these is promised. Each says what it would do, why it would help, and what has to be
decided or found out first. They are roughly in order of how soon they could start.

### Build the pipelines you are missing, for you

- **Today:** `chartbook run` in a pipeline that reads another pipeline your store does not have
  stops with a list: which pipelines to build, in order, and the commands for each (`git clone`,
  `chartbook run`, `chartbook snapshot`). You type them.
- **The idea:** `chartbook run` does it itself. It clones each missing pipeline into a folder of
  ChartBook's own, shows you its repository, asks whether you trust it, and builds it there.
- **Why:** a new collaborator could clone one project and run one command, without a shared store.
- **The open question: secrets and packages.** A pipeline often needs API keys or passwords (a
  `.env` file). The plan is one place for each pipeline's secrets, `~/.chartbook/envs/<pipeline>/`,
  checked against the pipeline's `.env.example` so that a missing one is named. Not settled: what
  happens when a pipeline renames a variable between versions, and how to build a pipeline whose
  packages differ from yours (easy when it brings its own environment, as `uv run doit` does;
  hard when it assumes yours). Design: {design}`one-command`, "Later".

### Share snapshots with one command: `chartbook publish`

- **Today:** a snapshot goes into your own store. To put a pipeline's snapshots in a store your team
  shares, you type `chartbook store move PIPELINE --to NAME --keep`.
- **The idea:** `chartbook publish` asks which shared store, moves the snapshots there, and keeps
  sending new ones there.
- **Why:** "published" would mean what it says. Making a snapshot puts it in your store, where no
  one else sees it.
- **The open question:** only the command's shape; nothing blocks it.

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

### Pin a Databricks table by its version number

- **Today:** ChartBook can read a table from a Databricks warehouse (experimental), but another
  pipeline cannot pin it.
- **The idea:** Databricks (Delta) tables keep numbered versions, so a pin could say "version 42"
  instead of copying the rows. This is built and reviewed (pull request 90) and held back.
- **The open question: does an old version stay readable?** Databricks keeps old versions' files
  for 7 days by default, and newer runtimes refuse to read older ones. If the 7 days count from when
  a version was written, a pin of a table nobody touched for a week breaks the next time Databricks
  tidies the table on its own. The way to find out is a pin on a real workspace (the free edition
  is enough). If the pins hold, they come in. If not, the choice is between copying the rows into
  the store and asking each table's owner to keep more history.

### Other warehouses: Snowflake, Postgres, BigQuery

- **The idea:** the same kind of plugin as the Databricks one. Snowflake also keeps old versions
  ("time travel", one day by default), so it raises the same question as above.
- **The open question:** which first. That depends on what the people using ChartBook have. The
  plugin interface is meant to settle after two warehouses are built.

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
  `git checkout <commit>`, then `chartbook run`. Typed one at a time, a failed checkout is seen. If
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

## Smaller things, noted so they are not lost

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
- `doit` in `examples/`, typed a second time with nothing changed, types two of its three
  `chartbook snapshot` commands again, and they make nothing: each is asked again when any
  snapshot was made in the store since, and another example's was. `uv run doit` at the top of
  the repository runs nothing the second time.
- The `dodo.py` in `examples/` hands its commands their folders unquoted, so the examples do not
  build in a checkout whose path has a space.
- In a network folder that git does not trust, a clone that is beside the pipeline is not taken
  for one, and the list of what is not in your store says to clone it again under another name.
  A clone the list has made there is such a folder too: its own build says the command that
  makes git trust it, and a list made again before that is typed says to clone once more.
- `chartbook init` from a source checkout of ChartBook that is on a network share names the
  checkout's own path in its `safe.directory` command, and not the form git writes for a share.
