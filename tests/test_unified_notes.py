"""Tests for Option B: unified [notes.*] supporting both .md notes and .ipynb notebooks."""

from __future__ import annotations

import json
from pathlib import Path

from tests.test_writer_react import stand_in_shell

from chartbook import check as check_mod
from chartbook import crosslinks, index as index_mod
from chartbook.manifest import load_manifest
from chartbook.search import search_records
from chartbook.writers.react import ReactWriter


def _sample_ipynb(markdown_text: str) -> str:
    return json.dumps(
        {
            "nbformat": 4,
            "nbformat_minor": 5,
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
            "cells": [
                {"cell_type": "markdown", "metadata": {}, "source": ["# CapEx Notebook Note\n", "\n", markdown_text]},
                {
                    "cell_type": "code",
                    "execution_count": 1,
                    "metadata": {},
                    "outputs": [{"name": "stdout", "output_type": "stream", "text": ["capex_ratio=5.15\n"]}],
                    "source": ["print('capex_ratio=5.15')"],
                },
            ],
        }
    )


def _write_pipeline(tmp_path: Path, claim_link_label: str) -> Path:
    proj = tmp_path / "pipe"
    (proj / "notes").mkdir(parents=True)
    (proj / "notes" / "exec.md").write_text("# Executive Note\n\nSee [CapEx Notebook Note](cb:note/nb_note).\n", encoding="utf-8")
    (proj / "notes" / "nb_note.ipynb").write_text(
        _sample_ipynb(f"Hyperscaler CapEx scaled [{claim_link_label}](cb:claim/capex#mult)."),
        encoding="utf-8",
    )
    (proj / "chartbook.toml").write_text(
        """
[project]
type = "pipeline"
id = "demo/unified"
name = "Unified Notes Demo"
version = "0.1.0"
description = "Demo"

[claims.capex]
name = "Hyperscaler CapEx scaled 5.15x"
body = "Scaled [5.15](#mult)x."
[claims.capex.data]
mult = { value = 5.15, unit = "ratio" }

[notes.exec]
name = "Executive Note"
description = "Markdown summary"
path = "./notes/exec.md"
collection = "outlook"
lead = true

[notes.nb_note]
description = "Notebook declared under [notes.*]"
path = "./notes/nb_note.ipynb"
collection = "outlook"
""".strip(),
        encoding="utf-8",
    )
    return proj


def test_unified_note_ipynb_manifest_index_prose_and_react(tmp_path: Path, monkeypatch):
    stand_in_shell(tmp_path, monkeypatch)
    proj = _write_pipeline(tmp_path, "5.15")
    manifest = load_manifest(base_dir=proj)
    assert manifest["notes"]["nb_note"]["name"] == "CapEx Notebook Note"

    idx = index_mod.build_index(manifest)
    by_id = {r["id"]: r for r in idx["records"]}
    nb_rec = by_id["demo/unified:note/nb_note"]
    assert nb_rec["format"] == "notebook"
    assert "docs" not in nb_rec

    prose = crosslinks.collect_record_prose(nb_rec, base_dir=proj)
    assert any("5.15" in text for _, text, _ in prose)

    # check.run_checks passes when the hard-coded number matches
    problems = check_mod.run_checks(manifest, proj, skip_outputs=True, not_built=set(), allow_untracked=True)
    assert not any("nb_note" in (p.message or "") for p in problems), problems

    # ReactWriter renders .ipynb note using notebook viewer assets + cb_links
    out_dir = tmp_path / "site"
    ReactWriter(index=idx, theme="pipeline").write(out_dir)
    site_js = (out_dir / "site.js").read_text(encoding="utf-8")
    assert '"format":"notebook"' in site_js
    assert '"cell_count":2' in site_js
    assert '"cells":true' in site_js
    assert '"collection":"outlook"' in site_js
    assert '"lead":true' in site_js
    nb_files = list((out_dir / "data" / "notebooks").glob("*.js"))
    assert len(nb_files) == 1

    # CLI search finds NoteCollection
    res = search_records(idx["records"], query="Executive", kinds=["note-collection"])
    assert res["total"] == 1
    assert res["items"][0]["kind"] == "note_collection"
    assert res["items"][0]["name"] == "Executive Note"


def test_unified_note_ipynb_catches_mismatched_claim_value(tmp_path: Path):
    proj = _write_pipeline(tmp_path, "9.99")
    manifest = load_manifest(base_dir=proj)
    problems = check_mod.run_checks(manifest, proj, skip_outputs=True, not_built=set(), allow_untracked=True)
    assert any(p.table == "notes.nb_note" and "9.99" in p.message for p in problems), problems


def test_check_crosslinks_ignores_code_cells_in_ipynb_notes(tmp_path: Path):
    proj = tmp_path / "proj"
    (proj / "notes").mkdir(parents=True)
    nb = {
        "cells": [
            {"cell_type": "code", "source": ['s = "cb:claim/does_not_exist"\n'], "outputs": []},
            {"cell_type": "markdown", "source": ["# Clean note\n\nNo broken links here."]},
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    (proj / "notes" / "code_cb.ipynb").write_text(json.dumps(nb), encoding="utf-8")
    (proj / "chartbook.toml").write_text(
        """
[project]
id = "demo/nb_cross"
name = "NB Crosslink"

[notes.code_cb]
name = "Code CB"
path = "./notes/code_cb.ipynb"
""".strip(),
        encoding="utf-8",
    )
    manifest = load_manifest(base_dir=proj)
    problems = check_mod.run_checks(manifest, proj, skip_outputs=True, not_built=set(), allow_untracked=True)
    assert not any("does_not_exist" in (p.message or "") for p in problems), problems


def test_non_finite_order_rejected_and_non_utf8_note_safe(tmp_path: Path):
    import pytest

    proj = tmp_path / "bad_order"
    (proj / "notes").mkdir(parents=True)
    (proj / "notes" / "n.md").write_bytes(b"# Note\n\nSmart quote \x93hello\x94\n")
    (proj / "chartbook.toml").write_text(
        """
[project]
id = "demo/bad"
name = "Bad"

[notes.n]
name = "N"
path = "./notes/n.md"
order = nan
""".strip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="finite number"):
        load_manifest(base_dir=proj)

    # Without order = nan, collect_record_prose must not crash on non-UTF-8 bytes
    (proj / "chartbook.toml").write_text(
        """
[project]
id = "demo/bad"
name = "Bad"

[notes.n]
name = "N"
path = "./notes/n.md"
""".strip(),
        encoding="utf-8",
    )
    rec = {"kind": "Note", "id": "demo/bad:note/n", "location": {"path": "./notes/n.md"}}
    assert crosslinks.collect_record_prose(rec, base_dir=proj) == []

