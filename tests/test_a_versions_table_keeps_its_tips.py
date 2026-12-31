"""A snapshot's own site says of each checked number of a LaTeX table what was said when it was made."""

import json

import pytest

from chartbook import index, snapshot
from chartbook.identity import read_version_file
from chartbook.manifest import load_manifest

from tests.test_numbers_from_claim_to_page import CLAIM, _commit, _git, _project, _write_toml

TABLE = "\\begin{tabular}{lr}\nN & \\cbcheck{600}{acme/rates:claim/n\\#n} \\\\\nM & \\cbcheck{1}{claim/m\\#m} \\\\\n\\end{tabular}\n"


@pytest.fixture
def laid(tmp_path):
    """A paper whose table cites another pipeline, as a catalog lays its snapshot out to build its site."""
    from click.testing import CliRunner

    from chartbook.cli import main

    up = _project(tmp_path / "up", claims=CLAIM)
    _git(up, "init", "--quiet", "-b", "main")
    _commit(up, "init")
    down = tmp_path / "down"
    down.mkdir()
    _write_toml(down / "chartbook.toml", {
        "project": {"id": "acme/paper"},
        "dependencies": {"acme/rates": {"git": up.as_uri(), "mode": "results"}},
        "claims": {"m": {"body": "M is [1](#m).", "data": {"m": 1}}},
        "tables": {"t": {"path": "t.tex"}},
    })
    (down / "README.md").write_text("# Paper\n", encoding="utf-8", newline="\n")
    (down / ".gitignore").write_text("chartbook.lock\n", encoding="utf-8", newline="\n")  # so a version has none
    (down / "t.tex").write_text(TABLE, encoding="utf-8", newline="\n")
    pinned = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(down)])
    assert pinned.exit_code == 0, pinned.output
    _git(down, "init", "--quiet", "-b", "main")
    _commit(down, "init")
    folder = snapshot.materialize(snapshot.make(down).snapshot, tmp_path / "laid", data=False).folder
    assert read_version_file(folder) and not (folder / "chartbook.lock").exists()
    return folder


def _tips(folder):
    record = next(r for r in index.build_index(load_manifest(folder))["records"] if r["id"] == "acme/paper:table/t")
    return [cell.get("tip") for row in record["tex"]["rows"] for cell in row["cells"] if "check" in cell]


def test_the_tips_are_the_ones_of_the_snapshot(laid):
    assert _tips(laid) == ["acme/rates:claim/n#n = 600 (checked)", "claim/m#m = 1 (checked)"]


@pytest.mark.parametrize("spoil", ["no index", "another table"])
def test_with_none_to_take_a_number_of_another_pipeline_has_no_tip(laid, spoil):
    saved = laid / "_chartbook" / "index.json"
    if spoil == "no index":
        saved.unlink()
    else:
        stored = json.loads(saved.read_text(encoding="utf-8"))
        next(r for r in stored["records"] if r["id"] == "acme/paper:table/t")["tex"]["rows"].pop()
        saved.write_text(json.dumps(stored), encoding="utf-8", newline="\n")
    assert _tips(laid) == [None, "claim/m#m = 1 (checked)"]
