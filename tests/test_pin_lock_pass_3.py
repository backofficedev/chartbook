"""Pin and lockfile bugs found by the third overnight pass (2026-12-05)."""

import json

import pytest
from click.testing import CliRunner

from chartbook import lock
from chartbook.cli import main
from chartbook.manifest import load_manifest, validate_dependencies
from tests.test_dependencies_by_id import _forecast, elsewhere  # noqa: F401 - a fixture


def _lockfile(folder):
    return folder / lock.LOCK_FILE


class TestAdd:
    def test_an_unreadable_lockfile_leaves_the_manifest_as_it_was(self, elsewhere, monkeypatch):  # noqa: F811
        work, _, _ = elsewhere
        forecast = _forecast(work / "forecast", {})
        monkeypatch.chdir(forecast)
        _lockfile(forecast).write_text('{"schema": "chartbook/lock/v2"', encoding="utf-8")
        before = (forecast / "chartbook.toml").read_text(encoding="utf-8")
        result = CliRunner().invoke(main, ["add", "acme/rates", "--as", "zz"])
        assert result.exit_code == 1
        assert "acme/rates was not added" in result.output
        assert (forecast / "chartbook.toml").read_text(encoding="utf-8") == before

    def test_a_commit_no_snapshot_is_at_writes_nothing(self, elsewhere, monkeypatch):  # noqa: F811
        work, _, _ = elsewhere
        forecast = _forecast(work / "forecast", {})
        monkeypatch.chdir(forecast)
        before = (forecast / "chartbook.toml").read_text(encoding="utf-8")
        result = CliRunner().invoke(main, ["add", "acme/rates", "--commit", "1234567", "--as", "q"])
        assert result.exit_code == 1
        assert (forecast / "chartbook.toml").read_text(encoding="utf-8") == before

    def test_a_second_key_for_one_pipeline_is_refused(self, elsewhere, monkeypatch):  # noqa: F811
        work, _, _ = elsewhere
        forecast = _forecast(work / "forecast", {"acme/rates": {}})
        monkeypatch.chdir(forecast)
        result = CliRunner().invoke(main, ["add", "acme/rates", "--as", "again"])
        assert result.exit_code == 1 and "names acme/rates twice" in result.output


def test_two_keys_of_one_pipeline_are_refused(tmp_path):
    with pytest.raises(ValueError, match="names ACME/rates twice, as 'a' and as 'b'"):
        validate_dependencies({"a": {"id": "acme/rates"}, "b": {"id": "ACME/rates"}}, tmp_path)
    up = tmp_path / "up"
    up.mkdir()
    (up / "chartbook.toml").write_text('[project]\nid = "acme/up"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="names acme/up twice"):
        validate_dependencies({"a": {"path": "../up"}, "b": {"id": "acme/up"}}, tmp_path / "here")


class TestALockfileOfTheWrongKinds:
    BASE = {"schema": "chartbook/lock/v2", "root": "acme/forecast", "records": [
        {"kind": "Pipeline", "version": "1", "id": "acme/forecast", "dependencies": [
            {"id": "rates", "via": "store", "location": {"kind": "store", "commit": "a" * 40}, "snapshot": "2026-01-01T00:00:00Z"},
        ]},
        {"kind": "Dataframe", "version": "1", "id": "rates:yields", "content_hash": "sha256:" + "0" * 64},
    ]}

    @pytest.mark.parametrize("change, said", [
        (lambda d: d["records"][1].__setitem__("id", 5), "without an id that is a name"),
        (lambda d: d["records"][0]["dependencies"][0]["location"].__setitem__("commit", 5), "location.commit that is not text"),
        (lambda d: d["records"][0]["dependencies"][0].__setitem__("snapshot", 5), "a snapshot that is not text"),
        (lambda d: d["records"][0]["dependencies"][0]["location"].__setitem__("kind", "zzz"), "of kind 'zzz'"),
        (lambda d: d["records"][1].__setitem__("size_bytes", "big"), "size_bytes that is not a whole number"),
        (lambda d: d["records"][0]["dependencies"].append(dict(d["records"][0]["dependencies"][0])), "lists the dependency 'rates' twice"),
        (lambda d: d["records"].append(dict(d["records"][1])), "two records of 'rates:yields'"),
        (lambda d: d["records"].append(dict(d["records"][0])), "2 Pipeline records"),
    ])
    def test_it_is_refused_plainly(self, tmp_path, change, said):
        document = json.loads(json.dumps(self.BASE))
        change(document)
        path = tmp_path / lock.LOCK_FILE
        path.write_text(json.dumps(document), encoding="utf-8")
        with pytest.raises(lock.LockError) as raised:
            lock.read_lock(path)
        assert said in str(raised.value) and "restore it from git" in str(raised.value)

    def test_the_lockfile_chartbook_writes_is_read(self, tmp_path):
        path = tmp_path / lock.LOCK_FILE
        path.write_text(json.dumps(self.BASE), encoding="utf-8")
        assert lock.read_lock(path).root == "acme/forecast"


def test_a_declared_first_commit_is_named_as_declared(elsewhere, monkeypatch):  # noqa: F811
    work, _, _ = elsewhere
    forecast = _forecast(work / "forecast", {"u": {"id": "acme/rates", "first_commit": "0" * 40}})
    monkeypatch.chdir(forecast)
    result = CliRunner().invoke(main, ["lock", "inputs"])
    assert result.exit_code == 1
    assert "the repository [dependencies] names (first commit 0000000)" in result.output, result.output
    assert "correct first_commit in its [dependencies] entry" in result.output
    assert 'say where with repository = "..."' not in result.output


class TestWhatTheReviewFoundInAdd:
    """`chartbook add` takes its entry back with the lockfile as it was, and leaves an add whose lockfile was written."""

    def test_a_commit_with_no_snapshot_leaves_the_lockfile_as_it_was(self, elsewhere, monkeypatch):


        work, _first, _second = elsewhere
        forecast = _forecast(work / "forecast", {"acme/rates": {}})
        monkeypatch.chdir(forecast)
        assert CliRunner().invoke(main, ["lock", "inputs"]).exit_code == 0
        manifest, lockfile = (forecast / "chartbook.toml").read_bytes(), (forecast / lock.LOCK_FILE).read_bytes()
        result = CliRunner().invoke(main, ["add", "acme/other", "--commit", "1234567", "--as", "q"])
        assert result.exit_code == 1
        assert "chartbook.lock is put back as it was too." in result.output
        assert (forecast / "chartbook.toml").read_bytes() == manifest
        assert (forecast / lock.LOCK_FILE).read_bytes() == lockfile
        assert CliRunner().invoke(main, ["lock", "inputs", "--check"]).exit_code == 0

    def test_with_no_lockfile_before_none_is_left_and_the_floor_is_as_it_was(self, elsewhere, monkeypatch):


        work, _first, _second = elsewhere
        forecast = _forecast(work / "forecast", {})
        path = forecast / "chartbook.toml"
        path.write_text(path.read_text(encoding="utf-8").replace('id = "acme/forecast"', 'id = "acme/forecast"\nrequires_chartbook = ">=0.5.0"'), encoding="utf-8", newline="\n")
        manifest = path.read_bytes()
        monkeypatch.chdir(forecast)
        result = CliRunner().invoke(main, ["add", "acme/other", "--commit", "1234567", "--as", "q"])
        assert result.exit_code == 1
        assert path.read_bytes() == manifest
        assert not (forecast / lock.LOCK_FILE).exists()

    def test_a_failure_after_the_lockfile_was_written_keeps_the_add(self, elsewhere, monkeypatch):
        import errno



        work, _first, _second = elsewhere
        forecast = _forecast(work / "forecast", {})
        monkeypatch.chdir(forecast)

        def no_note(*args, **kwargs):
            raise OSError(errno.EIO, "I/O error")

        monkeypatch.setattr(lock, "write_note", no_note)
        result = CliRunner().invoke(main, ["add", "acme/rates"])
        assert result.exit_code == 1
        assert "was not added" not in result.output
        assert "acme/rates" in (forecast / "chartbook.toml").read_text(encoding="utf-8")
        assert "acme/rates" in (forecast / lock.LOCK_FILE).read_text(encoding="utf-8")

    def test_the_store_note_goes_back_with_the_lockfile(self, elsewhere, monkeypatch):
        """The pin that was taken back had let go of pins the lockfile put back holds: `store gc` keeps them again."""
        import tomli_w

        from chartbook import tomlfile

        work, first, _second = elsewhere
        forecast = _forecast(work / "forecast", {})
        monkeypatch.chdir(forecast)
        assert CliRunner().invoke(main, ["add", "acme/rates", "--commit", str(first.commit)[:12]]).exit_code == 0
        assert "  1  used by a project\n" in CliRunner().invoke(main, ["store", "gc", "--dry-run", "--keep-days", "0"]).output
        path = forecast / "chartbook.toml"
        table = tomlfile.read(path)
        table["dependencies"] = {}
        path.write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
        lockfile = (forecast / lock.LOCK_FILE).read_bytes()
        result = CliRunner().invoke(main, ["add", "acme/other", "--commit", "1234567", "--as", "q"])
        assert "put back as it was too" in result.output
        assert (forecast / lock.LOCK_FILE).read_bytes() == lockfile
        assert "  1  used by a project\n" in CliRunner().invoke(main, ["store", "gc", "--dry-run", "--keep-days", "0"]).output
