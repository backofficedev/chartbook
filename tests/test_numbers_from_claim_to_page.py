"""Between a number and what is said of it: how a site writes it, and whether a review still stands for it."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import audit, claims, index, reviews
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.units import check_prose_match
from chartbook.writers.react import _typed
from chartbook.writers.values import fmt_num, part_title, value_row
from tests.test_claims_lock import _commit, _git, _write_toml


def _project(folder: Path, **sections) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    _write_toml(folder / "chartbook.toml", {"project": {"id": "acme/rates"}, **sections})
    (folder / "README.md").write_text("# Rates\n", encoding="utf-8")
    return folder


def _write_reviews(folder: Path, *entries: str) -> None:
    built = index.build_index(load_manifest(folder))
    record = next(r for r in built["records"] if r["id"] == "acme/rates:claim/n")
    (folder / "reviews").mkdir(exist_ok=True)
    text = "".join(f'[[review]]\nasset = "claim/n"\ntarget_hash = "{record["content_hash"]}"\nreviewer = "maya"\n{e}\n' for e in entries)
    (folder / "reviews" / "n.toml").write_text(text, encoding="utf-8")


RULE = {"reviews": [{"kinds": ["claim"], "scope": "value", "match": {"verdict": "approved"}}]}
CLAIM = {"n": {"body": "N is [600](#n).", "data": {"n": 600}}}


# How a number is written -----------------------------------------------------------------------


def test_a_year_or_a_code_is_no_amount_on_any_site():
    assert [fmt_num(2012), fmt_num(60601), fmt_num(2012.0), fmt_num(1234567, True)] == ["2012", "60601", "2012", "1,234,567"]
    row = value_row("sales", {"value": 1234567, "unit": "USD", "n": 5400, "se": 45000})
    assert row["value"] == "1,234,567" and row["details"] == ["SE 45,000", "n = 5,400"]
    table = {"key_cols": ["k"], "columns": ["k", "year", "gdp"], "units": {"gdp": "USD"}, "rows": [{"k": "a", "year": 2012, "gdp": 27000}]}
    assert part_title({"table": table}, "a/year") == "a/year = 2012"
    assert part_title({"table": table}, "a/gdp") == "a/gdp = 27,000 USD"
    assert part_title({"values": {"year": 2012, "n": {"value": 1500, "unit": "count", "se": 1200}}}, "n/se") == "n/se = se 1,200 count"


@pytest.mark.parametrize("big", [2**53 + 1, 12345678901234567890, -(2**60 + 1)])
def test_a_whole_number_a_browser_cannot_hold_reaches_the_page_with_all_its_digits(big):
    """JavaScript read 12345678901234567890 as 12345678901234567000, and the claim's page showed that."""
    view = _typed({
        "kind": "Claim", "values": {"n": big, "v": {"values": [big, 1]}, "g": {"e": {"value": big, "unit": "count"}}},
        "table": {"rows": [{"k": "a", "id": big}]}, "metrics": {"seed": big, "rmse": 0.5, "n": 3},
    })
    assert view["values"] == {"n": str(big), "v": {"values": [str(big), 1]}, "g": {"e": {"value": str(big), "unit": "count"}}}
    assert view["table"]["rows"] == [{"k": "a", "id": str(big)}]
    assert view["metrics"] == {"seed": str(big), "rmse": 0.5, "n": 3}


# A link's scale --------------------------------------------------------------------------------


def test_scale_counts_for_a_value_whose_unit_is_a_label():
    """`?scale=100` was taken, and not used: 0.42 passed for 42 there, and 42 did not."""
    asked = {"stored_unit": "share of firms", "query": {"scale": "100"}}
    assert check_prose_match(0.42, "42", **asked).ok
    assert not check_prose_match(0.42, "0.42", **asked).ok
    assert not check_prose_match(0.42, "42", stored_unit="decimal", query={"scale": "100"}).ok  # that is ?as=pct


def test_a_fraction_is_refused_in_words_that_help():
    said = check_prose_match(0.5, "1/2").message
    assert "0.5" in said and "Unit string" not in said


# Whose word a review is ------------------------------------------------------------------------


@pytest.mark.parametrize("later", ['verdict = "rejected"', 'verdict = "rejected"\nreviewed_at = 2026-12-01'])
def test_a_rejection_written_by_hand_below_an_approval_takes_it_back(tmp_path, later):
    """With no time of its own, or the day alone, it was read as the older of the two, and the policy passed."""
    folder = _project(tmp_path / "rates", claims=CLAIM, policy=RULE)
    _write_reviews(folder, 'verdict = "approved"\nreviewed_at = 2026-12-01T10:00:00Z')
    assert audit.audit_claims(folder).ok
    _write_reviews(folder, 'verdict = "approved"\nreviewed_at = 2026-12-01T10:00:00Z', later)
    report = audit.audit_claims(folder)
    assert not report.ok and "found 0" in report.policy_violations[0].message
    assert "maya (rejected)" in audit.format_audit_report(report)


def test_the_order_reviews_were_said_in():
    def review(at=None, file="./reviews/a.toml"):
        return {"source_path": file, "fields": {} if at is None else {"reviewed_at": at}}

    # by the moment, whatever its zone; one with no time, or none that can be read, after all that are above it
    said = [review("2026-12-01T10:00:00Z"), review("2026-12-01T11:00:00+05:00"), review(), review("soon"), review("2026-12-01T06:30:00Z", "./reviews/b.toml")]
    assert reviews.newest_first(said) == [said[3], said[2], said[0], said[4], said[1]]
    # a day alone is after what is above it of that day, and before the next day
    said = [review("2026-12-01T10:00:00Z"), review("2026-12-01"), review("2026-12-02T00:00:01Z")]
    assert reviews.newest_first(said) == [said[2], said[1], said[0]]


def test_an_audit_says_which_review_is_out_of_date_and_what_changed(tmp_path):
    """A definition's review whose text had changed was said to be none: `not reviewed`."""
    folder = _project(tmp_path / "rates", claims=CLAIM)
    reviews.add_review(folder, "claim/n", scope="definition", extra_fields={"reviewer": "maya", "verdict": "approved"})
    changed = {"n": {**CLAIM["n"], "body": "N was [600](#n)."}}
    _project(folder, claims=changed)
    said = audit.format_audit_report(audit.audit_claims(folder))
    assert "the review of its definition is out of date: it changed since" in said and "not reviewed" not in said


def test_the_audit_counts_the_papers_citations_of_a_dependency_too(tmp_path):
    up = _project(tmp_path / "up", claims=CLAIM)
    _git(up, "init", "--quiet", "-b", "main")
    _commit(up, "init")
    down = tmp_path / "down"
    down.mkdir()
    _write_toml(down / "chartbook.toml", {
        "project": {"id": "acme/paper", "tex_files": ["./main.tex"]},
        "dependencies": {"acme/rates": {"git": up.as_uri(), "mode": "results"}},
        "claims": {"m": {"body": "M is [1](#m).", "data": {"m": 1}}},
    })
    (down / "main.tex").write_text(r"\cbcheck{600}{acme/rates:claim/n\#n} \cbcheck{1}{claim/m\#m}", encoding="utf-8")
    pinned = CliRunner().invoke(main, ["lock", "inputs", "--project-dir", str(down)])
    assert pinned.exit_code == 0, pinned.output
    said = audit.format_audit_report(audit.audit_claims(down))
    assert "2 \\cbcheck citations" in said


def test_a_claim_drawn_in_a_note_has_the_values_its_page_has(tmp_path):
    """Sphinx and MkDocs wrote them another way in a note: 1.5e300 by 301 digits, no standard error, a vector as JSON."""
    from chartbook.writers.sphinx import SphinxWriter

    data = {
        "huge": 1.5e300, "year": 2012, "gdp": {"value": -1250000000.0, "unit": "USD"},
        "beta": {"value": 0.42, "se": 0.08, "unit": "decimal"}, "lab": {"values": {"a": 1.0, "b": -2e-9}, "unit": "bps"},
    }
    folder = _project(tmp_path / "rates", claims={"n": {"body": "Words.", "data": data}})
    built = index.build_index(load_manifest(folder))
    record = next(r for r in built["records"] if r["id"] == "acme/rates:claim/n")
    drawn = SphinxWriter(built, theme="pipeline").drawn_html(record, "cb")
    for said in ("<td>1.5e+300</td>", "<td>2012</td>", "-1,250,000,000 USD", "0.42 decimal · SE 0.08", "a: 1, b: -2.000e-9 bps"):
        assert said in drawn, (said, drawn)


# A paper's citations ---------------------------------------------------------------------------


@pytest.mark.parametrize("own", [
    r"\newcommand{\chk}[2]{\cbcheck{#1}{claim/n\##2}}", r"\newcommand\chk[2]{\cbcheck {#1}{claim/n\##2}}",
    r"\def\chk#1#2{\cbcheck{#1}{claim/n\##2}}", r"\NewDocumentCommand{\chk}{m m}{\cbcheck{#1}{claim/n\##2}}", r"\let\chk\cbcheck", r"\let\chk=\cbcheck",
])
def test_a_macro_of_the_papers_own_round_cbcheck_is_said_to_be_unchecked(tmp_path, own):
    """Its numbers were passed by without a word, and the check said OK."""
    folder = _project(tmp_path / "rates", claims=CLAIM)
    paper = folder / "main.tex"
    paper.write_text(own + "\n" + r"\chk{999}{n} \cbcheck{600}{claim/n\#n}", encoding="utf-8")
    result = CliRunner().invoke(main, ["claims", "check-tex", str(paper), "--project-dir", str(folder)])
    assert result.exit_code == 0 and "\\chk" in result.output and "no number given to it is checked" in " ".join(result.output.split())


def test_cbchecks_own_definitions_are_no_macro_round_it(tmp_path):
    folder = _project(tmp_path / "rates", claims={"n": {"body": "Words.", "data": {"n": {"value": 600, "unit": "bps"}}}})
    exported = CliRunner().invoke(main, ["export", "tex", str(folder / "values.tex"), "--project-dir", str(folder)])
    assert exported.exit_code == 0, exported.output
    paper = folder / "main.tex"
    paper.write_text("\\input{values.tex}\n\\providecommand{\\cbcheck}[2]{#1}\n\\renewcommand\\cbcheck[2]{#1}\n\\cbcheck{6}{claim/n\\#n?as=pct\\&tol=1}", encoding="utf-8")
    notes: list = []
    (result,) = claims.check_tex_files([paper], folder, notes=notes)
    assert notes == [] and result.ok, result.message  # and \\& in a reference is &, as \\# is #


# Codes and names -------------------------------------------------------------------------------


def test_a_code_among_others_keeps_its_digits():
    """The CUSIP 03783310 was the number 3783310, and 912828E4 the number 9128280000, in a column of CUSIPs."""
    text = b"k,cusip,fips,x,r\na,03783310,01001,1e5,007\nb,17275R10,n/a,n/a,2.5\nc,912828E4,48001,0.5,3\n"
    rows = claims.parse_csv_payload(text, "k").rows_by_key
    assert [r["cusip"] for r in rows.values()] == ["03783310", "17275R10", "912828E4"]
    assert [r["fips"] for r in rows.values()] == ["01001", "n/a", "48001"]
    # a column of numbers with a gap written in words is of numbers still
    assert [r["x"] for r in rows.values()] == [1e5, "n/a", 0.5] and [r["r"] for r in rows.values()] == [7, 2.5, 3]


@pytest.mark.parametrize("column", [
    "03783310 912828E4 17275100", "912828E4 912828E7", "E11 1E10 E12", "0112 11---- 21", "01001-1234 02139 60601", "01001 #N/A 48001", "01001 missing 48001", "01 02 12",
])
def test_a_column_of_codes_is_text_all_of_it(column):
    """In a column of CUSIPs without a letter 912828E4 was 9128280000, and beside a gap written #N/A 01001 was text and 48001 a number."""
    assert _read(column) == column.split()


@pytest.mark.parametrize(("column", "read"), [
    ("1e5 <0.001 2E3", [1e5, "<0.001", 2e3]), ("0.42*** 012 1e5", ["0.42***", 12, 1e5]), ("5% 03 4", ["5%", 3, 4]), ("1,234 012 5", ["1,234", 12, 5]),
    ("\u22123.2 02 1", ["\u22123.2", 2, 1]), ("-01 02 3", [-1, 2, 3]), ("+5 5. .5", [5, 5.0, 0.5]), ("1e5 2E3 NA", [1e5, 2e3, "NA"]), ("9223372036854775808 0 inf", [2**63, 0, "inf"]),
])
def test_a_column_with_an_amount_in_it_is_of_numbers(column, read):
    """1e5 was text beside `<0.001`, so that a paper's right 100,000 was refused."""
    assert _read(column) == read


def _read(column: str) -> list:
    text = "k,x\n" + "".join(f'r{i},"{cell}"\n' for i, cell in enumerate(column.split()))
    return [row["x"] for row in claims.parse_csv_payload(text.encode(), "k").rows_by_key.values()]


@pytest.mark.parametrize(("stored", "written", "latex"), [
    ("AR(1)", "AR(1)", False), ("17275R10", "17275R10", False), ("Q3 2024", "Q3 2024", False), ("S&P 500", r"S\&P~500", True), ("4.98", "4.98", False),
])
def test_a_name_with_a_digit_in_it_is_cited_as_it_is(stored, written, latex):
    """Its own text was refused: `Mixed digits and prose in link label 'AR(1)'`."""
    assert check_prose_match(stored, written, latex=latex).ok


def test_another_name_is_refused_and_the_stored_one_said():
    said = check_prose_match("AR(1)", "AR(2)")
    assert not said.ok and "'AR(1)'" in said.message
    assert not check_prose_match("4.98", "4.980").ok  # text is matched as text: a number is stored as one


# Writing values -------------------------------------------------------------------------------


@pytest.mark.parametrize(("typed", "kept"), [
    (".5", 0.5), ("-.5", -0.5), ("5.", 5.0), ("+5", 5), ("-0.0034", -0.0034), ("1e-5", 1e-5),
    ("01001", "01001"), ("1,234", "1,234"), ("5%", "5%"), ("1.2.3", "1.2.3"), (".", "."), ("2024-01-02", "2024-01-02"),
])
def test_what_set_takes_for_a_number(typed, kept):
    """Stata writes a half as `.5`, which was kept as text: nothing then checked its unit, bounds or rounding."""
    from chartbook.cli import _parse_cli_set_value

    read = _parse_cli_set_value(typed)
    assert read == kept and type(read) is type(kept)


def test_an_array_is_written_as_a_list_of_values(tmp_path):
    np, pl = pytest.importorskip("numpy"), pytest.importorskip("polars")
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/w"\nname = "W"\n[claims.a]\nname = "A"\nbody = "[1](#x/0)"\ndata_path = "a.toml"\n', encoding="utf-8",
    )
    for given, written in (
        (np.array([1.5, -2.0]), "x = [1.5, -2.0]"), (np.array([3.5]), "x = 3.5"), (pl.Series([4.5]), "x = [4.5]"),
        ({"values": np.array([1.5]), "unit": "pct"}, 'x = { values = [1.5], unit = "pct" }'),
    ):
        claims.write("a", {"x": given}, project_dir=tmp_path)
        assert (tmp_path / "a.toml").read_text(encoding="utf-8").strip() == written
    with pytest.raises(ValueError, match="finite"):
        claims.write("a", {"x": np.array([1.0, np.nan])}, project_dir=tmp_path)


# The workbook of a paper's citations ------------------------------------------------------------


def test_the_workbook_of_a_paper_says_which_value_the_paper_prints_is_old(tmp_path):
    """Its row for a `\\cbval` said VALUE with no number, also where the check beside it said FAIL."""
    openpyxl = pytest.importorskip("openpyxl")
    from chartbook.export_tex import export_tex

    root = tmp_path / "paper"
    root.mkdir()
    (root / "chartbook.toml").write_text('[project]\nid = "acme/w"\nname = "W"\ntex_files = ["main.tex"]\n' + (
        '[claims.n]\nname = "N"\nbody = "[4.98%](#peak)"\n[claims.n.data]\npeak = { value = 4.98, unit = "pct" }\nbig = 12345678901234567890\n'
    ), encoding="utf-8")
    (root / "main.tex").write_text(
        "\\input{values}\n\\cbval{claim/n}{peak}\n\\cbval{claim/n}{big}\n\\verb|\\cbval{claim/n}{no}|\n\\newcommand{\\v}[1]{\\cbval{claim/n}{#1}}\n",
        encoding="utf-8",
    )
    export_tex(root, root / "values.tex")

    def rows():
        runner = CliRunner().invoke(main, ["claims", "check-tex", "--appendix", str(root / "a.xlsx"), "--project-dir", str(root)])
        sheet = openpyxl.load_workbook(root / "a.xlsx")["Document Citations"]
        return runner.exit_code, [[sheet.cell(row=r, column=c).value for c in (4, 6, 7, 8, 16)] for r in range(2, sheet.max_row + 1)]

    big = [r"\cbval{claim/n}{big}", "12345678901234567890", None, "VALUE", None]
    assert rows() == (0, [[r"\cbval{claim/n}{peak}", 4.98, "pct", "VALUE", None], big])
    toml = root / "chartbook.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("value = 4.98", "value = 5.02"), encoding="utf-8")
    code, (peak, same) = rows()
    assert code == 1 and same == big and peak[1] == 5.02 and peak[3] == "FAIL" and "gives 4.98" in peak[4]


# At the command line ---------------------------------------------------------------------------


def test_a_value_is_printed_with_its_interval_and_an_empty_cell_is_empty(tmp_path):
    """`claims show` left out `ci`, and `tables show` and `tables get` said `None` for a gap, which a script took for a word."""
    data = {"peak": {"value": 5.02, "se": 0.15, "ci": [4.7, 5.3], "p_value": 0.01, "n": 60, "unit": "pct"}, "bare": 1}
    folder = _project(tmp_path / "rates", claims={"n": {"body": "Words.", "data": data}}, tables={"t": {"path": "./t.csv", "key_col": "k"}})
    (folder / "t.csv").write_text("k,x,y\na,,1\nb,2,\n", encoding="utf-8")

    def said(*typed):
        result = CliRunner().invoke(main, [*typed, "--project-dir", str(folder)])
        assert result.exit_code == 0, result.output
        return result.output

    shown = said("claims", "show", "claim/n")
    assert "  peak = 5.02 pct (se=0.15, ci=[4.7, 5.3], p=0.01, n=60)\n" in shown and "  bare = 1\n" in shown
    shown = said("tables", "show", "table/t")
    assert "None" not in shown and [line.split() for line in shown.splitlines()[-2:]] == [["a", "1"], ["b", "2"]]
    assert said("tables", "get", "table/t#a/x") == "\n" and said("tables", "get", "table/t#a/y") == "1\n"


# Scores --------------------------------------------------------------------------------------


def test_a_score_that_is_no_number_is_said():
    """A model whose training diverged wrote `NaN`, and its page had no such score at all."""
    from chartbook.hubs import kept_for_a_page

    given = {"rmse": float("nan"), "mae": float("inf"), "n": 12345678901234567890, "r2": -0.031, "ok": True}
    said = {"rmse": "NaN", "mae": "Infinity", "n": "12345678901234567890", "r2": -0.031, "ok": True}
    assert _typed({"kind": "Model", "metrics": given})["metrics"] == said
    assert kept_for_a_page({"metrics": given, "size": float("nan")}) == {"metrics": said, "size": None}


def test_the_scores_of_a_catalogs_sphinx_site_have_it_too():
    from chartbook.hubs import kept_for_a_page
    from chartbook.writers.sphinx import SphinxWriter

    stored = kept_for_a_page({"metrics": {"rmse": float("nan"), "n": 12345678901234567890, "r2": -0.031, "note": "text"}})
    page = "\n".join(SphinxWriter({"records": [], "pipelines": []}, theme="catalog")._stored_model_sections({}, stored, "p.md"))
    assert "| rmse | NaN |" in page and "| n | 12,345,678,901,234,567,890 |" in page and "| r2 | -0.031 |" in page and "| note | text |" in page


def test_a_review_of_a_whole_pipeline_is_said_by_its_commit():
    """`chartbook review add acme/rates` said `at 54.9843`, the seconds of the pinned snapshot."""
    from chartbook._say import short

    assert short("commit:643d7fe0de83686fec9a7b4d23fc7dc369435c0b@2026-12-28T12:02:54.984314Z") == "643d7fe"
    assert short("sha256:29c1b289e752") == "29c1b28" and short("643d7fe0de83") == "643d7fe" and short(None) == ""
