"""Who uses a store, who owns it, and one `chartbook store gc` over all of them: docs_src/design/store-owners-and-gc.md."""

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import config, lock, snapshot
from chartbook import store as store_module
from chartbook._say import near
from chartbook.cli import main
from chartbook.missing import _quoted
from chartbook.store import FolderStore, Root, StoreError, root_name
from tests.fixtures import PERSON, remove_tree
from tests.test_dependencies_by_id import _commit, _forecast, _rates
from tests.test_model_versions import _git
from tests.test_several_stores import configure

SAM = "sam@example.edu"
DATES = ["2026-01-01T00:00:00.000000Z", "2026-02-01T00:00:00.000000Z", "2026-03-01T00:00:00.000000Z"]


def _as(monkeypatch, tmp_path, person: str) -> None:
    """From here on the user is *person*, as git says; "" for one git does not know."""
    settings = tmp_path / f"gitconfig-{person or 'none'}"
    settings.write_text(f"[user]\n\temail = {person}\n" if person else "", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


def _say(*arguments, answer: str = "", code: int = 0) -> str:
    """What a command prints, stderr with it."""
    result = CliRunner().invoke(main, ["store", *arguments], input=answer)
    assert result.exit_code == code, result.output + repr(result.exception)
    return result.output


def _held(store) -> set:
    return {taken.made_at for taken in snapshot.all_snapshots(store)}


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """Two stores, both this user's, in one catalog; `personal` holds three snapshots of acme/rates, all old."""
    tmp_path = tmp_path.resolve()
    monkeypatch.chdir(tmp_path)
    personal, course = FolderStore(tmp_path / "personal"), FolderStore(tmp_path / "course")
    rates = tmp_path / "rates"
    for at, made_at in enumerate(DATES):
        _rates(rates, 4.0 + at)
        (rates / "notes.txt").write_text(f"{at}\n", encoding="utf-8", newline="\n")  # as git keeps it, whatever its settings are later
        if at == 0:
            _git(rates, "init", "--quiet", "-b", "main")
            (rates / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
        _commit(rates, f"v{at}")
        snapshot.make(rates, store=personal, made_at=made_at, complete=True)
    course._check_layout(create=True)
    configure(tmp_path, monkeypatch, {"personal": {"url": str(personal)}, "course": {"url": str(course)}})
    return personal, course


def _use(store, taken, project="course/hw2", person=PERSON, last_used=None, at="/hw2/chartbook.lock"):
    """Leave a note in *store* that a project uses the snapshot *taken*."""
    store.add_root(
        at, taken.hashes(), [(taken.pipeline, taken.commit, taken.made_at)], machine="its-computer",
        project=project, person=person, last_used=last_used,
    )


class TestNotes:
    def test_a_pin_says_who_which_project_and_when_and_no_folder(self, stores, tmp_path):
        personal, _ = stores
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})
        assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)]).exit_code == 0
        (note,) = (personal.root / "_chartbook" / "roots").glob("*.json")
        said = json.loads(note.read_text(encoding="utf-8"))
        assert (said["person"], said["project"], said["last_used"]) == (PERSON, "acme/forecast", store_module.today())
        assert [entry["made_at"] for entry in said["snapshots"]] == [DATES[-1]]
        text = note.read_text(encoding="utf-8")
        assert "forecast" in text and str(tmp_path) not in text and "lockfile" not in said and "machine" not in said

    def test_the_day_is_written_once_a_day(self, stores, tmp_path, monkeypatch):
        personal, _ = stores
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})
        CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)])
        path = forecast / lock.LOCK_FILE
        assert lock.note_this_machine(path, lock.read_lock(path), personal) == (False, "")
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        monkeypatch.setattr("chartbook.store.today", lambda: tomorrow)
        assert lock.note_this_machine(path, lock.read_lock(path), personal) == (True, "")
        assert lock.note_this_machine(path, lock.read_lock(path), personal) == (False, "")
        assert [root.last_used for root in personal.roots()] == [tomorrow]

    def test_two_clones_keep_a_note_each(self, stores, tmp_path):
        personal, _ = stores
        for name in ("one", "two"):
            forecast = _forecast(tmp_path / name, {"acme/rates": {}})
            CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)])
        assert len(personal.roots()) == 2

    def test_projects_checked_out_at_one_path_under_ci_keep_a_note_each(self, stores, tmp_path, monkeypatch):
        """`/app` in every container: with no computer's name to go by, the second replaced the first's note."""
        import shutil

        personal, _ = stores
        monkeypatch.setenv("CI", "true")
        monkeypatch.delenv("CHARTBOOK_MACHINE_ID", raising=False)
        for project in ("acme/forecast", "acme/other", "acme/other"):
            shutil.rmtree(tmp_path / "app", ignore_errors=True)
            app = _forecast(tmp_path / "app", {"acme/rates": {}})
            manifest = app / "chartbook.toml"
            manifest.write_text(manifest.read_text(encoding="utf-8").replace("acme/forecast", project), encoding="utf-8")
            assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(app)]).exit_code == 0
        assert [root.project for root in personal.roots()] == ["acme/forecast", "acme/other"]

    def test_someone_git_does_not_know_is_named_by_their_login(self, stores, tmp_path, monkeypatch):
        _as(monkeypatch, tmp_path, "")
        monkeypatch.setattr("getpass.getuser", lambda: "maya")
        assert config.get_person() == ""
        assert config.get_person_said().startswith("maya on ")

    @pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "geteuid") or os.geteuid() == 0, reason="folder permissions")
    def test_a_store_that_may_only_be_read_is_one_line(self, stores, tmp_path):
        personal, _ = stores
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})
        roots = personal.root / "_chartbook" / "roots"
        roots.mkdir(parents=True, exist_ok=True)
        roots.chmod(0o555)
        try:
            result = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)])
        finally:
            roots.chmod(0o755)
        assert result.exit_code == 0, result.output
        assert "personal is read-only for you, so its owner cannot see that acme/forecast uses it, and `chartbook store gc` there could clear what you are pinned to.\nAsk the owner to keep acme/rates at " in result.output

    def test_a_note_held_open_for_a_moment_is_not_said_to_be_read_only(self, stores, tmp_path, monkeypatch):
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})

        def held(path, text):
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr("chartbook.store._write_whole", held)
        result = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)])
        assert "read-only for you" not in result.output and "Permission denied" in result.output

    def test_so_is_one_the_catalog_says_is_read_only(self, stores, tmp_path, monkeypatch):
        personal, course = stores
        configure(tmp_path, monkeypatch, {"course": {"url": str(course)}, "personal": {"url": str(personal), "read_only": True}})
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})
        result = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)])
        assert result.exit_code == 0 and personal.roots() == []
        assert result.output.count("personal is read-only for you, so its owner cannot see that acme/forecast uses it, and `chartbook store gc` there could clear what you are pinned to.\nAsk the owner to keep acme/rates at ") == 1
        with open(forecast / "chartbook.toml", "a", encoding="utf-8") as manifest:
            manifest.write('\n[scripts]\nbuild = "echo built"\n')
        result = CliRunner().invoke(main, ["run", "--project-dir", str(forecast)])
        assert result.exit_code == 0 and "read-only for you" not in result.output, "asked once, and not at each run"
        # Another snapshot is another thing to ask for
        _git(tmp_path / "rates", "commit", "-q", "--allow-empty", "-m", "later")
        snapshot.make(tmp_path / "rates", store=personal)
        later = _git(tmp_path / "rates", "rev-parse", "HEAD")
        result = CliRunner().invoke(main, ["lock", "inputs", "--update", "--project-dir", str(forecast)])
        assert f"acme/rates at {later[:7]}" in " ".join(result.output.split()), result.output


class TestOwners:
    def test_a_store_belongs_to_whoever_makes_it(self, stores):
        assert [store.owner() for store in stores] == [PERSON, PERSON]

    def test_own_takes_one_and_says_whose_it_was(self, stores, tmp_path, monkeypatch):
        _, course = stores
        _as(monkeypatch, tmp_path, SAM)
        assert _say("own", "course") == f"course is yours now ({SAM}). It was {PERSON}'s.\n"
        assert course.owner() == SAM and course.layout() == "chartbook/store/v3"
        assert _say("own", "course") == f"course is yours already ({SAM}).\n"

    def test_own_needs_a_store_that_is_there_and_an_email(self, stores, tmp_path, monkeypatch):
        assert "personal, course" in _say("own", code=2)
        assert "No store is named 'nothing'." in _say("own", "nothing", code=1)
        _as(monkeypatch, tmp_path, "")
        assert "git config --global user.email" in _say("own", "course", code=1)

    def test_own_of_a_store_that_may_only_be_read_names_its_file_and_not_a_temporary_one(self, stores, tmp_path, monkeypatch):
        def refused(source, target):
            raise PermissionError(13, "Permission denied", str(source))

        monkeypatch.setattr("chartbook.store.replace_when_let", refused)
        _as(monkeypatch, tmp_path, SAM)
        said = _say("own", "course", code=1)
        assert "store.json: Permission denied. Its owner is as it was." in " ".join(said.split()) and ".tmp" not in said, said

    def test_info_says_whose_each_is(self, stores, tmp_path):
        _, course = stores
        course.set_owner(SAM)
        said = _say("info")
        lines = said.splitlines()
        assert any(line.startswith("personal ") and line.endswith("   yours") for line in lines), said
        assert any(line.startswith("course ") and line.endswith(f"   {SAM}'s") for line in lines), said

    def test_what_is_exported_to_send_names_no_one(self, stores, tmp_path):
        _say("export", "acme/rates", "--to", str(tmp_path / "sent"))
        assert FolderStore(tmp_path / "sent").owner() == "" and PERSON not in (tmp_path / "sent" / "store.json").read_text(encoding="utf-8")

    def test_a_read_takes_no_store_whose_store_json_has_not_arrived(self, stores, tmp_path, monkeypatch):
        """It made one, naming the reader, and gc then moved what a note yet to arrive keeps."""
        personal, _ = stores
        (personal.root / "store.json").unlink()
        _as(monkeypatch, tmp_path, SAM)
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})
        assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)]).exit_code == 0
        assert not (personal.root / "store.json").exists() and [root.person for root in personal.roots()] == [SAM]
        assert "a sync may still be bringing" in _say("gc", "--yes", code=1)
        assert "a sync may still be bringing" in _say("own", "personal", code=1)
        _rates(tmp_path / "rates", 9.0)
        snapshot.make(tmp_path / "rates", store=FolderStore(personal.root), made_at="2026-04-01T00:00:00.000000Z", complete=True)
        assert not (personal.root / "store.json").exists() and len(_held(personal)) == 4

    def test_a_store_of_which_only_a_pipelines_folder_has_come_is_not_made_anew(self, tmp_path):
        store = FolderStore(tmp_path / "coming")
        (store.root / "snapshots" / "acme+rates").mkdir(parents=True)
        store._check_layout(create=True)
        assert not (store.root / "store.json").exists()

    def test_a_folder_that_only_has_the_name_of_one_of_a_stores_is_made_a_store(self, stores, tmp_path, monkeypatch):
        (tmp_path / "work" / "snapshots").mkdir(parents=True)
        snapshot.make(tmp_path / "rates", store=FolderStore(tmp_path / "work"), complete=True)
        assert FolderStore(tmp_path / "work").owner() == PERSON

    @pytest.mark.usefixtures("a_person_types")
    def test_a_store_of_0_5_is_given_back_the_store_json_of_0_5(self, stores):
        """Told to write this version's, `store migrate` then put its snapshots aside."""
        from tests.store_of_0_5 import laid_out_as_0_5

        personal, _ = stores
        laid_out_as_0_5(personal.root)
        (personal.root / "store.json").unlink()
        said = _say("own", "personal", code=1)
        assert '{"schema": "chartbook/store/v2"}' in said
        (personal.root / "store.json").write_bytes(b"\xef\xbb\xbf" + b'{"schema": "chartbook/store/v2"}')  # as Notepad may
        _say("migrate", "--store", "personal", answer="y\n")
        assert _held(FolderStore(personal.root)) == set(DATES)

    def test_an_email_is_one_in_any_letter_case(self, stores):
        stores[1].set_owner(PERSON.upper())
        assert "course     yours" in _say("gc", "--dry-run")


class TestOldNotes:
    def _old(self, store, path, machine, taken, host="old-laptop"):
        store.put_root(Root(
            hashes=tuple(taken.hashes()), snapshots=((taken.pipeline, taken.commit, taken.made_at),), labelled=(),
            note=root_name(path, machine), lockfile=str(path), machine=machine, host=host,
        ))

    @pytest.mark.usefixtures("a_person_is_there")
    def test_own_converts_this_computers_and_asks_about_the_others(self, stores, tmp_path):
        personal, _ = stores
        first, second, _ = snapshot.all_snapshots(personal)
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})
        CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)])
        path = forecast / lock.LOCK_FILE
        (note,) = personal.roots()
        personal.remove_note(note.note)
        self._old(personal, path, "a-test-machine", first)
        self._old(personal, "/gone/chartbook.lock", "another", second)
        said = _say("own", "personal", answer="n\n")
        assert "1 old note now names you and your project." in said
        assert "1 old note could not be changed, as its project is not on this computer:" in said
        assert "/gone/chartbook.lock   on old-laptop   keeps 1 snapshot, " in said
        kept = {root.note: root for root in personal.roots()}
        converted = kept[root_name(path, "a-test-machine")]
        assert (converted.person, converted.project, converted.lockfile) == (PERSON, "acme/forecast", "")
        assert {item[-1] for item in converted.snapshots} == {DATES[0], DATES[2]}  # what it kept, and what is used now
        assert len(kept) == 2
        # Asked once more, and a yes takes the other out; no snapshot went
        assert "Removed." in _say("own", "personal", answer="y\n")
        assert [root.old for root in personal.roots()] == [False] and len(_held(personal)) == 3
        assert "old note" not in _say("own", "personal")

    def test_a_converted_note_names_what_the_project_uses_now(self, stores, tmp_path):
        """The project was updated since the old note was written: the new note says both."""
        personal, _ = stores
        first, second, _ = snapshot.all_snapshots(personal)
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {"commit": second.commit}})
        assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)]).exit_code == 0
        for root in personal.roots():
            personal.remove_note(root.note)
        self._old(personal, forecast / lock.LOCK_FILE, "a-test-machine", first)
        _say("own", "personal")
        assert {item[-1] for item in personal.roots()[0].snapshots} == {first.made_at, second.made_at}

    def test_a_syncs_copy_of_one_is_taken_with_it(self, stores, tmp_path):
        personal, _ = stores
        first, second, _ = snapshot.all_snapshots(personal)
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {}})
        CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)])
        path = forecast / lock.LOCK_FILE
        roots = personal.root / "_chartbook" / "roots"
        self._old(personal, path, "a-test-machine", second)
        name = root_name(path, "a-test-machine")
        (roots / name).rename(roots / name.replace(".json", " (1).json"))
        self._old(personal, path, "a-test-machine", first)
        said = _say("own", "personal")
        assert "2 old notes now name you and your project." in said and "Remove" not in said
        (root,) = personal.roots()
        assert {item[-1] for item in root.snapshots} == set(DATES)

    @pytest.mark.usefixtures("a_person_is_there")
    @pytest.mark.parametrize("there", [None, "<<<<<<< HEAD"])
    def test_a_project_that_is_here_is_not_said_to_be_gone(self, stores, tmp_path, there):
        personal, _ = stores
        (tmp_path / "hw").mkdir()
        path = tmp_path / "hw" / lock.LOCK_FILE
        if there is not None:
            path.write_text(there, encoding="utf-8")
        self._old(personal, path, "a-test-machine", snapshot.all_snapshots(personal)[0])
        said = _say("own", "personal")
        if there is None:
            assert "no chartbook.lock in its folder now (another branch, perhaps)" in said and "[y/N]" in said and "It stays" in said
        else:
            assert "1 old note was left as it is" in said and "Run `chartbook run` in the project" in said and "Remove" not in said
        assert [root.old for root in personal.roots()] == [True]

    def test_an_old_note_keeps_its_snapshots_until_then(self, stores):
        personal, _ = stores
        first = snapshot.all_snapshots(personal)[0]
        self._old(personal, "/gone/chartbook.lock", "another", first)
        _say("gc", "--yes")
        assert _held(personal) == {DATES[0], DATES[2]}


class TestForget:
    @pytest.mark.usefixtures("a_person_types")
    def test_a_person_goes_from_every_store_that_is_yours(self, stores):
        personal, course = stores
        first, second, _ = snapshot.all_snapshots(personal)
        _use(personal, first, "acme/curve", SAM)
        _use(course, first, "acme/curve", SAM)
        _use(personal, second, at="/mine/chartbook.lock")
        assert "Nothing was forgotten." in _say("forget", SAM, answer="n\n")
        said = _say("forget", SAM.upper(), answer="y\n")
        assert "Forget these 2 notes? No snapshot is moved now." in said and "keeps 1 snapshot, " in said
        assert [root.person for root in personal.roots()] == [PERSON] and course.roots() == []
        assert len(_held(personal)) == 3

    @pytest.mark.usefixtures("a_person_types")
    def test_one_project_of_theirs(self, stores):
        personal, _ = stores
        first, second, _ = snapshot.all_snapshots(personal)
        _use(personal, first, "course/hw1", SAM, at="/hw1/chartbook.lock")
        _use(personal, second, "course/hw2", SAM)
        _say("forget", SAM, "course/hw1", answer="y\n")
        assert [root.project for root in personal.roots()] == ["course/hw2"]

    def test_not_from_a_store_that_is_someone_elses(self, stores):
        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0], person=SAM)
        course.set_owner(SAM)
        assert f"No note of {SAM} in your stores." in _say("forget", SAM, code=1)
        assert len(course.roots()) == 1


    @pytest.mark.usefixtures("a_person_types")
    def test_what_a_note_keeps_is_counted_in_every_store_and_by_every_pin(self, stores):
        personal, course = stores
        first, second, _ = snapshot.all_snapshots(personal)
        _use(course, first, "course/hw1", SAM, at="/hw1/chartbook.lock")
        assert "keeps 1 snapshot, " in _say("forget", SAM, answer="n\n")
        label = min(second.hashes() - snapshot.all_snapshots(personal)[-1].hashes())
        course.add_root(
            "/hw1/chartbook.lock", [label], [], machine="its-computer", project="course/hw1", person=SAM,
            labelled=[(second.commit, second.made_at, "v1", label)],
        )
        assert "keeps 1 snapshot, " in _say("forget", SAM, answer="n\n")

    @pytest.mark.usefixtures("a_person_types")
    def test_one_that_cannot_go_does_not_stop_the_others(self, stores, monkeypatch):
        personal, course = stores
        for store in stores:
            _use(store, snapshot.all_snapshots(personal)[0], person=SAM)
        remove = FolderStore.remove_note

        def refuses(self, name):
            if self.root == course.root:
                raise PermissionError(13, "Permission denied")
            return remove(self, name)

        monkeypatch.setattr(FolderStore, "remove_note", refuses)
        said = _say("forget", SAM, answer="y\n", code=1)
        assert "1 note forgotten. This one could not be:\n  course, course/hw2: " in said and personal.roots() == []


class TestGc:
    @pytest.mark.usefixtures("a_person_types")
    def test_one_screen_one_question(self, stores):
        personal, _ = stores
        first = snapshot.all_snapshots(personal)[0]
        _use(personal, first)
        said = _say("gc", answer="y\n")
        lines = said.splitlines()
        assert lines[:3] == ["Stores", "  personal   yours", "  course     yours"]
        assert "Kept: 2 snapshots, " in said and "  1  used by a project\n  1  the newest of its pipeline\n" in said
        assert "Can go: 1 snapshot, " in said and "  personal   acme/rates   1 snapshot   " in said
        assert "No project uses this, and its pipeline keeps a newer one." in said
        assert said.count("[y/N]") == 1 and "Move this snapshot to the trash for 30 days?" in said
        assert "Moved 1 snapshot, " in said and "To put it back:\n  chartbook store gc --undo\n" in said
        assert _held(personal) == {DATES[0], DATES[2]}
        assert "Nothing can go." in _say("gc")

    @pytest.mark.usefixtures("a_person_types")
    def test_a_no_moves_nothing_and_neither_does_a_dry_run(self, stores):
        assert "Nothing was moved." in _say("gc", answer="n\n")
        assert "Dry run: nothing was moved." in _say("gc", "--dry-run")
        assert len(_held(stores[0])) == 3

    def test_a_note_in_any_store_keeps_a_snapshot_in_every_store(self, stores):
        """The miss this was built for: a homework's note is in one store, and what it uses is in another."""
        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0])
        _say("gc", "--yes")
        assert DATES[0] in _held(personal)

    def test_someone_elses_note_counts_in_a_store_that_is_not_yours(self, stores):
        personal, course = stores
        course.set_owner(SAM)
        _use(course, snapshot.all_snapshots(personal)[0], person=SAM)
        said = _say("gc", "--yes")
        assert f"  course     {SAM}'s: skipped" in said and DATES[0] in _held(personal)

    def test_a_store_that_is_not_yours_loses_nothing(self, stores):
        personal, _ = stores
        personal.set_owner(SAM)
        assert "Nothing can go." in _say("gc", "--yes")
        assert len(_held(personal)) == 3

    def test_a_store_with_no_owner_loses_nothing_and_says_how_to_take_it(self, stores):
        personal, _ = stores
        (personal.root / "store.json").write_text('{"schema": "chartbook/store/v3"}', encoding="utf-8")
        said = _say("gc", "--yes")
        assert "  personal   no owner: skipped. To make it yours: chartbook store own personal" in said
        assert len(_held(personal)) == 3
        _say("own", "personal")
        assert "Moved 2 snapshots" in _say("gc", "--yes")

    def test_a_copy_in_another_store_is_no_reason_to_remove(self, stores, tmp_path):
        """Both stores hold the snapshot a project uses: both keep it."""
        personal, course = stores
        first = snapshot.all_snapshots(personal)[0]
        import shutil

        shutil.copytree(personal.root / "snapshots", course.root / "snapshots", dirs_exist_ok=True)
        _use(course, first)
        _say("gc", "--yes")
        assert _held(personal) == _held(course) == {DATES[0], DATES[2]}

    def test_a_store_that_cannot_be_reached_stops_it(self, stores):
        personal, course = stores
        course.root.rename(course.root.with_name("away"))
        said = _say("gc", "--yes", code=1)
        assert f"course cannot be reached: {near(course.root)} is not there.\nNothing was moved. Its notes may name snapshots in your other stores." in said
        assert "Nothing was moved." in said and "chartbook store remove course" in said
        assert len(_held(personal)) == 3

    def test_a_note_that_cannot_be_read_in_any_store_stops_it(self, stores):
        personal, course = stores
        roots = course.root / "_chartbook" / "roots"
        roots.mkdir(parents=True, exist_ok=True)
        (roots / f"{'a' * 32}.json").write_text("", encoding="utf-8")
        said = _say("gc", "--yes", code=1)
        assert "the file is empty" in said and "Nothing was moved." in said and len(_held(personal)) == 3

    @pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "geteuid") or os.geteuid() == 0, reason="folder permissions")
    @pytest.mark.parametrize("at", [0, 1])
    def test_so_does_a_notes_folder_that_cannot_be_opened(self, stores, at):
        """It was taken for a store with no notes, and what they kept went."""
        personal, course = stores
        _use(stores[at], snapshot.all_snapshots(personal)[0])
        roots = stores[at].root / "_chartbook" / "roots"
        roots.chmod(0)
        try:
            said = _say("gc", "--yes", code=1)
        finally:
            roots.chmod(0o755)
        assert "Cannot read the notes in" in said and "Nothing was moved." in said and len(_held(personal)) == 3

    def test_so_does_the_empty_folder_a_drive_leaves(self, stores):
        """A mount point with nothing mounted is there and empty: it was said to have no owner, and gc went on."""
        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0])
        _say("gc", "--dry-run")  # this computer has seen a store there
        course.root.rename(course.root.with_name("away"))
        course.root.mkdir()
        said = _say("gc", "--yes", code=1)
        assert f"course cannot be reached: {near(course.root)} has no store in it, and had one." in said and len(_held(personal)) == 3

    @pytest.mark.parametrize("left", [".DS_Store", "desktop.ini", "snapshots/", "all but the notes"])
    def test_so_does_a_store_that_has_not_all_arrived(self, stores, left):
        """Its folder has something in it and no store.json: it was a store with no notes, and gc went on."""
        import shutil

        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0])
        _say("gc", "--dry-run")
        if left == "all but the notes":
            (course.root / "store.json").unlink()
            shutil.rmtree(course.root / "_chartbook")
        else:
            shutil.rmtree(course.root)
            (course.root / left).mkdir(parents=True) if left.endswith("/") else (course.root.mkdir(), (course.root / left).write_text("x"))
        assert "course cannot be reached: " in _say("gc", "--yes", code=1) and len(_held(personal)) == 3

    def test_the_only_store_there_is_may_be_begun_again(self, tmp_path, monkeypatch):
        import shutil

        only = FolderStore(tmp_path / "only")
        only._check_layout(create=True)
        configure(tmp_path, monkeypatch, {"only": {"url": str(only)}})
        _say("gc")
        shutil.rmtree(only.root)
        only.root.mkdir()
        (only.root / ".DS_Store").write_text("x")
        assert "only   nothing in it yet" in _say("gc")

    def test_a_store_the_variable_names_may_be_yet_to_be_made(self, stores, tmp_path, monkeypatch):
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "ci" / "store"))
        assert "default    nothing in it yet" in _say("gc")

    def test_the_settings_store_counts_where_the_variable_names_another(self, stores, tmp_path, monkeypatch):
        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0])
        (tmp_path / "home" / "catalog.toml").unlink()
        (tmp_path / "home" / "settings.toml").write_text(f"[store]\nurl = '{course}'\n", encoding="utf-8")
        monkeypatch.setenv("CHARTBOOK_STORE", str(personal))
        _say("gc", "--yes")
        assert _held(personal) == {DATES[0], DATES[2]}

    def test_and_stops_gc_where_its_drive_is_gone(self, stores, tmp_path, monkeypatch):
        personal, course = stores
        drive = tmp_path / "Volumes" / "disk"
        drive.parent.mkdir()
        (tmp_path / "home" / "catalog.toml").unlink()
        (tmp_path / "home" / "settings.toml").write_text(f"[store]\nurl = '{drive / 'course'}'\n", encoding="utf-8")
        monkeypatch.setenv("CHARTBOOK_STORE", str(personal))
        said = _say("gc", "--yes", code=1)
        assert "is not there" in said and "store remove" not in said and _held(personal) == set(DATES)

    def test_nor_is_it_said_to_be_in_a_catalog_that_lists_none(self, stores, tmp_path, monkeypatch):
        personal, _ = stores
        (tmp_path / "home" / "catalog.toml").write_text("", encoding="utf-8")
        (tmp_path / "home" / "settings.toml").write_text(f"[store]\nurl = '{tmp_path / 'gone' / 'course'}'\n", encoding="utf-8")
        monkeypatch.setenv("CHARTBOOK_STORE", str(personal))
        assert "store remove" not in _say("gc", "--yes", code=1)

    def test_one_whose_move_from_0_5_was_cut_short_stops_it(self, stores):
        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0])
        (course.root / "store.json").unlink()
        (course.root / "_chartbook" / "move-to-v3.jsonl").write_text("", encoding="utf-8")
        said = _say("gc", "--yes", code=1)
        assert "Nothing was moved." in said and "nothing in it yet" not in said and _held(personal) == set(DATES)

    def test_a_note_written_as_the_snapshot_moves_puts_everything_back(self, stores, monkeypatch):
        """gc had read the notes, and a project took up what it was about to move."""
        personal, course = stores
        first = snapshot.all_snapshots(personal)[0]
        remove = snapshot.remove

        def late(store, taken):
            _use(course, first)
            return remove(store, taken)

        monkeypatch.setattr(snapshot, "remove", late)
        said = _say("gc", "--yes", code=1)
        assert "A project began to use acme/rates at" in said and "Run `chartbook store gc` again." in said
        assert _held(personal) == set(DATES) and "Nothing to put back" in _say("gc", "--undo")

    def test_so_does_one_that_takes_up_a_version_by_label_or_a_commit(self, stores, monkeypatch):
        personal, course = stores
        first, second, newest = snapshot.all_snapshots(personal)
        label = min(first.hashes() - newest.hashes())
        remove = snapshot.remove
        late = [
            {"labelled": [(first.commit, first.made_at, "v1", label)]},
            {"commits": [(second.pipeline, second.commit)]},
        ]
        for extra in late:
            def noted(store, taken, extra=extra):
                course.add_root(
                    "/late/chartbook.lock", newest.hashes(), [(newest.pipeline, newest.commit, newest.made_at)], machine="m",
                    project="course/late", person=PERSON, **extra,
                )
                return remove(store, taken)

            monkeypatch.setattr(snapshot, "remove", noted)
            assert "so everything is put back" in _say("gc", "--yes", code=1) and _held(personal) == set(DATES)
            for root in course.roots():
                course.remove_note(root.note)

    def test_a_note_that_only_says_a_new_day_puts_nothing_back(self, stores, monkeypatch):
        personal, course = stores
        first, _, newest = snapshot.all_snapshots(personal)
        noted = lambda day: course.add_root(  # noqa: E731
            "/hw/chartbook.lock", newest.hashes(), [(newest.pipeline, newest.commit, newest.made_at)], machine="m",
            project="course/hw", person=PERSON, commits=[(first.pipeline, first.commit)], last_used=day,
        )
        noted("2026-12-01")
        remove = snapshot.remove
        monkeypatch.setattr(snapshot, "remove", lambda store, taken: (noted("2026-12-02"), remove(store, taken))[1])
        assert "Moved " in _say("gc", "--yes")

    def test_what_could_not_be_put_back_is_said(self, stores, monkeypatch):
        personal, course = stores
        first = snapshot.all_snapshots(personal)[0]
        remove = snapshot.remove
        monkeypatch.setattr(snapshot, "remove", lambda store, taken: (_use(course, first), remove(store, taken))[1])

        def refuses(self, dry_run=False):
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(FolderStore, "undo_trash", refuses)
        said = _say("gc", "--yes", code=1)
        assert "could not all be put back:\n  personal: " in said and "everything is put back" not in said

    @pytest.mark.usefixtures("a_person_types")
    def test_a_drive_that_goes_while_the_question_waits(self, stores, monkeypatch):
        import click

        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0])

        def asked(*args, **kwargs):
            course.root.rename(course.root.with_name("away"))
            return True

        monkeypatch.setattr(click, "confirm", asked)
        assert "course cannot be reached" in _say("gc", code=1) and len(_held(personal)) == 3

    def test_builds_of_a_commit_another_store_has_the_pinned_one_of(self, stores, tmp_path):
        """One stays as a stand-in, should the other store let the pinned one go; not every one."""
        personal, course = stores
        rates = tmp_path / "rates"
        for at in range(4):
            _rates(rates, 10.0 + at)  # newer data, and no commit
            snapshot.make(rates, store=personal, made_at=f"2026-04-0{at + 1}T00:00:00.000000Z", complete=True)
        _rates(rates, 20.0)
        pinned = snapshot.make(rates, store=course, made_at="2026-03-20T00:00:00.000000Z", complete=True).snapshot
        _use(course, pinned)
        _say("gc", "--yes")
        assert _held(personal) == {"2026-04-04T00:00:00.000000Z"} and pinned.made_at in _held(course)

    def test_a_new_empty_folder_does_not(self, stores, tmp_path, monkeypatch):
        personal, _ = stores
        (tmp_path / "new").mkdir()
        configure(tmp_path, monkeypatch, {"personal": {"url": str(personal)}, "new": {"url": str(tmp_path / "new")}})
        said = _say("gc", "--yes")
        assert "  new        nothing in it yet" in said and "Moved 2 snapshots" in said

    def test_so_does_a_first_store_whose_drive_was_never_seen(self, stores, tmp_path, monkeypatch):
        personal, _ = stores
        away = tmp_path / "Volumes" / "disk" / "course"
        configure(tmp_path, monkeypatch, {"course": {"url": str(away)}, "personal": {"url": str(personal)}})
        assert f"course cannot be reached: {near(away)} is not there." in _say("gc", "--yes", code=1)
        assert len(_held(personal)) == 3

    def test_the_catalogs_notes_count_where_the_variable_names_one_store(self, stores, monkeypatch):
        personal, course = stores
        _use(course, snapshot.all_snapshots(personal)[0], person=SAM)
        monkeypatch.setenv("CHARTBOOK_STORE", str(personal))
        said = _say("gc", "--yes")
        assert "  default   yours\n  course    only its notes are read, as CHARTBOOK_STORE names one store: skipped\n" in said
        assert _held(personal) == {DATES[0], DATES[2]}

    def test_no_email_stops_it(self, stores, tmp_path, monkeypatch):
        _as(monkeypatch, tmp_path, "")
        assert "Git does not know your email" in _say("gc", "--yes", code=1)

    def test_undo_puts_back_the_last_gc_in_every_store(self, stores, tmp_path):
        personal, course = stores
        import shutil

        shutil.copytree(personal.root / "snapshots", course.root / "snapshots", dirs_exist_ok=True)
        said = _say("gc", "--yes")
        assert "Can go: 4 snapshots" in said
        assert _held(personal) == _held(course) == {DATES[2]}
        assert ": 4 snapshots, in personal and course." in _say("gc", "--undo", "--dry-run")
        assert _held(personal) == {DATES[2]}
        _say("gc", "--undo")
        assert _held(personal) == _held(course) == set(DATES)
        assert "Nothing to put back" in _say("gc", "--undo")

    def test_undo_goes_on_without_a_store_that_is_away_and_says_what_is_not_yours(self, stores):
        personal, course = stores
        import shutil

        shutil.copytree(personal.root / "snapshots", course.root / "snapshots", dirs_exist_ok=True)
        _say("gc", "--yes")
        course.set_owner(SAM)
        assert "What it moved from course stays in the trash there: the store is not yours now." in _say("gc", "--undo", "--dry-run")
        course.root.rename(course.root.with_name("away"))
        said = _say("gc", "--undo")
        assert "course cannot be reached, so it is left as it is" in said and "in personal." in said and _held(personal) == set(DATES)

    @pytest.mark.usefixtures("a_person_types")
    def test_undo_and_forget_go_on_without_a_store_that_cannot_be_read(self, stores):
        personal, course = stores
        _use(personal, snapshot.all_snapshots(personal)[-1], person=SAM)
        _say("gc", "--yes")
        (course.root / "store.json").write_text("", encoding="utf-8")
        said = _say("gc", "--undo")
        assert "course is left as it is: " in said and _held(personal) == set(DATES)
        assert "Forgotten." in _say("forget", SAM, answer="y\n")

    def test_undo_puts_back_one_gc_at_a_time(self, stores):
        personal, course = stores
        import shutil

        _say("gc", "--yes")  # moves from personal alone
        shutil.copytree(personal.root / "_chartbook" / "trash", course.root / "x")
        run = next(path for path in (course.root / "x").iterdir())
        shutil.copytree(run / "snapshots", course.root / "snapshots", dirs_exist_ok=True)
        remove_tree(course.root / "x")
        shutil.copytree(personal.root / "snapshots", course.root / "snapshots", dirs_exist_ok=True)
        _say("gc", "--yes")  # and then from course alone
        assert _held(personal) == _held(course) == {DATES[2]}
        _say("gc", "--undo")
        assert _held(personal) == {DATES[2]} and _held(course) == set(DATES)
        _say("gc", "--undo")
        assert _held(personal) == set(DATES)

    @pytest.mark.usefixtures("a_person_types")
    def test_a_project_unused_for_a_year_is_kept_shown_and_let_go_by_forget(self, stores):
        personal, _ = stores
        _use(personal, snapshot.all_snapshots(personal)[0], "course/hw1", SAM, last_used="2020-01-01")
        said = _say("gc", "--yes")
        assert "Not used for a year, still kept: 1 snapshot, " in said
        assert f"  {SAM}   course/hw1   last used 2020-01-01\n  To let it go: chartbook store forget {_quoted(SAM)} course/hw1\n" in said
        assert DATES[0] in _held(personal)
        _say("forget", SAM, "course/hw1", answer="y\n")
        assert "Moved 1 snapshot" in _say("gc", "--yes")

    def test_nothing_is_said_of_one_whose_snapshot_stays_anyway(self, stores):
        personal, _ = stores
        _use(personal, snapshot.all_snapshots(personal)[-1], "course/hw1", SAM, last_used="2020-01-01")
        assert "Not used for a year" not in _say("gc", "--dry-run")

    def test_only_the_project_whose_going_frees_it_is_named(self, stores):
        personal, _ = stores
        first, _, newest = snapshot.all_snapshots(personal)
        _use(personal, first, "course/hw1", SAM, last_used="2020-01-01", at="/hw1/chartbook.lock")
        _use(personal, newest, "course/hw9", SAM, last_used="2020-01-01", at="/hw9/chartbook.lock")
        said = _say("gc", "--dry-run")
        assert "still kept: 1 snapshot, " in said and "course/hw1" in said and "course/hw9" not in said

    def test_what_is_left_alone_is_not_said_to_go_with_a_project(self, stores):
        personal, _ = stores
        newest = snapshot.all_snapshots(personal)[-1]
        _use(personal, newest, "course/hw1", SAM, last_used="2020-01-01")
        remove_tree(next(path for path in newest.path.parent.parent.rglob("*.parquet")).parent)
        said = _say("gc", "--dry-run")
        assert "Left alone: acme/rates in personal. Its snapshot of 2026-03-01 lacks" in said and "Not used for a year" not in said

    def test_keep_lineage_reaches_into_another_store(self, stores, tmp_path):
        personal, course = stores
        forecast = _forecast(tmp_path / "forecast", {"acme/rates": {"commit": snapshot.all_snapshots(personal)[0].commit}})
        assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(forecast)]).exit_code == 0
        _git(forecast, "init", "--quiet", "-b", "main")
        _commit(forecast)
        snapshot.make(forecast, store=personal, complete=True)
        _say("move", "acme/forecast", "--to", "course")
        for store in stores:
            for root in store.roots():
                store.remove_note(root.note)
        assert DATES[0] in _held(personal)
        assert "Can go: 1 snapshot, " in _say("gc", "--dry-run", "--keep-lineage")
        assert "Can go: 2 snapshots, " in _say("gc", "--dry-run")

    def test_used_on_another_computer_since_is_used(self, stores):
        personal, _ = stores
        first = snapshot.all_snapshots(personal)[0]
        _use(personal, first, "course/hw1", SAM, last_used="2020-01-01")
        _use(personal, first, "course/hw1", SAM, at="/another/chartbook.lock")
        assert "Not used for a year" not in _say("gc", "--dry-run")

    def test_verbose_says_who_uses_each(self, stores):
        personal, _ = stores
        first = snapshot.all_snapshots(personal)[0]
        _use(personal, first, "course/hw1", SAM, last_used="2026-12-01")
        said = _say("gc", "--dry-run", "--verbose")
        assert f"2026-01-01 00:00   {first.commit[:7]}   " in said
        assert f"used by {SAM}, course/hw1, last on 2026-12-01" in said

    def test_the_options_that_are_gone(self, stores):
        for option in ("--forget-missing", "--forget-note", "--store"):
            assert "No such option" in _say("gc", option, code=2)

    def test_a_first_store_not_made_yet(self, tmp_path, monkeypatch):
        (tmp_path / "there").mkdir()
        configure(tmp_path, monkeypatch, {"new": {"url": str(tmp_path / "there" / "new")}})
        assert "new   nothing in it yet" in _say("gc")

    def test_the_reminder_goes_by_the_notes_in_every_store_and_by_owner(self, stores):
        from chartbook.cli import _what_gc_would_clear

        personal, course = stores
        assert "can clear 2 snapshots of acme/rates" in _what_gc_would_clear(pipeline="acme/rates")
        _use(course, snapshot.all_snapshots(personal)[0])
        assert "can clear 1 snapshot, " in _what_gc_would_clear()
        personal.set_owner(SAM)
        assert _what_gc_would_clear() is None


class TestMove:
    def test_a_move_takes_the_notes_along_as_they_are(self, stores):
        personal, course = stores
        first = snapshot.all_snapshots(personal)[0]
        _use(personal, first, "course/hw1", SAM, last_used="2026-05-05")
        (before,) = personal.roots()
        _say("move", "acme/rates", "--to", "course")
        (after,) = course.roots()
        assert (after.person, after.project, after.last_used, after.note) == (SAM, "course/hw1", "2026-05-05", before.note)
        assert set(after.snapshots) == set(before.snapshots)


def test_a_note_and_the_owner_survive_being_written_and_read():
    root = Root(("sha256:" + "a" * 64,), "x", "p/q", "2026-01-02", (("p/r", "b" * 40, DATES[0]),), (), (("p/g", "c" * 40),), note="n.json")
    from chartbook.store import read_root, root_document

    assert read_root(json.loads(json.dumps(root_document(root))), "n.json") == root
    with pytest.raises(ValueError):
        read_root({"hashes": []})


def test_undo_asks_nothing_of_the_notes(stores):
    personal, _ = stores
    _say("own", "personal")
    before = _held(personal)
    _say("gc", "--yes")
    assert _held(personal) < before
    personal.roots_path().mkdir(parents=True, exist_ok=True)
    (personal.roots_path() / f"{'0' * 32}.json").write_text("", encoding="utf-8")
    assert "Put back" in _say("gc", "--undo")
    assert _held(personal) == before


@pytest.mark.parametrize("which", [0, 1])
def test_a_build_asks_nothing_of_another_projects_note(stores, which):
    """One that cannot be read stopped every `chartbook run` whose answer was partial (a branch whose lockfile has a merge's marks)."""
    from chartbook import lock
    from chartbook.multi_store import Stores

    pins = lock.NotePins({next(iter(snapshot.all_snapshots(stores[0])[0].hashes()))}, set(), set(), set(), "course/hw2", complete=False)
    notes = stores[which].roots_path()
    notes.mkdir(parents=True, exist_ok=True)
    (notes / f"{'0' * 32}.json").write_text("", encoding="utf-8")
    at = Path("/hw2/chartbook.lock")
    assert lock._put_note(Stores.configured(), at, pins, "m", if_changed=True)
    assert stores[0].root_of(at, machine="m").project == "course/hw2"
    # Its own that cannot be read is not written over by a part of the answer
    mine = stores[0].roots_path() / stores[0].root_of(at, machine="m").note
    mine.write_text("", encoding="utf-8")
    with pytest.raises(StoreError, match="Cannot read"):
        lock._put_note(Stores.configured(), at, pins, "m", if_changed=True)
    assert mine.read_text(encoding="utf-8") == ""


class TestABranchWithNoDependencies:
    """gc goes by the notes alone, and such a branch left none: what a tag of the project pins was moved."""

    @pytest.fixture
    def tagged(self, stores, tmp_path):
        """A project whose tag `paper` pins the oldest snapshot, and whose branch has no dependencies since."""
        personal, _ = stores
        oldest = snapshot.all_snapshots(personal)[0]
        folder = _forecast(tmp_path / "forecast", {"acme/rates": {"commit": oldest.commit}}, scripts={"build": "echo built"})
        _git(folder, "init", "--quiet", "-b", "main")
        (folder / ".gitignore").write_text("_data/\n", encoding="utf-8", newline="\n")
        assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(folder)]).exit_code == 0
        _commit(folder, "with it")
        _git(folder, "tag", "paper")
        _forecast(folder, {}, scripts={"build": "echo built"})
        assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(folder)]).exit_code == 0
        _commit(folder, "without it")
        for root in personal.roots():
            personal.remove_note(root.note)  # as in a fresh clone, or once forgotten
        return personal, folder, oldest

    @pytest.mark.parametrize("command", [["run"], ["lock", "inputs"], ["run", "--frozen"]])
    def test_leaves_a_note_of_what_a_tag_pins(self, tagged, command):
        personal, folder, oldest = tagged
        if "--frozen" in command:
            assert CliRunner().invoke(main, ["lock", "outputs", "--as-is", "--project-dir", str(folder)]).exit_code == 0
            assert personal.roots() == []
        result = CliRunner().invoke(main, [*command, "--project-dir", str(folder)])
        assert result.exit_code == 0, result.output
        (note,) = personal.roots()
        assert (oldest.pipeline, oldest.commit, oldest.made_at) in note.snapshots
        assert (note.person, note.project) == (PERSON, "acme/forecast")
        _say("own", "personal")
        _say("gc", "--yes", "--keep-days", "0")
        assert oldest.made_at in _held(personal)

    def test_makes_no_store(self, tagged, tmp_path, monkeypatch):
        _, folder, _ = tagged
        monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "moved-away"))
        assert CliRunner().invoke(main, ["run", "--project-dir", str(folder)]).exit_code == 0
        assert not (tmp_path / "moved-away").exists()

    def test_lock_inputs_takes_the_note_back_once_nothing_pins(self, tagged):
        personal, folder, _ = tagged
        assert CliRunner().invoke(main, ["run", "--project-dir", str(folder)]).exit_code == 0 and personal.roots()
        _git(folder, "tag", "-d", "paper")
        assert CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(folder)]).exit_code == 0
        assert personal.roots() == []

    @pytest.mark.parametrize("subfolder", ["", "two words/é"])
    def test_every_tip_is_asked_in_one_go(self, tmp_path, monkeypatch, subfolder):
        """git was started once for each tag, at each run."""
        repo = tmp_path / "repo"
        folder = repo / subfolder
        repo.mkdir()
        _git(repo, "init", "--quiet", "-b", "main")
        (repo / "README.md").write_text("Before the project\n", encoding="utf-8", newline="\n")
        _commit(repo, "before")
        _git(repo, "tag", "before")
        folder.mkdir(parents=True, exist_ok=True)
        wanted = set()
        for at in range(4):
            (folder / "notes.txt").write_text(f"{at}\n", encoding="utf-8", newline="\n")
            if at:
                record = {"kind": "Dataset", "id": "acme/rates:treasury", "content_hash": f"sha256:{str(at) * 64}"}
                wanted.add(record["content_hash"])
                monkeypatch.setattr(lock, "_lock_from_document", lambda document, _: lock.Lock(root="acme/x", assets={"a": document}))
                monkeypatch.setattr(lock.Lock, "hashes", lambda self: {one["content_hash"] for one in self.assets.values()})
                (folder / lock.LOCK_FILE).write_text(json.dumps(record), encoding="utf-8", newline="\n")
            _commit(repo, f"v{at}")
            _git(repo, "tag", *(["-a", "-m", "annotated"] if at % 2 else []), f"v{at}")
        monkeypatch.setattr(lock, "_lockfile_at_tip", lambda *_: pytest.fail("git was asked of one tip"))
        pins = lock.NotePins(set(), set(), set(), set(), "acme/x", complete=True)
        lock._add_tips(repo, f"{subfolder}/{lock.LOCK_FILE}".lstrip("/"), pins)
        assert pins.hashes == wanted and pins.complete

    def test_asks_no_store_where_no_branch_pins_anything(self, tagged, monkeypatch):
        personal, folder, _ = tagged
        _git(folder, "tag", "-d", "paper")
        _git(folder, "commit", "--quiet", "--amend", "-m", "alone")
        _git(folder, "update-ref", "refs/heads/main", _git(folder, "commit-tree", "HEAD^{tree}", "-m", "alone").strip())
        monkeypatch.setattr("chartbook.multi_store.with_dependencies", lambda *_: pytest.fail("a store was asked for"))
        assert lock.note_other_branches(folder, "acme/forecast") == (False, "")
        assert personal.roots() == []


@pytest.mark.usefixtures("a_person_is_there")
def test_an_old_note_whose_folder_has_no_lockfile_can_be_removed(stores, tmp_path):
    """`store own` said to run the project, each time; in a folder with no project that cannot be done."""
    personal, _ = stores
    (tmp_path / "gone").mkdir()
    oldest = snapshot.all_snapshots(personal)[0]
    TestOldNotes()._old(personal, tmp_path / "gone" / "chartbook.lock", config.get_machine_id(), oldest)
    assert [root.old for root in personal.roots()] == [True]
    assert "It stays, and still keeps its snapshots" in _say("own", "personal")  # nobody to answer
    said = _say("own", "personal", answer="y\n")
    assert "1 old note could not be changed, as there is no chartbook.lock in its folder now (another branch, perhaps):" in said and "Removed." in said
    assert personal.roots() == []


class TestMovingAPipeline:
    def test_takes_nothing_out_of_a_store_that_is_another_persons(self, stores, tmp_path, monkeypatch):
        """gc never did; `store move` emptied it, with no trash to put it back from."""
        personal, course = stores
        _as(monkeypatch, tmp_path, SAM)
        held = _held(personal)
        for options in ([], ["--dry-run"]):
            said = _say("move", "acme/rates", "--to", "course", *options, code=1)
            assert f"is {PERSON}'s, and only its owner takes anything out of it: nothing was moved" in said
        assert _held(personal) == held and _held(course) == set()
        assert "Copied 3" in _say("move", "acme/rates", "--to", "course", "--keep")
        assert _held(personal) == held == _held(course)
        _say("own", "personal")
        _say("move", "acme/rates", "--to", "course")
        assert _held(personal) == set()

    @pytest.fixture(params=["read-only", "another person's"])
    def beside_hers(self, request, stores, tmp_path, monkeypatch):
        """`personal` with three snapshots of this user's; `lab`, somebody else's, with the last of them and one of hers; `course`, empty."""
        personal, course = stores
        lab, folder = FolderStore(tmp_path / "lab"), tmp_path / "rates"
        snapshot.make(folder, store=lab, made_at=DATES[-1], complete=True)
        _rates_value(folder, 9.0)
        (folder / "notes.txt").write_text("hers\n", encoding="utf-8", newline="\n")
        _commit(folder, "hers")
        snapshot.make(folder, store=lab, made_at="2026-04-01T00:00:00.000000Z", complete=True)
        lab.set_owner(PERSON if request.param == "read-only" else SAM)
        configure(tmp_path, monkeypatch, {
            "lab": {"url": str(lab), **({"read_only": True} if request.param == "read-only" else {})},
            "personal": {"url": str(personal)}, "course": {"url": str(course)},
        })
        return personal, course, lab, "which you only read" if request.param == "read-only" else f"which is {SAM}'s"

    def test_moves_what_is_yours_and_leaves_what_is_not(self, beside_hers):
        """It stopped, and moved nothing of one's own either; `--keep` took hers along."""
        personal, course, lab, whose = beside_hers
        _use(lab, snapshot.all_snapshots(lab)[0], person="lee@example.edu")  # she reads it there, and there it stays
        hers = {path: path.read_bytes() for path in lab.root.rglob("*") if path.is_file()}
        said = _say("move", "acme/rates", "--to", "course", "--dry-run")
        assert "Would move 3 snapshots" in said and f"Would be left in lab, {whose}: 2 snapshots of acme/rates.\n" in said
        assert _held(personal) == set(DATES) and _held(course) == set()
        said = _say("move", "acme/rates", "--to", "course", "--keep")
        assert "Copied 3 snapshots" in said and f"\nNot copied from lab, {whose}: 2 snapshots of acme/rates.\n" in said
        assert _held(personal) == set(DATES) == _held(course)
        said = _say("move", "acme/rates", "--to", "course")
        assert "Moved 3 snapshots" in said and f"\nLeft in lab, {whose}: 2 snapshots of acme/rates.\n" in said and "Used by" not in said
        assert _held(personal) == set() and _held(course) == set(DATES)
        assert {path: path.read_bytes() for path in lab.root.rglob("*") if path.is_file()} == hers
        # Both are read still, and a second move has nothing to do
        from chartbook.multi_store import Stores

        assert {taken.made_at for taken in snapshot.all_snapshots(Stores.configured())} == {*DATES, "2026-04-01T00:00:00.000000Z"}
        answered = json.loads(CliRunner().invoke(main, ["store", "move", "acme/rates", "--to", "course", "--json"]).stdout)["result"]
        assert (answered["snapshot_count"], answered["left_in"]) == (0, [{"store": "lab", "snapshot_count": 2}])
        said = _say("move", "acme/rates", "--to", "course")
        assert said == f"Your snapshots of acme/rates are in course already: nothing to move.\nLeft in lab, {whose}: 2 snapshots of acme/rates.\n"

    def test_where_only_hers_has_it_nothing_is_moved_and_keep_copies(self, beside_hers):
        personal, course, lab, whose = beside_hers
        for made in snapshot.all_snapshots(personal):
            personal.remove_snapshot(made.path)
        held = _held(lab)
        said = _say("move", "acme/rates", "--to", "course", code=1)
        assert "nothing was moved" in said and (whose != "which you only read" or "\n  chartbook store move acme/rates --to course --keep\n" in said)
        assert _held(course) == set()
        assert "Copied 2 snapshots" in _say("move", "acme/rates", "--to", "course", "--keep")
        assert _held(course) == held == _held(lab)

    def test_a_record_of_hers_that_cannot_be_read_stops_no_move_of_yours(self, beside_hers):
        personal, course, lab, whose = beside_hers
        _cut_short(snapshot.all_snapshots(lab)[0].path)
        assert f"Left in lab, {whose}: 2 snapshots of acme/rates." in _say("move", "acme/rates", "--to", "course")
        assert _held(course) == set(DATES) and _held(personal) == set()

    def test_undo_says_whose_trash_it_does_not_touch(self, stores):
        personal, course = stores
        _say("gc", "--yes", "--keep-days", "0")
        personal.set_owner(SAM)
        assert f"personal has something in its trash, and is {SAM}'s: only its owner puts it back." in _say("gc", "--undo")
        personal.set_owner("")
        said = _say("gc", "--undo")
        assert "personal has something in its trash, and no owner. To put it back: chartbook store own personal, then" in said
        assert "is empty" not in said

    def test_undo_says_a_store_is_read_only_in_the_catalog(self, stores, tmp_path, monkeypatch):
        personal, course = stores
        _say("gc", "--yes", "--keep-days", "0")
        configure(tmp_path, monkeypatch, {"personal": {"url": str(personal), "read_only": True}, "course": {"url": str(course)}})
        assert "personal has something in its trash, and is read-only in your catalog." in _say("gc", "--undo")

    def test_gc_says_who_you_are_where_no_store_is_yours(self, stores):
        for store in stores:
            store.set_owner(SAM)
        said = _say("gc", "--dry-run")
        assert f"You are {PERSON}. If one is yours under another email: chartbook store own NAME" in said

    def test_takes_nothing_out_of_a_store_whose_owner_cannot_be_told(self, stores):
        personal, course = stores
        held = _held(personal)
        (personal.root / "store.json").unlink()  # a sync that has not brought it yet
        said = _say("move", "acme/rates", "--to", "course", code=1)
        assert "Whose store 'personal' is cannot be told" in said and "has no store.json" in said
        assert _held(personal) == held and _held(course) == set()

    def test_says_whose_projects_read_what_it_moves(self, stores):
        personal, course = stores
        taken = snapshot.all_snapshots(personal)[0]
        _use(personal, taken, person=SAM)
        for options in (["--dry-run"], []):
            said = _say("move", "acme/rates", "--to", "course", *options)
            assert f"Used by {SAM}, course/hw2. That project needs course in the catalog too" in said

    def test_undo_says_what_a_snapshot_put_back_lacks(self, stores, tmp_path):
        personal, course = stores
        for made in snapshot.all_snapshots(personal):
            personal.remove_snapshot(made.path)
        rates = tmp_path / "rates"
        (rates / "_data" / "big.bin").write_bytes(os.urandom(200_000))
        with open(rates / "chartbook.toml", "a", encoding="utf-8", newline="\n") as manifest:
            manifest.write('\n[files.big]\npath = "./_data/big.bin"\n')
        _commit(rates, "big")
        for at, made_at in enumerate(DATES):
            _rates_value(rates, 10.0 + at)
            (rates / "notes.txt").write_text(f"more {at}\n", encoding="utf-8", newline="\n")
            _commit(rates, f"w{at}")
            snapshot.make(rates, store=personal, made_at=made_at)
        assert len(list((personal.root / "increments").rglob("snapshot.json"))) == 2
        _say("gc", "--yes", "--keep-days", "0")
        assert len(_held(personal)) == 2  # the complete one, and the newest
        _say("move", "acme/rates", "--to", "course")
        said = _say("gc", "--undo", code=1)
        command = "chartbook store move acme/rates --to personal"
        assert "personal lacks some files of acme/rates" in said and f"`{command}` brings it back" in said
        _say(*command.split()[2:])
        assert _held(personal) == set(DATES)
        assert CliRunner().invoke(main, ["store", "verify"]).exit_code == 0


def _rates_value(folder, value: float) -> None:
    import polars as pl

    pl.DataFrame({"d": ["2024-01-01"], "r": [value]}).write_parquet(folder / "_data" / "treasury.parquet")


def _cut_short(record: Path) -> bytes:
    """Leave half of a record, as a sync that has not finished does; what it was."""
    whole = record.read_bytes()
    record.chmod(0o644)
    record.write_bytes(whole[: len(whole) // 2])
    store_module._read_records.clear()
    store_module._parsed_records.clear()
    return whole


class TestWhatCannotBeReadOrDated:
    """A record that is not whole, one that comes late, and a clock that is wrong: none of them costs a snapshot."""

    @pytest.mark.parametrize("options", [[], ["--dry-run"], ["--keep"]])
    def test_a_move_stops_at_a_record_that_cannot_be_read(self, stores, options):
        """It passed the increment over, and removed the complete snapshot whose files it needs."""
        from tests.increments import with_increments

        personal, course = stores
        ((_, (_, increments)),) = with_increments(personal.root).items()
        whole = _cut_short(increments[-1] / "_chartbook" / "snapshot.json")
        before = sorted(p for p in personal.root.rglob("*") if p.is_file())
        said = _say("move", "acme/rates", "--to", "course", *options, code=1)
        assert "A snapshot of acme/rates in 'personal' cannot be read, so nothing was moved" in said
        assert sorted(p for p in personal.root.rglob("*") if p.is_file()) == before and _held(course) == set()
        (increments[-1] / "_chartbook" / "snapshot.json").write_bytes(whole)
        _say("move", "acme/rates", "--to", "course")
        assert _held(personal) == set() and _held(course) == set(DATES)
        assert not course.verify()

    def test_a_tidy_removes_nothing_an_unread_increment_may_need(self, stores):
        from tests.increments import with_increments

        personal, _ = stores
        ((_, (base, increments)),) = with_increments(personal.root).items()
        _cut_short(increments[0] / "_chartbook" / "snapshot.json")
        (base / "_chartbook" / "snapshot.json").chmod(0o644)  # Windows removes no read-only file
        (base / "_chartbook" / "snapshot.json").unlink()
        files = sorted(p for p in base.rglob("*") if p.is_file())
        with pytest.warns(UserWarning, match="Nothing in .* is removed"):
            assert personal.sweep(base.parent, older_than=0) == ([], [])
        assert files and sorted(p for p in base.rglob("*") if p.is_file()) == files

    def test_a_tidy_leaves_a_snapshot_whose_record_came_after_the_records_were_read(self, stores, monkeypatch):
        personal, _ = stores
        late = snapshot.all_snapshots(personal)[-1].path
        files = sorted(p for p in late.parent.parent.rglob("*") if p.is_file())
        read = FolderStore.records
        monkeypatch.setattr(FolderStore, "records", lambda self: [r for r in read(self) if r.path != late])
        personal.sweep(late.parent.parent.parent, older_than=0)
        assert sorted(p for p in late.parent.parent.rglob("*") if p.is_file()) == files

    def test_gc_with_a_clock_that_is_behind_removes_no_snapshot(self, stores, monkeypatch):
        """Every snapshot was "dated after now", so each of them went, the newest too."""
        from datetime import datetime

        personal, _ = stores

        class Behind(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2025, 6, 1, tzinfo=tz)

        monkeypatch.setattr(snapshot, "datetime", Behind)
        monkeypatch.setattr(store_module, "_trash_clock", lambda: datetime(2025, 6, 1).timestamp())
        said = _say("gc", "--yes", "--keep-days", "0")
        assert _held(personal) == set(DATES)
        assert "dated after today: check this computer's clock" in said

    def test_a_move_stops_at_a_snapshot_whose_record_has_not_come(self, stores, monkeypatch):
        """A day on, the move took its files for what nothing uses, and removed them for good."""
        import time

        personal, course = stores
        late = snapshot.all_snapshots(personal)[-1].path
        record = late.read_bytes()
        late.chmod(0o644)
        late.unlink()
        files = sorted(p for p in personal.root.rglob("*") if p.is_file())
        now = time.time() + 2 * 86400
        monkeypatch.setattr(store_module.time, "time", lambda: now)
        said = _say("move", "acme/rates", "--to", "course", code=1)
        assert "has files and no record yet, so nothing was moved" in said and late.parent.parent.name in said
        assert sorted(p for p in personal.root.rglob("*") if p.is_file()) == files and _held(course) == set()
        late.write_bytes(record)
        _say("move", "acme/rates", "--to", "course")
        assert _held(course) == set(DATES) and not course.verify()


class TestAnOlderSnapshotIsNeverTakenForTheNewest:
    """Where the newest one's record is cut short, as while a sync is still bringing it."""

    @pytest.fixture
    def cut(self, stores, tmp_path, monkeypatch):
        """The two stores, with a pipeline that depends on acme/rates by its ID, and what cuts the newest record."""
        personal, _ = stores
        forecast = _forecast(tmp_path.resolve() / "forecast", {"acme/rates": {}})
        monkeypatch.chdir(forecast)
        return forecast, lambda: _cut_short(snapshot.all_snapshots(personal)[-1].path)

    def _lock(self, *arguments, code: int = 0) -> str:
        result = CliRunner().invoke(main, ["lock", "inputs", *arguments])
        assert result.exit_code == code, result.output + repr(result.exception)
        return result.output

    def test_by_a_first_pin(self, cut):
        from chartbook import data

        forecast, cut_it = cut
        cut_it()
        with pytest.raises(Exception, match="cannot be read .* an older one is not read in its place"):
            data.load("acme/rates:treasury").collect()
        assert "an older one is not read in its place" in self._lock(code=1)
        lockfile = forecast / "chartbook.lock"
        assert not lockfile.exists() or "2026-02-01" not in lockfile.read_text(encoding="utf-8")

    def test_by_an_update(self, cut):
        forecast, cut_it = cut
        self._lock()
        before = (forecast / "chartbook.lock").read_bytes()
        cut_it()
        assert "an older one is not read in its place" in self._lock("--update", code=1)
        assert (forecast / "chartbook.lock").read_bytes() == before

    def test_an_update_says_it_moved_back(self, cut, stores):
        self._lock()
        late = snapshot.all_snapshots(stores[0])[-1].path.parent.parent
        remove_tree(late)
        assert "Moved back to an older snapshot: the store does not have the one pinned, made 2026-03-01" in self._lock("--update")

    def test_by_a_restore_or_a_run(self, stores, tmp_path, monkeypatch):
        """The run made the costly file again, as though no snapshot held it."""
        personal, _ = stores
        rates = tmp_path.resolve() / "rates"
        manifest = rates / "chartbook.toml"
        text = manifest.read_text(encoding="utf-8")
        text = text.replace("[dataframes.treasury]", "[dataframes.treasury]\nkeep = true") + '\n[scripts]\nbuild = "python -c pass"\n'
        manifest.write_text(text, encoding="utf-8", newline="\n")
        assert "keep = true" in manifest.read_text(encoding="utf-8")
        monkeypatch.chdir(rates)
        file = rates / "_data" / "treasury.parquet"
        whole = file.read_bytes()
        file.unlink()
        late = snapshot.all_snapshots(personal)[-1].path
        record = _cut_short(late)
        result = CliRunner().invoke(main, ["restore"])
        assert result.exit_code == 1 and "an older one is not read in its place" in result.output and not file.exists()
        result = CliRunner().invoke(main, ["run"])
        assert result.exit_code == 1 and "Nothing was built" in result.output and "--remake" in result.output
        assert "treasury is kept, and is not on disk" in result.output
        late.write_bytes(record)
        result = CliRunner().invoke(main, ["restore"])
        assert result.exit_code == 0 and file.read_bytes() == whole, result.output
