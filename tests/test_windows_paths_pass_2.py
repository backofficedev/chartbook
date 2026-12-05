"""Found by a second pass over Windows paths, each by trying it from macOS.

- A manifest path written with backslashes (``.\\_data\\t.parquet``, ``..\\p1``) built and pinned on Windows only:
  elsewhere it names one file with backslashes in its name. Now refused on every system, with the path in
  forward slashes.
- A pipeline ID ``aux`` or ``acme/foo.`` named site and cache folders Windows cannot hold (or, with the dot
  dropped, shares with ``acme/foo``), and an ID of 261 characters stopped a snapshot at a bare Errno 63.
- On Windows, a store's file names were checked for ``\\`` and ``:`` alone: ``q?.csv``, ``x.`` (opened as ``x``)
  and ``con`` were made paths of.
"""

import os

import pytest
import tomli_w

from chartbook import store
from chartbook.identity import portable_pipeline_id, validate_pipeline_id
from chartbook.manifest import load_manifest, validate_dependencies


def _write(folder, table):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(tomli_w.dumps(table), encoding="utf-8", newline="\n")
    return folder


class TestBackslashes:
    def test_an_asset_path_is_refused_with_forward_slashes_offered(self, tmp_path):
        folder = _write(tmp_path / "p", {"project": {"id": "acme/bs"}, "dataframes": {"t": {"path": ".\\_data\\sub\\t.parquet", "docs": "d"}}})
        with pytest.raises(ValueError) as raised:
            load_manifest(folder)
        said = str(raised.value)
        assert "[dataframes.t] path" in said and "backslashes" in said
        assert "'./_data/sub/t.parquet'" in said

    def test_a_dependency_path_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match=r"backslashes.*'\.\./p1'"):
            validate_dependencies({"acme/win": {"path": "..\\p1"}}, tmp_path)

    def test_forward_slashes_load(self, tmp_path):
        folder = _write(tmp_path / "p", {"project": {"id": "acme/bs"}, "dataframes": {"t": {"path": "./_data/sub/t.parquet", "docs": "d"}}})
        assert load_manifest(folder)


class TestPipelineIds:
    @pytest.mark.parametrize("bad", ["aux", "acme/con", "nul.x", "acme/COM1", "acme/foo.", "foo./bar"])
    def test_a_name_windows_cannot_hold_is_refused(self, bad):
        with pytest.raises(ValueError, match="Windows"):
            portable_pipeline_id(bad)
        # A store or lockfile written before the rule may name it, and is read as it is
        assert validate_pipeline_id(bad) == bad

    @pytest.mark.parametrize("good", ["auxiliary", "acme/console", "acme/foo.bar", "com10", "acme/nulls"])
    def test_names_like_them_are_taken(self, good):
        assert portable_pipeline_id(good) == good

    def test_a_long_id_is_refused_plainly(self):
        with pytest.raises(ValueError, match="at most 200"):
            portable_pipeline_id("a" * 130 + "/" + "b" * 130)
        assert portable_pipeline_id("a" * 99 + "/" + "b" * 100)

    def test_a_manifest_that_declares_one_is_refused(self, tmp_path):
        folder = _write(tmp_path / "p", {"project": {"id": "acme/aux"}})
        with pytest.raises(ValueError, match="device"):
            load_manifest(folder)


class TestStoreNamesOnWindows:
    @pytest.mark.parametrize("name", ["q?.csv", "trail.", "sp ", "con", "nul.txt", "x<y", "p|q", '"q"', "a*", "dir/aux/f", "a\tb"])
    def test_a_name_windows_cannot_hold_is_not_plain(self, name, monkeypatch):
        monkeypatch.setattr(os, "name", "nt")
        assert store.file_parts(name) is None

    @pytest.mark.parametrize("name", ["q.csv", "a/b.parquet", "console.txt", "com10", "part=1/x.parquet"])
    def test_plain_names_still_are(self, name, monkeypatch):
        monkeypatch.setattr(os, "name", "nt")
        assert store.file_parts(name) == name.split("/")

    def test_elsewhere_they_are_ordinary_names(self):
        if os.name == "nt":
            pytest.skip("macOS and Linux only")
        assert store.plain_parts("q?.csv") == ["q?.csv"]
        assert store.plain_parts("part-2024-01-01T00:00") == ["part-2024-01-01T00:00"]


class TestWhatTheReviewFound:
    """The rules are a working folder's: a snapshot made before them is built as it is, and init stops first."""

    def _laid_out(self, folder, table):
        import json

        from chartbook.identity import VERSION_FILE

        _write(folder, table)
        (folder / VERSION_FILE).write_text(json.dumps({"pipeline": table["project"]["id"]}), encoding="utf-8")
        return folder

    def test_a_laid_out_version_with_a_device_name_id_loads(self, tmp_path):
        folder = self._laid_out(tmp_path / "v", {"project": {"id": "acme/aux"}})
        assert load_manifest(folder)["project"]["id"] == "acme/aux"

    def test_a_laid_out_version_with_backslashes_loads(self, tmp_path):
        folder = self._laid_out(tmp_path / "v", {"project": {"id": "acme/bs"}, "dataframes": {"t": {"path": "_data\\t.parquet", "docs": "d"}}})
        assert load_manifest(folder)

    @pytest.mark.skipif(os.name == "nt", reason="Windows drops a folder name's trailing dot: no folder foo. is made there")
    def test_an_id_from_the_folder_name_says_so(self, tmp_path):
        folder = _write(tmp_path / "foo.", {"dataframes": {"t": {"path": "./t.csv", "docs": "d"}}})
        with pytest.raises(ValueError) as raised:
            load_manifest(folder)
        said = str(raised.value)
        assert str(folder / "chartbook.toml") in said
        assert "comes from the folder's name" in said and "[project] id" in said

    def test_init_refuses_the_name_before_anything_is_made(self):
        from chartbook import scaffold

        with pytest.raises(scaffold.ScaffoldError, match="Nothing was created"):
            scaffold._refuse_names_the_site_does_not_take({"project_slug": "aux", "project_name": "Aux"})



def test_a_glob_records_wildcards_are_its_patterns_on_windows(monkeypatch):
    """Found by CI on Windows: a record's `dataframe_0_hive/**/*.parquet` is a pattern, and goes by plain_parts alone."""
    monkeypatch.setattr(os, "name", "nt")
    assert store.plain_parts("**/*.parquet") == ["**", "*.parquet"]
    assert store.file_parts("**/*.parquet") is None


def test_an_absolute_windows_dependency_path_is_taken(tmp_path):
    """Found by CI on Windows: `C:\\Users\\...` names one machine's folder whatever its slashes, as it did before."""
    entries = validate_dependencies({"acme/up": {"path": "C:\\Users\\me\\up"}}, tmp_path)
    assert entries["acme/up"]["path"] == "C:\\Users\\me\\up"
