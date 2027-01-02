"""Tests for pre-0.9.3 snapshot compatibility, chart-only project run UX, review floor message, and transitive dataframe audit."""

from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path

import polars as pl
from click.testing import CliRunner

from chartbook import audit, config, hashing, manifest as manifest_mod, reviews, textcharts
from chartbook.cli import main


def _git_init(folder: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=folder, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=folder, check=True)


def _git_commit(folder: Path, msg: str = "init") -> None:
    subprocess.run(["git", "add", "."], cwd=folder, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=folder, check=True)


def test_pre_0_9_3_stored_snapshot_script_chart_with_data_and_y_is_not_hijacked(tmp_path: Path):
    (tmp_path / "_output").mkdir()
    (tmp_path / "_output/curve.html").write_text("<html><body>script chart</body></html>", encoding="utf-8")
    (tmp_path / "chartbook.toml").write_text(
        """
[project]
id = "acme/legacy"
name = "Legacy"

[charts.curve]
name = "Yield curve"
path = "./_output/curve.html"
data = "FRED H.15"
y = "percent"
caption = "Monthly."
""".strip()
        + "\n",
        encoding="utf-8",
    )

    # Reading as a stored snapshot from before 0.9.3 leaves it as a script chart
    with config.reading_a_stored_version():
        loaded = manifest_mod.load_manifest(tmp_path)
        chart_entry = loaded["charts"]["curve"]
        assert not textcharts.is_text(chart_entry, "curve")
        assert chart_entry["path"] == "./_output/curve.html"
        spec = hashing.asset_spec_dict("chart", chart_entry, tmp_path, name="curve")
        assert "drawn_from" not in spec
        assert "caption" in hashing.method_in(spec)

        # Even if the pre-0.9.3 script chart sits under ./_output/charts/ with a different filename
        custom_entry = {"name": "Custom", "path": "./_output/charts/custom_curve.html", "data": "FRED H.15", "caption": "Monthly."}
        assert not textcharts.is_text(custom_entry, "curve2")
        spec2 = hashing.asset_spec_dict("chart", custom_entry, tmp_path, name="curve2")
        assert "drawn_from" not in spec2
        assert "caption" in hashing.method_in(spec2)

    # Reading as a local working manifest still refuses `path` + `data`/`y`
    try:
        manifest_mod.load_manifest(tmp_path)
    except ValueError as err:
        assert "path" in str(err)
    else:
        raise AssertionError("Expected local working manifest to refuse path + data/y")


def test_chart_only_project_needs_no_script_trust_and_has_clean_run(tmp_path: Path, monkeypatch):
    from tests.fixtures import kept_out_of_home

    with kept_out_of_home(tmp_path / "home"):
        proj = tmp_path / "charts_only"
        proj.mkdir()
        (proj / "_data").mkdir()
        pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "dgs10": [4.1, 4.2]}).write_parquet(proj / "_data/y.parquet")
        (proj / "chartbook.toml").write_text(
            """
[project]
id = "acme/charts-only"
name = "Charts Only"

[dataframes.y]
path = "./_data/y.parquet"
date_col = "date"
series.dgs10 = { name = "10Y", unit = "pct" }

[charts.yields]
name = "Yields"
data = "dataframe/y"
y = ["dgs10"]
""".strip()
            + "\n",
            encoding="utf-8",
        )
        _git_init(proj)
        _git_commit(proj)
        # Note: folder is NOT trusted! Yet `chartbook run` should NOT ask for script trust or say build script wasn't run
        monkeypatch.chdir(proj)
        res = CliRunner().invoke(main, ["run"])
        assert res.exit_code == 0, res.output
        assert "not trusted" not in res.output.lower()
        assert "script was not run" not in res.output.lower()
        assert (proj / "_output/charts/yields.html").is_file()
        assert (proj / "_output/charts/yields.pdf").is_file()


def test_review_add_requires_chartbook_0_9_3_names_text_charts_as_reason(tmp_path: Path, monkeypatch):
    from tests.fixtures import kept_out_of_home

    with kept_out_of_home(tmp_path / "home"):
        proj = tmp_path / "p"
        proj.mkdir()
        (proj / "_data").mkdir()
        pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "dgs10": [4.1, 4.2]}).write_parquet(proj / "_data/y.parquet")
        (proj / "chartbook.toml").write_text(
            """
[project]
id = "acme/p"
name = "P"
requires_chartbook = ">=0.9.2"

[dataframes.y]
path = "./_data/y.parquet"
date_col = "date"
series.dgs10 = { name = "10Y", unit = "pct" }

[charts.yields]
name = "Yields"
data = "dataframe/y"
y = ["dgs10"]
""".strip()
            + "\n",
            encoding="utf-8",
        )
        _git_init(proj)
        _git_commit(proj)
        monkeypatch.chdir(proj)
        assert CliRunner().invoke(main, ["charts", "draw"]).exit_code == 0
        res = CliRunner().invoke(main, ["review", "add", "dataframe/y", "--scope", "method", "--verdict", "approved", "--set", "reviewer=ann"])
        assert res.exit_code == 0, res.output
        assert "charts written as text" in res.output
        assert "cannot read this review" not in res.output


def test_dataframe_series_change_under_reviewed_text_chart_fails_audit(tmp_path: Path, monkeypatch):
    from tests.fixtures import kept_out_of_home

    with kept_out_of_home(tmp_path / "home"):
        proj = tmp_path / "p"
        proj.mkdir()
        (proj / "_data").mkdir()
        pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "dgs10": [4.1, 4.2], "dgs20": [4.5, 4.6]}).write_parquet(proj / "_data/y.parquet")
        toml_path = proj / "chartbook.toml"
        toml_path.write_text(
            """
[project]
id = "acme/p"
name = "P"

[dataframes.y]
path = "./_data/y.parquet"
date_col = "date"
series.dgs10 = { column = "dgs10", name = "10Y", unit = "pct" }

[charts.yields]
name = "Yields"
data = "dataframe/y"
y = ["dgs10"]
""".strip()
            + "\n",
            encoding="utf-8",
        )
        _git_init(proj)
        _git_commit(proj)
        monkeypatch.chdir(proj)
        assert CliRunner().invoke(main, ["charts", "draw"]).exit_code == 0
        assert CliRunner().invoke(main, ["review", "add", "dataframe/y", "--scope", "method", "--verdict", "approved", "--set", "reviewer=ann"]).exit_code == 0
        assert CliRunner().invoke(main, ["review", "add", "chart/yields", "--scope", "method", "--verdict", "approved", "--set", "reviewer=ann"]).exit_code == 0

        # Now change series.dgs10.column on the dataframe underneath the reviewed chart
        toml_path.write_text(toml_path.read_text(encoding="utf-8").replace('column = "dgs10"', 'column = "dgs20"'), encoding="utf-8")
        # Both: dataframe method review is now stale, AND textcharts.not_as_drawn flags chart/yields!
        loaded = manifest_mod.load_manifest(proj)
        assert "yields" in textcharts.not_as_drawn(proj, loaded)
        ls_res = CliRunner().invoke(main, ["review", "ls"])
        assert ls_res.exit_code == 0 and "dataframe/y" in ls_res.output
        audit_res = CliRunner().invoke(main, ["audit"])
        assert audit_res.exit_code != 0


def test_chart_only_run_frozen_ignores_chartbook_links(tmp_path: Path, monkeypatch):
    from tests.fixtures import kept_out_of_home

    with kept_out_of_home(tmp_path / "home"):
        up = tmp_path / "up"
        up.mkdir()
        (up / "_data").mkdir()
        pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "dgs10": [4.1, 4.2]}).write_parquet(up / "_data/y.parquet")
        (up / "chartbook.toml").write_text(
            '[project]\nid = "acme/up"\nname = "Up"\n\n[dataframes.y]\npath = "./_data/y.parquet"\ndate_col = "date"\nseries.dgs10 = { name = "10Y", unit = "pct" }\n',
            encoding="utf-8",
        )
        _git_init(up)
        _git_commit(up)
        monkeypatch.chdir(up)
        assert CliRunner().invoke(main, ["snapshot", "--as-is"]).exit_code == 0

        # Downstream chart-only project pins acme/up, and also links to `up` via chartbook.links.toml
        down = tmp_path / "down"
        down.mkdir()
        (down / "chartbook.toml").write_text(
            '[project]\nid = "acme/down"\nname = "Down"\n\n[dependencies]\n"acme/up" = {}\n\n[charts.yields]\nname = "Yields"\ndata = "acme/up:dataframe/y"\ny = ["dgs10"]\n',
            encoding="utf-8",
        )
        _git_init(down)
        _git_commit(down)
        monkeypatch.chdir(down)
        assert CliRunner().invoke(main, ["lock", "inputs", "--update"]).exit_code == 0

        # Mutate the upstream working folder and link to it
        pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "dgs10": [9.9, 9.9]}).write_parquet(up / "_data/y.parquet")
        (down / "chartbook.links.toml").write_text(f'[links]\n"acme/up" = "{up.as_posix()}"\n', encoding="utf-8")

        # Under --frozen, draw_text_charts MUST read the pinned snapshot (4.1, 4.2), NOT the linked folder (9.9)!
        res = CliRunner().invoke(main, ["run", "--frozen"])
        assert res.exit_code == 0, res.output
        fig = textcharts.figure_from_html((down / "_output/charts/yields.html").read_text(encoding="utf-8"))
        assert fig is not None
        assert textcharts.points(fig)["dgs10"].values["2026-01-01"] == 4.1
