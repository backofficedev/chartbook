"""Commands in a random order, against a simple model of what the stores hold.

One person, two linked pipelines and two stores. Each seed is one sequence of edits, commits and commands, some of them stopped by
Ctrl-C at one of their writes, some while a store is away. After each step:

- a snapshot that is in a store is whole, and holds the files it held when it was made;
- a new one holds what its project had on disk, and one goes only by ``store gc`` or ``store move``;
- no gc takes a snapshot that a lockfile names, nor the newest of a pipeline;
- what a lockfile pins is read with the rows it had;
- no command ends in a traceback, and none makes a new store where one is away.

``CHARTBOOK_RANDOM_SEEDS=100-200`` runs other seeds, and ``CHARTBOOK_RANDOM_STEPS=40`` longer ones. A failure prints the steps it took.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import traceback
from pathlib import Path

import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import data
from chartbook.cli import main
from chartbook.store import FolderStore
from tests.fixtures import kept_out_of_home, remove_tree
from tests.test_every_command_behaves import _put_back

STATES = 5
IDS = {"up": "acme/up", "down": "acme/down"}
MANIFEST = """[project]
id = "acme/{name}"
name = "{name}"
[scripts]
build = "python build.py"
[dataframes.returns]
name = "Returns"
path = "_data/returns.parquet"
[dataframes.parts]
name = "Parts"
path = "_data/parts"
[dataframes.costly]
name = "Costly"
path = "_data/costly.csv"
keep = true
"""
BUILD = """import shutil
from pathlib import Path
state = Path("state.txt").read_text().strip()
pool = Path({pool!r})
shutil.rmtree("_data/parts", ignore_errors=True)
shutil.copytree(pool / state, "_data/parts")
shutil.copyfile(pool / state / "part-0.parquet", "_data/returns.parquet")
if not Path("_data/costly.csv").exists():
    shutil.copyfile(pool / (state + ".csv"), "_data/costly.csv")
"""


def _seeds() -> list[int]:
    first, _, last = os.environ.get("CHARTBOOK_RANDOM_SEEDS", "1-6").partition("-")
    return list(range(int(first), int(last or first) + 1))


STEPS = int(os.environ.get("CHARTBOOK_RANDOM_STEPS", "16"))


# --- Ctrl-C at the n-th write ----------------------------------------------------

_stop = {"at": 0, "seen": 0, "under": "", "where": ""}  # an audit hook cannot be taken away, so one is switched
_WRITES = ("os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.link")


def _at_a_write(event, args) -> None:
    if not _stop["at"] or threading.current_thread() is not threading.main_thread():
        return
    if event == "open":
        if not isinstance(args[0], str) or not isinstance(args[2], int) or not args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            return
    elif event not in _WRITES:
        return
    if _stop["under"] not in os.fspath(args[0]) if isinstance(args[0], (str, os.PathLike)) else True:
        return
    _stop["seen"] += 1
    if _stop["seen"] == _stop["at"]:
        _stop["at"], _stop["where"] = 0, f"{event} {args[0]}"
        raise KeyboardInterrupt


@pytest.fixture(scope="module")
def _hook():
    sys.addaudithook(_at_a_write)


@contextlib.contextmanager
def _stopped_at(write: int, root: Path):
    _stop.update(at=write, seen=0, under=root.name, where="")
    try:
        yield
    finally:
        _stop["at"] = 0


# --- The person, the projects and the stores ---------------------------------------


class Work:
    """The projects, the stores, and what the stores are known to hold."""

    def __init__(self, root: Path):
        self.root = root
        self.here = root / "work"  # all that a step may change
        self.own = self.here / "own"
        self.stores = {"default": self.own / "user" / ".chartbook" / "store", "team": self.here / "team"}
        self.took: list[str] = []
        self.said = ""  # by the last command
        self.known: dict = {}  # (pipeline, made at, commit) -> {file: hash}
        self.gone: dict = {}

    def folder(self, name: str) -> Path:
        return self.here / name

    @contextlib.contextmanager
    def as_the_person(self):
        with kept_out_of_home(self.own), pytest.MonkeyPatch.context() as patch:
            patch.delenv("CHARTBOOK_STORE")  # the stores are those of the catalog
            git = self.own / "user" / ".gitconfig"  # a name, which is who owns a store: without one, gc skips it
            git.write_text("[user]\n\tname = t\n\temail = t@example.invalid\n", encoding="utf-8")
            patch.setenv("GIT_CONFIG_GLOBAL", str(git))
            patch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
            yield

    def git(self, name: str, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.folder(name), check=True, capture_output=True)

    def commit(self, name: str) -> None:
        self.git(name, "add", "-A")
        self.git(name, "commit", "-q", "--allow-empty", "-m", "Work")

    def command(self, name: str, *args: str, stop: int = 0):
        with pytest.MonkeyPatch.context() as patch:
            patch.chdir(self.folder(name))
            with _stopped_at(stop, self.root):
                result = CliRunner().invoke(main, list(args))
        stopped = f", stopped at {_stop['where']}" if stop and _stop["where"] else ""
        self.took.append(f"{name}: chartbook {' '.join(args)} -> {result.exit_code}{stopped}")
        self.said = result.output
        if result.exception is not None and not isinstance(result.exception, SystemExit):
            raise AssertionError("".join(traceback.format_exception(*result.exc_info)))
        result.stopped = bool(stopped)
        return result

    def held(self) -> dict:
        """Every snapshot in the stores, with the hash of each of its files as they are now."""
        found = {}
        for store, root in self.stores.items():
            for record in FolderStore(root).records() if root.is_dir() else []:
                assert record.readable, f"{store}: {record.path} cannot be read"
                files = {}
                named = [one["content_hash"] for one in json.loads(Path(record.path).read_text(encoding="utf-8"))["records"] if one.get("content_hash")]
                for content in named:
                    kept = [file for asset in record.assets_of(content) for file in asset.files]
                    assert kept, f"{store}: {record.path} names {content}, and has no file of it"
                    for file in kept:
                        where = Path(file.location)
                        assert where.is_file(), f"{store}: {record.path} names {file.path}, which is not there"
                        files[file.path] = _hash(where)
                        assert file.content_hash.split(":")[-1] == files[file.path], f"{store}: {record.path}: {file.path} is not the file it was"
                key = (record.pipeline, record.made_at, record.commit)
                assert found.setdefault(key, files) == files, f"{key} differs between the stores"
        return found

    def pinned(self) -> dict:
        """The snapshot of acme/up that acme/down's lockfile names, by when it was made."""
        lock = self.folder("down") / "chartbook.lock"
        inputs = json.loads(lock.read_text(encoding="utf-8")).get("inputs") or {} if lock.is_file() else {}
        return {one["id"]: one.get("snapshot") for one in inputs.get("dependencies", [])}

    def on_disk(self, pipeline: str) -> dict:
        folder = self.folder(pipeline.split("/")[1])
        return {path.relative_to(folder).as_posix(): _hash(path) for path in (folder / "_data").rglob("*") if path.is_file()}

    def check(self, makes: bool = False, takes: bool = False) -> None:
        """Compare the stores with what they are known to hold; *makes* and *takes* say whether the step may have added or removed one."""
        now = self.held()
        for key, files in now.items():
            before = self.known.get(key) or self.gone.get(key)
            if before is not None:
                assert files == before, f"{key} is not what it was"
                continue
            assert makes, f"{key} came from nowhere"
            disk = self.on_disk(key[0])
            assert files and all(disk.get(path) == content for path, content in files.items()), f"{key} is not what its project had on disk"
        lost = self.known.keys() - now.keys()
        assert takes or not lost, f"gone: {sorted(lost)}"
        for pipeline, made_at, _ in lost:
            assert self.pinned().get(pipeline) != made_at, f"a lockfile names {pipeline} of {made_at}, which is gone"
            assert made_at != max(key[1] for key in self.known if key[0] == pipeline), f"{pipeline} of {made_at} was the newest, and is gone"
        self.gone.update({key: self.known[key] for key in lost})
        self.known = now


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def built(tmp_path_factory, _hook):
    """Both projects built, linked and in a store, and a copy of it all for each seed to start from."""
    root = tmp_path_factory.mktemp("anyorder").resolve()
    work = Work(root)
    pool = root / "pool"
    for state in range(STATES):
        (pool / str(state)).mkdir(parents=True)
        frame = pl.DataFrame({"day": list(range(state + 1)), "ret": [day / 7 for day in range(state + 1)]})
        for part in range(state + 1):
            frame.write_parquet(pool / str(state) / f"part-{part}.parquet")
        frame.write_csv(pool / f"{state}.csv")
    work.stores["team"].mkdir(parents=True)
    with work.as_the_person():
        for name in IDS:
            folder = work.folder(name)
            folder.mkdir()
            for file, text in {
                "chartbook.toml": MANIFEST.format(name=name), "build.py": BUILD.format(pool=str(pool)), "state.txt": "2\n",
                ".gitignore": "_data/\nchartbook.links.toml\n",
            }.items():
                (folder / file).write_text(text, encoding="utf-8", newline="\n")
            work.git(name, "init", "-q", "-b", "main")
            work.commit(name)
        lines = [
            ("up", "store", "add", "team", str(work.stores["team"])), ("up", "run"), ("up", "snapshot", "--store", "team"),
            ("down", "add", IDS["up"]), ("down", "run"), ("down", "snapshot", "--store", "team"),
        ]
        for name, *args in lines:
            if args[0] == "snapshot":
                work.commit(name)
            done = work.command(name, *args)
            assert done.exit_code == 0, done.output
    shutil.copytree(work.here, root / "kept", symlinks=True)
    yield root
    remove_tree(root)


@pytest.fixture
def work(built):
    work = Work(built)
    _put_back(built / "kept", work.here)
    with work.as_the_person():
        work.known = work.held()
        assert len(work.known) == 2
        yield work


# --- The steps ---------------------------------------------------------------------


def _one_step(work: Work, rng: random.Random) -> None:
    name = rng.choice(list(IDS))
    folder = work.folder(name)
    stop = rng.randint(1, 45) if rng.random() < 0.25 else 0
    store = rng.choice([[], ["--store", "team"], ["--store", "default"]])
    step = rng.choice(["edit", "work", "work", "run", "snapshot", "lock", "gc", "gc", "undo", "git", "clean", "restore", "move", "read", "away"])

    def do(*args, makes=False, takes=False):
        for write in (stop, 0):
            result = work.command(name, *args, stop=write)
            way_out = re.search(r"lacks some files of .*`chartbook (store move [^`]+)`", result.output)
            if way_out:  # an undo of what builds on a snapshot moved to another store since: it says so, and what to type
                work.command(name, *way_out[1].split())
            work.check(makes, takes)
            if not result.stopped:  # else what it left is understood by the same command, typed again
                return result

    if step in ("edit", "work"):
        state = rng.randrange(STATES)
        work.took.append(f"{name}: state {state}")
        (folder / "state.txt").write_text(f"{state}\n", encoding="utf-8")
        if step == "work":
            do("run", "--remake")
            do("lock", "outputs", "--update")
            work.commit(name)
            do("snapshot", *store, *rng.choice([[], ["--complete"]]), makes=True)
    elif step == "run":
        do("run", *rng.choice([[], ["--remake"], ["--frozen"]]))
    elif step == "snapshot":
        if rng.random() < 0.7:
            work.commit(name)
        do("snapshot", *store, *rng.choice([[], ["--complete"], ["--as-is"]]), makes=True)
    elif step == "lock":
        do("lock", *rng.choice([["inputs"], ["inputs", "--update"], ["inputs", "--update"], ["outputs", "--update"]]))
    elif step == "gc":
        do("store", "gc", "--yes", "--keep-days", "0", *rng.choice([[], ["--aggressive"], ["--keep-lineage"]]), takes=True)
    elif step == "undo":
        do("store", "gc", "--undo", "--yes")
    elif step == "git":
        work.took.append(f"{name}: git, a commit written again")
        work.git(name, "commit", "-q", "--amend", "--allow-empty", "-m", f"Amended {rng.random()}")
    elif step == "clean":
        gone = rng.choice(["_data", "_data/parts", "_data/costly.csv"])
        work.took.append(f"{name}: rm {gone}")
        path = folder / gone
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    elif step == "restore":
        do("restore")
    elif step == "move":
        do("store", "move", IDS[name], "--to", rng.choice(list(work.stores)), takes=False)
    elif step == "read":
        _read(work, rng.choice(["returns", "parts"]))
    elif step == "away":
        _with_the_store_away(work, rng, name)


def _read(work: Work, asset: str) -> None:
    """What acme/down's lockfile pins is read with the rows its snapshot holds."""
    made_at = work.pinned().get(IDS["up"])
    held = [files for key, files in work.known.items() if key[:2] == (IDS["up"], made_at)]
    if not held or not any(path.startswith(f"_data/{asset}") for path in held[0]):
        return
    work.took.append(f"down: reads acme/up:{asset}")
    rows = data.load(f"acme/up:{asset}", project_dir=work.folder("down")).collect()
    parts = [content for path, content in held[0].items() if path.startswith(f"_data/{asset}")]
    pool = {_hash(path): path for path in (work.root / "pool").rglob("*.parquet")}
    assert rows.height == sum(pl.read_parquet(pool[content]).height for content in parts)


def _with_the_store_away(work: Work, rng: random.Random, name: str) -> None:
    """A drive that is not mounted leaves no folder, or an empty one: no command makes a store there, or moves a pin back."""
    team, away = work.stores["team"], work.here / "team.away"
    left = rng.choice([None, [], [".DS_Store"]])
    work.took.append(f"team goes away, and leaves {'no folder' if left is None else left or 'an empty folder'}")
    team.rename(away)
    if left is not None:
        team.mkdir()
        for file in left:
            (team / file).touch()
    pinned = work.pinned().get(IDS["up"])
    lines = [["run"], ["snapshot", "--store", "team"], ["lock", "inputs", "--update"], ["restore"], ["store", "gc", "--yes", "--keep-days", "0"], ["ls"]]
    try:
        for args in rng.sample(lines, 3):
            work.command(name, *args)
            now = sorted(path.name for path in team.iterdir()) if team.is_dir() else None
            assert now == left, f"a store was made where one is away: {now}"
    finally:
        if team.is_dir():
            shutil.rmtree(team)
        away.rename(team)
    moved = work.pinned().get(IDS["up"])
    assert not pinned or moved >= pinned, f"the pin went back from {pinned} to {moved} while the store was away"
    work.took.append("team is back")
    work.check(takes=True)


@pytest.mark.parametrize("seed", _seeds())
def test_a_store_holds_what_it_should_after_every_step(work, seed):
    rng = random.Random(seed)
    try:
        for _ in range(STEPS):
            _one_step(work, rng)
        verified = work.command("up", "store", "verify", "--store", "team")
        assert verified.exit_code == 0, verified.output
    except Exception as error:
        steps = "\n".join(f"  {number}. {line}" for number, line in enumerate(work.took, 1))
        raise AssertionError(f"seed {seed}, after\n{steps}\n{work.said}\n{error}") from error


# --- What the random sequences found, on its own -------------------------------------


@pytest.mark.parametrize("left", [None, [], [".DS_Store"]], ids=["no folder", "an empty folder", "only .DS_Store"])
def test_a_store_that_is_away_is_not_taken_for_a_new_one(work, left):
    """An unmounted drive may leave its mount point: a kept output was built again, and a new store made in it, without a word."""
    team = work.stores["team"]
    team.rename(work.here / "team.away")
    if left is not None:
        team.mkdir()
        for file in left:
            (team / file).touch()
    costly = work.folder("up") / "_data" / "costly.csv"
    costly.unlink()
    ran = work.command("up", "run")
    assert ran.exit_code == 1 and "cannot be reached" in ran.output and not costly.exists(), ran.output
    restored = work.command("up", "restore")
    assert restored.exit_code == 1 and "cannot be reached" in restored.output, restored.output
    assert work.command("up", "run", "--remake").exit_code == 0
    made = work.command("up", "snapshot", "--as-is", "--store", "team")
    assert made.exit_code == 1 and "cannot be reached" in made.output, made.output
    assert (sorted(path.name for path in team.iterdir()) if team.is_dir() else None) == left


@pytest.mark.parametrize("left", [None, []], ids=["no folder", "an empty folder"])
def test_what_one_store_has_is_not_moved_or_sent_while_another_is_away(work, left):
    """`store move` into a mount point removed the only copies from where they were, and `store export --latest` sent an older snapshot as the latest."""
    team, default = work.stores["team"], work.stores["default"]
    for state, store in (("3", "default"), ("4", "team")):
        (work.folder("up") / "state.txt").write_text(state, encoding="utf-8")
        for args in (["run", "--remake"], ["lock", "outputs", "--update"]):
            assert work.command("up", *args).exit_code == 0
        work.commit("up")
        assert work.command("up", "snapshot", "--store", store).exit_code == 0
    whole = work.held()
    team.rename(work.here / "team.away")
    if left is not None:
        team.mkdir()
    assert work.command("up", "store", "move", IDS["up"], "--to", "team").exit_code == 1
    assert work.command("up", "store", "export", IDS["up"], "--latest", "--to", str(work.here / "sent")).exit_code == 1
    assert len(list(FolderStore(default).records())) == 1 and not (work.here / "sent").exists()
    if left is not None:
        team.rmdir()
    (work.here / "team.away").rename(team)
    assert work.held() == whole


def test_an_older_version_is_not_put_back_while_the_store_with_the_locked_one_is_away(work):
    """`restore` said that no snapshot held the locked version, and put an older one in its place."""
    team, costly = work.stores["team"], work.folder("up") / "_data" / "costly.csv"
    for state, store in (("3", "default"), ("4", "team")):
        (work.folder("up") / "state.txt").write_text(state, encoding="utf-8")
        costly.unlink()
        for args in (["run", "--remake"], ["lock", "outputs", "--update"]):
            assert work.command("up", *args).exit_code == 0
        work.commit("up")
        assert work.command("up", "snapshot", "--store", store).exit_code == 0
    locked = costly.read_bytes()
    costly.unlink()
    team.rename(work.here / "team.away")
    restored = work.command("up", "restore")
    assert restored.exit_code == 1 and not costly.exists(), restored.output
    assert work.command("up", "run").exit_code == 1 and not costly.exists()
    (work.here / "team.away").rename(team)
    assert work.command("up", "restore").exit_code == 0 and costly.read_bytes() == locked


def test_a_store_added_again_may_be_started_from_nothing(work):
    team = work.stores["team"]
    team.rename(work.here / "team.away")
    team.mkdir()
    assert work.command("up", "snapshot", "--as-is", "--store", "team").exit_code == 1
    assert work.command("up", "store", "remove", "team").exit_code == 0
    assert work.command("up", "store", "add", "team", str(team)).exit_code == 0
    assert work.command("up", "snapshot", "--as-is", "--store", "team").exit_code == 0


def test_an_undo_that_is_stopped_leaves_no_snapshot_without_its_files(work):
    """The record went back before the files it names, so a stop between them left a snapshot with files missing."""
    for state in ("3", "4"):
        (work.folder("up") / "state.txt").write_text(state, encoding="utf-8")
        for args in (["run", "--remake"], ["lock", "outputs", "--update"]):
            assert work.command("up", *args).exit_code == 0
        work.commit("up")
        assert work.command("up", "snapshot", "--complete", "--store", "team").exit_code == 0
    whole = work.held()
    assert work.command("up", "store", "gc", "--yes", "--keep-days", "0").exit_code == 0
    assert len(work.held()) < len(whole)
    for write in range(1, 200):
        stopped = work.command("up", "store", "gc", "--undo", "--yes", stop=write).stopped
        work.held()  # each snapshot that has a record has its files
        again = work.command("up", "store", "gc", "--undo", "--yes") if stopped else None
        assert again is None or "may still be" not in again.output, again.output
        assert work.held() == whole
        if not stopped:
            break
        assert work.command("up", "store", "gc", "--yes", "--keep-days", "0").exit_code == 0
    assert write > 5
