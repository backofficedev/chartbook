"""Regression tests for the fourth pre-release 0.6.0 audit."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import polars as pl
import pytest
from click.testing import CliRunner

from chartbook import (
    catalog_config,
    config,
    data,
    files,
    formats,
    lock,
    refs,
    rowhash,
    sitefiles,
    store,
    utils,
)
from chartbook.cli import main as cli
from chartbook.writers.mkdocs import MkDocsWriter
from chartbook.writers.sphinx import SphinxWriter


def _write_pipeline(root: Path, toml_text: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "chartbook.toml").write_text(toml_text, encoding="utf-8", newline="\n")
    return root


class TestFormatsAndRowhash:
    def test_rowhash_multi_file_parquet_glob_preserves_hive_columns(self, tmp_path):
        p1 = tmp_path / "g" / "year=2024" / "p1.parquet"
        p2 = tmp_path / "g" / "year=2025" / "p2.parquet"
        p1.parent.mkdir(parents=True)
        p2.parent.mkdir(parents=True)
        pl.DataFrame({"v": [1]}).write_parquet(p1)
        pl.DataFrame({"v": [2]}).write_parquet(p2)

        pattern = str(tmp_path / "g" / "**" / "*.parquet")
        scanned = formats.scan(pattern).collect()
        table = rowhash.Table(pattern)
        batches = list(table.batches())
        combined = pl.concat([pl.from_arrow(b) for b in batches])

        assert sorted(combined.rows()) == sorted(scanned.rows())
        assert rowhash.hash_rows(table).rows["all"] == rowhash.hash_frame(scanned)

    def test_sql_matches_load_on_parquet_globs(self, tmp_path):
        pipe = _write_pipeline(
            tmp_path / "p",
            """
[project]
id = "p"
title = "P"

[dataframes.codes]
path = "./_data/codes/**/*.parquet"
docs = "codes"

[dataframes.mismatched]
path = "./_data/mis/**/*.parquet"
docs = "mismatched"
""",
        )
        (pipe / "README.md").write_text("# P\n", encoding="utf-8")
        c1 = pipe / "_data" / "codes" / "code=007" / "part.parquet"
        c1.parent.mkdir(parents=True)
        pl.DataFrame({"x": [1]}).write_parquet(c1)

        m1 = pipe / "_data" / "mis" / "a=1" / "b=x" / "p1.parquet"
        m2 = pipe / "_data" / "mis" / "a=2" / "p2.parquet"
        m1.parent.mkdir(parents=True)
        m2.parent.mkdir(parents=True)
        pl.DataFrame({"x": [1]}).write_parquet(m1)
        pl.DataFrame({"x": [2]}).write_parquet(m2)

        load_codes = data.load("codes", project_dir=pipe).collect()
        sql_codes = data.sql("select * from {codes}", project_dir=pipe).collect()
        assert load_codes.schema == sql_codes.schema
        assert load_codes.rows() == sql_codes.rows()

        load_mis = data.load("mismatched", project_dir=pipe).collect()
        sql_mis = data.sql("select * from {mismatched}", project_dir=pipe).collect()
        assert sorted(load_mis.rows()) == sorted(sql_mis.rows())

    def test_csv_unnamed_header_colliding_with_column_1(self, tmp_path):
        csv_path = tmp_path / "t.csv"
        csv_path.write_text(",column_1\n0,2\n", encoding="utf-8", newline="\n")
        df = formats.scan(csv_path, "csv").collect()
        assert df.shape == (1, 2)
        assert "column_1" in df.columns
        assert len(set(df.columns)) == 2

    def test_pandas_of_int128_regex_column_name(self):
        if not hasattr(pl, "Int128"):
            pytest.skip("Polars build lacks Int128")
        lf = pl.DataFrame(
            {"a": [1], "^a$": pl.Series([2], dtype=pl.Int128)}
        ).lazy()
        pdf = formats._pandas_of(lf)
        assert pdf["a"].tolist() == [1]
        assert pdf["^a$"].tolist() == ["2"]


class TestPathsAndConfig:
    def test_listing_root_under_glob_char_directory(self, tmp_path):
        folder = tmp_path / "Research [2026]" / "pipe" / "_data" / "raw"
        folder.mkdir(parents=True)
        assert files.listing_root(folder) == folder
        assert files.listing_root(folder / "*.txt") == folder

    def test_most_recent_valid_datapoints_under_glob_char_directory(self, tmp_path):
        p = tmp_path / "Research [2026]" / "pipe" / "_data" / "prices.parquet"
        p.parent.mkdir(parents=True)
        pl.DataFrame(
            {"date": pd.date_range("2024-01-01", periods=3, freq="D"), "v": [1.0, 2.0, 3.0]}
        ).write_parquet(p)
        first, last = utils.most_recent_valid_datapoints(p, date_col="date")
        assert first != "N/A" and last != "N/A"

    def test_without_credentials_password_containing_at(self):
        msg = "Failed to open s3://user:p@ssword@bucket/prefix"
        cleaned = config.without_credentials(msg)
        assert "p@ssword" not in cleaned
        assert "ssword" not in cleaned
        assert "s3://bucket/prefix" in cleaned

    def test_whitespace_catalog_path_normalized_empty(self, tmp_path):
        settings = tmp_path / "settings.toml"
        settings.write_text('[catalog]\npath = "   "\n', encoding="utf-8")
        normalized = config._normalized({"catalog": {"path": "   "}}, settings)
        assert normalized["catalog"]["path"] == ""

    def test_catalog_config_malformed_toml_raises_value_error(self, tmp_path):
        bad = tmp_path / "chartbook.toml"
        bad.write_text('project = "foo"\n', encoding="utf-8")
        with pytest.raises(ValueError):
            catalog_config.migrate(bad)

        no_stores = tmp_path / "catalog.toml"
        no_stores.write_text('schema = "chartbook/catalog/v1"\n', encoding="utf-8")
        with pytest.raises(ValueError, match="stores"):
            catalog_config.route("acme/p", ["default"], no_stores)


class TestStoreAndMigration:
    def test_pending_write_handles_lone_surrogate(self, tmp_path):
        s = store.FolderStore(tmp_path / "store")
        pending = s.begin("acme/p", "a" * 40, "2026-01-01T00:00:00Z")
        doc = {
            "schema": "chartbook/snapshot/v2",
            "pipeline": "acme/p",
            "commit": "a" * 40,
            "made_at": "2026-01-01T00:00:00Z",
            "title": "bad \ud800 name",
            "assets": {},
        }
        record_path = pending.write(doc)
        loaded = json.loads(record_path.read_text(encoding="utf-8"))
        assert loaded["title"] == "bad \ud800 name"

    def test_remove_snapshot_evicts_found_whole_cache(self, tmp_path):
        s = store.FolderStore(tmp_path / "store")
        data_bytes = b"hello world"
        src = tmp_path / "f.bin"
        src.write_bytes(data_bytes)
        from chartbook import hashing

        digest = hashing.hash_file(src)
        p1 = s.begin("acme/p", "a" * 40, "2026-01-01T00:00:00Z")
        stored = p1.put(src, "_data/f.bin")
        digest = stored.content_hash
        rec1 = p1.write(
            {
                "schema": "chartbook/snapshot/v2",
                "root": "acme/p",
                "code": {"commit": "a" * 40},
                "made_at": "2026-01-01T00:00:00Z",
                "records": [
                    {
                        "id": "acme/p:f",
                        "content_hash": digest,
                        "size_bytes": len(data_bytes),
                        "stored": {
                            "single": True,
                            "files": [{"path": "_data/f.bin", "size_bytes": len(data_bytes), "content_hash": digest}],
                        },
                    }
                ],
            }
        )
        assert s.incomplete(digest, len(data_bytes), {"_data/f.bin": len(data_bytes)}, pipeline="acme/p") is None
        assert any(seen[0] == str(s.root) and seen[1] == digest for seen in store._found_whole)
        s.remove_snapshot(rec1)
        assert not any(seen[0] == str(s.root) and seen[1] == digest for seen in store._found_whole)


class TestResolveLockRunLineage:
    def test_parse_asset_ref_non_string_raises_value_error(self):
        with pytest.raises(ValueError):
            refs.parse_asset_ref(None)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            refs.parse_asset_ref(123)  # type: ignore[arg-type]

    def test_lock_read_malformed_content_hash_raises_lock_error(self, tmp_path):
        lf = tmp_path / lock.LOCK_FILE
        lf.write_text(
            json.dumps(
                {
                    "schema": "chartbook/lock/v1",
                    "dependencies": [{"id": "acme/up", "snapshot": "2026-01-01T00:00:00Z"}],
                    "assets": [
                        {
                            "id": "acme/up:chart:c",
                            "pipeline": "acme/up",
                            "ref": {"kind": "chart", "name": "c"},
                            "content_hash": "sha256:" + "0" * 64,
                        },
                        {
                            "id": "acme/up:dataframe:d",
                            "pipeline": "acme/up",
                            "ref": {"kind": "dataframe", "name": "d"},
                            "content_hash": "deadbeef_no_colon",
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(lock.LockError):
            lock.read_lock(lf)


class TestDocsCliAndWriters:
    def test_glob_files_asset_gets_image_preview(self, tmp_path):
        plots = tmp_path / "_data" / "plots"
        plots.mkdir(parents=True)
        img = plots / "a.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\n")
        pattern = str(plots / "*.png")
        rec = {
            "kind": "File",
            "id": "p:file:plots",
            "pipeline": "p",
            "ref": {"kind": "file", "name": "plots"},
            "content_hash": "sha256:" + "0" * 64,
            "files": [{"path": "a.png", "size_bytes": 8}],
            "location": {"kind": "file", "resolved_path": pattern},
        }
        plan = sitefiles.copy_plan({"records": [rec]}, tmp_path / "site")
        assert any(src.resolve() == img.resolve() for src, _ in plan)

        writer = SphinxWriter({"records": [rec]}, tmp_path / "site")
        preview = writer.files_preview(rec)
        assert preview is not None and preview["kind"] == "image"

    def test_run_check_ignores_missing_default_catalog(self, tmp_path, monkeypatch):
        pipe = _write_pipeline(
            tmp_path / "p",
            """
[config]
type = "pipeline"

[site]
title = "P"
author = "A"
copyright = "2026"
logo_path = ""
favicon_path = ""

[pipeline]
id = "p"
pipeline_name = "P"
pipeline_description = "P"
lead_pipeline_developer = "A"
contributors = ["A"]
runs_on = "Windows/Linux/MacOS"
git_repo_URL = ""
README_file_path = "./README.md"
""",
        )
        (pipe / "README.md").write_text("# P\n", encoding="utf-8")
        monkeypatch.setattr(config, "get_default_catalog_path", lambda: tmp_path / "nonexistent" / "catalog.toml")
        res = CliRunner().invoke(cli, ["run", "--check", "--project-dir", str(pipe)])
        assert "No policy file found" not in res.output

    def test_catalog_dataframes_page_does_not_duplicate_indexed_hub_dataframes(self, tmp_path):
        idx = {
            "stores": ["default"],
            "records": [
                {
                    "kind": "Pipeline",
                    "id": "acme/p",
                    "location": {"kind": "store"},
                    "assets": ["acme/p:rates"],
                    "asset_names": {"acme/p:rates": "Rates"},
                    "snapshots": [{"commit": "a" * 40, "made_at": "2026-01-01T00:00:00Z", "name": "2026-01-01-aaaaaaa"}],
                },
                {
                    "kind": "Dataframe",
                    "id": "acme/p:rates",
                    "pipeline": "acme/p",
                    "ref": {"kind": "dataframe", "name": "rates"},
                    "location": {"kind": "store"},
                    "name": "Rates",
                },
            ],
        }
        sw = SphinxWriter(idx, theme="catalog")
        assert sw.from_the_store_assets(("dataframe",), "cb/dataframes.md", exclude_indexed=True) == []
        # Pipeline page still lists it
        assert len(sw.from_the_store_assets(("dataframe",), "cb/pipelines/acme-p.md", "acme/p")) == 1
        mw = MkDocsWriter(idx, theme="catalog")
        assert mw.from_the_store_assets(("dataframe",), "cb/dataframes.md", exclude_indexed=True) == []
