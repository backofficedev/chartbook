"""A snapshot is of one build, and a lockfile's pins of a dependency are of one snapshot (found by a review of 0.8.0 before its release)."""

import json
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import data, lock, snapshot
from chartbook.cli import main
from chartbook.errors import AssetNotPinnedError
from chartbook.store import default_store
from tests.test_default_host import _entry, _upstream, host  # noqa: F401 - a fixture
from tests.test_dependencies_by_id import _commit, _forecast, _git
from tests.test_id_rev import _newer
from tests.test_store_owners import DATES, _cut_short


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _frame(folder: Path, name: str, value: float) -> None:
    (folder / "_data").mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"v": [value]}).write_parquet(folder / "_data" / f"{name}.parquet")


@pytest.fixture
def two(tmp_path) -> Path:
    """`acme/two`, in git, with two dataframes that git ignores."""
    folder = tmp_path.resolve() / "two"
    manifest = {"project": {"id": "acme/two"}, "dataframes": {name: {"path": f"./_data/{name}.parquet"} for name in ("a", "b")}}
    _write(folder / "chartbook.toml", tomli_w.dumps(manifest))
    _write(folder / ".gitignore", "_data/\n")
    _write(folder / "README.md", "# Two\n")
    _git(folder, "init", "--quiet", "-b", "main")
    for name in ("a", "b"):
        _frame(folder, name, 1.0)
    _commit(folder)
    return folder


class TestASnapshotIsOfOneBuild:
    @pytest.mark.parametrize("what", ["a build", "an edit"])
    def test_a_folder_that_changes_while_it_is_made(self, two, monkeypatch, what):
        """It held one dataframe of each build, or text that is in no commit."""
        from chartbook import store as store_module

        put, done = store_module._FolderPending.put, []

        def then_changes(self, *arguments, **options):
            stored = put(self, *arguments, **options)
            if not done:
                done.append(True)
                if what == "a build":
                    _frame(two, "a", 2.0)
                    _frame(two, "b", 2.0)
                else:
                    _write(two / "README.md", "# Two, edited\n")
            return stored

        monkeypatch.setattr(store_module._FolderPending, "put", then_changes)
        with pytest.raises(snapshot.SnapshotError, match="changed while its snapshot was made" if what == "a build" else "not committed"):
            snapshot.make(two)
        assert done and snapshot.all_snapshots(default_store()) == []
        if what == "a build":
            assert snapshot.make(two).made


class TestALockfileAMergeMixed:
    @pytest.fixture
    def mixed(self, two, tmp_path, monkeypatch) -> Path:
        """A lockfile that names one snapshot of acme/two, and holds `a` of another."""
        report = _forecast(tmp_path.resolve() / "report", {"acme/two": {}})
        locks = []
        for at, made_at in enumerate(DATES[:2]):
            _frame(two, "a", float(at))
            _frame(two, "b", float(at))
            _write(two / "n.txt", f"{at}")
            _commit(two, f"v{at}")
            snapshot.make(two, made_at=made_at)
            lock.update(report)
            locks.append(json.loads((report / "chartbook.lock").read_text(encoding="utf-8")))
        ours, theirs = locks
        record = next(r for r in theirs["inputs"]["records"] if r["id"] == "acme/two:a")
        ours["inputs"]["records"] = [record if r["id"] == "acme/two:a" else r for r in ours["inputs"]["records"]]
        (report / "chartbook.lock").write_text(json.dumps(ours, indent=2), encoding="utf-8", newline="\n")
        monkeypatch.chdir(report)
        return report

    def _say(self, *arguments, code: int = 0) -> str:
        result = CliRunner().invoke(main, list(arguments))
        assert result.exit_code == code, result.output + repr(result.exception)
        return result.output

    def test_is_said_and_never_written_over(self, mixed):
        before = (mixed / "chartbook.lock").read_bytes()
        said = "has pins of more than one snapshot in chartbook.lock"
        for command in (["lock", "inputs", "--check"], ["lock", "inputs"]):
            assert said in " ".join(self._say(*command, code=1).split())
            assert (mixed / "chartbook.lock").read_bytes() == before
        with pytest.raises(lock.LockError, match="more than one snapshot"):
            lock.pin(mixed)

    def test_an_update_pins_it_whole(self, mixed):
        self._say("lock", "inputs", "--update", "acme/two")
        self._say("lock", "inputs", "--check")
        assert [data.load(f"acme/two:{name}").collect()["v"].to_list() for name in ("a", "b")] == [[1.0], [1.0]]


class TestARecordThatCannotBeRead:
    def test_is_not_passed_over_for_a_rev(self, host):
        repository = _upstream(host, 4.0)
        first = snapshot.make(repository, made_at=DATES[0]).snapshot
        _newer(repository, 5.0, "second")
        newest = snapshot.make(repository, made_at=DATES[1]).snapshot
        whole = _cut_short(newest.path)
        forecast = _forecast(host / "forecast", {"acme/rates": {"rev": "main"}})
        (event,) = [e for e in lock.pin(forecast).events if e.status == "no_snapshot"]
        assert "an older one is not read in its place" in event.detail
        newest.path.write_bytes(whole)
        lock.pin(forecast)
        assert _entry(forecast)["location"]["commit"] == newest.commit != first.commit

    def test_of_another_branch_is_no_reason_to_stop(self, host):
        repository = _upstream(host, 4.0)
        first = snapshot.make(repository, made_at=DATES[0]).snapshot
        _git(repository, "checkout", "--quiet", "-b", "side")
        _newer(repository, 9.0, "side")
        _cut_short(snapshot.make(repository, made_at=DATES[1]).snapshot.path)
        _git(repository, "checkout", "--quiet", "main")
        forecast = _forecast(host / "forecast", {"acme/rates": {"rev": "main"}})
        lock.pin(forecast)
        assert _entry(forecast)["location"]["commit"] == first.commit

    def test_is_no_reason_to_clone(self, host):
        repository = _upstream(host, 4.0)
        _cut_short(snapshot.make(repository, made_at=DATES[0]).snapshot.path)
        forecast = _forecast(host / "forecast", {"acme/rates": {}})
        (event,) = [e for e in lock.pin(forecast).events if e.status == "no_snapshot"]
        assert "cannot be read" in event.detail and not [e for e in lock.pin(forecast).events if e.status == "fetched"]

    def test_is_said_by_a_read_outside_a_pipeline(self, host, monkeypatch):
        _cut_short(snapshot.make(_upstream(host, 4.0), made_at=DATES[0]).snapshot.path)
        monkeypatch.chdir(host)
        with pytest.raises(AssetNotPinnedError, match="cannot be read"):
            data.load("acme/rates:treasury")

    def test_may_hold_a_kept_asset_and_is_not_called_the_newest(self, two):
        old = snapshot.make(two, made_at=DATES[0]).snapshot
        _write(two / "n.txt", "1")
        _commit(two, "v1")
        snapshot.make(two, made_at=DATES[1])
        _cut_short(old.path)
        store = default_store()
        _, why = snapshot.newest_holder(snapshot.history(two, store), store, "c", "acme/two")
        assert isinstance(why, snapshot.CannotTell) and "may hold it" in why and "the newest" not in why


class TestResultsPins:
    @pytest.fixture
    def shown(self, tmp_path) -> Path:
        """`acme/shown`, whose claim reads a data file; and `reader`, which depends on its results by path."""
        folder = tmp_path.resolve() / "shown"
        claim = {"name": "Fit", "body": "The slope is [b](#beta).", "data_path": "./out/fit.toml"}
        _write(folder / "chartbook.toml", tomli_w.dumps({"project": {"id": "acme/shown"}, "claims": {"fit": claim}}))
        _write(folder / "out" / "fit.toml", "[beta]\nvalue = 0.42\n")
        _git(folder, "init", "--quiet", "-b", "main")
        _commit(folder)
        return folder

    def _reader(self, shown: Path) -> Path:
        folder = shown.parent / "reader"
        _write(folder / "chartbook.toml", '[project]\nid = "acme/reader"\n\n[dependencies]\n"acme/shown" = { path = "../shown", mode = "results" }\n')
        return folder

    def test_a_plain_pin_keeps_one_whose_file_is_no_longer_there(self, shown):
        reader = self._reader(shown)
        lock.pin(reader)
        pinned = lock.read_lock(reader).assets["acme/shown:claim/fit"]["content_hash"]
        assert pinned
        _git(shown, "rm", "--quiet", "--cached", "out/fit.toml")
        _write(shown / ".gitignore", "out/\n")
        _commit(shown, "Built, not committed")
        lock.pin(reader)
        assert lock.read_lock(reader).assets["acme/shown:claim/fit"].get("content_hash") == pinned

    def test_a_plain_pin_takes_nothing_the_pinned_commit_does_not_have(self, shown):
        reader = self._reader(shown)
        lock.pin(reader)
        before = (reader / "chartbook.lock").read_bytes()
        text = (shown / "chartbook.toml").read_text(encoding="utf-8")
        _write(shown / "chartbook.toml", text + '\n[claims.added]\nname = "Added"\nbody = "It is [n](#n)."\ndata = { n = 3 }\n')
        _commit(shown, "One more claim")
        said = [e.detail for e in lock.pin(reader).events if e.status == "passed_over"]
        assert (reader / "chartbook.lock").read_bytes() == before
        assert said and "claim/added" in said[0] and "--update" in said[0]
        lock.update(reader)
        assert "acme/shown:claim/added" in lock.read_lock(reader).assets


@pytest.mark.parametrize(
    "change",
    [
        lambda inputs: inputs["dependencies"][0].pop("location"),
        lambda inputs: inputs["dependencies"][0]["location"].update(first_commit=3),
        lambda inputs: inputs["records"][0].update(ref={}),
        lambda inputs: inputs["records"][0]["ref"].update(kind=["dataframe"]),
    ],
)
def test_a_lockfile_of_another_shape_is_said_to_be(two, tmp_path, change):
    snapshot.make(two)
    report = _forecast(tmp_path.resolve() / "report", {"acme/two": {}})
    lock.pin(report)
    path = report / "chartbook.lock"
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document["inputs"])
    path.write_text(json.dumps(document), encoding="utf-8", newline="\n")
    with pytest.raises(lock.LockError, match="not one ChartBook wrote"):
        lock.read_lock(report)
