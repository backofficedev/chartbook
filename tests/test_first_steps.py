"""What somebody meets in their first hour: a name with an accent as a table's key, and a second build of the site."""

import pytest
from click.testing import CliRunner

from chartbook.claims import _plain_key, parse_csv_payload
from chartbook.cli import main
from chartbook.identity import ID_COMPONENT_PATTERN
from chartbook.manifest import normalize_tags


@pytest.mark.parametrize("words, code", [("São Paulo", "sao_paulo"), ("S&P 500", "s_p_500"), ("東京", "code_1"), ("Baa-Aaa", "baa-aaa"), ("Łódź", "lodz"), ("Straße", "strasse"), ("ØRE", "ore")])
def test_a_key_that_is_no_part_of_an_address_is_refused_with_one_to_use(words, code):
    assert _plain_key(words) == code and ID_COMPONENT_PATTERN.match(code)
    if ID_COMPONENT_PATTERN.match(words):
        return
    with pytest.raises(ValueError, match="Add a column of short codes") as said:
        parse_csv_payload(f"city,rent\n{words},3\n", "city", where="[tables.rents]")
    assert repr(words) in str(said.value) and repr(code) in str(said.value)
    with pytest.raises(ValueError, match="part of an address") as said:
        parse_csv_payload(f"city,{words}\na,3\n", "city", where="[tables.rents]")
    assert repr(code) in str(said.value)


def test_a_second_build_replaces_the_site_and_asks_nothing(tmp_path, monkeypatch):
    """It asked each time whether to overwrite what ChartBook itself had written, and Enter meant no."""
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x"\nname = "X"\n', encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("# X\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path)
    first = CliRunner().invoke(main, ["docs", "build", "./docs"])
    assert first.exit_code == 0, first.output
    (tmp_path / "README.md").write_text("# X\n\nWritten since.\n", encoding="utf-8", newline="\n")
    result = CliRunner().invoke(main, ["docs", "build", "./docs"])
    assert result.exit_code == 0 and "overwrite" not in result.output, result.output
    assert any("Written since." in p.read_text(encoding="utf-8", errors="replace") for p in (tmp_path / "docs").rglob("*") if p.is_file())


def test_an_apostrophe_does_not_end_a_word_of_a_tag():
    assert normalize_tags(["driver's licences", "o'neill", "short-term funding"]) == ["Driver's Licences", "O'Neill", "Short-Term Funding"]
