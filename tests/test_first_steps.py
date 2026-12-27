"""What somebody meets in their first hour: a name with an accent as a table's key, and a second build of the site."""

import pytest
from click.testing import CliRunner

from chartbook.claims import _plain_key, parse_csv_payload
from chartbook.cli import main
from chartbook.identity import ID_COMPONENT_PATTERN


@pytest.mark.parametrize("words, code", [("São Paulo", "sao_paulo"), ("S&P 500", "s_p_500"), ("東京", "code_1"), ("Baa-Aaa", "baa-aaa")])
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


def test_a_second_build_answered_with_enter_says_that_nothing_was_built(tmp_path, monkeypatch):
    (tmp_path / "chartbook.toml").write_text('[project]\nid = "acme/x"\nname = "X"\n', encoding="utf-8", newline="\n")
    (tmp_path / "README.md").write_text("# X\n", encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path)
    first = CliRunner().invoke(main, ["docs", "build", "./docs"])
    assert first.exit_code == 0, first.output
    before = (tmp_path / "docs" / "index.html").read_bytes()
    result = CliRunner().invoke(main, ["docs", "build", "./docs"], input="\n")
    assert result.exit_code == 0 and "Nothing was built" in result.output
    assert (tmp_path / "docs" / "index.html").read_bytes() == before


def test_the_store_that_has_it_is_added_and_takes_no_others_place(monkeypatch):
    """``CHARTBOOK_STORE`` is read in place of every store of the catalog: with one dependency in each of two, it sent its reader in circles."""
    from chartbook.store import other_store_said

    monkeypatch.delenv("CHARTBOOK_STORE", raising=False)
    assert "chartbook store add NAME FOLDER" in other_store_said() and "CHARTBOOK_STORE" not in other_store_said(one=False)
    monkeypatch.setenv("CHARTBOOK_STORE", "/team")
    assert other_store_said(one=False) == "point CHARTBOOK_STORE at the one that has them"
