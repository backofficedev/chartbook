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
    assert not report.ok and any("9.99" in said for said in report.problems)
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
