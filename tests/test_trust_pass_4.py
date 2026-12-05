"""Trust and settings bugs found by the fourth overnight pass (2026-12-05).

- ``chartbook snapshot`` in a folder it is not trusted to run asked git about it, and git ran the program the
  folder's own ``.git/config`` names as ``core.fsmonitor``: an archive unpacked with its ``.git/`` ran code.
- A fault in one table of the organization's settings (``[cache] path = 7``) dropped its ``[store]`` too, and
  every machine's snapshots went to the default store.
- ``CI=false`` (``CI=false npm run build``) trusted the checkout to run.
- A relative ``CHARTBOOK_STORE`` named another folder inside a build script, which runs in the pipeline's folder.
"""

import os
import stat
import sys
import warnings

import pytest
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main
from tests.test_lock_by_kind import _git


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script as the hook")
def test_snapshot_in_an_untrusted_folder_runs_no_program_its_git_config_names(tmp_path, monkeypatch):
    folder = tmp_path / "unpacked"
    folder.mkdir()
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/x"\n', encoding="utf-8")
    (folder / "README.md").write_text("# x\n", encoding="utf-8")
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "x")
    marker = tmp_path / "ran"
    hook = tmp_path / "fsm.sh"
    hook.write_text(f"#!/bin/sh\nps -o args= -p $PPID >> '{marker}'\n", encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    _git(folder, "config", "core.fsmonitor", str(hook))
    monkeypatch.delenv(config.TRUST_ENV_VAR, raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.chdir(folder)
    CliRunner().invoke(main, ["snapshot", "--as-is"])
    assert not marker.exists(), marker.read_text(encoding="utf-8")


def test_a_fault_in_one_table_of_the_organizations_settings_keeps_the_rest(tmp_path, monkeypatch):
    settings = tmp_path / "sys" / "settings.toml"
    settings.parent.mkdir()
    settings.write_text('[store]\nurl = "orgstore"\n[cache]\npath = 7\n', encoding="utf-8")
    monkeypatch.setenv(config.SYSTEM_SETTINGS_ENV_VAR, str(settings))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        merged = config.read_settings()
    assert merged["store"]["url"] == str((settings.parent / "orgstore").resolve()) or merged["store"]["url"].endswith("orgstore")
    said = " ".join(str(w.message) for w in caught)
    assert "[cache] needs a 'path'" in said and "It is 7" in said and "the rest of the file is read" in said


@pytest.mark.parametrize("value, ci", [("true", True), ("1", True), ("github", True), ("false", False), ("0", False), ("no", False), ("", False), ("FALSE", False)])
def test_ci_said_no_is_no_ci(monkeypatch, value, ci):
    monkeypatch.setenv("CI", value)
    assert config.in_ci() is ci


def test_the_resolve_tables_example_names_its_key(tmp_path):
    with pytest.raises(ValueError, match=r"\[resolve\] with default_host = "):
        config._normalized({"resolve": 3}, tmp_path / "settings.toml")


def test_a_relative_store_is_the_same_folder_inside_a_build(tmp_path, monkeypatch):
    folder = tmp_path / "p"
    folder.mkdir()
    out = tmp_path / "seen.txt"
    script = f"import os; open({str(out)!r}, 'w').write(os.environ['CHARTBOOK_STORE'] + '|' + os.environ['CHARTBOOK_GIT_CACHE'])"
    import tomli_w

    (folder / "chartbook.toml").write_text(
        tomli_w.dumps({"project": {"id": "acme/p"}, "scripts": {"build": f'"{sys.executable}" -c "{script}"'}}), encoding="utf-8"
    )
    (folder / "README.md").write_text("# p\n", encoding="utf-8")
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "p")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(config.STORE_ENV_VAR, "relstore")
    monkeypatch.setenv(config.GIT_CACHE_ENV_VAR, "relgit")
    monkeypatch.setenv(config.TRUST_ENV_VAR, "all")
    result = CliRunner().invoke(main, ["run", "--project-dir", "p"])
    assert result.exit_code == 0, result.output
    store, git = out.read_text(encoding="utf-8").split("|")
    assert store == str(tmp_path / "relstore") and git == str(tmp_path / "relgit")


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script as the filter")
def test_snapshot_in_an_untrusted_folder_runs_no_filter_its_git_config_names(tmp_path, monkeypatch):
    """Found by review: a clean filter, chosen by the folder's .gitattributes, ran on `git status`."""
    from chartbook import identity

    folder = tmp_path / "unpacked"
    folder.mkdir()
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/x"\n', encoding="utf-8")
    (folder / "README.md").write_text("# x\n", encoding="utf-8")
    (folder / ".gitattributes").write_text("* filter=evil\n", encoding="utf-8")
    _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", "x")
    marker = tmp_path / "ran"
    hook = tmp_path / "filter.sh"
    hook.write_text(f"#!/bin/sh\necho ran >> '{marker}'\ncat\n", encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    _git(folder, "config", "filter.evil.clean", str(hook))
    os.utime(folder / "README.md", (1_000_000_000, 1_000_000_000))  # its time changed: status reads it again
    identity._filters_emptied.clear()
    monkeypatch.delenv(config.TRUST_ENV_VAR, raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.chdir(folder)
    CliRunner().invoke(main, ["snapshot", "--as-is"])
    assert not marker.exists()


def test_a_count_below_zero_does_not_hide_the_setting(monkeypatch):
    from chartbook import identity

    monkeypatch.setenv("GIT_CONFIG_COUNT", "-1")
    environment = identity._git_environment()
    assert environment["GIT_CONFIG_COUNT"] == "1" and environment["GIT_CONFIG_KEY_0"] == "core.fsmonitor"
