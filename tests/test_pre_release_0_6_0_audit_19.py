"""Regression tests for the nineteenth pre-release 0.6.0 audit: several stores at once.

What a catalog of more than one store got wrong when one of them could not
show what it holds (a record a sync has brought part of, a drive that is
not mounted), and three slips of the ``store`` commands.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import config, lock, snapshot
from chartbook.cli import main
from chartbook.missing import _quoted
from chartbook.multi_store import NamedStore, Stores
from chartbook.store import FolderStore, StoreError
from tests.fixtures import commit_pipeline, create_pipeline_project, create_sample_parquet

LONG_AGO = "2020-01-01T00:00:00Z"
LATER = "2020-02-01T00:00:00Z"


def _catalog(tmp_path: Path, monkeypatch, definitions: dict) -> Path:
    """A machine's catalog over these stores, with no ``CHARTBOOK_STORE`` to stand in for it."""
    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    path = home / "catalog.toml"
    path.write_text(tomli_w.dumps({"project": {"name": "Catalog"}, "stores": definitions}), encoding="utf-8", newline="\n")
    return path


def _manifest(folder: Path) -> dict:
    return tomli.loads((folder / "chartbook.toml").read_text(encoding="utf-8"))


def _write_manifest(folder: Path, raw: dict) -> None:
    (folder / "chartbook.toml").write_bytes(tomli_w.dumps(raw).encode("utf-8"))


def _pipeline(folder: Path, pipeline: str, rows: int) -> Path:
    """A pipeline of one dataframe, committed; *rows* makes its bytes its own."""
    name = pipeline.rpartition("/")[2]
    create_pipeline_project(folder, pipeline_id=name, include_charts=False)
    raw = _manifest(folder)
    raw["project"]["id"] = pipeline
    _write_manifest(folder, raw)
    create_sample_parquet(folder / "_data" / name / "dataframe_0.parquet", rows=rows)
    commit_pipeline(folder)
    return folder


def _built_again(folder: Path, rows: int) -> None:
    """The pipeline's data changed, and a commit made of it."""
    create_sample_parquet(next(folder.glob("_data/*/dataframe_0.parquet")), rows=rows)
    raw = _manifest(folder)
    raw["project"]["description"] = f"{rows} rows"
    _write_manifest(folder, raw)
    commit_pipeline(folder)


def _consumer(folder: Path, dependencies: dict) -> Path:
    create_pipeline_project(folder, pipeline_id="cons", include_charts=False)
    raw = _manifest(folder)
    raw["project"]["id"] = "acme/cons"
    # A folder for a ``path`` dependency; an empty entry for one named by its ID, read from the stores alone
    raw["dependencies"] = {pipeline: {"path": path} if path else {} for pipeline, path in dependencies.items()}
    _write_manifest(folder, raw)
    commit_pipeline(folder)
    return folder


def _pinned(consumer: Path, dependency: str) -> tuple[str, str]:
    """The commit and the time of the snapshot a lockfile pins of one dependency."""
    locked = json.loads((consumer / "chartbook.lock").read_text(encoding="utf-8"))
    (entry,) = [entry for entry in locked["inputs"]["dependencies"] if entry["id"] == dependency]
    return entry["location"]["commit"], entry["snapshot"]


def _run(*arguments: str):
    return CliRunner().invoke(main, list(arguments))


@pytest.fixture
def two_stores(tmp_path, monkeypatch):
    """A catalog of two stores; ``acme/prodb`` is kept in the second, and ``acme/cons`` pins an old snapshot of each pipeline.

    As a team's store in a synced folder beside one's own: the consumer's
    note is in both stores, and each pipeline has a newer snapshot since,
    so that only the note keeps what the consumer pins.
    """
    local, team = tmp_path / "local", tmp_path / "team"
    team.mkdir()
    _catalog(tmp_path, monkeypatch, {"default": {"url": str(local)}, "team": {"url": str(team), "pipelines": ["acme/prodb"]}})
    proda = _pipeline(tmp_path / "proda", "acme/proda", rows=11)
    prodb = _pipeline(tmp_path / "prodb", "acme/prodb", rows=12)
    snapshot.make(proda, made_at=LONG_AGO)
    pinned = snapshot.make(prodb, made_at=LONG_AGO).snapshot
    consumer = _consumer(tmp_path / "cons", {"acme/proda": "../proda", "acme/prodb": "../prodb"})
    result = _run("lock", "inputs", "--project-dir", str(consumer))
    assert result.exit_code == 0, result.output
    _built_again(proda, 21)
    snapshot.make(proda, made_at=LATER)
    _built_again(prodb, 22)
    snapshot.make(prodb, made_at=LATER, complete=True)
    lockfile = consumer / "chartbook.lock"
    assert FolderStore(local).root_of(lockfile) is not None and FolderStore(team).root_of(lockfile) is not None
    return {"local": FolderStore(local), "team": FolderStore(team), "consumer": consumer, "lockfile": lockfile, "pinned": pinned}


class _NotShown:
    """The team store's record of the pinned snapshot, made unreadable or taken away for a while, as a sync in progress leaves one."""

    def __init__(self, record: Path, how: str):
        self.record, self.how = Path(record), how
        self.whole = self.record.read_bytes()

    def __enter__(self):
        os.chmod(self.record, 0o644)
        if self.how == "half there":
            self.record.write_bytes(self.whole[:300])
        else:
            self.record.unlink()
        return self

    def __exit__(self, *raised):
        self.record.write_bytes(self.whole)


class TestAudit19ANoteIsNotDroppedForAPinAStoreDoesNotShow:
    """Finding 1 (data loss): a note went from a store whose record of the pin could not be read just then, and ``store gc`` removed the pinned snapshot."""

    @pytest.mark.parametrize("how", ["half there", "not there"])
    @pytest.mark.parametrize("command", ["lock", "inputs", "path", "load"])
    def test_a_pin_or_a_read_in_the_window_keeps_the_note_and_gc_keeps_the_pin(self, two_stores, monkeypatch, how, command):
        consumer, lockfile, pinned = two_stores["consumer"], two_stores["lockfile"], two_stores["pinned"]
        monkeypatch.chdir(consumer)
        with _NotShown(pinned.path, how):
            if command == "pin":
                _run("lock", "inputs")  # it says the other pipeline is not in the stores, and that is all it may do
            elif command == "path":
                assert _run("path", "proda:dataframe/dataframe_0").exit_code == 0
            else:
                from chartbook import data

                data.load("proda:dataframe_0")
            assert two_stores["team"].root_of(lockfile) is not None, "the note that keeps the pin went from the team store"
        # The sync has finished: the pin reads, and gc, as anyone who shares the store runs it, keeps it
        assert _run("lock", "inputs", "--check").exit_code == 0
        cleared = _run("store", "gc", "--yes")
        assert cleared.exit_code == 0, cleared.output
        assert pinned.path.is_file(), cleared.output
        checked = _run("lock", "inputs", "--check")
        assert checked.exit_code == 0, checked.output

    def test_an_update_of_another_dependency_in_the_window_keeps_the_note(self, two_stores, monkeypatch):
        """What the lockfile lets go of is in the other store: the team store shows no reason for its note to go."""
        monkeypatch.chdir(two_stores["consumer"])
        with _NotShown(two_stores["pinned"].path, "half there"):
            _run("lock", "inputs", "--update", "acme/proda")
            assert two_stores["team"].root_of(two_stores["lockfile"]) is not None
        assert _run("store", "gc", "--yes").exit_code == 0
        assert two_stores["pinned"].path.is_file()

    def test_the_note_goes_where_the_store_shows_the_pin_that_was_dropped(self, two_stores, monkeypatch):
        """The removal that is right: the dependency is taken out, and the store shows the snapshot the note was there for."""
        consumer, lockfile = two_stores["consumer"], two_stores["lockfile"]
        raw = _manifest(consumer)
        del raw["dependencies"]["acme/prodb"]
        _write_manifest(consumer, raw)
        commit_pipeline(consumer)
        result = _run("lock", "inputs", "--project-dir", str(consumer))
        assert result.exit_code == 0, result.output
        assert two_stores["team"].root_of(lockfile) is None
        assert two_stores["local"].root_of(lockfile) is not None


@pytest.fixture(params=["by its folder", "by its ID"])
def pinned_in_a_store_that_goes_away(request, tmp_path, monkeypatch):
    """``acme/cons`` pins the newest snapshot of ``acme/prod``, which is in the team store; the local store has an older one. Then the team store's drive is not mounted."""
    local, team = tmp_path / "local", tmp_path / "team"
    team.mkdir()
    _catalog(tmp_path, monkeypatch, {"default": {"url": str(local)}, "team": {"url": str(team)}})
    prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
    older = snapshot.make(prod, store_names=["default"], made_at=LONG_AGO).snapshot
    _built_again(prod, 21)
    newest = snapshot.make(prod, store_names=["team"], made_at=LATER).snapshot
    consumer = _consumer(tmp_path / "cons", {"acme/prod": "../prod" if request.param == "by its folder" else ""})
    result = _run("lock", "inputs", "--project-dir", str(consumer))
    assert result.exit_code == 0, result.output
    assert _pinned(consumer, "acme/prod") == (newest.commit, newest.made_at)
    team.rename(tmp_path / "team.not-mounted")
    return {"consumer": consumer, "prod": prod, "older": older, "newest": newest, "team": team, "away": tmp_path / "team.not-mounted"}


@pytest.mark.filterwarnings("ignore:Store 'team' is unreachable")
class TestAudit19AnUpdateDoesNotMoveAPinBackForAStoreThatIsAway:
    """Finding 2: ``chartbook lock inputs --update`` took the newest snapshot of the stores it could reach, which was older than the pin."""

    def test_the_pin_is_left_and_the_store_is_named(self, pinned_in_a_store_that_goes_away):
        consumer, newest, older = (pinned_in_a_store_that_goes_away[name] for name in ("consumer", "newest", "older"))
        before = (consumer / "chartbook.lock").read_bytes()
        result = _run("lock", "inputs", "--update", "--project-dir", str(consumer))
        assert _pinned(consumer, "acme/prod") == (newest.commit, newest.made_at), result.output
        assert (consumer / "chartbook.lock").read_bytes() == before
        said = " ".join(result.output.split())
        assert "acme/prod: not moved: the store team could not be reached" in said
        assert f"at {older.commit[:7]}, is older, so the pin was left where it is" in said
        assert f"`chartbook lock inputs --update acme/prod --project-dir {_quoted(consumer)}` moves it" in said and "`chartbook store remove team`" in said
        assert "1 already pinned" in said and "moved," not in said
        # As for anything an update could not take: said, counted, and the command fails
        assert result.exit_code == 1 and "1 thing(s) could not be pinned." in said

    def test_a_snapshot_newer_than_the_pin_is_still_taken(self, pinned_in_a_store_that_goes_away):
        consumer, prod = pinned_in_a_store_that_goes_away["consumer"], pinned_in_a_store_that_goes_away["prod"]
        _built_again(prod, 31)
        newer = snapshot.make(prod, store_names=["default"], made_at="2020-03-01T00:00:00Z").snapshot
        result = _run("lock", "inputs", "--update", "--project-dir", str(consumer))
        assert result.exit_code == 0, result.output
        assert _pinned(consumer, "acme/prod") == (newer.commit, newer.made_at)
        assert "not moved" not in result.output

    def test_the_update_moves_it_once_the_store_is_back(self, pinned_in_a_store_that_goes_away):
        """And nothing is left behind by the update that was not taken: with the store back, the pin is where the newest is."""
        there = pinned_in_a_store_that_goes_away
        assert _run("lock", "inputs", "--update", "--project-dir", str(there["consumer"])).exit_code == 1
        there["away"].rename(there["team"])
        result = _run("lock", "inputs", "--update", "--project-dir", str(there["consumer"]))
        assert result.exit_code == 0, result.output
        assert _pinned(there["consumer"], "acme/prod") == (there["newest"].commit, there["newest"].made_at)

    def test_a_pin_the_stores_reached_do_show_moves_as_before(self, tmp_path, monkeypatch):
        """A store that is away holds nothing back where the pinned snapshot is in a store that can be read: the folder went back to an earlier commit, and the update follows it."""
        local, team = tmp_path / "local", tmp_path / "team"
        _catalog(tmp_path, monkeypatch, {"default": {"url": str(local)}, "team": {"url": str(team)}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        older = snapshot.make(prod, store_names=["default"], made_at=LONG_AGO).snapshot
        _built_again(prod, 21)
        newest = snapshot.make(prod, store_names=["default"], made_at=LATER).snapshot
        consumer = _consumer(tmp_path / "cons", {"acme/prod": "../prod"})
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        assert _pinned(consumer, "acme/prod") == (newest.commit, newest.made_at)
        from tests.fixtures import _git

        _git(prod, "checkout", "--quiet", older.commit)  # the team store's folder was never there
        result = _run("lock", "inputs", "--update", "--project-dir", str(consumer))
        assert result.exit_code == 0, result.output
        assert _pinned(consumer, "acme/prod") == (older.commit, older.made_at)


class TestAudit19StoreMoveRefusesWhileAStoreIsAway:
    """Finding 3: ``store move`` passed over a source it could not reach, said "Moved 0 snapshot(s)", and sent the pipeline's next snapshots to the target."""

    @pytest.mark.parametrize("options", [[], ["--dry-run"], ["--keep"]])
    def test_an_unreachable_store_is_named_and_nothing_moves_or_is_rerouted(self, tmp_path, monkeypatch, options):
        local, team = tmp_path / "local", tmp_path / "team"
        team.mkdir()
        catalog = _catalog(tmp_path, monkeypatch, {"default": {"url": str(local)}, "team": {"url": str(team), "pipelines": ["acme/prod"]}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, store_names=["default"], made_at=LONG_AGO)
        _built_again(prod, 21)
        newest = snapshot.make(prod, made_at=LATER).snapshot  # where the catalog sends it: the team store
        before = catalog.read_text(encoding="utf-8")
        held = sorted(path.relative_to(local).as_posix() for path in local.rglob("*") if path.is_file())
        team.rename(tmp_path / "team.not-mounted")
        result = _run("store", "move", "acme/prod", "--to", "default", *options)
        said = " ".join(result.output.split())
        assert result.exit_code != 0, result.output
        assert "The store 'team'" in said and "is unreachable, and may hold snapshots of acme/prod" in said
        assert "nothing was moved, and the catalog's routing is as it was" in said
        assert "`chartbook store remove team`" in said
        assert "Moved" not in said and "Would move" not in said and "Copied" not in said
        assert catalog.read_text(encoding="utf-8") == before
        assert sorted(path.relative_to(local).as_posix() for path in local.rglob("*") if path.is_file()) == held
        # With the store back the move is whole: its newest snapshot comes too
        (tmp_path / "team.not-mounted").rename(team)
        moved = _run("store", "move", "acme/prod", "--to", "default")
        assert moved.exit_code == 0, moved.output
        assert "Moved 1 snapshot(s)" in moved.output
        assert any(taken.same_moment(newest.commit, newest.made_at) for taken in snapshot.all_snapshots(FolderStore(local)))

    def test_a_snapshot_that_several_stores_hold_is_counted_once(self, tmp_path, monkeypatch):
        """Two snapshots, each in two stores, moved to a third: two snapshots, not four, and their bytes once."""
        from chartbook import transfer

        one, two, three = tmp_path / "one", tmp_path / "two", tmp_path / "three"
        for folder in (two, three):
            folder.mkdir()
        _catalog(tmp_path, monkeypatch, {"one": {"url": str(one)}, "two": {"url": str(two)}, "three": {"url": str(three)}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        first = snapshot.make(prod, store_names=["one", "two"], made_at=LONG_AGO, complete=True).snapshot
        _built_again(prod, 21)
        second = snapshot.make(prod, store_names=["one", "two"], made_at=LATER, complete=True).snapshot
        source = FolderStore(one)
        size = sum(source.size_of(content_hash) for content_hash in first.hashes() | second.hashes())
        assert transfer.move("acme/prod", Stores.configured(), "three", dry_run=True) == (2, size)
        result = _run("store", "move", "acme/prod", "--to", "three")
        assert result.exit_code == 0, result.output
        assert "Moved 2 snapshot(s)" in result.output
        assert len(snapshot.all_snapshots(FolderStore(three))) == 2
        assert not snapshot.all_snapshots(FolderStore(one)) and not snapshot.all_snapshots(FolderStore(two))


class TestAudit19StoreAddReadsARelativeFolderFromWhereItIsTyped:
    """Finding 5: ``chartbook store add NAME ./folder`` read the folder against the catalog's own, ``~/.chartbook``."""

    @pytest.fixture
    def typed_in(self, tmp_path, monkeypatch):
        """A folder to type the command in, with a store ``./teamstore`` that holds a snapshot; and an empty folder of the same name beside the catalog."""
        catalog = _catalog(tmp_path, monkeypatch, {"default": {"url": str(tmp_path / "local")}})
        here = tmp_path / "work"
        here.mkdir()
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, FolderStore(here / "teamstore"), made_at=LONG_AGO)
        (catalog.parent / "teamstore").mkdir()
        monkeypatch.chdir(here)
        return here, catalog

    @pytest.mark.parametrize("typed", ["./teamstore", "teamstore", "../work/teamstore"])
    def test_the_folder_is_the_working_directorys_and_is_written_absolute(self, typed_in, typed):
        here, catalog = typed_in
        result = _run("store", "add", "team", typed)
        assert result.exit_code == 0, result.output
        assert "acme/prod" in result.output.splitlines()  # the store that was meant, with what it holds
        url = tomli.loads(catalog.read_text(encoding="utf-8"))["stores"]["team"]["url"]
        assert Path(url).is_absolute() and Path(url).resolve() == (here / "teamstore").resolve()
        assert Stores.configured().named("team").store.root.resolve() == (here / "teamstore").resolve()

    def test_a_relative_folder_that_is_not_there_is_said_by_where_it_was_looked_for(self, typed_in):
        here, catalog = typed_in
        result = _run("store", "add", "team", "./nonesuch")
        assert result.exit_code != 0
        assert "Store folder does not exist" in result.output and str(Path("nonesuch").resolve()) in result.output
        assert "team" not in tomli.loads(catalog.read_text(encoding="utf-8"))["stores"]

    def test_a_folder_under_the_home_folder_is_written_as_typed(self, typed_in, tmp_path, monkeypatch):
        """``~/Google Drive/store`` in the guide: the same line works for every user of the catalog."""
        here, catalog = typed_in
        # A home folder of the test's own: nothing is made in the real one
        for variable in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(variable, str(tmp_path / "their home"))
        (tmp_path / "their home" / "a-store").mkdir(parents=True)
        assert Path("~/a-store").expanduser() == tmp_path / "their home" / "a-store"
        result = _run("store", "add", "mine", "~/a-store")
        assert result.exit_code == 0, result.output
        assert tomli.loads(catalog.read_text(encoding="utf-8"))["stores"]["mine"]["url"] == "~/a-store"


class TestAudit19StoreExportRefusesTheStoreItComesFrom:
    """Finding 6: ``store export --to`` a folder inside the store wrote a second store there, which no command lists, verifies or clears."""

    @pytest.mark.parametrize("inside", ["", "snapshots", "snapshots/acme+prod", "out", "_chartbook/sent"])
    def test_a_folder_that_is_the_store_or_inside_it_is_refused(self, tmp_path, monkeypatch, inside):
        root = tmp_path / "store"
        monkeypatch.setenv("CHARTBOOK_STORE", str(root))
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, FolderStore(root), made_at=LONG_AGO)
        held = sorted(path.relative_to(root).as_posix() for path in root.rglob("*"))
        to = root.joinpath(*inside.split("/")) if inside else root
        result = _run("store", "export", "acme/prod", "--to", str(to))
        assert result.exit_code != 0, result.output
        assert "is in the store it would be exported from" in result.output and "export into a folder outside it" in result.output
        assert "Exported" not in result.output
        assert sorted(path.relative_to(root).as_posix() for path in root.rglob("*")) == held

    def test_a_folder_reached_through_a_link_into_the_store_is_refused(self, tmp_path, monkeypatch):
        from tests.fixtures import symlinks_work

        if not symlinks_work():
            pytest.skip("no symlinks here")
        root = tmp_path / "store"
        monkeypatch.setenv("CHARTBOOK_STORE", str(root))
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, FolderStore(root), made_at=LONG_AGO)
        os.symlink(root / "snapshots", tmp_path / "alias")
        result = _run("store", "export", "acme/prod", "--to", str(tmp_path / "alias" / "sent"))
        assert result.exit_code != 0 and "is in the store it would be exported from" in result.output
        assert not (root / "snapshots" / "sent").exists()

    def test_a_folder_outside_the_store_is_written_as_before(self, tmp_path, monkeypatch):
        root = tmp_path / "store"
        monkeypatch.setenv("CHARTBOOK_STORE", str(root))
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, FolderStore(root), made_at=LONG_AGO)
        result = _run("store", "export", "acme/prod", "--to", str(tmp_path / "store-sent"))  # beside it, its name beginning alike
        assert result.exit_code == 0, result.output
        assert "Exported 1 snapshot(s)" in result.output


def _store_commands() -> list:
    return sorted(main.commands["store"].commands)


class TestAudit19StoreHelpKeepsItsExamplesOnTheirOwnLines:
    """Finding 7: ``chartbook store verify --help`` ran its two examples together into one wrapped paragraph."""

    @pytest.mark.parametrize("name", _store_commands())
    def test_each_example_of_a_store_command_is_a_line_of_its_help(self, name):
        command = main.commands["store"].commands[name]
        written = (command.help or "").replace("\b", "").splitlines()
        if not any(line.strip() == "Examples:" for line in written):
            return  # a command with no examples has none to run together
        start = next(index for index, line in enumerate(written) if line.strip() == "Examples:")
        examples = []
        for line in written[start + 1:]:
            if not line.strip():
                break
            examples.append(line.strip())
        assert examples, f"`chartbook store {name}` says Examples: and gives none"
        result = _run("store", name, "--help")
        assert result.exit_code == 0, result.output
        shown = [line.strip() for line in result.output.splitlines()]
        assert "Examples:" in shown
        for example in examples:
            assert example in shown, f"`chartbook store {name} --help` does not show {example!r} on a line of its own"

    def test_store_verify_shows_its_two_examples(self):
        shown = [line.strip() for line in _run("store", "verify", "--help").output.splitlines()]
        assert "chartbook store verify" in shown
        assert "CHARTBOOK_STORE=/shared/store chartbook store verify" in shown


LATEST = "2020-03-01T00:00:00Z"


def _note_in(store_folder: Path, lockfile: Path) -> bool:
    return FolderStore(store_folder).root_of(lockfile) is not None


class TestAudit19ANoteStaysWhileAPinIsShownNowhere:
    """The review of the first fix: the note still went where the store showed a pin the lockfile had dropped, though a pin it holds now was shown by no store."""

    @pytest.mark.parametrize("how", ["half there", "not there"])
    def test_a_lockfile_pulled_ahead_of_the_stores_sync_keeps_its_note(self, tmp_path, monkeypatch, how):
        """``git pull`` brings a lockfile whose pin moved to a snapshot the store's sync has not brought: the one it moved from is shown, the one it holds is not."""
        local, team = tmp_path / "local", tmp_path / "team"
        team.mkdir()
        _catalog(tmp_path, monkeypatch, {"default": {"url": str(local)}, "team": {"url": str(team), "pipelines": ["acme/prodb"]}})
        proda = _pipeline(tmp_path / "proda", "acme/proda", rows=11)
        prodb = _pipeline(tmp_path / "prodb", "acme/prodb", rows=12)
        snapshot.make(proda, made_at=LONG_AGO)
        snapshot.make(prodb, made_at=LONG_AGO)
        consumer = _consumer(tmp_path / "cons", {"acme/proda": "", "acme/prodb": ""})
        lockfile = consumer / "chartbook.lock"
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        at_first = lockfile.read_bytes()
        _built_again(prodb, 22)
        second = snapshot.make(prodb, made_at=LATER, complete=True).snapshot
        assert _run("lock", "inputs", "--update", "--project-dir", str(consumer)).exit_code == 0
        at_second = lockfile.read_bytes()  # what a colleague commits
        lockfile.write_bytes(at_first)  # this machine, before it pulls: its lockfile and its note are at the first
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        _built_again(prodb, 32)
        snapshot.make(prodb, made_at=LATEST, complete=True)  # and the pipeline has moved on since
        assert _note_in(team, lockfile)
        monkeypatch.chdir(consumer)
        lockfile.write_bytes(at_second)  # git pull
        with _NotShown(second.path, how):
            assert _run("path", "proda:dataframe/dataframe_0").exit_code == 0
            assert _note_in(team, lockfile), "the note went from the team store while the pin it holds now is shown nowhere"
        assert _pinned(consumer, "acme/prodb") == (second.commit, second.made_at)
        cleared = _run("store", "gc", "--yes")
        assert cleared.exit_code == 0, cleared.output
        assert second.path.is_file(), cleared.output
        assert _run("lock", "inputs", "--check").exit_code == 0

    @pytest.mark.parametrize("how", ["half there", "not there"])
    def test_one_dependency_taken_out_while_anothers_record_is_not_shown(self, tmp_path, monkeypatch, how):
        """Two pins in the team store: the store shows the one that was dropped, and not, just then, the one that is still held."""
        local, team = tmp_path / "local", tmp_path / "team"
        team.mkdir()
        _catalog(tmp_path, monkeypatch, {"default": {"url": str(local)}, "team": {"url": str(team), "pipelines": ["acme/prodb", "acme/prodc"]}})
        folders = {name: _pipeline(tmp_path / name, f"acme/{name}", rows=rows) for name, rows in (("proda", 11), ("prodb", 12), ("prodc", 13))}
        held = {name: snapshot.make(folder, made_at=LONG_AGO).snapshot for name, folder in folders.items()}
        consumer = _consumer(tmp_path / "cons", {f"acme/{name}": f"../{name}" for name in folders})
        lockfile = consumer / "chartbook.lock"
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        for rows, folder in enumerate(folders.values(), start=21):
            _built_again(folder, rows)
            snapshot.make(folder, made_at=LATER, complete=True)
        raw = _manifest(consumer)
        del raw["dependencies"]["acme/prodc"]
        _write_manifest(consumer, raw)
        commit_pipeline(consumer)
        with _NotShown(held["prodb"].path, how):
            _run("lock", "inputs", "--project-dir", str(consumer))
            assert _note_in(team, lockfile)
        cleared = _run("store", "gc", "--yes")
        assert cleared.exit_code == 0, cleared.output
        assert held["prodb"].path.is_file(), cleared.output
        assert not held["prodc"].path.is_file()  # what was dropped goes, as it should
        assert _run("lock", "inputs", "--check", "--project-dir", str(consumer)).exit_code == 0

    def test_a_store_with_a_record_it_cannot_read_keeps_its_note_though_another_store_shows_every_pin(self, tmp_path, monkeypatch):
        """A pipeline kept in two stores: the other store shows the pin, and this one's copy of it cannot be read just then. Its note stays, and gc there keeps its copy."""
        local, team = tmp_path / "local", tmp_path / "team"
        team.mkdir()
        _catalog(tmp_path, monkeypatch, {
            "default": {"url": str(local), "pipelines": ["acme/prodb"]},
            "team": {"url": str(team), "pipelines": ["acme/prodb", "acme/prodc"]},
        })
        prodb = _pipeline(tmp_path / "prodb", "acme/prodb", rows=12)
        prodc = _pipeline(tmp_path / "prodc", "acme/prodc", rows=13)
        pinned = snapshot.make(prodb, made_at=LONG_AGO).snapshot
        snapshot.make(prodc, made_at=LONG_AGO)
        (theirs,) = [taken for taken in snapshot.all_snapshots(FolderStore(team)) if taken.pipeline == "acme/prodb"]
        assert theirs.same_moment(pinned.commit, pinned.made_at)
        consumer = _consumer(tmp_path / "cons", {"acme/prodb": "../prodb", "acme/prodc": "../prodc"})
        lockfile = consumer / "chartbook.lock"
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        for rows, folder in ((22, prodb), (23, prodc)):
            _built_again(folder, rows)
            snapshot.make(folder, made_at=LATER, complete=True)
        raw = _manifest(consumer)
        del raw["dependencies"]["acme/prodc"]
        _write_manifest(consumer, raw)
        commit_pipeline(consumer)
        with _NotShown(theirs.path, "half there"):
            assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0  # every pin is read from the other store
            assert _note_in(team, lockfile)
        cleared = _run("store", "gc", "--yes")
        assert cleared.exit_code == 0, cleared.output
        assert theirs.path.is_file(), cleared.output


def _forget_stores_seen() -> None:
    """Clear what this machine noted of the stores it has seen, as a cleared cache does."""
    import shutil

    shutil.rmtree(config.get_cache_path() / "stores-seen", ignore_errors=True)


@pytest.fixture(params=["seen here before", "the catalog sends a pipeline to it", "the folder it is in is missing too"])
def pinned_in_the_first_store_which_goes_away(request, tmp_path, monkeypatch):
    """As :func:`pinned_in_a_store_that_goes_away`, with the newest snapshot in the catalog's FIRST store, whose folder is made when it is first written to: by each of the three things that tell it away from a store yet to be made."""
    first, second = tmp_path / "drive" / "first", tmp_path / "second"
    (tmp_path / "drive").mkdir()
    second.mkdir()
    routed = {"pipelines": ["acme/prod"]} if request.param == "the catalog sends a pipeline to it" else {}
    catalog = _catalog(tmp_path, monkeypatch, {"first": {"url": str(first), **routed}, "second": {"url": str(second)}})
    prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
    older = snapshot.make(prod, store_names=["second"], made_at=LONG_AGO).snapshot
    _built_again(prod, 21)
    newest = snapshot.make(prod, store_names=["first"], made_at=LATER).snapshot
    # And a second dependency, in the store that stays: what a read can still read
    other = _pipeline(tmp_path / "other", "acme/other", rows=15)
    snapshot.make(other, store_names=["second"], made_at=LONG_AGO)
    consumer = _consumer(tmp_path / "cons", {"acme/prod": "", "acme/other": ""})
    assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
    assert _pinned(consumer, "acme/prod") == (newest.commit, newest.made_at)
    if request.param == "the folder it is in is missing too":
        (tmp_path / "drive").rename(tmp_path / "drive.not-mounted")
    else:
        first.rename(tmp_path / "first.not-mounted")
    if request.param != "seen here before":
        _forget_stores_seen()
    return {"consumer": consumer, "prod": prod, "older": older, "newest": newest, "first": first, "second": second, "catalog": catalog}


class TestAudit19TheFirstStoreCanBeAwayToo:
    """The review of the fixes: the catalog's first store is "reachable" with no folder, so an update moved a pin back, and a move went on, while it was the one away."""

    def test_an_update_leaves_the_pin_and_does_not_make_the_stores_folder_anew(self, pinned_in_the_first_store_which_goes_away):
        there = pinned_in_the_first_store_which_goes_away
        consumer, newest = there["consumer"], there["newest"]
        result = _run("lock", "inputs", "--update", "--project-dir", str(consumer))
        said = " ".join(result.output.split())
        assert _pinned(consumer, "acme/prod") == (newest.commit, newest.made_at), result.output
        assert result.exit_code == 1 and "acme/prod: not moved: the store first could not be reached" in said
        assert not there["first"].exists(), "the first store's folder was made anew where its drive is not mounted"

    def test_a_read_does_not_make_the_stores_folder_anew(self, pinned_in_the_first_store_which_goes_away, monkeypatch):
        """A read notes its lockfile in the first store, which made the folder: not while that store is away."""
        there = pinned_in_the_first_store_which_goes_away
        monkeypatch.chdir(there["consumer"])
        read = _run("path", "other:dataframe/dataframe_0")
        assert read.exit_code == 0, read.output
        assert not there["first"].exists(), "a read made the first store's folder anew where its drive is not mounted"
        # And its note is where it can be written, for gc there to go by
        assert FolderStore(there["second"]).root_of(there["consumer"] / "chartbook.lock") is not None

    @pytest.mark.parametrize("options", [[], ["--dry-run"]])
    def test_a_move_is_refused_and_names_it(self, pinned_in_the_first_store_which_goes_away, tmp_path, options):
        there = pinned_in_the_first_store_which_goes_away
        before = there["catalog"].read_text(encoding="utf-8")
        result = _run("store", "move", "acme/prod", "--to", "second", *options)
        said = " ".join(result.output.split())
        assert result.exit_code != 0, result.output
        assert "The store 'first'" in said and "is unreachable, and may hold snapshots of acme/prod" in said
        assert "If 'first' is a new store that has never been made, make its folder" in said
        assert "Moved" not in said and "Would move" not in said
        assert there["catalog"].read_text(encoding="utf-8") == before and not there["first"].exists()

    def test_a_move_into_it_is_refused_where_this_machine_has_seen_it(self, pinned_in_the_first_store_which_goes_away, request):
        """Only by what this machine has seen (the second review): a store that the catalog routes to, or one in a folder not made yet, is made by a move into it as by a snapshot."""
        there = pinned_in_the_first_store_which_goes_away
        if request.node.callspec.params["pinned_in_the_first_store_which_goes_away"] != "seen here before":
            pytest.skip("a move into a store this machine has not seen makes it: TestAudit19AMoveIntoANewFirstStoreMakesIt")
        result = _run("store", "move", "acme/prod", "--to", "first")
        said = " ".join(result.output.split())
        assert result.exit_code != 0 and "The store 'first'" in said and "this machine has seen a store there before" in said
        assert not there["first"].exists()
        assert snapshot.all_snapshots(FolderStore(there["second"]))  # and nothing left the store it is in

    def test_a_first_store_that_was_never_made_is_no_store_that_is_away(self, tmp_path, monkeypatch):
        """A new machine: the first store's folder is not there yet, and nothing says it ever was. A move goes on, and an update takes what the stores have."""
        first, second, third = tmp_path / "first", tmp_path / "second", tmp_path / "third"
        second.mkdir()
        third.mkdir()
        _catalog(tmp_path, monkeypatch, {"first": {"url": str(first)}, "second": {"url": str(second)}, "third": {"url": str(third)}})
        assert Stores.configured().not_reached() == []
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        older = snapshot.make(prod, store_names=["second"], made_at=LONG_AGO).snapshot
        consumer = _consumer(tmp_path / "cons", {"acme/prod": ""})
        # Pinned on another machine, to a snapshot none of this one's stores has: the lockfile came by git
        _built_again(prod, 21)
        elsewhere = FolderStore(tmp_path / "a-colleagues")
        snapshot.make(prod, elsewhere, made_at=LATER)
        monkeypatch.setenv("CHARTBOOK_STORE", str(elsewhere.root))
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        monkeypatch.delenv("CHARTBOOK_STORE")
        result = _run("lock", "inputs", "--update", "--project-dir", str(consumer))
        assert result.exit_code == 0 and "not moved" not in result.output, result.output
        assert _pinned(consumer, "acme/prod") == (older.commit, older.made_at)
        moved = _run("store", "move", "acme/prod", "--to", "third")
        assert moved.exit_code == 0 and "Moved 1 snapshot(s)" in moved.output, moved.output


@pytest.mark.filterwarnings("ignore:Store .* is unreachable")
class TestAudit19AnUpdateLeftForAStoreAwayNamesTheWaysOn:
    """The review of the fixes: ``pin --check`` sent the user to ``chartbook lock inputs --update``, which refused while any store was away and named no way to take what the stores at hand have."""

    @pytest.fixture
    def from_a_colleague(self, tmp_path, monkeypatch):
        """A lockfile that came by git: its pin is of a snapshot none of this machine's stores ever had. And a store that never held the pipeline is away."""
        first, second = tmp_path / "a first" / "store", tmp_path / "second"
        first.parent.mkdir()
        second.mkdir()
        _catalog(tmp_path, monkeypatch, {"first": {"url": str(first)}, "second": {"url": str(second)}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        older = snapshot.make(prod, store_names=["first"], made_at=LONG_AGO).snapshot
        _built_again(prod, 21)
        elsewhere = FolderStore(tmp_path / "a-colleagues")
        theirs = snapshot.make(prod, elsewhere, made_at=LATER).snapshot
        consumer = _consumer(tmp_path / "cons", {"acme/prod": ""})
        monkeypatch.setenv("CHARTBOOK_STORE", str(elsewhere.root))
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        monkeypatch.delenv("CHARTBOOK_STORE")
        assert _pinned(consumer, "acme/prod") == (theirs.commit, theirs.made_at)
        second.rename(tmp_path / "second.not-mounted")
        return {"consumer": consumer, "older": older, "theirs": theirs, "first": first}

    def test_the_line_names_each_way_on(self, from_a_colleague):
        consumer, older = from_a_colleague["consumer"], from_a_colleague["older"]
        result = _run("lock", "inputs", "--update", "--project-dir", str(consumer))
        said = " ".join(result.output.split())
        assert result.exit_code == 1, result.output
        assert "acme/prod: not moved: the store second could not be reached" in said
        assert "is in none of the stores that could: it may be in that one." in said
        assert f"Once that store can be reached (a drive to mount, a sync to start), `chartbook lock inputs --update acme/prod --project-dir {_quoted(consumer)}` moves it." in said
        assert "`chartbook store remove second` takes a store that is gone for good out of the catalog, and the update then goes by the stores that are left." in said
        assert "To take that older snapshot while the store is away" in said and "CHARTBOOK_STORE" in said and "(first)" in said

    @pytest.mark.skipif(os.name == "nt", reason="said in words on Windows, where no one line sets a variable in every shell")
    def test_the_line_it_prints_for_the_stores_at_hand_moves_the_pin(self, from_a_colleague, monkeypatch):
        """The command is one to paste: a folder with a space in it is quoted, and run as typed it takes the older snapshot."""
        import re
        import shlex

        consumer, older = from_a_colleague["consumer"], from_a_colleague["older"]
        said = " ".join(_run("lock", "inputs", "--update", "--project-dir", str(consumer)).output.split())
        (line,) = re.findall(r"`(CHARTBOOK_STORE=[^`]+)`", said)
        words = shlex.split(line)
        assert words[0] == f"CHARTBOOK_STORE={from_a_colleague['first']}"
        assert words[1:] == ["chartbook", "lock", "inputs", "--update", "acme/prod", "--project-dir", str(consumer)]
        monkeypatch.setenv("CHARTBOOK_STORE", words[0].partition("=")[2])
        result = _run(*words[2:])
        assert result.exit_code == 0, result.output
        assert _pinned(consumer, "acme/prod") == (older.commit, older.made_at)

    def test_taking_the_store_out_of_the_catalog_lets_the_update_go_on(self, from_a_colleague):
        consumer, older = from_a_colleague["consumer"], from_a_colleague["older"]
        assert _run("lock", "inputs", "--update", "--project-dir", str(consumer)).exit_code == 1
        assert _run("store", "remove", "second").exit_code == 0
        result = _run("lock", "inputs", "--update", "--project-dir", str(consumer))
        assert result.exit_code == 0, result.output
        assert _pinned(consumer, "acme/prod") == (older.commit, older.made_at)

    def test_pin_check_says_beside_its_advice_that_a_store_is_away(self, from_a_colleague):
        consumer = from_a_colleague["consumer"]
        lines = _run("lock", "inputs", "--check", "--project-dir", str(consumer)).output.splitlines()
        offered = lines.index(f"  To move the pin to a snapshot the store has: chartbook lock inputs --update acme/prod --project-dir {_quoted(consumer)}")
        beside = " ".join(lines[offered + 1].split())
        assert beside == (
            "(The store second cannot be reached now: while it cannot, the update moves a pin only to a snapshot newer "
            "than it, and otherwise leaves it and says the ways on.)"
        )
        # And what the check says of each such pin, which a frozen run prints, says it in the same words
        (problem,) = lock.verify(consumer).problems
        assert (
            f"`chartbook lock inputs --update acme/prod --project-dir {_quoted(consumer)}` moves to a snapshot the store has (the store second cannot be reached now: "
            "while it cannot, the update moves a pin only to a snapshot newer than it"
        ) in problem.message

    def test_a_plain_pin_says_it_too_where_it_offers_the_update(self, tmp_path, monkeypatch):
        """A pin whose bytes the store has lost, with a newer snapshot to move to: the lost line offers the update, and says a store is away."""
        from chartbook.run import in_its_folder

        local, team = tmp_path / "local", tmp_path / "team"
        team.mkdir()
        _catalog(tmp_path, monkeypatch, {"default": {"url": str(local)}, "team": {"url": str(team)}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        pinned = snapshot.make(prod, made_at=LONG_AGO, complete=True).snapshot
        other = _pipeline(tmp_path / "other", "acme/other", rows=15)
        snapshot.make(other, made_at=LONG_AGO)
        consumer = _consumer(tmp_path / "cons", {"acme/prod": "", "acme/other": ""})
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        _built_again(prod, 21)
        snapshot.make(prod, made_at=LATER, complete=True)
        from tests.fixtures import remove_tree

        remove_tree(pinned.path.parent.parent)  # the pinned snapshot's folder, lost from the store (its files are read-only)
        team.rename(tmp_path / "team.not-mounted")
        # An update of the other dependency: this one is not moved, and is said as a plain pin says it
        said = " ".join(_run("lock", "inputs", "--update", "acme/other", "--project-dir", str(consumer)).output.split())
        assert (
            f"`chartbook lock inputs --update{in_its_folder(consumer)}` moves to the newest one (the store team cannot be reached now: while it cannot, the "
            "update moves a pin only to a snapshot newer than it, and otherwise leaves it and says the ways on)"
        ) in said

    def test_with_no_store_away_the_advice_is_as_it_was(self, from_a_colleague, tmp_path):
        (tmp_path / "second.not-mounted").rename(tmp_path / "second")
        lines = _run("lock", "inputs", "--check", "--project-dir", str(from_a_colleague["consumer"])).output.splitlines()
        offered = lines.index(f"  To move the pin to a snapshot the store has: chartbook lock inputs --update acme/prod --project-dir {_quoted(from_a_colleague['consumer'])}")
        assert "cannot be reached" not in lines[offered + 1]


class TestAudit19TheStoreIsToldByWhatTheDiskSaysNotByItsSpelling:
    """The review of the fixes: ``store export --to`` into the store was let through when its folder was spelled in another letter case, on a disk that ignores case."""

    @pytest.fixture
    def spelled_otherwise(self, tmp_path, monkeypatch):
        """A store with a snapshot, and its folder's name in capitals, on a disk where that is the same folder."""
        root = tmp_path / "store"
        monkeypatch.setenv("CHARTBOOK_STORE", str(root))
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, FolderStore(root), made_at=LONG_AGO)
        other = tmp_path / "STORE"
        if not other.exists():
            pytest.skip("this disk tells letter case apart")
        return root, other

    @pytest.mark.parametrize("inside", ["sent", "snapshots/sent", ""])
    def test_an_export_into_the_store_spelled_in_another_case_is_refused(self, spelled_otherwise, inside):
        root, other = spelled_otherwise
        held = sorted(path.relative_to(root).as_posix() for path in root.rglob("*"))
        result = _run("store", "export", "acme/prod", "--to", str(other.joinpath(*inside.split("/")) if inside else other))
        assert result.exit_code != 0, result.output
        assert "is in the store it would be exported from" in result.output and "Exported" not in result.output
        assert sorted(path.relative_to(root).as_posix() for path in root.rglob("*")) == held

    @pytest.mark.parametrize("inside", ["", "snapshots", "snapshots/acme+prod"])
    def test_an_import_from_the_store_spelled_in_another_case_is_refused(self, spelled_otherwise, inside):
        root, other = spelled_otherwise
        result = _run("store", "import", str(other.joinpath(*inside.split("/")) if inside else other))
        assert result.exit_code != 0, result.output
        assert "is in the store it would be imported into" in result.output


@pytest.fixture
def the_first_store_seen_and_away(tmp_path, monkeypatch):
    """A catalog's first store, seen on this machine, with the newest snapshot of ``acme/prod`` in it, and an older one in the second store; then its drive is not mounted."""
    first, second = tmp_path / "drive" / "first", tmp_path / "second"
    first.parent.mkdir()
    second.mkdir()
    _catalog(tmp_path, monkeypatch, {"first": {"url": str(first)}, "second": {"url": str(second)}})
    prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
    older = snapshot.make(prod, store_names=["second"], made_at=LONG_AGO).snapshot
    _built_again(prod, 21)
    newest = snapshot.make(prod, store_names=["first"], made_at=LATER).snapshot
    consumer = _consumer(tmp_path / "cons", {"acme/prod": ""})
    assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
    assert _pinned(consumer, "acme/prod") == (newest.commit, newest.made_at)
    first.rename(tmp_path / "drive" / "first.not-mounted")
    return {"first": first, "second": second, "consumer": consumer, "older": older, "newest": newest}


class TestAudit19NothingMakesAFirstStoreSeenHereAnew:
    """The second review: a snapshot written while the first store was away made its folder anew at the unmounted path, after which nothing was away, and ``pin --update`` moved the pin back to an older snapshot."""

    def test_a_snapshot_is_refused_and_the_pin_stays(self, the_first_store_seen_and_away, tmp_path):
        there = the_first_store_seen_and_away
        other = _pipeline(tmp_path / "other", "acme/other", rows=15)  # the catalog sends it nowhere by name
        with pytest.raises(StoreError) as refused:
            snapshot.make(other, made_at=LATER)
        said = " ".join(str(refused.value).split())
        assert f"The store 'first' ({there['first']}) is not there, though this machine has seen a store there before" in said
        assert "Mount it and try again; if you mean to start the store again from nothing, take it out of your catalog (`chartbook store remove first`), make that folder, and add it again (`chartbook store add first " in said
        assert not there["first"].exists(), "a snapshot made the first store's folder anew where its drive is not mounted"
        result = _run("lock", "inputs", "--update", "--project-dir", str(there["consumer"]))
        assert result.exit_code == 1 and "not moved" in result.output, result.output
        assert _pinned(there["consumer"], "acme/prod") == (there["newest"].commit, there["newest"].made_at)

    def test_the_command_says_it(self, the_first_store_seen_and_away, tmp_path, monkeypatch):
        there = the_first_store_seen_and_away
        other = _pipeline(tmp_path / "other", "acme/other", rows=15)
        monkeypatch.chdir(other)
        result = _run("snapshot", "--as-is", "--no-gc-reminder")
        assert result.exit_code != 0 and "this machine has seen a store there before" in result.output, result.output
        assert not there["first"].exists()

    def test_the_store_opened_alone_is_not_made_anew_either(self, the_first_store_seen_and_away, tmp_path):
        """As ``CHARTBOOK_STORE`` naming that folder opens it: what a pin of a git dependency and an import write by."""
        there = the_first_store_seen_and_away
        other = _pipeline(tmp_path / "other", "acme/other", rows=15)
        with pytest.raises(StoreError, match="this machine has seen a store there before"):
            snapshot.make(other, FolderStore(there["first"]), made_at=LATER)
        with pytest.raises(StoreError, match="this machine has seen a store there before"):
            FolderStore(there["first"]).note_origin("0" * 40, "chartbook", str(other))
        assert not there["first"].exists()

    def test_its_folder_made_again_and_added_again_is_written_to(self, the_first_store_seen_and_away, tmp_path):
        """The way out the refusal names, to start the store again from nothing: the folder alone may be a mount point."""
        there = the_first_store_seen_and_away
        there["first"].mkdir()
        other = _pipeline(tmp_path / "other", "acme/other", rows=15)
        with pytest.raises(StoreError, match="nothing of a store is in its folder.*chartbook store remove first.*chartbook store add first "):
            snapshot.make(other, made_at=LATER)
        removed = _run("store", "remove", "first")
        assert removed.exit_code == 0 and "New snapshots go to store second now" in removed.output
        assert _run("store", "add", "first", str(there["first"])).exit_code == 0
        second = _run("store", "remove", "second"), _run("store", "add", "second", str(there["second"]))
        assert [done.exit_code for done in second] == [0, 0]
        made = snapshot.make(other, made_at=LATER).snapshot
        assert made.path.is_relative_to(there["first"])

    @pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a folder that may not be opened")
    def test_a_store_that_may_not_be_opened_stops_no_list_of_the_others(self, tmp_path, monkeypatch):
        """A store whose folder this user has no right to was an error of every command that asks which stores can be reached."""
        mine, theirs = tmp_path / "mine", tmp_path / "theirs"
        _catalog(tmp_path, monkeypatch, {"mine": {"url": str(mine)}, "theirs": {"url": str(theirs)}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        theirs.mkdir()
        for name in ("mine", "theirs"):
            snapshot.make(prod, store_names=[name], made_at=LONG_AGO)
        assert _run("store", "ls").exit_code == 0
        theirs.chmod(0)
        try:
            listed = _run("store", "ls")
        finally:
            theirs.chmod(0o755)
        assert "acme/prod" in listed.output and "theirs: not read" in listed.output and "Permission denied" in listed.output, listed.output

    def test_a_folder_that_answers_with_another_error_is_away_too(self, tmp_path, monkeypatch):
        """A drive that is not ready, or a mount whose server is gone, does not say "no such file"."""
        import errno

        from chartbook import multi_store

        root = tmp_path / "drive"
        root.mkdir()
        (root / "store.json").write_text("{}", encoding="utf-8")
        multi_store._remember(root)
        (root / "store.json").unlink()
        root.rmdir()

        def not_ready(path):
            raise OSError(errno.EIO, os.strerror(errno.EIO), str(path))

        monkeypatch.setattr(multi_store.os, "listdir", not_ready)
        assert multi_store.seen_and_missing(FolderStore(root))

    def test_a_store_named_through_a_link_can_be_started_again(self, tmp_path, monkeypatch):
        """Its folder was noted by its own path, and forgotten by the link's: every snapshot was refused, and the way out changed nothing."""
        (tmp_path / "drive" / "team").mkdir(parents=True)
        try:
            (tmp_path / "link").symlink_to(tmp_path / "drive", target_is_directory=True)
        except OSError:
            pytest.skip("no links here")
        named = tmp_path / "link" / "team"
        _catalog(tmp_path, monkeypatch, {"team": {"url": str(named)}, "other": {"url": str(tmp_path / "other-store")}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, store_names=["team"], made_at=LONG_AGO)
        assert _run("store", "ls").exit_code == 0  # this machine has seen it
        (tmp_path / "drive" / "team").rename(tmp_path / "away")
        named.mkdir()
        with pytest.raises(StoreError, match="nothing of a store is in its folder"):
            snapshot.make(prod, store_names=["team"], made_at=LATER)
        assert _run("store", "remove", "team").exit_code == 0
        added = _run("store", "add", "team", str(named))
        assert added.exit_code == 0, added.output
        assert snapshot.make(prod, store_names=["team"], made_at=LATER).snapshot.path.is_file()

    @pytest.mark.parametrize("where", ["a folder whose parent is not made yet", "a folder the catalog routes to"])
    def test_a_new_users_first_store_is_made_by_the_first_snapshot(self, tmp_path, monkeypatch, where):
        """Only what this machine has seen refuses: a store at ``~/data/chartbook`` with no ``~/data`` yet is made, as one a colleague's catalog routes to."""
        first = tmp_path / "data" / "chartbook"
        if where == "a folder the catalog routes to":
            first.parent.mkdir()
        routed = {"pipelines": ["acme/prod"]} if where == "a folder the catalog routes to" else {}
        _catalog(tmp_path, monkeypatch, {"mine": {"url": str(first), **routed}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        made = snapshot.make(prod, made_at=LONG_AGO).snapshot
        assert made.path.is_relative_to(first)


class TestAudit19AMoveIntoANewFirstStoreMakesIt:
    """The second review: ``store move --to`` a first store never made was refused where its parent folder did not exist yet, though ``chartbook snapshot`` into it works."""

    @pytest.mark.parametrize("options", [[], ["--dry-run"]])
    def test_a_move_into_a_first_store_in_a_folder_not_made_yet_goes_on(self, tmp_path, monkeypatch, options):
        first, team = tmp_path / "data" / "chartbook", tmp_path / "team"
        team.mkdir()
        _catalog(tmp_path, monkeypatch, {"mine": {"url": str(first)}, "team": {"url": str(team)}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        snapshot.make(prod, store_names=["team"], made_at=LONG_AGO)
        result = _run("store", "move", "acme/prod", "--to", "mine", *options)
        assert result.exit_code == 0, result.output
        assert ("Would move 1 snapshot(s)" if options else "Moved 1 snapshot(s)") in result.output
        assert first.is_dir() is not bool(options)


@pytest.mark.filterwarnings("ignore:Store .* is unreachable")
class TestAudit19TheLineToPasteSaysWhatItLeaves:
    """The second review: the ``CHARTBOOK_STORE=... chartbook lock inputs --update KEY`` line a pin left for a store away prints exited 1, saying another dependency's pin lost, where that one is in a third store of the catalog; and it left out ``--project-dir``."""

    @pytest.fixture
    def with_a_third_store(self, tmp_path, monkeypatch):
        one, two, three = tmp_path / "store one", tmp_path / "store two", tmp_path / "store three"
        for folder in (one, two, three):
            folder.mkdir()
        _catalog(tmp_path, monkeypatch, {"first": {"url": str(one)}, "second": {"url": str(two)}, "third": {"url": str(three), "pipelines": ["acme/other"]}})
        prod = _pipeline(tmp_path / "prod", "acme/prod", rows=11)
        other = _pipeline(tmp_path / "other", "acme/other", rows=5)
        held = snapshot.make(other, made_at=LONG_AGO).snapshot
        older = snapshot.make(prod, store_names=["first"], made_at=LONG_AGO).snapshot
        _built_again(prod, 21)
        snapshot.make(prod, store_names=["second"], made_at=LATER)
        consumer = _consumer(tmp_path / "cons", {"acme/prod": "", "acme/other": ""})
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        two.rename(tmp_path / "two.not-mounted")
        return {"consumer": consumer, "older": older, "held": held, "one": one}

    @pytest.mark.skipif(os.name == "nt", reason="said in words on Windows, where no one line sets a variable in every shell")
    @pytest.mark.parametrize("typed", ["in its folder", "with --project-dir"])
    def test_the_line_says_beside_it_what_it_leaves_and_names_the_folder(self, with_a_third_store, monkeypatch, tmp_path, typed):
        import re
        import shlex

        there = with_a_third_store
        consumer = there["consumer"]
        if typed == "in its folder":
            monkeypatch.chdir(consumer)
            result = _run("lock", "inputs", "--update", "acme/prod")
        else:
            monkeypatch.chdir(tmp_path)
            result = _run("lock", "inputs", "--update", "acme/prod", "--project-dir", str(consumer))
        said = " ".join(result.output.split())
        (line,) = re.findall(r"`(CHARTBOOK_STORE=[^`]+)`", said)
        assert (
            f"`{line}` reads the store that has it (first) alone; pins in the catalog's other stores are not looked at "
            "by it, and are left as they are, though it says them lost"
        ) in said
        words = shlex.split(line)
        assert words[1:] == ["chartbook", "lock", "inputs", "--update", "acme/prod"] + (["--project-dir", str(consumer)] if typed != "in its folder" else [])
        assert f"`chartbook lock inputs --update acme/prod{'' if typed == 'in its folder' else ' --project-dir ' + shlex.quote(str(consumer))}` moves it" in said
        # Pasted where it was typed: the pin asked for moves, and the other is left as it was
        monkeypatch.setenv("CHARTBOOK_STORE", words[0].partition("=")[2])
        before = _pinned(consumer, "acme/other")
        _run(*words[2:])
        assert _pinned(consumer, "acme/prod") == (there["older"].commit, there["older"].made_at)
        assert _pinned(consumer, "acme/other") == before == (there["held"].commit, there["held"].made_at)


class TestAudit19APinShownOnlyByAStoreThatMayOnlyBeReadKeepsTheNote:
    """The second review: "every pin the lockfile holds is shown by some store" counted a store that is read-only here, where no note of this lockfile can be written; the note left the writable store whose copy had not arrived, and gc there removed that copy."""

    def test_the_writable_stores_note_stays_and_gc_there_keeps_the_copy(self, tmp_path, monkeypatch):
        own, other, team = tmp_path / "own", tmp_path / "class", tmp_path / "team"
        other.mkdir()
        team.mkdir()

        def catalog(read_only):
            _catalog(tmp_path, monkeypatch, {
                "own": {"url": str(own)},
                "class": {"url": str(other), "pipelines": ["acme/prodb"], **({"read_only": True} if read_only else {})},
                "team": {"url": str(team), "pipelines": ["acme/prodb"]},
            })

        catalog(False)
        proda = _pipeline(tmp_path / "proda", "acme/proda", rows=11)
        prodb = _pipeline(tmp_path / "prodb", "acme/prodb", rows=12)
        snapshot.make(proda, made_at=LONG_AGO)
        snapshot.make(prodb, made_at=LONG_AGO, complete=True)  # in class and in team
        consumer = _consumer(tmp_path / "cons", {"acme/proda": "", "acme/prodb": ""})
        lockfile = consumer / "chartbook.lock"
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        at_first = lockfile.read_bytes()
        _built_again(prodb, 22)
        snapshot.make(prodb, made_at=LATER, complete=True)
        assert _run("lock", "inputs", "--update", "--project-dir", str(consumer)).exit_code == 0
        at_second = lockfile.read_bytes()  # what a colleague commits
        lockfile.write_bytes(at_first)
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        _built_again(prodb, 32)
        snapshot.make(prodb, made_at=LATEST, complete=True)  # and the pipeline has moved on since
        (second_in_team,) = [taken for taken in snapshot.all_snapshots(FolderStore(team)) if taken.made_at == LATER]
        FolderStore(other).remove_root(lockfile)  # this machine never could write a note there
        catalog(True)
        assert _run("lock", "inputs", "--project-dir", str(consumer)).exit_code == 0
        assert _note_in(team, lockfile) and not _note_in(other, lockfile)
        monkeypatch.chdir(consumer)
        lockfile.write_bytes(at_second)  # git pull
        with _NotShown(second_in_team.path, "not there"):  # team's sync has not brought it yet; class's has
            assert _run("path", "proda:dataframe/dataframe_0").exit_code == 0
            assert _note_in(team, lockfile), "the note left the team store, kept by a store where no note can be written"
        cleared = _run("store", "gc", "--yes")
        assert cleared.exit_code == 0, cleared.output
        assert second_in_team.path.is_file(), cleared.output
