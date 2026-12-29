"""Which links hold a number to its stored value, and how a wrong one is said: six things decided together.

- A number linked to a whole claim, ``[4.26%](cb:claim/curve_slope)``, looked
  checked and was held to nothing. It fails, with the claim's keys and the
  link to write. Words linked to a claim are a reference, and pass.
- An HTML anchor, ``<a href="#ten_year">4.26%</a>``, was not read. It is
  read as the Markdown link of the same address and text.
- A dependency added as ``rates`` with the ID ``ann/rates`` is named by
  either in a link; by its ID it was refused.
- A stored float is printed without the noise of binary arithmetic.
- Problems are listed in one order by ``chartbook run --check`` and
  ``chartbook audit``: chartbook.toml, then the notes, then the paper.
- A claim's text that TOML writes with escapes has its line.
"""

from __future__ import annotations

import json
import subprocess

import pytest
from click.testing import CliRunner

from chartbook import config, crosslinks, units
from chartbook.cli import main
from chartbook.refs import parse_asset_ref

MANIFEST = """\
[project]
id = "ann/paper"
name = "Paper"
description = "A small paper project."
readme = "README.md"
tex_files = ["paper/main.tex"]

[notes.outlook]
name = "Outlook"
path = "notes/outlook.md"

[notes.again]
name = "Again"
path = "again.md"

[claims.curve_slope]
name = "Curve slope"
body = BODY

[claims.curve_slope.data]
ten_year = { value = 4.26, unit = "pct" }
slope = { value = 57.46, unit = "bps" }
real = { value = 3.5746000000000007, unit = "pct" }

[claims.curve_slope.data.fit]
beta = 0.42
"""
BODY = "The ten-year yield was [4.26%](#ten_year) and the slope [57 bps](#slope)."
PAPER = "\\documentclass{article}\n\\begin{document}\nThe yield was \\cbcheck{4.26\\%}{claim/curve_slope\\#ten_year}.\n\\end{document}\n"


def _git(folder, *args):
    subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.invalid", *args], cwd=folder, check=True, capture_output=True)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))

    def made(note: str = "Nothing.", *, body: str = BODY, again: str = "Nothing.", paper: str = PAPER, body_as: str = ""):
        folder = tmp_path / "proj"
        folder.mkdir()
        texts = {
            "chartbook.toml": MANIFEST.replace("BODY", body_as or json.dumps(body)), "README.md": "# Paper\n",
            "notes/outlook.md": f"# Outlook\n\n{note}\n", "again.md": f"# Again\n\n{again}\n", "paper/main.tex": paper,
        }
        for name, text in texts.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        _git(folder, "init", "--quiet", "-b", "main")
        _git(folder, "add", "-A")
        _git(folder, "commit", "--quiet", "-m", "The paper")
        monkeypatch.chdir(folder)
        return folder

    return made


def _run(*arguments):
    return CliRunner().invoke(main, list(arguments), catch_exceptions=False)


def _problems(*arguments) -> list:
    return json.loads(_run(*arguments, "--json").stdout)["result"]["problems"]


# A number linked to a whole claim


@pytest.mark.parametrize(("link", "write"), [
    ("[4.26%](cb:claim/curve_slope)", "Write [4.26%](cb:claim/curve_slope#ten_year)."),
    ("[57 bps](cb:claim/curve_slope)", "Write [57 bps](cb:claim/curve_slope#slope)."),
    ("[**4.26%**](cb:claim/curve_slope)", "Write [**4.26%**](cb:claim/curve_slope#ten_year)."),
    ("[1.5](cb:claim/curve_slope)", "Write [1.5](cb:claim/curve_slope#KEY)."),
    ("[4.26%](cb:ann/paper:claim/curve_slope)", "Write [4.26%](cb:ann/paper:claim/curve_slope#ten_year)."),
])
def test_a_number_linked_to_a_whole_claim_fails_with_its_keys_and_the_link_to_write(project, link, write):
    project(f"The yield was {link}.")
    checked = _run("run", "--check")
    assert checked.exit_code == 1, checked.output
    said = f"notes/outlook.md:3: {link}: a number linked to a whole claim is checked against nothing: name the value it is, with #KEY after the claim's name. Its keys: ten_year, slope, real, fit. {write}"
    assert said in checked.output, checked.output
    audited = _run("audit")
    assert audited.exit_code == 1 and said in audited.output, audited.output
    (problem,) = _problems("run", "--check")
    assert (problem["line"], problem["fault"], problem["cited"]) == (3, "link", link[1:link.index("]")]), problem


def test_a_number_linked_to_its_own_whole_claim_fails_in_the_claim_s_text(project):
    project(body="The yield was [4.26%](cb:claim/curve_slope).")
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "is checked against nothing" in checked.output and "Write [4.26%](cb:claim/curve_slope#ten_year)." in checked.output, checked.output
    assert _run("audit").exit_code == 1


@pytest.mark.parametrize("link", [
    "[the slope claim](cb:claim/curve_slope)", "[Curve slope](cb:claim/curve_slope)", "<cb:claim/curve_slope>", "[4.26%](cb:claim/curve_slope#ten_year)",
    "[AR(1) fit](cb:claim/curve_slope)", "[December 2025](cb:claim/curve_slope)",
])
def test_words_linked_to_a_whole_claim_are_a_reference(project, link):
    project(f"See {link}.")
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output
    assert _run("audit").exit_code == 0


def test_a_number_checked_against_a_whole_claim_in_the_paper_fails(project):
    project(paper=PAPER.replace("\\#ten_year", ""))
    checked = _run("run", "--check")
    assert checked.exit_code == 1, checked.output
    assert "paper/main.tex:3: \\cbcheck{4.26\\%}{claim/curve_slope}: \\cbcheck ref 'claim/curve_slope' must include a '#part' to check a value." in checked.output, checked.output
    assert _run("audit").exit_code == 1


# An HTML anchor


@pytest.mark.parametrize(("anchor", "said"), [
    ('<a href="cb:claim/curve_slope#ten_year">4.31%</a>', "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
    ("<a href='cb:claim/curve_slope#ten_year'>4.31%</a>", "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
    ('<a class="n" href="cb:claim/curve_slope#ten_year" title="a > b"><b>4.31%</b></a>', "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
    ('<A HREF="cb:claim/curve_slope#ten_year">4.31&#37;</A>', "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
    ('<a href="cb:claim/curve_slope#ten_yaer">4.26%</a>', "ten_yaer"),
    ('<a href="cb:claims/curve_slope#ten_year">4.26%</a>', "Unknown kind 'claims'"),
    ('<a href="cb:claim/curve_slop#ten_year">4.26%</a>', "claim 'curve_slop' is not declared"),
    ('<a href="cb:claim/curve_slope">4.26%</a>', "is checked against nothing: name the value it is, with #KEY after the claim's name. Its keys: ten_year, slope, real, fit. Write [4.26%](cb:claim/curve_slope#ten_year)."),
    ('<div>\n<a href="cb:claim/curve_slope#ten_year">4.31%</a>\n</div>', "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
])
def test_an_html_anchor_in_a_note_fails_where_the_markdown_link_would(project, anchor, said):
    project(f"The yield was {anchor}.")
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and said in checked.output, checked.output
    assert "notes/outlook.md:" in checked.output
    audited = _run("audit")
    assert audited.exit_code == 1 and said in audited.output, audited.output


def test_a_stale_html_anchor_is_said_as_it_is_written_with_what_to_write(project):
    anchor = '<a href="cb:claim/curve_slope#ten_year">4.31%</a>'
    project(f"The yield was {anchor}.")
    assert f"notes/outlook.md:3: {anchor}: Value mismatch" in _run("run", "--check").output
    (problem,) = _problems("run", "--check")
    assert (problem["line"], problem["position"], problem["cited"], problem["expected"], problem["fault"], problem["ref"]) == (
        3, 15 + len('<a href="cb:claim/curve_slope#ten_year">'), "4.31%", "4.26%", "value", "ann/paper:claim/curve_slope#ten_year",
    ), problem


@pytest.mark.parametrize("text", [
    'The yield was <a href="cb:claim/curve_slope#ten_year">4.26%</a>, <a href="cb:claim/curve_slope#ten_year"><b>4.3%</b></a>.',
    'See <a href="cb:claim/curve_slope">the slope claim</a> and <a href="https://example.invalid/#ten_year">9.99%</a>.',
    'In code: `<a href="cb:claim/curve_slope#ten_year">9.99%</a>`.',
    'As text: \\<a href="cb:claim/curve_slope#ten_year">9.99%\\</a>.',
    'A block of code:\n\n    <a href="cb:claim/curve_slope#ten_year">9.99%</a>\n\nand a fence:\n\n```html\n<a href="cb:claim/curve_slope#ten_year">9.99%</a>\n```',
    '<!-- <a href="cb:claim/curve_slope#ten_year">9.99%</a> -->',
])
def test_an_html_anchor_that_is_right_or_is_no_anchor_passes(project, text):
    project(text)
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output
    assert _run("audit").exit_code == 0


def test_an_html_anchor_in_a_claim_s_own_text_is_checked(project):
    project(body='The ten-year yield was <a href="#ten_year">4.31%</a> and the slope <a href="#slope">57 bps</a>.')
    checked = _run("run", "--check")
    assert checked.exit_code == 1, checked.output
    assert "<a href=\"#ten_year\">4.31%</a>: Value mismatch: prose wrote '4.31%', expected 4.26 pct." in checked.output, checked.output
    assert "57 bps" not in checked.output
    audited = _run("audit")
    assert audited.exit_code == 1 and "1 value written is not the stored one" in audited.output, audited.output


def test_an_html_anchor_is_the_markdown_link_to_every_reader_of_links():
    text = 'The yield was <a href="#ten_year">4.26%</a>, see <a href="#ten_year">the yield</a>.'
    first, second = crosslinks.extract_links(text, owner_claim="curve_slope", html_anchors=True)
    assert (first.style, first.raw_href, first.label, first.written, str(first.ref)) == ("html", "#ten_year", "4.26%", '<a href="#ten_year">4.26%</a>', "claim/curve_slope#ten_year")
    assert crosslinks.label_is_checked(first) and not crosslinks.label_is_checked(second)
    assert crosslinks.as_written(first) == '<a href="#ten_year">4.26%</a>'
    # What a review of the definition covers leaves the checked number out, as it does of [4.26%](#ten_year)
    assert crosslinks.without_checked_text(text, owner_claim="curve_slope") == 'The yield was <a href="#ten_year"></a>, see <a href="#ten_year">the yield</a>.'
    # What rewrites a page's Markdown links is given none of them
    assert crosslinks.extract_links(text, owner_claim="curve_slope") == []


# A dependency by its key or by its pipeline ID


def test_a_reference_by_a_dependency_s_id_is_read_as_one_by_its_key():
    dependencies = {"rates": {"id": "ann/rates"}, "ann/fred": {}}
    by_id, by_key = parse_asset_ref("ann/rates:claim/x#k"), parse_asset_ref("rates:claim/x#k")
    assert crosslinks.by_its_key(by_id, dependencies) == by_key == crosslinks.by_its_key(by_key, dependencies)
    for ref in (by_id, by_key):
        qualified, error = crosslinks.qualify_ref(ref, "ann/paper", dependencies)
        assert error is None and str(qualified) == "rates:claim/x#k", (qualified, error)
    # Any other reference is as it was: one of this pipeline, a dependency with one name, a pipeline that is none
    for other in ("claim/x#k", "ann/fred:claim/x#k"):
        assert crosslinks.by_its_key(parse_asset_ref(other), dependencies) == parse_asset_ref(other)
    assert "is not declared in [dependencies]" in str(crosslinks.qualify_ref(parse_asset_ref("ann/other:claim/x#k"), "ann/paper", dependencies)[1])


def test_a_link_names_a_dependency_by_its_key_or_by_its_id(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    up, down = tmp_path / "rates", tmp_path / "paper"
    for folder, manifest, note in (
        (up, '[project]\nid = "ann/rates"\nname = "Rates"\ndescription = "Rates."\nreadme = "README.md"\n\n[claims.x]\nname = "X"\nbody = "The level was [4.26%](#k)."\n\n'
             '[claims.x.data]\nk = { value = 4.26, unit = "pct" }\n', None),
        (down, '[project]\nid = "ann/paper"\nname = "Paper"\ndescription = "Paper."\nreadme = "README.md"\n\n[notes.outlook]\nname = "Outlook"\npath = "outlook.md"\n',
         "# Outlook\n\nBy its ID [4.26%](cb:ann/rates:claim/x#k) and by its key [4.26%](cb:rates:claim/x#k).\n"),
    ):
        folder.mkdir()
        (folder / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
        (folder / "README.md").write_text("# It\n", encoding="utf-8", newline="\n")
        if note:
            (folder / "outlook.md").write_text(note, encoding="utf-8", newline="\n")
        _git(folder, "init", "--quiet", "-b", "main")
        _git(folder, "add", "-A")
        _git(folder, "commit", "--quiet", "-m", "It")
    monkeypatch.chdir(up)
    snapshot = _run("snapshot", "--as-is")
    assert snapshot.exit_code == 0, snapshot.output
    monkeypatch.chdir(down)
    added = _run("add", "ann/rates", "--as", "rates")
    assert added.exit_code == 0 and '"rates" = { id = "ann/rates" }' in added.output, added.output
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output
    assert _run("audit").exit_code == 0
    # Held to the stored value by either name
    (down / "outlook.md").write_text("# Outlook\n\nBy its ID [4.99%](cb:ann/rates:claim/x#k) and by its key [4.98%](cb:rates:claim/x#k).\n", encoding="utf-8", newline="\n")
    checked = _run("run", "--check")
    assert checked.exit_code == 1, checked.output
    for wrong in ("outlook.md:3: [4.99%](cb:ann/rates:claim/x#k): Value mismatch: prose wrote '4.99%', expected 4.26 pct.",
                  "outlook.md:3: [4.98%](cb:rates:claim/x#k): Value mismatch: prose wrote '4.98%', expected 4.26 pct."):
        assert wrong in checked.output, checked.output
    audited = _run("audit")
    assert audited.exit_code == 1 and "cb:ann/rates:claim/x#k): Value mismatch" in audited.output, audited.output
    assert {problem["ref"] for problem in _problems("run", "--check")} == {"rates:claim/x#k"}


# A stored float, in its shortest honest form


@pytest.mark.parametrize(("stored", "shown"), [
    (3.5746000000000007, "3.5746"), (0.1 + 0.2, "0.3"), (-(0.1 + 0.2), "-0.3"), (2.675000000000001, "2.675"), (sum([0.1] * 10), "1.0"),
    (2.9999999999999997e-20, "3e-20"),
    # Real digits are never dropped
    (4.26, "4.26"), (1.00000000000001, "1.00000000000001"), (1 / 3, "0.3333333333333333"), (123456789.12345679, "123456789.12345679"),
    (1.2345678901234567, "1.2345678901234567"), (1e22, "1e+22"), (0.0, "0.0"),
    # What is no float is as it is
    (5, "5"), ("n/a", "n/a"), (True, "True"),
])
def test_a_stored_float_is_shown_without_binary_noise_and_with_every_real_digit(stored, shown):
    assert units.as_stored(stored) == shown
    if isinstance(stored, float) and stored:
        assert abs(float(shown) - stored) <= abs(stored) * 1e-13


def test_every_message_shows_a_stored_float_without_noise(project):
    noisy = 3.5746000000000007
    assert units.check_prose_match(noisy, "3.58%", stored_unit="pct").message == "Value mismatch: prose wrote '3.58%', expected 3.57 pct (exact 3.5746 pct, stored 3.5746 pct)."
    assert "If 0.3 is a share, store its unit with it: { value = 0.3, unit = \"decimal\" }." in units.check_prose_match(0.1 + 0.2, "30%").message
    assert units.check_bounds(-(0.1 + 0.2), bounds="nonnegative") == "value -0.3 violates bounds = 'nonnegative' (< 0)"
    assert units.check_bounds(0.1 + 0.2, range_spec={"max": 0.2}) == "value 0.3 exceeds range.max (0.2)"
    assert units.check_bounds(0.1 + 0.2, range_spec={"min": 0.5}) == "value 0.3 is below range.min (0.5)"
    assert "0000000" not in units.check_bounds(100 * (1.1 + 2.2), unit="pct", bounds="probability")
    project("The real yield was [3.58%](cb:claim/curve_slope#real).")
    for command in (("run", "--check"), ("audit",)):
        said = _run(*command).output
        assert "(exact 3.5746 pct, stored 3.5746 pct)" in said and "3.5746000000000007" not in said, said
    shown = _run("claims", "show", "curve_slope").output
    assert "real = 3.5746 pct" in shown and "3.5746000000000007" not in shown, shown
    # --json keeps the value as it is stored
    assert _problems("run", "--check")[0]["stored_value"] == noisy


# One order


def test_problems_are_listed_in_one_order_by_the_check_and_the_audit(project):
    project(
        "The yield was [9.99%](cb:claim/curve_slope#ten_year).\n\nAnd [9.98%](cb:claim/curve_slope#ten_year), [9.97%](cb:claim/curve_slope#ten_year).",
        body="The ten-year yield was [4.99%](#ten_year) and the slope [57 bps](#slope).",
        again="The yield was [8.88%](cb:claim/curve_slope#ten_year).",  # again.md is before chartbook.toml by its name
        paper=PAPER.replace("4.26", "7.77"),
    )
    order = ["chartbook.toml:18: ", "again.md:3: ", "notes/outlook.md:3: ", "notes/outlook.md:5: [9.98%]", "notes/outlook.md:5: [9.97%]", "paper/main.tex:3: "]
    for command in (("run", "--check"), ("audit",)):
        said = _run(*command).output
        places = [said.index(place) for place in order]
        assert places == sorted(places), said
    files = ["chartbook.toml", "again.md", "outlook.md", "outlook.md", "outlook.md", "main.tex"]
    written = ["4.99%", "8.88%", "9.99%", "9.98%", "9.97%", "7.77\\%"]
    checked = _problems("run", "--check")
    assert [problem["file"].replace("\\", "/").rpartition("/")[2] for problem in checked] == files, checked
    assert [problem["cited"] for problem in checked] == written
    audited = json.loads(_run("audit", "--json").stdout)["result"]
    assert [number["file"].replace("\\", "/").rpartition("/")[2] for number in audited["numbers"]] == files, audited["numbers"]
    assert [number["cited"] for number in audited["numbers"]] == written
    of_the_claim = audited["assets"][0]["inline_errors"]
    assert [said.partition(":")[0] for said in of_the_claim] == ["chartbook.toml", "again.md", "notes/outlook.md", "notes/outlook.md", "notes/outlook.md"], of_the_claim


def test_links_that_cannot_be_read_are_in_the_same_order(project):
    project("The yield was [9.99%](cb:claims/curve_slope#ten_year).", again="The yield was [8.88%](cb:claims/curve_slope#ten_year).",
            body="The ten-year yield was [4.99%](cb:claims/curve_slope#ten_year).")
    order = ["chartbook.toml:18: ", "again.md:3: ", "notes/outlook.md:3: "]
    for command in (("run", "--check"), ("audit",)):
        said = _run(*command).output
        places = [said.index(place) for place in order]
        assert places == sorted(places), said


# The line of a text that TOML writes with escapes


@pytest.mark.parametrize("body_as", [
    '"The \\"ten-year\\" yield was [4.99%](#ten_year)."',
    '"The yield was <a href=\\"#ten_year\\">4.99%</a>."',
    '"The yield was [4.99\\u0025](#ten_year)."',
])
def test_a_wrong_number_in_a_text_written_with_escapes_has_the_line_of_the_text(project, body_as):
    project(body_as=body_as)
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "chartbook.toml:18: [claims.curve_slope] body: " in checked.output, checked.output
    assert "chartbook.toml:18: [claims.curve_slope] body: " in _run("audit").output
    (problem,) = _problems("run", "--check")
    assert problem["line"] == 18 and problem["fault"] == "value", problem
    (number,) = json.loads(_run("audit", "--json").stdout)["result"]["numbers"]
    assert number["line"] == 18, number
