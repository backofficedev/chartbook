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
import re
import subprocess
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import claims, config, crosslinks, units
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
    assert (problem["line"], problem["fault"], problem["cited"], problem["ref"]) == (3, "link", link[1:link.index("]")], "ann/paper:claim/curve_slope"), problem


@pytest.mark.parametrize("link", ["[4.26%](cb:claim/curve_slop)", "[4.26%](cb:ann/rates:claim/curve_slope)", '<a href="cb:claim/curve_slop">4.26%</a>'])
def test_a_number_linked_to_a_claim_that_is_not_there_is_one_problem(project, link):
    project(f"The yield was {link}.")
    (problem,) = _problems("run", "--check")
    assert "is not declared in" in problem["message"], problem
    assert _run("audit").exit_code == 1


def test_a_number_that_two_values_or_any_value_would_fit_is_given_no_key(project):
    """The first of the keys by the alphabet was named, as the link to write: written, it held the number to a value it was never of, and passed."""
    folder = project("The yields were [4.3%](cb:claim/curve_slope). See [4](cb:claim/curve_slope).")
    manifest = (folder / "chartbook.toml").read_text(encoding="utf-8")
    (folder / "chartbook.toml").write_text(manifest.replace("[claims.curve_slope.data]\n", '[claims.curve_slope.data]\nask = { value = 4.31, unit = "pct" }\n'), encoding="utf-8", newline="\n")
    said = _run("run", "--check").output
    assert "Write [4.3%](cb:claim/curve_slope#KEY)." in said and "Write [4](cb:claim/curve_slope#KEY)." in said, said
    (folder / "chartbook.toml").write_text(manifest, encoding="utf-8", newline="\n")
    said = _run("run", "--check").output
    assert "Write [4.3%](cb:claim/curve_slope#ten_year)." in said and "Write [4](cb:claim/curve_slope#KEY)." in said, said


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
    ('<a href="cb:claim/curve_slope#ten_year">**4.31%**</a>', "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
    ('- a list\n\n  > <a href="cb:claim/curve_slope#ten_year">4.31%</a>', "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
    ('\n\n| a | b |\n|---|---|\n| 1 | <a href="cb:claim/curve_slope#ten_year">4.31%</a> |\n', "Value mismatch: prose wrote '4.31%', expected 4.26 pct."),
    # One mark short of a cb: link, as [4.26%](claim/curve_slope#ten_year) and [4.26%](#ten_year) are
    ('<a href="claim/curve_slope#ten_year">4.26%</a>', "without cb: it is no link to one: nothing is checked. Write [4.26%](cb:claim/curve_slope#ten_year)."),
    ('<a href="#ten_year">4.26%</a>', "Name the claim: [4.26%](cb:claim/curve_slope#ten_year)."),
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
    '## Yields\n\nSee <a href="#yields">9.99%</a>, <a href="../README.md">9.99%</a> and <a id="here">9.99%</a>.',
])
def test_an_html_anchor_that_is_right_or_is_no_anchor_passes(project, text):
    project(text)
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output
    assert _run("audit").exit_code == 0


def test_the_place_of_a_number_in_an_html_anchor_is_where_the_number_is(project):
    """What a refresh is corrected by: `expected` in place of `cited` at each file, line and position. The same characters in the address were taken for the number, and in a claim's text, where TOML writes \\" for each quote, there was no place."""
    folder = project("Two <a href=\"cb:claim/fit_10#k_10\">10</a>, <a href='cb:claim/fit_10#k_10'>10</a> and [10](cb:claim/fit_10#k_10).\n")
    with (folder / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as file:
        file.write('\n[claims.fit_10]\nname = "Fit"\nbody = "It \\"is\\" <a href=\\"#k_10\\">10</a>, or [10](#k_10)."\n\n[claims.fit_10.data]\nk_10 = 12\n')
    problems = _problems("run", "--check")
    assert len(problems) == 5 and [one["cited"] for one in problems] == ["10"] * 5, problems
    assert [one["position"] for one in problems] == sorted(one["position"] for one in problems[:2]) + sorted(one["position"] for one in problems[2:]), problems
    for one in reversed(problems):  # from the right
        path = Path(one["file"])
        lines = path.read_text(encoding="utf-8").split("\n")
        at, line = one["position"] - 1, lines[one["line"] - 1]
        assert line[at:at + 2] == "10" and line[at - 1] in ">[", one
        lines[one["line"] - 1] = line[:at] + one["expected"] + line[at + 2:]
        path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output


def test_a_link_over_two_lines_is_said_on_one(project):
    project('The yield was <a class="value"\n  href="cb:claim/curve_slope#ten_year">4.99%</a>, a rise.\n')
    said = _run("run", "--check").output
    assert '<a class="value" href="cb:claim/curve_slope#ten_year">4.99%</a>: Value mismatch' in said, said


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
    first, second = crosslinks.extract_links(text, owner_claim="curve_slope")
    assert (first.style, first.raw_href, first.label, first.written, str(first.ref)) == ("html", "#ten_year", "4.26%", '<a href="#ten_year">4.26%</a>', "claim/curve_slope#ten_year")
    assert crosslinks.label_is_checked(first) and not crosslinks.label_is_checked(second)
    assert crosslinks.as_written(first) == '<a href="#ten_year">4.26%</a>'
    # What a review of the definition covers leaves the checked number out, as it does of [4.26%](#ten_year)
    assert crosslinks.without_checked_text(text, owner_claim="curve_slope") == 'The yield was <a href="#ten_year"></a>, see <a href="#ten_year">the yield</a>.'
    assert crosslinks.extract_links('In code `<a href="#k">1%</a>` and <a class="x">2%</a>.', owner_claim="curve_slope") == []


@pytest.mark.parametrize("opens", [
    '::: {.callout-note title="Rates"}', '::: {.column width="40%"}', "::: {#fig .column-margin}", "::: warning", "::: {.callout-note}", ":::{note}",
    ":::: {.columns}\n::: {.column width=40%}",
])
def test_a_link_in_a_div_is_read_whatever_its_braces_hold(project, opens):
    """A div of Quarto's with an attribute was taken for a block of code: a stale number in a callout with a title was OK."""
    closes = "\n".join(line.partition(" ")[0].partition("{")[0] for line in reversed(opens.splitlines()))
    project(f"{opens}\nThe yield was [4.99%](cb:claim/curve_slope#ten_year).\n{closes}\n\nThen [57 bps](cb:claim/curve_slope#slope).")
    checked = _run("run", "--check")
    assert checked.exit_code == 1 and "[4.99%](cb:claim/curve_slope#ten_year): Value mismatch" in checked.output, checked.output
    assert "1 problem in" in checked.output, checked.output


@pytest.mark.parametrize("opens", ["```{python}", "```{r}", "~~~{.python}", "```{.python .numberLines}", "```python", "```{code-block} python", ":::{code-block} python", ":::{math}"])
def test_a_link_in_code_is_no_link(project, opens):
    """The code of a cell that writes the link: print(f"[{x:.2f}%](cb:claim/x#k)")."""
    project(f'{opens}\nprint(f"[{{x:.2f}}%](cb:claim/curve_slope#ten_year) [9.99%](cb:claim/curve_slope#ten_year)")\n{opens[:3]}\n')
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output


def test_an_anchor_that_nothing_closes_does_not_hide_the_link_after_it():
    text = '<a name="top">Start, <a href="#ten_year">4.26%</a> and <a href="#slope">57 bps <a href="#ten_year">4.27%</a>; <a href="#slope">never closed.'
    found = crosslinks.extract_links(text, owner_claim="curve_slope")
    assert [(link.raw_href, link.label) for link in found] == [("#ten_year", "4.26%"), ("#slope", "57 bps "), ("#ten_year", "4.27%")], found


@pytest.mark.parametrize("text", ['A <a href="#k{0}">{0}%</a> b.\n\n', '<a href="#k{0}">{0}%</a>\n', '<p><a href="#k{0}">{0}%</a></p>\n', '<a href="#k{0}">{0}% '],
                         ids=["paragraphs", "one paragraph", "one block", "none closed"])
def test_reading_the_anchors_of_a_long_page_takes_time_in_proportion_to_it(text):
    def seconds(count: int) -> float:
        page = "".join(text.format(number) for number in range(count))
        taken = []
        for _ in range(3):
            began = time.process_time()  # of this process alone, whatever else the computer does
            found = crosslinks.extract_links(page, owner_claim="c")
            taken.append(time.process_time() - began)
        assert len(found) >= count - 1
        return min(taken)

    small, large = seconds(500), seconds(4000)
    small = max(small, 1 / 64)  # what the clock of a process counts in on Windows, which says 0 of anything shorter
    assert large < 8 * small * 3 + 0.2, (small, large)  # eight times the page


@pytest.mark.parametrize("text", ['<p><a href="#k{0}">{0}%</a></p>\n', "[{0}%](#k{0})\n"], ids=["html", "markdown"])
def test_the_lines_of_a_page_are_counted_once_and_not_for_each_link(monkeypatch, text):
    """Counted from the top for each link, a page of twice as many took four times as long."""
    read = []

    class Page(str):
        def count(self, *args):
            read.append(args)
            return str.count(self, *args)

    class Patterns:
        def finditer(self, pattern, page):
            if pattern == "\n":
                read.append(pattern)
            return re.finditer(pattern, page)

        def __getattr__(self, name):
            return getattr(re, name)

    monkeypatch.setattr(crosslinks, "re", Patterns())
    found = crosslinks.extract_links(Page("".join(text.format(number) for number in range(200))), owner_claim="c")
    assert [link.line for link in found] == list(range(1, 201)) and len(read) <= 3, len(read)


def test_the_line_of_a_place_is_what_counting_the_line_ends_says():
    for text in ("", "\n", "one", "one\ntwo\n\nfour", "\r\ntwo\r\n", "\u2028no line end\x0c\nhere\n"):
        for at in range(len(text) + 1):
            assert crosslinks.line_number(text, at) == text.count("\n", 0, at) + 1, (text, at)


def test_an_html_anchor_leads_where_the_markdown_link_does_on_a_page():
    """The site's pages link it too: its address was left as ``cb:...``, which leads nowhere."""
    text = 'See <a href="cb:claim/x#k"><b>4.26%</b></a>, <a class="n" href="cb:claim/x">the claim</a>, <a href="cb:claim/hidden">that [one](cb:claim/x)</a>.'

    def at(link):
        return (None, False) if link.ref.name == "hidden" else ("../claims/x.html#k", True) if link.ref.part else ("../claims/x.md", False)

    assert crosslinks.rewrite_sphinx_links(text, at) == (
        'See <a href="../claims/x.html#k"><b>4.26%</b></a>, <a class="n" href="../claims/x.html">the claim</a>, that [one](../claims/x.md).'
    )
    assert set(crosslinks.build_react_cb_links(text, lambda link: {"to": link.ref.name})) == {"cb:claim/x#k", "cb:claim/x", "cb:claim/hidden"}


# A dependency by its key or by its pipeline ID


def test_a_reference_by_a_dependency_s_id_is_read_as_one_by_its_key():
    dependencies = {"rates": {"id": "ann/rates"}, "ann/fred": {}}
    by_id, by_key = parse_asset_ref("ann/rates:claim/x#k"), parse_asset_ref("rates:claim/x#k")
    assert crosslinks.by_its_key(by_id, dependencies) == by_key == crosslinks.by_its_key(by_key, dependencies)
    for ref in (by_id, by_key):
        qualified, error = crosslinks.qualify_ref(ref, "ann/paper", dependencies)
        assert error is None and str(qualified) == "rates:claim/x#k", (qualified, error)
    # The dependencies of an index record are by their id, the key, with the pipeline ID beside it
    recorded = {"rates": {"id": "rates", "location": {"kind": "store", "pipeline": "ann/rates"}, "pinned_from": "ann/rates"}}
    assert crosslinks.by_its_key(by_id, recorded) == by_key
    # Where the catalog has the pipeline, a link by either name leads to it
    known = {"ann/paper", "ann/rates"}
    for deps, ref in ((dependencies, by_id), (dependencies, by_key), ({"fx": {"id": "ann/rates"}}, by_id), ({"fx": {"id": "ann/rates"}}, parse_asset_ref("fx:claim/x#k"))):
        assert str(crosslinks.qualify_ref(ref, "ann/paper", deps, known)[0]) == "ann/rates:claim/x#k", (deps, ref)
    # Any other reference is as it was: one of this pipeline, a dependency with one name, a pipeline that is none
    for other in ("claim/x#k", "ann/fred:claim/x#k"):
        assert crosslinks.by_its_key(parse_asset_ref(other), dependencies) == parse_asset_ref(other)
    assert "is not declared in [dependencies]" in str(crosslinks.qualify_ref(parse_asset_ref("ann/other:claim/x#k"), "ann/paper", dependencies)[1])


@pytest.mark.parametrize("key", ["rates", "fx"])
@pytest.mark.parametrize("by_path", [False, True], ids=["id", "path"])
def test_a_link_names_a_dependency_by_its_key_or_by_its_id(tmp_path, monkeypatch, key, by_path):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    up, down = tmp_path / "rates", tmp_path / "paper"
    for folder, manifest, note in (
        (up, '[project]\nid = "ann/rates"\nname = "Rates"\ndescription = "Rates."\nreadme = "README.md"\n\n[claims.x]\nname = "X"\nbody = "The level was [4.26%](#k)."\n\n'
             '[claims.x.data]\nk = { value = 4.26, unit = "pct" }\n', None),
        (down, '[project]\nid = "ann/paper"\nname = "Paper"\ndescription = "Paper."\nreadme = "README.md"\n\n[notes.outlook]\nname = "Outlook"\npath = "outlook.md"\n',
         f"# Outlook\n\nBy its ID [4.26%](cb:ann/rates:claim/x#k) and by its key [4.26%](cb:{key}:claim/x#k).\n"),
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
    if by_path:  # its folder, whose own chartbook.toml says its ID
        with (down / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as file:
            file.write(f'\n[dependencies]\n{key} = {{ path = "../rates" }}\n')
        assert _run("lock", "inputs").exit_code == 0
    else:
        added = _run("add", "ann/rates", "--as", key)
        assert added.exit_code == 0 and f'"{key}" = {{ id = "ann/rates" }}' in added.output, added.output
    checked = _run("run", "--check")
    assert checked.exit_code == 0, checked.output
    assert _run("audit").exit_code == 0
    # Held to the stored value by either name
    (down / "outlook.md").write_text(f"# Outlook\n\nBy its ID [4.99%](cb:ann/rates:claim/x#k) and by its key [4.98%](cb:{key}:claim/x#k).\n", encoding="utf-8", newline="\n")
    checked = _run("run", "--check")
    assert checked.exit_code == 1, checked.output
    for wrong in ("outlook.md:3: [4.99%](cb:ann/rates:claim/x#k): Value mismatch: prose wrote '4.99%', expected 4.26 pct.",
                  f"outlook.md:3: [4.98%](cb:{key}:claim/x#k): Value mismatch: prose wrote '4.98%', expected 4.26 pct."):
        assert wrong in checked.output, checked.output
    audited = _run("audit")
    assert audited.exit_code == 1 and "cb:ann/rates:claim/x#k): Value mismatch" in audited.output, audited.output
    assert {problem["ref"] for problem in _problems("run", "--check")} == {f"{key}:claim/x#k"}


# A stored float, in its shortest honest form


@pytest.mark.parametrize(("stored", "shown"), [
    (3.5746000000000007, "3.5746"), (0.1 + 0.2, "0.3"), (-(0.1 + 0.2), "-0.3"), (2.675000000000001, "2.675"), (sum([0.1] * 10), "1.0"),
    (2.9999999999999997e-20, "3e-20"),
    # Real digits are never dropped
    (4.26, "4.26"), (1.00000000000001, "1.00000000000001"), (1 / 3, "0.3333333333333333"), (123456789.12345679, "123456789.12345679"),
    (1.2345678901234567, "1.2345678901234567"), (1e22, "1e+22"), (0.0, "0.0"),
    # What is no float is as it is, and a vector has each of its numbers so
    (5, "5"), ("n/a", "n/a"), (True, "True"), ([0.1 + 0.2, 1, None], "[0.3, 1, None]"), ({"a": 0.1 + 0.2}, "{'a': 0.3}"),
])
def test_a_stored_float_is_shown_without_binary_noise_and_with_every_real_digit(stored, shown):
    assert units.as_stored(stored) == shown
    if isinstance(stored, float) and stored:
        assert abs(float(shown) - stored) <= abs(stored) * 1e-13


def test_every_message_shows_a_stored_float_without_noise(project):
    noisy = 3.5746000000000007
    assert units.check_prose_match(noisy, "3.58%", stored_unit="pct").message == "Value mismatch: prose wrote '3.58%', expected 3.57 pct (exact 3.5746 pct)."  # not said again as "stored 3.5746 pct"
    assert "If 0.3 is a share, store its unit with it: { value = 0.3, unit = \"decimal\" }." in units.check_prose_match(0.1 + 0.2, "30%").message
    assert units.check_bounds(-(0.1 + 0.2), bounds="nonnegative") == "value -0.3 violates bounds = 'nonnegative' (< 0)"
    assert units.check_bounds(0.1 + 0.2, range_spec={"max": 0.2}) == "value 0.3 exceeds range.max (0.2)"
    assert units.check_bounds(0.1 + 0.2, range_spec={"min": 0.5}) == "value 0.3 is below range.min (0.5)"
    assert "0000000" not in units.check_bounds(100 * (1.1 + 2.2), unit="pct", bounds="probability")
    project("The real yield was [3.58%](cb:claim/curve_slope#real).")
    for command in (("run", "--check"), ("audit",)):
        said = _run(*command).output
        assert "expected 3.57 pct (exact 3.5746 pct)." in said and "3.5746000000000007" not in said, said
    shown = _run("claims", "show", "curve_slope").output
    assert "real = 3.5746 pct" in shown and "3.5746000000000007" not in shown, shown
    # --json keeps the value as it is stored
    assert _problems("run", "--check")[0]["stored_value"] == noisy


def test_what_shows_a_claim_or_a_table_shows_its_numbers_without_noise(project):
    folder = project(paper=PAPER.replace("curve_slope\\#ten_year", "noisy\\#fit"))
    with (folder / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as file:
        file.write(
            '\n[claims.noisy]\nname = "Noisy"\nbody = "Noisy."\n\n[claims.noisy.data]\n'
            'fit = { value = 0.30000000000000004, se = 0.10000000000000002, ci = [0.10000000000000003, 0.5000000000000001], p_value = 0.12000000000000001 }\n'
            'path = { values = [0.30000000000000004, 0.7] }\n\n[tables.noisy]\nname = "Noisy"\npath = "noisy.csv"\nkey_col = "k"\n'
        )
    (folder / "noisy.csv").write_text("k,v\na,0.30000000000000004\n", encoding="utf-8", newline="\n")
    shown = _run("claims", "show", "noisy").output
    assert "fit = 0.3 (se=0.1, ci=[0.1, 0.5], p=0.12)" in shown and "path = [0.3, 0.7]" in shown, shown
    shown = _run("tables", "show", "noisy").output
    assert "0.3" in shown and "0000000" not in shown, shown
    hits = claims.check_tex_files(["paper/main.tex"], folder)
    assert "| `0.3` |" in claims.render_tex_appendix(hits, base_dir=folder), claims.render_tex_appendix(hits, base_dir=folder)
    assert "0000000" not in claims.render_tex_appendix_latex(hits, base_dir=folder)
    # A script is given the number as it is stored, with every digit
    assert _run("claims", "get", "claim/noisy#fit").output == "0.30000000000000004\n"


def test_no_message_is_given_a_stored_number_as_python_writes_it():
    """`f"stored {cv.value}"` prints 0.30000000000000004: a message is given `units.as_stored(...)`."""
    source = Path(units.__file__).parent
    raw = re.compile(r"""\{(?:\w+\.)*(?:stored_value|cv\.value|item\.value|item\.values|p_value|item\['values?'\])\}""")
    found = [
        f"{path.name}:{number}: {line.strip()}"
        for path in sorted(source.rglob("*.py")) if path.name != "indexdiff.py"  # a diff shows what changed, to the last digit
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1) if raw.search(line)
    ]
    assert not found, "\n".join(found)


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
