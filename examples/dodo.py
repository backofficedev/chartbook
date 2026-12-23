"""Root dodo.py - Orchestrates builds across all pipelines and generates catalog docs for GitHub Pages.

Two ways of building a pipeline and declaring its build ready are shown:

- yield_curve and rate_forecast are built with `chartbook run`, and then
  `chartbook snapshot`, with no option: the two commands a person types.
  A run leaves a note of what it built from and what it left, and the
  snapshot is held against it. `chartbook run` runs a build script only in
  a folder you have said is yours to run: once, `chartbook trust .` here.
- fred_charts is built some other way, by its own doit, as a job elsewhere
  or a Makefile would build it. No run built those files, so there is
  nothing to hold them against, and its snapshot is typed with `--as-is`:
  take what is on disk as it is.

rates_paper, a short LaTeX paper, is built with `chartbook run` too. It
cites yield_curve and rate_forecast with `mode = "results"`: it reads their
committed claims and tables from git at a commit, so it waits for no build
and no snapshot of theirs.

Every task here runs another build: a pipeline's own doit, or a chartbook
command. doit cannot see into those, so each task declares what that build
reads and makes, and a second run with nothing changed runs nothing:

- its sources are the files git tracks, or does not ignore, in the folder
  (`git_files`): what is built there (_data/, _output/, docs/) is ignored,
  and so is not a source;
- what it makes is the pipeline's site and every asset its chartbook.toml
  declares with a path (`made_by`); a missing one brings the build back;
- what is not a file and still decides what a build does is compared with
  what it was after the task last ran (`unchanged`): the commit, the store
  and the snapshots in it, and the lockfiles that say what a pipeline reads;
- a build by `chartbook run` is up to date only while the folder is what
  that run built (`built_by_a_run`): the run's note of the build, which
  the snapshot that follows is held against, is kept in ChartBook's cache
  and not in the folder.

The examples are test pipelines, and their snapshots go to a store of their
own: `examples/_store/`, which git ignores. Every chartbook command here is
given that store (`typed`), whatever store the machine's own catalog or
settings name, so that building the examples puts nothing in the store a
person's real pipelines are kept in. The examples' catalog names the same
folder.

The project's own dodo.py runs this whole build as one task, and takes what
it reads and makes from `sources`, `outputs` and `context` here.
"""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from doit.action import CmdAction

from chartbook.resolve import declared_files

DOIT_CONFIG = {
    "backend": "sqlite3",
    "dep_file": "./.doit-db.sqlite",
    "num_process": 4,  # Run up to 4 tasks in parallel
}

BASE_DIR = Path(__file__).parent
CATALOG_DIR = BASE_DIR / "catalog"
CATALOG_DOCS = CATALOG_DIR / "docs"
ROOT_DOCS = BASE_DIR / "docs"
YIELD_CURVE_DIR = BASE_DIR / "yield_curve"
FRED_CHARTS_DIR = BASE_DIR / "fred_charts"
RATE_FORECAST_DIR = BASE_DIR / "rate_forecast"
RATES_PAPER_DIR = BASE_DIR / "rates_paper"
PIPELINE_DIRS = [YIELD_CURVE_DIR, FRED_CHARTS_DIR, RATE_FORECAST_DIR, RATES_PAPER_DIR]
#: The examples' own store, which git ignores: no snapshot of an example is made anywhere else
STORE_DIR = BASE_DIR / "_store"
#: Settings that name the examples' catalog as the catalog, for the commands typed here
SETTINGS_FILE = BASE_DIR / "settings.toml"


def typed(command):
    """A command as a person types it, given the examples' own store and catalog.

    `CHARTBOOK_STORE` is the process's only store, above the stores of the
    machine's catalog and of its settings: without it a snapshot here
    would be made in the store a person keeps their real pipelines in,
    and their catalog would list the examples at every commit of this
    repository.

    `CHARTBOOK_SYSTEM_SETTINGS` names `examples/settings.toml`, which says
    the catalog is the examples' own. A snapshot on a machine with no
    catalog makes one in the person's home, over the store in use: here
    that would be a catalog of their own over the examples' store, for
    every later command of theirs. With a catalog named, none is made.

    Both are set for the command alone, and not in this process, which
    the project's dodo and the tests load this file into.
    """
    return CmdAction(
        command,
        env={**os.environ, "CHARTBOOK_STORE": str(STORE_DIR), "CHARTBOOK_SYSTEM_SETTINGS": str(SETTINGS_FILE)},
    )


def git_files(*folders):
    """The files git tracks, or does not ignore, under *folders*: a build's sources, for file_dep.

    A file someone is working on and has not committed counts; what the
    build itself makes, which git ignores, does not.
    """
    try:
        listed = subprocess.run(
            ["git", "-C", str(BASE_DIR), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
             *(str(folder) for folder in folders)],
            capture_output=True, text=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        raise RuntimeError(
            f"git could not list the files under {BASE_DIR}. The examples are built in a checkout of the "
            f"repository, with git installed."
        ) from e
    # A file deleted and not yet committed is still listed, and is no source
    return sorted(path for path in (BASE_DIR / name for name in listed.split("\0") if name) if path.is_file())


def made_by(pipeline_dir):
    """What a pipeline's build makes: its site, and every generated asset its chartbook.toml declares with a path."""
    sources = set(git_files(pipeline_dir))
    return [
        pipeline_dir / "docs" / "index.html",
        *(absolute for _, _, absolute in declared_files(pipeline_dir) if absolute not in sources),
    ]


def unchanged(name, fingerprint):
    """An uptodate check on what is not a file.

    *fingerprint()* is compared with what it gave after the task last ran,
    and the task runs when they differ. It is taken when the task is looked
    at, and again after the task has run, so that what the task itself
    changes (the lockfile its build writes, the snapshot it makes) is what
    the next run is compared with. Nothing is saved after a failure, so the
    task runs again.
    """

    def check(task, values):
        task.value_savers.append(lambda: {name: fingerprint()})
        return values.get(name) == fingerprint()

    return check


def commit():
    """The commit the examples are at; empty in a repository with no commit yet."""
    result = subprocess.run(["git", "-C", str(BASE_DIR), "rev-parse", "HEAD"], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def store_and_snapshots():
    """The store, and which snapshots are in it: one made or removed there, by anyone, changes this.

    Read from the store when a task is looked at, not when this file is loaded.
    """
    from chartbook.store import FolderStore

    listing = "\n".join(str(path) for path in FolderStore(STORE_DIR).all_snapshot_files())
    return str(STORE_DIR) + "\n" + hashlib.sha256(listing.encode("utf-8")).hexdigest()


def its_snapshots(pipeline_dir):
    """An uptodate check for a pipeline's snapshot: the store, and which snapshots of that pipeline are in it.

    Of that pipeline alone: another pipeline's snapshot, made later in the
    same run, is nothing this one's snapshot is of, and would have it run
    again on the next build to say "No new snapshot".
    """

    def fingerprint():
        from chartbook.store import FolderStore

        # A snapshot's record is at <kind>/<scope>+<name>/<made>/_chartbook/snapshot.json
        mine = [
            str(path) for path in FolderStore(STORE_DIR).all_snapshot_files()
            if len(path.parts) > 3 and path.parts[-4].endswith(f"+{pipeline_dir.name}")
        ]
        return str(STORE_DIR) + "\n" + hashlib.sha256("\n".join(mine).encode("utf-8")).hexdigest()

    return unchanged(f"snapshots of {pipeline_dir.name}", fingerprint)


def lockfiles():
    """What each pipeline has pinned, as its lockfile says.

    A lockfile is written by the pipeline's own build (so it is no
    file_dep: there is none before the first build) and moved by `chartbook lock
    inputs --update`, which rebuilds nothing.
    """
    digests = []
    for pipeline_dir in PIPELINE_DIRS:
        lock = pipeline_dir / "chartbook.lock"
        digests.append(hashlib.sha256(lock.read_bytes()).hexdigest() if lock.is_file() else "")
    return "\n".join(digests)


# What a snapshot is of, and what the catalog and the check read, that is not a file
AT_COMMIT = unchanged("commit", commit)
IN_STORE = unchanged("store", store_and_snapshots)
PINNED = unchanged("lockfiles", lockfiles)


def built_by_a_run(pipeline_dir):
    """An uptodate check: whether a pipeline's folder is what `chartbook run` last built there, so that a snapshot would not stop for that.

    `chartbook run` leaves a note of each build, in ChartBook's cache on
    this machine and not in the folder, and `chartbook snapshot` holds the
    folder against it. doit knows nothing of that note: with the built
    files all there it calls the build up to date, and the snapshot after
    it would stop where the note is gone (a cache that was cleared; files
    copied in from another machine), is of other source (a run by hand at
    another commit), or is of other built files (one written over by
    hand; one the pipeline's own doit rebuilt, typed in its folder). So
    `chartbook run` is typed again there, as a person does before a
    snapshot: the pipeline's own doit rebuilds what it finds out of date,
    which may be nothing, and the run leaves its note. Whatever else
    stops a snapshot (work that is not committed, a pin that is missing)
    is not asked here, and is the snapshot's to say.
    """

    def check(task, values):
        from chartbook import built

        return built.would_hold(pipeline_dir, built.pipeline_of(pipeline_dir))

    return check


def say_what_is_taken_as_it_is(pipeline_dir):
    """Before `chartbook run` is typed: name the built files that are not as the last run left them (module-level for pickling).

    A run rebuilds what its build finds out of date and no more, and
    notes the rest as it is. So a built file changed since the last run,
    by hand or by another tool, and not written anew by this one, is in
    the snapshot that follows, which says nothing of it: typed alone,
    that snapshot would have stopped and named the file. It is named
    here instead, where the last run's note is there to tell it by: with
    no note, one of another machine, or one of a build that did not end,
    nothing says how a file was left, and nothing is said.

    It only says. Whatever goes wrong in the asking is the run's to say,
    which is typed next.
    """
    from chartbook import built

    try:
        built.check(pipeline_dir, built.pipeline_of(pipeline_dir))
    except built.NotHeld as refusal:
        # One that is gone cannot be taken as it is: the build writes it, or the run says it is not there
        changed = [name for name in refusal.outputs if not name.endswith(" (gone)")] if refusal.why == "differ" else []
        if changed:
            named = ", ".join(changed[:10])
            more = f", and {len(changed) - 10} more" if len(changed) > 10 else ""
            print(
                f"{pipeline_dir.name}: not as the last `chartbook run` left them: {named}{more}. "
                f"This run takes as it is each one its build does not write anew.",
                flush=True,
            )
    except Exception:  # noqa: BLE001 - it only says, and never stops a build
        pass


def pinned_elsewhere(pipeline_dir):
    """The pipeline a lockfile pins a snapshot of that the examples' store does not hold; None where every pin is here, or there is no lockfile.

    Git ignores an example's lockfile: it is the build's own, written by
    the first run and left alone after that. One written while the
    examples' snapshots were made in another store (the machine's own,
    before the examples had theirs), or before `examples/_store/` was
    removed, pins a snapshot that is not here.
    """
    import json

    from chartbook import snapshot
    from chartbook.store import FolderStore

    try:
        doc = json.loads((pipeline_dir / "chartbook.lock").read_text(encoding="utf-8"))
        if isinstance(doc.get("inputs"), dict):
            dependencies_lists = [doc["inputs"].get("dependencies") or []]
        else:
            records = doc["records"]
            dependencies_lists = [
                record.get("dependencies")
                for record in (records if isinstance(records, list) else [])
                if isinstance(record, dict) and record.get("kind") == "Pipeline"
            ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None  # none yet, or one the run itself will speak of
    held = {(taken.pipeline, taken.commit, taken.made_at) for taken in snapshot.readable_snapshots(FolderStore(STORE_DIR))[0]}
    for dependencies in dependencies_lists:
        for entry in dependencies if isinstance(dependencies, list) else []:
            if not isinstance(entry, dict) or not entry.get("snapshot"):
                continue
            location = entry.get("location") if isinstance(entry.get("location"), dict) else {}
            pinned = (entry.get("pinned_from") or entry.get("id"), location.get("commit"), entry["snapshot"])
            if not all(isinstance(part, str) for part in pinned):
                continue  # not a pin as ChartBook writes one: the run itself will speak of it
            if pinned not in held:
                return pinned[0]
    return None


def pins_are_in_the_store(pipeline_dir):
    """An uptodate check: whether every snapshot the pipeline's lockfile pins is in the examples' store.

    Where one is not, the build would still be called up to date, its
    files being as the last run left them and the rows it read the same,
    and the snapshot after it would stop on every run: nothing in this
    store says what the pinned snapshot was made from. So the build is
    run, and begins by removing that lockfile (`forget_a_pin_of_another_store`).
    """

    def check(task, values):
        return pinned_elsewhere(pipeline_dir) is None

    return check


def forget_a_pin_of_another_store(pipeline_dir):
    """Before `chartbook run` is typed: remove a lockfile that pins a snapshot the examples' store does not hold (module-level for pickling).

    The run then pins the snapshot that is here, as a first run does. A
    lockfile whose pins are all here is left as it is.
    """
    pinned = pinned_elsewhere(pipeline_dir)
    if pinned is None:
        return
    (pipeline_dir / "chartbook.lock").unlink()
    print(
        f"{pipeline_dir.name}: chartbook.lock pinned a snapshot of {pinned} that the examples' store "
        f"({STORE_DIR}) does not hold, made in another store or since removed. The lockfile is the "
        f"build's own here, and is removed: this run pins the snapshot that is in the store.",
        flush=True,
    )


def context():
    """The uptodate checks on everything that is not a file and still decides what this build does."""
    return [AT_COMMIT, IN_STORE, PINNED]


def sources():
    """Every source of the examples' build: the files git tracks, or does not ignore, under examples/."""
    return git_files(BASE_DIR)


def outputs():
    """Everything the examples' build makes: each pipeline's site and declared assets, the catalog's site, and its copy for GitHub Pages."""
    return [
        *(made for pipeline_dir in PIPELINE_DIRS for made in made_by(pipeline_dir)),
        CATALOG_DOCS / "index.html",
        ROOT_DOCS / "index.html",
        ROOT_DOCS / ".nojekyll",
    ]


def catalog_inputs():
    """What the catalog's site and its check are made from: the catalog's own files, and every pipeline's sources and build."""
    return [
        *git_files(CATALOG_DIR, *PIPELINE_DIRS),
        *(made for pipeline_dir in PIPELINE_DIRS for made in made_by(pipeline_dir)),
    ]


def copy_docs_action():
    """Copy catalog/docs to ./docs and add .nojekyll (module-level for pickling)"""
    # Remove existing docs if present
    if ROOT_DOCS.exists():
        shutil.rmtree(ROOT_DOCS)
    # Copy catalog/docs to root/docs
    shutil.copytree(CATALOG_DOCS, ROOT_DOCS)
    # Create .nojekyll file
    (ROOT_DOCS / ".nojekyll").touch()


def task_build_yield_curve():
    """Build yield_curve with `chartbook run`"""
    return {
        # `chartbook run` runs the `build` script yield_curve's chartbook.toml
        # names, which is `doit`, in its folder, and leaves a note of the
        # build for the snapshot below
        "actions": [
            (say_what_is_taken_as_it_is, [YIELD_CURVE_DIR]),
            typed(f"chartbook run --project-dir {YIELD_CURVE_DIR}"),
        ],
        "file_dep": git_files(YIELD_CURVE_DIR),
        "targets": made_by(YIELD_CURVE_DIR),
        "uptodate": [built_by_a_run(YIELD_CURVE_DIR)],
        "verbosity": 2,
    }


def task_build_fred_charts():
    """Run doit in fred_charts directory: the example that is not built by `chartbook run`"""
    return {
        # Built as a job elsewhere, a Makefile or a habit of years would
        # build it: no note of this build is left, and none is looked for
        "actions": [typed(f"doit -f {FRED_CHARTS_DIR / 'dodo.py'}")],
        "file_dep": git_files(FRED_CHARTS_DIR),
        "targets": made_by(FRED_CHARTS_DIR),
        "verbosity": 2,
    }


def task_snapshot_yield_curve():
    """Declare yield_curve's build ready for the pipelines that depend on it"""
    return {
        # A snapshot is what rate_forecast pins: it never reads yield_curve's
        # folder. It needs everything in that folder to be committed. It is
        # of what yield_curve built, and its documents, at the commit it is
        # at, in the store: with none of those changed there is nothing to
        # declare, and chartbook would make no new snapshot either.
        #
        # No option: `chartbook run` built these files, above, and the
        # snapshot is held against the note that run left.
        "actions": [typed(f"chartbook snapshot --project-dir {YIELD_CURVE_DIR}")],
        "file_dep": [*git_files(YIELD_CURVE_DIR), *made_by(YIELD_CURVE_DIR)],
        "uptodate": [AT_COMMIT, its_snapshots(YIELD_CURVE_DIR)],
        "task_dep": ["build_yield_curve"],
        "verbosity": 2,
    }


def task_build_rate_forecast():
    """Build rate_forecast, which reads yield_curve's data, with `chartbook run`"""
    return {
        # `chartbook run` pins yield_curve's snapshot the first time and
        # leaves the pin alone after that, and then runs rate_forecast's
        # `build` script, which is `doit`; a pin `chartbook lock inputs --update`
        # moved is what its model is trained on next
        "actions": [
            (forget_a_pin_of_another_store, [RATE_FORECAST_DIR]),
            (say_what_is_taken_as_it_is, [RATE_FORECAST_DIR]),
            typed(f"chartbook run --project-dir {RATE_FORECAST_DIR}"),
        ],
        "file_dep": [*git_files(RATE_FORECAST_DIR), YIELD_CURVE_DIR / "docs" / "index.html"],
        "targets": [*made_by(RATE_FORECAST_DIR), RATE_FORECAST_DIR / "chartbook.lock"],
        "uptodate": [PINNED, pins_are_in_the_store(RATE_FORECAST_DIR), built_by_a_run(RATE_FORECAST_DIR)],
        "task_dep": ["snapshot_yield_curve"],
        "verbosity": 2,
    }


def task_snapshot_fred_charts():
    """Publish the FRED pipeline for the store catalog, taking its files as they are."""
    return {
        # `--as-is`: fred_charts' own doit built these files, above, and
        # not `chartbook run`, so there is no note to hold them against.
        # Without the option this stops, and says to build with
        # `chartbook run` or to type `--as-is`.
        "actions": [typed(f"chartbook snapshot --as-is --project-dir {FRED_CHARTS_DIR}")],
        "file_dep": [*git_files(FRED_CHARTS_DIR), *made_by(FRED_CHARTS_DIR)],
        "uptodate": [AT_COMMIT, its_snapshots(FRED_CHARTS_DIR)],
        "task_dep": ["build_fred_charts"],
        "verbosity": 2,
    }


def task_snapshot_rate_forecast():
    """Publish the consumer after its upstream pin and model are built."""
    return {
        # No option, as for yield_curve: `chartbook run` built it
        "actions": [typed(f"chartbook snapshot --project-dir {RATE_FORECAST_DIR}")],
        "file_dep": [*git_files(RATE_FORECAST_DIR), *made_by(RATE_FORECAST_DIR)],
        "uptodate": [AT_COMMIT, its_snapshots(RATE_FORECAST_DIR)],
        "task_dep": ["build_rate_forecast"],
        "verbosity": 2,
    }


def task_build_rates_paper():
    """Build rates_paper, which cites yield_curve's and rate_forecast's results, with `chartbook run`"""
    return {
        # `chartbook run` pins the commit of yield_curve and rate_forecast
        # whose committed claims and tables the paper cites, the first time,
        # and then runs its `build` script, which is `doit`: the paper's
        # results, the values for LaTeX, the check of every number it cites,
        # and the PDF where TeX is installed
        "actions": [
            (say_what_is_taken_as_it_is, [RATES_PAPER_DIR]),
            typed(f"chartbook run --project-dir {RATES_PAPER_DIR}"),
        ],
        "file_dep": git_files(RATES_PAPER_DIR),
        "targets": [*made_by(RATES_PAPER_DIR), RATES_PAPER_DIR / "chartbook.lock"],
        "uptodate": [PINNED, built_by_a_run(RATES_PAPER_DIR)],
        "verbosity": 2,
    }


def task_snapshot_rates_paper():
    """Publish the paper for the store catalog"""
    return {
        # No option: `chartbook run` built it
        "actions": [typed(f"chartbook snapshot --project-dir {RATES_PAPER_DIR}")],
        "file_dep": [*git_files(RATES_PAPER_DIR), *made_by(RATES_PAPER_DIR)],
        "uptodate": [AT_COMMIT, its_snapshots(RATES_PAPER_DIR)],
        "task_dep": ["build_rates_paper"],
        "verbosity": 2,
    }


def task_generate_catalog():
    """Render the catalog's site"""
    return {
        # The catalog shows only published snapshots in its stores.
        "actions": [typed(f"cd {CATALOG_DIR} && chartbook docs build -f")],
        "file_dep": catalog_inputs(),
        "uptodate": context(),
        "targets": [CATALOG_DOCS / "index.html"],
        "task_dep": ["snapshot_yield_curve", "snapshot_fred_charts", "snapshot_rate_forecast", "snapshot_rates_paper"],
        "verbosity": 2,
    }


def task_copy_docs():
    """Copy catalog/docs to ./docs and add .nojekyll"""
    return {
        "actions": [copy_docs_action],
        # The React site's index.html is the same page whatever it shows: what it shows is in index.json
        "file_dep": [CATALOG_DOCS / "index.html", CATALOG_DOCS / "index.json"],
        "targets": [ROOT_DOCS / "index.html", ROOT_DOCS / ".nojekyll"],
        "task_dep": ["generate_catalog"],
        "verbosity": 2,
    }


def task_check():
    """Gate the catalog: required metadata, declared paths, license dates"""
    return {
        # Checking the catalog checks every member pipeline against its
        # policy. Like the tests, it is run again when what it checks has
        # changed, not on every build.
        "actions": [typed(f"chartbook run --check --project-dir {folder}") for folder in PIPELINE_DIRS],
        "file_dep": catalog_inputs(),
        "uptodate": context(),
        "task_dep": ["build_yield_curve", "build_fred_charts", "build_rate_forecast", "build_rates_paper"],
        "verbosity": 2,
    }
