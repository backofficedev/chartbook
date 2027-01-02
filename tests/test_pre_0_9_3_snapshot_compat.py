"""Tests for pre-0.9.3 snapshot compatibility, chart-only project run UX, review floor message, and transitive dataframe audit."""

from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path

import polars as pl
from click.testing import CliRunner

from chartbook import audit, code, config, gitcache, hashing, index, manifest as manifest_mod, reviews, snapshot, store, textcharts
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
        # OR even at the exact path ./_output/charts/<name>.html!
        custom_entry = {"name": "Custom", "path": "./_output/charts/custom_curve.html", "data": "FRED H.15", "caption": "Monthly."}
        exact_entry = {"name": "Exact", "path": "./_output/charts/curve.html", "data": "FRED H.15", "caption": "Monthly."}
        assert not textcharts.is_text(custom_entry, "curve2")
        assert not textcharts.is_text(exact_entry, "curve")
        for nm, ent in (("curve2", custom_entry), ("curve", exact_entry)):
            spec_n = hashing.asset_spec_dict("chart", ent, tmp_path, name=nm)
            assert "drawn_from" not in spec_n
            assert "caption" in hashing.method_in(spec_n)

    # Reading as a local working manifest still refuses `path` + `data`/`y`
    try:
        manifest_mod.load_manifest(tmp_path)
    except ValueError as err:
        assert "path" in str(err)
    else:
        raise AssertionError("Expected local working manifest to refuse path + data/y")


def test_pre_0_9_3_stored_snapshot_hash_parity_across_snapshot_index_code_and_reviews(tmp_path: Path):
    """All hash callers agree on pre-0.9.3 script charts (even under ./_output/charts/<name>.html) and 0.9.3+ text charts."""
    (tmp_path / "_output/charts").mkdir(parents=True)
    for rel in ("_output/curve.html", "_output/charts/custom_curve.html", "_output/charts/same_name.html"):
        (tmp_path / rel).write_text("<html><body>script chart</body></html>", encoding="utf-8")
    (tmp_path / "_data").mkdir()
    pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "v": [1.0, 2.0]}).write_parquet(tmp_path / "_data/d.parquet")
    (tmp_path / "chartbook.toml").write_text(
        """
[project]
id = "acme/legacy"
name = "Legacy"

[dataframes.d]
path = "./_data/d.parquet"
date_col = "date"
series.v = { name = "V", unit = "pct" }

[charts.curve]
name = "Yield curve"
path = "./_output/curve.html"
data = "FRED H.15"
caption = "Monthly."

[charts.custom]
name = "Custom"
path = "./_output/charts/custom_curve.html"
data = "FRED H.15"
caption = "Monthly."

[charts.same_name]
name = "Same name"
path = "./_output/charts/same_name.html"
data = "FRED H.15"
caption = "Monthly."

[charts.modern_text]
name = "Modern text"
data = "dataframe/d"
y = ["v"]
caption = "Modern."
""".strip()
        + "\n",
        encoding="utf-8",
    )

    with config.reading_a_stored_version():
        loaded = manifest_mod.load_manifest(tmp_path)
        for script_name in ("curve", "custom", "same_name"):
            assert not textcharts.is_text(loaded["charts"][script_name], script_name)
        assert textcharts.is_text(loaded["charts"]["modern_text"], "modern_text")

        built = index.build_index(loaded)
        by_id = {r["id"]: r for r in built["records"] if isinstance(r, dict)}
        for script_name in ("curve", "custom", "same_name"):
            cid = f"acme/legacy:chart/{script_name}"
            rec = by_id[cid]
            expected_spec, _ = hashing.definition_hashes("chart", loaded["charts"][script_name], tmp_path, name=script_name)
            expected_method = hashing.method_hash("chart", loaded["charts"][script_name], tmp_path, name=script_name)
            assert rec["spec_hash"] == expected_spec
            assert rec["method_hash"] == expected_method
            assert "drawn_from" not in (reviews._definition_now(loaded, "acme/legacy", cid, tmp_path) or {})
            made = {f"chart/{script_name}": {}}
            code.give_the_hashes(loaded, {}, made, tmp_path)
            assert made[f"chart/{script_name}"]["method_hash"] == expected_method

        # Modern 0.9.3+ text chart still keeps drawn_from in stored snapshots
        modern_def = reviews._definition_now(loaded, "acme/legacy", "acme/legacy:chart/modern_text", tmp_path)
        assert modern_def is not None and modern_def.get("drawn_from") == "dataframe/d"

    # End-to-end snapshot.hashes_to_review + snapshot._declared_definitions on a simulated pre-0.9.3 snapshot
    local_store = store.FolderStore(tmp_path / "store")
    doc_dir = tmp_path / "snap_docs"
    doc_dir.mkdir()
    (doc_dir / "chartbook.toml").write_text(
        (tmp_path / "chartbook.toml").read_text(encoding="utf-8").split("[charts.modern_text]")[0],
        encoding="utf-8",
    )
    doc_obj = local_store.put(doc_dir)
    html_obj = local_store.put(tmp_path / "_output/curve.html")
    taken = snapshot.Snapshot(
        pipeline="acme/legacy",
        commit="0" * 40,
        subdirectory="",
        made_at="2026-01-01T00:00:00Z",
        documents={"content_hash": doc_obj.content_hash, "size_bytes": doc_obj.size_bytes},
        assets={
            "chart/curve": {"kind": "chart", "content_hash": html_obj.content_hash, "size_bytes": html_obj.size_bytes, "location": {"kind": "file", "path": "./_output/curve.html"}},
            "chart/custom": {"kind": "chart", "content_hash": html_obj.content_hash, "size_bytes": html_obj.size_bytes, "location": {"kind": "file", "path": "./_output/charts/custom_curve.html"}},
            "chart/same_name": {"kind": "chart", "content_hash": html_obj.content_hash, "size_bytes": html_obj.size_bytes, "location": {"kind": "file", "path": "./_output/charts/same_name.html"}},
        },
    )
    recovered = snapshot.hashes_to_review(taken, local_store, ["chart/curve", "chart/custom", "chart/same_name"])
    laid_dir = tmp_path / "laid"
    laid_dir.mkdir()
    declared = snapshot._declared_definitions(
        taken,
        local_store,
        {f"chart/{n}": {} for n in ("curve", "custom", "same_name")},
        snapshot.document_files(taken, local_store),
        laid_dir,
    )
    with config.reading_a_stored_version():
        for script_name in ("curve", "custom", "same_name"):
            expected_method = hashing.method_hash("chart", loaded["charts"][script_name], tmp_path, name=script_name)
            expected_spec, _ = hashing.definition_hashes("chart", loaded["charts"][script_name], tmp_path, name=script_name)
            assert recovered[f"chart/{script_name}"]["method_hash"] == expected_method
            assert declared[f"chart/{script_name}"][0] == expected_spec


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
        # Even a broken .venv in a chart-only project must not produce script-env warnings or fail
        broken_py = proj / ".venv/bin/python"
        broken_py.parent.mkdir(parents=True)
        broken_py.symlink_to("/nonexistent/python")
        # Note: folder is NOT trusted! Yet `chartbook run` should NOT ask for script trust or say build script wasn't run
        monkeypatch.chdir(proj)
        res = CliRunner().invoke(main, ["run"])
        assert res.exit_code == 0, res.output
        assert "not trusted" not in res.output.lower()
        assert "script was not run" not in res.output.lower()
        assert ".venv" not in res.output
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


def test_run_frozen_ignores_linked_shade_dataframe(tmp_path: Path, monkeypatch):
    from tests.fixtures import kept_out_of_home

    with kept_out_of_home(tmp_path / "home"):
        up = tmp_path / "up"
        up.mkdir()
        (up / "_data").mkdir()
        pl.DataFrame({"peak": [date(2026, 2, 1)], "trough": [date(2026, 4, 1)]}).write_parquet(up / "_data/rec.parquet")
        (up / "chartbook.toml").write_text(
            '[project]\nid = "acme/up"\nname = "Up"\n\n[dataframes.rec]\npath = "./_data/rec.parquet"\n',
            encoding="utf-8",
        )
        _git_init(up)
        _git_commit(up)
        monkeypatch.chdir(up)
        assert CliRunner().invoke(main, ["snapshot", "--as-is"]).exit_code == 0

        down = tmp_path / "down"
        down.mkdir()
        (down / "_data").mkdir()
        pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 12, 1)], "v": [1.0, 2.0]}).write_parquet(down / "_data/y.parquet")
        (down / "chartbook.toml").write_text(
            """
[project]
id = "acme/down"
name = "Down"

[dependencies]
"acme/up" = {}

[dataframes.y]
path = "./_data/y.parquet"
date_col = "date"
series.v = { name = "V", unit = "pct" }

[charts.c]
name = "C"
data = "dataframe/y"
y = ["v"]
shade = [{ label = "Rec", data = "acme/up:dataframe/rec", start = "peak", end = "trough" }]
""".strip()
            + "\n",
            encoding="utf-8",
        )
        _git_init(down)
        _git_commit(down)
        monkeypatch.chdir(down)
        assert CliRunner().invoke(main, ["run"]).exit_code == 0

        # Mutate upstream shade dataframe and link to it
        pl.DataFrame({"peak": [date(2026, 7, 1)], "trough": [date(2026, 9, 1)]}).write_parquet(up / "_data/rec.parquet")
        (down / "chartbook.links.toml").write_text(f'[links]\n"acme/up" = "{up.as_posix()}"\n', encoding="utf-8")

        res = CliRunner().invoke(main, ["run", "--frozen"])
        assert res.exit_code == 0, res.output
        fig = textcharts.figure_from_html((down / "_output/charts/c.html").read_text(encoding="utf-8"))
        assert fig is not None
        rects = [s for s in fig["layout"]["shapes"] if s.get("type") == "rect"]
        assert len(rects) == 1 and rects[0]["x0"] == "2026-02-01" and rects[0]["x1"] == "2026-04-01"


def test_draw_attaches_prior_drawn_charts_on_unexpected_write_failure(tmp_path: Path, monkeypatch):
    (tmp_path / "_data").mkdir()
    pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "v": [1.0, 2.0]}).write_parquet(tmp_path / "_data/y.parquet")
    (tmp_path / "chartbook.toml").write_text(
        """
[project]
id = "acme/p"
name = "P"

[dataframes.y]
path = "./_data/y.parquet"
date_col = "date"
series.v = { name = "V", unit = "pct" }

[charts.a_first]
name = "First"
data = "dataframe/y"
y = ["v"]

[charts.b_second]
name = "Second"
data = "dataframe/y"
y = ["v"]
""".strip()
        + "\n",
        encoding="utf-8",
    )
    orig_pdf = textcharts.pdf_of
    calls = {"n": 0}

    def boom_on_second(fig):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("synthetic render error")
        return orig_pdf(fig)

    monkeypatch.setattr(textcharts, "pdf_of", boom_on_second)
    try:
        textcharts.draw(tmp_path)
    except textcharts.TextChartError as err:
        assert "b_second" in str(err)
        assert [d.name for d in err.drawn] == ["a_first"]
    else:
        raise AssertionError("Expected TextChartError on second chart failure")


def test_publish_text_chart_keeps_canonical_declaration_and_stages_unpublished_backing_as_static(tmp_path: Path):
    from chartbook import publish, tomlfile

    proj = tmp_path / "proj"
    (proj / "_data").mkdir(parents=True)
    pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 12, 1)], "v": [1.0, 2.0]}).write_parquet(proj / "_data/pub.parquet")
    pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 12, 1)], "v": [3.0, 4.0]}).write_parquet(proj / "_data/priv.parquet")
    pl.DataFrame({"peak": [date(2026, 2, 1)], "trough": [date(2026, 4, 1)]}).write_parquet(proj / "_data/rec.parquet")
    (proj / "chartbook.toml").write_text(
        """
[project]
id = "acme/pub"
name = "Pub"

[dataframes.pub]
path = "./_data/pub.parquet"
date_col = "date"
series.v = { name = "V", unit = "pct" }

[dataframes.priv]
path = "./_data/priv.parquet"
date_col = "date"
publish = false
series.v = { name = "Private", unit = "pct" }

[dataframes.rec]
path = "./_data/rec.parquet"
publish = false

[charts.pub_chart]
name = "Public"
data = "dataframe/pub"
y = ["v"]

[charts.priv_backed]
name = "Private backed"
data = "dataframe/priv"
y = ["v"]

[charts.priv_shaded]
name = "Private shaded"
data = "dataframe/pub"
y = ["v"]
shade = [{ label = "Rec", data = "dataframe/rec", start = "peak", end = "trough" }]

[claims.on_priv]
name = "Claim on downgraded published text chart"
body = "Rate moved ([chart](cb:chart/priv_backed))."
shown_by = [{ asset = "chart/priv_backed", x_range = ["2026-01", "2026-12"] }]
""".strip()
        + "\n",
        encoding="utf-8",
    )
    _git_init(proj)
    _git_commit(proj)
    textcharts.draw(proj)

    pub_dir = tmp_path / "staged"
    publish.publish_pipeline(pub_dir, proj)

    raw_staged = tomlfile.read(pub_dir / "chartbook.toml")
    # Public text chart has no loader-filled path on disk, so it stays a canonical text chart even under reading_a_stored_version()
    assert "path" not in raw_staged["charts"]["pub_chart"]
    assert raw_staged["charts"]["pub_chart"]["data"] == "dataframe/pub"
    # Charts whose backing data or shade dataframe had publish=false become static rendered charts
    for static_name in ("priv_backed", "priv_shaded"):
        st = raw_staged["charts"][static_name]
        assert st["path"] == textcharts.paths_of(static_name)[0]
        assert "data" not in st and "y" not in st and "shade" not in st

    # Staged manifest loads cleanly both normally and under reading_a_stored_version(), with matching spec_hash on pub_chart
    from chartbook import shown

    orig_manifest = manifest_mod.load_manifest(proj)
    orig_spec = hashing.hash_asset_spec("chart", orig_manifest["charts"]["pub_chart"], proj, name="pub_chart")
    for stored_mode in (False, True):
        ctx = config.reading_a_stored_version() if stored_mode else _nullcontext()
        with ctx:
            staged_manifest = manifest_mod.load_manifest(pub_dir)
            assert textcharts.is_text(staged_manifest["charts"]["pub_chart"], "pub_chart")
            assert not textcharts.is_text(staged_manifest["charts"]["priv_backed"], "priv_backed")
            assert not textcharts.is_text(staged_manifest["charts"]["priv_shaded"], "priv_shaded")
            staged_spec = hashing.hash_asset_spec("chart", staged_manifest["charts"]["pub_chart"], pub_dir, name="pub_chart")
            assert staged_spec == orig_spec
            # shown_by claim referencing the downgraded published text chart validates cleanly
            assert shown.problem("chart/priv_backed", {"x_range": "2026-01..2026-12"}, pub_dir, staged_manifest) is None


def _nullcontext():
    import contextlib

    return contextlib.nullcontext()


def test_merged_manifest_cache_separates_normal_and_stored_version_reads(tmp_path: Path):
    (tmp_path / "_output").mkdir()
    (tmp_path / "_output/curve.html").write_text("<html><body>script chart</body></html>", encoding="utf-8")
    (tmp_path / "chartbook.toml").write_text(
        '[project]\nid = "acme/cache"\nname = "Cache"\n\n[charts.curve]\nname = "Curve"\npath = "./_output/curve.html"\ndata = "FRED"\n',
        encoding="utf-8",
    )
    with config.reading_a_stored_version():
        loaded = manifest_mod.load_manifest(tmp_path)
        assert not textcharts.is_text(loaded["charts"]["curve"], "curve")
    # Immediately reading the same folder outside reading_a_stored_version() must NOT hit the stored cache
    try:
        manifest_mod.load_manifest(tmp_path)
    except ValueError as err:
        assert "path" in str(err)
    else:
        raise AssertionError("Expected local manifest load to refuse path + data after stored read")


def test_adopted_definition_review_on_text_chart_in_git_dependency_matches_method_hash(tmp_path: Path, monkeypatch):
    from tests.fixtures import kept_out_of_home

    with kept_out_of_home(tmp_path / "home"):
        up = tmp_path / "up"
        (up / "_data").mkdir(parents=True)
        pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "v": [1.0, 2.0]}).write_parquet(up / "_data/y.parquet")
        (up / "chartbook.toml").write_text(
            """
[project]
id = "acme/up"
name = "Up"

[dataframes.y]
path = "./_data/y.parquet"
date_col = "date"
series.v = { name = "V", unit = "pct" }

[charts.c]
name = "C"
data = "dataframe/y"
y = ["v"]
""".strip()
            + "\n",
            encoding="utf-8",
        )
        _git_init(up)
        loaded = manifest_mod.load_manifest(up)
        method_h = hashing.method_hash("chart", loaded["charts"]["c"], up, name="c", manifest=loaded)
        spec_h = hashing.hash_asset_spec("chart", loaded["charts"]["c"], up, name="c", manifest=loaded)
        (up / "reviews").mkdir()
        (up / "reviews/c.toml").write_text(
            f'[[review]]\nasset = "chart/c"\nscope = "definition"\ntarget_hash = "{spec_h}"\nverdict = "approved"\nreviewer = "ann"\nreviewed_at = "2026-01-01"\n',
            encoding="utf-8",
        )
        _git_commit(up, "init with definition review")
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=up, capture_output=True, text=True, check=True).stdout.strip()

        records_by_id = {
            "acme/up:chart/c": {"id": "acme/up:chart/c", "kind": "Chart", "method_hash": method_h},
        }
        gitcache.default_git_cache().fetch_commit(str(up), commit)  # a read of reviews fetches nothing
        found = reviews._reviews_of_a_dependency(
            tmp_path,
            "acme/up",
            {"git": str(up)},
            {"kind": "git", "url": str(up), "commit": commit},
            records_by_id,
            None,
            None,
        )
        assert len(found) == 1
        assert found[0].current is True and found[0].target_hash == spec_h


def test_missing_detects_chart_only_pipeline_with_included_text_charts(tmp_path: Path):
    from chartbook import missing

    proj = tmp_path / "inc_proj"
    proj.mkdir()
    (proj / "charts.toml").write_text('[charts.c]\nname = "C"\ndata = "dataframe/y"\ny = ["v"]\n', encoding="utf-8")
    (proj / "chartbook.toml").write_text(
        '[project]\nid = "acme/inc"\nname = "Inc"\nincludes = ["charts.toml"]\n\n[dataframes.y]\npath = "./_data/y.parquet"\n',
        encoding="utf-8",
    )
    place = missing._Place(files=proj, base=proj, shown=str(proj))
    walk = missing._Walk(store.FolderStore(tmp_path / "store"), None, lambda _s: None, tmp_path, tmp_path, None)
    _needs, _untold, builds = walk.needs(place)
    assert builds is True


def test_materialize_with_table_dataframe_preserves_text_charts_and_pre_0_9_3_script_charts(tmp_path: Path):
    """snapshot.materialize() rewriting chartbook.toml must not crash, leak _text_chart, or corrupt text/legacy charts."""
    from chartbook import tomlfile

    local_store = store.FolderStore(tmp_path / "store")
    doc_dir = tmp_path / "snap_docs"
    doc_dir.mkdir()
    (doc_dir / "chartbook.toml").write_text(
        """
[project]
id = "acme/mat"
name = "Mat"

[dataframes.tbl]
name = "DB Table"
source = "duck"
table = "my_table"
date_col = "date"
series.v = { name = "V", unit = "pct" }

[charts.modern]
name = "Modern text chart"
data = "dataframe/tbl"
y = ["v"]

[charts.legacy]
name = "Legacy script chart"
path = "./_output/legacy.html"
data = "FRED"
caption = "Legacy."
""".strip()
        + "\n",
        encoding="utf-8",
    )
    pq_path = tmp_path / "tbl.parquet"
    pl.DataFrame({"date": [date(2026, 1, 1), date(2026, 1, 2)], "v": [1.0, 2.0]}).write_parquet(pq_path)
    html_path = tmp_path / "legacy.html"
    html_path.write_text("<html><body>legacy</body></html>", encoding="utf-8")

    doc_obj = local_store.put(doc_dir)
    pq_obj = local_store.put(pq_path)
    html_obj = local_store.put(html_path)
    taken = snapshot.Snapshot(
        pipeline="acme/mat",
        commit="0" * 40,
        subdirectory="",
        made_at="2026-01-01T00:00:00Z",
        documents={"content_hash": doc_obj.content_hash, "size_bytes": doc_obj.size_bytes, "files": ["chartbook.toml"]},
        assets={
            "dataframe/tbl": {
                "id": "acme/mat:dataframe/tbl",
                "kind": "Dataframe",
                "ref": {"kind": "dataframe", "name": "tbl"},
                "content_hash": pq_obj.content_hash,
                "size_bytes": pq_obj.size_bytes,
                "location": {"kind": "table", "source": "duck", "table": "my_table"},
            },
            "chart/legacy": {
                "id": "acme/mat:chart/legacy",
                "kind": "Chart",
                "ref": {"kind": "chart", "name": "legacy"},
                "content_hash": html_obj.content_hash,
                "size_bytes": html_obj.size_bytes,
                "location": {"kind": "file", "path": "./_output/legacy.html"},
            },
        },
    )

    out_dir = tmp_path / "materialized"
    snapshot.materialize(taken, out_dir, local_store, data=True)

    raw_written = tomlfile.read(out_dir / "chartbook.toml")
    assert "_text_chart" not in raw_written["charts"]["modern"]
    assert "path" not in raw_written["charts"]["modern"]
    assert "preview_path" not in raw_written["charts"]["modern"]
    assert raw_written["charts"]["legacy"]["path"] == "./_output/legacy.html"
    assert "preview_path" not in raw_written["charts"]["legacy"]
    assert "depends_on" not in raw_written["charts"]["legacy"]

    with config.reading_a_stored_version():
        reloaded = manifest_mod.load_manifest(out_dir)
        assert textcharts.is_text(reloaded["charts"]["modern"], "modern")
        assert not textcharts.is_text(reloaded["charts"]["legacy"], "legacy")
        modern_spec = hashing.asset_spec_dict("chart", reloaded["charts"]["modern"], out_dir, name="modern")
        legacy_spec = hashing.asset_spec_dict("chart", reloaded["charts"]["legacy"], out_dir, name="legacy")
        assert modern_spec.get("drawn_from") == "dataframe/tbl"
        assert "drawn_from" not in legacy_spec
