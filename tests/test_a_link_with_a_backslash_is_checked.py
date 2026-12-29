r"""A link whose address has a backslash before ``#`` or ``_`` is the link Markdown takes it for, and its number is checked.

``[4.26%](#ten\_year)`` and ``[4.26%](\#ten_year)`` are links to
``#ten_year`` in Markdown, where a backslash before a sign of punctuation
is the sign alone, and a page shows them as links to the value. Someone
who writes LaTeX beside it types them (``\cbcheck`` takes ``\#`` and
``\_``). The check read no link in them: a number that was not the stored
one passed, and nothing said that it was not checked.
"""

from __future__ import annotations

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, crosslinks, hashing
from chartbook.cli import main

ESCAPED = [
    r"[{}%](#ten\_year)", r"[{}%](\#ten_year)", r"[{}%](\#ten\_year)", r"[{}%](cb:claim/curve\_slope#ten\_year)", r"[{}%](cb:claim/curve_slope\#ten_year)",
    r"[{}%](<#ten\_year>)", "[{}%][ten]\n\n[ten]: \\#ten\\_year",
]


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))

    def made(link: str):
        (tmp_path / "README.md").write_text("# Rates\n", encoding="utf-8", newline="\n")
        (tmp_path / "chartbook.toml").write_text(tomli_w.dumps({
            "project": {"id": "ann/rates", "name": "Rates", "description": "A small paper project.", "readme": "README.md"},
            "claims": {"curve_slope": {"name": "Level", "body": f"The 10-year yield was {link}", "data": {"ten_year": {"value": 4.37, "unit": "pct"}}}},
        }), encoding="utf-8", newline="\n")
        return tmp_path

    return made


def _check(folder):
    return CliRunner().invoke(main, ["run", "--check", "--project-dir", str(folder)], catch_exceptions=False)


@pytest.mark.parametrize("link", ESCAPED)
def test_a_number_that_is_not_the_stored_one_fails_behind_a_backslash(paper, link):
    wrong = _check(paper(link.format("4.26")))
    assert wrong.exit_code == 1 and "Value mismatch: prose wrote '4.26%', expected 4.37 pct" in wrong.output, wrong.output
    right = _check(paper(link.format("4.37")))
    assert right.exit_code == 0, right.output


@pytest.mark.parametrize("link", ESCAPED)
def test_the_link_is_read_as_markdown_reads_it(link):
    (found,) = crosslinks.extract_links(link.format("4.26"), owner_claim="curve_slope")
    assert (found.error, found.ref.kind, found.ref.name, found.ref.part, found.label) == (None, "claim", "curve_slope", "ten_year", "4.26%")
    # and its number is no part of what a review of the definition covers, as of any checked link
    assert crosslinks.without_checked_text(link.format("4.26"), owner_claim="curve_slope") == link.format("").replace("%", "", 1)


def test_a_reference_with_no_cb_is_still_said_behind_a_backslash(paper):
    said = _check(paper(r"[4.26%](claim/curve\_slope\#ten\_year)"))
    assert said.exit_code == 1 and "without cb: it is no link to one: nothing is checked" in said.output, said.output


def test_a_definition_is_the_same_under_either_spelling_of_a_refreshed_number():
    entry = {"name": "Level", "body": r"The yield was [4.26%](#ten\_year)", "data": {"ten_year": {"value": 4.26, "unit": "pct"}}}
    refreshed = {**entry, "body": r"The yield was [4.37%](#ten\_year)"}
    assert hashing.hash_asset_spec("claim", entry) == hashing.hash_asset_spec("claim", refreshed)
