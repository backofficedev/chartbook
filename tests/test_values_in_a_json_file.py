"""A claim's values may be a ``.json`` file, as a script that has a dict writes it: from the file to a project that cites it, and to the catalog."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from chartbook import claims, config, index
from chartbook.cli import main
from chartbook.manifest import load_manifest
from tests.test_claims_lock import _commit, _git, _write_toml

VALUES = {"ten_year": {"value": 4.26, "unit": "pct", "se": 0.1}, "days": 3, "path": [1.0, 2.5]}


def _typed(folder, *words):
    return CliRunner().invoke(main, [*words, "--project-dir", str(folder)])


@pytest.fixture
def rates(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    folder = tmp_path / "rates"
    folder.mkdir()
    _write_toml(folder / "chartbook.toml", {
        "project": {"id": "acme/rates"}, "claims": {"now": {"body": "The ten-year yield is {ten_year}.", "data_path": "./now.json"}},
    })
    for name, text in (("README.md", "# Rates\n"), ("now.json", json.dumps(VALUES))):
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    _git(folder, "init", "-q", "-b", "main")
    _commit(folder, "Rates")
    return folder


def test_they_are_read_from_a_snapshot_and_are_in_its_index(rates, tmp_path):
    """They were kept as ``data.toml``, which a project that cites them could not read: "is not valid TOML"."""
    made = _typed(rates, "snapshot")
    assert made.exit_code == 0, made.output
    note = tmp_path / "note"
    note.mkdir()
    _write_toml(note / "chartbook.toml", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/rates": {}}, "notes": {"now": {"path": "./now.md"}},
    })
    (note / "README.md").write_text("# Note\n", encoding="utf-8", newline="\n")
    (note / "now.md").write_text("# Now\n\nIt is [4.26%](cb:acme/rates:claim/now#ten_year).\n", encoding="utf-8", newline="\n")
    _git(note, "init", "-q", "-b", "main")
    _commit(note, "Note")

    said = " ".join(_typed(note, "run", "--check").output.split())
    assert "not pinned yet" in said and "Until then, no number that the text cites from it is checked." in said
    assert _typed(note, "lock", "inputs").exit_code == 0
    checked = _typed(note, "run", "--check")
    assert checked.exit_code == 0 and "Until then" not in checked.output, checked.output
    # The audit compared the number, and said "Nothing to audit", with the wrong one below it
    assert _typed(note, "audit").output.startswith("Audit of acme/note: OK (1 number linked in its text, and no claim or table of its own)")
    (note / "now.md").write_text("# Now\n\nIt is [4.31%](cb:acme/rates:claim/now#ten_year).\n", encoding="utf-8", newline="\n")
    checked = _typed(note, "run", "--check")
    assert checked.exit_code == 1 and "4.26" in checked.output, checked.output
    audited = _typed(note, "audit")
    assert audited.exit_code == 1 and audited.output.startswith("Audit of acme/note: FAILED (1 number linked in its text,"), audited.output

    records = {record["id"]: record for record in index.build_index(load_manifest(rates))["records"]}
    assert records["acme/rates:claim/now"]["values"]["ten_year"]["value"] == 4.26


def test_what_is_written_to_one_is_json(rates):
    claims.write("now", {**VALUES, "days": 4}, project_dir=rates)
    assert json.loads((rates / "now.json").read_text(encoding="utf-8")) == {**VALUES, "days": 4}
    assert "ten_year = 4.26 pct" in _typed(rates, "claims", "show", "now").output


def test_a_file_that_is_neither_is_named(rates):
    (rates / "now.json").write_text("{", encoding="utf-8", newline="\n")
    said = " ".join(_typed(rates, "claims", "show", "now").output.split())
    assert "now.json is not valid JSON" in said, said


def test_a_search_of_the_project_finds_its_keys(rates):
    """It found a claim by the keys of a ``.toml`` file, and by none of a ``.json`` one."""
    (rates / "chartbook.toml").write_text((rates / "chartbook.toml").read_text(encoding="utf-8").replace("The ten-year yield is {ten_year}.", "It is so."), encoding="utf-8", newline="\n")
    found = CliRunner().invoke(main, ["search", "ten_year", "--catalog", str(rates / "chartbook.toml")])
    assert "acme/rates:claim/now" in found.output, found.output
