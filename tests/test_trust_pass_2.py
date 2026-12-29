"""Trust, second pass: what `chartbook trust --forget`/`--render` leave trusted, a listed entry
whose folder became a link, a folder named in another Unicode form, and a NUL in a hand-edited path."""

import os
import shutil
import sys
import unicodedata
import warnings
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main
from chartbook.identity import clear_git_remote_cache


@pytest.fixture(autouse=True)
def _nothing_trusted(monkeypatch):
    monkeypatch.delenv("CHARTBOOK_TRUST", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv(config.UNTRUSTED_ENV_VAR, raising=False)
    monkeypatch.setattr(config, "_trust_values_warned", set())
    clear_git_remote_cache()
    yield
    clear_git_remote_cache()


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


def _trust(*arguments):
    return CliRunner().invoke(main, ["trust", *arguments])


class TestWhatStillTrustsIt:
    def test_forget_says_a_parent_folder_still_trusts_it(self, work, monkeypatch):
        child = work / "rates"
        child.mkdir()
        config.record_trust(work, "run")
        config.record_trust(child, "run")
        monkeypatch.chdir(child)
        result = _trust("--forget")
        assert result.exit_code == 0, result.output
        assert "No longer trusted" in result.output
        assert f"It is still trusted to run, by the entry for {work}" in result.output
        assert config.trust_of(child) == "run"

    def test_render_says_a_parent_folder_still_trusts_it_to_run(self, work, monkeypatch):
        child = work / "rates"
        child.mkdir()
        config.record_trust(work, "run")
        monkeypatch.chdir(child)
        result = _trust("--render")
        assert result.exit_code == 0, result.output
        assert result.output.startswith("Trusted to render: ")
        assert f"It is still trusted to run, by the entry for {work}" in result.output

    def test_forget_says_ci_still_trusts_it(self, work, monkeypatch):
        config.record_trust(work, "run")
        monkeypatch.chdir(work)
        monkeypatch.setenv("CI", "1")
        result = _trust("--forget")
        assert result.exit_code == 0, result.output
        assert "It is still trusted to run, by CI" in result.output

    def test_forget_says_nothing_more_when_nothing_else_trusts_it(self, work, monkeypatch):
        config.record_trust(work, "run")
        monkeypatch.chdir(work)
        result = _trust("--forget")
        assert result.exit_code == 0, result.output
        assert "still trusted" not in result.output

    def test_render_says_nothing_more_when_a_parent_trusts_it_to_render_only(self, work, monkeypatch):
        child = work / "rates"
        child.mkdir()
        config.record_trust(work, "render")
        result = _trust("--render", str(child))
        assert result.exit_code == 0, result.output
        assert "still trusted" not in result.output


@pytest.mark.skipif(os.name == "nt", reason="a symlink needs privileges on Windows")
def test_an_entry_whose_folder_became_a_link_is_forgotten_by_the_path_it_lists(work, monkeypatch):
    real = work / "mini"
    real.mkdir()
    link = work / "linkmini"
    config.record_trust(link, "run")  # recorded while it was a folder of its own; the record keeps the path
    link.symlink_to(real, target_is_directory=True)
    assert config.trust_of(link) is None  # a link carries no trust
    monkeypatch.chdir(work)
    result = _trust("--forget", "linkmini")
    assert result.exit_code == 0, result.output
    assert "No longer trusted: " in result.output
    assert config.read_trust() == []


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS matches a name in either Unicode form")
def test_a_folder_named_in_another_unicode_form_is_the_trusted_folder(work, monkeypatch):
    on_disk = work / unicodedata.normalize("NFD", "café")
    on_disk.mkdir()
    typed = work / unicodedata.normalize("NFC", "café")
    config.record_trust(typed, "run")
    monkeypatch.chdir(on_disk)
    assert config.trust_of(Path.cwd()) == "run"
    assert config.forget_trust(path=Path.cwd()) == 1


def test_a_nul_in_a_recorded_path_is_passed_over_naming_the_file(work):
    config.record_trust(work, "run")
    path = config.get_trust_path()
    path.write_text(path.read_text(encoding="utf-8") + '\n[[pipeline]]\npath = "/tmp/a\\u0000b"\nlevel = "run"\n', encoding="utf-8")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert config.trust_of(work) == "run"
    assert any(str(path) in str(w.message) and "passed over" in str(w.message) for w in caught)


@pytest.mark.skipif(os.name == "nt", reason="a symlink needs privileges on Windows")
def test_forget_through_a_link_and_dotdot_never_takes_the_parent_entry(work, monkeypatch):
    """`lnk/..` is, on disk, the folder above lnk's target, not `work` as its text says."""
    (work / "real" / "sub").mkdir(parents=True)
    (work / "lnk").symlink_to(work / "real" / "sub", target_is_directory=True)
    config.record_trust(work, "run")
    monkeypatch.chdir(work)
    result = _trust("--forget", "lnk/..")
    assert result.exit_code == 0, result.output
    assert "has no entry of its own in " in result.output and "trust.toml: nothing to take out." in result.output
    assert len(config.read_trust()) == 1


def test_a_nul_in_a_parent_part_of_a_recorded_path_does_not_stop_trust_or_forget(work, monkeypatch):
    config.record_trust(work / "other", "run")
    path = config.get_trust_path()
    path.write_text(path.read_text(encoding="utf-8") + '\n[[pipeline]]\npath = "/tmp/a\\u0000b/c"\nlevel = "run"\n', encoding="utf-8")
    (work / "real").mkdir()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert _trust(str(work / "real")).exit_code == 0
        result = _trust("--forget", str(work / "real"))
    assert result.exit_code == 0, result.output
    assert "No longer trusted: " in result.output
