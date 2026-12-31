# Design: trust, for a build of files on this machine

```{note}
Decided with the maintainer on 2026-10-18, after the review before 0.2.0 asked where a local
build's trust comes from. It says what a build of a pipeline's folder may do before you have said
you trust that pipeline, how you say so, and what a record of it looks like. Built with this page,
2026-10-18: `chartbook trust`, the record, and the gates.

Changed since: a catalog lists stores and renders stored snapshots (0.4.0, {doc}`versioned-catalog`),
so it has no member folders to trust and runs no script. `chartbook trust --members` and
`chartbook catalog add` are gone with them, and what this page said of a catalog's members is taken
out: `chartbook trust FOLDER` trusts a folder and every pipeline under it. `chartbook build` became
`chartbook run`, and `chartbook check` became `chartbook run --check`.

Changed 2026-12-09, before 0.7.0: a catalog's own folder takes the render's gate, as a pipeline's
does. A catalog had been let through on the reasoning above, but its own files (a logo, a favicon,
site pages) go into its site, so an untrusted catalog with `logo = "../../secret.txt"` copied any
file in. The machine's own catalog in `~/.chartbook` is still let through: ChartBook writes it.
```

## The problem

A build of a folder trusted its `chartbook.toml` completely. Three things followed. `chartbook
docs` ran a dataframe's SQL `query` to show its first rows, and DuckDB's SQL reads any file on the
machine (`read_csv('~/.aws/credentials')`), so the manifest decided what landed on a page. The
manifest's `logo`, `favicon`, `site_dir`, a note's `path` and a write-up's `docs_path` could name
any file on the disk, and the build copied it into the site. And `chartbook build` and `chartbook
run` ran the pipeline's build script, which is code. None of this matters for your own work. It
matters the day you clone a stranger's pipeline to look at it, and publish what the build made.

A build of files from a store already runs as a build of files that are not your own
(`chartbook.config.untrusted_source`, {doc}`versioned-catalog`): no template from the folder, every
template in Jinja's sandbox, only pages and pictures from the site folder, no table or query run, no
path outside the folder, no notebook run. This page brings a local folder under the same rule until
you say otherwise.

## What you say, and what it allows

You trust a **pipeline** (a folder) or a **repository** (any clone whose `origin` is it), at one of
two levels:

| Level | `chartbook docs build` | `chartbook run` |
|---|---|---|
| none (the default for a folder you did not make) | As a build of files from a store: no query run (the glimpse says the query was not read, and why), no template or file from outside the folder, Jinja's sandbox. The site is still built, with a warning that says how to trust the folder; a manifest that names a file outside the folder stops the render, naming the entry, as it stops a version's build. | Refused, naming the folder, its ID and the command that trusts it. |
| `render` | As your own: queries run for glimpses and the index, files the manifest names are read wherever they are. | Refused: trusted to render, not to run. |
| `run` | As your own. | The build script runs. |

`run` includes `render`. A third level later is a new word in the same file; nothing here depends
on there being two.

## How you say it

```console
chartbook trust                      # this folder, at "run"
chartbook trust --render             # this folder, to render only
chartbook trust ../rates             # another folder
chartbook trust --repository         # this folder's origin repository: every clone of it
chartbook trust --list               # what is trusted, and how
chartbook trust --forget [PATH]      # no longer
chartbook trust --forget --repository   # no longer, for this folder's repository
```

A folder's trust covers the folders inside it, so `chartbook trust ~/GitRepositories/ftsfr` trusts
every pipeline under it, and `chartbook trust ~` would trust them all; the command says so when the
folder has no `chartbook.toml`. A repository's trust covers any folder whose `origin` remote names it
(`chartbook.identity.repository_key`), wherever it is cloned.

A git worktree of a trusted folder is trusted too: see "Git worktrees" below.

One command records trust without being asked to. A project `chartbook init` makes is recorded
at `run` as it is made: you made it. It says so in one line.

Two things are trusted without a record. Under `CI` (the environment variable, as the store's notes
already use it), the checkout is trusted at `run`: the top of the git repository the working
directory is in, or the working directory itself. A runner builds its own checkout, and a pull
request from a fork runs its code in CI whatever ChartBook does. `CHARTBOOK_TRUST=all` trusts every
folder at `run` (the test suite runs so; a container that is nothing but your own code may); it is
the one value the variable takes, and another is said once, and ignored. A build of files from a
store (`CHARTBOOK_UNTRUSTED_SOURCE=1`) is never trusted, whatever the record says.

A `git` dependency is built in ChartBook's own copy of its commit, by its own build script: naming
it in `[dependencies]` is the trust for that, as installing a package is for its code, and the
pipeline that names it must itself be trusted at `run` for `chartbook build` to run at all. A `git`
dependency of that dependency is built on the same trust. Their builds are given the keys in the `.env` of the pipeline
that is trusted (`chartbook.env.get`), and only then.

## The record

`~/.chartbook/trust.toml`, this user's, beside `chartbook.toml`, `sources.toml` and `machine-id`.
Written by `chartbook trust` and by `chartbook init`, whole or not at all; read by every build on
this machine.

```toml
# Pipelines you have trusted (chartbook trust): their queries and build scripts run here, and the
# files their manifests name are read wherever they are.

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

A folder's level is the highest of every entry that covers it. The file is read as settings are:
one that cannot be read stops the command, naming the file; an entry of another shape (a relative
`path` among them, which would name another folder from each folder a command is run in) is passed
over with a warning naming the file and the entry (TOML gives no line for a table), and a write
keeps it as it was. A `pipeline` or `repository` key that is a table rather than an array is passed
over the same way, and a write refuses to rewrite the file rather than drop it. `since` is written
as a string, ISO 8601 with `Z`; one written as a TOML date-time is read. The `id` and `repository`
of a `[[pipeline]]` entry are notes for you; a stranger's manifest claiming your `[project] id`
gains nothing, since the entry is matched by path. A `[[repository]]` entry is matched by the
folder's `origin` remote, which you set when you cloned; a folder you did not clone yourself (an
archive unpacked with its `.git/` inside) may name any repository in its `.git/config`, so trust a
repository only for clones you made, and trust such a folder by its path.

## Git worktrees

*Decided 2026-12-29 by the maintainer.* Agents that work side by side each have a git worktree of
one project, and each stopped at `chartbook trust`. The code is that of a repository the person
trusts, on their own disk, so a worktree of a trusted folder is trusted with it.

- **What it gives.** The same level and the same reach. An entry for `~/repo/pipelines/a` gives
  `pipelines/a` of each worktree of `~/repo`, and nothing beside it. An entry for a folder that
  holds `~/repo` gives every worktree of `~/repo`, wherever it is.
- **What it does not.** Trust of a worktree is of that folder: the main folder and the other
  worktrees get nothing from it. A clone, a submodule, a copy of a worktree's folder and a worktree
  of a bare repository, or of one whose `.git` folder is somewhere else, get nothing, since
  no trusted folder holds the repository. Trust those by themselves.
- **Two files have to agree.** A worktree has a file `.git` that names
  `<main>/.git/worktrees/<name>`. Whoever made the folder wrote that file, so it is only a claim. It
  counts when `<main>/.git/worktrees/<name>/gitdir`, which is in the trusted folder, names this
  folder's own `.git` file at the place where the folder is. git writes it when a worktree is
  made, moved with `git worktree move`, or repaired. After a plain `mv` the two do not agree until
  `git worktree repair`.
- **In this order.** The `.git` file is read as text. Only if the record covers the folder it names
  is anything there opened, and that is the one file `gitdir`. No git is run, and no configuration
  read. A path that goes through a link inside the trusted folder is judged by where it leads, as
  every trusted path is.
- **What it asks of the person** is what trust of a folder already does: `git checkout` there puts any branch in
  a trusted folder, and `git worktree add` puts it in another one. A branch of a stranger's that is
  checked out in a worktree is run as it would be in the main folder.
- **What is said.** `chartbook trust` and `chartbook trust --list` name the worktrees that follow a
  folder. `chartbook trust --forget` names those that lose it, and those that keep trust by an entry
  of their own. Typed in a worktree that has no entry, it says which folder's entry the trust is from.

Nothing about worktrees is written in the record: which there are is read each time. A worktree
that is removed leaves nothing trusted, and taking trust from the main folder takes it from all.

## Where the gate is

- `chartbook.config`: `trust_of(folder)` gives `"run"`, `"render"` or None, from the record, `CI`,
  `CHARTBOOK_TRUST`; `record_trust`, `record_repository_trust`, `forget_trust`, `read_trust`.
  `untrusted_source()` is unchanged: the environment variable, for a build of files from a store.
- `chartbook docs` (`cli._render_site`): a pipeline folder with no trust renders as a store build
  renders (`CHARTBOOK_UNTRUSTED_SOURCE=1` is set for the render, before anything is read, and put back after), with
  a warning that says why and how to trust it. A catalog renders stored snapshots, each as a build
  of files from a store, and asks for no trust.
- `chartbook build` and `chartbook run` (`run.run`, so that the library is gated as the command is):
  every folder whose script would run must be trusted at `run`, else `RunError` with the list and the
  command. The check is made once the order of the run is known, so a `git` dependency may be
  fetched into ChartBook's own cache before an untrusted pipeline is refused; nothing of either
  runs. A catalog runs no script: `chartbook run` in a catalog's folder says so and stops.
- `chartbook create-data-glimpses` and `chartbook publish` read and copy the files the manifest
  names, so they take the render's gate and run their work in the same untrusted mode: in a folder
  with no trust, a path outside the folder is refused as the manifest loads, and no query is run.
- `chartbook restore` runs nothing and is not gated, and in a folder with no trust it puts nothing back through
  a link that leads out of the folder or into its `.git`: git keeps links, so a stranger's repository could
  otherwise choose where a new file of its own goes. `chartbook docs build` writes no site through one there either.
- `chartbook run --check` reads and executes nothing, and is not gated; it says the folder's level
  in its last line when the level is not `run`.
- `chartbook init` records the new project at `run` and says so in one line. When the record cannot
  be written (no home folder), it says so and goes on.

## Asked at a terminal

*Changed 2026-10-19, at the maintainer's word*: refusing a build until `chartbook trust` was typed
was annoying, and the first build of a folder now asks, once, when a person is there to answer.

```text
ChartBook has not run the code in this folder before:
  ~/GitRepositories/rates  (acme/rates, github.com/acme/rates)
Its build command runs on this machine:
    doit
  y  it's mine: trust this folder, the folders inside it and its git worktrees, and don't ask again
  r  render its site only, without running its code
  n  stop
Trust this folder? [y/r/N]:
```

- **Who is asked.** A person: stdin and stderr are terminals (a closed one is none), `CI` is not
  set, and this is not a build ChartBook is running (`CHARTBOOK_BATCH` on, `CHARTBOOK_RUN_DIR`), nor a
  build of files from a store (`CHARTBOOK_UNTRUSTED_SOURCE`). Everyone else behaves as this
  page says above: a script's behaviour does not depend on the prompt, and CI never hangs on one.
- **When.** At the first gate a folder meets: `chartbook build` and `chartbook run` before the build
  script (`cli._ask_before_running`), `chartbook docs generate`, `catalog generate`, `publish` and
  `create-data-glimpses` at the render's gate (`cli._require_trust_to_render`). One command asks once
  (`cli._trust_answers`); `chartbook build`'s render does not ask again.
- **The answers.** `y` records the folder at `run`, as `chartbook trust` there would; one level, so
  a person need not learn two. Because a yes then lets a later `chartbook build` run without asking,
  a question asked while only rendering shows the build command too, and says the trust covers the
  folders inside and the git worktrees. `r` renders without running the build command: a folder not trusted at all as a
  build of files from a store, one trusted to render as before. It is offered where there is a site
  to render (not by `run`), and is called "render its site only", not "safe mode": notebooks and pages
  still render, and what is held back is code, queries and outside files. Enter, `n`, end of input and
  Ctrl-C stop at once; any other answer is asked again. Enter means stop because the default answer
  should do nothing surprising. The answer is read in short waits, so that Ctrl-C stops even when
  the system hands the interrupt to another of the process's threads (polars runs its own).
- **What is shown** of a folder is someone else's text: folded (blank lines, runs of space), with
  any control or format character written as `<U+…>`, ten lines at most, so a manifest cannot pad the
  build command off the screen or reorder it with a right-to-left mark.
- **Several folders** (a run with `--upstream`, which builds the folders it depends on first) are
  asked about once, `[y/N]`, each listed with its build command; the question says that their
  scripts run now. `y` records them all, as `chartbook trust` in each would.
- **Not asked about:** a `git` dependency (naming it is the trust, above), a folder trusted already,
  and a build of files from a store.

## Not doing, and later

- A prompt that chooses the level (`render` or `run`) or a parent folder: `chartbook trust --render`,
  `chartbook trust <parent>` and `--repository` say those.
- No trust by `[project] id`, since a manifest can say any ID.
- Telling a clone you made from a folder that arrived with a `.git/config` naming a repository you
  trust: `origin` is taken at its word. The record says to trust a repository only for clones you
  made.
- Trust carried in a shared store's notes, or by an organization's settings file. A machine's trust
  is its user's.
