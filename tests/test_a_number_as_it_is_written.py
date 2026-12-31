"""Each way to write a number that the reference page shows is read as the page says, and a near miss is refused.

The rows come from ``docs_src/reference/claims-and-tables.md`` itself, so the
page and the check cannot drift apart: a way of writing that the page calls
right and the check refuses fails here, and so does one the page calls wrong
that the check lets through.

Beside them: a value exactly half way between two written numbers, which
programs round either way; and a snapshot made of pages or a paper whose
numbers are not the stored ones, which nothing said.
"""

from __future__ import annotations

import datetime
import re
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import claims
from chartbook.cli import main
from chartbook.units import check_prose_match

PAGE = Path(__file__).resolve().parents[1] / "docs_src" / "reference" / "claims-and-tables.md"
VERDICTS = ("right", "wrong", "refused", "not checked")


def _rows(heading: str) -> list[list[str]]:
    """The cells of each row of the table whose first heading is *heading*, in the reference page."""
    lines = PAGE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"| {heading} |"))
    rows = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))])
    return rows


def _spans(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def _stored(cell: str):
    """A stored value as the page writes it: ``4.2568 pct``, ``0.05``, ``2025-12-31``, ``"AR(1)"``."""
    (text,) = _spans(cell)
    if text.startswith('"'):
        return text.strip('"'), None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return datetime.date.fromisoformat(text), None
    number, _, unit = text.partition(" ")
    return (float(number) if "." in number else int(number)), (unit or None)


def _written() -> list[tuple[str, object, str | None, str]]:
    cases = []
    for written, stored, verdict in _rows("Written | Stored"):
        value, unit = _stored(stored)
        kind = next((v for v in VERDICTS if verdict.startswith(v)), None)
        assert kind is not None, f"the page's table says {verdict!r} of {written}: one of {VERDICTS}"
        cases += [(label, value, unit, kind) for label in _spans(written)]
    return cases


WRITTEN = _written()
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _near_misses(label: str) -> list[str]:
    """*label* with its number two units of its last place higher, and lower: outside any rounding of it."""
    found = NUMBER.search(label)
    assert found is not None, label
    number = Decimal(found.group(0).replace(",", ""))
    step = Decimal(2).scaleb(number.as_tuple().exponent)
    return [label[: found.start()] + str(other) + label[found.end():] for other in (number + step, number - step) if other >= 0]


def test_the_page_has_its_table_and_every_verdict():
    assert len(WRITTEN) > 100 and {kind for *_, kind in WRITTEN} == set(VERDICTS)


@pytest.mark.parametrize(("label", "value", "unit", "kind"), WRITTEN, ids=[f"{label} for {value} {unit or ''}".strip() for label, value, unit, _ in WRITTEN])
def test_a_way_of_writing_is_read_as_the_page_says(label, value, unit, kind):
    result = check_prose_match(value, label, stored_unit=unit)
    if kind in ("right", "not checked"):
        assert result.ok, f"the page says [{label}] is {kind} for {value} {unit or ''}, and the check says: {result.message}"
    else:
        assert not result.ok, f"the page says [{label}] is {kind} for {value} {unit or ''}, and the check passes it"
    # What is wrong is said beside the stored value; what is refused is not read, and the message says how to write it
    if kind == "wrong":
        assert result.message.startswith("the text says "), result.message
    if kind == "refused":
        assert not result.message.startswith("the text says "), result.message


@pytest.mark.parametrize(("label", "value", "unit"), [(label, value, unit) for label, value, unit, kind in WRITTEN if kind == "right" and not isinstance(value, datetime.date)])
def test_a_near_miss_of_a_right_number_is_refused(label, value, unit):
    for near in _near_misses(label):
        assert not check_prose_match(value, near, stored_unit=unit).ok, f"[{near}] passes for {value} {unit or ''}"


@pytest.mark.parametrize(("label", "value"), [(label, value) for label, value, _, kind in WRITTEN if kind == "not checked"])
def test_words_with_no_digit_are_not_checked_whatever_is_stored(label, value):
    other = value + datetime.timedelta(days=200) if isinstance(value, datetime.date) else value + 5
    assert check_prose_match(other, label).ok


# -- LaTeX: the page's table of what \cbcheck reads past ----------------------------------------


def _paper(tmp_path, written: list[tuple[str, float, bool]], shift: float = 0.0) -> list[claims.TexCheckResult]:
    """The results of a paper with one ``\\cbcheck`` for each written form, against a claim that stores what each is read as, plus *shift*."""
    base = tmp_path.resolve()
    base.mkdir(parents=True)
    data = "\n".join(
        f"k{n} = {{ value = {0.5 if se else value + shift}, se = {value + shift if se else 0.5} }}" for n, (_, value, se) in enumerate(written)
    )
    (base / "chartbook.toml").write_text(f'[project]\nid = "acme/p"\n[claims.t]\nname = "T"\nbody = "b"\n[claims.t.data]\n{data}\n', encoding="utf-8", newline="\n")
    cites = "\n".join(f"\\cbcheck{{{form}}}{{claim/t\\#k{n}{'/se' if se else ''}}}" for n, (form, _, se) in enumerate(written))
    (base / "paper.tex").write_text(f"\\documentclass{{article}}\\begin{{document}}\n{cites}\n\\end{{document}}\n", encoding="utf-8", newline="\n")
    return claims.check_tex_files([base / "paper.tex"], base)


def _decorated() -> list[tuple[str, float, bool]]:
    cases = []
    for written, read in _rows("Written | Read as"):
        value = float(re.search(r"[−-]?\d+(?:\.\d+)?", read).group(0).replace("−", "-"))
        cases += [(form, value, "/se" in written) for form in _spans(written) if form != "/se"]
    return cases


def test_what_a_paper_writes_round_a_number_is_read_as_the_page_says(tmp_path):
    written = _decorated()
    assert len(written) >= 12
    right = _paper(tmp_path / "right", written)
    assert [r.hit.written for r in right if not r.ok] == [], [r.message for r in right if not r.ok]
    near = _paper(tmp_path / "near", written, shift=0.02)
    assert [r.hit.written for r in near if r.ok] == []


# -- A value exactly half way ------------------------------------------------------------------


@pytest.mark.parametrize("value", [2.675, 0.155, 0.15, 1.005, 0.125, 2.5, 3.5, 0.045, 1e-3 * 5, -2.675, -1.5, 123456.5])
def test_what_python_prints_of_a_stored_value_is_right(value):
    """`2.67` for 2.675, which is what round() and f"{x:.2f}" give, was refused: 2.68 was expected."""
    text = repr(abs(value))
    places = len(text.partition(".")[2]) - 1
    for printed in (f"{value:.{places}f}", str(round(value, places)) if places else str(round(value))):
        assert check_prose_match(value, printed).ok, f"{printed} for {value}"


@pytest.mark.parametrize(("value", "unit", "printed"), [(0.04255, "decimal", f"{0.04255:.2%}"), (0.155, "decimal", f"{0.155:.0%}"), (0.00285, "decimal", f"{0.00285 * 100:.2f}%")])
def test_what_python_prints_as_a_percentage_is_right(value, unit, printed):
    assert check_prose_match(value, printed, stored_unit=unit).ok, printed


def test_a_half_is_right_both_ways_and_no_further():
    assert check_prose_match(2.675, "2.67").ok and check_prose_match(2.675, "2.68").ok
    assert not check_prose_match(2.675, "2.66").ok and not check_prose_match(2.675, "2.69").ok
    assert check_prose_match(3.5, "3").ok and check_prose_match(3.5, "4").ok and not check_prose_match(3.5, "2").ok
    assert not check_prose_match(2.6751, "2.67").ok  # past the half: one way only
    # a zero written for a negative half is right with its minus and without, and for a positive one only without
    assert check_prose_match(-0.5, "-0").ok and check_prose_match(-0.5, "0").ok
    assert check_prose_match(-0.05, "-0.0%", stored_unit="pct").ok and check_prose_match(-0.05, "0.0%", stored_unit="pct").ok
    assert check_prose_match(0.05, "0.0%", stored_unit="pct").ok and not check_prose_match(0.05, "-0.0%", stored_unit="pct").ok


# -- A snapshot of numbers that are not the stored ones -----------------------------------------


def _git(folder, *words):
    subprocess.run(["git", "-c", "user.name=Lee", "-c", "user.email=lee@example.edu", *words], cwd=folder, check=True, capture_output=True)


@pytest.fixture()
def project(tmp_path, monkeypatch):
    base = tmp_path.resolve() / "p"
    base.mkdir()
    (base / "chartbook.toml").write_text(
        '[project]\nid = "acme/p"\nname = "P"\ntex_files = ["paper.tex"]\n[claims.s]\nname = "S"\nbody = "It is [4.98%](#y)."\n'
        '[claims.s.data]\ny = { value = 4.98, unit = "pct" }\n', encoding="utf-8", newline="\n",
    )
    (base / "README.md").write_text("# P\n\nThe yield is [4.98%](cb:claim/s#y).\n", encoding="utf-8", newline="\n")
    (base / "paper.tex").write_text("\\documentclass{article}\\begin{document}\n\\cbcheck{4.98\\%}{claim/s\\#y}\n\\end{document}\n", encoding="utf-8", newline="\n")
    _git(base, "init", "-q")
    _git(base, "add", "-A")
    _git(base, "commit", "-qm", "one")
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    return base


def _snapshot(*options):
    return CliRunner().invoke(main, ["snapshot", *options])


def test_a_snapshot_of_right_numbers_says_nothing_of_them(project):
    said = _snapshot()
    assert said.exit_code == 0 and "Snapshot made" in said.output and "cited" not in said.output, said.output


@pytest.mark.parametrize("options", [(), ("--as-is",)])
def test_a_snapshot_says_that_its_numbers_are_not_the_stored_ones(project, options):
    """A pipeline with no build script, or one built another way, had its wrong numbers in the catalog and no word of them."""
    (project / "README.md").write_text("# P\n\nThe yield is [5.02%](cb:claim/s#y).\n", encoding="utf-8", newline="\n")
    (project / "paper.tex").write_text("\\documentclass{article}\\begin{document}\n\\cbcheck{5.03\\%}{claim/s\\#y}\n\\end{document}\n", encoding="utf-8", newline="\n")
    _git(project, "commit", "-qam", "two")
    said = _snapshot(*options)
    assert said.exit_code == 0 and "Snapshot made" in said.output, said.output
    assert (
        "2 numbers cited in README.md, paper.tex are not the stored ones, and the snapshot has them as written.\n"
        "To see each:\n  chartbook run --check\n"
    ) in said.output, said.output


def test_a_snapshot_says_it_in_json_too(project):
    import json

    (project / "README.md").write_text("# P\n\nThe yield is [5.02%](cb:claim/s#y).\n", encoding="utf-8", newline="\n")
    _git(project, "commit", "-qam", "two")
    said = CliRunner().invoke(main, ["snapshot", "--json"])
    answer = json.loads(said.stdout[said.stdout.index("{"):])
    assert answer["ok"] is True and any("1 number cited in README.md is not the stored one" in w for w in answer["warnings"]), answer["warnings"]
