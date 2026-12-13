# CLI Reference

Every command supports `--help`. Everything the CLI needs ships with `pip install chartbook`; see {doc}`../getting-started`.

## The everyday commands

Four everyday commands cover 95% of ChartBook—plus two one-time setup helpers:

| Command | What it does |
|---|---|
| `chartbook run` | Pins new dependencies, runs `[scripts] build`, and verifies every declared output |
| `chartbook snapshot` | Freezes a committed build into your store so other pipelines, teammates, and agents can use it |
| `chartbook pin --update` | Moves `chartbook.lock` forward to the newest upstream snapshots when you choose |
| `chartbook catalog open` | Builds (if needed) and opens the catalog website covering every snapshot in your stores |
| `chartbook install agents` | *Once per project:* installs the Claude Code skill and adds a ChartBook section to `AGENTS.md` |
| `chartbook init` | *Optional:* scaffolds a batteries-included project from the bundled template |

## More commands

Every command has a section below. These are the ones reached for most after those:

| Command | Purpose |
|---------|---------|
| `chartbook init` | Scaffold a new pipeline project |
| `chartbook docs build` | Render the documentation site |
| `chartbook docs open` | Open the rendered site in a browser |
| `chartbook run --check` | Fail CI on missing metadata, broken paths, or expiring licenses |
| `chartbook trust` | Say a pipeline's folder is yours to build, so that a build of it runs as your own |
| `chartbook path` | Print the path the manifest declares for an asset |
| `chartbook publish` | Stage a pipeline's publishable files into a directory |
| `chartbook catalog init/disable/enable/build/open` | Manage a catalog and its site; the first command that needs the catalog makes it |
| `chartbook ls [pipelines\|dataframes\|charts] [--json]` | List cataloged objects |
| `chartbook ls claims` / `chartbook ls tables` | List this pipeline's claims or tables |
| `chartbook claims show/get/write/check-tex` | Read, write and check claims |
| `chartbook tables show/get/write` | Read and write a table's data |
| `chartbook audit [KIND/NAME]` | Audit claims, tables or any asset: checks, reviews, what it rests on |
| `chartbook export tex OUTPUT` | Write a pipeline's values and exhibits as LaTeX macros |
| `chartbook review add ASSET` | Record a review of an asset, in a file you commit |
| `chartbook get-docs` | Print a dataframe's page, any other cataloged asset's write-up, or a pipeline's README |
| `chartbook data get-path/get-docs/get-docs-path` | Look up a dataframe's file or write-up |
| `chartbook create-data-glimpses` | Summarize every dataframe the manifest declares |
| `chartbook snapshot` | Declare this pipeline's build ready for the pipelines that depend on it |
| `chartbook restore` | Put this pipeline's own assets back on disk from its snapshots: a costly output, after a clean or a clone |
| `chartbook upgrade` | Rewrite a `chartbook.toml` from an older ChartBook in 0.7.0's grammar, keeping its comments |
| `chartbook add PIPELINE` | Declare a dependency by its ID, read from the store, and pin it |
| `chartbook pin` | Freeze what this pipeline depends on, in `chartbook.lock` |
| `chartbook pin --update` | Move pins forward to each dependency's newest snapshot |
| `chartbook lineage` | Show and check every snapshot upstream of this pipeline |
| `chartbook run [SCRIPT]` | Run a named script in this pipeline. `build` by default: pin what it reads, run it, and look for what the manifest declares |
| `chartbook store verify` | Check that nothing in the store has changed since it was stored |
| `chartbook store gc` | Remove old snapshots, and from the store what nothing names |
| `chartbook store export` | Write one pipeline's snapshots into a folder, to send to someone |
| `chartbook store import` | Copy the snapshots a folder holds into this machine's store |
| `chartbook store migrate` | Move a store to this version's layout: one that ChartBook 0.5 laid out, or one made by 0.2 |
| `chartbook config` | Set the default catalog for data loading |
| `chartbook install agents` | Set a project up for coding agents: the Claude Code skill, and a ChartBook section in `AGENTS.md` |
| `chartbook install claude-skill` | Install the bundled Claude Code skill (user-level by default) |

`chartbook --version` prints the installed version; `chartbook <command> --help` prints a command's options.

## chartbook init

Scaffold a new pipeline from the [cookiecutter template](https://github.com/backofficedev/chartbook/tree/main/template) that came with your ChartBook. It asks 19 questions, each with a default that Enter takes: the project's name and its folder name (made from the name), a description, your name and email, the Python version, how to install the dependencies, and which examples and data sources to include. {doc}`../getting-started` says which answers matter. A folder name that is not lowercase letters, digits and `_`, starting with a lowercase letter, stops it with nothing created, and its last line says what to do at the second question next time: press Enter, or type such a name (the name made from the project's name may not be one, as for `2024 Rates`). A project name, or a name of yours, that the new project's own site would refuse (`[project] name` and `maintainer` are written into the site's configuration, and `chartbook docs build` takes only what {doc}`configuration` says of them: no brackets, say, and no semicolon) stops it too, with nothing created, the build's own hint, and which question to answer otherwise.

**The template comes with the package**, as `chartbook/template` in the wheel (the files git tracks in the repository's `template/`; in a source checkout, those same files of `template/` beside `src/`), so a project is always made with the template of the ChartBook that makes it, and making it needs no network. It is rendered with cookiecutter, and the project's `.cruft.json` is written as [cruft](https://cruft.github.io/cruft/) writes it: the template's repository on GitHub, its `template` folder, and the commit the template is at (recorded in the package when it is built; asked of git in a source checkout). So `cruft update` and `cruft check` in the project follow the template on GitHub from there. The command says when that commit is in no tag and on no branch of a remote that is the template's repository, in the checkout it runs from, so may not be on GitHub, where `cruft update` looks for it. When the commit is not known (the package recorded none, or the checkout's `template/` has changes git has not committed to tracked files), there is no `.cruft.json`, and the command says why and prints the command that makes one once the commit is known, with the answers you gave: `cruft link https://github.com/backofficedev/chartbook --directory template --checkout <commit> --no-input --extra-context '{…}'`. A source checkout that git cannot read, or a copy of one with no `.git`, is not rendered from, since which files git tracks cannot be told; the command says what to do. Everything rendered can be written by its owner, even from a template installed read-only. A folder of the project's name that is there already stops it, with nothing changed. The project's environment files ask for `chartbook>=` the template's version, which is your ChartBook's; `cruft update` moves it to the template's version then.

The template is the `template/` folder of ChartBook's own repository, so the commands it uses and the commands themselves change together, and a test builds a freshly made project on every change. The new project names its build in `chartbook.toml` (`[scripts] build = "doit"`), so `chartbook run` builds it and renders its site, and before that `chartbook docs build` renders its site with the example notebook shown as not built. `doit` there runs every task in `dodo.py` but the tests, which are `doit run_pytest`. When the project is made, the command prints the next steps: `chartbook docs build`, the commands that install its dependencies, then `chartbook run`, `chartbook docs open` and `chartbook run --check`. The new project is recorded as trusted to run, since you made it, and the command says so among the next steps (`Trusted: this folder`); a folder you cloned is not, until {ref}`chartbook trust <chartbook-trust>` says it is. When the record cannot be written (no home folder), the command says so and goes on.

```console
chartbook init [--git] [--github [--public | --private]]
```

| Option | Effect |
|--------|--------|
| `--git` | Run `git init` in the new project and make one initial commit of everything its `.gitignore` allows. The branch is `main` unless your git configuration sets `init.defaultBranch` |
| `--github` | Do that, then create a GitHub repository named after the project directory with `gh repo create`, add it as `origin`, and push the commit. Implies `--git` |
| `--public` / `--private` | Visibility of the repository `--github` creates. Private unless you say `--public` |

Both are off by default; plain `chartbook init` only renders the template.

`--github` uses your existing [GitHub CLI](https://cli.github.com) login — it never asks for credentials. Whether `git` and `gh` are installed, whether git knows your name and email, and whether `gh` is logged in are all checked **before** the template is rendered, so if something is missing the command stops with the fix (`gh auth login`, say) and nothing has been created. The repository is created under the account `gh` is logged in as.

Once the remote exists, the pipeline's ID is scoped from it: a project `my_pipeline` pushed to `github.com/octo/my_pipeline` is `octo/my_pipeline` from its first build, with nothing to configure. The command prints the ID when it finishes.

If a later step fails — a commit hook rejects the commit, or the repository name is taken — the project is left as far as it got and the error names the command that finishes the job by hand.

(chartbook-docs)=
## chartbook docs

The documentation site, as a group of two commands: `chartbook docs build` renders it, and `chartbook docs open` opens it. Neither builds the project's data: {ref}`chartbook run <chartbook-run>` does that, by running the build script, which may render the site as its last step. `chartbook docs` on its own lists the two.

### docs build

```console
chartbook docs build [OPTIONS] [OUTPUT_DIR]
```

Render the HTML site into `OUTPUT_DIR` (default `./docs`; it cannot be the current working directory itself). Works for both pipelines and catalogs — the project type comes from the manifest. Internals: {doc}`../guide/how-the-build-works`.

It renders the site from what is already built. {ref}`chartbook run <chartbook-run>` executes the build script. Its task runner should render documentation as the final task.

In a catalog's folder, `--all-versions` renders a site of its own for every snapshot in the catalog's stores, as it does for [`chartbook catalog build`](#catalog-build), which says which snapshots have one without it. In a pipeline's folder the option is an error: a pipeline's own site is of its folder as it is.

**In a folder you have not trusted**, you are asked first when you are at a terminal ({ref}`chartbook trust <chartbook-trust>`, "Asked at a terminal"); elsewhere, and after the answer `r`, the site is rendered as a version from a store is: no query is run (the dataframe's glimpse says why), no template or file from outside the folder is read (a manifest that names one stops the render, naming the entry), and every template runs in Jinja's sandbox. The command says so in a `Warning:` line, and the site is still built. {ref}`chartbook trust <chartbook-trust>` in the folder says the pipeline is yours to build (`--render` to render only); a project `chartbook init` made is trusted already. A catalog's folder is asked about as a pipeline's is, since its logo, favicon and pages go into its site; the snapshots it renders are always rendered as versions from a store, and the machine's own catalog in `~/.chartbook` asks for no trust.

**Before anything is built.** A lone pipeline that has built none of the data, charts, notebooks and models it declares, as a project just made by `chartbook init` or a fresh clone has not, is rendered all the same, with a warning that lists them:

```text
Warning: rates_study has built nothing it declares yet, so the site shows each as not built:
  - notebook: _output/01_example_notebook_interactive.ipynb
`chartbook run` runs its build script. `chartbook docs build` renders the site.
With --strict, this is an error.
```

Each of them keeps its record in `index.json`, without a hash, and its provenance panel says "not built". A notebook's page is its title and "Not built yet", with how to build it; a chart's embedded frame and its full-screen link say the same, and so does a dataframe's glimpse, which then has no dates and no download link. A model's page says it only in its provenance panel.

It takes every declared output to be missing. A pipeline that has some of them and not others has been built, so a missing one is an error; a clone of a pipeline that commits some of its outputs to git is such a pipeline. A missing write-up, note or README, which nothing builds, is an error too. And so is a pipeline that has built nothing, when `--strict` is given: after a build that should have made everything, as in CI, run `chartbook docs build --strict`, or `chartbook run`, which runs the build first and makes no exception. An output that is there and cannot be read is not "not built": the render stops and names it.

A version's site, which a catalog builds from the store (see `chartbook snapshot`), holds what that version's build made. Any output it did not make is shown the same way, built in part or not, and says "Not built in this version", with no advice.

Beside the HTML it writes `index.json`: one record for every pipeline, dataframe, column, chart, notebook, note and model the site contains, each with an ID and a content hash. See {doc}`"The index" <../guide/how-the-build-works>`. And `llms.txt`, the site for an assistant: one line per pipeline, dataframe, chart and model with its name linking its page, its ID and, in quotation marks, its owner's description; in a catalog, each pipeline's ten newest versions under it, each linking that version's own `llms.txt`.

| Option | Default | Effect |
|--------|---------|--------|
| `-f, --force-write` | off | Replace the site in the output directory without asking. A directory that holds anything but a ChartBook site is refused, with or without it (below) |
| `--project-dir PATH` | `.` | The project whose site is rendered |
| `--strict / --no-strict` | `--strict` | Strict: a `path`/`docs_path` pointing at a missing file fails the build, naming the file and the manifest entry, unless the pipeline has built nothing yet (above) and `--strict` was not given. `--no-strict` warns and skips the affected pipeline of a catalog (a single pipeline still fails: there would be nothing left to build, and its error does not suggest `--no-strict`) |
| `--size-threshold FLOAT` | `50` | File size (MB) above which a dataframe page does not read the file for its date range ("N/A (large file)"); the glimpse reads only the first rows at any size |
| `--strip-mathjax2 / --no-strip-mathjax2` | on | Strip Plotly's MathJax 2 scripts from notebook outputs so they don't clash with Sphinx's MathJax 3 |
| `--incremental` | off | Keep the intermediate `_docs/` directory between builds and redo only what changed since the last incremental build |
| `--watch` | off | Build incrementally, then rebuild each time a file of the project changes, until Ctrl-C |
| `--watch-interval SECONDS` | `1` | How often `--watch` checks for changes |
| `--keep-build-dirs` | off | Keep the intermediate `_docs/` and `_docs_src/` directories for inspection |
| `--docs-build-dir PATH` | `./_docs` | Intermediate build directory |
| `--temp-docs-src-dir PATH` | `./_docs_src` | Intermediate template directory |
| `--publish-dir PATH` | `./_output/to_be_published/` | Publish staging directory |

**A build removes no file that ChartBook did not write.** It replaces the site in its output directory and empties its two working folders, `_docs/` and `_docs_src/`, so each of the three must be empty, absent, or ChartBook's own. A build leaves a file named `.chartbook-built` in each. A folder that an earlier ChartBook wrote, of any version, whether its build finished or was stopped part-way, is known by something only a build leaves: `.buildinfo`, which Sphinx writes in every site it builds, or what MkDocs alone writes; in a working folder, the theme's own page templates, the build's hash cache, or the pages under `cb/`. `conf.py`, `index.md`, `mkdocs.yml` or a `_templates/` folder prove nothing by their names, since a hand-written documentation folder has them too. At the top of the site's folder, `.git`, `.gitkeep`, `.gitignore`, `.gitattributes` and `CNAME` are yours: they are no reason to refuse the folder, and every build leaves them where they are (a `.gitkeep` in a working folder likewise). Anything else in a site's folder goes with the site when it is replaced, as it always has. A folder that holds something else and is not known, a hand-written `docs/` for one, stops the build before it reads or changes anything:

```text
Error: /work/rates_study/docs holds files that ChartBook did not write (handbook.md, img): it is not a ChartBook site, and a build replaces the site in its output directory. Nothing was changed. Move them elsewhere, or build the site in another folder: `chartbook docs build SOME_OTHER_FOLDER`.
```

For the working folders it names `--docs-build-dir` and `--temp-docs-src-dir`. Where every name in the folder is one a build writes and it is still not known (what a stopped build left, in a shape nobody listed), the message adds that deleting the folder is safe if nothing in it is yours. The cleanup at the end of a build removes each folder's `.chartbook-built` last, so Ctrl-C there leaves folders the next build still knows.

```console
chartbook docs build             # the first time
chartbook docs build -f          # again, over what is there
chartbook docs build ./site -f   # custom output directory
chartbook docs build -f --incremental   # rebuild only what changed
chartbook docs build -f --watch         # ...and keep doing so as you edit
```

**Incremental builds.** A plain `docs build` starts from nothing every time, which is what you want in CI. `--incremental` keeps the intermediate Sphinx project (`_docs/`) and uses it the next time:

- a pipeline none of whose files changed is not regenerated at all — its `chartbook.toml`, `src/`, `docs_src/`, README, and every data file, chart and notebook it declares are compared by modification time and size;
- a page whose content comes out the same is left untouched, so Sphinx does not read it again;
- if no page changed, Sphinx is not run.

Each build says what it did:

```console
$ chartbook docs build -f --incremental
Incremental build: regenerated 1 of 40 pipeline(s); 10 source file(s) changed, 0 removed; Sphinx re-read 10 page(s).
```

When a page is added or removed, every page is rendered again — from Sphinx's cache, without re-reading anything — so that navigation stays right and no stale page is left behind. Upgrading ChartBook, Sphinx or a theme, or changing a build option, starts over from nothing. The kept `_docs/` directory ignores itself in git.

Two things an incremental build does not promise, both fixed by one plain `chartbook docs build`: the "Last updated" date on the front page moves only when that page is rendered again, and a page whose *title* changed keeps its old title in other pages' sidebars until they are next rendered.

**Watch mode.** `--watch` is an incremental build in a loop. It polls the project's files (once a second by default), rebuilds on any change, reports a failed build and carries on. There is no server and nothing to install: open the site with `chartbook docs open` and refresh the page.

### docs open

```console
chartbook docs open [OUTPUT_DIR] [--project-dir PATH]
```

Open the rendered site, `OUTPUT_DIR/index.html` (default `./docs/index.html`), in your default browser. There is no server: the file is opened as it is, and after a rebuild you refresh the page. If there is no site yet, it says to run `chartbook docs build` first, with the same `OUTPUT_DIR` and `--project-dir`.

(chartbook-trust)=
## chartbook trust

```console
chartbook trust [PATH] [--render] [--repository] [--list] [--forget]
```

Say that a pipeline's folder is yours to build. Usually you need not: the first build of a folder asks you, at a terminal (below). A build of a folder you have not trusted, where no one is asked (a script, CI), runs as a build of files from a store does: `chartbook docs build` renders its site with no query run (the dataframe's glimpse says why) and no template or file from outside the folder, every template in Jinja's sandbox, with a warning that says how to trust it; `chartbook run` refuses to run its build script, which is code, naming the folder and this command; and `chartbook snapshot` refuses one whose dataframes are read from a source, since keeping them runs their queries (a folder trusted to render runs them). No Sphinx build runs a notebook or a page, whatever the file asks (`"mystnb": {"execution_mode": "force"}`), trusted or not, and no catalog build runs one from a store. A project `chartbook init` made is trusted as it is made. One you cloned is trusted when you say so, here. `chartbook run --check` is not gated, and its last line says the level when it is not `run`.

**Asked at a terminal.** The first `chartbook run` or `chartbook docs build` of a folder you have not trusted asks, when you are at a terminal. `chartbook run` asks:

```text
ChartBook has not run the code in this folder before:
  ~/GitRepositories/rates  (acme/rates, github.com/acme/rates)
Its build command runs on this machine:
    doit
  y  it's mine: trust this folder and the folders inside it, and don't ask again
  n  stop
Trust this folder? [y/N]:
```

and `chartbook docs build`, which has a site to render either way:

```text
ChartBook has not rendered this folder before:
  ~/GitRepositories/rates  (acme/rates, github.com/acme/rates)
Rendering it as your own runs its manifest's SQL queries and reads the files it names, wherever they are.
Trusting it also lets `chartbook run` run its build command, without asking:
    doit
  y  it's mine: trust this folder and the folders inside it, and don't ask again
  r  render it without its queries and without files from outside it
  n  stop
Trust this folder? [y/r/N]:
```

`y` (or `yes`) records the folder at `run`, as `chartbook trust` there would, so the folders inside it too, and nothing asks again; since a later `chartbook run` then runs its build command without asking, `docs build`'s question shows that command as well. `r` renders the site and runs no build command: a folder not trusted at all renders as a build of files from a store is rendered (a `Warning:` line says so), and one trusted to render renders as it always does. It records nothing, and is offered by `docs build` alone, which has a site to render: `chartbook run` offers `y` and `n`. Enter, `n`, end of input and Ctrl-C stop at once, and nothing is run; any other answer is asked again. A folder trusted to render only is asked about running. Where a run needs several folders trusted (with `--upstream`, the folders it builds), it asks once, `[y/N]`, listing each folder with its build command; `y` records them all. A catalog's folder is asked about as a pipeline's is, except the machine's own in `~/.chartbook`. One command asks once. What the question shows of a folder (its path, ID, repository and build command) is shown plainly: blank lines and runs of space folded, a control or format character written as `<U+202E>`, at most ten lines. No one is asked when stdin or stderr is not a terminal, under `CI`, or in a build `chartbook run` is running (`CHARTBOOK_BATCH`, `CHARTBOOK_RUN_DIR`): there the build refuses and `docs build` renders without the folder's code, as described here, and `chartbook trust` is the way to say it beforehand. `chartbook trust` also does what a question cannot: a parent folder for everything inside it, a repository for every clone of it, a level of `render` only.

| Option | Effect |
|---|---|
| `PATH` | The folder; this one by default. Its trust covers the folders inside it, so `chartbook trust ~/GitRepositories/ftsfr` trusts every pipeline under it, and the command says so when the folder has no `chartbook.toml` |
| `--render` | Trust it to render only: queries run for glimpses and the index, and the files its manifest names are read wherever they are. `chartbook run` still refuses, saying "trusted to render, not to run" |
| `--repository` | Trust the folder's `origin` repository instead of the folder: every clone of it, wherever it is on this machine. The folder must have an `origin` remote |
| `--list` | What is trusted, and how: each folder and repository with its level and when it was recorded, and whether `CHARTBOOK_TRUST=all` or `CI` trusts more |
| `--forget` | Take the folder (or, with `--repository`, its repository) out of the record. A parent folder's entry that covers it is left as it is, and the command says what still trusts the folder (that entry, its repository, `CI` or `CHARTBOOK_TRUST=all`); `--render` says the same when something trusts it further |

Two levels: `run`, the default, lets the build script run, and includes `render`. A folder's level is the highest of every entry that covers it: its own, a parent folder's, its repository's.

```console
$ chartbook trust
Trusted to run: /work/rates (ftsfr/rates, https://github.com/ftsfr/rates)
$ chartbook trust --list
/Users/me/.chartbook/trust.toml:
Pipelines (each covers the folders inside it):
  run     /work/rates  (ftsfr/rates, https://github.com/ftsfr/rates)  since 2026-10-18T22:14:05Z
```

**The record** is `~/.chartbook/trust.toml`, this user's ({doc}`configuration`): `[[pipeline]]` entries with a resolved `path`, a `level`, and the pipeline's `id` and `repository` as notes for you (nothing goes by them: an entry is matched by its path, so a stranger's manifest claiming your ID gains nothing), and `[[repository]]` entries with a `url`, matched by the folder's `origin` remote, which you set when you cloned. Trust a repository only for clones you made yourself: a folder that arrived with a `.git/` inside may name any repository in its `.git/config`, and is trusted by its path. The file is written whole or not at all. One that cannot be read stops the command, naming the file; an entry of another shape (a relative `path` is one) is passed over with a warning naming it, and a `pipeline` or `repository` key that is a table rather than an array stops a write, which would otherwise drop it.

**Recorded for you.** A project `chartbook init` makes is trusted to run. A catalog's folder is trusted as a pipeline's is, since its logo, favicon and site pages go into its site; the snapshots it renders are always rendered as builds of files from a store, whatever you answer. The machine's own catalog, which ChartBook writes in `~/.chartbook`, needs no trust.

**Without a record.** Under `CI` (the environment variable, set to anything but `false`, `0`, `no`, `off` or nothing, which say this is not CI) the checkout is trusted to run: the top of the git repository the working directory is in, or the working directory itself when it is in none; a runner builds its own checkout. `CHARTBOOK_TRUST=all` trusts every folder to run, for a container that is nothing but your own code (the test suite runs so); it is the one value the variable takes, and another is said once and ignored. A build of files from a store (`CHARTBOOK_UNTRUSTED_SOURCE=1`) is never trusted, whatever the record says. A `git` dependency is built in ChartBook's own copy of its commit: naming it in `[dependencies]` is the trust for that, and the pipeline that names it must itself be trusted to run.

`chartbook docs build`, `chartbook run`, `chartbook create-data-glimpses` and `chartbook publish` use the pipeline trust gate; `chartbook run --check` reports the trust level without requiring trust. `chartbook catalog build` takes the same gate for the catalog's own folder (not for the pipelines it lists, which it reads only as stored snapshots).

Where no one is asked, a command that needs trust refuses and prints this command, so a script behaves the same every time. The reasoning is {design}`trust`.

## chartbook path

```console
chartbook path REF [--kind KIND] [--project-dir PATH] [--files]
```

Print the path that the enclosing `chartbook.toml` declares for an asset — a dataframe, chart, notebook, note, model or files asset — and nothing else, so the output can be captured. The manifest is found by walking up from the current directory (or from `--project-dir`), as git finds a repository.

`REF` names the asset, its kind in front (or given with `--kind`). A bare name is refused, and the error gives the line to write (`chartbook path dataframe/repo_public`):

| `REF` | Table in `chartbook.toml` |
|---|---|
| `dataframe/repo_public` | `[dataframes.repo_public]` |
| `chart/repo_rates` | `[charts.repo_rates]` |
| `table/summary` | `[tables.summary]` |
| `claim/peak_10y` | `[claims.peak_10y]` |
| `notebook/analysis` | `[notebooks.analysis]` |
| `note/methodology` | `[notes.methodology]` |
| `model/rate_forecaster` | `[models.rate_forecaster]` |
| `file/filings` | `[files.filings]` |
| `model/rate_forecaster@7f3a9c2e41b0` | A {ref}`version <model-versions>` of that model, in the store |
| `model/rate_forecaster@champion` | The version that label points at |
| `forecasting:model/rate_forecaster@champion` | The version that label named when `forecasting` was pinned; `chartbook pin --update` moves it |

```console
$ chartbook path dataframe/repo_public
/work/yield_curve/_data/repo_public.parquet

$ chartbook path chart/repo_rates
/work/yield_curve/_output/repo_rates.html

$ chartbook path repo_rates --kind chart
/work/yield_curve/_output/repo_rates.html
```

`--kind` is the same as writing the kind in front, for when the name comes from a variable. If `REF` already names a kind, `--kind` must agree with it.

`--files` prints the asset's files instead, one per line, sorted by their path inside it: the file itself, every file under a folder, or every file a glob matches, the files its hash is made of. It is `chartbook.assets.files()` for a shell, and works for any asset with files, a dataframe of many parts included. An asset with no files there yet exits `1`.

```console
$ chartbook path file/filings --files
/work/filings/_data/filings/year=2024/10-K.htm
/work/filings/_data/filings/year=2025/10-K.htm
```

Another pipeline's asset, `rates:dataframe/treasury`, is read as `data.load` reads it: its pinned copy in the store, and before anything is pinned, by the rules in {doc}`../guide/depending-on-pipelines`. A dependency declared and not pinned is pinned then, which writes `chartbook.lock` and says so on stderr.

The path is absolute and is printed whether or not the file exists, so a build tool can use it for outputs as well as inputs. This is the command-line form of `chartbook.assets.path()` in Python: one rule for where things live, reachable from Make, a shell, R (`system2`) or Stata (`shell`).

```makefile
MERGED := $(shell chartbook path dataframe/merged_rates)
```

A name the manifest does not declare exits `1` and says which table to add (or, if the name is declared as another kind of asset, how to refer to it); nothing is printed to standard output.

**Another pipeline's asset** has that pipeline's name in front, then a colon:

```console
$ chartbook path fed_yield_curve:dataframe/treasury_rates
/Users/x/.chartbook/store/snapshots/fed_yield_curve/2026-10-26T182205Z_9b1e22d7a0c4/_data/treasury_rates.parquet

$ chartbook path fed_yield_curve:chart/curve_today
/Users/x/.chartbook/store/snapshots/fed_yield_curve/2026-10-26T182205Z_9b1e22d7a0c4/_output/curve_today.html
```

The path is into the store, in the folder of the snapshot that keeps the file, under its own
name. An asset of several files, a folder or a glob, has no one path: a store need not keep its
files in one folder (a bucket, and a store that ChartBook 0.5 laid out, keep each file once, and a
snapshot kept as an increment keeps an unchanged file in the complete snapshot it builds on, so a
snapshot's files may sit in other snapshots' folders, a file under the name it has there). Asking exits `1` and says
so, whatever the folders happen to hold today; `--files` prints the files, each where the store
keeps it, and `data.load` reads them. Nothing is gathered into this machine's cache.

```console
$ chartbook path news_headlines:dataframe/articles
Error: 'news_headlines:dataframe/articles' is a dataset of 14 files, kept in 3 places in the store, so there is no one folder. Read it with data.load('news_headlines:articles'), or hand data.files('news_headlines:articles') to your own reader. `chartbook path news_headlines:dataframe/articles --files` prints them, one per line.
```

This resolves differently, on purpose. Your own assets resolve *live*, to the file you are working on. Another pipeline's resolve *pinned*: to the copy that `chartbook.lock` names, in the store, not to that pipeline's working directory (before a pin, by the rules in {doc}`../guide/depending-on-pipelines`). So what you read from it stays the same while it is being worked on, and changes only when you run `chartbook pin --update`.

Three things have to be true, and each has its own message when it is not:

| What is missing | What it says to do |
|---|---|
| The pipeline is not in {ref}`[dependencies] <dependencies>` | Shows the line to add, then `chartbook pin` |
| It is declared and not pinned, or the asset was not built when it was pinned | `chartbook pin` (after building it there) |
| It is pinned and the store does not have the bytes, as after a clone | Point `CHARTBOOK_STORE` at the store that has them. Otherwise, for a `git` dependency, `chartbook pin` puts them back; for a `path` dependency, its owner runs `chartbook snapshot` and you run `chartbook pin --update` |

The scope may be left off when only one dependency has that name. The path is for reading; never write to it.

Two more parts of the {design}`reference grammar <references>` do not give a path. `dataframe#series` is the address of one column, for documentation: use the dataframe's path and pick the column yourself. A registry in front is reserved and refused as not yet supported. To find a dataframe through a catalog, from outside any pipeline, use `chartbook data get-path`.

## chartbook publish

Copy the pipeline's publishable *source* files — README, `chartbook.toml`, the files of its dataframes, models and files assets with a model's scores, chart HTML, notes, write-ups, the site's logo and favicon, and notebooks — into a staging directory. An asset of any kind marked `publish = false` is left out (it still snapshots into your stores for your own pipelines to read), and so are the `verified_by` tests and proofs, which are not copied. This is for sharing the pipeline itself; `build` is what renders the website. The staged folder holds every file its `chartbook.toml` names, so `chartbook run --check` and `chartbook docs build` work there as in the project: a dataframe or chart whose `path` names no file yet stops the publish, naming each, before anything is staged (run `chartbook run` first). It ends by saying how many files it staged, and where.

```console
chartbook publish [--publish-dir PATH] [--project-dir PATH] [--allow-unpublished-links] [-v]
```

Without `--publish-dir` it stages into `_output/to_be_published` in the project. `--publish-dir FOLDER` stages into `FOLDER/<pipeline id>`, and a relative `FOLDER` is taken from the project's folder. Beside the copied files it writes a revised `chartbook.toml` and, where the project has a `dodo.py`, a `dodo.py` that stands in for it and names it as `dodo.py`, so the folder it stages into is never the project's own folder or one that holds it (`--publish-dir ..` in a pipeline whose ID is its folder's name would be the project itself), and inside the project it is a folder that is not there yet, an empty one, or one an earlier publish staged into. Anything else is refused before a file is written, and the message names the folder. A publish marks a folder it makes, or finds empty, with a `.chartbook-publish` file, and the next publish into that folder empties it first, so nothing is left in it that is no longer publishable; a folder outside the project that held files of its own is never marked, and the files are staged beside what it holds. The staged `chartbook.toml` is the project's as the loader reads it, with its `[project] includes` merged in, less the assets marked `publish = false` (and the `depends_on` entries and reviews that name them), and without the `site_url` the loader fills in where the manifest gives none, which is a file on your machine's disk; a `site_url` you wrote yourself is staged as written, a `file://` address too.

A published asset's `cb:` link to an asset marked `publish = false` stops the publish, naming both; `--allow-unpublished-links` lets such a link through as plain text. A live embed (`![...](cb:...)`) of one is refused either way.

It copies the files the manifest names, so in a folder you have not trusted it reads as a build of files from a store does: a manifest that names a file outside the folder stops it, naming the entry, and the command says how to trust the folder ({ref}`chartbook trust <chartbook-trust>`).

```{note}
`publish` copies files into a directory and does nothing else — no network, no registry. Sending a pipeline to a registry is a different act and will get a different verb, **`chartbook push`**. That name is reserved: the command exists only to say it is not yet supported, and `publish` will not grow a second meaning.
```

(chartbook-catalog)=
## chartbook catalog

Manage a catalog — by default the machine's, `~/.chartbook/catalog.toml` (`chartbook config` can point these commands at a different catalog). Concepts: {doc}`../guide/catalogs-and-data`.

**By default a store and a catalog are one unit.** The first command that needs the catalog and finds none (`chartbook ls`, `get-docs`, `data`, `catalog build`, `catalog open`, and `chartbook snapshot` or `run --snapshot` once the snapshot is made) makes `~/.chartbook/catalog.toml` over the store this machine uses, and nothing else. At a terminal it asks first, and Enter says yes:

```console
$ chartbook ls
No catalog yet.
Create one over your store at /Users/x/.chartbook/store? [Y/n]:
Made /Users/x/.chartbook/catalog.toml.
```

`n` stops a command that needs one, with the commands that make or name one; after a snapshot it only leaves the catalog unmade. A script, a pipe or CI is not asked: the catalog is made and one line on stderr says so (`Made …: a catalog over your store at …`), since it names the machine's store and nothing is lost by making it. So does `data.load(pipeline=…, dataframe=…)` in Python. A catalog the settings name (`chartbook config`) is used as it is, and an old `~/.chartbook/chartbook.toml` stops the command and names `chartbook catalog migrate`.

### catalog init

Make the machine's catalog ahead of time, or with a title. Asks nothing: the title is "My Catalog" unless `--title` says otherwise. The title is the site's name, so it is checked as a build checks a `[project] name` ({doc}`configuration`): one with a parenthesis or a quotation mark in it is refused here, and no catalog is made. Other stores join it with `chartbook store add`.

```console
chartbook catalog init [--title TITLE]
```

### catalog migrate

```console
chartbook catalog migrate [OPTIONS]
```

Rename a folder catalog to `catalog.toml`, preserving `[project]`, `[policy]`, and disabled notes. An exact `.pre-0.4.bak` backup is kept. Store definitions replace working-folder entries. Pipelines without snapshots are listed with the command to publish them. `--catalog PATH` selects the old catalog.

### catalog disable / enable

Switch a pipeline off or on in the catalog's pages. `disable` writes `disabled = true` under `[pipelines."ID"]` in `catalog.toml`, and `enable` takes it out. Any well-formed ID is taken: it is not checked against the stores, so a pipeline not yet snapshotted can be switched off ahead of time. An old `chartbook.toml` catalog is refused with the line to run, `chartbook catalog migrate`.

```console
chartbook catalog disable ftsfr/sovereign_bonds [--catalog PATH]
chartbook catalog enable ftsfr/sovereign_bonds [--catalog PATH]
```

### catalog build

Render the catalog's site into `~/.chartbook/docs/` (or the configured catalog's location). Unlike `chartbook docs build`, the default here is `--no-strict`: one member pipeline with missing files is skipped with a warning instead of sinking the whole site.

```console
chartbook catalog build [-f] [--strict/--no-strict] [--clean] [--watch [--watch-interval SECONDS]] [--gc] [--no-gc-reminder] [--all-versions]
```

The site in `docs/` beside the catalog's `catalog.toml` is replaced without a question, with or without `-f`: the folder is the catalog's own, and so are `_docs/` and `_docs_src/` beside it. Where one of the three holds files that ChartBook did not write (a `catalog.toml` kept in a repository that has a hand-written `docs/`), the build stops before it changes anything, names the folder and what it found there, and says to keep the catalog's `catalog.toml` in a folder of its own: this command has no option that names another folder. `-f` is for a catalog built with MkDocs, whose site it replaces whole where the build otherwise writes over the one there.

A catalog build is **incremental by default**. Its working files are kept beside the catalog, in `_docs/`, and the next build reads them and redoes only the pipelines whose files have changed since — in a large catalog, usually a handful or none. Nothing runs between builds: there is no server or background process, only that directory. See [Incremental builds](#chartbook-docs).

`--clean` throws the kept files away and rebuilds everything, which is also what happens automatically after ChartBook, Sphinx or a theme is upgraded. `--watch` rebuilds whenever a member pipeline's files change, until Ctrl-C.

The catalog reads snapshots from its stores. It runs no member code and needs no member trust. It lays out no data: a page is made from a snapshot's documents, charts, notebooks, notes and index, which recorded each dataframe's columns, rows, dates and first rows when the snapshot was made ({design}`plan-data-reads`).

**What the site shows.** Each pipeline as its newest snapshot records it. The page of a dataframe, a chart, a model or a files asset is the whole page, in the catalog's own site and found by its search: the description, the write-up, the columns and first rows (or the chart, the scores, the files), the provenance panel, the asset's manifest and its pipeline's. A write-up is someone else's Markdown, from a store others may write to, so it is shown with its headings, lists, tables and code, and with nothing a site tool would act on: no raw HTML, no directive, no picture, and a link only to a plain web address. Under it, **History** lists the snapshots in which that asset changed, newest first, with its rows, its last date and its size then; a later snapshot that left it as it was is counted on that line and has no line of its own. The Versions page lists every snapshot the same way, with the ones that changed nothing on the line of the one they match.

**A newest snapshot with no index.** A snapshot made before 0.7.0 may have no index (a manifest a site's build refused then; `chartbook snapshot` now refuses such a manifest), and an index in a synced folder may not have arrived yet. The pipeline's page then says so; each asset's page says that the newest snapshot holds the asset, and which earlier snapshot the page shows it from; its History line of that snapshot gives the rows and size the snapshot's own record has, and says the index is missing. An asset is called "not in its pipeline's newest snapshot" only when that snapshot's own record does not list it.

**Which snapshots have a site of their own.** A pipeline's newest snapshot; any that a pipeline of the catalog pins, or that a model of the catalog was trained from; and any that a git tag names. Each is the pipeline's own site as it was then, with its notebooks and its own pages, under `versions/`, and every page of it has a line at the top that leads back to the catalog's page of the same thing. Every other snapshot is listed with no link. `--all-versions` renders a site for every snapshot, in that build: the next build without it takes them out again. Each site is built once on a machine and kept, so the option costs a build per snapshot the first time and a copy after that. A snapshot whose site cannot be built has a page in its place that says why, once, with the build's own error and the field and file it names (`Field contains invalid characters: field project.name, …, in its chartbook.toml`); the build prints the same on a `warning:` line and goes on.

After the build, one line on stderr says what `chartbook store gc` would clear, if anything: snapshots older than seven days that are neither pinned nor the newest of their pipeline, and how much moving them to the store's trash frees once it is emptied, 30 days on. Nothing is moved unless you ask: `--gc` runs gc first, as `chartbook store gc --yes` would, and builds the site of what it leaves; and `--no-gc-reminder` silences the line. The line goes by the snapshots' records and looks at no file of theirs, so it may count a snapshot that `chartbook store gc` holds back because a snapshot of its pipeline that stays has lost a file; `chartbook store gc --dry-run` looks, and says exactly what would go. With `--gc`, something gc could not remove (another user's, in a store users share) exits `1` after the site was built, as `store gc` itself does.

```console
$ chartbook catalog build
...
Catalog site generated: /Users/x/.chartbook/docs/index.html
`chartbook store gc` would move 6 snapshot(s) to the store's trash, 2.1 GB freed in 30 days: older than 7 days, and neither pinned nor the newest of their pipeline. Nothing is removed unless you ask (`--no-gc-reminder` silences this line).
```

`chartbook run --snapshot` says the same after its snapshot, and takes `--no-gc-reminder` too. With several stores in the catalog, each that gc could clear is named, with the `--store NAME` that gc takes there.

(chartbook-catalog-open)=
### catalog open

Open the catalog's site in your default browser.

```console
chartbook catalog open
```

**It asks before it opens a site that is behind.** A snapshot is made by one command and the site built by another: the site is built when it is looked at. So `catalog open` works out, when you type it, whether the site shows what your stores have now, and asks:

```console
$ chartbook catalog open
The catalog's site is behind your stores: 3 snapshots are not in it yet. Build it before opening? [Y/n]: 
...
Catalog site generated: /Users/x/.chartbook/docs/index.html
Opening /Users/x/.chartbook/docs/index.html
```

Enter builds it, as `chartbook catalog build` does, and opens it; `n` opens it as it is. A site that was never built is asked for the same way (`The catalog's site has not been built yet. Build it before opening? [Y/n]`), and `n` there opens nothing.

- **Behind is worked out, not remembered.** The snapshots the site was built from (the `index.json` beside it) are compared with those in the catalog's stores now. A mark left by a run would miss a snapshot that came through a synced folder from another machine, and one that was cleared there.
- **It counts both ways:** snapshots the stores have that the site does not show, and snapshots the site shows that the catalog no longer lists, because they were cleared from its stores or their pipeline was disabled in `catalog.toml` (`1 snapshot is not in it yet, and 2 it shows are no longer in the catalog`).
- **Where nothing can ask** (a script, a pipe, CI), it opens the site as it is and says how far behind it is, on stderr: `… Opening it as it is: `chartbook catalog build` brings it up to date.` With no site at all it exits `1` and names `chartbook catalog build`.
- **What is only away is not called gone.** Where the site shows snapshots that are not in the stores now, and a store is not there (a drive that is away), a snapshot's record cannot be read (a sync part-way), or two repositories claim one ID (which stops the build until `catalog.toml` says which), nothing is asked: a build then would take those pages out of the site. It says `Whether the catalog's site is behind your stores cannot be told now: the store at … is not there now. Opening it as it is.`
- **A snapshot that was not all in the store when the site was built** has a page that says so, and is not counted again: `chartbook catalog build` makes its pages once it has arrived.

The catalog shows snapshots. Work that is not committed yet is on the pipeline's own site, which its build writes: {ref}`chartbook docs open <chartbook-docs>`.

## chartbook ls

List cataloged objects. Without a subcommand, prints a tree of every pipeline with its dataframes and charts; `chartbook ls pipelines`, `chartbook ls dataframes` and `chartbook ls charts` print flat lists. `--catalog PATH` is an option of `ls` itself, and goes before the subcommand.

```console
chartbook ls [--catalog PATH] [--json]               # the tree
chartbook ls [--catalog PATH] pipelines [--json]     # flat lists
chartbook ls [--catalog PATH] dataframes [--json]
chartbook ls [--catalog PATH] charts [--json]
```

```console
$ chartbook ls
Catalog: /data/my-catalog/catalog.toml

[pipeline] acme/yield_curve: (stored snapshots)
  [dataframe] acme/yield_curve:dataframe/repo_public: Repo Public Data
  [chart] acme/yield_curve:chart/yield_spread: Yield Spread Chart
```

Each asset is written as its reference, `pipeline:kind/name`. A catalog shows pipelines from its stores, so each is listed as `(stored snapshots)`, with the dataframes and charts its newest snapshot lists; `--json` gives each pipeline's name. Where that snapshot has no index (`chartbook snapshot` said `index not recorded`, or a synced folder has not delivered it), its assets are listed all the same, by ID and with no names, from the snapshot's own record, and a note on stderr says so.

`--json` prints the listing as JSON, for a script or an agent: a list with one record per pipeline and per asset, of every kind (models, files assets, notes and notebooks too, which the tree leaves out), none cut off. Each record has `kind` (`pipeline`, `dataframe`, `chart`, `table`, `model`, `file`, `note`, `notebook`, `claim`), `id`, `name` and `description`, and an asset's has its `pipeline`. The `id` is what {ref}`chartbook get-docs <chartbook-get-docs>` and `data.load` take. Each listing takes `--json` as well, and `chartbook ls --json charts` is `chartbook ls charts --json`.

```console
$ chartbook ls --json
[
  {"kind": "pipeline", "id": "acme/yield_curve", "name": "Yield Curve Analysis", "description": "..."},
  {"kind": "dataframe", "id": "acme/yield_curve:dataframe/repo_public", "pipeline": "acme/yield_curve", "name": "Repo Public Data", "description": "..."},
  ...
]
```

### ls claims

List the declared `[claims.*]` entries in a pipeline with their canonical ID, data format (`prose`, `inline`, `toml`, or `csv`), display name, and content hash prefix.

```console
chartbook ls claims [OPTIONS]
```

| Option | Effect |
|--------|--------|
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |
| `--json` | Emit structured JSON with `id`, `name`, `data_format`, `spec_hash`, `content_hash`, and `tags` |

### ls tables

List the declared `[tables.*]` entries in a pipeline with their ID, what they are made of (a display file, a data file, or a display and data file), data format (`csv`, `toml`, or `inline`; none for a display file), display name, and content hash prefix. A table that is a display file alone has no structured data and no bundle hash.

```console
chartbook ls tables [OPTIONS]
```

| Option | Effect |
|--------|--------|
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |
| `--json` | Emit structured JSON with `id`, `name`, `tier` (1 a display file, 2 a data file, 3 both), `data_format`, `key_cols`, `spec_hash`, `content_hash`, and `tags` |

### ls stores

```console
chartbook ls stores
```

List catalog stores in order, including read-only and unreachable stores. The group's `--catalog PATH` selects another catalog. With `--json`, each is `name`, `url`, `read_only` and `reachable`.

### ls versions

```console
chartbook ls versions
```

List every snapshot across the catalog's stores, newest first, showing the store name. Duplicate copies are listed once. With `--json`, each is `pipeline`, `commit`, `made_at` and `store`.

(chartbook-get-docs)=
## chartbook get-docs

Print what a person reads on a cataloged asset's page, in Markdown, for a script or an agent. Name the asset by its ID, as `chartbook ls` prints it, or with keywords:

```console
chartbook get-docs yield_curve                                  # the pipeline's README
chartbook get-docs yield_curve:dataframe/repo_public            # a dataframe's page
chartbook get-docs yield_curve:chart/repo_rates                 # a chart's write-up
chartbook get-docs --pipeline yield_curve --chart repo_rates    # the same, with keywords
chartbook get-docs --pipeline rate_forecast --model forecaster  # a model's
chartbook get-docs yield_curve:dataframe/repo_public --path      # where the write-up's file is
```

The keywords are `--pipeline` and one of `--dataframe`, `--chart`, `--table`, `--model`, `--file` (a files asset), `--note` or `--claim`; with no asset, the pipeline's README. A bare name is a pipeline, since this reads the catalog, and in an ID the asset always says its kind (`dataframe/repo_public`, not `repo_public`). In an ID the last colon divides the pipeline from the asset, so a pipeline may be named by its scoped ID or its repository URL: `chartbook get-docs https://github.com/acme/yield_curve:chart/repo_rates`; a URL alone is the README. A dataframe's page is what its snapshot's index recorded of it: its name, description and ID; its sources, providers and license; how it is pulled; its rows and the span of its dates; the snapshot it is from; then its write-up and a table of its columns and their types. Pipe it through `head` for the top alone. For any other asset it is the write-up: the asset's `docs_path` or inline `docs`, and a note's own text; a notebook has no write-up apart from itself, and is refused, saying so. `--path` prints where the file is instead of its text: the `docs_path`, the `chartbook.toml` that holds inline `docs`, or the note. Each is read from the pipeline's newest snapshot in the catalog's stores. `--catalog PATH` overrides the configured catalog. In Python, `assets.get_docs_page(pipeline, "dataframe/repo_public")` is the page, `assets.get_docs(pipeline, "chart/repo_rates")` the write-up alone, and `assets.get_docs_path(...)` where it is.

## chartbook data

Look up a cataloged dataframe from the shell. `--pipeline` accepts a bare name (when unambiguous), a scoped ID, or a repo URL; ambiguous bare names error with the candidates listed.

```console
chartbook data get-path      --pipeline yield_curve --dataframe repo_public   # parquet path
chartbook data get-docs      --pipeline yield_curve --dataframe repo_public   # its page
chartbook data get-docs-path --pipeline yield_curve --dataframe repo_public   # write-up source file
```

All three take `--catalog PATH` to override the configured catalog. {ref}`chartbook get-docs <chartbook-get-docs>` reads any asset's write-up, and a pipeline's README. The Python equivalents live in `chartbook.data` — see {doc}`../guide/catalogs-and-data`.

## chartbook create-data-glimpses

Read `chartbook.toml`, take every dataframe it declares, and write `data_glimpses.md`: file metadata, column types, null percentages, sample rows, and numeric summary stats.

```console
chartbook create-data-glimpses [--no-samples] [--no-stats] [-o DIR] [--size-threshold MB] [--project-dir PATH]
```

The manifest is the only source of the list. Nothing about how the project is built is consulted, so a pipeline built with doit, Snakemake, Make or plain scripts gets the same report, and a data file the manifest does not declare is not included. Partitioned dataframes (a glob `path`) are summarized as one dataset. Declared dataframes whose files do not exist yet are skipped with a note. Run in a catalog, the report covers every member pipeline.

`-o DIR` (`--output-dir`) is the directory the report is written in, as `DIR/data_glimpses.md`; it is made if it does not exist. A path ending in `.md` is taken as the report's own path; anything else already there that is not a directory, a file or a broken link, is refused, as it is neither. Without `-o`, the report is `data_glimpses.md` in the current directory.

The report reads the files the manifest names, so in a folder you have not trusted it reads as a build of files from a store does: a manifest that names a file outside the folder stops it, naming the entry, no query is run, and the command says how to trust the folder ({ref}`chartbook trust <chartbook-trust>`).

(chartbook-snapshot)=
## chartbook snapshot

```console
chartbook snapshot [--project-dir PATH] [--deep] [--store NAME] [--complete] [--as-is] [--no-gc-reminder]
```

Declare this pipeline's build ready for the pipelines that depend on it. Every asset the pipeline declares and has built is copied into the store, labelled with the commit the pipeline is at; a dataframe that is a table or a query in a DuckDB file is written out as a parquet file there, so that it can be pinned and read like any other. That is a **snapshot**.

**A table or a query that cannot be read stops the snapshot.** Where the DuckDB file is there and the engine cannot read a table or a query the pipeline declares from it (no such table, SQL that does not parse, a column type that cannot be written out, a file written by a newer DuckDB than this environment's), no snapshot is made and nothing is put in the store, with or without `--as-is`:

```text
$ chartbook snapshot
Error: acme/rates cannot have a snapshot: a dataframe it declares is in a DuckDB file that is there, and could not be read from it.
  acme/rates:slopes: query in source 'local': could not be read: IO Error: Trying to read a database file with version number 69, but we can only read versions between 64 and 68. …
A snapshot holds a table or a query's rows as a file, and would have none for it: a pipeline that pins it would find nothing to read. Nothing was put in the store.
The engine's words say why. Where another program has the file open, close it and snapshot again. Where the file was written by another version of DuckDB than this environment's (1.5.6), build and snapshot in one environment. Where the table or the query is at fault, put it right, or take the dataframe out of chartbook.toml; then build, commit, and snapshot again.
```

A source whose DuckDB file is not there at all is not built yet, as a file that is not there is, and is listed as such; so is a table in memory or in a warehouse, which a snapshot does not hold.

**You type this when a build is one that others should read.** {ref}`chartbook run <run-makes-no-snapshot>` builds and makes no snapshot, and its last lines name this command. `chartbook snapshot` does not run the build: it takes what is on disk, and {ref}`holds it against what the last run built <snapshot-held-against-a-run>`.

```console
$ chartbook run            # build it
…
ftsfr/fed_yield_curve: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
$ git add -A && git commit -m "Yields through October"
$ chartbook snapshot       # and say it is ready
ftsfr/fed_yield_curve at 4f2a91c: 3 asset(s) in the store
Snapshot made: 6 files, 23.0 MB.
A pipeline that depends on this one gets it with `chartbook pin --update`.
```

Or both in one command, where the work is committed before the build: `chartbook run --snapshot`. See {ref}`below <run-then-snapshot>`.

**A snapshot carries its lineage.** It records what the pipeline was pinned to, each dependency's commit and a hash over everything pinned from it, so it is made only when those pins account for every dependency: the check `chartbook pin --check` makes (every dependency in the lockfile, pinned from where the manifest says, its bytes in the store); no `path` dependency, or one named by its ID, whose pin names no snapshot (as in a lockfile changed by hand); and for each dependency pinned from a snapshot, that snapshot in the store, holding each asset pinned from it at its hash, and each label pinned naming a version some snapshot of it holds, so a lockfile changed by hand is caught (a `git` dependency, pinned from its clone, is checked only to have its bytes in the store). Nothing that cannot have been read stops it: an asset the other pipeline had not built when it was pinned, or a dependency of which nothing is pinned (it declares nothing, or has no snapshot yet). Otherwise nothing is made, and each gap is listed with what to run. `chartbook run --snapshot` makes the same check after it pins and before it builds, so a gap is found before an hour of building.

Two things it does not see. A snapshot pinned from that was made before this check, or by an older ChartBook, may have gaps of its own: the check is of this pipeline's pins. `--deep` also walks every snapshot upstream ({ref}`chartbook lineage <chartbook-lineage>`) and refuses if any has a gap; it needs every snapshot upstream in the store, so it is for when you want that audit, not a requirement. The record says which was done (`built_with.lineage`: `pins` or `deep`). And a read that does not go through the lockfile (a load through a catalog, a model version named by its hash) is not in them.


```console
$ chartbook snapshot
Error: acme/forecast cannot have a snapshot: its pins do not account for every dependency, and a snapshot carries its lineage.
  rates: is in [dependencies] and not in the lockfile. Run `chartbook pin`.
```

After a snapshot, one line on stderr says what `chartbook store gc` would clear of **this** pipeline, if anything; `--no-gc-reminder` silences it. Nothing is removed unless you ask. A {ref}`catalog build <chartbook-catalog>` says the same of the whole store. The first snapshot of a pipeline leaves a `README.txt` in the pipeline's folder of the store, for whoever finds the folder: each folder there is a complete snapshot, and one is removed with `chartbook store gc` and never by hand ({ref}`store ls <chartbook-store>`).

(snapshot-complete-or-increment)=
**Complete, or kept as an increment.** The first snapshot of a pipeline is **complete**: its folder in the store, under `snapshots/`, holds every file of it. A later one where little changed is kept in less room, as an **increment**: its folder, under `increments/`, holds only the files that the complete snapshot before it does not have, and the rest are read from that one. The last lines say which was made:

```console
$ chartbook snapshot
ftsfr/fed_yield_curve at 9b1e22d: 3 asset(s) in the store
Snapshot made, kept as an increment: 2 of 6 files, 409.6 KB. The rest is in the snapshot made 2026-11-16 09:15 UTC.
A pipeline that depends on this one gets it with `chartbook pin --update`.
```

Nothing changes for whoever reads or pins it: a pin names a snapshot, and one kept as an increment is pinned and read as any other. The store decides by itself, and nobody has to choose: a snapshot is kept as an increment until the increments since the last complete snapshot, with this one, add up to the size of a complete one, and then it is a complete one (`Snapshot made: 6 files, 23.0 MB. The increments since the last complete one had added up to its size.`). So no more is copied than complete snapshots every time would copy, and a pipeline that changes a little copies a little. A file is told by its bytes, whatever its name, and a count of files is of the files the snapshot's record lists: each asset's, the documents and the index. Where a snapshot goes to several stores, each decides for itself, and a line names a store that keeps it the other way (`Store team keeps it complete: 6 files, 23.0 MB.`).

`--complete` makes a complete one whatever the store would choose, and says where its folder is: for a folder that stands by itself, to look at, to copy or to hand to somebody.

```console
$ chartbook snapshot --complete
ftsfr/fed_yield_curve at 9b1e22d: 3 asset(s) in the store
Snapshot made: 6 files, 23.0 MB.
  /Users/you/.chartbook/store/snapshots/ftsfr+fed_yield_curve/2026-11-20T101500Z_9b1e22d7a0c4
```

Where the newest snapshot of these same files is an increment, `--complete` makes a new, complete one beside it, and the increment is left as it is: nothing in the store is changed once it is written. Where it is a complete one already, that one is named and nothing is written, once each of its files has been read and found to be what its record says; one that does not read right (a copy damaged at the same size, which `store verify` finds), or that keeps files in another snapshot's folder, is left as it is too, and a new complete one is made from the files at hand. So the folder `--complete` names has been read. In a script, `--complete` copies every file each time; without it the store decides. A table that grows by date is better written as a folder partitioned by year than as one file ({doc}`../guide/depending-on-pipelines`).

**Why.** People, and agents, work on different pipelines at the same time. Someone is always half-way through a change. So a pipeline that depends on this one never reads this folder. It reads the last snapshot you made, and your folder can be in any state in between.

Three rules:

1. **Everything in the pipeline's folder must be committed first.** The label says "this is what that commit built", and with uncommitted changes that would not be true. What git ignores, such as built data, does not count. Neither does other work elsewhere in the same repository.
2. **It is made when you ask, not by every build.** Until you make another, pipelines that depend on this one keep getting this one, however much you change and build here.
3. **Nobody is moved to it.** A pipeline that depends on this one keeps the snapshot it pinned, however many you make after it. It gets a newer one with `chartbook pin --update`, and not before.

```console
$ chartbook snapshot
Error: ftsfr/fed_yield_curve has changes that are not committed:
   M fed_yield_curve/src/pull_fred.py
  ?? fed_yield_curve/src/new_script.py
A snapshot is labelled with the commit it was built from, so everything in the pipeline's folder must be committed first.
```

**The same bytes make no new snapshot.** `chartbook snapshot` hashes what the build made and compares it with the snapshots of this pipeline at this commit: the same bytes and the same pins mean it has nothing to do, and it says so. A pipeline that pulls data from outside builds other bytes on another day, with no file changed; build again and snapshot again, and the commit is the same and the snapshot is new, named by its time. Where little changed it is kept as an increment, whose folder holds the files that changed ({ref}`above <snapshot-complete-or-increment>`). If nothing was rebuilt, and `chartbook.lock` pins what it pinned, nothing is made:

```console
$ chartbook snapshot
ftsfr/fed_yield_curve at 4f2a91c: 3 asset(s) in the store
No new snapshot: the same bytes and the same pins as the one made 2026-10-13 18:22 UTC.
```

A snapshot records what the pipeline was pinned to, so after `chartbook pin --update` it is made again with the same bytes: a pipeline that pins this one then reads where they came from. And it records each dataframe's rows, which a snapshot made by a ChartBook from before 0.6.0 does not: the same bytes as such a one make a new snapshot, once, and the command says why: `The same files as the snapshot made 2026-11-04 05:46 UTC, which says nothing of the rows of 1 dataframe: this one records them, so that a rebuild can meet a pin of it.` (A table whose rows cannot be hashed is not counted there: `rows not hashed: …` says why it has none.) Two checkouts of one pipeline that share a store and pin differently (a lockfile git ignores) each make their own when they snapshot, and the newest is the one a pin takes.

An asset that is declared and not built is listed, and the rest is in the snapshot all the same. A pipeline that has built nothing has no snapshot to make, and the refusal names each thing that is not there (`not built: ftsfr/fed_yield_curve:treasury_rates (./_data/treasury_rates.parquet)`, ten of them and then how many more).

A pipeline whose `chartbook.toml` git does not track (one in a folder `.gitignore` names, which shows nothing uncommitted) has no snapshot: its commit holds none of its code, and the refusal says to take the folder out of `.gitignore` and commit it. What the built note holds a build to is each source file's hash, taken again wherever its size, its time of last change, its inode or its status time differ (as git's index has it, so a copy that keeps the time, `cp -p` or `rsync -a`, is hashed again; on Windows, where nothing tells an edit in place from no change, each source file is hashed every time), and each submodule's commit.

**Where it refuses, it says the way on.** Two cases have a line of their own:

- **Only `chartbook.lock` is not committed.** A run wrote it, and its owner commits it. In a clone at a commit somebody else pinned, a commit would be one nobody else has, and a snapshot of that meets no pin; there the line names `chartbook run --snapshot`, which passes over the lockfile.
- **The catalog's first store may only be read,** and the catalog sends this pipeline nowhere by name: a class's store listed ahead of your own. The lines say which store can be written and how to send the pipeline there (add its ID to `pipelines` under that store in `catalog.toml`), or `chartbook snapshot --store NAME` for this one snapshot.

**A dataframe's rows.** Beside the hash of each dataframe's file, a snapshot records its rows: the last date in it (`as_of`, the data's own and never the clock's) and a hash of the rows of each calendar year up to that date, a year over 128 MB by month and such a month by day. A pin copies them, and they are what lets a build of someone else's own meet the pin ({ref}`chartbook pin <a-build-of-your-own>`). They are dated by the dataframe's `date_col`; with none, the table has one hash of all its rows. The table is read a little at a time, never whole, so the memory this takes is set by a period and not by the table. A new snapshot says what each dataframe's rows did beside the snapshot before it:

```console
$ chartbook snapshot
ftsfr/fed_yield_curve at f321fcb: 2 asset(s) in the store
  Beside the snapshot before it, of f321fcb, made 2026-11-17 09:41 UTC:
    ftsfr/fed_yield_curve:treasury_yields: 24 new rows, through 2026-11-11; earlier rows unchanged
Snapshot made, kept as an increment: 2 of 5 files, 4.1 MB. The rest is in the snapshot made 2026-11-17 09:41 UTC.
A pipeline that depends on this one gets it with `chartbook pin --update`.
```

or `earlier rows changed: the rows of 2025-09-26 to 2025-12-31 differ; 2 new rows, through 2026-11-12` when the source has revised its past, and `the same rows, in other bytes` when only the writer changed. The one before is named by its commit as well as its time, since it may be another branch's. Nothing in telling this stops a snapshot, and a store that is not a folder on this machine is not read for it. Three more lines may follow the first, each for one dataframe:

- `rows not hashed: … (why). A pin of it is met by the same file, and by no rebuild.` A column of lists or structs; a single day, the rows with no date, or a table with no `date_col`, whose rows count for more than 128 MB (eight bytes a value, and sixteen and its own bytes for one of text); more than 256 columns; a folder or a glob whose files the reader does not read as one table (a file with a column the first file has not, or with one as another type: the line names the two files and gives the reader's words, and `data.load` refuses that table too); a CSV or JSON lines table of more than 32 MB of text; an Arrow IPC file; a date outside the years 1 to 9999, or dates in more than 1,024 calendar years; a parquet file written so that it cannot be read a little at a time (very large pages or dictionaries, or a footer of more than 16 MB: the line says which, and that the same rows written with fewer values a page can be hashed; pandas with fastparquet and DuckDB write large or wide tables so, one page to a column chunk).
- `rows not hashed this time: … (why).` No room for the scratch files, say. The snapshot is made all the same, and the next `chartbook snapshot` hashes them.
- `…: its file has the column pandas makes of an index with no name (__index_level_0__).` Where that holds row positions, they shift when a pull has more rows, and no rebuild then has the rows a pin names: `to_parquet(index=False)` drops it, and `reset_index()` keeps it as a column with a name. {ref}`chartbook run --check <chartbook-check>` warns of the same, of a parquet file that is built.

**A git tag is a version's name.** A snapshot records the git tags on its commit when it is made (`tags`). A commit is often tagged after it is built: run `chartbook snapshot` again after tagging, and since the tags are new it records them, with the same bytes; and `chartbook lineage` and a catalog's Versions page show them. Name a version with `git tag`, and unname it with `git tag -d`: `store gc` keeps the newest snapshot a tag can pin from while the tag is there, and lets it go once it is not, or always with `--aggressive`. A name keeps that snapshot only, not what it was made from (`store gc --keep-lineage` does that).

**The snapshot holds the description of its data.** With the bytes, a snapshot keeps the pipeline's own index at that commit, without any path of your machine, and the files a site needs that are not assets: `chartbook.toml`, `chartbook.lock`, the README, every write-up (`docs_path`), the pipeline's own site pages and its logo and favicon. Only files git tracks are taken, so a `.env` or an ignored draft never reaches the store; only plain paths inside the pipeline's folder, and no file that is a link or under one. Each document named and not kept is listed (`document not kept: …`). So the data dictionary of each version is kept as it stood when the data was made, and a version's site can be built from the store alone, with the repository gone: `chartbook.snapshot.materialize(taken, folder)` lays the version out as a folder, under the pipeline's own ID whatever the folder is called, with each model's recorded scores written back to its `metrics_path`, and `chartbook docs build` builds there. A dataframe that is a table or a query is in the store as parquet while its manifest names a database, so in a laid-out version its page says it is not built. A manifest that does not load still gets its snapshot, so an old commit can always be kept; the index is then left out and the command says why:

```console
$ chartbook snapshot
ftsfr/fed_yield_curve at 4f2a91c: 3 asset(s) in the store
  index not recorded: chartbook.toml: [charts.curve]: depends_on names 'dataframe/nope', which is not declared in [dataframes] (declared: yields). The bytes and the documents are in the store; `chartbook run --check` says what a docs build would refuse.
Snapshot made: 5 files, 23.0 MB.
A pipeline that depends on this one gets it with `chartbook pin --update`.
```

A snapshot made by an earlier ChartBook carries neither; making one again at the same commit adds them, even when the bytes have not changed.

**A second repository under one ID.** A snapshot records the repository it was made in: its remote's address, and its first commit. A pipeline with no remote has only the second, so after its first commit is amended, or `git init` is run anew in its folder, its next snapshot is of another repository under the same ID, as one made in another folder of the same name is. `chartbook snapshot` makes it and says so on stderr, with what it means (`chartbook ls` and `chartbook catalog build` stop on that ID, and a first pin of it does, until it is said which is meant) and the lines that settle it, to write in `catalog.toml`:

```toml
[pipelines."acme/rates"]
first_commit = "8eab94c3ff00d92a2fe288f1dcd95eb371dfab2d"
```

The same line in a `[dependencies]` entry says it to a pipeline that reads this one ({doc}`configuration`). Once the catalog says which, nothing is said of a snapshot made in that repository. One made in another (the first commit amended again) is said louder: the catalog names a repository that is not this snapshot's, so nothing shows the snapshot or takes it, and the note prints the line to change the catalog's to.

A snapshot with no index still holds every asset its record lists, and `chartbook pin --update` takes them from it. So a catalog and `chartbook ls` never say its assets are gone: they say that the newest snapshot's index was not recorded (or cannot be read here now, as while a synced folder has not delivered it), list its assets by ID, and show each asset's page as the newest snapshot whose index describes it records it.

(run-then-snapshot)=
(snapshot-held-against-a-run)=
**A snapshot is held against what `chartbook run` built.** A snapshot is labelled with the commit you are on and holds the files on disk. Change a script, commit, forget to rebuild, and the old data would get the new commit's label. So a build that succeeds leaves a note, and `chartbook snapshot` holds what is committed, and what is on disk, against it:

```console
$ chartbook run
$ git commit -am "Fix the day count"      # a fix in load_rates.py, and no build after it
$ chartbook snapshot
Error: ftsfr/fed_yield_curve: these differ from what it was built from: load_rates.py.
  Build again: `chartbook run`, which rebuilds what your build finds out of date. Or, to take what is on disk as it is: `chartbook snapshot --as-is`.
```

- **The note has two halves.** What the build ran on: a hash of each source file of the pipeline's folder, and of `chartbook.lock`, as they were when the run had pinned and its script was about to start. A source file is one git tracks, or would add; what `chartbook.toml` declares as built is not one. And what the build left: the size and the time of last change of every file it declares as built. A built file that git tracks is told by its bytes, since `git stash` or a checkout writes it again.
- **What it says.** `these differ from what it was built from: …` for source, `these differ from what its build left: …` for what was built, both where both do, with `(new)` and `(gone)` beside a file that did not only change, ten of them and then how many more. `has not been built by `chartbook run` here` where no run built the files (`doit` by hand, a notebook, a job elsewhere), `its last build here failed, was stopped, or is still running` where one began and did not end well, and `whether a run built its files cannot be told: …` where `[scripts]` cannot be read.
- **The usual way passes, and says nothing more:** run, commit that same work, snapshot. The commit is of the files the build ran on. Its record then says that ChartBook ran the build, as that of `chartbook run --snapshot` does.
- **Any change after the build is a difference, a word in the README among them.** With a build that rebuilds only what is out of date, a second `chartbook run` takes a moment and leaves a new note. It rebuilds what your build tool finds out of date, and no more: ChartBook cannot tell an output a build rightly left alone from one it wrongly left.
- **A build that read a link is no snapshot's.** The note also says which dependencies the build read from working folders, by `chartbook.links.toml` ({ref}`chartbook link <chartbook-link>`), which is no source file: the `.gitignore` that `chartbook init` writes lists it, and a pipeline made another way adds `/chartbook.links.toml` to its own. A snapshot of such a build is refused with `its last build here read working files in place of pins`, with the file there or deleted, until the build has run without it: its lockfile names pins it did not read. The note also marks each built file that such a build made, and the notes after it keep the mark until a build makes that file again. A build tool that makes only what is out of date (doit, make) finds nothing to do once the links file is deleted, so the refusal names the files and says to delete them first: `these were made by a build that read working files in place of pins, by chartbook.links.toml (acme/rates), and no build since has made them again: _data/forecast.parquet.` `chartbook run` has no option that starts a pipeline's own build over (`--force` is for a git dependency); a file that is not there is made again.
- **A kept asset that is gone is said.** Where a refusal names `chartbook run` and an asset marked `keep = true` is not on disk while the store has it, that run would stop before the build, so the refusal says so: `Kept, and not on disk: embeddings.`, with `chartbook restore` to put it back first, or `chartbook run --remake` to make it again.
- **`--as-is` takes what is on disk as it is,** however it was built, a build that read a link among them. Its record does not say that ChartBook ran the build.
- **Not inside the build `chartbook run` runs.** A `chartbook snapshot` that a pipeline's own build runs (a Makefile's or a dodo.py's last step) is refused, since that build has not ended and its note says it is still running: `` `chartbook snapshot` is run by its own build, inside `chartbook run` ``. Take it out of the build and use `chartbook run --snapshot`, or make it `chartbook snapshot --as-is` in the script.
- **A store that takes no snapshot is said first.** Where the store this snapshot would be written to is one ChartBook 0.5 laid out, one the catalog marks read-only, or one that cannot be reached, the command says that before it holds the folder against its build, as `chartbook run --snapshot` says it before it builds: nobody is told to build for a snapshot that could not be made.
- **A pipeline with no `build` script is not asked.** It commits what it declares, and its commit is the whole of it. Where it declares a file that is not committed, that is said, with `--as-is`.
- **Where the note is.** With ChartBook's own things, `~/.chartbook/cache/built/` (moved with the cache by `CHARTBOOK_CACHE`): one small file for each pipeline folder, named from the folder's path, holding plain hashes. Nothing is written in the project or in `.git`. A folder that is moved or renamed, or a cache that is cleared, has no note: build again. A note says which pipeline and which machine left it, and one of another is no note of this one. A note is removed when its folder is gone, by the machine that left it; a folder that is only away (a drive unplugged, a share not connected) keeps its note, but for one directly under a mount point that stays behind as an empty folder: that one is taken for gone, and is built again. In a repository git does not trust, a run cannot ask which files are source: it builds, keeps no note, and its last lines say so and give git's command (`No note of this build was kept: git does not trust the repository that … is in …`) in place of the command that makes a snapshot; run git's command and then a second `chartbook run`, which takes a moment where the build has nothing left to do. So too where the note could not be written, or another run of the folder began while this one ran: its note is that run's, and this run's last lines say ``No note of this build was kept: `chartbook snapshot` will ask for it to be built again, or for `--as-is`.`` in place of the command.
- **Only the pipeline's own folder is looked at,** as for what is not committed: code the build uses from elsewhere in its repository, an ignored file it reads, and the packages it runs on are not seen.

**Build and snapshot in one command: `chartbook run --snapshot`.** It refuses to build with anything uncommitted, builds, and takes its snapshot, held against the note of that very build:

```console
$ chartbook run --snapshot
ftsfr/fed_yield_curve: build
ftsfr/fed_yield_curve at 4f2a91c: 3 asset(s) in the store
Snapshot made: 6 files, 23.0 MB.
A pipeline that depends on this one gets it with `chartbook pin --update`.
Ran build in 1 pipeline(s).
```

1. It checks that everything is committed **before** it builds, so nothing is built for an hour and then left without a snapshot. `chartbook.lock` does not count: the pin before the build is about to write that file, and the snapshot records what it says; commit the lockfile after. It also refuses here where the catalog says the store its snapshot goes to may only be read, and says how to send the pipeline to a store that can be written. (A store that is away, or a folder the system will not let you write, is found by the snapshot, after the build.)
2. It builds, and looks for what `chartbook.toml` declares.
3. It checks again. A build that changes a committed file leaves a folder the commit does not describe, and gets no snapshot. So does a build that makes a commit.
4. It makes the snapshot, and records in it that the build ran in the same command.

It exits `1` where no snapshot can be made, and it makes one of a commit checked out by its hash as of any other. It is for a script that must end with a snapshot, and for building somebody's pipeline at the commit a lockfile names. A plain `chartbook run` makes none ({ref}`chartbook run <run-makes-no-snapshot>`).

With `--force` as well, it is the weekly refresh in one line: `chartbook run --force --snapshot`.

**What a snapshot records.**

| It says | With | How complete |
|---|---|---|
| Which data this is | The hash of every file | Complete |
| Which code made it | The commit | Complete |
| What it was built from | `inputs`: what this pipeline was itself pinned to | As complete as its `chartbook.lock` |
| Under what conditions | `built_with`: whether the build ran in the same command, and the ChartBook, Python and platform versions | A note. It explains a difference; it does not make a build repeatable |
| Which model versions were labelled | `labels`: what `[models.x.aliases]` named, by model | As of this snapshot. `store gc` reads the newest snapshot's, so a label given on one machine keeps its version on another |
| What each model scored | `metrics` on the model's record, as its metrics file had them | Kept with the version, so two versions compare after the file is written over |
| What each model was trained on | `trained_on` on the model's record: each input's content hash when the version was first made | The version's, not this snapshot's: a later snapshot of the same bytes copies it forward. What `check` and the page judge staleness against |

**Nothing of your `.env` is ever copied.** It holds secrets, and a store is something to share. A setting that changes your results belongs in a file you commit; then the commit covers it.

Things to know:

- **`chartbook snapshot` does not run the build.** `chartbook run --snapshot` does.
- **It costs disk where the disk has no copy-on-write clones.** A snapshot is its own copy of the files (a Mac, and Linux with btrfs or XFS, clone them for free). {ref}`chartbook store gc <chartbook-store-gc>` clears old ones: those nothing pins, that are not the newest of their pipeline, that no label points into, that hold no version of an asset marked `keep = true`, and that are over 7 days old.
- **It is found by commit, or by the pipeline's ID.** A pipeline that depends on this folder, or on the same repository by URL, finds it by the commit; one that names this pipeline by its ID (`"ftsfr/fed_yield_curve" = {}`) finds it by the ID. It is in the store, so another machine that shares the store ({ref}`a store a team shares <chartbook-store>`) finds it the same ways once the store has synced, and by the ID with no folder of this pipeline there at all.

`--store NAME` writes this snapshot to that catalog store; repeat it to write to several. Without it, catalog routing applies, then the first store. A read-only or unreachable destination is refused before any write. With several stores, the command says which it wrote to (`Stores: personal`).

(chartbook-restore)=
## chartbook restore

```console
chartbook restore [NAMES...] [--project-dir PATH]
```

Put this pipeline's own assets back on disk, from its snapshots in the store. The mirror of {ref}`chartbook snapshot <chartbook-snapshot>`, which copies the folder into the store; the guide is {doc}`../guide/keeping-costly-outputs`.

With no `NAMES`, every asset `chartbook.toml` marks `keep = true` that is not on disk: a costly output, after a clean or in a fresh clone. With names, those assets, kept or not, as `chartbook path` names them, kind first: `dataframe/embeddings`, `model/forecaster`, `chart/curve`. Any asset a snapshot holds can be put back.

```console
$ chartbook restore
embeddings: put back at ./_data/embeddings.parquet from the snapshot at 4f2a91c, made 2026-09-30 14:02 UTC (1.2 GB)
```

Each comes from the newest snapshot of this pipeline that holds it built, with its bytes in the store and whole, and is written at the path the manifest declares now; a newer version whose bytes are gone is refused, never quietly replaced by an older one. The store's copy is read and hashed before anything is copied: one that is not what its record says (damaged at its size, which only a read finds) is not put back, and the same bytes in an older snapshot are put back in its place where one holds them whole; where none does, the asset is said as not put back, and `chartbook store verify` names the damaged file. Nothing on disk is written over: an asset that is there is left, and said. An asset arrives whole or not at all: a file is copied beside its path under a name of that restore's own (`.cb-restoring-…`, with a mark of the machine, the process's number and twelve hex digits at random) and put in place once all of it is there, a folder's or a glob's files together, so a restore that is interrupted leaves no part of an asset at its path. Two restores at once do not touch each other's work: the first to finish puts the asset in place, never over a file that is there, and the other says it is on disk. What a restore that was killed left under such a name is no part of any asset and no change in the folder; the next restore on that machine removes it once no process has its number, and one that may still be being written (by a running process, or from another machine that shares the folder) is left alone and named, with `Where no restore is running, remove it.` A folder, or a glob's folder, that holds such a name is not on disk whole, since a restore killed as it put the files in place one after another (SIGKILL, the power) left only some: `chartbook restore` puts the rest back beside them, and until then `chartbook run` stops before the build, `chartbook run --check` lists it as not built, and a snapshot records it as not built, each saying that a restore was cut short. Ctrl-C, SIGTERM and SIGHUP that arrive while the files are put in place wait until the last is there. A folder asset whose path has changed since the snapshot is not laid out at the new path, and said. What cannot be put back is said with why (no snapshot of the pipeline holds it; the store does not have its bytes; its copy in the store is not what its record says; it is a table or a query in a source, which has no file; the manifest does not declare it). An asset named and not put back exits 1; with no names, a kept asset that is missing and that no snapshot holds yet is said and the command exits 0, so that CI may run it before every build, and a kept table or query is passed over; one a snapshot holds that cannot be put back (the store lacks its bytes, they are not what its record says, a sync is still bringing them, or the file cannot be written where it goes) exits 1 either way. With no names and nothing missing, it says there is nothing to restore.

The snapshots are found through the commits the clone has: a shallow clone (`fetch-depth: 1` in a CI checkout) finds none of them. Fetch the whole history where `restore` is to run.

Whether the build tool then skips the step that makes the asset is its own rule: doit skips a task whose target exists only if it has no `file_dep` or has seen them before. The guide gives the recipe.

(chartbook-upgrade)=
## chartbook upgrade

```console
chartbook upgrade [--project-dir PATH] [--write] [--private-notebooks | --publish-notebooks]
```

Rewrite a `chartbook.toml` written for an older ChartBook in 0.7.0's grammar. By default it prints the changes as a unified diff, with paths from the current folder, and changes nothing; `--write` makes them. The files `[project] includes` names (or the old `[project] claims`) are upgraded with it. The files are edited in place: comments, the order of the keys and the line endings stay as they were. When 0.7.0 refuses a manifest for an old key, the message names this command.

What it changes:

- `dataframe` on a chart, `trained_on` on a model, `inputs` on a dataframe and `derived_from` on any asset become `depends_on`, each reference with its kind: `dataframe = "yields"` becomes `depends_on = ["dataframe/yields"]`. A name `derived_from` gives with no kind takes the kind the manifest declares it as; one declared as no kind, or as two, is left for you to name.
- `publishable = true` on a notebook becomes `publish = true`, and `publishable = false` becomes `publish = false`.
- `[project] claims` becomes `[project] includes`; a claim's `values` becomes `data`; `mode = "claims"` on a dependency becomes `mode = "results"`.
- A notebook's or a note's `docs`, and an asset's `provenance_path`, are left as a comment where they were, to move by hand.
- A manifest in the v1 format (`[config]`, `[site]`, `[pipeline]`) gets a `[project]` table and the v2 names of its keys first, so one command takes it to 0.7.0.

In ChartBook 0.6 a notebook with neither `publish` nor `publishable` was left out of `chartbook publish` but shown on sites and catalogs. In 0.7.0 it is published everywhere unless it says `publish = false`, which also keeps it off shared catalogs. Where the manifest has one, even with nothing else to change, the diff lists them, and `--write` writes nothing until you choose: `--private-notebooks` writes `publish = false` on each, and `--publish-notebooks` writes `publish = true`, so a later run has nothing to ask. A manifest whose `requires_chartbook` admits no 0.6 was written for 0.7.0, where such a notebook is published as meant, and is not asked about.

What no rule can decide is listed after the diff for you to do by hand: a claim's `table_path`, `key_col` or `key_cols` (the table is a `[tables.*]` asset now), a reference with no kind that the manifest does not settle, a `publishable` that is not `true` or `false`, `publishable` on an asset other than a notebook, and comments in a list it merged into another, which are not kept. An old catalog in a `chartbook.toml` is upgraded, and then `chartbook catalog migrate` makes it a `catalog.toml`.

`--write` writes every file or none: one that cannot be written, or that is outside the project's folder (a `chartbook.toml` that links elsewhere), stops it before anything is written.

```console
$ chartbook upgrade
--- chartbook.toml
+++ chartbook.toml
@@ -9,7 +9,7 @@
 [charts.curve]
 path = "./_output/curve.html"
-dataframe = "yields"  # the fitted curve
+depends_on = ["dataframe/yields"]  # the fitted curve
1 notebook has neither publish nor publishable: solutions (in chartbook.toml). ...
Nothing was written. To make these changes: chartbook upgrade --write --private-notebooks (or --publish-notebooks)
$ chartbook upgrade --write --private-notebooks
Upgraded chartbook.toml
Check it with: chartbook run --check
```

Exits 0 when there is nothing to change, and 1 when there is, when a choice is to be made, or when something is left to do by hand.

(chartbook-add)=
## chartbook add

```console
chartbook add PIPELINE [--as NAME] [--commit COMMIT] [--project-dir PATH]
```

**You seldom type this.** A build that reads a pipeline your manifest does not declare is offered it by {ref}`chartbook run <run-asks-to-add>`, at a terminal. The command is for declaring one before any code reads it, under another name (`--as`), or at a commit (`--commit`).

Declare that this pipeline reads another, by the other's ID, and pin it. It writes the entry under `[dependencies]` in `chartbook.toml`, leaving the rest of the file as it is (its comments and order), then runs `chartbook pin`. The other pipeline is read from its snapshots in the store alone: no folder of it here, and no clone.

A bare name is the one pipeline in the stores whose ID ends in it, as `chartbook get-docs` and `data.load(pipeline=...)` read one, and that full ID is written: with the store holding `tutorial/treasury_curve`, `chartbook add treasury_curve` writes `"tutorial/treasury_curve" = {}`. A bare ID the stores hold is written as it is. When several pipelines end in the name, the command lists them and writes nothing; when none does, it says which IDs the stores hold, or that they hold none, and writes nothing. Either way `chartbook.toml` and `chartbook.lock` are as they were.

```console
$ chartbook add acme/rates --as rates
Added to [dependencies] in /work/forecast/chartbook.toml: "rates" = { id = "acme/rates" }
rates: 2 pinned
Wrote chartbook.lock.
```

| Option | Effect |
|--------|--------|
| `--as NAME` | The name to know it by in code, `NAME:treasury`; its ID by default |
| `--commit COMMIT` | Take the newest snapshot at this commit (its start, 7 or more hex digits) rather than the newest of all |
| `--project-dir PATH` | The pipeline (default: the current directory) |

A key already in `[dependencies]`, or a `commit` that is not the start of one, writes nothing. An entry under a bare name that no store has a snapshot of, as `chartbook add` before 0.5.0 wrote and left when it could not pin it, can never be pinned, and code that names the bare name reads it rather than the full ID: `chartbook add` says so, of the name you give or of the full ID's last part, and that the way out is to delete its line in `chartbook.toml`. Nor does a dependency whose pin would make this pipeline depend, through what it depends on, on itself: the pin is refused as `chartbook pin` refuses it, `chartbook.toml` is put back as it was, and the command says the dependency was not added. `chartbook pin --update` moves the pin to a newer snapshot once its owner makes one.

(chartbook-pin)=
## chartbook pin

```console
chartbook pin [--update [NAMES...]] [--check] [--project-dir PATH]
```

| You type | It does |
|---|---|
| `chartbook pin` | Pins what has no pin yet. `chartbook run` does this itself before a build |
| `chartbook pin --update [NAMES...]` | Moves pins to the newest snapshot: all of them, or those of the dependencies named ({ref}`below <chartbook-update>`) |
| `chartbook pin --check` | Says whether everything pinned can be read here. Writes nothing |

Freeze what this pipeline depends on. Each pipeline in {ref}`[dependencies] <dependencies>` is pinned to a snapshot of it, and the content hash of each of its assets that code reads is written to `chartbook.lock`, beside `chartbook.toml`.

```console
$ chartbook pin
ftsfr/fed_yield_curve: 3 pinned, 1 not built. Its 2 charts and 1 notebook are not pinned: each build draws them anew
  not built: ftsfr/fed_yield_curve:model/term_premium_ar1 (./_models/term_premium_ar1.json)
  From its snapshot at 4f2a91c, made 2026-10-13 18:22 UTC.
Wrote chartbook.lock.
```

**What is in the lockfile, by kind.** A dataframe, a model, a claim and a table with data (a `.csv`, a `.toml` or `data`), always: they are what code reads. A chart, a display-only table, a notebook, a note or a plain file only when its owner's `chartbook.toml` says `lock = true` on it ({ref}`configuration <lock-true>`). Each of those is drawn from the data, and drawn anew by every build: a Plotly chart has a random id in its page, and an executed notebook the time of each cell, so no rebuild gives the same bytes and a pin of them could never be met by anyone who builds the other pipeline themselves. They are still read, `assets.path("fed_yield_curve:chart/curve")`, from the snapshot the lockfile names, when the store has that snapshot, and otherwise from your own newest snapshot of that pipeline at that commit that holds it, with nothing checked. A pipeline that makes only charts is pinned by its entry in the lockfile, which names its snapshot. All of this is for a dependency pinned from a snapshot; one that is a `git` repository is pinned whole, every kind of asset, since its bytes are its commit's and the same for everyone.

**Commit `chartbook.lock`.** It is source. A change to what the project depends on then shows up in a diff, and someone who clones the project sees which data it was built against. It holds no path from your machine, so pinning twice with nothing changed leaves the file as it was.

**A lockfile, and the ChartBook that reads it.** The lockfile is `chartbook/lock/v3`, which began with ChartBook 0.7.0. One written before (version 1 or 2) is still read, and is written again once, by the first `pin`, `pin --update` or `run`, which says so; no pin moves, and a version 2 entry's `mode = "claims"` is read as `mode = "results"`. An earlier ChartBook cannot read version 3, and says only which version it reads. So where `chartbook.toml` says which ChartBook the pipeline needs, `chartbook pin`, `pin --update` and `add` raise that line when they leave a version 3 lockfile beside it (`requires_chartbook = ">=0.6.0"` becomes `">=0.7.0"`), and an earlier ChartBook is then told what to install:

```console
chartbook.toml: requires_chartbook is now ">=0.7.0" (it was ">=0.6.0"). chartbook.lock is of a version that began with ChartBook 0.7.0, and an earlier one cannot read it: with this line it is told to upgrade, and how. Commit the manifest with the lockfile.
```

The line is rewritten in place: comments, order, quotes and line endings stay, and the file is whole or as it was (its new text is written beside it and moved over it). A manifest without the key says nothing of versions, and is left without it. So is one whose lockfile git ignores while it does not ignore the manifest: the project is shared through git with its lockfile left out, and that lockfile reaches no one else. What cannot be written so (an inline `project = { … }`, a string over several lines, a file made read-only, or one with a second name) is left, and the command says what to write there and why it did not. `pin --check` writes nothing, this included, and `chartbook run --check` fails on a version 2 lockfile under a line that admits an earlier ChartBook.

A build and a read never write a manifest. `chartbook run`, and a first read that pins, say which command does (`chartbook pin --project-dir FOLDER`, where the manifest is in another folder than the command), each time, until it has been run; where that command could not write the line either, they say what to write:

```console
chartbook.toml: requires_chartbook = ">=0.6.0" admits a ChartBook that cannot read chartbook.lock, which is of a version that began with 0.7.0: such a one says only which version it reads. `chartbook pin` raises the line to ">=0.7.0", and it is then told to upgrade, and how.
```

**A pin from a snapshot that an earlier ChartBook made** records no rows, since none were hashed before 0.6.0, and is met by the same file only. `pin` and `pin --update` say so when they write the lockfile, and what gives pins a rebuild can meet:

```console
1 dataframe is pinned by its file alone: its snapshot is from before ChartBook 0.6.0, which recorded no rows, and no rebuild meets such a pin. To pin its rows: `chartbook snapshot` again in its pipeline, with this version, then `chartbook pin --update` here. Nothing has to be built again: where a table's rows can be recorded, the same commit and the same files make a new snapshot, once.
```

It is said of what the command has just pinned, moved, or written again in the new form: never by a pin that changes nothing, and not again of a dependency that stays where it is while another moves. Once the other pipeline has such a snapshot, `chartbook pin --update` says `already pinned` of a table whose file is the same, writes the lockfile all the same, and says why: `1 dataframe has its rows pinned now, as well as its file: a build of someone's own that holds the same rows meets the pin.` A table whose rows cannot be hashed says so there too: `acme/rates:nested: its rows are not hashed (column 'l' is List(Int64) …): it stays pinned by its file alone.`

**What is asked for, and what was got.** It is the split between `requirements.txt` and `uv.lock`:

| | File | Says |
|---|---|---|
| What you ask for | `chartbook.toml` | Which pipeline, and where: a folder, or a repository at a tag or a branch |
| What you got | `chartbook.lock` | The exact commit, and the hash of every file |

A commit alone would not be enough: the same code gives other data on another day. The hashes are what say which data.

**The other pipeline's data in its folder is not read.** `pin` takes the newest snapshot at the commit that folder is on or, if that commit has none, at the nearest commit before it that has one. So its owner can be several commits past the last build they declared ready, with the folder in any state, and you still get that build. Its `chartbook.toml` and `chartbook.lock` are read, to see that the pin makes no cycle (below).

**A pipeline with no snapshot cannot be pinned**, and the command says what its owner has to do:

```console
$ chartbook pin
ftsfr/fed_yield_curve: cannot be pinned: it has no snapshot at or before 4f2a91c, the commit its folder is on. In ../fed_yield_curve: commit, then run `chartbook snapshot`
```

**A pin never moves by itself.** Run `pin` again after the other pipeline's owner has made a newer snapshot, and nothing changes; it tells you what the newer one would change:

```console
$ chartbook pin
ftsfr/fed_yield_curve: 2 already pinned, 1 changed upstream since it was pinned, 1 not built
  changed upstream: ftsfr/fed_yield_curve:treasury_rates
  not built: ftsfr/fed_yield_curve:model/term_premium_ar1 (./_models/term_premium_ar1.json)
chartbook.lock is unchanged.
1 pinned asset(s) have changed upstream. `chartbook pin --update` moves the pins.
```

An asset that the pinned snapshot had not built and the newer one has is still listed as not built, with the reason `a newer snapshot has it`. A rebuild that its owner has not made a snapshot of is not mentioned, because it is not seen.

**A dependency is pinned to one snapshot, whole.** `pin` does not take one asset from a newer snapshot and leave the rest. What a second `pin` does do is pin a dependency that has no pin yet.

**Its labels are pinned too.** A snapshot records the labels the pipeline's `[models.x.aliases]` gave when it was made, and `pin` writes each as a record of its own, `ftsfr/fed_yield_curve:model/term_premium_ar1@champion`, with the hash of the version it names. `forecasting:model/x@champion` then resolves to those bytes until `chartbook pin --update`, which follows the owner's labels: a label moved shows as `moved`, one taken away as `dropped`, and one the owner has moved since you pinned is reported by `pin` as changed upstream. A label whose version the store cannot supply (no snapshot names it, or its bytes are gone) is pinned without bytes, as a `not built` asset is, with the reason, and `chartbook pin --check` reports it. Labels come only from snapshots. A `git` dependency has no versions and no labels pinned, and a dependency that becomes one lets its labels go (`let go`).

`pin` exits `1` when something could not be pinned: a dependency with no snapshot, a repository that cannot be fetched, or a pin whose bytes are not in the store, or not all there yet. Where what stands in the way is a pipeline to build (no snapshot of it, or a pin from a snapshot this store does not have and no build of yours of that commit), `pin` says so as {ref}`chartbook run <not-in-your-store>` does: the list of what to build, each pipeline after everything it reads, with what to type. The size on disk of each file a pin reads is compared with the size its record gives (no byte is read), so a file that a sync service has only half delivered is said, not read:

```console
$ chartbook pin --update
acme/rates: 1 already pinned, 1 not fully synced
  not fully synced: acme/rates:treasury: nothing was moved to the snapshot at 9c1d2e3, which names it: its object in the store at /Users/x/Google Drive/chartbook-store has 4,096 bytes of treasury.parquet where its record says 18,640: it is not fully synced yet. Wait for the sync to finish, and run this again (if it stays so, `chartbook store verify` says more)
chartbook.lock is unchanged.

1 thing(s) could not be pinned.
```

With several stores in the catalog, `pin --update` never moves a pin back because one of them cannot be reached (a drive that is not mounted, a synced folder that is not there). Where the snapshot a pin names is in none of the stores that could be read, and the newest snapshot they have is older than it, the pin is left where it is, the store is named, and the command exits `1`. A snapshot newer than the pin is taken as always. The catalog's first store, whose folder is made when it is first written to, is one that cannot be reached where its folder is missing and it is no store yet to be made: this machine has seen the store there before, the catalog sends a pipeline to it, or the folder it is in is missing too. (A folder that is there and empty, as a mount point with nothing mounted is, cannot be told from a new store.) Nothing is written into the first store while its folder is missing where this machine has seen it before: a snapshot, or a move into it, is refused, and says to mount it, or to make its folder if the store is to start again from nothing (a new store, in a folder whose parent is not made yet or one the catalog routes a pipeline to, is made by the first snapshot written to it). No note of a lockfile is written into a first store that is away, so its folder is not made anew where its drive is not mounted:

```console
$ chartbook pin --update
acme/rates: not moved: the store team could not be reached, and the snapshot this is pinned to, made 2026-11-20 14:02 UTC at 9c1d2e3, is in none of the stores that could: it may be in that one. The newest they have, made 2026-11-12 09:30 UTC at 4f2a91c, is older, so the pin was left where it is. Once that store can be reached (a drive to mount, a sync to start), `chartbook pin --update acme/rates` moves it. `chartbook store remove team` takes a store that is gone for good out of the catalog, and the update then goes by the stores that are left. To take that older snapshot while the store is away, `CHARTBOOK_STORE=/Users/x/.chartbook/store chartbook pin --update acme/rates` reads the store that has it (default) alone; pins in the catalog's other stores are not looked at by it, and are left as they are, though it says them lost; 1 already pinned
chartbook.lock is unchanged.

1 thing(s) could not be pinned.
```

The line names each way on, since the store that is away need not be the one that has the pinned snapshot (a lockfile a colleague committed may name one that none of this machine's stores ever had): wait for the store; take it out of the catalog; or take the older snapshot all the same, by an update that reads one store alone, `CHARTBOOK_STORE` naming its folder (a line to paste in a POSIX shell; on Windows, where no one line sets a variable in both `cmd.exe` and PowerShell, it is said in words). That update sees no other store: a pin of another dependency that is in another store of the catalog is left as it is, though it is said lost and the command exits `1`, and the line says so. Each command the line prints names the pipeline's folder with `--project-dir` where the update was typed in another folder. And where `chartbook pin --check` or `chartbook pin` offers `chartbook pin --update` for a pin the stores do not have, it says beside it when a store cannot be reached, and that the update then moves a pin only to a snapshot newer than it.

When a pin moves, `pin --update` says under the two hashes what the dataframe's rows are beside the pin it had: `24 new rows, through 2026-11-11; earlier rows unchanged`, or `earlier rows changed: the rows of 2025-09-26 to 2025-12-31 differ`, so a revision by the source is seen when the pin is moved, and the lockfile's diff shows which periods changed.

`pin --check` and a read (`data.load`, `data.path`) say the same of a pin whose object is not whole. An object that is not in the store at all is `lost`, and in a store that machines share through a synced folder the likeliest cause is a sync that has not finished, on this machine or on the one that put it there: the message says what to do on each side.

**A `git` dependency** is fetched first, into `~/.chartbook/git/`, and pinned from ChartBook's own clean copy of the commit:

```console
$ chartbook pin
ftsfr/ref_data: fetched https://gitlab.example.org/ftsfr/ref_data at 4f2a91c (v1.2)
ftsfr/ref_data: 2 pinned, 1 not built
  not built: ftsfr/ref_data:daily_prices (./_data/daily_prices.parquet)
  A git dependency has only what its repository commits.
Wrote chartbook.lock.
```

That last line matters. A clone has the other pipeline's code and whatever data it keeps in git. Data that it builds and git-ignores is not in a clone, and `pin` does not run another pipeline's build. So with `pin` alone, a `git` dependency suits reference data, small tables and models that are committed. For a pipeline whose data is built, use {ref}`chartbook run <chartbook-run>`, which builds the dependency once in a clean copy of that commit and pins what that produces.

The lockfile records the commit. `pin` stays at that commit and uses the network only if this machine has lost its copy; `chartbook pin --update` fetches again and asks what the `rev` means now, so a branch moves forward and a tag or a commit does not. If you change `rev` in `chartbook.toml`, `pin` says so and stays where it was, and `pin --update` follows the change. ChartBook runs your own `git`, so your SSH keys and credential helpers work as they do by hand; it never asks for a password, and fails instead.

Once it is pinned, your code reads the pinned copy: `chartbook path fed_yield_curve:dataframe/treasury_rates`, `data.path("fed_yield_curve:treasury_rates")` and `data.load("fed_yield_curve:treasury_rates")` all go through `chartbook.lock` into the store.

**A pin is a copy that cannot change.** A snapshot's files are copy-on-write clones where the disk has them (a Mac; Linux with btrfs or XFS), which cost nothing, and full copies everywhere else, which cost the files' size. They are never hard links or symlinks to the other pipeline's files, because those get rewritten in place when the other pipeline rebuilds.

### Working on two pipelines at once

To see a change in a pipeline you depend on and are changing too, declare it ready and move to it: commit the change there, run `chartbook snapshot` there, then `chartbook pin --update` here, which prints what moved. A lockfile names only what a snapshot or a commit holds, so every pin can be traced to the commit it came from.

When working on two pipelines together, run `chartbook link ID FOLDER` in the consumer. Reads follow that explicit local link and warn that pins are not in use. Without a link, a dependency needs a snapshot. A snapshot is refused while `chartbook.links.toml` exists, and of a build that ran while it did: remove it, update pins and run the build again before publishing.

**`--check`: say, and write nothing.** For CI, and for anyone whose store is read-only. `chartbook pin --check` pins nothing, fetches nothing and writes nothing: not the lockfile, no object, and not the store's note for `store gc`. It reads `[dependencies]`, `chartbook.lock` and the store, and exits `1` unless the pipeline can be built from its lockfile alone: every dependency pinned, from where the manifest says it is; every asset built when it was pinned; every pin in the store. What keeps those pins from `store gc` on another machine is the note that this machine reads them, and that is left by what does read them: {ref}`chartbook run --frozen <chartbook-run>`, which builds from the lockfile, and a read through the lockfile (`data.load`), silently (see {ref}`store gc <chartbook-store-gc>`).

Through 0.5.1 this was `chartbook pin --frozen`, and it left that note. `--frozen` is gone from `pin`, and says so when typed. A job that ran only `pin --frozen` to leave the note runs `chartbook run --frozen` instead; in a pipeline with no build script, a read through the lockfile leaves it.

```console
$ chartbook pin --check
ftsfr/fed_yield_curve:model/term_premium_ar1: was declared and not built when it was pinned. Build it there, declare it ready, and `chartbook pin --update`.
1 problem(s): the pipeline cannot be built from its lockfile alone. Nothing written.

$ chartbook pin --check
4 pin(s) of 1 dependency, all in the store. Nothing written.
```

Where `pin` records an asset that was not built and goes on, `--check` counts it a problem: the build that follows may need it.

(a-build-of-your-own)=
**A pin is met by the same file, or by a build of your own that holds the same rows.** A team that shares a store has the pinned files in it, and nothing more is looked at. Where no store is shared, each person builds the other pipeline themselves, at the commit the lockfile names, and `chartbook run --snapshot` there puts that build in their own store. Where the store does not have the snapshot the lockfile names, a snapshot of yours of the same pipeline at the same commit **stands in** for it when it meets every pin of that dependency: each by the same file or, for a dataframe, by the same rows up to the pin's last date (its `as_of`). Rows after that date are left out and counted. `pin --check`, `chartbook pin`, `chartbook run` and every read then use your build, whole, and say which, by its commit and when it was made:

```console
$ chartbook pin --check
ftsfr/fed_yield_curve: read from your own build of 0db8051, made 2026-11-17 09:22 UTC
  treasury_yields: the pinned rows, through 2026-10-30; 24 newer rows
1 pin(s) of 1 dependency: 0 in the store, 1 met by your own build. Nothing written.
```

The lockfile is not touched, so everyone who builds that commit is checked against the same pin. A value the source has since changed in the past is a real difference: the check exits `1`, a read raises `AssetNotPinnedError` (reason `differs`), and each names the periods that differ and the way on, `chartbook pin --update`, which pins your build instead.

```console
$ chartbook pin --check
ftsfr/fed_yield_curve: your build of 79986dd, made 2026-11-17 09:21 UTC, does not match the pin
  treasury_yields: the rows of 2025-09-26 to 2025-12-31 differ
  To read your build instead: chartbook pin --update ftsfr/fed_yield_curve
1 problem(s): the pipeline cannot be built from its lockfile alone. Nothing written.
```

A model is met by the same file only. So is a version pinned by its label, and a dataframe whose pin records no rows: one pinned before ChartBook hashed rows (pin it again from a snapshot made by this version), one whose rows are not hashed ({ref}`chartbook snapshot <chartbook-snapshot>` says which), or a table that had no rows when it was pinned. The comparison reads the table's rows once and is remembered in this machine's cache folder. With neither the pinned files nor a build of yours in the store, the check says so once for each dependency, with how to build it; where the store has some other snapshot of that pipeline, a last line offers `chartbook pin --update` to move the pin to it:

```console
$ chartbook pin --check
ftsfr/fed_yield_curve: 1 of its 1 pin is not in the store at ~/store, and no build of yours at 0db8051 stands in: treasury_yields
  To build it yourself: in ../fed_yield_curve, `git checkout 0db8051` and `chartbook run --snapshot`: a build of yours meets a pin by the same file or, for a dataframe, by the same rows up to the pin's last date.
  What it reads in turn may not be in the store either: `chartbook run` lists all there is to build, in order.
  Where a store is shared: point CHARTBOOK_STORE at the one that has it; in a synced folder, wait for the sync to finish, here and on the machine that made the pin.
1 problem(s): the pipeline cannot be built from its lockfile alone. Nothing written.
```

The check fetches nothing, so it names what this pipeline lacks and no more; {ref}`chartbook run <not-in-your-store>` reads what each of those reads in turn, and lists all of it.

A store that has the snapshot the lockfile names has the pin itself, and no build stands in for it there: a pinned file such a store lacks is lost from it, or not synced yet, and the check says so and how to wait or put it back. That is the case of a team that shares a store, where another build of the same commit may be anyone's.

Dependencies between pipelines must form a graph with no cycles. A pin whose new or moved entries would lead back to this pipeline, or into pipelines that depend on each other, is not written: `chartbook pin` says who depends on whom, and where each was read, and exits 1 with `chartbook.lock` and the store as they were. `chartbook pin --update` and `chartbook add` do the same, and the first read of a dependency, which pins it, raises `AssetNotPinnedError` with reason `cycle`. A cycle reached only through pins made before is not the new pin's doing and does not stop it: `chartbook run` and `chartbook run --check` say it, and `chartbook pin --check` exits 1. An ID names one pipeline: a copy that kept another's ID and reads it depends on itself. Where the cycle closes on the ID in another folder, the message names both and says what to do either way: two checkouts of one repository are one pipeline, and one of the dependencies comes out; two pipelines that share the ID give one of them an ID of its own with `[project] id`.

(chartbook-update)=
### pin --update

`chartbook pin --update` moves every pin, and `chartbook pin --update NAMES...` those of the dependencies named. (Until 0.6.0 this was `chartbook update`, which now says where it went.)

Move pins forward, and rewrite `chartbook.lock`. A folder you depend on moves to its newest snapshot at or before the commit it is on; where that is older than the pinned one (the folder is checked out at an older commit), the pin moves back with it and the update says so, and a plain `chartbook pin` says the folder is behind rather than that anything changed upstream. A repository is fetched again, and moves to what its `rev` means now. With no argument every dependency is updated. Name some to update only those, as they are written in `[dependencies]`; the scope may be left off when only one has that name.

```console
$ chartbook pin --update fed_yield_curve
ftsfr/fed_yield_curve: 1 moved, 2 already pinned, 1 not built
  ftsfr/fed_yield_curve:treasury_rates
    sha256:4b1f9a0c2e3d… -> sha256:99ab40d12e77…
  not built: ftsfr/fed_yield_curve:model/term_premium_ar1 (./_models/term_premium_ar1.json)
  From its snapshot at 9c1d2e3, made 2026-10-14 09:00 UTC.
Wrote chartbook.lock.
```

**Newer code, or only newer data**, depends on what you asked for in `chartbook.toml`:

| You depend on | `chartbook pin --update` brings |
|---|---|
| A folder | Whatever its owner last declared ready: newer code if they committed any, newer data if they only rebuilt |
| A repository at a tag or a commit | The same code. Newer data only if it was built again (`chartbook run --force`) |
| A repository at a branch | Newer code, when the branch has moved |

If the other pipeline's owner has rebuilt and made no snapshot, there is nothing to move to, and `pin --update` changes nothing.

**A pipeline whose ID changed.** A dependency named by its ID stays at the last snapshot made under that ID. When the store has newer snapshots of the same repository and folder under another ID (the owner added a remote, so the pipeline has a scope now; see {ref}`Pipeline Identity <pipeline-identity>`), `pin` and `pin --update` say so each time, and name the entry that follows it:

```console
$ chartbook pin --update
first_pipeline: 1 already pinned
  the store has newer snapshots of the same repository and folder under another ID, testorg/first_pipeline (the newest made 2026-10-17 16:54 UTC): the pipeline probably calls itself that now, as one does when it gets a git remote or a [project] id. To follow it, write "first_pipeline" = { id = "testorg/first_pipeline" } under [dependencies], then `chartbook pin --update first_pipeline`.
```

The `id` keeps the name your code uses, `first_pipeline:rates`.

An asset the newer snapshot no longer declares is dropped from the lockfile. One it declares and did not build is let go: a pin from an older snapshot does not belong beside a newer one's commit. Nothing of this pipeline is rebuilt. The object a pin moved away from stays in the store.

**A `git` dependency that `chartbook run` built** is treated the same way. When an update moves it to a new commit, data that was built at the old commit, and is not built at the new one yet, is let go:

```console
$ chartbook pin --update
ftsfr/ref_data: fetched https://gitlab.example.org/ftsfr/ref_data at 9c1d2e3 (main)
ftsfr/ref_data: 2 already pinned, 1 let go
  let go: ftsfr/ref_data:daily_prices (./_data/daily_prices.parquet)
  What was let go was built at the commit pinned before, and is not built at this one. `chartbook run` builds it and pins it.
Wrote chartbook.lock.
```

Keeping it would leave the lockfile naming one commit beside data built from another, which nobody else could get back. `chartbook run` then builds the new commit and pins what it builds.

(chartbook-lineage)=
## chartbook lineage

```console
chartbook lineage [--project-dir PATH] [--check] [--rehash] [--json]
```

Show where this pipeline's data comes from, and check it, all the way up. It starts from the lockfile: each snapshot the pipeline is pinned to, then the snapshots those were pinned to, as each recorded them when it was made, and so on. Every step of the way is a hash, and each is checked:

- the snapshot named is in the store, and can be read;
- what was pinned from it is what it holds: each asset at its hash, for this pipeline's lockfile; for a snapshot upstream, the hash it recorded over everything it pinned, made again from the snapshot it names;
- each snapshot's recorded pins cover every dependency its own manifest, kept with it in the store, declares;
- each asset of each snapshot is in the store.

```console
$ chartbook lineage
acme/forecast (this folder)
├── fred: acme/fred 49780a2, made 2026-10-16 23:51:46 UTC
└── rates: acme/rates 49780a2, made 2026-10-16 23:51:46 UTC
       gap: its manifest declares the dependency 'fred', and the snapshot records no pin of it: it was made before snapshots checked their pins, or from a lockfile that did not list it
2 snapshot(s) upstream; 1 gap(s).
```

A snapshot met twice is walked once and marked "shown above". A `git` dependency is pinned from its clone, not from a snapshot, so the walk stops there. What the walk reads was written by whoever can write to the store, so a record that is not what ChartBook writes is a gap where it is met ("a record that cannot be read"), never an error that stops the walk; a snapshot that is there and does not hold what was pinned is shown as such. Model labels are resolved from the snapshots the walk has read, or by their hash among the store's objects; where several objects share a label's start, the one that gives the recorded hash is taken. `--rehash` reads those versions too. By default `store gc` lets old lineage go, keeping what work needs now; a snapshot upstream it removed is shown as not in the store, and `store gc --keep-lineage` keeps a lineage whole. Each snapshot's line gives its tags, if any, and says how its own lineage was checked when it was made, as its record says (`built_with.lineage`): "pins checked" for every snapshot made since snapshots check their pins, "lineage checked" for one made with `chartbook snapshot --deep`, "made before pins were checked" otherwise. Nothing is written.

| Option | Effect |
|--------|--------|
| `--project-dir PATH` | The pipeline (default: the current directory) |
| `--check` | Exit `1` if there is any gap: for CI |
| `--rehash` | Also hash every asset of every snapshot again, which reads all of their bytes |
| `--json` | Print the graph as JSON: each pipeline's `label`, `kind` (`working`, `snapshot`, `git`, `no_snapshot`, `nothing`, `missing`, `mismatch`, `unreadable`), `pipeline`, `commit`, `made_at`, `gaps` and `children` |

(chartbook-run)=
## chartbook run

```console
chartbook run [SCRIPT] [--force] [--snapshot [--complete]] [--frozen] [--remake] [--upstream] [--no-gc-reminder] [--check [--within DAYS] [--policy PATH] [--allow-untracked]] [--project-dir PATH]
```

Build this pipeline. It pins what the pipeline reads, runs its build, and looks for what the build was to make. A {ref}`snapshot <chartbook-snapshot>`, which is what your other pipelines read and the catalog shows, is a command of its own: a run makes none, and its last lines name the command.

```toml
[scripts]
build = "doit"
```

```console
$ chartbook run
ftsfr/rate_forecast: build
Ran build in 1 pipeline(s).
ftsfr/rate_forecast: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
```

`SCRIPT` is a name from {ref}`[scripts] <scripts>`. With none given it is `build`, the script that makes a pipeline's data current.

What `chartbook run` does for `build`, in order:

1. **Builds a `git` dependency that is not built yet**, in ChartBook's own clean copy of the commit.
2. **Pins what has no pin yet**, so this pipeline's code can read it: a folder you depend on from its newest {ref}`snapshot <chartbook-snapshot>`, a repository from that clean copy. A dependency named by its ID that the store has no snapshot of is built and pinned from its repository on the default host, as a `git` dependency is ({doc}`configuration`, `[resolve] default_host`).
3. **Runs this pipeline's `build`**, in its own directory. What the script prints is shown as it runs. If it fails, the command exits with the script's exit code.
4. **Looks for what `chartbook.toml` declares.** Whatever the manifest gives a `path` that a build is to write (a dataframe, a chart, a notebook, a model and its metrics file, a file), and the file of a DuckDB source, must be there now. One that is not fails the run, whatever the script exited with.
5. **Says what makes a snapshot of it.** It makes none itself: its last lines say to commit and then `chartbook snapshot`, and are the same whatever is committed.

(run-makes-no-snapshot)=
**A run makes no snapshot.** Building, and putting a build where other pipelines read it, are two things, and a run does the first. Most builds are of work in progress, and what is in the store is what somebody chose to put there. So the last lines of a run are the same whether or not everything is committed, on any branch, in a git repository or not:

```console
$ chartbook run
ftsfr/rate_forecast: build
Ran build in 1 pipeline(s).
ftsfr/rate_forecast: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
```

When the build is one to keep: commit, and {ref}`chartbook snapshot <chartbook-snapshot>`, which takes what is on disk, holds it against this build, and builds nothing again. What stands in a snapshot's way (a file that is not committed, a `chartbook.lock` the run wrote, a gap in the pins, a store that cannot be written) is said by that command, when it is typed. Where the run was given `--project-dir`, the command in the line has it too (`chartbook snapshot --project-dir /work/rate_forecast`). The catalog is named because it shows snapshots and nothing else: a pipeline that is built and has none is not in it. A pipeline that declares nothing a snapshot would hold is told nothing of snapshots; neither is a script other than `build`, nor a run with `--frozen`, which is for CI and for a store you may only read.

A run that must end with a snapshot is asked for one: `chartbook run --snapshot` (below). A plain run puts nothing of what it built in a store, and neither makes a catalog nor asks about one. (The one question a run asks is whether you trust a folder to run, once, the first time: below.)

(run-looks-for-what-was-declared)=
**A build that did not write what `chartbook.toml` declares is a failed run.** A script can exit `0` and have made nothing: a task that was skipped, a file written under another name, an output added to the manifest and not yet to the code.

```console
$ chartbook run
ftsfr/rate_forecast: build
Error: ftsfr/rate_forecast: its build did not write 1 thing chartbook.toml declares: forecast (./_data/forecast.parquet). Nothing after it was run.
$ echo $?
1
```

With `--snapshot`, no snapshot is made of it. What is looked for is what a snapshot would hold as a file: a path is written when it holds a file, so a folder with nothing in it, or a pattern that matches nothing, is not. The file of a DuckDB {ref}`source <sources>` is looked for too, since the build writes its tables into it (`source local (./_data/local.duckdb)`). A dataframe that is a table or a query in a source has no file of its own, and a page of prose kept in git (a note, a write-up) is not an output: neither is asked of a build. Only `build` is asked: another script may run before anything is built. The names are the ones a snapshot records (`forecast`, `chart/curve`, `model/ar1`).

`build` runs with `CHARTBOOK_BATCH=1` set; another script runs as interactively as the shell it was run from. In a batch run, `data.load` and the other readers read another pipeline only through its pin: an undeclared dependency or an unpinned dependency is refused. Explicit links are honored for development, and `--snapshot` refuses them. `--frozen` and CI ignore links. CI can set the variable too. See {doc}`../guide/depending-on-pipelines`.

In a fresh clone, `chartbook run` is the only command you need: there is no `chartbook pin` to remember first.

(run-asks-to-add)=
**A read of a pipeline that is not declared: the run offers to add it.** You write the read, and run. The build's read is refused, as ever, since nothing in `[dependencies]` names that pipeline; and where your store has snapshots of it, the run asks:

```console
$ chartbook run
ftsfr/rate_forecast: build
…
ftsfr/rate_forecast: its code reads from a pipeline that chartbook.toml does not declare:
  ftsfr/fed_yield_curve   (in your store: 2 snapshots, the newest of 4f2a91c)
Add it to [dependencies] and build again? [Y/n]: y
Added to [dependencies] in /work/rate_forecast/chartbook.toml: "ftsfr/fed_yield_curve" = {}
ftsfr/fed_yield_curve: 3 pinned
  From its snapshot at 4f2a91c, made 2026-11-19 14:02 UTC.
Wrote chartbook.lock.
ftsfr/rate_forecast: build
Ran build in 1 pipeline(s).
ftsfr/rate_forecast: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
```

Yes does what {ref}`chartbook add <chartbook-add>` does, and builds again. The read is found when the code makes it; nothing reads your source for names. One pipeline is asked of at a time: a build stops at the first read it is refused, so a second is asked of when the build is run again.

(not-in-your-store)=
**What it reads is not in your store: the run lists what to build, in the order to build it.** A class with no shared store, a new laptop: the lockfile pins snapshots that this machine's store does not have, and each of those was built from others it may not have either. The run stops before anything is built and says all of it, each pipeline after everything it reads, with what to type:

```console
$ chartbook run
Fetching https://github.com/ftsfr/he_kelly_manela, to see what ftsfr/he_kelly_manela reads in turn.
ftsfr/report cannot be built yet: 2 pipelines it reads are not in the store at /Users/x/.chartbook/store.
Build them in this order, with the commands below, one at a time. Each ends with a snapshot, which is what the next one reads.

1. ftsfr/he_kelly_manela at 7802799    https://github.com/ftsfr/he_kelly_manela
     git clone https://github.com/ftsfr/he_kelly_manela /work/he_kelly_manela
     git -C /work/he_kelly_manela checkout 7802799a41c2
     chartbook run --snapshot --project-dir /work/he_kelly_manela
2. ftsfr/fed_yield_curve at 0db8051    ../fed_yield_curve (a folder on this machine); reads 1 above
     git -C /work/fed_yield_curve checkout 0db8051e3f7b
     chartbook run --snapshot --project-dir /work/fed_yield_curve

Then here again:
     chartbook run --project-dir /work/report
Where a store is shared, nothing has to be built: point CHARTBOOK_STORE at the one that has them, or wait for its sync to finish.
```

- **What is on the list:** a dependency with no snapshot to pin, and one that is pinned where the store has neither the pinned snapshot nor a build of yours of that commit. A build of yours that is there and does not meet the pins is not on it: that is said {ref}`as it is <a-build-of-your-own>`, with `chartbook pin --update` as the way to read your build.
- **It goes up.** For each pipeline on the list, its own `chartbook.toml` and `chartbook.lock` at the commit to build are read, and what *it* reads that the store lacks comes before it. A folder a `path` entry names is asked through git for those two files, and is not changed. A repository is fetched into ChartBook's git cache, as a `git` dependency is, and nothing of it is checked out; a fetch that receives nothing for 30 seconds is given up.
- **A clone you already have is read where it is.** A repository whose clone sits beside this pipeline's own (a folder named as `git clone` names it, whose `origin` is that address; in whatever letter case the disk has it, where the disk takes either), or that *is* this pipeline's own repository, is not fetched: its files are read from the clone at the commit to build, and its line says to build there (`../fed_yield_curve (a clone of https://…)`). A repository that wants a password cannot be fetched from here at all, and a class has its clones side by side. A folder is taken for a clone only by its `origin`, never by its name or by the ID of a pipeline in it; where nothing records a pipeline's address, a clone beside is its own when its `origin` gives that ID (`https://github.com/acme/rates` is `acme/rates`). A clone that lacks the commit gets a `git fetch` line first (`--unshallow` for a shallow one), and one with no commit yet a `git pull origin HEAD`; its folder in the clone is then taken from where the clone has the pipeline now, and the line says so.
- **A pipeline is listed once for each commit of it that is wanted.** What two pipelines read is one line, and each names it (`reads 1 above`). A read with no pin is met by any line of that pipeline; and where one reader has no pin and another pins the very commit that would be built, the one line is the pinned one.
- **A line says what is known, and no more.** It may lack its commit (never pinned: any commit of it will do), its address (`its repository is not recorded`: a snapshot made in a repository with no remote records none), or what it reads in turn (`What it reads in turn is not known: its repository could not be fetched (…)`). For a folder on this machine that git will not read, the reason is git's: a repository git does not trust (another user's; on Windows, any on a network share) is said to be one, and its line is the `git config --global --add safe.directory …` command that makes git trust it, given once for a repository, and no other: git reads nothing of such a repository, neither the commit it is at nor whether it is this pipeline's own, so how to build what is in it is said by the list made after that command, with the last command of this one. A line that reads such a line waits for it, and is given no command either. (Where a repository's name holds what a shell on Windows reads even inside quotes, there is no such command, and the line says where git's own is.) And git that could not be run is said so.
- **A line is one command, the same in every shell.** None enters a folder, and none is joined to another with `&&`: a command names the folder it works in (`git -C FOLDER …`, `chartbook run --snapshot --project-dir FOLDER`). So the lines are the same in a POSIX shell, in `cmd.exe`, in PowerShell and in Git Bash, and you stay in the folder you are in. The last line is the command you typed, with this pipeline's folder. Type them one at a time. Pasted together, each runs whatever the one before it did: a build after a checkout that failed builds the commit its folder is on, and makes a snapshot of that. What is read through a pin is safe from it, since a pin is met only by the same file or, for a dataframe, the same rows. A pipeline that was never pinned takes the snapshot that was made, and the line of its pin says of which commit. Each command runs in the environment you are in: where a pipeline has one of its own, enter its folder and type its `chartbook run --snapshot` there.
- **Every command can be pasted, from any folder, in the order given.** A folder is named whole, and a repository is cloned beside this pipeline's own, once, under a name that is free. A commit in a command is its first twelve digits. A pipeline in a folder of its repository is built in that folder, and the checkout is made at the repository's top (`git -C REPOSITORY checkout COMMIT`, then `chartbook run --snapshot --project-dir FOLDER`); a line with no pin, in a repository a line above has left on another commit, checks out the commit it was read at. One with no `build` script, which commits what it declares, is given `chartbook snapshot` (`chartbook snapshot --as-is` where a file it declares is not committed); so is a folder that was never pinned, has nothing uncommitted, has every declared file on disk and is what the last `chartbook run` there built (`built already`), since a build may take an hour. On Windows a folder is in double quotes, which `cmd.exe`, PowerShell and Git Bash all read. A line there is given no command, and says so, where one would hold what a shell reads even inside quotes: a `$` (but one at the end of a longer name, as in a share named `home$`), a backtick, a `!`, a `"` of the plain kind or of a word processor's, a `%` that does not begin the two digits a web address writes a sign with (`%20`) or that, with another, encloses the name of a variable, and, in a word with no space in it, a `&` or a `^`: PowerShell hands such a word on without its quotes, and a command that is a batch file reads them. An address in a lockfile is anyone's, and so is a folder's name in a repository that was cloned: `git clone "https://…/$env:TOKEN"` would send the token where the address says, and a folder named `$(…)` would be run. The line says what to make by hand, and the last line is given so too. A network folder is written with forward slashes (`"//server/share/…"`), which git, ChartBook and all three shells take: Git Bash reads the two backslashes of `"\\server\…"` as one.
- **No command moves this pipeline's own repository.** A pipeline in the same repository, wanted at another commit, is built in a worktree of that commit: `git -C REPOSITORY worktree add REPOSITORY-at-COMMIT COMMIT`, then `chartbook run --snapshot --project-dir` with its folder there. Your checkout stays on its branch. A worktree of that name that is there, on that commit, is used as it is. One that git does not trust yet (on Windows, any on a network share, until git is told to) is taken by its name, and its line begins with the command that makes git trust it. A folder of that name that is anything else is passed by, for `REPOSITORY-at-COMMIT-2`.
- **A repository that does not hold the pipeline is not on the list.** Where an entry's `repository` is another pipeline's, the pin's own words say so (`has no snapshot of acme/beta made in https://…`), and nothing says to build there. A manifest that cannot be read is still its folder's (the line names the folder, and that pipeline's own run says what is wrong with it), and in a repository of more than 200 manifests the line says how far the search went.
- **Whose text it is.** A lockfile is anyone's. An address in it is printed, and fetched, only if it is a plain web address (`https://…`), which is all a snapshot records; a pipeline's name only if it is an ID; and everything is shown without control characters and quoted for the shell.
- **Pipelines that are not in the store and read each other have no order to be built in.** That is an error, in the words of any cycle: which pipelines, and for each step the file it was read from.
- **What the run builds by itself is not on the list:** a `git` dependency; one named by its ID where `[resolve] default_host` says where to clone it; and, with `--upstream`, a folder a `path` entry names that was never pinned. Where every line is such a folder with a `build` script, the list's last lines offer `chartbook run --upstream`.

{ref}`chartbook pin <chartbook-pin>` prints the same list. `chartbook pin --update` does not: it asks for the newest snapshot of each, which is not the commit a pin names. `chartbook pin --check` and `chartbook run --frozen`, which fetch nothing (but for a `mode = "results"` dependency `--frozen` reads from git), say what this pipeline itself lacks and that `chartbook run` lists the rest.

It asks only where yes can work. With no one there to answer (a script, a pipe, CI), with `--frozen` or `--snapshot`, for a read made from another pipeline's folder, for a name two pipelines in the stores share, for an ID two repositories claim, and for a pipeline the stores have no snapshot of (a folder or a repository, which is declared by hand), there is no question: the build's own error stands, and it names the entry to write, and `chartbook add` where the store has the pipeline. Keys pressed while the build ran do not answer the question: they are discarded before it is shown.

**Only in a folder you trust to run.** A build script is code. In a pipeline you have not trusted to run, you are asked first when you are at a terminal (`y` trusts it, Enter stops; {ref}`chartbook trust <chartbook-trust>`). Where no one is asked, `chartbook run` stops before anything runs, naming the folder and {ref}`chartbook trust <chartbook-trust>`; catalogs have no runnable members. A pipeline trusted to render only is refused the same way. A project `chartbook init` made is trusted as it is made, and under `CI` the checkout is.

**It never builds in a folder this pipeline depends on, and never reads one**, unless you say `--upstream` (below). A `path` dependency is a folder somebody works in. They may be half-way through a change. This pipeline reads the snapshot it pinned, not what is in that folder, so building there would disturb its owner and change nothing this pipeline reads. That folder is its owner's to build, and to declare ready with `chartbook snapshot`. If its owner has made no snapshot yet, `chartbook run` stops and says so.

**Unless you say `--upstream`, for folders that are yours.** With `--upstream`, a `path` dependency on this machine that has no snapshot to pin, and is not pinned yet, is built first and snapshotted after its build succeeds, so that this pipeline can pin it; and so is each of its own, as far up as they go, each before what depends on it. The run says which first:

```console
$ chartbook run --upstream
Upstream with no snapshot to pin, built and snapshotted first:
  ftsfr/fed_yield_curve    in /work/fed_yield_curve
ftsfr/fed_yield_curve: build    in /work/fed_yield_curve
ftsfr/fed_yield_curve at 4f2a91c: 3 asset(s) in the store
Snapshot made: 6 files, 23.0 MB, for what depends on it in this run to pin.
ftsfr/rate_forecast: pinning what it depends on
...
```

Before anything runs, each upstream must be trusted to run, as this pipeline must (at a terminal you are asked, with each upstream marked as one; elsewhere an untrusted one stops the run), must have a `build` script, and must have everything committed, since a snapshot is labelled with its commit; and the dependencies, the upstreams' too, must form no cycle. Its build must leave its committed files as they were, and its commit where it was. A pipeline of the run itself, in a catalog, that another pins by path and that has no snapshot is snapshotted after its build the same way. Builds that end in a snapshot of one folder take turns, across runs (an upstream of two runs, a catalog member, the owner's own `chartbook run --snapshot`): a run that has to wait says so, an upstream that has a snapshot by its turn is not built again, and a folder that changed while it waited is not built. A lockfile its pin wrote in its folder is said, to commit there. The first that fails stops the run, and nothing that depends on it is built. An upstream that has a snapshot, or that this pipeline has pinned already, is not built again. `--upstream` is not taken with `--frozen`, and is for `build` only. A `git` dependency, and one named by its ID got from its repository, is built in ChartBook's own copy and pinned from it whether or not you say `--upstream`.

**It never moves a pin.** If the other pipeline's owner has made a newer snapshot, this one is still built against the one it pinned, and you are told:

```console
$ chartbook run
ftsfr/rate_forecast: pinning what it depends on
ftsfr/fed_yield_curve: 2 already pinned, 1 changed upstream since it was pinned
  changed upstream: ftsfr/fed_yield_curve:treasury_rates
chartbook.lock is unchanged.
1 pinned asset(s) have changed upstream. `chartbook pin --update` moves the pins.
ftsfr/rate_forecast: build
Ran build in 1 pipeline(s).
ftsfr/rate_forecast: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
```

To build against the newer snapshot, run `chartbook pin --update` and then `chartbook run`. The lockfile changes only when you ask it to, so it only ever changes in a commit you meant to make.

**A `git` dependency is built once.** Nobody works in ChartBook's copy of a commit, so there is nothing to disturb. Its `build` runs in a writable copy of the checkout, under `~/.chartbook/git/work/`, and that is how data the repository builds, and does not commit, comes to be there to pin. That build needs whatever it needs: its tools, its credentials, its network.

**That is running the repository's code, with your environment.** Add a `git` dependency only from a repository you would run code from. `chartbook pin` by itself runs nothing, and pins nothing a repository's manifest declares outside the repository's own files: an absolute path, a `..` or a symlink that reaches out is reported as `outside the repository` and left alone.

```console
$ chartbook run
ftsfr/ref_data: build    in /Users/you/.chartbook/git/work/gitlab.example.org/ftsfr/ref_data/4f2a91c0…
ftsfr/rate_forecast: pinning what it depends on
ftsfr/ref_data: 3 pinned
Wrote chartbook.lock.
ftsfr/rate_forecast: build
Ran build in 2 pipeline(s).
ftsfr/rate_forecast: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.

$ chartbook run
ftsfr/ref_data: built already, at 4f2a91c
ftsfr/rate_forecast: build
Ran build in 1 pipeline(s).
ftsfr/rate_forecast: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
```

Nothing builds it a second time by itself. Two things do, both on purpose:

| You want | You run |
|---|---|
| The same code, and fresh data it pulls from outside | `chartbook run --force`, then `chartbook pin --update` |
| Newer code | `chartbook pin --update`, then `chartbook run` |

`run` stays at the commit in `chartbook.lock`. A `git` dependency that commits its data and has no `build` script is not built and not mentioned.

**Build, and snapshot: `--snapshot`.** `chartbook run --snapshot` makes a {ref}`snapshot <run-then-snapshot>` after the build, in the same command: it refuses to build with anything uncommitted, and it fails where no snapshot can be made. For a nightly job, and for building somebody's pipeline at the commit a lockfile names ({ref}`a build of your own <a-build-of-your-own>`). After its snapshot, one line says what `chartbook store gc` would clear, as `chartbook snapshot` says it (`--no-gc-reminder` silences it). The store keeps its snapshot complete or as an increment, as it does one that `chartbook snapshot` makes, and the line says which ({ref}`complete, or kept as an increment <snapshot-complete-or-increment>`); `chartbook run --snapshot --complete` keeps it complete and says where its folder is. `--complete` goes with `--snapshot`: a plain run makes no snapshot, and refuses the option (``--complete goes with --snapshot: `chartbook run --snapshot --complete`.``).

**Check without building: `--check`.** `chartbook run --check` runs nothing: it checks the manifest and the folder, for CI, and has {ref}`a section of its own <chartbook-check>`. It goes with `--within`, `--policy` and `--project-dir`, and with no script but `build` and none of the options above.

**Another script.** `chartbook run test` runs `test` in this pipeline, and that is all it does. Only `build` pins, only `build` reaches what the pipeline depends on, and only `build` is followed by the look for what was declared and by the lines that name `chartbook snapshot`.

**Run it in a pipeline.** A catalog lists stored snapshots and runs no code: in a catalog's folder, `chartbook run` says so and stops.

**What it is not.** It is not a task runner. A script is one string. Scripts do not depend on each other, and there are no retries, no schedule and no history. What is out of date inside a pipeline is for the pipeline's own tool to decide (doit, Make, Snakemake); `chartbook run` runs that tool every time.

A script is run by `bash`, or by `sh` where there is no `bash`, and stops at the first command in it that fails; a pipe fails where any command in it fails (`pipefail`), so `make | tee build.log` stops where `make` does. A command a later one cuts short on purpose (`zcat big.gz | head`, `... | grep -q x`) then fails the build with exit 141 (SIGPIPE), which the run says: end it with `|| true`, or put `set +o pipefail` before it. On Windows it is run by `cmd`: a script of one line as it is, and one of several lines as a batch file that stops at the first line that fails, with that line's exit code; there a line that runs another batch file (`conda activate`, which is `conda.bat`) must begin with `call`, or nothing after it runs. `cmd` takes no network folder (`\\server\…`) as the folder it works in, and a pipeline on a drive letter that is such a folder (a home folder on a network, say) is in one: its script is run from the drive letter the share is connected under, which is found by itself. Where the share has no letter, the run stops before anything is built, and the message says how to connect one (`net use`).

**`--frozen`.** Pin nothing and write nothing before the build but the store's note that this machine reads these pins, so that `store gc` on another machine keeps them: not the lockfile, no object, and no `git` dependency is fetched or built, with one exception: a `mode = "results"` dependency's claims and tables that the store lacks are read from git at the pinned commit, checked against the lockfile's hashes and put in the store, since the build reads them and no build of the dependency makes them. A plain read in your code (`chartbook.claims.get`, `chartbook.tables.get`) does the same where the store lacks them: a `path` dependency's are read from that folder's git at the pinned commit, with nothing fetched, and a `git` dependency's from ChartBook's clone, fetched once where the clone lacks the commit; either way only bytes whose hashes are the lockfile's go in the store. `chartbook pin --check` and `chartbook lineage` stay offline and say such a pin is not in the store. `chartbook audit`, `chartbook run --check` and `chartbook claims check-tex` read it from git at the pinned commit into a scratch copy they throw away: nothing fetched, nothing written. Where git on this machine lacks that commit, `run --check` and `claims check-tex` do not check what cites it and say so in a `warning:` line naming what fetches it (`chartbook pin` for a `git` dependency, `git fetch` in the folder for a `path` one), and pass; `audit` lists it among the lockfile's problems. A pinned table's display file that no snapshot holds is a `warning:` line here and in `pin --check`, not a failure: only a read of that file (`tables.path()`) fails. The first time, the check's line ends `Nothing written but the store's note that this machine reads these pins.`; once the note names them all it ends `Nothing written.`; and where the store cannot be written it says the note could not be, on stderr, and builds all the same. The build runs only if `chartbook pin --check` would pass; otherwise nothing runs and the problems are listed. `--frozen` and `--snapshot` are one or the other.

**`--remake`.** An asset `chartbook.toml` marks `keep = true` cost something to make ({doc}`../guide/keeping-costly-outputs`). When one is not on disk while the store has a version of it, `build` stops before anything runs, in a catalog before any member's build, and says the two ways on:

```text
Error: acme/docs: embeddings is kept, and is not on disk (./_data/embeddings.parquet). The store has its version from 4f2a91c, made 2026-09-30 14:02 UTC.
  chartbook restore           puts it back
  chartbook run --remake      runs the build without it, which makes it again
Nothing was built.
```

{ref}`chartbook restore <chartbook-restore>` puts the bytes back (for an upstream of `--upstream`, `chartbook restore --project-dir` its folder), and `--remake` runs the build without them, which makes the asset again; it covers every kept asset at once, so to remake one and keep another, restore the other first. The line names the command as it was typed, with `--remake`: `chartbook run --snapshot --remake` after a `chartbook run --snapshot`. A first build, with no version in the store, is not stopped, and a kept asset that is on disk stops nothing: to remake one on purpose, delete the file, then `--remake`. The stop covers the pipeline and any upstream pipelines the command builds; a `git` dependency built in ChartBook's own copy is not stopped. A version whose bytes are not in the store is nothing to put back, so it stops nothing either.

```console
$ chartbook run --frozen
ftsfr/rate_forecast: 4 pin(s) of 1 dependency, all in the store. Nothing written.
ftsfr/rate_forecast: build
Ran build in 1 pipeline(s).
```

(chartbook-check)=
### run --check

`chartbook run --check` goes with `--within DAYS`, `--policy PATH` and `--project-dir PATH`, and with nothing else of `chartbook run`.

The CI gate: {ref}`chartbook run <chartbook-run>` told to run nothing. It checks the manifest and the folder in seconds, builds and pins nothing, and asks for more than a run does of its own build: a policy's fields, a license's date. (Until 0.6.0 this was `chartbook check`, which now says where it went.) It exits `0` on a healthy project and `1` when it finds any of:

- **a missing required field** — a field the policy requires that is absent or empty (with no policy given, the recommended fields are only warnings; see below);
- **a broken path** — a `docs_path`, a note's `path`, `readme`, `logo` or `favicon` pointing at a file that does not exist: what is kept in the repository. (An output that is not built is listed, and is no problem: below.) Or an asset's `path` that names a file or folder with `[`, `?` or `*` in its name (`./_data/[raw]`), which a reader would take for a pattern: rename it;
- **a dependency that cannot be found** — an entry of {ref}`[dependencies] <dependencies>` whose `path` is not a directory with a pipeline's `chartbook.toml` in it, or a `depends_on` naming an asset that the other pipeline does not declare. A `path` whose folder is not on this machine, and that `chartbook.lock` pins with every pin in the store, is a warning instead (another machine's folder: the pipeline builds here with `run --frozen`), and either way the message gives the entry that names it by its ID;
- **an expiring license** — a dataframe whose `license_expiration` has passed, or falls within `--within` days;
- **a name the site does not take** — a `[project]` `name`, `maintainer` or `copyright` that `chartbook docs build` would stop on, since each is written into the site's configuration ({doc}`configuration`), with the build's own hint;
- **a build tool's task that says `chartbook build`, which is gone** — in the pipeline's `dodo.py`, `Makefile` or `justfile` (the file of the tool its build command runs), as a pipeline written before 0.4.0 has to render its site; reported on the `build` field, since that task now fails (the command was removed in 0.4.0): the command that renders the site is `chartbook docs build -f`.

A project whose `[project] requires_chartbook` this ChartBook does not meet is not checked: the command stops first, as every command that acts on the manifest does, and says how to install one that meets it.

Each finding is one line naming the manifest, the table and the field, so a CI log is enough to fix it. A manifest that does not load (a value of the wrong type, a dataframe or chart with no write-up) is not checked further: the check stops on that one line, which names the file, the table and the key in the same way, and exits 1.

```console
$ chartbook run --check --policy ../catalog
chartbook.toml: [charts.repo_rates] units: required by the policy in ../catalog, but missing or empty
chartbook.toml: [dataframes.crsp_bonds] license_expiration: license expires on 2026-11-02 (in 22 days, inside the 30-day window)
chartbook.toml: [dataframes.repo_public] path: not built yet: /work/repo/_data/repo_public.parquet

2 problem(s) found in 1 file(s). 1 output is not built yet, which is no problem.
```

| Option | Default | Effect |
|--------|---------|--------|
| `--project-dir PATH` | `.` | Pipeline to check |
| `--within DAYS` | `30` | How far ahead a license expiration counts as a failure. `0` fails only on licenses already expired or expiring today |
| `--policy PATH` | — | Take required fields, review rules, and unit rules from the `[policy]` table of this file (a catalog's `catalog.toml`, its directory, or any TOML file with a `[policy]` table) |
| `--allow-untracked` | `false` | Allow git-untracked claim files during local drafting instead of failing the git-tracking check |

**Which fields are required.** A pipeline uses its own `[policy]`, with the machine catalog's policy as a fallback. `--policy FILE` explicitly replaces it. A field a `[policy.required]` list names fails the check when it is missing; one `[policy.recommended]` lists, or ChartBook recommends for a kind the policy leaves out, is a `warning:` line and never fails it. With no policy anywhere, nothing is required. A write-up is the one exception: a dataframe or chart whose `docs_path` or `docs` is empty fails the check whatever the policy, since the format itself requires one. Catalogs compare snapshot metadata with their policy on the Diagnostics page; `chartbook run --check` is a pipeline command.

```console
$ chartbook run --check
warning: chartbook.toml: [project] repo_url: recommended, but missing or empty
warning: chartbook.toml: [charts.repo_rates] units: recommended, but missing or empty
chartbook.toml: OK (1 pipeline(s), 1 dataframes, 1 charts, 0 notebooks)
```

The policy's `[[policy.reviews]]` and `[policy.units]` rules are checked too, and any finding fails the check: a rule covers the pipeline's own assets and the dependency assets `chartbook.lock` pins.

A missing build script is named `[scripts] build`. `[project] build`, the old place, is still read and counts as well, here and for a policy's `project = ["build"]`.

**License dates** are ISO dates (`license_expiration = "2026-12-31"`, or a bare TOML date). An empty value, `"N/A"`, `"None"` and `"Never"` mean the license does not expire. Anything else that is not a date is itself reported, because a gate that cannot read a date cannot vouch for it.

**An output that is not built is no problem.** Data files, rendered charts, executed notebooks, models and a source's DuckDB file are what a pipeline *produces*, and they are usually not in git. A CI job that checks out the repository without running the pipeline, which is every job for a pipeline whose data needs a subscription, has none of them. Each is listed as `not built yet` and counted as nothing, and everything that lives in the repository is still checked: required fields, license dates, write-ups, notes, the README, the logo. (Until 0.6.0 this was `chartbook check --skip-outputs`, which left them out; the option is gone, since it is how the check always is.) A build that did not write what it declares is caught where a build is: `chartbook run` fails on it, on each of these kinds. The lines are on stderr, as a warning is: what is on stdout is a problem to mend, or the line that says there is none.

```console
$ chartbook run --check
chartbook.toml: [charts.repo_rates] path: not built yet: /work/repo/_output/repo_rates.html
chartbook.toml: [dataframes.repo_public] path: not built yet: /work/repo/_data/repo_public.parquet
chartbook.toml: OK (1 pipeline(s), 1 dataframes, 1 charts, 0 notebooks; 2 outputs are not built yet)
Nothing is built yet: `chartbook run` builds it.
```

```yaml
# .github/workflows/check.yml
- run: pip install chartbook
- run: chartbook run --check
```

**Dependencies.** For each `path` in `[dependencies]`, the check looks for a pipeline there and reads its `chartbook.toml`, nothing more. So a pipeline that depends on `../fed_yield_curve` needs that directory checked out wherever the check runs. A `git` dependency is looked at where `chartbook pin` has fetched it, at the commit `chartbook.lock` names. The check never uses the network: if the dependency has not been fetched on this machine, it says so in a `warning:` line and does not fail. A dependency named by its ID, or a `path` dependency that is there, with no pin in `chartbook.lock` yet draws a `warning:` line too: `chartbook pin` pins its newest snapshot, as the first read of it does, and so does `chartbook run` (the build). A fresh clone is in that state on purpose, and {ref}`pin --check <chartbook-pin>` and `run --frozen` are the gates that fail on it. A `depends_on` that names a pipeline `[dependencies]` does not declare stops the manifest loading, so `check` fails on it.

**IDs that changed.** A pipeline's ID can change, when it gets a git remote or a `[project] id` ({ref}`Pipeline Identity <pipeline-identity>`), and its snapshots are then made under the new one. The check warns, naming what to write, when a catalog's `[pipelines]` key is not what the pipeline in that folder calls itself now (the catalog shows only the snapshots made under the key), and when a dependency named by its ID, with no `commit`, is a pipeline whose folders on this machine all call themselves something else now (the dependency stays at the last snapshot made under the old ID). Its folders are the catalog's own under that ID and those a store on this disk notes its newest snapshots were made in, each only if it is a checkout of the repository those snapshots record; a store at a URL is not read, since the check uses no network, and then nothing is said. It also warns when a pipeline's `[project] repo_url` and its git remote name two repositories, since its ID is then `repo_url`'s, and says what it would be without it.

```console
$ chartbook run --check
chartbook.toml: [dependencies."ftsfr/fed_yield_curve"] path: directory not found: /work/fed_yield_curve
chartbook.toml: [models.rate_forecaster] depends_on: 'crsp:dataframe/ratingz' names a dataframe that the pipeline 'ftsfr/crsp' does not declare. Its dataframes are: ratings, returns
```

**One file of a set.** A dataframe whose `path` names one file, beside files named the same but for a number or a date, draws a warning that gives the glob that names them all:

```console
$ chartbook run --check
warning: chartbook.toml: [dataframes.transcripts] path: _data/transcripts_2026.parquet may be one file of a set: no asset declares the 12 files beside it named the same but for a number or date (transcripts_2014.parquet … transcripts_2025.parquet). If they are one dataset, write path = "_data/transcripts_*.parquet".
chartbook.toml: OK (1 pipeline(s), 1 dataframes, 0 charts, 0 notebooks)
```

It is meant to say nothing where nothing is wrong, so it asks a lot before it speaks:

- Only the file's own folder is looked at.
- A sibling's name differs from the file's only in its runs of digits (`2026`, `20261027`) or dates with `-` or `_` between their parts (`2026-10`, `2026_10`), each with as many digits in each part: `2026-10` stands beside `2025-12`, not beside `2025` or `2026-9`, and `yields_10y` beside `yields_30y`, not beside `yields_2y`.
- At least one run that differs is a date or a number of two digits or more. `results_v2` beside `results_v1`, or `data.h5` beside `data.h4`, is more often a version or a format than a part, and is passed by; so is `part_1` beside `part_2`.
- A file that a path of the manifest names already, a dataframe's, a model's or a glob's, is not counted, and there must be two or more that no path names.

Where more than one run differs (`transcripts_2026_q4` beside the other quarters of 2024 to 2026), each is a `*` in the glob (`transcripts_*_q*.parquet`). Where a `*` would take in a file that is not one of them, such as `transcripts_sample.parquet`, the glob has a `[0-9]` for each digit instead (`transcripts_[0-9][0-9][0-9][0-9].parquet`). Models are not looked at: a model's path is a file or a folder, never a glob.

The check reads metadata and looks at whether files exist. Of a data file it opens only a built parquet file's own description of its columns, for the warning below of the column pandas makes of an index; it reads no rows, so it says nothing about row counts, nulls or schemas.

**A lockfile the manifest does not ask enough for** is a problem. `chartbook.lock` in the version this ChartBook writes cannot be read by one from before 0.7.0, which says only which version it reads; given a `requires_chartbook` it does not meet, it says what to install. `chartbook pin` raises that line when it writes such a lockfile. A manifest that was put back, or merged from a branch that had not moved, or left by a `chartbook run` (which writes no manifest), is caught here: `[project] requires_chartbook: ">=0.6.0" admits a ChartBook that cannot read chartbook.lock …. Write ">=0.7.0" (\`chartbook pin\` does)`, where the command is named only if it can rewrite the line. A manifest without the key is not held to any version, nor is one whose lockfile git ignores and whose manifest it does not.

**Warnings, not problems.** Nothing said with `warning:` fails the command. Besides those about IDs that changed (above), these are: a recommended field that is missing when no policy is given, a task that says `chartbook build`, which is gone, in a pipeline with no build command (the warning gives `chartbook docs build -f` in its place), a `git` dependency that has not been fetched here, a `path` dependency whose folder is not on this machine and whose pins are all in the store, a `path` dependency in another git repository than the pipeline's own, or in none (it works on this machine only, and the message gives the entry that names it by its ID), a dependency that has no pin yet, a `chartbook.lock` this version cannot read (no dependency is then said to be unpinned on its account), a model label whose version is not on this machine (it may be in the store of the machine that made it), a model that is out of date, trained on inputs that have since moved (`chartbook run` retrains it), a dataframe's path that names one file of a set (above), and a dataframe whose file has the column pandas makes of an index with no name, `__index_level_0__`: where it holds row positions, they shift when a pull has more rows, and no rebuild then has the rows a pin of it names (`to_parquet(index=False)` drops it; `reset_index()` keeps it as a column with a name).

**Trust.** The check reads and runs nothing, so it works in any folder, trusted or not. When the folder is not trusted to run ({ref}`chartbook trust <chartbook-trust>`), its last line says so, and what `run` and `docs` would do there, and names the command.

## chartbook index

```console
chartbook index diff BEFORE AFTER [--json] [--exit-code]
```

Say what changed between two builds, from the `index.json` each wrote beside its site. `BEFORE` and `AFTER` are two `index.json` files, or the folders that hold them. Records are matched by kind and ID; the two are compared as published, so a build directory's full index and the site's compare as equals, and `generated_at` is ignored.

```console
$ chartbook index diff docs-main/ docs/
Added 1:
  Chart ftsfr/fed_yield_curve:chart/curve_slope
Changed 3:
  Dataframe ftsfr/fed_yield_curve:treasury_rates: data changed
    content_hash: sha256:2c7ffc38b1c1… -> sha256:9ab40d12e77e…
    row_count: 17043 -> 17044
  Model ftsfr/rate_forecast:model/rate_forecaster: out of date; pins moved
    stale_inputs: [] -> ["fed_yield_curve:treasury_rates"]
  Pipeline ftsfr/fed_yield_curve: assets changed
```

A changed record is described in a reviewer's words: *data changed* (a content or definition hash, a size, a row count, columns or files; a chart or a notebook says *rendered differently*, since each is a rendering of its dataframes), *pins moved* (a dependency's pinned hash, on a pipeline; or a model's pinned inputs), *dependencies changed* (a dependency added, removed or relocated without a pin moving), *N new version(s)* and *N version(s) gone*, *labels moved*, *out of date* or *up to date again*, *scores changed*, *trained on other data*, *assets changed*, *inputs changed*, *moved*, *write-up changed*, *data reaches further* or *less far* (a dated dataframe's last date), *source changed* (a pipeline's code, write-ups or manifest changed: by a commit, or by an edit not yet committed, which the index dates by the file's time), and *declared differently* with the fields, for what the manifest declares. Under the line: the hashes and row counts, the columns added or gone, the versions new or gone, and the inputs out of date, whole. A different `root` or `schema` between the two files is said first: they may not be the same site, or not written the same way. `--json` prints the same as JSON, each changed field with its value before and after, for a script or a bot that comments on a pull request. `--exit-code` exits `1` when the two differ, as `git diff --exit-code` does, so CI can ask "did this change what the site says?". This is the first reader of the index ({design}`index-schema`, "What this unblocks").

**Across a commit, a pipeline always says *source changed*:** its `code_changed_at` moves with every commit that touches `src`, `docs_src` or the manifest, so `--exit-code` is `1` for any two builds on either side of one. That is a fact; read it as such.

**Two things that look like changes and are not.** A chart file that Plotly writes without a fixed `div_id` has a fresh id in it on every render, so its hash moves with nothing changed; pass `div_id=` to `write_html` (the examples and the template do; ChartBook's own plotting helpers always do). An executed notebook's HTML carries ids and times from the run, and moves on every render; read *rendered differently* on a notebook as the run, not the data. And a model's `versions`, `trained_with` and `stale_inputs` are read from the store of the machine that built the index, so two indexes from two machines differ in them for no change.

(chartbook-store)=
## chartbook store

The store keeps files under the hash of what is in them. It is a folder on this machine, a folder machines share (on a shared disk, or synced by a service such as Google Drive). A store in a bucket is not available in ChartBook 0.6.0: it has not been brought to this version's layout yet ({doc}`../roadmap`), and a command that meets one says so. It is where `chartbook snapshot` puts what a pipeline built, and where `chartbook pin` finds it.

It is at `~/.chartbook/store/`. To put it somewhere else, set `CHARTBOOK_STORE`, or add this to `~/.chartbook/settings.toml`, or to the organization's settings file (`/etc/chartbook/settings.toml`, or the file `CHARTBOOK_SYSTEM_SETTINGS` names), which every user on the machine shares and the user's file overrides:

```toml
[store]
url = "/a/bigger/disk/chartbook-store"
```

`chartbook store info` says which one this machine uses, and what set it.

**What is in the folder.** `snapshots/` holds one folder for each pipeline, and in it one folder for each complete snapshot: every file of that version, in its own place. `increments/` holds, pipeline by pipeline, the snapshots that are kept as increments: each folder there holds the files that one complete snapshot of its pipeline does not have, and its `_chartbook/INCREMENT.txt` names that one. `_chartbook/` holds ChartBook's own notes (of the lockfiles that pin what is here, of the folders snapshots were made from, and what is being written). `store.json` says which layout this is, and `README.txt` says all of this to whoever opens the folder.

**A store that ChartBook 0.5 laid out** has `pipelines/` at the top, and keeps each file once. This ChartBook reads it as it is: `chartbook pin`, `chartbook pin --update`, every read, the catalog, `store ls`, `store info` and `store verify` work in it, and the notes of lockfiles are written where it keeps them. It makes no snapshot in it and removes nothing from it. `chartbook snapshot`, `chartbook run --snapshot`, `chartbook store gc`, and a `store move` or `store import` that would write to it or remove from it, stop and say:

```text
The store at /Users/x/.chartbook/store has the layout of ChartBook 0.5, which this ChartBook reads and does not write. `chartbook store migrate` moves it to this version's; an earlier ChartBook will not read it afterwards.
```

Where the catalog names several stores, the command a message prints names the store it is about, since the bare command cannot tell which is meant: `chartbook store migrate --store team`. So do the messages of a move that was cut short, and of a folder with both layouts in it.

A plain `chartbook run` there builds as usual, and its last lines say why there is no snapshot. `chartbook run --snapshot` stops before it builds, and its message ends `Nothing was built.`

A folder with no `store.json` in which `pipelines/` holds a snapshot's folder, or `roots/` the note of a lockfile, is taken for such a store whose `store.json` has not arrived yet (a sync brings folders before files): it is read as one, a pin's note is written where 0.5 kept them, and no store is made over it. A command that would write data to it stops with a message of its own, which says what was found and the way out:

```text
The store at /shared/store has no store.json, and holds a roots/ folder with notes in it: what a store of ChartBook 0.5 holds, whose store.json may not have arrived yet (a sync that has not finished). Until it has, the folder is read as that store, and no data is written to it or removed from it. If it is no store of ChartBook 0.5 any more, remove roots/ from it and try again. If it is one whose store.json is lost for good, put one back that holds {"schema": "chartbook/store/v2"}.
```

A folder with both layouts in it is neither read nor written: a `store.json` that says this version's layout over a `pipelines/` folder with snapshots in it, or one that says the layout of 0.5 over a `snapshots/` folder with snapshots in it, most likely a store of 0.5 that this version wrote into before its `store.json` had arrived; or no `store.json` at all, and snapshots under both `pipelines/` and `snapshots/`, which read as either would pass the other's over. Every command that reads the store says so, and how to part the two, the store of 0.5 staying where every machine expects it: move `snapshots/` and `_chartbook/` out into a folder of their own, beside a `store.json` that holds `{"schema": "chartbook/store/v3"}`, and see that the `store.json` left behind holds `{"schema": "chartbook/store/v2"}`.

**A store a team shares.** Point every machine's `[store] url` (or `CHARTBOOK_STORE`) at one folder on a shared disk or in a synced folder ({doc}`configuration` says what to know about a sync service), and a snapshot made on one machine is there for all of them: a colleague, or CI, runs `chartbook pin` and gets the bytes the lockfile names, with no build of their own. A dependency named by its ID (`"acme/rates" = {}`) is pinned and updated from the store alone, with no folder of it on that machine. A snapshot is always the store's own bytes (a copy-on-write clone or a copy, never a link to a file on someone's machine), so this works across machines. The folder may be read-only for everyone but its owner: pinning a `path` dependency from a snapshot writes nothing in the store but the note for `store gc`, and `pin` says when it could not leave it. Make `_chartbook/roots/` writable for everyone (`roots/` in a store that ChartBook 0.5 laid out; for a bucket, `s3:PutObject` on `<prefix>/roots/*`) and the notes get through. What does have to write the store says so and stops: a `git` dependency's first pin and `chartbook snapshot` both put files in. `chartbook run --frozen` writes nothing but, where it can, this machine's note for `store gc`, and is what CI should run to build; `chartbook pin --check` checks, and writes nothing to the project or the store. Under CI with no `CHARTBOOK_MACHINE_ID`, every note names the lockfile's path alone, so each run at the same checkout path replaces the last one's. Each machine's notes are its own (they name the machine, from `~/.chartbook/machine-id`, as well as the lockfile's path, since two machines can have a project at the same path), and `store gc` keeps what another machine's lockfiles recorded at their last pin. It is best run by the store's owner, from the machine the snapshots were made on: a label another machine gave is known here only through the snapshots that recorded it.

### store info

```console
chartbook store info
```

Say which store this machine uses, what kind it is, what set it, and where the cache is. Run it on each machine that is to share a store, to see that they name the same folder.

```console
$ chartbook store info
Store: /Users/x/Google Drive/chartbook-store
  a folder, set by [store] url in /Users/x/.chartbook/settings.toml, your settings
Cache: /Users/x/.chartbook/cache
  where what is read from a remote store is kept on this machine
```

What set it is one of: `CHARTBOOK_STORE`; `[store] url` in your settings file; `[store] url` in the organization's settings file; or the default, `~/.chartbook/store`. A folder that does not exist yet is said (`nothing is there yet`): the first snapshot or pin makes it. The kind is a folder, or a `scheme://` store a plugin provides, and the command makes sure this machine can use one of that kind: a scheme nothing installed provides is an error here, and exits `1`, rather than at the first pin or read. So is a store in an S3 bucket, which is not available in ChartBook 0.6.0: the command names the store and says the one line every command says of it.

`--store NAME` shows just that catalog store. Without it, every store is shown, including read-only and unreachable stores.

### store ls

```console
chartbook store ls [PIPELINE] [--store NAME]
```

List the snapshots in the store, one line each, newest last within its pipeline: the folder's name (when it was made and the commit), whether it is **complete** or an **increment**, and how much its folder holds.

```console
$ chartbook store ls acme/news_headlines
acme/news_headlines (3 snapshot(s))
  2026-05-01T120000Z_a1b2c3d4e5f6  2026-05-01 12:00 UTC  a1b2c3d  complete   2.1 GB here
  2026-06-01T120000Z_e5f6a7b8c9d0  2026-06-01 12:00 UTC  e5f6a7b  increment  310.2 MB here, 41 file(s) in 2026-05-01T120000Z_a1b2c3d4e5f6
  2026-07-01T120000Z_c9d0e1f2a3b4  2026-07-01 12:00 UTC  c9d0e1f  increment  611.9 MB here, 41 file(s) in 2026-05-01T120000Z_a1b2c3d4e5f6
A complete snapshot's folder holds every file of its version; an increment's holds what the one it builds on does not.
```

Every snapshot is a whole version: its record, `_chartbook/snapshot.json`, lists every file of every asset, and says of each which folder keeps it. A snapshot is listed as **complete** where its folder holds every file of its version, each in its own place, so that the folder can be read, copied or sent as it is; and as an **increment** where it holds the files that the complete snapshot it builds on does not have, with how many of its files are in that one's folder and which it is. Which of the two `chartbook snapshot` makes, it decides by itself and says ({ref}`chartbook snapshot <snapshot-complete-or-increment>`); `chartbook snapshot --complete` makes a complete one. A snapshot's folder is not to be deleted by hand, since a lockfile may pin it, and an increment may keep its files there: `chartbook store gc` removes snapshots, an increment with its own folder, and a complete one once no increment that stays builds on it. A `README.txt` at the top of the store, and one in each pipeline's folder, say the same, for whoever finds the folder. A store that ChartBook 0.5 laid out, and a bucket, keep each file once, usually in the first snapshot that had it: there an increment's other files may be in several snapshots' folders.

The size on a line is the one the snapshot's record gives for its folder, each file counted once however many of the pipeline's assets name it (a folder declared as one asset and a folder inside it as another list the inner files twice): what the folder holds on disk, and what `chartbook snapshot` said when it made the snapshot. The files an increment keeps in the snapshot it builds on are counted once each too. **A snapshot that lacks files its record names** (not in the store, or not at their size: a sync that has not finished, a folder emptied by hand) says how many of how many, in the same words whether it is complete or an increment, and one line below the listing names the command that says which:

```console
$ chartbook store ls acme/news_headlines
acme/news_headlines (2 snapshot(s))
  2026-05-01T120000Z_a1b2c3d4e5f6  2026-05-01 12:00 UTC  a1b2c3d  complete   2.1 GB here, lacks 38 of its 44 file(s)
  2026-06-01T120000Z_e5f6a7b8c9d0  2026-06-01 12:00 UTC  e5f6a7b  increment  310.2 MB here, 41 file(s) in 2026-05-01T120000Z_a1b2c3d4e5f6, lacks 38 of its 44 file(s)
A complete snapshot's folder holds every file of its version; an increment's holds what the one it builds on does not.
What a snapshot lacks is a file its record names that is not in the store, or not at its size: `chartbook store verify` names each one.
```

It is asked by sizes, and nothing is read: a file that is there at its size with other bytes is for `chartbook store verify` to find. The disk is asked about each file once, however many snapshots name it. Both numbers count the names the snapshot's record lists, so where a record keeps two names at one place (ChartBook 0.5 kept two files of the same bytes once) and that place is missing, the snapshot lacks two files, while `chartbook store verify` says that place once, its lines being of places in the store: the two commands' numbers differ only there. An increment lacks a file that is missing from either of its two folders, so a file gone from a complete snapshot is one that each increment on it lacks too.

`PIPELINE` lists one pipeline's snapshots; `--store NAME` one named catalog store, said to be unreachable when it is. A snapshot a pin made from a clone of a `git` dependency, which is not one its owner made, is marked as such. A store of a kind that keeps no folders (a plugin's) is passed over.

### store verify

```console
chartbook store verify
```

Hash every object in the store again, and exit `1` if any is no longer what its name says.

```console
$ chartbook store verify
/Users/x/.chartbook/store: OK (14 object(s))

$ chartbook store verify
sha256:3e744b9d…: its content is no longer what its name says (now sha256:64daa44a…). rates.parquet is a hard link to a file outside the store, which has been rewritten

1 of 14 object(s) in /Users/x/.chartbook/store are not what their names say.
```

In a folder store each snapshot is checked for itself. Every file its record names is read in the snapshot's own folder, and every one that is missing there, or has other bytes, is said with the snapshot's name, a snapshot's files together, though another snapshot has the same bytes. What those lines add up to comes first, since on a store that has lost many files they run to thousands: how many files of how many snapshots, and one line for each snapshot that has something wrong, with its pipeline, its folder's name and how many files, a pipeline's snapshots together and oldest first:

```console
$ chartbook store verify
2 file(s) of 1 snapshot(s) are missing or are not what their records say. By snapshot, and then each file:
  acme/parted  2026-11-19T140200Z_4f2a91c0e1b2  2 file(s)
sha256:9a41c7e2…: _data/parts/year=2020/part-0.parquet is not in the store (the snapshot 2026-11-19T140200Z_4f2a91c0e1b2)
sha256:9a41c7e2…: _data/parts/year=2021/part-0.parquet is not in the store (the snapshot 2026-11-19T140200Z_4f2a91c0e1b2)

1 of 14 object(s) in /Users/x/.chartbook/store are not what their names say.
```

The first line counts every line of a file below it. A file is counted for the snapshot in whose folder it is, or is missing from: one that increments keep in the complete snapshot they build on is counted once, for that one. A folder that has no record now is counted under its name all the same: one that the `store gc` of ChartBook 0.5 cleared and that later snapshots keep files in, or a complete snapshot that has gone while increments still name it. Such a folder is no snapshot, and is said to be what it is, in its count and in each of its files' lines; the snapshots that lack those files are the ones whose records name them there, which `chartbook store ls` says, and the folder's count line names that snapshot (the newest, where several records keep files there, with how many more), so that the two commands' lines are joined:

```console
$ chartbook store verify
2 file(s) of 1 snapshot(s) are missing or are not what their records say. By snapshot, and then each file:
  acme/parted  2026-10-30T053455Z_9b1e22d7a0c4 (a folder with no record; the record of 2026-11-19T140200Z_4f2a91c0e1b2 keeps them there)  2 file(s)
sha256:9a41c7e2…: _data/parts/year=2020/part-0.parquet is not in the store (the folder 2026-10-30T053455Z_9b1e22d7a0c4, which has no record)
sha256:9a41c7e2…: _data/parts/year=2021/part-0.parquet is not in the store (the folder 2026-10-30T053455Z_9b1e22d7a0c4, which has no record)

1 of 14 object(s) in /Users/x/.chartbook/store are not what their names say.
```

**A record that cannot be read is named**, on a line of its own under the counts: the record, and why it is not read (it is not JSON, as a file is that a sync has brought part of; or what the reader of records will not take of it, such as a schema of another version). Nothing of its snapshot is checked, it is in no count of files, and the last line says how many such records there are: `1 snapshot record(s) in /Users/x/.chartbook/store cannot be read.` `chartbook store migrate` sends a person here for a record it cannot follow.

What is wrong outside any snapshot (an object no pipeline owns) has its line and no count.

A file that snapshots kept as increments keep in the complete snapshot they build on is one place in the store: it is read once and said once, under the name it has in that folder whatever name each increment has for it, with that snapshot's name, and with how many of them keep it there:

```text
sha256:4b1f9a0c…: _data/treasury.parquet is not in the store (the snapshot 2026-11-16T091500Z_4f2a91c0e1b2), and 2 snapshots kept as increments on it keep it there
```

Nothing puts a file back into a snapshot: its folder is not changed once its record is written. A read of it is handed the copy in the newest snapshot of its pipeline that holds the asset whole (never another pipeline's copy, whatever its bytes), and `store gc` removes no snapshot of that pipeline while a snapshot that stays lacks a file. A `chartbook run` that would otherwise say `No new snapshot` of the one with the hole stands on the newest whole snapshot of the same files, and only where none is whole makes a new one and says which file the other lacks. A run that writes to several stores stands on a snapshot only where each of them that has it has it whole, and otherwise makes a new one, whole in each, naming the store and the file the other lacks. `store move`, `store import` and a snapshot sent to several stores read and hash a store's own snapshot of the same moment before they take it to be there: one that is not whole is named with its store and its file, nothing is written over it, and nothing is removed from where it came from.

**Why an object can change.** The store never moves or copies a file if it can avoid it. It tries four ways to hold one, cheapest first:

| Way | Cost | Can it change after it is stored? |
|-----|------|-----------------------------------|
| reflink (a copy-on-write clone; APFS, btrfs, XFS) | free | No |
| hardlink (a second name for the same file) | free | Yes, if the original is rewritten in place. Not if it is replaced by a new file |
| symlink (a pointer to the file) | free | Yes, whenever the original changes. It breaks if the original is moved |
| copy | the file's size | No |

`chartbook pin` asks for the first or the last of these only, so a pin is always frozen. The two in the middle are there for what is cheap to make again, a build cache, which is not built yet. `verify` is how you find out that an object has changed. It reads every byte, so on a large store it takes a while.

`--store NAME` selects one catalog store. Verification and garbage collection visit every store by default, each using its own retention notes.

(chartbook-store-gc)=
### store gc

```console
chartbook store gc [--dry-run] [--yes] [--forget-missing] [--forget-note NAME] [--keep-days DAYS] [--keep-lineage] [OPTIONS] [--aggressive]
chartbook store gc --undo [--dry-run] [OPTIONS]
```

Remove from the store what nothing needs any more: old snapshots, and the objects that only they, or a pin that has since moved, named. Nothing is removed for good at once: what `gc` removes goes to the store's trash for 30 days, and `chartbook store gc --undo` puts the last run back ({ref}`the trash <store-gc-trash>`).

The store is shared by all your projects. Two things keep what is in it. Every `chartbook pin` and `chartbook pin --update`, and, where the store can be written, every `--frozen` and every read through a lockfile, notes its lockfile in the store with what it pins (its objects and its snapshots, and, in a git clone, what every local branch and tag of that project pins), and `gc` keeps whatever those notes and lockfiles name. And every {ref}`snapshot <chartbook-snapshot>` keeps what it names, for as long as the snapshot is kept.

**Which snapshots are kept.** A snapshot is kept if any of these holds:

| Kept because | Example |
|---|---|
| A lockfile pins it | `rate_forecast` is pinned to it |
| A lockfile pins a model version in it by its label | `rate_forecast` pins `rates:model/m@champion`, and this is the newest snapshot of `rates` holding that version, which the snapshot `rate_forecast` is pinned to may not hold. The lockfile's note records it, so another machine's lockfile keeps it too |
| It is the newest of its pipeline, from its repository | The last build of `yield_curve` that was declared ready; a copy of the project that gives itself the same ID keeps its own newest |
| It is the newest a branch or tag can pin from (not with `--aggressive`) | The last one on its `release` branch, or at its `v1.0` tag |
| A label points at a model version in it (not with `--aggressive`) | `champion = "7f3a9c2e41b0"` in that pipeline's `chartbook.toml`, read from its folder or as its newest snapshot recorded |
| It says which repository the kept snapshots are of: the newest that names an address and first commit together, where the kept ones would otherwise look like two repositories or one of them is from a clone with a path remote; or those that name its repository, where a kept one names none | The main checkout's last snapshot, which tells a shallow clone's and an agent's clone's snapshots are one repository |
| It is the newest holding a version of an asset marked `keep = true` (with `--aggressive` too) | Every version `acme/docs` ever built of `embeddings`, the output of a paid API run ({doc}`../guide/keeping-costly-outputs`). The command says what the marks keep: `Kept for \`keep = true\`: 3 version(s) of acme/docs:embeddings, 4.2 GB, in 3 snapshot(s)` |
| It was made in the last 7 days | `--keep-days` changes the number |
| With `--keep-lineage`: a snapshot kept for any of these was made from it, or from a label pointing at a version in it, and so on up | The `fred` snapshot that a pinned `rates` snapshot was made from: `chartbook lineage` walks to it |
| An increment that stays builds on it | Monday's complete snapshot of `rates`, while Tuesday's stays for a reason of its own: the store keeps Tuesday's as an increment, its folder holding only the files that differ, and the rest of its files are in Monday's folder |
| A snapshot of its pipeline that stays has lost a file | The newest snapshot of `rates` lacks its `treasury.parquet` (a sync that has not brought it, a file removed by hand). No snapshot of `rates` is removed meanwhile: a read of the one with the hole is handed the copy in another snapshot of `rates` |

Everything else may be removed. So a nightly `chartbook run --snapshot` leaves, after a while, the last week of snapshots, the ones somebody pins, the ones a tag or a label names, and the complete snapshots that increments among them build on.

Where a snapshot that stays lacks a file of its own, `gc` says which, why that snapshot stays, and what to do. The snapshot it names is the one whose folder the file is missing from, as `store verify` names it (where a complete snapshot has lost a file that increments keep in it, the complete one). Where that snapshot has itself gone from the store, `gc` names the newest increment that kept the file there, a snapshot the store still has, and `store verify` names the folder that has gone:

```text
Nothing of acme/rates is removed: its snapshot 2026-11-19T140200Z_4f2a91c0e1b2 lacks _data/treasury.parquet, and stays because it is the newest of its pipeline.
  If a sync is still bringing it, wait for the sync to finish. `chartbook store verify` lists everything missing. If it is lost for good, that snapshot goes once a newer snapshot of its pipeline is made (`chartbook snapshot` in its folder) and nothing else keeps it.
```

A snapshot that is itself to be removed holds nothing back, whatever it has lost, and the same bytes in another pipeline never count.

It lists what it would remove and asks before removing anything:

```console
$ chartbook store gc
Kept: 14 object(s), named by 3 lockfile(s) or a kept snapshot
  /work/crsp_treasury/chartbook.lock
  /work/rate_forecast/chartbook.lock
  /Volumes/usb/old_project/chartbook.lock  (not found; its pins are kept)
Kept: 4 snapshot(s), naming 9 object(s): 1 because a lockfile pins it, 2 because it is the newest of its pipeline, 1 because it was made in the last 7 days
Would remove 6 snapshot(s) and 5 object(s) that nothing names, 2.1 GB:
  ftsfr/fed_yield_curve at 2a9c01d, made 2026-08-02 06:00 UTC: nothing pins it, it is not the newest, and it is older than 7 days
  …
Remove them? [y/N]: y
Moved 6 snapshot(s) and 5 object(s), 2.1 GB, to the store's trash for 30 days: `chartbook store gc --undo` puts them back.
```

The size before the question is of everything that would go: the objects that nothing names, and each removed snapshot's own copy of a file that a kept snapshot has too. With no snapshot to remove the line is `Would remove 5 object(s), 2.1 GB, that nothing names.` The last line says what went to the trash, after a line for each thing that was kept after all, with why: `Kept after all: ftsfr/fed_yield_curve at 2a9c01d, made 2026-08-02 06:00 UTC: a lockfile pins it`. A snapshot that `chartbook pin` made from a repository is listed, asked about and counted with the rest (`Would remove 1 snapshot(s) a pin made from a repository and 1 object(s) that nothing names, 4.1 KB:`). Before a snapshot that holds an asset a lockfile pins goes, the copy of that asset in the snapshot of its pipeline that stays is read and hashed, in the dry run too: where it has other bytes than its record says, nothing of that pipeline goes, and the lines above say which snapshot and which file.

| Option | Effect |
|--------|--------|
| `--dry-run` | List each snapshot and object that would be removed, with sizes, and the trash runs a run would empty; move and remove nothing. With `--undo`, say what would be put back |
| `--yes`, `-y` | Do not ask |
| `--undo` | Put back what the last run of `gc` moved to the store's trash; a second `--undo` puts back the run before. Takes `--dry-run` and `--store`, and no option of the plan |
| `--forget-missing` | Stop keeping the pins of a lockfile on this machine that cannot be found. Another machine's lockfiles are never forgotten from here |
| `--forget-note NAME` | Forget one note under `_chartbook/roots/` (the name gc prints beside a pin it keeps), then plan as usual. This machine's notes only; another machine's is refused, and removed by hand once no machine needs it. Where its lockfile is on this machine, `gc` reads it as it is now, on every branch and tag of its repository, and keeps what it pins: only what the note kept beyond that goes |
| `--keep-days DAYS` | Keep an unpinned snapshot that is not the newest of its pipeline for this long. Default 7 |
| `--keep-lineage` | Also keep every snapshot a kept snapshot was made from, as far up as it goes, so that `chartbook lineage` finds them all. By default a store keeps what work needs now and lets old lineage go |
| `--aggressive` | Let names keep nothing: no snapshot is kept for a git tag or branch, or for a model label. What a lockfile pins (by its moment, or a version by its label), the newest of each pipeline, every version of an asset marked `keep = true`, what keeps a repository's snapshots one, and the last `--keep-days` days are still kept; `--keep-days 0` leaves only the first four |

What it is careful about:

- **It looks again when you say yes.** The list is made before the question, and a `chartbook pin` can land while you decide. Whatever became pinned in between is kept, and the command says so.
- **A snapshot's branches are read from the folder it was made from; its labels from there and from the snapshots themselves.** The store notes that folder beside each pipeline's snapshots, and each snapshot records the labels its manifest had when it was made. If the folder is gone (a deleted project, a throwaway checkout, another machine's), the labels the newest snapshot recorded still count, so a label given on one machine keeps its version on another once a snapshot follows it, and a label taken away releases it once a snapshot follows that; nothing is known about branches, and the other rules apply.
- **A lockfile it cannot find still keeps its pins.** The project may be on a drive that is not plugged in. The store remembers what that lockfile named when it was last pinned, and keeps it until you pass `--forget-missing`. A lockfile that is not on disk because its clone is checked out on a branch that has none is not missing: `gc` asks each branch and tag of the repository for it, as a pin does for its note, keeps what each pins, and never forgets it while one of them has it. It lists it as `(not on disk, as the branch checked out has none; a branch or tag of its repository has it, and what it pins there is kept)`.
- **Another machine's lockfile keeps what it recorded at its last pin.** In a store that machines share, each note names the machine its lockfile is on, and records the objects and the snapshots the lockfile pinned. Each `chartbook pin` and `chartbook pin --update`, and each `--frozen` and read through the lockfile, replaces that machine's note for that lockfile with what the lockfile pins then (a `--frozen` or a read writes nothing when the note says that already). A lockfile at the same path here is another file, so `gc` keeps what the note recorded and does not open that path. It lists the note as `(on another machine, <its host name>: what it recorded at its last pin is kept; note <store>/_chartbook/roots/<file>)`. `--forget-missing` does not forget it: only that machine can tell that its lockfile is gone, and its own `gc --forget-missing` does. A machine that only reads leaves its note this way where the store can be written; on a store it may only read, `--frozen` says its note could not be written, and `gc` on another machine does not know what it reads. Under CI (the `CI` environment variable set, and no `CHARTBOOK_MACHINE_ID`), `pin`, `pin --update`, `run`, `--frozen` and a read write their note under the lockfile's path alone, with no machine name, as notes were written before they named machines: a runner with a fresh home each run would otherwise have a new name, and leave a note under each. So each run at the same checkout path replaces the last one's note, and `gc` on a runner whose store lasts reads its lockfile and keeps what it pins.
- **Which machine is which.** A machine is named by a random name made once and kept in `~/.chartbook/machine-id`, beside what the operating system calls the machine (`/etc/machine-id`, `MachineGuid`, the hardware's UUID; the host name where there is none), so a home folder copied to another machine (by a migration, a restored backup, or a sync service) gets a name of its own there. Machines are told apart by that identity, or by `CHARTBOOK_MACHINE_ID`, and by nothing else: a note records the host name and a hardware address for you to read, and nothing goes by them, since one machine's may change. So a clone that kept the operating system's identity (a virtual machine cloned without a new `/etc/machine-id`, or Windows without sysprep; an image with one baked in), with a copied home, is not told apart from the machine it was cloned from: the two share a name and one note per path. Each machine that lasts needs an identity of its own, or a `CHARTBOOK_MACHINE_ID` of its own. Never copy `machine-id` between machines, and never keep `~/.chartbook` itself in a synced folder. `CHARTBOOK_MACHINE_ID` also names a machine that comes and goes with a fresh home folder (a CI runner that pins, a container): give each run the same one, and check its project out at the same path, so that each run's note replaces the last one's rather than piling up.
- **Old notes and copies.** In your own store, under `~/.chartbook` (the default one), a note from before notes named their machine can only be this machine's. Its lockfile is read alone, as it was before notes named their machine, and what the note recorded keeps nothing more. The next `chartbook pin`, `chartbook pin --update`, `--frozen` or read through that lockfile writes this machine's note and removes the old one; `gc` removes an old note once this machine has a note of the same lockfile and that lockfile is read here (while it cannot be found, a drive unplugged, what the old note recorded is kept), or, with `--forget-missing`, once the lockfile is gone, and names its file under `_chartbook/roots/` on the lockfile's line. A CI runner with no `CHARTBOOK_MACHINE_ID` writes its notes this way, under the path alone, and its own pins and reads replace such a note rather than remove it. In any other store, such a note, and a sync service's copy of a note (`<name> (1).json`) in any store, may be any machine's: what they recorded is kept, and nothing removes them for you, since nothing can tell whose they are. A note from before notes recorded snapshots keeps, of the snapshots holding each object it names, the newest. A note from before notes recorded the pipeline ID on each pin is still read. A note or a copy that cannot be read (half synced) stops `gc`, which names it and says what to do. To let go of one of this machine's notes, `chartbook store gc --forget-note NAME` (the name gc prints); of a machine that is no longer used, or of an old note or a copy, remove its file from `_chartbook/roots/` in the store by hand; `gc` names each file, and each is JSON naming its `lockfile`, `machine` and `host`.
- **Only a lockfile on this machine is read.** The store's note for each lockfile is written by whoever can write to the store, so `gc` reads only an absolute path named `chartbook.lock` that is not a network path. Any other (a project on a network drive among them) is not read: the pins its note records are kept, `--forget-missing` included, and `gc` says it did not read it.
- **An object stored in the last hour is never removed, but what only a removed snapshot holds.** A pin puts files in the store before it writes the lockfile that names them, so an object no pipeline owns, and one a snapshot that stays holds, are spared for an hour. What only the removed snapshots hold goes with their folders, new or not: a snapshot's folder goes whole. (In a bucket, which keeps each file once, the run that removes a snapshot's record may leave its objects for the next run.)
- **If a lockfile, a note or a snapshot's record cannot be read, nothing is removed.** `gc` stops, says which, and says what to do. In a store a sync service keeps, a file can be there before its bytes (empty, or cut short), and that is the likeliest cause: run `gc` again once the sync has finished. A note or a record that stays unreadable is removed by hand: a note is written again by the next `chartbook pin`, `chartbook pin --update`, `--frozen` or read through its lockfile, and a record is one snapshot's, which the store then has no more.
- **What it cannot remove is said, and the rest goes.** In a store users share, an object or a record another user put there sits in a folder of theirs that you may not write. `gc` removes everything else in the plan, prints what it removed, lists each thing it could not remove with its path and what to do (its owner removes it, with `chartbook store gc` there or by hand, or gives you write permission on it and on the folder holding it), and exits `1`. What a record that stayed names stays with it, and an object that stayed is in the next run's list.

A note only ever adds to what is kept. A lockfile on this machine is read as it is now, and what its note recorded at its last pin (the objects, and the snapshots) is kept as well: check out an older commit and run `gc` without pinning, and the pins of the commit you left are kept, by the note, until the next `chartbook pin`, `chartbook pin --update`, `--frozen` or read writes it again (a read, or `--frozen`, on the older commit writes it too, with that commit's pins). A note from before notes named their machine, in your own store, is read as it was then: its lockfile alone.

(store-gc-trash)=
**The trash, and `--undo`.** Nothing `gc` removes is removed for good at once. Each run moves what it removes (a snapshot's folder, an object no pipeline owns, a note it forgets with `--forget-missing` or `--forget-note`) by rename into one folder of the store's trash, `_chartbook/trash/<when it ran>-<six hex digits>/`, where each thing keeps its path under the store's top; a `gc.json` there says when it ran, on which machine, by which command, and what moved, with its bytes. A rename within the store is cheap on a local disk and in a synced folder, and so a mistake costs a restore, not data. Nothing reads from the trash: a snapshot in it is not listed by `store ls`, read, pinned, shown in a catalog or checked by `store verify`, and `gc` does not plan for it. The space is freed only once the trash is emptied: each run of `gc` (not a dry run) first empties for good the runs older than 30 days, and says what that freed; `--dry-run` says what it would empty. `store info` says what the trash holds.

```console
$ chartbook store gc --undo
Put back the gc run of 2026-11-29 10:15 UTC on laptop (chartbook store gc --yes): 6 snapshot(s), 5 object(s) no pipeline owns and 0 note(s) of lockfiles; 214 file(s), 2.1 GB.
1 earlier run(s) of gc are in the trash: `chartbook store gc --undo` again puts back the one before.
```

`--undo` puts back the newest run in the trash that has not been put back, every thing renamed to where it was, and the run's folder goes; a second `--undo` puts back the run before. Where something has been made since at a path the run would put back, it puts back nothing, and names the path: move that aside, or remove it, and run it again (the same bytes at the same place, such as a pipeline's `README.txt` written again, are no refusal). Nor are ChartBook's own notes written again since: a note of a lockfile that a `chartbook pin` has written again says what that lockfile pins now, and stays as the pin wrote it; a note of the folders a commit's snapshots were made from, written again by a snapshot of that commit (from another clone, say), gets the folders the run's note named. A run that a kill or a power cut stopped half-way is put back as well: what is in its folder is what moved, whatever `gc.json` says. With several stores in the catalog, `--undo` puts back each store's last run, and `--store NAME` that of one.



`--store NAME` selects one catalog store. Verification and garbage collection visit every store by default, each using its own retention notes.

### store export

```console
chartbook store export PIPELINE --to FOLDER [--latest | --snapshot COMMIT[@MADE_AT] ...] [--store NAME]
```

Write one pipeline's snapshots into a folder, to send to a collaborator. The folder is laid out as
a store is, `FOLDER/snapshots/<pipeline>/`: a folder for each complete snapshot, the pipeline's
files at their own paths, and each snapshot's record. A snapshot the store keeps as an increment
keeps its form: its folder is under `FOLDER/increments/<pipeline>/`, beside the complete one it
builds on. Every snapshot the pipeline's owner
made is written; with `--latest`, the newest alone; with `--snapshot`, each one named,
by its commit (or its start) and, where one commit has several, `@` and when it was made. One
written without the snapshot it builds on is written complete, so `--latest` is one complete
snapshot, readable without ChartBook. The last line says what to send: `FOLDER/snapshots` where
every snapshot in it is complete, and `FOLDER` itself where one is an increment, whose files are
in both of its folders. Only what
a snapshot's record names goes: its data, its documents and its index, never anything that runs.
A folder that holds an export or a store of ChartBook 0.5 is not added to: export into another.
Nor is the store itself, or a folder inside it, written into: `--to` is a folder outside the store.

With several stores in the catalog, the one that holds the pipeline is used, and `--store NAME` chooses when more than one does.

### store import

```console
chartbook store import FOLDER
```

Copy the snapshots a folder holds into this machine's store: what `chartbook store export` wrote,
a store, or one pipeline's folder copied by hand out of one. Complete snapshots go in first, oldest first, then the increments that build on them, each file
hashed as it is copied and checked against its record: a snapshot with a file that is not what its
record says is refused, said, and the rest go in. Each snapshot is written as it came, complete,
or as an increment on the complete snapshot it builds on where that one is whole in the store
(and complete where it is not), a snapshot
the store has already is left as it is, and nothing is written over. An export or a pipeline's
folder that ChartBook 0.5 wrote (`pipelines/<pipeline>/`, each file once) is taken in too, each of
its snapshots written complete. A pipeline then
pins them by the pipeline's ID, as `"acme/rates" = {}` in `[dependencies]`, with `chartbook pin`
and `chartbook pin --update`.

```console
$ chartbook store import ~/Downloads/for-bob
acme/rates at 4f2a91c, made 2026-10-01T10:00:00.000000Z
acme/rates at 9b1e22d, made 2026-10-02T10:00:00.000000Z
Imported 2 snapshot(s), 2.1 GB copied.
```

`--store NAME` selects one catalog store; with several stores in the catalog it is required.

### store migrate

```console
chartbook store migrate [--store NAME] [--dry-run] [--yes]
```

Move a store to this version's layout, once, on one machine.

Where the catalog names several stores, one is moved at a time, by its name: `chartbook store migrate --store NAME`. With no store named there, the command moves nothing and says which of the catalog's stores have something to move, with the command for each (a store the catalog marks read-only is said to be moved from a machine that may write it), and exits `1`; where none has, it says so and exits `0`.

**A store that ChartBook 0.5 laid out** (`pipelines/` at its top) is read by this ChartBook as it is and not written (above). This moves it. In each pipeline the newest snapshot its owner made becomes complete under `snapshots/`; every other one its owner made becomes an increment on it under `increments/`, keeping in its own folder only the files that one does not have; and a snapshot that `chartbook pin` made from a repository becomes complete. Files change folder by a rename inside the store and are not read, so a synced folder uploads nothing again for them. A file that two folders must each hold is copied, and hashed as it is written; in a synced folder every copied byte is uploaded again. The copies are few where the snapshots of a pipeline share their files with the newest one. Where older snapshots share files with each other that the newest does not have, such a file is renamed into one of them and copied into each of the others, since an increment builds on one complete snapshot and on nothing else; that can come to most of a store, and the dry run says how much (below). A snapshot's record is rewritten only where it says how the store keeps it. `roots/`, `origins/` and `tmp/` go under `_chartbook/`. Last, what is left of `pipelines/` is moved aside in one rename, to `_chartbook/left-by-0.5/pipelines`: the old records, the notes, every file no record names, a second copy of a file whose bytes were moved in from another place a record names, a sync's second copy of a snapshot's folder or of a pipeline's (`<name> 2`), and anything that arrived meanwhile. The move removes nothing but its own journal and what is in its own folder `_chartbook/moving/`: every file it writes (a copy, a record, its journal) is written there first, under a name made from where it goes, and put in place by one rename, and the folder goes when the move ends; where a move was killed as it ended and the folder is still in a moved store, the command, run again, removes it without a question. A file of its own is removed as the store removes one: its mode is touched only where the removal is refused without it, so another user's leftover in a shared store does not stop the move. A file anywhere else is never taken for one of the move's, whatever its name. The folder aside may be removed once the move has been checked; where the last lines say that files are missing, look in it first, since a sync's second copy of a snapshot's folder may hold what the first lacked.

The move never renames a file onto one that is there. Where a file is already at the place a record's file goes (a move on another machine half arrived, a sync put a file back), what is in place stays and the file at the old place goes aside with the old folder; the dry run and the last lines count such files, by the folders they are under, and say how many are not of the size of the file at the old place, and `chartbook store verify` says whether what is in place is right. It does not stop the move. On Windows a virus scanner, the indexer or a sync client holds a file for a moment, and a rename is refused meanwhile: the move tries it again for two seconds before it stops and says so, and it looks before every try, so a file that came to be at the place in that moment stays too.

What ChartBook 0.5 could read, the moved store holds:

- **A folder that holds files and has no record does not stop the move.** It is taken as a folder whose snapshot `store gc` cleared: the files in it that a record names are moved with that record, and the rest goes aside. What a desktop leaves in every folder (`.DS_Store`, `desktop.ini`) is no file of one. The dry run and the last lines count such folders and name the first. Where one is named for a snapshot whose record is in another folder (a sync's `<name> 2`, or the folder 0.5 named a second later), they say where that record is. Where it is named for no snapshot the store has a record of, they say to wait if a sync may still be bringing its record: a record that arrives after the move goes aside, and that snapshot has to be made again.
- **A file that is not where its record says is taken from where another snapshot of its pipeline keeps the same bytes.** ChartBook 0.5 found a file by its hash anywhere in its pipeline's folder, so a store was whole to it where a record named a place that did not hold its file while another record's place did. The lines say how many files were taken so, and the folders they are under.
- **A file is taken as the store's reader finds it:** under the name the disk has for it, where a sync wrote the name in the other of Unicode's forms, and only where it is a plain file. A folder or a link where a record names a file is no file: it counts as missing, and goes aside.
- **A sync's second copies go aside, and nobody is told to make anything again for them.** A sync client that meets two versions of a folder keeps both, and names the second `<name> 2`. ChartBook 0.5 read no record in a folder so named, and the move passes it over: under a pipeline's folder it goes aside with the old folder, and its record is said as `second record(s) of a snapshot that is moved in` where the store has that snapshot (the same pipeline, commit and time). Only the record of a snapshot the store will not have is named to be made again. A second copy of a pipeline's whole folder (`acme+news 2`) goes aside in the same way, and is named.

`--dry-run` says what would happen, in counts and sizes, and moves nothing. The files a record names that are missing, or of another size, are said first and by snapshot: how many of how many files in each, for the five snapshots that lack most, and the folders the files are under, with what to ask before saying yes. If a sync may still be bringing them, wait for it to finish, since a file that arrives after the move goes aside and does not reach its snapshot. Where the copies come to a hundredth of the store or to 100 MB, the lines say what the store takes now and what it will take, and which snapshots are given the copies, the largest first. A snapshot that is removed before the move is not copied: `chartbook store gc` of ChartBook 0.5 removes old ones, and this version removes nothing from a store of 0.5. Wherever the lines say which files (those missing, those taken from another snapshot, those that arrived late, those not moved, those copied as they are), they say the folders the files are under, by the first two parts of each path in its snapshot, each with how many, the largest first, five at most: `_data/llm_cache/ (58,196), _data/optionm/ (116), _output/ (7)`. A file at the top of a snapshot is counted under its own name. A name of a file says little among thousands, and nothing where it is a hash.

```console
$ chartbook store migrate --dry-run
The store at /Volumes/Shared/chartbook_store has the layout of ChartBook 0.5: 2 pipeline(s), 8 snapshot(s).
  212 file(s) that a record names are missing or of another size, as before the move, in 1 snapshot(s):
    acme+news/2026-10-02T081500Z_4f2a91c0d3e7: 212 of 640 file(s)
    under _data/articles/ (212)
  If a sync may still be bringing these files, wait for it to finish before the move: a file that arrives afterwards goes aside, and does not reach its snapshot. `chartbook store verify` lists every one.
  3 snapshot(s) become complete (1 of them made by a pin), 5 become increments on the newest of their pipeline.
  5,804 file(s), 11.2 GB, are moved inside the store by rename: nothing is copied or uploaded again for these.
  1,930 file(s), 6.1 GB, are copied: each is in two folders that must each hold it. In a synced folder every copied byte is uploaded again.
  The store takes 11.4 GB now, and will take 17.5 GB. The copies go to 3 snapshot(s), the largest first:
    acme+rates/2026-08-01T060000Z_9b1e22d4a6f0: 2.1 GB in 660 file(s)
    acme+rates/2026-09-01T060000Z_1c7d03e59ab2: 2.0 GB in 640 file(s)
    acme+rates/2026-07-01T060000Z_e03b55a7c1d9: 2.0 GB in 630 file(s)
  A snapshot that is removed before the move is not copied: `chartbook store gc` of ChartBook 0.5 removes old ones (this version removes nothing from a store of 0.5).
  What is left of pipelines/ goes aside whole, under _chartbook/left-by-0.5/: its old records and notes, and 14 file(s) that no record names. Nothing is removed.
  37 file(s) are not where their record says, and are taken from where another snapshot of their pipeline keeps the same bytes: under _data/articles/ (37).
  1 second record(s) of a snapshot that is moved in go aside: acme+news/2026-10-09T081500Z_77c0a1b2d3e4 2.
Nothing was moved.
```

The command says the same, and then, before it asks: nothing else may use the store while it runs, on this machine or another; afterwards every machine that uses it needs this ChartBook, and an earlier one will not read it; and in a synced folder the sync must finish before another machine uses the store. So upgrade ChartBook on every machine first, run this on one of them, and let the sync finish.

Whatever was true before a move and would stop it half way is found before anything moves, and said with its way out: a record that cannot be followed (one that names a file outside its pipeline's folder among them), a snapshot being made, a `store.json` that says neither layout, a link at any depth on the way to a file a record names (`pipelines/`, a pipeline's folder, a snapshot's, or a folder inside one), a file or a link where the move makes a folder, a folder this user may not write (the old folders at the top among them, which are moved themselves), a file or a folder that is locked against a rename (the Finder's Locked box, `chflags uchg`), a file that must be copied and that this user may not read, two names the disk does not tell apart, too little room for the copies, and a path that would be too long. For a record that cannot be followed the message says what to move out of the store: the record alone, its folder left where it is, where other snapshots keep files in that folder, and how many; the folder, where none does. For a link it says to wait where a sync may still be bringing what the link stands for, and otherwise to put the folder it leads to where the link is: 0.5 read through such a link, and a move does not follow one.

A file a record names that is missing, with no other record's place holding its bytes, does not stop the move: it was so before, it is said first by the dry run and again by the last lines, and its record goes on naming it. Nor does a file to be copied that has its size and not the bytes its record says: it is copied as it is and named in the last lines. One of another size is copied to nobody, and counts as missing in each snapshot that would have been given it. A `README.txt` a person wrote at the top is moved aside, not replaced.

The folders are the truth: every plan is made from the store as it is, so a move cut short goes on by running the command again, whatever became of its journal. The journal (`_chartbook/move-to-v3.jsonl`) only says that a move is under way and which machine began it. While it is there every other command on that store stops with one line that says so; one another machine began stops this one's move, and says how to take the move over if that machine cannot finish; one that cannot be read stops the command, with the way out (wait for a sync, or remove it and run again). With the journal gone, a store whose `store.json` still says 0.5 while it has folders of this layout is refused by every other command, which says to wait for a sync that may still be bringing a move and then to run this one: what a move renamed is under the new folders and nowhere else, so nothing says to take them out of the store. This command says the same of such a store in the line before its question (`it looks half moved … If another machine moved it, a sync may still be bringing the rest: wait for the sync to finish, and move nothing here`): a move that another machine made and finished has left no journal to say so. And the snapshot the others build on does not change once a move has begun: one that a machine still on 0.5 makes while a move is cut short becomes an increment on it, like any other, as long as the old folder has not gone aside. That is the move's last step, and `store.json` says the new layout only after it. A move cut short between the two has moved all it was to move, and the store is taken as a moved one from then on: run again, the command finishes it, and what has come under `pipelines/` since goes aside as on any moved store (below). With this machine's journal there, the command says so (`cut short at its end, its old folder aside already: it is finished now`) and asks nothing. Without one, a store of 0.5 whose old folder is aside already may as well be what a sync has brought so far of another machine's move, and what is at its top is then this machine's whole store: the first line does not say that a move is finished. It says to wait for the sync, as above, and what a yes does: `pipelines/` goes aside whole, nothing under it is moved in, and a file there that a snapshot lacks does not reach it.

The command can always be run again on a moved store, and is the one remedy where a machine that had not been brought the move wrote `pipelines/`, `roots/`, `origins/` or `tmp/` at its top afterwards: every other command refuses such a store and names this one. It merges the notes under `_chartbook/`: one the store has stays and the late one goes aside, but of two notes of one lockfile the store keeps the later, and the other goes aside first. And it moves `pipelines/` aside, whole: nothing under it is moved in, an object no pipeline owns neither. The last lines name each snapshot there that the store does not have, to be made again with this ChartBook; a record there of a snapshot the store has (a sync's late copy of its folder) is said as a second record, and nothing is to be made again for it; and the files that arrived for a snapshot already moved are counted, by the folders they are under: they are in the old folder, which the last line names. The last lines say what the whole move came to by what its journal carries, so a run that goes on after one was cut short says what an uninterrupted one would; where the journal is gone (removed by hand once the old folder was aside), what went with it is left out and said to have gone, not said as 0.

Two things to know before a move from 0.5:

- **A store that 0.5's `store verify` called OK may fail this version's `store verify` before it is moved.** ChartBook 0.5 found a file by its hash anywhere in its pipeline's folder, and this version asks each snapshot for its own files. `chartbook store migrate` takes such a file from where another snapshot of the pipeline keeps the same bytes, and says how many it took.
- **On a synced folder the move takes longer.** Measured on Google Drive for desktop on Windows, it took 40 to 55 ms a file, against 3 ms on a local disk: minutes for a store of a few thousand files, and up to an hour for one of 50,000 to 75,000. If it stops, type the command again, and it goes on where it stopped.

**A store made by ChartBook 0.2** is moved to the layout of 0.5 by the first run of this command, and on to this version's by a second. The first is the move an earlier version made ({design}`plan-0.3.0`), and goes on where it stopped like the other. Its files are renamed too, but the files of a glob, whose records give no hash for each file, are read once to hash them: in a folder that streams its files, as Google Drive's does, that downloads them, and `--dry-run` says how much. What no snapshot names (a `git` dependency's pins in 0.2) is kept while a lockfile names it.

```console
$ chartbook store migrate --dry-run
The store at /Volumes/GoogleDrive/My Drive/chartbook_store has the layout of ChartBook 0.2.
Would move 14 snapshot(s) of 14 into their pipelines' folders, from 61 object(s), 2.3 GB.
2.0 GB of globs and documents is read once, to hash each file.
Nothing was moved (--dry-run).
```

**A store in a bucket** is not moved: it is not available in ChartBook 0.6.0 (see the {doc}`roadmap <../roadmap>`), and a command that meets one stops and says so.

`--store NAME` selects one catalog store; with several stores in the catalog it is required.

### store add

```console
chartbook store add NAME URL [OPTIONS]
```

Read a store and add it to `catalog.toml`. `URL` is the store's folder, or a `file://` URL. A relative folder (`./store`, `../shared/store`) is read from the folder the command is typed in, and is written to the catalog absolute; one that begins with `~` is written as typed. (A relative folder written into `catalog.toml` by hand is read against the catalog's own folder.) `--pipelines ID` may be repeated to route new snapshots there. `--read-only` prevents writes. `--catalog PATH` selects a catalog that exists; none is made there. Comments are preserved and duplicate locations are refused. This machine's own catalog, when it lists no store, reads the one the settings name; when that store holds snapshots, the first store added to it lists that one too, after it, as `default` (never `CHARTBOOK_STORE`'s), so its snapshots stay in sight while new ones go to the store added. A shared catalog (`--catalog`) gets no path of this machine's.

### store remove

```console
chartbook store remove NAME [OPTIONS]
```

Remove a store definition, leaving its files untouched. `--catalog PATH` selects the catalog.

### store move

```console
chartbook store move PIPELINE --to NAME [OPTIONS]
```

Copy every snapshot to `--to NAME`, checking hashes and copying retention and origin notes before removing source snapshots. Once the copies are verified, the moved pipeline's files are removed from each source, as `store gc` would, and no other pipeline's folder is looked in; a source that refuses a removal is reported after routing, saying the snapshots moved and which files stayed. Two names for one store (a folder in another letter case, or reached through a link) are refused before anything is touched. So is a move while another store of the catalog cannot be reached (a drive that is not mounted): that store may hold snapshots of the pipeline, its newest among them, so the command names it, moves nothing and leaves the routing as it was, in a dry run too; mount it and move again, or take a store that is gone for good out of the catalog with `chartbook store remove NAME`. The same holds for the catalog's first store where its folder is missing and it is no store yet to be made (as `chartbook pin --update` tells it: seen on this machine before, sent pipelines by the catalog, or in a folder that is missing too); the message says to make the folder if the store is in fact a new one. A move into a store that cannot be reached is refused, and so is one into the first store where its folder is missing and this machine has seen it there before; a first store that was never made is made by the move, as by a snapshot. `--dry-run` reports the count and bytes: each snapshot once, and each object's bytes once, however many of the stores hold a copy. `--keep` keeps the source copies; `--no-route` leaves catalog routing unchanged. Otherwise future snapshots are routed to the destination: the catalog is read, and seen to be a file that can be rewritten, before anything is copied (one that is read-only, or is not TOML that can be edited, moves nothing, in a dry run too), and it is rewritten once the copies are verified and before anything is removed, so that a catalog that cannot be written after all leaves every snapshot where it came from, and a second move finds the copies in the destination. Previously resolved paths may disappear; resolve them again. A move to the store that holds every snapshot already says there is nothing to move, and leaves the catalog as it is unless it sends the pipeline's next snapshots elsewhere, when it is routed to that store.

(chartbook-audit)=
## chartbook audit

Run the Layer 1 deterministic pedigree audit over one asset of any kind, or over every claim and table of a pipeline (or compute the reverse blast radius of a change with `--impact`).

```console
chartbook audit [KIND/NAME] [--impact ASSET_REF] [--run-verifiers] [--auditor NAME] [--auditor-opt AUDITOR.KEY=VALUE] [--policy PATH] [--check] [--allow-untracked] [--json] [--project-dir PATH]
$ chartbook audit table/returns --check
$ chartbook audit --impact dataframe/crsp_monthly
```

`KIND/NAME` names its kind (`claim/headline`, `table/returns`, `dataframe/rates`, `acme/rates:claim/spread`); with none, every claim and table is audited. The checks are those of [`chartbook claims audit`](#claims-audit): inline prose and `\cbcheck` verifications (in `[project] tex_files` and in `.tex` tables), upstream lock/hash integrity, review freshness and `[policy.reviews]`, shared sources, verifiers and expired licenses, across what the asset rests on.

| Option | Effect |
|--------|--------|
| `--impact ASSET_REF` | List what rests on `ASSET_REF` instead (`depends_on`, `cb:` links, and the `\cbcheck` citations of claims and tables) |
| `--run-verifiers` | Execute local `verified_by` hooks; requires folder trust level `run` |
| `--auditor NAME` | Run an installed `chartbook.auditors` plugin by entry-point name (repeatable) |
| `--auditor-opt AUDITOR.KEY=VALUE` | Pass a `KEY=VALUE` option to a named auditor plugin (repeatable) |
| `--policy PATH` | Override `[policy]` from a TOML file |
| `--check` | Exit `1` if any audit check or strict policy rule fails |
| `--allow-untracked` | Allow git-untracked claim files during local drafting |
| `--json` | Output the audit as JSON: `root`, `ok`, `assets` (each claim and table audited: `asset`, `kind`, `name`, `spec_hash`, `content_hash`, `ok`, `inline_ok`, `inline_errors`, `tex_checks_total`, `tex_errors`, `lock_errors`, `own_reviews`, `cone_assets`, `open_holes`, `shared_sources`, `unprovenanced_upstream`, `verifiers`, `license_issues`, `unresolved_upstream`), `policy_violations`, `plugin_results`, `warnings` and `problems`; with `--impact`, `source`, `impacted_assets`, `impacted_claims`, `impacted_tex` and `depth_capped`. Where the command cannot run (no such asset, a manifest that does not load), stdout is empty, the message is on stderr, and it exits 1 |
| `--project-dir PATH` | Path to the pipeline or catalog (default: the current directory) |

(chartbook-export)=
## chartbook export

Write a pipeline's values and exhibits in a form another tool reads.

### export tex

Write `OUTPUT`, a `.tex` file of macros a paper `\input`s: no TeX Live is needed to write it, and the paper's own TeX reads it.

```console
chartbook export tex OUTPUT [--relative-to DIR] [--project-dir PATH]
$ chartbook export tex paper/chartbook-values.tex
```

```latex
\input{chartbook-values.tex}
The slope is \num{\cbval{claim/fit}{beta}} (s.e.\ \cbval{claim/fit}{beta/se}).
\cbtable{returns}
\cbchart[width=\linewidth]{yields}
```

- `\cbval{ASSET}{PART}` expands to a value of a claim or a structured table: a number as written, or text with LaTeX's special characters escaped. It is purely expandable, so it works inside `\num{...}`, `tabularx`, `\caption`, `\footnote` and `beamer`, and it reads its arguments with `\detokenize`, so `babel`'s active `:` and the `underscore` package's active `_` do not change the name. A name the file does not hold stops the build with a `\PackageError`.
- Values are every claim and structured table of the pipeline, under `claim/NAME` and `table/NAME`, and every one of another pipeline that the paper cites (by `\cbval` or `\cbcheck`), under the name it is cited by, read from the lockfile's pins.
- `\cbtable[OPTS]{NAME}` and `\cbchart[OPTS]{NAME}` include an exhibit: `\input` of a `.tex` file, or `\includegraphics[OPTS]` (load `graphicx`) of a `.pdf`, `.png`, `.eps` or `.jpg`, the exhibit's `preview_path` where its own file is not one of those. An HTML-only exhibit stops the build with a `\PackageError` saying to give it a `preview_path`, and the command warns of it.

| Option | Effect |
|--------|--------|
| `--relative-to DIR` | The folder the paper is compiled from, which exhibit paths are written against (default: the first `[project] tex_files` file's folder, else `OUTPUT`'s; the command warns when these differ) |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

(chartbook-tables)=
## chartbook tables

Read and write the structured data behind declared `[tables.*]` assets. A table's display file (`.tex`, `.html`, `.png`, …) is your script's; these commands work on what it says: a keyed `.csv` or a `.toml` of values and groups (a data file), or the `data_path` or inline `data` beside a display file (a display and data file).

### tables show

Display a table's files (a display file, a data file, or both), hashes, and its values (with groups) or its rows.

```console
chartbook tables show REF [--json] [--project-dir PATH]
$ chartbook tables show table/returns
```

`REF` names a local table (`table/name`) or a dependency's (`dep:table/name`). A display-only table has no data to show: `chartbook ls tables` lists it.

| Option | Effect |
|--------|--------|
| `--json` | Output JSON: `ref`, `name`, `description`, `tags`, `tier`, `data_format`, `data_path`, `display_path`, `key_cols`, `spec_hash`, `content_hash`, `depends_on`, `verified_by`, `values` and `table` (its rows, for a keyed `.csv`). Where it cannot be read, stdout is empty, the message is on stderr, and it exits 1 |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

### tables get

Print one cell or value of a table, for a shell script, Make, R or Stata.

```console
chartbook tables get REF [--as UNIT] [--json] [--project-dir PATH]
$ chartbook tables get table/returns#S1/B1/alpha --as bp
```

`REF` addresses a cell of a keyed CSV by its row key and column (`table/x#row/column`; a composite `key_cols` key is its columns' values joined by `/`), or a value of a `.toml` table by its group path (`table/x#ols/beta`).

| Option | Effect |
|--------|--------|
| `--as UNIT` | Convert the numeric value to a dimensionally compatible unit (e.g., `bps`, `pct`, `USD:B`) |
| `--json` | Output JSON: `ref` and `value`, with `unit`, `se`, `ci`, `p_value`, `n`, `bounds`, `range` and `note` where the value has them (`values` for a list); with `--as`, `ref`, `value`, `unit`, `source_value` and `source_unit`. Where it cannot be read, stdout is empty, the message is on stderr, and it exits 1 |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

### tables write

Atomically write a table's structured data to its declared `.toml` or to a `.csv` keyed by one `key_col`. ChartBook never edits `chartbook.toml`: a display-only table, or one with inline `data`, is refused with what to declare. A `.csv` keyed by several `key_cols` is refused too: write that file with your own script, or keep the table's data in a `.toml`.

```console
chartbook tables write NAME [--set KEY=VALUE] [--from-json PATH] [--project-dir PATH]
$ chartbook tables write t2 --set n_obs=240
```

| Option | Effect |
|--------|--------|
| `--set KEY=VALUE` | Set a top-level entry of a `.toml` table (repeatable; VALUE may be JSON; mutually exclusive with `--from-json`) |
| `--from-json PATH` | Read payload from a JSON file (an object for a `.toml` table, a list of row objects for a keyed `.csv`) |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

(chartbook-claims)=
## chartbook claims

Inspect, read, write, verify, and audit declared `[claims.*]` assets: finished empirical assertions, summary statistics and vectors committed as plain text in git. A keyed CSV is a table: [`chartbook tables`](#chartbook-tables).

### claims show

Display a claim's prose body, metadata, structured values, `depends_on` lineage, and `spec_hash` / `content_hash`.

```console
chartbook claims show REF [--json] [--project-dir PATH]
$ chartbook claims show claim/headline_alpha
```

`REF` names a local claim (`claim/name` or bare `name`) or a dependency's claim (`dep:claim/name`).

| Option | Effect |
|--------|--------|
| `--json` | Output JSON: the claim's metadata (`ref`, `name`, `data_format`, `spec_hash`, `content_hash` and the like), `values` and `table`. Where it cannot be read, stdout is empty, the message is on stderr, and it exits 1 |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

### claims get

Print a single `#part` value from a claim, suitable for shell scripts, Make, R, Stata, or LaTeX build pipelines.

```console
chartbook claims get REF [--as UNIT] [--json] [--project-dir PATH]
$ chartbook claims get claim/headline_alpha#alpha_bps --as pct
```

`REF` is a strict data-only `#part` address (`claim/name#key`, `claim/name#vec/element`, or `claim/name#group/key`).

| Option | Effect |
|--------|--------|
| `--as UNIT` | Convert the numeric value to a dimensionally compatible unit (e.g., `bps`, `pct`, `USD:B`) |
| `--json` | Output JSON: `ref` and `value`, with `unit`, `se`, `ci`, `p_value`, `n`, `bounds`, `range` and `note` where the value has them (`values` for a list); with `--as`, `ref`, `value`, `unit`, `source_value` and `source_unit`. Where it cannot be read, stdout is empty, the message is on stderr, and it exits 1 |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

### claims write

Atomically write canonical TOML data to a claim's declared `data_path`.

```console
chartbook claims write NAME [--set KEY=VALUE] [--from-json PATH] [--project-dir PATH]
$ chartbook claims write headline_alpha --set alpha=0.42
```

`NAME` is the local claim key in `[claims.<NAME>]`. Writes validate dimensional units and declared `[bounds]` before committing bytes atomically.

| Option | Effect |
|--------|--------|
| `--set KEY=VALUE` | Set a scalar/JSON entry for a TOML claim (repeatable; mutually exclusive with `--from-json`) |
| `--from-json PATH` | Read payload from a JSON file (an object of keys to values) |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

### claims check-tex

Verify every `\cbcheck{written}{ref}` citation in one or more LaTeX `.tex` files against declared claims and tables, with balanced-brace parsing, unit conversion, and rounding-aware tolerance. `ref` names its kind: `claim/peak_10y#peak`, `table/table6#S1B1/alpha`, `acme/rates:claim/peak_10y#peak`.

```console
chartbook claims check-tex [PATHS...] [--appendix PATH] [--no-follow-inputs] [--json] [--project-dir PATH]
$ chartbook claims check-tex paper.tex --appendix _output/fact_check_appendix.tex
```

When `paths` are omitted, files matching `[project] tex_files` in `chartbook.toml` are checked. Each `\cbval{ref}{part}`, `\cbtable{name}` and `\cbchart{name}` in those files is checked too, as `chartbook run --check` and `chartbook audit` check them: a value the claim or table does not hold, a table or chart the pipeline does not declare, or a table with no display file for `\cbtable` to draw, is a failure at its line. A citation of a dependency with no pin yet is not checked, and says so: a check pins nothing and writes nothing in the store. Exits `1` if any citation fails.

| Option | Effect |
|--------|--------|
| `--appendix PATH` | Write an auto-numbered fact-checker appendix in document order to `PATH` |
| `--no-follow-inputs` | Do not recursively follow `\input` and `\include` files |
| `--json` | Output a JSON list, one row per `\cbcheck` and per `\cbval`, `\cbtable` or `\cbchart` that names nothing: `kind` (`cbcheck`, `cbval`, `cbtable`, `cbchart`), `index` (the citation's number, `null` but for `cbcheck`), `file`, `line`, `written`, `ref`, `ok`, `unchecked`, `message`, `stored_value`, `stored_unit`, `content_hash` and `warnings`. It exits 1 when a row fails. Where the command cannot run, stdout is empty, the message is on stderr, and it exits 1 |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

### claims audit

Run the Layer 1 deterministic pedigree audit over a pipeline's claims (or compute reverse blast-radius impact from any asset). [`chartbook audit`](#chartbook-audit) is the same audit over claims, tables or any one asset.

```console
chartbook claims audit [REF] [--impact ASSET_REF] [--run-verifiers] [--auditor NAME] [--auditor-opt AUDITOR.KEY=VALUE] [--policy PATH] [--check] [--allow-untracked] [--json] [--project-dir PATH]
$ chartbook claims audit claim/headline_alpha --check
```

With optional `ref`, audits the transitive `depends_on` cone rooted at that claim; otherwise audits every claim in the pipeline. Deterministic checks cover inline prose and `.tex` verifications, upstream lock/hash integrity, hash-bound review freshness and policy compliance (`[[policy.reviews]]`), minimal lowest-common-ancestor shared-source detection in diamond DAGs, and expired licenses.

| Option | Effect |
|--------|--------|
| `--impact ASSET_REF` | Traverse reverse downstream blast radius (`depends_on`, `cb:` prose links, and `\cbcheck` citations) from `ASSET_REF` |
| `--run-verifiers` | Execute local `verified_by` hooks (`pytest`, `lean`, `command`). Strictly requires folder trust level `run`; remote dependency hooks are never executed |
| `--auditor NAME` | Run an installed `chartbook.auditors` plugin by entry-point name (repeatable) |
| `--auditor-opt AUDITOR.KEY=VALUE` | Pass a `KEY=VALUE` option to a named auditor plugin (repeatable) |
| `--policy PATH` | Override `[policy]` from a TOML file |
| `--check` | Exit `1` if any deterministic audit check or strict policy rule fails |
| `--allow-untracked` | Allow git-untracked claim files during local drafting |
| `--json` | Output the audit as JSON: `root`, `ok`, `assets` (each claim and table audited: `asset`, `kind`, `name`, `spec_hash`, `content_hash`, `ok`, `inline_ok`, `inline_errors`, `tex_checks_total`, `tex_errors`, `lock_errors`, `own_reviews`, `cone_assets`, `open_holes`, `shared_sources`, `unprovenanced_upstream`, `verifiers`, `license_issues`, `unresolved_upstream`), `policy_violations`, `plugin_results`, `warnings` and `problems`; with `--impact`, `source`, `impacted_assets`, `impacted_claims`, `impacted_tex` and `depth_capped`. Where the command cannot run (no such asset, a manifest that does not load), stdout is empty, the message is on stderr, and it exits 1 |
| `--project-dir PATH` | Path to the pipeline or catalog (default: the current directory) |

(chartbook-review)=
## chartbook review

Record append-only, hash-bound, free-form `[[review]]` entries targeting any ChartBook asset (claims, tables, dataframes, charts, models, notebooks, notes, or files).

### review add

Append one hash-bound `[[review]]` entry to a git-committed review TOML file (defaulting to `./reviews/<asset>.toml`, or a file `[project] reviews` names) using `tomlkit` so existing comments and formatting are preserved.

```console
chartbook review add ASSET_REF [--scope value|definition] [--file PATH] [--set KEY=VALUE] [--set-toml KEY=TOML_LITERAL] [--project-dir PATH]
$ chartbook review add claim/headline_alpha --scope value --set reviewer=alice --set verdict=approved
```

`ASSET_REF` names any local or dependency asset, with its kind (e.g., `claim/headline_alpha`, `chart/yield_curve`, `dataframe/treasury_rates`, `table/returns`, `model/ar1`, `acme/rates:claim/peak_10y`). Reviews bind to `content_hash` when `--scope value` (historical after a data refresh) or `spec_hash` when `--scope definition` (durable across data refreshes as long as the asset's definition and prose stay unchanged). A value review also records the asset's `spec_hash`, so a new definition of the same data makes it stale too. A review file from ChartBook 0.6 that says `definition_hash` instead is read the same.

`ASSET_REF` may instead name one of the pipeline's `[dependencies]`, by its key or its ID. That records a review of the whole dependency at the commit `chartbook.lock` pins (`pipeline` and `commit` in the file, and `snapshot` for a dependency pinned from one; no `scope`), which vouches for every asset of it, definitions and values. It goes stale when `chartbook pin --update` moves the pin. A dependency that is not pinned yet is refused, and so is a name that is both a dependency and a dataframe of this pipeline (write `dataframe/NAME` or the dependency's full ID).

```console
$ chartbook review add acme/rates --set reviewer=desk --set verdict=approved
Added review acme/report:review/3c1f… of all of acme/rates at 4f2a91c, the commit chartbook.lock pins, in ./reviews/rates.toml
```

| Option | Effect |
|--------|--------|
| `--scope value\|definition` | Bind `target_hash` to the asset's `content_hash` (`value`, default) or `spec_hash` (`definition`). Not taken by a review of a whole dependency |
| `--file PATH` | Review TOML file to append to, a relative PATH named from the current folder (default: `./reviews/<asset>.toml` in the project, or under the folder `[project] reviews` names). Refused when `[project] reviews` does not name it |
| `--set KEY=VALUE` | Add a free-form string field (repeatable) |
| `--set-toml KEY=TOML_LITERAL` | Add a free-form TOML-typed field such as `score=95` or `tags=["ivv"]` (repeatable) |
| `--project-dir PATH` | Path to the pipeline (default: the current directory) |

## chartbook config

Interactively set the default catalog path (stored as `catalog.path` in `~/.chartbook/settings.toml`). This is what `data.load()`, `chartbook ls`, `chartbook data`, and the `catalog` commands use when no explicit `--catalog`/`catalog_path` is given. With nothing set, they use `~/.chartbook/catalog.toml`, made over the machine's store the first time one of them needs it ({ref}`chartbook catalog <chartbook-catalog>`).

```console
chartbook config
```

(chartbook-install-agents)=
## chartbook install agents

Set a project up for coding agents, in one command. It has two halves:

1. It installs the Claude Code skill for you, as {ref}`chartbook install claude-skill <chartbook-install-claude-skill>` does.
2. In a pipeline's folder, or a folder below one, it writes a ChartBook section into that project's `AGENTS.md`, which other coding agents read: what the project is, the few commands that matter, and where the whole reference is.

```console
$ chartbook install agents
  SKILL.md
  catalog_system.md
  manifest_files.md

Installed 3 skill file(s) to ~/.claude/skills/chartbook (ChartBook 0.6.0)
Wrote AGENTS.md: a ChartBook section, for the agents that read that file (ChartBook 0.6.0).
```

**The section is ChartBook's, and the rest of the file is yours.** It stands between two marker lines:

```markdown
<!-- chartbook:start version=0.6.0 text=11c60b4e256c; written by `chartbook install agents`, which replaces everything down to chartbook:end. Notes of your own go outside these two lines. -->
## ChartBook
…
<!-- chartbook:end -->
```

Run again after an upgrade, the command replaces what is between them and says so (`Updated the ChartBook section of AGENTS.md from ChartBook 0.5.1 to 0.6.0. The rest of the file is as it was.`). A file the project already has gets the section added at its end, and the rest of it is kept byte for byte: its line endings, a byte-order mark, blank lines at its end. One with none is made. When the section is already this version's, nothing is written. The file is written whole or not at all, and one that is read-only, that has a second name (a hard link), or that something else saved while the command ran is not written: the command says which. Commit `AGENTS.md`: it is for everyone who works in the repository.

- **Nothing a person wrote is replaced unasked.** The opening marker carries the version and a hash of the section (`text=…`: of its two marker lines and the text between them), so a section somebody has written in is told from one that is as ChartBook left it, whatever its version. One that was written in, or that `chartbook install agents` did not write at all (markers typed by hand, no hash), is replaced only when you say so at the question, which says which lines and how many would go (`The ChartBook section of AGENTS.md (lines 12 to 40) was changed since ChartBook 0.6.0 wrote it. … Replace what is between them (27 lines)? [y/N]`), or with `-f`, which is for the skill's files too. Where nothing can ask, the command exits `1` and says that notes of your own go outside the two lines. Blank lines that a formatter puts inside the markers, and spaces after them, are nobody's writing.
- **A newer ChartBook's section is left as it is,** and the command says so: `AGENTS.md` is committed, and two environments on two versions would otherwise take turns at it.
- **A marker is a whole line.** From its first column, the comment and nothing else, and not inside a fenced code block. A line that only mentions one (in a sentence, indented as code, in an example) is the project's own text and is left alone. A marker line with other text after it, and marker lines that do not hold one section (a start with no end, two of either), are an error that says which lines, and nothing is written.
- **A fence is as Markdown takes one.** Three or more backticks or tildes open it, and the same character, at least as many and nothing after, closes it. A file that ends inside one (a fence never closed) is an error that names the line: a section written below it would be part of that code.
- **A file that is a link** is written through to a file of the project that is there (`AGENTS.md` linked to `CLAUDE.md`, say), and stays a link. One that leads outside the project, or to nothing, is an error.
- **Both halves are done.** Where the skill's question is declined or cannot be answered, or its folder cannot be written, the section is still written; the command then exits `1` and says what was left. Ctrl-C at the skill's question ends the command. A skill that is a newer ChartBook's is left as it is, as a newer section is, and that is no error.
- **Outside a project** it installs the skill and says that the `AGENTS.md` half is for a project. A project is the folder you are in, or the nearest above it in the same git repository, that holds a `chartbook.toml`; in no repository, or where the repository is your home folder, only the folder itself. Never the home folder.
- **A section from an older ChartBook** teaches that version's commands. Every other command, run by a person at a terminal, says so in one line, and `chartbook run --check` as a `warning:`, as for a stale skill (below). One that somebody has written in is theirs, and is not said.

(chartbook-install-claude-skill)=
## chartbook install claude-skill

Install the bundled Claude Code skill, giving Claude context about the CLI, the manifest format and the data API. By default it installs **user-level**, into `~/.claude/skills/chartbook/`, or `$CLAUDE_CONFIG_DIR/skills/chartbook/` when that variable is set, so the skill is available in every Claude Code session on your machine. With `--project` it installs into `./.claude/skills/chartbook/` in the current directory, to commit with a repository; a project `chartbook init` makes has one already.

```console
chartbook install claude-skill              # user-level (default)
chartbook install claude-skill --project    # ./.claude/skills/chartbook/: commit it to share with a team
chartbook install claude-skill -f           # overwrite files changed by hand without prompting
```

**Which ChartBook a copy is for.** The skill's `SKILL.md` names the version it was written for, in its front matter:

```yaml
metadata:
  chartbook-version: "0.6.0"
```

A copy for an older version is replaced, and the command says which: `Updated the skill in ~/.claude/skills/chartbook from ChartBook 0.5.1 to 0.6.0`. A copy installed before 0.2.0 says its version only in a `.chartbook-skill-version` file beside it, which is read and then removed; such a copy is older than any skill that names its version, whatever the file says. A copy for a newer version (another environment's ChartBook), or for this version with files changed by hand, is replaced only when you say so, or with `-f`. When the files already match, nothing is copied. Files of older layouts are removed, so the copy mirrors the bundled skill.

**Finding a stale copy.** Every other command, run by a person at a terminal, says in one line on stderr when your copy, or the project's, is for an older ChartBook, and names the command that installs this version's. The project's copy is `.claude/skills/chartbook/` in the working directory or the nearest folder above it, up to the top of its git repository and never the home folder. A script, CI, a command inside a script `chartbook run` is running, or anything reading the output never sees the line, and a copy for a newer ChartBook is not mentioned, so that two environments on two versions do not take turns replacing it. `chartbook run --check` says the same as a `warning:` line, which fails nothing. The command was called `install skill` before 0.2.0, and that spelling says the new name.

(chartbook-link)=
## chartbook link

```console
chartbook link PIPELINE FOLDER [OPTIONS]
```

Use a dependency's built files while developing both pipelines. PIPELINE is the dependency's own ID, as its folder's `chartbook.toml` gives it (`acme/rates`), whatever its key in `[dependencies]`; the command a refused read prints names it so. The command checks that the folder holds that pipeline and that this pipeline depends on it, and writes `chartbook.links.toml` beside the consumer's manifest. `--project-dir PATH` selects that consumer. Paths are relative to it. Delete the line or file to return to pins.

Reads warn once per linked dependency. `chartbook pin` and `pin --update` ignore links and leave the lockfile's identity unchanged. `chartbook run` builds with a link in place, also where the linked dependency has no snapshot yet: its pin step says `1 link(s) in use (chartbook.links.toml): the build reads acme/rates from its working folder, not from its pin.`, and what could not be pinned of that dependency does not stop the build. Its last lines then say that the build is not one to snapshot. A dependency follows the line written under its key in `[dependencies]` or under its own ID, however code spells it (`rates:x` for `acme/rates`). A line whose folder is gone, or holds a pipeline of another ID than the line is written under, stops the run before its build, in one line that names it; a read says the same. A snapshot refuses while the file exists, and after it is gone until a build without it has made again what the linked build made: a file built from a working folder is not what the lockfile's pins give. Remove the file, `chartbook pin --update`, delete the built files the refusal names, `chartbook run`, then snapshot. Frozen runs and CI ignore links. A tracked links file is a check error. Build indexes record the linked folder, commit, and whether it has uncommitted changes.
