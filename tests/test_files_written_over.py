"""Writing over a file that a person keeps (``chartbook.replacing``): through a link, read-only, and in a folder that takes no new file."""

import os
import stat
import sys

import pytest
from click.testing import CliRunner

from chartbook import replacing
from chartbook.cli import main


def test_an_appendix_that_is_a_link_is_written_where_the_link_leads(tmp_path):
    """A paper's folder links to the copy that Overleaf or Dropbox keeps: the link stayed, and its file is the one that is read."""
    manifest = '[project]\nid = "acme/paper"\nname = "Paper"\n[claims.growth]\nbody = "Growth was [2.5%](#latest)."\n[claims.growth.data]\nlatest = { value = 2.5, unit = "pct" }\n'
    (tmp_path / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    # One citation: a paper that cites nothing is no pass, and no appendix is asked of it
    (tmp_path / "paper.tex").write_text("Growth was \\cbcheck{2.5\\%}{claim/growth\\#latest}.\n", encoding="utf-8", newline="\n")
    kept, link = tmp_path / "synced.tex", tmp_path / "appendix.tex"
    kept.write_text("old\n", encoding="utf-8", newline="\n")
    try:
        link.symlink_to(kept)
    except OSError:
        pytest.skip("no links for this user on Windows")
    result = CliRunner().invoke(main, ["claims", "check-tex", str(tmp_path / "paper.tex"), "--appendix", str(link), "--project-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert link.is_symlink() and kept.read_text(encoding="utf-8") != "old\n"


@pytest.mark.skipif(sys.platform != "win32" and hasattr(os, "geteuid") and os.geteuid() == 0, reason="root may write any file")
class TestWhatMayNotBeWritten:
    def test_a_file_that_is_read_only_is_left_alone(self, tmp_path):
        file = tmp_path / "a.md"
        file.write_text("mine", encoding="utf-8")
        file.chmod(0o444)
        with pytest.raises(PermissionError):
            replacing.write_whole(file, b"new")
        assert file.read_text(encoding="utf-8") == "mine" and os.listdir(tmp_path) == ["a.md"]
        file.chmod(0o644)

    @pytest.mark.skipif(sys.platform == "win32", reason="Windows has no folder that takes no new file by its mode")
    def test_a_file_in_a_folder_that_takes_no_new_one_is_written(self, tmp_path):
        file = tmp_path / "shared" / "a.md"
        file.parent.mkdir()
        file.write_text("old", encoding="utf-8")
        file.parent.chmod(0o555)
        try:
            replacing.write_whole(file, b"new")
        finally:
            file.parent.chmod(0o755)
        assert file.read_bytes() == b"new"

    def test_what_did_not_take_its_place_can_be_removed(self, tmp_path, monkeypatch):
        """Windows does not replace a read-only file, and does not remove one either: the copy with its mode stayed beside it for good."""
        source, target = tmp_path / "a.tmp", tmp_path / "a.toml"
        source.write_text("new", encoding="utf-8")
        target.write_text("old", encoding="utf-8")
        target.chmod(0o444)

        def refused(*_):
            raise PermissionError(13, "Access is denied")

        monkeypatch.setattr(replacing, "replace_when_let", refused)
        with pytest.raises(PermissionError):
            replacing.rewrite_when_let(source, target)
        assert source.stat().st_mode & stat.S_IWUSR and not target.stat().st_mode & stat.S_IWUSR
        target.chmod(0o644)
