"""A ``cb:`` link in an asset's ``description`` is held to its value, at its own line, and names nothing in a staged folder that is not published."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from chartbook import tomlfile
from chartbook.cli import main
from tests.test_claims_lock import _commit, _git

MANIFEST = """\
[project]
id = "acme/p"
[claims.now]
body = "It is so."
data = { x = { value = 1.5, unit = "pct" } }
[claims.secret]
body = "It is so."
publish = false
data = { x = { value = 2.5, unit = "pct" } }
[files.one]
path = "./one.txt"
description = "It is [9.5%](cb:claim/now#x)."
docs = "It is [9.5%](cb:claim/now#x) here."
[files.two]
path = "./one.txt"
description = \"\"\"\\
It is [9.5%](cb:claim/now#x),
and [9.5%](cb:claim/now#x) again.\"\"\"
"""


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "p"
    folder.mkdir()
    for name, text in {"chartbook.toml": MANIFEST, "README.md": "# P\n", "one.txt": "x\n"}.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    _git(folder, "init", "-q", "-b", "main")
    _commit(folder, "First")
    return folder


def test_each_is_named_at_its_own_line(project):
    """With the same number in the description and in the write-up under it, neither had a line."""
    ran = CliRunner().invoke(main, ["run", "--check", "--json", "--project-dir", str(project)])
    problems = json.loads(ran.stdout)["result"]["problems"]
    assert [(one["field"], one["line"]) for one in problems] == [("description", 12), ("docs", 13), ("description", 17), ("description", 18)], ran.output


def test_a_staged_description_names_no_asset_that_is_not_published(project, tmp_path):
    """`--allow-unpublished-links` promises the link's words alone, and the staged chartbook.toml kept the name of the asset."""
    text = (project / "chartbook.toml").read_text(encoding="utf-8").replace("It is [9.5%](cb:claim/now#x).", "It is [2.5%](cb:claim/secret#x), see [Top](#top).")
    (project / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
    words = ["publish", "--project-dir", str(project), "--publish-dir", str(tmp_path / "out")]
    refused = CliRunner().invoke(main, words)
    assert refused.exit_code == 1 and "[files.one] description (line 1): links to unpublished asset 'claim/secret'" in refused.output, refused.output
    staged = CliRunner().invoke(main, [*words, "--allow-unpublished-links"])
    assert staged.exit_code == 0, staged.output
    (manifest,) = (tmp_path / "out").rglob("chartbook.toml")
    assert tomlfile.read(manifest)["files"]["one"]["description"] == "It is 2.5%, see [Top](#top)."
    assert "secret" not in manifest.read_text(encoding="utf-8")
