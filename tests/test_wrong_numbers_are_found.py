"""A wrong number is found wherever it is written, and a right one is read and written whole.

A number beside inline code, after an address with a ``%`` in it, or in a file
the paper imports; a note's, by ``chartbook audit``; a table's column whose
first rows are integers, or whose first row does not have it; dates whose day
and month cannot be told apart.
"""

import datetime
import subprocess
import warnings

import polars as pl
import pytest
import tomli_w

from chartbook import audit, check, claims, crosslinks, index, snapshot, tables, versions
from chartbook.manifest import load_manifest
from chartbook.utils import most_recent_valid_datapoints, text_dates


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _pipeline(tmp_path, note="# N\n", tex=None, extra=None):
    base = tmp_path.resolve() / "p"
    _write(base / "README.md", "# P\n\nhi\n")
    _write(base / "note.md", note)
    manifest = {
        "project": {"id": "acme/p"},
        "claims": {"s": {"name": "S", "body": "b", "data": {"y": {"value": 4.98, "unit": "pct"}}}},
        "notes": {"n": {"path": "./note.md"}},
    }
    if tex is not None:
        _write(base / "paper.tex", "\\documentclass{article}\\begin{document}\n" + tex + "\n\\end{document}\n")
        manifest["project"]["tex_files"] = ["./paper.tex"]
    manifest.update(extra or {})
    _write(base / "chartbook.toml", tomli_w.dumps(manifest))
    return base


def _problems(base):
    return check.check_claims(load_manifest(base), base, allow_untracked=True)


class TestBesideInlineCodeOrMath:
    @pytest.mark.parametrize("start", ["`y10` is", "$\\beta$ is", "- `y10` is", "1. `y10` is", "> `y10` is", "$$x$$ is", "The `y10` is"])
    def test_a_wrong_number_is_found(self, tmp_path, start):
        base = _pipeline(tmp_path, f"# N\n\n{start} [9.99%](cb:claim/s#y).\n")
        assert len(_problems(base)) == 1

    def test_a_link_in_a_code_span_or_an_indented_block_is_still_none(self):
        assert crosslinks.extract_links("`y10` and `[9.99%](cb:claim/s#y)`\n") == []
        assert crosslinks.extract_links("Text.\n\n    [9.99%](cb:claim/s#y)\n") == []

    def test_a_picture_after_code_is_found_and_its_caption_has_no_stand_in(self):
        found = crosslinks.extract_embeds("`y10` in ![The `y10` rate](cb:chart/c)\n")
        assert [(e.ref.name, e.is_block) for e in found] == [("c", False)]
        assert found[0].caption == "The       rate"


class TestThePapersFiles:
    WRONG = "It is \\cbcheck{9.99\\%}{claim/s#y}."

    @pytest.mark.parametrize(
        "address", ["\\url{https://x.org/a%20b}", "\\href{https://x.org/a%20b}{x}", "\\nolinkurl{a%b}", "\\path{a%b}"]
    )
    def test_a_percent_sign_in_an_address_hides_nothing_after_it(self, tmp_path, address):
        base = _pipeline(tmp_path, tex=f"See {address}. {self.WRONG} And \\cbval{{claim/s}}{{nope}}.")
        assert len(_problems(base)) == 2

    def test_a_comment_after_an_address_is_still_one(self, tmp_path):
        base = _pipeline(tmp_path, tex=f"See \\url{{https://x.org/a%20b}}. % {self.WRONG}")
        assert _problems(base) == []

    def test_an_address_that_never_closes_does_not_take_the_next_paragraph(self, tmp_path):
        base = _pipeline(tmp_path, tex=f"See \\url{{https://x.org\n\n{self.WRONG}")
        assert len(_problems(base)) == 1

    @pytest.mark.parametrize(
        "command",
        ["\\input{s/a}", "\\include{s/a}", "\\subfile{s/a}", "\\import{s/}{a}", "\\subimport{s/}{a}", "\\subimport*{s}{a.tex}",
         "\\InputIfFileExists{s/a.tex}{}{}"],
    )
    def test_a_file_read_in_is_checked(self, tmp_path, command):
        base = _pipeline(tmp_path, tex=command)
        _write(base / "s" / "a.tex", self.WRONG + " And \\cbval{claim/s}{nope}.")
        found = _problems(base)
        assert len(found) == 2 and {p.file.name for p in found if "cbval" in p.message} == {"a.tex"}

    def test_a_file_that_need_not_be_there_is_no_fault_and_one_that_must_is(self, tmp_path):
        assert _problems(_pipeline(tmp_path / "a", tex="\\InputIfFileExists{s/a.tex}{}{}")) == []
        notes = []
        base = _pipeline(tmp_path / "b", tex="\\import{s/}{a}")
        claims.check_tex_files([base / "paper.tex"], base, notes=notes)
        assert len(notes) == 1 and "s/a.tex" in notes[0].message

    def test_told_to_follow_no_input_it_reads_the_paper_alone(self, tmp_path):
        base = _pipeline(tmp_path, tex="\\input{s/a}")
        _write(base / "s" / "a.tex", "\\cbval{claim/s}{nope}")
        manifest = load_manifest(base)
        assert claims.check_tex_macros([base / "paper.tex"], base, manifest, follow_inputs=False) == []
        assert len(claims.check_tex_macros([base / "paper.tex"], base, manifest)) == 1


def test_an_audit_fails_for_a_wrong_number_in_a_note(tmp_path):
    base = _pipeline(tmp_path, "# N\n\nThe y is [9.99%](cb:claim/s#y).\n")
    report = audit.audit_assets(base)
    # Said under the claim it cites, as a wrong number of the paper is; among the report's own problems where it cites none audited
    said = [*report.problems, *(one for claim in report.claims for one in claim.inline_errors)]
    assert not report.ok and any("9.99" in one for one in said)
    good = _pipeline(tmp_path / "good", "# N\n\nThe y is [4.98%](cb:claim/s#y).\n")
    assert audit.audit_assets(good).ok


class TestTables:
    TABLES = {
        "t": {"path": "./t.csv", "key_col": "k"},
        "u": {"path": "./u.tex", "data_path": "./u.csv", "key_cols": ["a", "b"]},
    }

    def test_a_column_that_begins_with_integers_keeps_its_fractions(self, tmp_path, monkeypatch):
        base = _pipeline(tmp_path, extra={"tables": self.TABLES})
        _write(base / "t.csv", "k,v\n" + "".join(f"r{i},{i}\n" for i in range(120)) + "x,0.75\ny,1.5\n")
        monkeypatch.chdir(base)
        assert tables.load("t").to_dataframe()["v"].to_list()[-3:] == [119, 0.75, 1.5]

    def test_a_column_only_a_later_row_has_is_written(self, tmp_path, monkeypatch):
        base = _pipeline(tmp_path, extra={"tables": self.TABLES})
        monkeypatch.chdir(base)
        tables.write("t", [{"k": "a", "v": 1}, {"k": "b", "v": 2, "extra": 5}])
        assert (base / "t.csv").read_text(encoding="utf-8") == "k,v,extra\na,1,\nb,2,5\n"

    def test_the_line_to_type_for_several_keys_names_the_data(self, tmp_path, monkeypatch):
        base = _pipeline(tmp_path, extra={"tables": self.TABLES})
        monkeypatch.chdir(base)
        with pytest.raises(ValueError, match=r"tables\.data_path\('u'\)"):
            tables.write("u", pl.DataFrame({"a": [1], "b": [2], "v": [9]}))


class TestTextDates:
    DAYS = [datetime.date(2020, 1, 1) + datetime.timedelta(days=n) for n in range(400)]

    @pytest.mark.parametrize("form", ["%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%d.%m.%Y", "%m/%d/%Y %H:%M", "%Y-%m-%d", "%Y/%m/%d"])
    def test_the_range_is_the_datas_in_any_order_of_day_and_month(self, tmp_path, form):
        pl.DataFrame({"date": [d.strftime(form) for d in self.DAYS] + ["n/a"], "v": range(401)}).write_csv(tmp_path / "d.csv")
        span = index._date_range(str(tmp_path / "d.csv"), "date")
        assert (span["first"][:10], span["last"][:10]) == ("2020-01-01", "2021-02-03")

    def test_the_pages_last_dates_are_too(self, tmp_path):
        pl.DataFrame({"date": [d.strftime("%m/%d/%Y") for d in self.DAYS], "v": range(400)}).write_csv(tmp_path / "d.csv")
        assert most_recent_valid_datapoints(tmp_path / "d.csv") == ("2021-02-03 00:00:00", "2021-02-03 00:00:00")

    def test_days_and_months_that_cannot_be_told_apart_give_no_range(self, tmp_path):
        assert text_dates(pl.Series(["01/02/2020", "03/04/2020"])) is None
        assert text_dates(pl.Series(["13/02/2020", "03/14/2020"])) is None
        pl.DataFrame({"date": ["01/02/2020", "03/04/2020"], "v": [1, 2]}).write_csv(tmp_path / "d.csv")
        assert index._date_range(str(tmp_path / "d.csv"), "date") is None
        assert most_recent_valid_datapoints(tmp_path / "d.csv") == ("N/A", "N/A")

    def test_the_last_dates_beside_text_dates_hold_no_column_whole(self, tmp_path, monkeypatch):
        """Of the other columns only whether each row has a value is asked; the whole table was read."""
        pl.DataFrame({"date": ["2021-01-05", None, "2021-01-07", "2021-01-06"], "a": ["x", "y", None, None], "b": [1.5, 2.5, None, 3.5]}).write_parquet(
            tmp_path / "d.parquet"
        )
        held, collect = [], pl.LazyFrame.collect

        def noting(frame, *args, **options):
            read = collect(frame, *args, **options)
            held.extend(dtype for name, dtype in read.schema.items() if name in ("a", "b") and read.height > 1)
            return read

        monkeypatch.setattr(pl.LazyFrame, "collect", noting)
        assert most_recent_valid_datapoints(tmp_path / "d.parquet") == ("2021-01-05 00:00:00", "2021-01-06 00:00:00")
        assert set(held) == {pl.Boolean}

    def test_a_date_written_as_a_number_is_no_date_in_1970(self, tmp_path):
        pl.DataFrame({"date": [20200131, 20200229], "v": [1, 2]}).write_parquet(tmp_path / "d.parquet")
        assert most_recent_valid_datapoints(tmp_path / "d.parquet") == ("N/A", "N/A")


def test_limits_on_a_table_in_a_source_are_said_to_be_unchecked(tmp_path):
    base = _pipeline(tmp_path, extra={
        "sources": {"db": {"backend": "duckdb", "url": "duckdb:///x.duckdb"}},
        "dataframes": {"t": {"source": "db", "table": "t", "docs_path": "./note.md", "series": {"r": {"unit": "decimal", "bounds": "probability"}}}},
    })
    with pytest.warns(UserWarning, match=r"\[dataframes\.t\] is read from a source, so its series' bounds/range were not checked"):
        assert check.check_series_bounds(load_manifest(base), base) == []


def test_a_snapshots_site_that_took_too_long_is_tried_again(tmp_path, monkeypatch):
    from types import SimpleNamespace

    kept = tmp_path / "kept" / "one"
    monkeypatch.setattr(versions, "_kept", lambda taken: kept)
    monkeypatch.setattr(versions, "_forget_04s", lambda taken: False)
    monkeypatch.setattr(versions, "_placeholder", lambda folder, taken, why: _write(folder / "index.html", why))
    monkeypatch.setattr(snapshot, "materialize", lambda *a, **k: SimpleNamespace(folder=tmp_path))
    calls = []

    def hang(command, *args, **kwargs):
        calls.append(command)
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

    monkeypatch.setattr(versions.subprocess, "run", hang)
    taken = SimpleNamespace(pipeline="acme/p", commit="a" * 40, made_at="2026-01-01T00:00:00Z")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        first, second = versions.render(taken, timeout=1), versions.render(taken, timeout=1)
    assert "took longer" in first.why and "took longer" in second.why
    assert second.now and len(calls) == 2


class TestWhereAPaperLooksForItsFiles:
    WRONG = "It is \\cbcheck{9.99\\%}{claim/s#y}."

    def _in_git(self, tmp_path, tex, ignore=""):
        base = _pipeline(tmp_path, tex=tex)
        _write(base / ".gitignore", ignore)
        subprocess.run(["git", "init", "-q"], cwd=base, check=True)
        return base

    def _said(self, base):
        notes = []
        results = claims.check_tex_files([base / "paper.tex"], base, notes=notes)
        return [r.message for r in results if not r.ok], [n.message for n in notes]

    @pytest.mark.parametrize(
        "tex",
        ["\\input{\\PathToOutput/t.tex}", "\\import{\\PathToOutput/}{t.tex}", "\\subimport{\\currfiledir/x/}{t}", "\\input{tables/t\\i.tex}"],
    )
    def test_a_path_made_of_a_macro_is_noted_and_fails_nothing(self, tmp_path, tex):
        failed, noted = self._said(self._in_git(tmp_path, "\\newcommand{\\PathToOutput}{../_output}\n" + tex))
        assert failed == [] and len(noted) == 1 and "a path made of a macro" in noted[0]

    def test_a_file_the_paper_asks_for_first_need_not_be_there(self, tmp_path):
        base = self._in_git(tmp_path, "\\IfFileExists{sections/draft.tex}{\\input{sections/draft}}{}\n\\input{sections/intor}")
        failed, noted = self._said(base)
        assert len(failed) == 1 and "intor" in failed[0] and noted == []

    @pytest.mark.parametrize("read_in", ["\\import{sections/}{a}", "\\subfile{sections/a}"])
    def test_what_the_build_writes_beside_an_imported_file_is_noted_until_it_does(self, tmp_path, read_in):
        base = self._in_git(tmp_path, read_in, ignore="/sections/gen/\n")
        _write(base / "sections" / "a.tex", "\\input{gen/t.tex}")
        failed, noted = self._said(base)
        assert failed == [] and len(noted) == 1 and "sections/gen/t.tex" in noted[0]

    def test_an_imported_file_looks_in_its_own_folder_first(self, tmp_path):
        base = _pipeline(tmp_path, tex="\\import{sections/}{a}")
        _write(base / "sections" / "a.tex", "\\input{intro}")
        _write(base / "intro.tex", "Another paper's.")
        _write(base / "sections" / "intro.tex", self.WRONG)
        assert len(_problems(base)) == 1

    def test_nothing_after_the_end_is_read(self, tmp_path):
        base = _pipeline(tmp_path, tex="\\input{a}\n\\end{document}\n" + self.WRONG + " \\cbval{claim/s}{nope}")
        _write(base / "a.tex", "Text.\n\\endinput\n" + self.WRONG + " \\cbval{claim/s}{nope}")
        assert _problems(base) == []

    @pytest.mark.parametrize("start", ["\\ifdraft\\endinput\\fi", "\\ifdraft\n\\endinput\n\\fi", "\\IfFileExists{x}{\\endinput}{}"])
    def test_an_end_on_a_condition_ends_nothing(self, tmp_path, start):
        base = _pipeline(tmp_path, tex="\\input{a}")
        _write(base / "a.tex", start + "\n" + self.WRONG)
        assert len(_problems(base)) == 1

    @pytest.mark.parametrize("address", ["\\href[page=2]{https://x.org/a%20b}{t}", "\\url|https://x.org/a%20b|"])
    def test_the_other_forms_of_an_address(self, tmp_path, address):
        assert len(_problems(_pipeline(tmp_path, tex=f"See {address}. {self.WRONG}"))) == 1

    def test_the_export_has_the_values_a_section_cites(self, tmp_path):
        from chartbook import export_tex

        base = _pipeline(tmp_path, tex="\\input{sections/a}")
        _write(base / "sections" / "a.tex", "\\cbtable{nope} \\cbval{acme/up:claim/fit}{r2}")
        report = export_tex.export_tex(base, base / "values.tex")
        assert any("acme/up:claim/fit" in said for said in report.warnings)  # asked for, and said to be unpinned


class TestTheDrawnTable:
    @pytest.mark.parametrize(
        ("cell", "drawn"),
        [
            ("\\textminus 0.5", "−0.5"), ("\\minus0.5", "−0.5"), ("\\nicefrac{1}{2}", "1/2"), ("\\sfrac{1}{2}", "1/2"),
            ("\\numrange{10}{20}", "10–20"), ("\\SIrange{1}{2}{\\percent}", "1–2 %"), ("\\qty{3.2}{\\percent}", "3.2 %"),
            ("\\tablefootnote{3}0.5", "0.5"), ("\\bgroup\\fontsize{14}{16}\\selectfont 0.5\\egroup{}", "0.5"),
            ("\\rotatebox{90}{2020}", "2020"), ("\\rotatebox[origin=c]{90}{2020}", "2020"), ("\\hyperlink{t1}{0.5}", "0.5"),
            ("\\colorbox{red}{0.5}", "0.5"), ("\\href{https://x.org}{0.5}", "0.5"), ("\\hyperref[t1]{0.5}", "0.5"),
            ("\\textcolor[HTML]{FF0000}{0.5}", "0.5"), ("\\best{0.5}", "0.5"), ("\\best{}0.5", "0.5"),
        ],
    )
    def test_a_cell_shows_the_number_latex_shows(self, cell, drawn):
        from chartbook import texir

        runs = texir._runs(cell)
        assert "".join(run["v"] for run in runs).replace("- ", "-").replace("− ", "−") == drawn

    def test_a_command_of_two_arguments_nobody_knows_is_not_guessed_at(self):
        from chartbook import texir

        with pytest.raises(texir.TexTableError, match=r"\\withse takes several arguments"):
            texir._runs("\\withse{0.5}{0.1}")


def test_years_of_two_digits_are_not_the_first_century(tmp_path):
    days = [datetime.date(1995, 1, 1) + datetime.timedelta(days=30 * n) for n in range(350)]
    pl.DataFrame({"date": [d.strftime("%m/%d/%y") for d in days], "v": range(350)}).write_csv(tmp_path / "d.csv")
    assert most_recent_valid_datapoints(tmp_path / "d.csv") == ("N/A", "N/A")
    for written in (["20-01-31", "20-02-28"], ["01/31/2020", "02/28/20"]):
        dates = text_dates(pl.Series(written))
        assert dates is None or dates.null_count() == 2


def test_a_picture_tables_preview_is_in_the_index_and_is_kept(tmp_path):
    from pathlib import Path

    from chartbook.writers.react import ReactWriter

    base = _pipeline(tmp_path, extra={"tables": {"t": {"path": "./t.tex", "preview_path": "./t.png"}}})
    _write(base / "t.tex", "\\begin{tblr}{ll} a & b \\end{tblr}\n")
    record = next(r for r in index.build_index(load_manifest(base))["records"] if r.get("kind") == "Table")
    assert record["preview_path"] == "./t.png"
    assert "_static/t.preview.png" in ReactWriter._files_of([{"key": "t", "preview_file": "_static/t.preview.png"}], Path("."))


def test_an_unpublished_asset_is_refused_by_the_projects_own_id_too(tmp_path):
    from chartbook import publish

    secret = {"claims": {"secret": {"name": "S", "body": "b", "publish": False, "data": {"y": {"value": 4.98, "unit": "pct"}}}}}
    base = _pipeline(tmp_path, extra=secret)
    _write(base / "README.md", "# P\n\n[4.98](cb:acme/p:claim/secret#y)\n")
    manifest = load_manifest(base)
    manifest["project"].setdefault("readme", "README.md")
    with pytest.raises(Exception, match="unpublished asset 'claim/secret'"):
        publish._check_publish_crossrefs(manifest, base)


def test_an_edit_saved_during_the_first_build_is_built(tmp_path):
    from chartbook.incremental import watch

    state = {"file": 1}
    built = []

    def build():
        built.append(state["file"])
        state["file"] = 2

    assert watch(build, lambda: dict(state), echo=lambda _: None, sleep=lambda _: None, max_polls=3) == 2
    assert built == [1, 2]


def test_a_glob_that_is_no_pattern_stops_no_build():
    from chartbook.writers.react_nav import glob_regex

    assert glob_regex("ch[9-1]*").match("ch5") is None and glob_regex("ch[1-9]*").match("ch5")


def test_a_cut_table_says_so_and_an_empty_cell_is_empty():
    from chartbook.writers import sphinx

    assert sphinx._first_of(200, 200, "rows") == ""
    assert sphinx._first_of(200, 301, "rows") == "*The first 200 of 301 rows.*"


def test_a_snapshot_during_a_merge_names_the_way_out_and_not_a_commit(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from chartbook.cli import main

    base = _pipeline(tmp_path)
    git = ["git", "-c", "user.name=Lee", "-c", "user.email=lee@example.edu"]
    _write(base / "chartbook.lock", "{}\n")
    for step in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "one"]):
        subprocess.run([*git, *step], cwd=base, check=True)
    _write(base / "chartbook.lock", "<<<<<<< HEAD\n{}\n=======\n{ }\n>>>>>>> theirs\n")
    monkeypatch.chdir(base)
    monkeypatch.setenv("CHARTBOOK_STORE", str(tmp_path / "store"))
    result = CliRunner().invoke(main, ["snapshot"])
    assert result.exit_code == 1
    assert "git checkout --ours chartbook.lock" in result.output and "is not committed: commit it" not in result.output


class TestWhatIsSaid:
    @pytest.mark.parametrize(
        ("cell", "drawn"),
        [
            ("1\\nicefrac{1}{2}", "1 1/2"), ("\\SI{3.2}{\\kilo\\metre}", "3.2 km"), ("\\qty{3.2}{\\milli\\second}", "3.2 ms"),
            ("\\SI{90}{\\kilo\\metre\\per\\hour}", "90 km/h"), ("\\SI{2}{\\metre\\squared}", "2 m²"), ("\\SI{5}{\\%}", "5 %"),
            ("\\SI{3}{\\USD\\per\\hour}", "3 USD/h"), ("\\SI{3}{\\million\\USD}", "3 million USD"), ("\\SI{4}{km/h}", "4 km/h"), ("\\SI{25}{\\text{bps}}", "25 bps"),
        ],
    )
    def test_a_unit_is_drawn_and_a_mixed_number_is_two(self, cell, drawn):
        from chartbook import texir

        assert "".join(run["v"] for run in texir._runs(cell)) == drawn

    def test_a_file_that_is_not_there_is_no_citation(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from chartbook.cli import main

        base = _pipeline(tmp_path, tex="\\input{sections/gone} \\cbcheck{4.98\\%}{claim/s#y}")
        subprocess.run(["git", "init", "-q"], cwd=base, check=True)
        monkeypatch.chdir(base)
        result = CliRunner().invoke(main, ["claims", "check-tex"])
        assert result.exit_code == 1 and "sections/gone.tex, which is not in the project" in result.output
        assert "\\cbcheck{}{}" not in result.output and " failed." not in result.output
        assert "1 file that the paper reads in is not there." in result.output


class TestTheEndOfAPaper:
    WRONG = "It is \\cbcheck{9.99\\%}{claim/s#y}."

    @pytest.mark.parametrize(
        "before",
        [
            "\\ifdefined\\alreadyread\n  \\endinput % read once\n\\fi", "\\ifdefined\\x\\endinput\\relax\n\\fi", "\\ifshort\\end{document}\\fi",
            "\\begin{filecontents*}{a.tex}\n\\end{document}\n\\end{filecontents*}", "\\lstinline|\\end{document}| and",
            "\\IfFileExists{x}{\\endinput % c\n}{}",
        ],
    )
    def test_one_that_may_not_be_reached_ends_nothing(self, tmp_path, before):
        assert len(_problems(_pipeline(tmp_path, tex=f"{before}\n{self.WRONG}"))) == 1

    def test_a_switch_made_and_closed_before_it_is_no_condition(self, tmp_path):
        tex = "\\newif\\ifdraft\n\\ifdraft a\\else b\\fi \\ifthenelse{a}{b}{c} % \\ifx {\n\\end{document}\n" + self.WRONG
        assert _problems(_pipeline(tmp_path, tex=tex)) == []

    @pytest.mark.parametrize(
        "before",
        [
            "\\url{https://x.org/a%20b.pdf}", "\\verb|{| \\lstinline|\\ifx|", "\\begin{verbatim}\n{ \\ifx\n\\end{verbatim}",
            "\\newcommand{\\ifempty}[1]{#1}", "\\ifstrequal {a}{b}{c}{d}", "\\iffalse { \\fi", "\\ifx\\a\\b a\\fi", "% {",
            "\\let\\ifold\\ifnew", "\\newcommand\\ifempty[1]{#1}",
        ],
    )
    def test_nothing_after_it_is_read_whatever_came_before(self, tmp_path, before):
        tex = f"{before}\n\\end{{document}}\n{self.WRONG} \\cbval{{claim/s}}{{nope}}"
        assert _problems(_pipeline(tmp_path, tex=tex)) == []

    @pytest.mark.parametrize("line", ["\\let\\code\\lstinline", "\\newcommand{\\code}{\\lstinline}", "\\lstinline"])
    def test_a_verbatim_command_only_named_hides_nothing(self, tmp_path, line):
        base = _pipeline(tmp_path, tex=f"{line}\n{self.WRONG} \\cbval{{claim/s}}{{nope}}")
        assert len(_problems(base)) == 2

    def test_a_missing_file_of_an_imported_one_is_not_passed_over(self, tmp_path):
        base = _pipeline(tmp_path, tex="\\import{sections/}{intro}")
        subprocess.run(["git", "init", "-q"], cwd=base, check=True)
        _write(base / "sections" / "intro.tex", "\\input{../tables/gone.tex}")
        (found,) = claims.check_tex_files([base / "paper.tex"], base, notes=[])
        assert not found.ok and "tables/gone.tex, which is not in the project" in found.message
        # Beside the project, where the main file's own folder leads, it is outside it
        _write(base.parent / "tables" / "gone.tex", "x")
        notes = []
        assert claims.check_tex_files([base / "paper.tex"], base, notes=notes) == [] and "outside the project" in notes[0].message

    @pytest.mark.parametrize("name", ["table_0.5", "sections/res_v1.2", "a.b.tex"])
    def test_a_dot_in_a_files_name_is_no_ending(self, tmp_path, name):
        base = _pipeline(tmp_path, tex=f"\\input{{{name}}}")
        _write(base / f"{name.removesuffix('.tex')}.tex", self.WRONG)
        assert len(_problems(base)) == 1

    def test_a_file_outside_the_project_read_from_a_section_is_noted(self, tmp_path):
        base = _pipeline(tmp_path)
        subprocess.run(["git", "init", "-q"], cwd=base, check=True)
        _write(base / "paper" / "main.tex", "\\input{sections/intro} \\input{|\"date\"}")
        _write(base / "paper" / "sections" / "intro.tex", "\\input{../../shared/x.tex}")
        notes = []
        assert claims.check_tex_files([base / "paper" / "main.tex"], base, notes=notes) == []
        assert len(notes) == 1 and "outside the project" in notes[0].message


@pytest.mark.parametrize(
    ("cell", "drawn"),
    [("\\setstretch{1}0.5", "0.5"), ("\\sisetup{detect-all}0.5", "0.5"), ("\\frac12", "1/2"), ("\\minitab[c]{a}", "a"), ("\\ensuremath{0.5}{***}", "0.5***")],
)
def test_what_sets_a_cell_is_not_drawn_in_it(cell, drawn):
    from chartbook import texir

    assert "".join(run["v"] for run in texir._runs(cell)) == drawn


def test_an_indented_block_after_display_math_is_code():
    assert crosslinks.extract_links("$$\nx\n$$\n    [9.99%](cb:claim/s#y)\n") == []
    # In a paragraph it is text, and so is the line after it
    assert len(crosslinks.extract_links("Text\n$$x$$\n    so [9.99%](cb:claim/s#y)\n")) == 1
