# Contributing

Thank you for your interest in contributing to chartbook!

## Development Setup

1. **Fork and Clone**
   ```bash
   git clone <your-repo-url>
   cd chartbook
   ```

2. **Install uv**, once per machine: [docs.astral.sh/uv](https://docs.astral.sh/uv/getting-started/installation/).

3. **Sync the environment**
   ```bash
   uv sync
   ```

   That makes `.venv` from `uv.lock`: the package in editable mode and the `dev` dependency group (doit, hatch, pytest, jupytext, nbconvert, and what the integration tests need). `.python-version` names the Python; uv fetches it if the machine has none.

4. **Run everything**
   ```bash
   uv run doit
   ```

   `uv run` puts the environment's tools first on the path for that command and its subprocesses, so `sphinx-build` and `hatch` are the project's own. Nothing to activate. Plain `doit` runs the notebooks, the package docs, the wheel and sdist, and then the test matrix; `uv run doit build_package` stops before the tests, and `uv run doit list` shows every task.

## Making Changes

1. **Create a Branch**
   ```bash
   git checkout -b feature/your-feature-name
   ```

2. **Make Your Changes**
   - Write clear, documented code
   - Follow existing patterns
   - Add tests for new features

3. **Run Tests**
   ```bash
   uv run pytest -q -n 8
   uv run pytest tests/test_x.py -q
   ```
   The first is the whole suite on eight cores, some ten minutes, where one process takes an hour or two. The second is one file.

4. **Format Code**
   ```bash
   uv run hatch fmt
   ```

## Changing Something Users Rely On

ChartBook is {doc}`experimental <reference/stability>`, so things may change. When you change something a user would notice — a manifest field, a command or option, a public function — add a changelog entry marked **breaking** that says what to do instead. If a file format changes, make the loader recognize the old form and refuse it with the fix; never read it as something else.

## Submitting Changes

1. **Commit Your Changes**
   ```bash
   git add .
   git commit -m "Add feature: description"
   ```

2. **Push to Your Fork**
   ```bash
   git push origin feature/your-feature-name
   ```

3. **Create Pull Request**
   - Go to the repository
   - Create PR from your branch
   - Describe your changes

## Code Style

- Use type hints
- Write docstrings in reStructuredText format (`:param`, `:type`, `:returns:`, `:rtype:`)
- Follow PEP 8
- Keep functions focused

### Function Naming Conventions

Use consistent verb prefixes to indicate function behavior:

| Prefix | Usage | Example |
|--------|-------|---------|
| `load_*` | Reading files/config from disk (I/O) | `load_manifest()` |
| `get_*` | Retrieving values from data structures (no I/O) | `get_pipeline_ids()` |
| `find_*` | Searching across data structures | `find_latest_source_modification()` |
| `resolve_*` | Converting paths/references to final form | `resolve_platform_path()` |
| `validate_*` | Validation (returns bool or raises exception) | `validate_config_file()` |
| `normalize_*` | Standardizing data format | `normalize_review_value()` |
| `create_*` | Creating new objects/files | `create_config()` |
| `build_*` | Assembling complex structures | `build_diagnostics()` |
| `generate_*` | Generating output/transformations | `generate_docs()` |
| `_*` | Private/internal functions | `_load_pipeline_manifest()` |

### Naming Principles

1. **Use consistent terminology**: Use "manifest" for the parsed `chartbook.toml` data (matching the public `load_manifest()`), and reserve "config"/"settings" for global `settings.toml` data
2. **Use plural for list returns**: `get_pipeline_ids()` not `get_pipeline_id_list()`
3. **Mark internal functions**: Prefix with underscore for module-internal functions
4. **Distinguish I/O from memory**: Use `load_*` for disk operations, `get_*` for in-memory access
5. **Be specific and descriptive**: Names should clearly indicate what the function does

### What a command prints

It is read by somebody at a terminal who wants to go on with something else.

- What the command was asked for goes to standard output. What it has to say about it, as a note, a warning or progress, goes to standard error.
- Say the outcome first, and one idea a line. Fit 80 columns where you can.
- Leave out what nobody would miss: what was already so, what the person typed themselves, how ChartBook did it.
- A command to type is alone on its line, and works as it is typed. Do not make the reader choose between two where ChartBook can see which one is theirs.
- An error is what is wrong, in one sentence, and then what to do. Details belong in the docs, or behind an option.
- A warning is for what the person can do something about, and is said once. Many of one kind are one warning, with a list.
- At most one notice that nobody asked for, at the end of a command. A reminder that is said calls `_newer.not_now()`, and the notice of a later version waits for another command.
- Colour is for a terminal, never with `NO_COLOR` or `TERM=dumb`, and never the only sign of anything.

`chartbook._say` makes these: `error`, `warning` and `note`; `to_type` for a command to copy; `rows` for a list whose columns line up; `good` and `bad` for the word an outcome begins with; and `count`, `when`, `size`, `short` and `near` for a number of things, a time, a size, a hash and a path. Use them, and a new command looks like the others:

```python
click.echo(f"{_say.good('Exported')} {_say.count(3, 'snapshot')}, {_say.size(12_900)}")
_say.to_type("To take it in, where it arrives:", "chartbook store import snapshots")
```

`tests/test_every_command_reads_well.py` runs every command and its commonest refusals, and holds these rules. A new command needs a line in its table, with how many lines it may print. Raise a number there only when each line is worth reading.

What is said of versions has one form, from `chartbook._installs.install_line`, which knows how this ChartBook was installed:

```text
Error: this project needs ChartBook 0.10 or later, and this is 0.9.0.
Upgrade: uv tool upgrade chartbook-cli
```

To say more about such an error, use `chartbook.utils.and_also`: it puts your sentence before the line to type, and not after it.

### What a command answers in JSON

**Every command prints for a person by default, and answers in JSON with `--json`** ({doc}`reference/json`).

- The groups in `cli.py` put the option on, so a new command has it. What it found, it says beside what it prints: `if _answer: _answer.give(path=path)`.
- Write its keys down in `src/chartbook/_answer_shapes.py`, and run `uv run python -m chartbook._answer_shapes`, which writes them into the reference page. Where the same thing has a key already, use that one.
- The form of the answer is told in full in {doc}`reference/json` only. Another page has a line, and a link to it.
- A question has an option that answers it, since nothing is asked with `--json`.

## Testing

- Write tests for new features
- Ensure all tests pass
- Add integration tests when needed

### Running Tests Locally

```bash
uv run pytest -q -n 8
```

| Command | What it runs |
|---|---|
| `uv run doit test` | the suite on the default Python, on every processor (`hatch test --parallel -v`; JUnit report in `_build/test-results/junit.xml`) |
| `uv run doit test_all` | the matrix: Python 3.10 to 3.15, and Sphinx 7 and 8 on 3.13, each in parallel (`hatch test --all --parallel`) |
| `uv run pytest -q -n 8` | the suite in the uv environment itself, on eight cores (pytest-xdist; `-n logical` takes every processor, as CI does) |
| `uv run pytest -q` | the same in one process: an hour or two of tests, by the machine |
| `uv run hatch test --cover` | the suite with coverage |

The matrix is hatch's: `[tool.hatch.envs.hatch-test]` in `pyproject.toml` defines the six environments, which hatch builds in its own environment folder (its data directory, or wherever `[dirs.env] virtual` in hatch's config says; `.hatch/` is git-ignored for that), resolving their dependencies itself. uv owns `.venv` and `uv.lock`, and the `dev` group carries hatch, so `uv run doit` reaches both. The matrix needs the Python versions; hatch downloads any it does not find on the path. A test keeps the `dev` group a superset of what the matrix environments get, so `uv run pytest` and `hatch test` see the same packages.

### What stops a bug from coming back

CI runs these on every pull request, besides the suite on each Python and on Windows. Each stands for bugs that ChartBook has had.

| Check | What it holds |
|---|---|
| `uv run ruff check` | undefined names, a file opened with no encoding, a loop variable read too late, the clock asked with no time zone, any exception caught with no reason given: the short list in `[tool.ruff.lint]` |
| `uvx ty@1.5.0 check` | a name read where it may have no value yet, an import of a name that is not there, and a call with too few or too many arguments. Only the kinds in `[tool.ty.rules]`, which are held at none |
| `tests/test_source_rules.py` | rules no linter has: a column is read by its own name, git is never asked with a hook's `GIT_DIR` nor without saying whose folder it reads, JSON and the files of a store are read by the readers in `chartbook.jsonfile`, every `chartbook …` in a message, a page or a text for assistants is a command that exists, with options it has, and what is put into one is quoted; a message names a project's file with forward slashes on every system; no list or map of five things or more is written twice; a pattern of a whole text ends in `\Z`, not `$`; and a store that is away is not passed over without a reason; a variable of the environment is stripped wherever it is read, and one that says yes or no is read by `config.says_yes`; a file that is written beside another, to be moved over it, has a name no other command can have at that moment and is removed where the write fails; nothing shipped names a folder of its author's; and a new project's `pyproject.toml` and `requirements.txt` name no exact version |
| `tests/test_every_reader_agrees.py` | every way to read a table gives the same names, types and values: `data.load` in each format, `data.sql`, a path given to polars, from the project and from a snapshot, for each file format. One list has the types (`TYPES`), one the names, one the readers and one the few right differences, each with its reason (`RIGHTLY_OTHERWISE`); a format, a reader or a polars type that is in none fails the suite |
| `tests/test_names_to_paths.py` | two names never have one file, folder or page, and each path made from a name is one that Windows takes. A function that makes a path from a name fails the suite until it is in `MAKERS`, or in `NO_NAME` with a reason |
| `TZ` in two CI jobs | the suite passes a day ahead of UTC and a day behind it |
| `tests/test_every_command_is_fast.py` | a budget for every command: the files it opens or looks at, how often it asks git or starts another program, how each of these grows with the store (and `store gc` with what it clears), the heavy packages it imports, and a time limit well above what it takes |
| `tests/test_every_command_behaves.py` | a damaged file ends in a message that names it (every command but `catalog build`), folders may have odd names, a command that reads changes no file, and one run again with nothing changed writes nothing. And what a stranger may have written: no command runs code from a folder that nobody trusted, no site is built through a link out of one, no odd value in a snapshot's record ends in a traceback or reaches the terminal, and a pipe in place of a store's file is not waited on |
| `tests/test_every_command_in_json.py` | every command answers with `--json` in one document of one form: where it works, refuses, is given a wrong option or finds something wrong, while everything around it prints; with the exit code it has without it. `tests/conftest.py` holds every answer that any other test prints to the same keys. An answer that a page shows is compared with what the command prints |
| `tests/test_every_command_changes_only_what_it_may.py` | every command changes only what its line in `tests/every_command.py` says; a reading one changes nothing, one typed again writes nothing, a file kept to its owner stays so, and none of 550 mistyped or refused ones changes a byte of the project, the stores or the settings |
| `tests/test_every_command_with_a_store_away.py` | one of two stores is gone, empty, half synced, read-only or something else: every command that uses it names it, loses nothing, makes nothing in its place and moves no pin back |
| `tests/test_every_command_stopped_at_a_write.py` | a command that writes, stopped at its writes by Ctrl-C, a full disk or a kill, leaves each file whole or absent, and finishes when it is typed again |
| `tests/test_every_command_beside_another.py` | two commands that write, one held at a write while the other runs, end as if one had come after the other |
| `tests/test_every_command_with_a_broken_file.py` | every kind of file that a command opens, made empty, cut short, nested too deep, a folder, not to be read, or given a value of a wrong type at any key: no traceback, the file is named, and nothing is changed. All JSON is read through `chartbook.jsonfile` |
| `tests/test_every_command_it_names_works.py` | each `chartbook` command that a message tells a person to type, in thirteen states that make commands say what to do, reviews that are asked for and out of date among them: it exists with those words, says the folder when it was asked about a project elsewhere, says the store where there are several, and is not the one just refused. A line of its own under "To review it:" is typed as it stands, and what that says to type too: it does not go in a circle, nor end where nothing is said to type, and "To see what is to review:" shows something. And no line that a command says has `None`, `,,`, a `{name}` that was not filled in, a number such as 0.30000000000000004, or, in what it quotes of a text, `**`, a link's brackets or a number without its unit |
| `tests/test_every_question_takes_any_answer.py` | every question that a command asks at a terminal, found in the code, is answered yes, no, Enter, something else and nothing: no traceback. And so where a file of the project was removed, cut short or changed while the person thought. A new question fails until it has a line in `ASKED`, or its tests are named in `ELSEWHERE` |
| `tests/test_every_kind_of_asset_is_alike.py` | a key of `chartbook.toml` that does something for three kinds of asset does it for every kind that takes it; the project, its snapshot, a catalog and the lockfile of a project that reads it by store, folder or git have the same hash of its data, its definition and its code; and `chartbook index diff` says each field of a record in a person's words. Kinds, keys and fields come from ChartBook's own lists |
| `tests/test_every_command_by_another_path.py` | every command gives the same answer for the same folder by another spelling: with `..` in it, as `.`, through a link, in other capitals, and a `CHARTBOOK_STORE` that is relative. In a folder whose name has `[ ]`, a quote, `%`, `#`, `{ }` and an accent it does the same as in a plain one. From a folder inside a project it works, or names the project's folder |
| `tests/test_every_command_grows_evenly.py` | twice the assets is about twice the work in every command: what each function calls is counted, not timed, in projects of 10, 20 and 40 dataframes and charts and half as many of each other kind, and none looks through every asset again for each. A new command fails until it is typed there or is in `NOT_HERE` with the reason |
| `tests/test_reviews_say_the_same_everywhere.py` | whether a review holds, after each way an asset can change, is the same in the audit, the list, a policy, the index, the site and the workbook; and, seen from elsewhere, in a catalog and in a project that takes the reviews for its own by store, folder or git. So too for the reviews that 0.9.1 recorded |
| `tests/test_reviews_outlive_a_move.py` | a project whose every asset is reviewed says the same, word for word, asked a second time, cloned (on Windows too), copied, moved, read through a link, touched, or with a `__pycache__` in its code. What is no change is a list: add to it |
| `tests/test_files_of_earlier_releases.py` | the reviews, the lockfile and the snapshot that each release since 0.9.1 wrote, in `tests/fixtures/written_by_*.zip`, are read by this version: each review holds, each pin is met, each asset pinned can be reviewed, its hashes are those of a new snapshot, and a rule in the old words stops nothing. What a command says to type is typed. After a release, `tests/written_by_a_release.py` makes the next zip with that release's code, and the test reads every zip there is |
| `tests/test_every_change_makes_a_snapshot.py` | each file that a build made, whatever kind of asset names it, is changed alone: `chartbook snapshot` makes a snapshot with the new bytes, and typed again makes none |
| `tests/test_messages_about_versions.py` | every command that meets a manifest, a lockfile, a store or a snapshot of a later ChartBook says it in one sentence and one command that is alone on its line, however ChartBook was installed |
| `tests/test_newer.py` | the notice of a later ChartBook: once a day, to a person at a terminal, and in no other case; no command waits for the network, and no test asks PyPI |
| `tests/test_sites_in_a_browser.py` | each kind of page of a React site, opened in Chrome from the disk, is drawn, with nothing on the console, nothing fetched from elsewhere and nothing pushed off a phone's screen. It needs the shell and Playwright, and skips itself without them: `cd web && npm ci && npm run build`, then `uv run --with playwright pytest tests/test_sites_in_a_browser.py`. CI requires it |
| `tests/test_sphinx_and_mkdocs_in_a_browser.py` | the same of every page of a Sphinx and of an MkDocs site, each also at a phone's width and as it prints, with a chart, frame or picture that shows nothing counted as a fault. It takes about a minute, needs Playwright and both site tools (`uv run --with playwright pytest …`), and CI requires it too |
| `tests/test_a_pdf_draws_what_its_page_draws.py` | the PDF of each kind of chart, whole and within limits, has the points, axes, bands, legend and units of its page. A new kind of chart needs a line in `CHARTS` of `tests/drawn_charts.py` |
| `web/test/limits.test.ts` | what a claim's limits make of each of these charts on a page is what Python makes of them in a paper. The shell reads Python's answers from `web/test/limits_cases.json`, which `uv run python -m tests.drawn_charts` writes; `tests/test_the_limits_of_a_chart_are_read_alike.py` fails where they are out of date |
| `tests/test_charts_against_pandas.py` | random tables, in any order, wide or long, with holes: each chart has the points, breaks, axes and bands that pandas computes from the same table |
| `web/test/own.test.ts` | the shell reads a name that comes from the data with `own(map, name)`: a column named `constructor` once stopped its page |
| `tests/conftest.py` | of every site that a test builds in its own process: a React site has every file its pages name, and each link, picture, script and anchor of a Sphinx or an MkDocs page leads somewhere (`tests/links_of_a_site.py`). A test with a dead link on purpose says so: `@pytest.mark.a_dead_link("what is in it")`. No line of these pages has a word of a program's own: `None`, `undefined`, a template that was not filled, a comma with nothing after it |
| `tests/test_every_number_a_page_links_is_checked.py` | a number that a page shows as linked to a claim's value is one that `chartbook run --check` and `chartbook audit` hold to it: some 70 ways to write the link, in every place that can hold a text, each with a wrong number. A new way or place needs a line in `WAYS` or `_places` |
| `tests/test_every_option_does_something.py` | every option of every command is typed, ends in words and not in a traceback, and changes what the command says or writes, or is in `THE_SAME` with the reason. A new option fails until it has a line in `TYPED` |
| `tests/test_links_of_a_site.py` | every kind of page of a pipeline's site links to every other, by its file and by `cb:`, and the reader gets there |
| `tests/test_sites_hold_any_text.py` | text that means something to Markdown, HTML, YAML or TeX, in every field of every kind of asset, is shown as written and leaves each page's headings, tables and lists as they were, on every kind of site. The fields come from the manifest's own lists (`tests/sites.py`), so a new one is tried too |
| `tests/test_a_site_built_again.py` | a site built again after a change is, byte for byte, the one built from nothing, and one built again with no change writes nothing. Every file that a page is made of is changed in turn |
| `tests/test_a_site_of_an_untrusted_folder.py` | from a folder that is somebody else's, a site has nothing from outside it: by a link, by a field, or by what a text asks for. What a snapshot says runs nothing on a catalog's own pages |
| `tests/test_a_report_with_files_beside_it.py` | an HTML report with a folder of pictures and styles beside it is whole on every site and in what `publish` stages |
| `tests/installed/check.py` | the two packages as people install them; and someone still on the last release (the template's `_chartbook_version`) reads what this version pinned and snapshotted, and this version what that one made; and a release after this one, which is this one with a later number: the tool or a project is brought to it before the other, the tool says that there is one, and each line that is then said is typed as it is; and a site made with Sphinx and with MkDocs from the newest version of every library, which `uv.lock` does not have. It also runs each Monday (`next-python.yml`), since a library can break a new installation with no change of ours |

A new command fails the suite until it has a line in `BUDGETS`, one in `LINES` of `tests/test_every_command_in_json.py`, and its keys in `src/chartbook/_answer_shapes.py`. It is then in `tests/test_every_command_behaves.py` too, but not in its check of a command run twice, which has a list of its own: `AGAIN`. The counts are what catches a slow command, as they are the same on every computer; the time limit is for a cost they miss, such as what polars and DuckDB read by themselves. If a budget stops you, look at what the command opens before you raise the number, and give the reason in the pull request.

The seven that begin with `test_every_command_` and use `tests/every_command.py` type every command on one small computer: three stores, four projects, a home. A new command fails until it has a `Line` in `COMMANDS` there, with the places it may change, and a command that writes fails until it is in a pair of `test_every_command_beside_another.py`. The files that are broken are found by what the commands open, and those that a person edits or git merges are listed in `EDITED` of `test_every_command_with_a_broken_file.py`: put a new one there. To be fast they try a share of the cases, the same ones each time. Before you change how ChartBook writes or reads its files, try them all, which takes many minutes: set `CHARTBOOK_EVERY_WRITE=1`, `CHARTBOOK_EVERY_STATE=1` and `CHARTBOOK_EVERY_FAULT=1`. The share of `test_every_command_with_a_broken_file.py` moves when a command gets a line, so CI also tries every file broken in every way with every command that opens it, in the job `every-fault`: `CHARTBOOK_EVERY_FAULT=1 uv run pytest -n logical tests/test_every_command_with_a_broken_file.py -k "not a_value_of_a_wrong_type"`.

Whether one of ChartBook's own files is there (the catalog, the settings, the trust record, a store's `store.json`) is asked with `chartbook.jsonfile.is_file`, which says no only where nothing is there and raises, naming the file, for a folder or a dead link in its place; `tests/test_source_rules.py` refuses `.is_file()` and `.exists()` on them.

A test whose build line only a POSIX shell reads (`$(…)`, `'…'`, `;`) says so with `@pytest.mark.posix`, and is skipped on Windows. Without the mark it fails on every system, and not on Windows alone. In CI a test that is skipped because a library is missing fails: only LaTeX and, outside the browser job, Playwright may be missing there.

When you fix a bug, ask which of these would have found it. A rule that covers every command is worth more than a test of the one that broke.

## Documentation

- Update docs for new features
- Add examples
- Keep README current

### Building Documentation

```bash
uv run doit sphinx
```

That runs the notebooks, then builds the site into `./docs` (for GitHub Pages).

## Building a release

The project template goes into the wheel and the sdist by `hatch_build.py`: the files git tracks in `template/`, and the commit they are at, which `chartbook init` writes into a new project's `.cruft.json`. Build a release from a clean checkout, with git and [Node](https://nodejs.org/) 24 or later at hand:

```bash
uv build
uv build --package chartbook-cli
```

Without Node the first one warns, still ends in "Successfully built", and leaves out the app that draws a site. So look before you publish: `python -m zipfile -l dist/chartbook-0.9.0-py3-none-any.whl` lists `chartbook/web/index.html`.

The first builds `chartbook`, and the second the tool, from `packages/chartbook-cli`. `uv run doit build_package` builds both, after the docs.

There are two packages, always at one version. All the code is in `chartbook`, with the few requirements a project's environment gets: a new one there goes into every project that uses ChartBook, so think twice. `chartbook-cli` has what only the command needs. A module that a project's script can import may use a library of the tool's only inside the function that needs it, and says what to install where it is missing (`formats.need_duckdb`). `tests/installed/check.py DIST` installs both from their wheels, as people do.

A build that cannot record the commit stops and says what to do: a folder whose `.git` git cannot read (git not installed, or a folder git does not trust), a copy with neither a `.git` nor an sdist's `PKG-INFO` (a source zip), a `template/` with changes git has not committed, or an sdist that records no commit. An editable install skips the hook, and `pip install chartbook` from PyPI runs no build, so only a build of the package itself meets this.

Between releases, `main` carries a development version: right after `0.7.0` is released, `src/chartbook/__about__.py` says `0.7.1.dev0`. An install from `main` then never reads as the release, and `pip install -U chartbook-cli` replaces it with the release when that comes out (a development version is older than its release). The skill's `chartbook-version` in `src/chartbook/skills/SKILL.md` (and its two copies) follows it. The template's `_chartbook_version` in `template/cookiecutter.json` stays at the last release, `0.7.0`: it is the floor a new project asks for, and a development version is on no index, so a project made from `main`, or moved to it by `cruft update`, could not be installed.

A release sets all of them to its own version (`0.8.0`), with the three places in `packages/chartbook-cli` that say it. Then `uv lock` writes the new version into `uv.lock`, and in `docs_src/changelog.md` `[Unreleased]` becomes `[0.8.0] - 2026-12-24`. Tests keep the versions in step: those and the skill's equal to the package's, and the template's equal to it at a release and an earlier release in between. Where `SINCE` in `src/chartbook/lock.py` names a development version (`0.8.0.dev0`), the release sets it to the final one (`0.8.0`); a test stops a release that did not. Once the release is published, `main` moves on to the next development version (`0.8.1.dev0`). When a breaking change is merged after that, the next release is no patch release, and the development version says so (`0.9.0.dev0`).

Publishing is by hand, never a doit task: after the tag, from the clean checkout at that commit,

```bash
uv build
uv build --package chartbook-cli
uv publish dist/chartbook-0.9.0.tar.gz dist/chartbook-0.9.0-py3-none-any.whl
uv publish dist/chartbook_cli-0.9.0.tar.gz dist/chartbook_cli-0.9.0-py3-none-any.whl
```

That is PyPI, with the token from `UV_PUBLISH_TOKEN` or `--token`.

`chartbook` goes first, since `chartbook-cli` asks for exactly that version of it. Name the files. `uv publish` alone uploads everything in `dist/`, which keeps the builds of before, development versions among them, and PyPI never takes a version number twice.

### The docs and the demo catalog

GitHub Pages serves the docs from the `docs/` folder of this repository's `gh-pages` branch. It serves the demo catalog, the one that {doc}`the tutorial <tutorials/explore-a-catalog>` makes, from a repository of its own, [backofficedev/demo-catalog](https://github.com/backofficedev/demo-catalog). The numbers of the tutorial's example PDF link into it, so one script makes both. It does what the tutorial says, and publishes nothing:

```bash
cd web
npm ci
npm run build
cd ..
uv run python docs_src/_demo/make_demo_catalog.py
```

It clones the four public repositories into a temporary folder, and takes some five minutes. It needs `xelatex` and `pdftoppm` (of Poppler). Where the four are ready for the release on your computer and not pushed yet, add `--projects-in FOLDER`, the folder that holds them: it clones what is committed there. If they ask for the version to be released, which PyPI does not have yet, build the wheels first and run the last line as `UV_FIND_LINKS=$PWD/dist uv run …`. It writes:

- `docs_src/_static/examples/us-rates-outlook.pdf`, and the pictures of it on the docs' home page and in the tutorial, which are committed to `main` and reach the site with the docs;
- `_build/demo-catalog/`, some 90 MB, which is not committed to `main`.

It stops, and writes nothing, where one of them holds a folder of your computer, its name or an email address, or where a link of the PDF has no page in the catalog.

At a release:

1. Run the script before the tag, at the version to be released: the foot of each page of the catalog says which ChartBook made it. Commit the PDF and the pictures.
2. Put the catalog in its repository, as one commit in place of the earlier one, so that the repository does not grow by some 30 MB each time:

   ```bash
   cd _build/demo-catalog
   git init -b main
   git add -A
   git commit -m "The demo catalog, made with ChartBook 0.9.3"
   git push --force https://github.com/backofficedev/demo-catalog.git main
   ```

   The script has written its `README.md`, and the `.nojekyll` that GitHub Pages needs. In the settings of the repository, Pages serves the branch `main` from `/`, which is set once.
3. Replace what is in `docs/` on `gh-pages` with a fresh `uv run doit sphinx`.
4. When GitHub Pages has built both, click a few numbers of the PDF on the site. Push the four projects, if they were not, so that the catalog's links to their commits work.

Where neither the tutorial's repositories nor the look of a catalog has changed, keep the PDF and the catalog that are there.

## Questions?

- Open an issue for discussion
- Check existing issues first
- Be respectful and constructive 