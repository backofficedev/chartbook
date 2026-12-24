"""Store bugs found by the fourth overnight store pass (2026-12-05).

- A catalog listed one folder twice by names that differ in letter case only (on a disk that ignores case), and
  ``store gc --undo`` then put back two runs, ``gc`` and ``verify`` ran twice on it.
- After a failed ``gc --undo`` the line after the error said the run was still in the trash, when the store could
  not be opened at all or another undo had put the run back.
- ``store add`` with a name it refuses made ``~/.chartbook/catalog.toml`` first.
- ``chartbook snapshot`` stored a pipeline whose ID Windows cannot hold (``acme/con``).
"""

import json
import os
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import config, snapshot
from chartbook.cli import main
from chartbook.multi_store import Stores
from chartbook.store import FolderStore
from tests.fixtures import PERSON
from tests.test_pre_release_0_6_0_audit_19 import _catalog
from tests.test_store_gc_trash import _rates, work  # noqa: F401  (fixture)


def _store(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def test_one_folder_by_two_spellings_is_one_store(work, monkeypatch):
    one = _store(work / "r1")
    if not (work / "R1").exists():
        pytest.skip("a disk that tells letter case apart: `R1` is another folder")
    _catalog(work, monkeypatch, {"one": {"url": str(one)}, "two": {"url": str(work / "R1")}})
    with pytest.raises(ValueError, match="names a store already listed, as 'one'"):
        Stores.configured()


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="permission bits")
def test_an_undo_that_could_not_open_the_store_says_nothing_of_a_run(work, monkeypatch):
    locked = work / "locked"
    locked.mkdir()
    os.chmod(locked, 0)
    try:
        monkeypatch.setenv(config.STORE_ENV_VAR, str(locked / "store"))
        result = CliRunner().invoke(main, ["store", "gc", "--undo"])
    finally:
        os.chmod(locked, 0o755)
    assert result.exit_code == 1
    assert "still in the trash" not in result.output


def test_store_add_refuses_a_name_before_it_makes_a_catalog(work, monkeypatch):
    home = work / "home"
    home.mkdir()
    monkeypatch.delenv(config.STORE_ENV_VAR, raising=False)
    monkeypatch.setattr(config, "get_global_config_dir", lambda: home)
    target = work / "team"
    target.mkdir()
    result = CliRunner().invoke(main, ["store", "add", "my team", str(target)])
    assert result.exit_code == 1, result.output
    assert "Invalid store name 'my team'" in result.output
    assert not (home / "catalog.toml").exists()


def test_a_snapshot_of_an_id_windows_cannot_hold_is_refused(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    rates = _rates(work / "rates")
    text = (rates / "chartbook.toml").read_text(encoding="utf-8")
    assert 'id = "' in text
    import re

    (rates / "chartbook.toml").write_text(re.sub(r'id = "[^"]*"', 'id = "acme/con"', text, count=1), encoding="utf-8", newline="\n")
    from tests.test_store_gc_trash import _commit

    _commit(rates, "con")
    with pytest.raises(snapshot.SnapshotError, match="a name Windows keeps for a device"):
        snapshot.make(rates, store=FolderStore(work / "store"))
    assert not (work / "store" / "snapshots").exists() or not any((work / "store" / "snapshots").glob("acme+con*"))


def test_run_snapshot_refuses_such_an_id_before_it_builds(work, monkeypatch):
    """Found by review: the build ran, and then the snapshot was refused."""
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    rates = _rates(work / "rates")
    import tomli
    import tomli_w

    raw = tomli.loads((rates / "chartbook.toml").read_text(encoding="utf-8"))
    raw["project"]["id"] = "acme/con"
    raw.setdefault("scripts", {})["build"] = f'"{sys.executable}" -c "open(\'marker.txt\', \'w\').close()"'
    (rates / "chartbook.toml").write_text(tomli_w.dumps(raw), encoding="utf-8", newline="\n")
    from tests.test_store_gc_trash import _commit

    _commit(rates, "con")
    monkeypatch.chdir(rates)
    result = CliRunner().invoke(main, ["run", "--snapshot"])
    assert result.exit_code == 1, result.output
    assert "a name Windows keeps for a device" in result.output and "Nothing was built." in result.output
    assert not (rates / "marker.txt").exists()


def test_an_undo_with_no_run_in_the_trash_says_nothing_of_one(work, monkeypatch):
    """Found by review: a store whose move to a layout was cut short said a run had been put back by another undo."""
    root = work / "store"
    (root / "tmp").mkdir(parents=True)
    (root / "tmp" / "migrate.jsonl").write_text("", encoding="utf-8")
    (root / "store.json").write_text(json.dumps({"schema": "chartbook/store/v2", "owner": PERSON}), encoding="utf-8")
    monkeypatch.setenv(config.STORE_ENV_VAR, str(root))
    result = CliRunner().invoke(main, ["store", "gc", "--undo"])
    assert result.exit_code == 0 and result.output == "Nothing to put back: the trash is empty.\n", result.output
