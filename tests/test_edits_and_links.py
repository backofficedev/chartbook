"""Found before 0.8.0: edits made at once each kept only their own, one that failed cut a file short, and `run --frozen` checked its numbers against a link."""
import os
import subprocess
import sys

import pytest
from click.testing import CliRunner

from chartbook import tomlfile
from chartbook.cli import main
from tests.fixtures import symlinks_work


def _say(*arguments, code: int = 0) -> str:
    said = CliRunner().invoke(main, list(arguments))
    assert said.exit_code == code, said.output + repr(said.exception)
    return said.output


def _git(folder, *arguments) -> None:
    subprocess.run(["git", "-C", str(folder), "-c", "commit.gpgsign=false", "-c", "user.name=Tester", *arguments], check=True, capture_output=True)


def _pipeline(folder, text: str) -> None:
    folder.mkdir(parents=True)
    (folder / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
    _git(folder.parent, "init", "--quiet", str(folder))
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "one")


def _at_once(*commands) -> None:
    started = [subprocess.Popen([sys.executable, "-m", "chartbook.cli", *command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for command in commands]
    for one in started:
        said, _ = one.communicate(timeout=120)
        assert one.returncode == 0, said


def test_claims_written_at_once_are_all_kept(tmp_path, monkeypatch):
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/x"\nname = "X"\n\n[claims.a]\nname = "A"\nbody = "It holds."\ndata_path = "./a.toml"\n', encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    _at_once(*(["claims", "write", "a", "--set", f"k{at}={at}"] for at in range(6)))
    assert sorted(tomlfile.read(tmp_path / "a.toml")) == [f"k{at}" for at in range(6)]


def test_a_claim_with_no_data_file_says_so(tmp_path, monkeypatch):
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/x"\nname = "X"\n\n[claims.b]\nname = "B"\nbody = "It holds."\n\n[claims.b.data]\nn = 1\n', encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    assert "has no data_path" in _say("claims", "write", "b", "--set", "v=1", code=1)


@pytest.fixture
def catalog(tmp_path):
    path = tmp_path / "catalog.toml"
    path.write_text(f'[catalog]\ntitle = "C"  # mine\n\n[stores.one]\nurl = "{(tmp_path / "one").as_posix()}"\n', encoding="utf-8", newline="\n")
    return path


def test_pipelines_disabled_at_once_are_all_kept(catalog):
    _at_once(*(["catalog", "disable", f"acme/p{at}", "--catalog", str(catalog)] for at in range(6)))
    assert len(tomlfile.read(catalog)["pipelines"]) == 6 and "# mine" in catalog.read_text(encoding="utf-8")


def test_an_edit_that_cannot_be_written_leaves_the_catalog_whole(catalog, monkeypatch):
    before = catalog.read_bytes()

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("chartbook.lock.replace_when_let", full)
    assert "No space left" in _say("catalog", "disable", "acme/p", "--catalog", str(catalog), code=1)
    assert catalog.read_bytes() == before and [file.name for file in catalog.parent.iterdir()] == ["catalog.toml"]


def test_a_frozen_run_checks_its_numbers_against_the_pin(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    monkeypatch.delenv("CI", raising=False)
    claim = '[project]\nid = "acme/up"\nname = "Up"\n\n[claims.peak]\nname = "Peak"\nbody = "It holds."\n\n[claims.peak.data]\npeak = {value}\n'
    up, down = tmp_path / "up", tmp_path / "down"
    _pipeline(up, claim.format(value=1.9))
    monkeypatch.chdir(up)
    _say("snapshot", "--as-is")
    _pipeline(
        down, '[project]\nid = "acme/down"\nname = "Down"\n\n[scripts]\nbuild = "echo built"\n\n[dependencies]\n"acme/up" = {}\n\n'
        '[claims.c]\nname = "C"\nbody = "It was [2.5](cb:acme/up:claim/peak#peak)."\n',
    )
    monkeypatch.chdir(down)
    _say("lock", "inputs")
    (up / "chartbook.toml").write_text(claim.format(value=2.5), encoding="utf-8", newline="\n")
    _say("run", "--frozen", code=1)
    _say("link", "acme/up", str(up))
    assert "2.5" in _say("run", "--frozen", code=1)


def test_links_and_dependencies_added_at_once_are_all_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    names = ("a", "b", "c")
    for name in names:
        _pipeline(tmp_path / name, f'[project]\nid = "acme/{name}"\nname = "N"\n\n[claims.c]\nname = "C"\nbody = "It holds."\n')
        monkeypatch.chdir(tmp_path / name)
        _say("snapshot", "--as-is")
    _pipeline(tmp_path / "down", '[project]\nid = "acme/down"\nname = "Down"\n')
    monkeypatch.chdir(tmp_path / "down")
    _at_once(*(["add", f"acme/{name}"] for name in names))
    assert sorted(tomlfile.read(tmp_path / "down" / "chartbook.toml")["dependencies"]) == ["acme/a", "acme/b", "acme/c"]
    _at_once(*(["link", f"acme/{name}", str(tmp_path / name)] for name in names))
    assert sorted(tomlfile.read(tmp_path / "down" / "chartbook.links.toml")) == ["acme/a", "acme/b", "acme/c"]


@pytest.mark.skipif(os.name == "nt", reason="modes and links as POSIX has them")
def test_adding_a_store_keeps_the_catalogs_mode_and_link(catalog, tmp_path):
    (tmp_path / "two").mkdir()
    catalog.chmod(0o664)
    (tmp_path / "at").mkdir()
    link = tmp_path / "at" / "catalog.toml"
    link.symlink_to(catalog)
    _say("store", "add", "two", str(tmp_path / "two"), "--catalog", str(link))
    assert link.is_symlink() and "two" in tomlfile.read(catalog)["stores"]
    assert catalog.stat().st_mode & 0o777 == 0o664
    catalog.chmod(0o444)
    try:
        said = _say("store", "remove", "two", "--catalog", str(catalog), code=1)
        assert "it is read-only for you" in said and "Errno" not in said
        assert "two" in tomlfile.read(catalog)["stores"]
    finally:
        catalog.chmod(0o644)


@pytest.mark.skipif(os.name == "nt", reason="asks POSIX for the real home folder")
def test_no_test_has_the_real_home_folder():
    """One wrote into the real catalog of whoever ran it."""
    import pwd
    from pathlib import Path

    assert Path.home() != Path(pwd.getpwuid(os.getuid()).pw_dir)


@pytest.mark.parametrize("line", ["ls", "search rates", "catalog build", "catalog open"])
def test_a_catalog_that_is_a_link_to_nothing_is_said_to_be_one(line, tmp_path):
    """`ls` said that the file was not found, and `catalog open` to type `catalog init`, which said that it is there already."""
    from chartbook.config import get_global_catalog_path

    catalog = get_global_catalog_path()
    catalog.parent.mkdir(parents=True, exist_ok=True)
    if not symlinks_work():
        pytest.skip("this user may not make a symlink here (Windows without Developer Mode)")
    catalog.symlink_to(tmp_path / "away" / "catalog.toml")
    result = CliRunner().invoke(main, line.split())
    assert result.exit_code == 1, result.output
    assert "is a link to" in result.output and "mount it" in result.output, result.output
