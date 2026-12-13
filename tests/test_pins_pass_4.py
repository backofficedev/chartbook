"""Pin bugs found by the fourth overnight pass (2026-12-05).

- ``pin --check`` and ``run --frozen`` refused a dependency whose place was
  written another way (``../a/`` for ``../a``, a commit in full for its
  short form).
- ``pin --update`` moved a path pin back to an older snapshot without a
  word, and ``pin`` called that "changed upstream".
- The "build it yourself" line for a pipeline with no build script gave a
  ``chartbook snapshot`` that is refused.
- ``pin --check`` told a git dependency's unbuilt asset to be built "there".
- ``lineage --json`` left ``pipeline`` out of a git node.
- A lockfile that lost an asset's record passed ``pin --check``.
"""

import json
from pathlib import Path

import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import lineage, lock
from chartbook.cli import main
from tests.test_lock_by_kind import _git
from tests.test_pin_update import _pipeline, _snapshot, store, work  # noqa: F401 - fixtures


def _consumer(work: Path, store, dependency: dict, monkeypatch) -> Path:  # noqa: F811
    upstream = _pipeline(work / "rates", {"project": {"id": "acme/rates"}, "dataframes": {"out": {"path": "./out.csv", "docs": "d"}}})
    _snapshot(upstream, store, "1,2")
    directory = _pipeline(work / "consumer", {"project": {"id": "acme/consumer"}, "dependencies": {"a": dependency}})
    monkeypatch.chdir(directory)
    result = CliRunner().invoke(main, ["pin"])
    assert result.exit_code == 0, result.output
    return directory


def _declare(directory: Path, dependency: dict) -> None:
    manifest = tomli.loads((directory / "chartbook.toml").read_text(encoding="utf-8"))
    manifest["dependencies"]["a"] = dependency
    (directory / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")


def test_one_folder_written_another_way_is_one_dependency(work, store, monkeypatch):  # noqa: F811
    directory = _consumer(work, store, {"path": "../rates"}, monkeypatch)
    for written in ("../rates/", "./../rates"):
        _declare(directory, {"path": written})
        result = CliRunner().invoke(main, ["pin", "--check"])
        assert result.exit_code == 0, result.output
    _declare(directory, {"path": "../elsewhere"})
    assert CliRunner().invoke(main, ["pin", "--check"]).exit_code == 1


def test_a_short_and_a_full_commit_are_one():
    assert lock._one_commit("6868fd3", "6868fd31c74c0000000000000000000000000000")
    assert not lock._one_commit("6868fd3", "1234567")
    assert lock._one_commit(None, None)
    assert lock._one_spelling("../a/") == "../a" == lock._one_spelling("./../a")


def test_a_folder_behind_the_pin_is_said_and_an_update_says_it_went_back(work, store, monkeypatch):  # noqa: F811
    directory = _consumer(work, store, {"path": "../rates"}, monkeypatch)
    upstream = work / "rates"
    older = _git(upstream, "rev-parse", "HEAD").strip()
    (upstream / "note.txt").write_text("x", encoding="utf-8")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "--quiet", "-m", "Newer")
    _snapshot(upstream, store, "3,4")
    assert CliRunner().invoke(main, ["pin", "--update"]).exit_code == 0
    pinned = (directory / lock.LOCK_FILE).read_text(encoding="utf-8")
    _git(upstream, "checkout", "--quiet", older)
    result = CliRunner().invoke(main, ["pin"])
    assert result.exit_code == 0, result.output
    assert "older than the one pinned" in result.output and "changed upstream since" not in result.output
    assert (directory / lock.LOCK_FILE).read_text(encoding="utf-8") == pinned
    result = CliRunner().invoke(main, ["pin", "--update"])
    assert result.exit_code == 0, result.output
    assert "Moved back to the snapshot at" in result.output


def test_the_build_it_line_of_a_pipeline_with_no_build_script_is_one_that_works(tmp_path):
    folder = tmp_path / "a"
    folder.mkdir()
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/a"\n', encoding="utf-8")
    assert lock.make_said({"kind": "path"}, folder) == "chartbook snapshot --as-is"
    assert lock.make_said({"kind": "git"}, folder) == "chartbook run --snapshot"


def test_a_git_node_names_its_pipeline():
    walker = lineage._Walker(store=None, found=[], unreadable=[])
    node = walker.from_lockfile(
        {"id": "gg", "pinned_from": "acme/g", "location": {"kind": "git", "url": "../g", "commit": "51d5"}}, {}
    )
    assert node.to_dict()["pipeline"] == "acme/g"


def test_a_lockfile_that_lost_an_asset_record_fails_the_check(work, store, monkeypatch):  # noqa: F811
    directory = _consumer(work, store, {"path": "../rates"}, monkeypatch)
    path = directory / lock.LOCK_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    data["records"] = [record for record in data["records"] if record.get("kind") == "Pipeline" or record.get("pipeline") != "a"]
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    result = CliRunner().invoke(main, ["pin", "--check"])
    assert result.exit_code == 1, result.output
    assert "has no record of a:out" in result.output


def test_local_addresses_and_dot_dots_keep_what_reads_the_disk():
    assert lock._one_spelling("../a/../b") == "../a/../b"  # `a` may be a link
    assert not lock._declared_elsewhere(
        {"location": {"kind": "git", "url": "/srv/rates/"}}, {"location": {"kind": "git", "url": "/srv/rates"}}
    )
    assert lock._declared_elsewhere(
        {"location": {"kind": "git", "url": "/srv/rates.git"}}, {"location": {"kind": "git", "url": "/srv/rates"}}
    )
    assert not lock._one_commit("abcd", "abcd123")  # too short to be one commit


def test_behind_is_by_history_and_not_by_when_a_snapshot_was_made(work, store, monkeypatch):  # noqa: F811
    directory = _consumer(work, store, {"path": "../rates"}, monkeypatch)
    upstream = work / "rates"
    older = _git(upstream, "rev-parse", "HEAD").strip()
    (upstream / "note.txt").write_text("x", encoding="utf-8")
    _git(upstream, "add", "-A")
    _git(upstream, "commit", "--quiet", "-m", "Newer")
    _snapshot(upstream, store, "3,4")
    assert CliRunner().invoke(main, ["pin", "--update"]).exit_code == 0
    # A snapshot made later, of the older commit: behind, though newer by its time
    _git(upstream, "checkout", "--quiet", older)
    _snapshot(upstream, store, "9,9")
    assert "Moved back" in CliRunner().invoke(main, ["pin", "--update"]).output
    # Back on the newer commit, whose snapshot was made before: ahead, and not said to be behind
    _git(upstream, "checkout", "--quiet", "main")
    result = CliRunner().invoke(main, ["pin"])
    assert "older than the one pinned" not in result.output, result.output
    result = CliRunner().invoke(main, ["pin", "--update"])
    assert "Moved back" not in result.output, result.output


def test_where_git_cannot_say_behind_is_by_when_made(tmp_path):
    """Found by review: a clone that had not fetched the pinned commit was never behind, and an update went back silently."""
    from types import SimpleNamespace

    folder = tmp_path / "f"
    folder.mkdir()
    _git(folder, "init", "--quiet", "-b", "main")
    (folder / "x").write_text("x", encoding="utf-8")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "One")
    head = _git(folder, "rev-parse", "HEAD").strip()
    newest = SimpleNamespace(commit=head, created_at="2026-01-01T00:00:00Z")
    unknown = "f" * 40  # a commit this clone does not have
    from unittest import mock

    with mock.patch.object(lock, "_made_before", return_value=True) as made:
        assert lock._behind(folder, newest, unknown, "2026-06-01T00:00:00Z")
        made.assert_called_once()
    with mock.patch.object(lock, "_made_before", return_value=False):
        assert not lock._behind(folder, newest, unknown, "2026-06-01T00:00:00Z")
    # The pinned commit, spelt short or in capitals, is not behind itself
    assert not lock._behind(folder, newest, head[:7].upper(), None)


def test_one_spelling_keeps_a_share_and_an_empty_path():
    assert lock._one_spelling("//server/share/") == "//server/share"
    assert lock._one_spelling("/server/share/") == "/server/share"
    assert lock._one_spelling("///x//") == "/x"
    assert lock._one_spelling("") == "" and lock._one_spelling("file://") == "file://"
    assert lock._one_spelling("/") == "/" and lock._one_spelling(".") == "." and lock._one_spelling("./") == "."
    assert lock._one_spelling("file:///srv/a/") == "file:///srv/a"


def test_a_results_pin_of_a_folder_below_its_repositorys_top_is_where_the_manifest_says():
    """Found building examples/rates_paper, 2026-12-12: a `path` dependency with `mode = "results"` in a folder
    below its repository's top is pinned with that folder (`subdirectory`), which no manifest writes. Every
    later `chartbook pin` and `chartbook run` said "[dependencies] now says ../rate_forecast", and `pin --check`
    refused the pipeline it had just pinned."""
    listed = {"id": "acme/rates", "via": "path", "location": {"kind": "path", "path": "../rates"}, "mode": "results"}
    pinned = {**listed, "location": {**listed["location"], "commit": "a" * 40, "subdirectory": "examples/rates"}}
    assert not lock._declared_elsewhere(pinned, listed)
    # Another folder, or another mode, is still another place
    assert lock._declared_elsewhere(pinned, {**listed, "location": {"kind": "path", "path": "../other"}})
    assert lock._declared_elsewhere(pinned, {k: v for k, v in listed.items() if k != "mode"})
