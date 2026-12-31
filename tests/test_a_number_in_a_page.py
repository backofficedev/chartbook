"""A number cited in the text of a page: read as its reader sees it, and said by a site's build where it is wrong."""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from chartbook import check, crosslinks
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.units import check_prose_match, parse_prose_value


@pytest.mark.parametrize(("label", "seen"), [
    ("**5.02%**", "5.02%"), ("*5.02%*", "5.02%"), ("_5.02_%", "5.02%"), ("***5.02%***", "5.02%"), ("`5.02%`", "5.02%"), (r"5.02\%", "5.02%"), ("**&minus;5.02%**", "\u22125.02%"),
    ("5.02%", "5.02%"), ("0.42***", "0.42***"), ("beta_1", "beta_1"), ("AR(1)", "AR(1)"), ("<del>5.01</del>", "<del>5.01</del>"), ("*<b>5</b>*", "*<b>5</b>*"),
])
def test_a_label_is_read_as_its_reader_sees_it(label, seen):
    assert crosslinks.text_shown(label) == seen


def test_a_number_in_one_character_is_a_number_and_the_two_of_r_squared_is_none():
    """`[½](#n)` passed for any value, as words do; and `[R²](#fit)` was refused for mixing digits and words."""
    assert not check_prose_match(5, "½").ok and not check_prose_match(5, "5½").ok
    assert parse_prose_value("R²").kind == "prose" and parse_prose_value("the adjusted R²").kind == "prose"
    assert parse_prose_value("10²").kind != "prose" and parse_prose_value("²").kind != "prose"


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/w"\nname = "W"\n[claims.n]\nname = "N"\nbody = "It is [**5.02%**](#peak)."\n'
        '[claims.n.data]\npeak = { value = 5.02, unit = "pct" }\n[notes.memo]\nname = "Memo"\npath = "./memo.md"\n', encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# W\n\n[`5.02%`](cb:claim/n#peak) and *[_502_](cb:claim/n#peak?as=bps)*.\n", encoding="utf-8")
    (tmp_path / "memo.md").write_text("# Memo\n\n[5.02%](cb:claim/n#peak).\n", encoding="utf-8")
    return tmp_path


def test_emphasis_round_a_right_number_is_no_fault(project):
    manifest = load_manifest(project)
    assert check.check_claims(manifest, project, allow_untracked=True) == [] and check.wrong_numbers(manifest, project) == []
    (project / "memo.md").write_text("# Memo\n\n[**5.03%**](cb:claim/n#peak), [2](cb:claim/n#no).\n", encoding="utf-8")
    (wrong,) = check.wrong_numbers(manifest, project)  # a part that is not there is a broken link, not a wrong number
    assert "[**5.03%**]" in wrong.message and "the data says '5.02%'" in wrong.message


def test_a_link_that_is_its_own_label_is_no_number(project):
    """`<cb:claim/n#k10>` was refused for the digits of its address."""
    file = project / "chartbook.toml"
    file.write_text(file.read_text(encoding="utf-8").replace("[claims.n.data]\n", "[claims.n.data]\nk10 = 7\n"), encoding="utf-8")
    (project / "memo.md").write_text("# Memo\n\n<cb:claim/n#k10> and [cb:claim/n#k10](cb:claim/n#k10)\n", encoding="utf-8")
    assert check.check_claims(load_manifest(project), project, allow_untracked=True) == []


@pytest.mark.parametrize("writer", ["react", "sphinx", "mkdocs"])
def test_a_site_build_says_once_that_numbers_are_wrong(project, writer, monkeypatch):
    """`chartbook docs build` published a wrong number, and said nothing."""
    monkeypatch.setenv("CHARTBOOK_SITE_WRITER", writer)
    monkeypatch.delenv("CHARTBOOK_SITE_THEME", raising=False)
    monkeypatch.setattr("chartbook.build_docs._generate_docs_react", lambda **_: None)
    monkeypatch.setattr("chartbook.build_docs._generate_docs_mkdocs", lambda **_: None)
    monkeypatch.setattr("chartbook.build_docs._write_sphinx_project", lambda **_: None)
    monkeypatch.setattr("chartbook.build_docs.run_sphinx_build", lambda _: None)
    monkeypatch.chdir(project)
    said = CliRunner().invoke(main, ["docs", "build"])
    assert said.exit_code == 0 and "cited" not in said.output, said.output
    (project / "memo.md").write_text("# Memo\n\n[5.03%](cb:claim/n#peak), [5](cb:claim/n#peak), [6](cb:claim/n#peak).\n", encoding="utf-8")
    said = CliRunner().invoke(main, ["docs", "build"])
    assert said.exit_code == 0 and said.output.count("cited") == 1, said.output
    assert "2 numbers cited in memo.md are not the stored ones.\nTo see each:\n  chartbook run --check\n" in said.output, said.output
