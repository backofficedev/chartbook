"""`chartbook store export` and `store import`: one pipeline's snapshots, sent to someone else and taken in."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import lock, sharing, snapshot
from chartbook.cli import main
from chartbook.store import FolderStore


def _git(directory, *arguments):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments], cwd=directory, check=True, capture_output=True)


def _commit(directory, message="work"):
    _git(directory, "add", "-A")
    _git(directory, "commit", "-qm", message)


@pytest.fixture
def two_snapshots(tmp_path, monkeypatch):
    """acme/rates with two snapshots in this machine's store: the second adds a year to a folder and changes a file.

    The second is kept as the store chooses: as an increment on the first,
    which has the year they share.
    """
    return _two(tmp_path, monkeypatch)


@pytest.fixture
def two_complete(tmp_path, monkeypatch):
    """The same two, the second made complete: for what is of a pipeline's folder under ``snapshots/``, copied by hand or exported, where each snapshot's folder holds every file of it."""
    return _two(tmp_path, monkeypatch, complete=True)


def _two(tmp_path, monkeypatch, complete: bool = False):
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path.resolve() / "mine"))
    rates = tmp_path.resolve() / "rates"
    (rates / "_data" / "years").mkdir(parents=True)
    (rates / "_data" / "years" / "2025.txt").write_bytes(b"2025")
    (rates / "_data" / "latest.txt").write_bytes(b"one")
    (rates / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "acme/rates"}, "dataframes": {
        "years": {"path": "./_data/years", "docs": "d"}, "latest": {"path": "./_data/latest.txt", "docs": "d"},
    }}), encoding="utf-8")
    (rates / ".gitignore").write_text("_data/\n", encoding="utf-8")
    _git(rates, "init", "-q", "-b", "main")
    _commit(rates)
    first = snapshot.make(rates, made_at="2026-10-01T10:00:00.000000Z").snapshot
    (rates / "_data" / "years" / "2026.txt").write_bytes(b"2026")
    (rates / "_data" / "latest.txt").write_bytes(b"two")
    second = snapshot.make(rates, made_at="2026-10-02T10:00:00.000000Z", complete=complete).snapshot
    assert (FolderStore(tmp_path.resolve() / "mine").builds_on(second.path) is None) is complete
    return FolderStore(tmp_path.resolve() / "mine"), first, second, rates


def _files(folder: Path) -> list:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


class TestExport:
    @pytest.mark.parametrize("before", [None, [], ["README.txt"]], ids=["no folder", "an empty one", "one with a file"])
    def test_one_that_is_refused_whole_leaves_no_folder_of_its_own(self, two_complete, tmp_path, before):
        store, first, second, rates = two_complete
        for file in store.pipeline_path("acme/rates").rglob("latest.txt"):
            file.chmod(0o600)
            file.unlink()
        to = tmp_path / "sent" / "deep"
        if before is not None:
            to.mkdir(parents=True)
            for name in before:
                (to / name).write_text("mine", encoding="utf-8")
        done = sharing.export(store, "acme/rates", to)
        assert done.copied == [] and len(done.refused) == 2
        assert (tmp_path / "sent").exists() == (before is not None)
        assert before is None or [file.name for file in to.iterdir()] == before

    def test_every_snapshot_each_complete(self, two_complete, tmp_path):
        store, first, second, rates = two_complete
        done = sharing.export(store, "acme/rates", tmp_path / "out")
        assert len(done.copied) == 2 and done.refused == []
        sent = tmp_path / "out" / "snapshots" / "acme+rates"
        assert _files(sent) == _files(store.pipeline_path("acme/rates"))  # laid out as the store keeps it
        # The year both snapshots have is in each one's folder
        assert len([name for name in _files(sent) if name.endswith("_data/years/2025.txt")]) == 2

    def test_the_newest_alone_is_a_complete_snapshot(self, two_snapshots, tmp_path):
        store, first, second, rates = two_snapshots
        sharing.export(store, "acme/rates", tmp_path / "out", "latest")
        (folder,) = (p for p in (tmp_path / "out" / "snapshots" / "acme+rates").iterdir() if p.is_dir())  # beside its README.txt
        assert folder.name == "2026-10-02T100000Z_" + second.commit[:12]
        assert {"_data/years/2025.txt", "_data/years/2026.txt", "_data/latest.txt"} <= set(_files(folder))

    def test_one_asked_for(self, two_snapshots, tmp_path):
        store, first, second, rates = two_snapshots
        done = sharing.export(store, "acme/rates", tmp_path / "out", [f"{first.commit[:7]}@{first.made_at}"])
        assert done.copied == [("acme/rates", first.commit, first.made_at)]
        both = sharing.export(store, "acme/rates", tmp_path / "both", [first.commit[:7]])
        assert len(both.copied) == 2  # two snapshots of one commit: new data, no new code
        with pytest.raises(sharing.SharingError, match="no snapshot of acme/rates at 0000000"):
            sharing.export(store, "acme/rates", tmp_path / "out2", ["0000000"])

    def test_one_whose_newest_record_cannot_be_read_sends_no_older_one_in_its_place(self, two_snapshots, tmp_path):
        store, first, second, rates = two_snapshots
        Path(second.path).write_bytes(b"")  # a sync is still bringing it
        with pytest.raises(sharing.SharingError, match="cannot be read.*an older one is not read in its place.*Nothing was exported"):
            sharing.export(store, "acme/rates", tmp_path / "out", "latest")
        with pytest.raises(sharing.SharingError, match="cannot be read, so nothing was exported"):
            sharing.export(store, "acme/rates", tmp_path / "out")
        assert not (tmp_path / "out").exists()
        # The one asked for by name is there, and is sent
        assert len(sharing.export(store, "acme/rates", tmp_path / "out", [f"{first.commit[:7]}@{first.made_at}"]).copied) == 1

    def test_a_pipeline_the_store_has_none_of(self, two_snapshots, tmp_path):
        store, *_ = two_snapshots
        with pytest.raises(sharing.SharingError, match="no snapshot of acme/other"):
            sharing.export(store, "acme/other", tmp_path / "out")


class TestImport:
    def test_a_collaborator_takes_it_in_and_pins_it_by_its_id(self, two_snapshots, tmp_path, monkeypatch):
        store, first, second, rates = two_snapshots
        sharing.export(store, "acme/rates", tmp_path / "out")
        theirs = FolderStore(tmp_path.resolve() / "theirs")
        done = sharing.import_snapshots(theirs, tmp_path / "out")
        assert len(done.copied) == 2 and done.size_bytes > 0
        assert theirs.verify() == []
        found = snapshot.readable_snapshots(theirs)[0]
        assert [(t.commit, t.made_at) for t in found] == [(first.commit, first.made_at), (second.commit, second.made_at)]
        # Their own pipeline pins it by its ID, from their store, with no folder of it
        monkeypatch.setenv("CHARTBOOK_STORE", str(theirs.root))
        forecast = tmp_path.resolve() / "forecast"
        forecast.mkdir()
        (forecast / "chartbook.toml").write_text(tomli_w.dumps({"project": {"id": "bob/forecast"}, "dependencies": {"acme/rates": {}}}), encoding="utf-8")
        report = lock.pin(forecast, theirs)
        assert report.problems == []
        (entry,) = lock.read_lock(forecast).dependencies
        assert entry["location"]["commit"] == second.commit and entry["pinned_from"] == "acme/rates"

    def test_one_pipelines_folder_brings_the_increments_that_are_beside_it(self, two_snapshots, tmp_path):
        store, first, second, rates = two_snapshots
        for n, folder in enumerate((store.pipeline_path("acme/rates"), store.pipeline_path("acme/rates").parent)):
            done = sharing.import_snapshots(FolderStore(tmp_path / f"theirs{n}"), folder)
            assert [moment[2] for moment in done.copied] == [first.made_at, second.made_at] and done.refused == []

    def test_a_snapshot_the_store_has_is_not_copied_again_and_a_new_one_is_written_complete(self, two_complete, tmp_path):
        store, first, second, rates = two_complete
        sharing.export(store, "acme/rates", tmp_path / "old", [f"{first.commit}@{first.made_at}"])
        theirs = FolderStore(tmp_path.resolve() / "theirs")
        sharing.import_snapshots(theirs, tmp_path / "old")
        older = theirs.pipeline_path("acme/rates") / ("2026-10-01T100000Z_" + first.commit[:12])
        before = {name: (older / name).stat().st_mtime_ns for name in _files(older)}
        sharing.export(store, "acme/rates", tmp_path / "new")
        done = sharing.import_snapshots(theirs, tmp_path / "new")
        assert done.there == [("acme/rates", first.commit, first.made_at)] and len(done.copied) == 1
        assert {name: (older / name).stat().st_mtime_ns for name in _files(older)} == before  # left as it was
        # Every file of it, the year the store had already among them
        newer = theirs.pipeline_path("acme/rates") / ("2026-10-02T100000Z_" + second.commit[:12])
        assert _files(newer) == [
            "_chartbook/index.json", "_chartbook/snapshot.json", "_data/latest.txt", "_data/years/2025.txt",
            "_data/years/2026.txt", "chartbook.toml",
        ]
        assert theirs.verify() == []

    def test_a_folder_copied_by_hand_and_a_file_not_what_its_record_says(self, two_complete, tmp_path):
        store, first, second, rates = two_complete
        sent = tmp_path / "acme+rates"
        shutil.copytree(store.pipeline_path("acme/rates"), sent)
        changed = next(sent.rglob("2026.txt"))
        changed.chmod(0o644)
        changed.write_bytes(b"XXXX")  # the same size, other bytes
        theirs = FolderStore(tmp_path.resolve() / "theirs")
        done = sharing.import_snapshots(theirs, sent)
        assert done.copied == [("acme/rates", first.commit, first.made_at)]
        ((what, why),) = done.refused
        assert second.commit[:7] in what and "2026.txt is not what its record says" in why
        assert theirs.verify() == [] and len(snapshot.readable_snapshots(theirs)[0]) == 1

    @pytest.mark.skipif(__import__("os").name == "nt", reason="a symlink needs a right on Windows")
    def test_a_link_in_a_folder_sent_is_never_followed(self, two_snapshots, tmp_path):
        """A folder someone sends may hold a link to a file of the receiver's machine, with the hash of it in its record."""
        store, first, second, rates = two_snapshots
        sent = tmp_path / "acme+rates"
        shutil.copytree(store.pipeline_path("acme/rates"), sent)
        mine = tmp_path / "mine.txt"
        mine.write_bytes(b"2025")  # the bytes its record says, on the receiver's disk
        for planted in list(sent.rglob("2025.txt")):  # in each snapshot's folder: each holds every file of it
            planted.chmod(0o644)
            planted.unlink()
            planted.symlink_to(mine)
        theirs = FolderStore(tmp_path.resolve() / "theirs")
        done = sharing.import_snapshots(theirs, sent)
        assert done.copied == [] and all("is a link, or leads out of the folder" in why for _, why in done.refused)

    def test_a_record_written_to_mislead_is_refused_and_the_rest_go(self, two_complete, tmp_path):
        import json

        store, first, second, rates = two_complete
        sent = tmp_path / "acme+rates"
        shutil.copytree(store.pipeline_path("acme/rates"), sent)
        (newer,) = [p for p in sent.iterdir() if p.name.startswith("2026-10-02")]
        record = newer / "_chartbook" / "snapshot.json"
        record.chmod(0o644)
        document = json.loads(record.read_text(encoding="utf-8"))
        document["made_at"] = "not a time"
        record.write_text(json.dumps(document), encoding="utf-8")
        theirs = FolderStore(tmp_path.resolve() / "theirs")
        done = sharing.import_snapshots(theirs, sent)
        assert done.copied == [("acme/rates", first.commit, first.made_at)] and len(done.refused) == 1

    def test_a_snapshot_of_another_pipeline_in_its_folder_is_refused(self, two_complete, tmp_path):
        import json

        store, first, second, rates = two_complete
        sent = tmp_path / "acme+rates"
        shutil.copytree(store.pipeline_path("acme/rates"), sent)
        for record in sent.glob("*/_chartbook/snapshot.json"):
            record.chmod(0o644)
            document = json.loads(record.read_text(encoding="utf-8"))
            document["root"] = "bob/forecast"  # to land in the receiver's own pipeline
            record.write_text(json.dumps(document), encoding="utf-8")
        theirs = FolderStore(tmp_path.resolve() / "theirs")
        done = sharing.import_snapshots(theirs, sent)
        assert done.copied == [] and len(done.refused) == 2
        assert not theirs.pipeline_path("bob/forecast").exists()

    def test_not_from_inside_the_store(self, two_snapshots):
        store, *_ = two_snapshots
        with pytest.raises(sharing.SharingError, match="in the store it would be imported into"):
            sharing.import_snapshots(store, store.pipeline_path("acme/rates"))


class TestTheCommands:
    def test_export_works_in_the_store_that_holds_the_pipeline(self, two_complete, tmp_path, monkeypatch):
        """With several stores in the catalog, export needs no --store while one store holds the pipeline."""
        from chartbook import config

        store, first, second, rates = two_complete  # complete: each is then marked as one a pin made, which is never an increment
        monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
        other = tmp_path / "other"
        other.mkdir()
        (home / "catalog.toml").write_text(tomli_w.dumps({"project": {"name": "Catalog"}, "stores": {
            "other": {"url": str(other)}, "mine": {"url": str(store.root)},
        }}), encoding="utf-8")
        said = CliRunner().invoke(main, ["store", "export", "acme/rates", "--latest", "--to", str(tmp_path / "out")])
        assert said.exit_code == 0, said.output
        assert "Exported 1 snapshot from mine, " in said.output
        # Nobody holds it: the old advice, with where it looked
        said = CliRunner().invoke(main, ["store", "export", "acme/none", "--to", str(tmp_path / "out2")])
        assert said.exit_code != 0 and "No store holds a snapshot of acme/none (looked in other, mine)" in said.output, said.output
        # A copy a pin made from a clone is not one the owner made, and export writes only those: it does not count
        shutil.copytree(store.root, other, dirs_exist_ok=True)
        records = list(other.glob("snapshots/*/*/_chartbook/snapshot.json"))
        assert len(records) == 2
        for record in records:
            record.chmod(0o644)
            document = json.loads(record.read_text(encoding="utf-8"))
            document["made_by"] = "pin"
            record.write_text(json.dumps(document), encoding="utf-8")
        said = CliRunner().invoke(main, ["store", "export", "acme/rates", "--latest", "--to", str(tmp_path / "out-pins")])
        assert said.exit_code == 0 and "Exported 1 snapshot from mine, " in said.output, said.output
        # Both hold it: say which, and ask
        for record in records:
            document = json.loads(record.read_text(encoding="utf-8"))
            document["made_by"] = "snapshot"
            record.write_text(json.dumps(document), encoding="utf-8")
        said = CliRunner().invoke(main, ["store", "export", "acme/rates", "--to", str(tmp_path / "out3")])
        assert said.exit_code != 0 and "acme/rates has snapshots in stores other, mine" in said.output, said.output
        said = CliRunner().invoke(main, ["store", "export", "acme/rates", "--latest", "--store", "mine", "--to", str(tmp_path / "out3")])
        assert said.exit_code == 0, said.output

    def test_export_then_import(self, two_snapshots, tmp_path, monkeypatch):
        store, first, second, rates = two_snapshots
        said = CliRunner().invoke(main, ["store", "export", "acme/rates", "--latest", "--to", str(tmp_path / "out")])
        assert said.exit_code == 0, said.output
        assert "Exported 1 snapshot" in said.output and "store import" in said.output
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path.resolve() / "theirs"))
        said = CliRunner().invoke(main, ["store", "import", str(tmp_path / "out")])
        assert said.exit_code == 0, said.output
        assert "Imported 1 snapshot" in said.output
        again = CliRunner().invoke(main, ["store", "import", str(tmp_path / "out")])
        assert again.exit_code == 0 and "Nothing new: 1 snapshot was there already." in again.output

    def test_an_export_that_holds_an_increment_says_to_send_the_whole_of_it(self, two_snapshots, tmp_path, monkeypatch):
        """An increment's files are in two folders of the export, `snapshots/` and `increments/`: `snapshots/` alone, sent, would be the complete ones without it."""
        store, first, second, rates = two_snapshots
        out = (tmp_path / "out").resolve()
        said = CliRunner().invoke(main, ["store", "export", "acme/rates", "--to", str(out)])
        assert said.exit_code == 0, said.output
        assert said.output.splitlines()[-3:] == [f"Send this folder: {out}", "To take it in, where it arrives:", f"  chartbook store import {out.name}"]
        assert (out / "increments" / "acme+rates").is_dir() and (out / "snapshots" / "acme+rates").is_dir()
        # Taken in as it is told to be sent, both are there, the increment on the complete one as it was
        theirs = tmp_path.resolve() / "theirs"
        monkeypatch.setenv("CHARTBOOK_STORE", str(theirs))
        taken = CliRunner().invoke(main, ["store", "import", str(out)])
        assert taken.exit_code == 0 and "Imported 2 snapshots" in taken.output, taken.output
        assert FolderStore(theirs).verify() == []
        assert [(record.made_at, record.increment) for record in FolderStore(theirs).records()] == [(first.made_at, False), (second.made_at, True)]
        # The newest alone is written complete, and the folder of complete snapshots is then all there is to send
        monkeypatch.setenv("CHARTBOOK_STORE", str(store.root))
        latest = (tmp_path / "latest").resolve()
        said = CliRunner().invoke(main, ["store", "export", "acme/rates", "--latest", "--to", str(latest)])
        assert said.exit_code == 0 and said.output.splitlines()[-1] == "  chartbook store import snapshots" and f"Send this folder: {latest / 'snapshots'}\n" in said.output
        assert not (latest / "increments").exists()
