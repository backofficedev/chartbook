"""A number cited from a dependency that is not pinned yet is compared with nothing: the audit, the check and the list of unlinked numbers each say so."""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from chartbook import config
from chartbook.cli import main
from tests.test_claims_lock import _commit, _git, _write_toml


def _typed(folder, *words):
    return CliRunner().invoke(main, [*words, "--project-dir", str(folder)])


def _project(folder, manifest, **files):
    folder.mkdir()
    _write_toml(folder / "chartbook.toml", manifest)
    for name, text in {"README.md": "# A project\n", **files}.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    _git(folder, "init", "-q", "-b", "main")
    _commit(folder, "First")
    return folder


@pytest.fixture
def two(tmp_path, monkeypatch):
    """Two projects with a snapshot each, whose claim ``now`` has 1.5 and 2.5 pct."""
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    for name, value in (("alpha", 1.5), ("beta", 2.5)):
        folder = _project(tmp_path / name, {
            "project": {"id": f"acme/{name}"}, "claims": {"now": {"body": "It is so.", "data": {"x": {"value": value, "unit": "pct"}}}},
        })
        made = _typed(folder, "snapshot")
        assert made.exit_code == 0, made.output
    return tmp_path


def test_of_a_dependency_added_after_the_pins(two):
    """The audit said OK, of one number, and nothing of the other, which is wrong."""
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/alpha": {}}, "notes": {"n": {"path": "./n.md"}},
    }, **{"n.md": "Alpha is [1.5%](cb:alpha:claim/now#x).\n"})
    assert _typed(note, "lock", "inputs").exit_code == 0
    _write_toml(note / "chartbook.toml", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/alpha": {}, "acme/beta": {}}, "notes": {"n": {"path": "./n.md"}},
    })
    (note / "n.md").write_text("Alpha is [1.5%](cb:alpha:claim/now#x).\n\nBeta is [9.9%](cb:beta:claim/now#x).\n", encoding="utf-8", newline="\n")
    said = _typed(note, "audit").output
    assert said.startswith("Audit of acme/note: OK (1 number linked in its text, 1 more not compared, and no claim or table of its own)"), said
    assert "n.md:3: not checked: acme/beta is not pinned yet" in said and "`chartbook lock inputs` pins it." in said, said
    listed = " ".join(_typed(note, "claims", "unlinked").output.split())
    assert "1 citation has no stored value" in listed and "acme/beta is not pinned yet" in listed, listed

    assert _typed(note, "lock", "inputs").exit_code == 0
    pinned = _typed(note, "audit")
    assert pinned.exit_code == 1 and "not compared" not in pinned.output and "the data says '2.5%'" in pinned.output, pinned.output


def test_before_anything_is_pinned(two):
    """The audit said "Nothing to audit", of a note and of a paper that cite numbers."""
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/alpha": {}}, "notes": {"n": {"path": "./n.md"}},
    }, **{"n.md": "Alpha is [9.9%](cb:alpha:claim/now#x).\n"})
    paper = _project(two / "paper", {
        "project": {"id": "acme/paper", "tex_files": ["paper.tex"]}, "dependencies": {"acme/alpha": {}},
    }, **{"paper.tex": "\\documentclass{article}\\begin{document}\n\\cbcheck{9.9\\%}{alpha:claim/now\\#x}\n\\end{document}\n"})
    for folder, name in ((note, "note"), (paper, "paper")):
        said = _typed(folder, "audit").output
        assert said.startswith(f"Audit of acme/{name}: nothing checked (1 number cited in its text not compared, and no claim or table of its own)"), said
        assert "`chartbook lock inputs` pins it." in said, said
        assert "1 citation has no stored value" in " ".join(_typed(folder, "claims", "unlinked").output.split())


def test_of_one_claim_alone_the_numbers_of_its_own_text(two):
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/alpha": {}}, "notes": {"cites": {"path": "./n.md"}},
        "claims": {"cites": {"body": "Alpha is [9.9%](cb:alpha:claim/now#x)."}, "words": {"body": "Words."}},
    }, **{"n.md": "Alpha is [9.9%](cb:alpha:claim/now#x).\n"})
    assert _typed(note, "audit", "claim/cites").output.count("not checked: ") == 1
    assert "not checked: " not in _typed(note, "audit", "claim/words").output


def test_a_repository_not_fetched_here(two):
    """The check ended in OK, and said of the dependency alone that it was not checked."""
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "notes": {"n": {"path": "./n.md"}},
        "dependencies": {"acme/alpha": {"git": (two / "alpha").as_uri(), "mode": "results"}},
    }, **{"n.md": "Alpha is [9.9%](cb:alpha:claim/now#x).\n"})
    said = " ".join(_typed(note, "run", "--check").output.split())
    assert "has not been fetched here" in said and "Until then, no number that the text cites from it is checked." in said, said


def test_a_dependency_listed_with_nothing_pinned(two):
    """`chartbook lock inputs` lists one that has no snapshot yet: from then on the check said OK, with no word of it, and so did a snapshot."""
    _project(two / "late", {"project": {"id": "acme/late"}, "claims": {"now": {"body": "It is so.", "data": {"x": 1.0}}}})
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/late": {"path": "../late"}}, "notes": {"n": {"path": "./n.md"}},
    }, **{"n.md": "It is [9.9](cb:late:claim/now#x), and [8.8](cb:late:claim/now#x).\n"})
    refused = _typed(note, "lock", "inputs")
    assert refused.exit_code == 1 and (note / "chartbook.lock").is_file(), refused.output
    said = " ".join(_typed(note, "run", "--check").output.split())
    assert "not pinned yet" in said and "Until then, no number that the text cites from it is checked." in said, said
    assert "n.md:1: not checked: " in _typed(note, "audit").output
    _commit(note, "The lockfile")
    made = _typed(note, "snapshot")
    said = " ".join(made.output.split())
    assert made.exit_code == 0 and "2 numbers cited in n.md have no stored value here to be compared with, and the snapshot has them as written." in said, said


def test_a_snapshot_whose_numbers_cite_a_key_that_is_gone(two):
    """The check fails on it; the snapshot, of a project with no build script, was made with no word of it."""
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/alpha": {}}, "notes": {"n": {"path": "./n.md"}},
    }, **{"n.md": "Alpha is [1.5%](cb:alpha:claim/now#renamed).\n"})
    assert _typed(note, "lock", "inputs").exit_code == 0
    _commit(note, "The lockfile")
    assert _typed(note, "run", "--check").exit_code == 1
    said = " ".join(_typed(note, "snapshot").output.split())
    assert "1 number cited in n.md has no stored value here to be compared with, and the snapshot has it as written. To see it:" in said, said


def test_of_a_linked_folder_the_numbers_are_compared(two):
    """The check said that no number is checked of a dependency that is linked and not pinned, and named the wrong one below."""
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "dependencies": {"acme/alpha": {}}, "notes": {"n": {"path": "./n.md"}},
    }, **{"n.md": "Alpha is [9.9%](cb:alpha:claim/now#x).\n"})
    linked = _typed(note, "link", "acme/alpha", str(two / "alpha"))
    assert linked.exit_code == 0, linked.output
    said = " ".join(_typed(note, "run", "--check").output.split())
    assert "not pinned yet" in said and "the data says '1.5%'" in said and "Until then" not in said, said


@pytest.mark.parametrize("mode", ["", "results"])
def test_of_a_pinned_repository_that_another_machine_has_not_fetched(two, tmp_path, monkeypatch, mode):
    """The check said that no number is checked, and named the wrong one below: a value that is pinned is read from the store."""
    note = _project(two / "note", {
        "project": {"id": "acme/note"}, "notes": {"n": {"path": "./n.md"}},
        "dependencies": {"acme/alpha": {"git": (two / "alpha").as_uri(), **({"mode": mode} if mode else {})}},
    }, **{"n.md": "Alpha is [9.9%](cb:alpha:claim/now#x).\n"})
    assert _typed(note, "lock", "inputs").exit_code == 0
    monkeypatch.setenv("CHARTBOOK_GIT_CACHE", str(tmp_path / "another"))
    said = " ".join(_typed(note, "run", "--check").output.split())
    assert "has not been fetched here" in said and "the data says '1.5%'" in said and "no number that the text cites" not in said, said
    of_the_store = "Until then, a number that the text cites from it is checked only where the store has its value."
    assert (of_the_store in said) == bool(mode), said
    # And with a store that has no value: passed over for results, and said; a problem for the other
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another store"))
    checked = _typed(note, "run", "--check")
    said = " ".join(checked.output.split())
    assert (checked.exit_code == 0 and of_the_store in said) if mode else (checked.exit_code == 1 and "cannot load" in said), said
