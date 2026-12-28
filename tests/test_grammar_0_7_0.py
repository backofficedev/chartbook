"""The 0.7.0 unified grammar: explicit ``kind/name`` references, ``depends_on`` on every kind,
``[project] includes``, universal ``publish``, and how old manifests are refused or translated.

Spec: ``docs_src/design/tables-and-unified-grammar-0.7.0.md`` §2.
"""

import json
from pathlib import Path

import pytest
import tomli_w

from chartbook.identity import VERSION_FILE
from chartbook.manifest import load_manifest, read_merged_manifest
from chartbook.refs import KINDS, AssetRef, parse_asset_ref


def _write(folder: Path, manifest: dict, **extra: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8", newline="\n")
    for name, content in extra.items():
        path = folder / (name.replace("__", "/") + ".toml")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tomli_w.dumps(content), encoding="utf-8", newline="\n")
    return folder


def _base(**sections) -> dict:
    manifest = {
        "project": {"id": "acme/rates"},
        "dataframes": {"treasury": {"path": "./_data/treasury.parquet", "docs": "d"}},
    }
    manifest.update(sections)
    return manifest


# --- references ------------------------------------------------------------------


class TestReferences:
    def test_table_is_a_kind(self):
        assert "table" in KINDS
        assert parse_asset_ref("table/t2").kind == "table"

    def test_a_bare_name_is_refused_where_the_kind_is_required(self):
        with pytest.raises(ValueError, match="must include an explicit asset kind"):
            parse_asset_ref("treasury", require_kind=True)
        with pytest.raises(ValueError, match=r"rates:dataframe/treasury"):
            parse_asset_ref("rates:treasury", require_kind=True)

    def test_a_kind_given_by_the_caller_makes_a_bare_name_enough(self):
        assert parse_asset_ref("curve", kind="chart", require_kind=True) == AssetRef(kind="chart", name="curve")

    def test_wire_ids_still_read_bare_dataframes(self):
        ref = parse_asset_ref("rates:treasury")
        assert ref.kind == "dataframe"
        assert str(ref) == "rates:treasury"

    def test_explicit_str_always_says_the_kind(self):
        assert parse_asset_ref("rates:treasury").explicit_str() == "rates:dataframe/treasury"
        assert parse_asset_ref("acme/rates:chart/curve").explicit_str() == "acme/rates:chart/curve"
        assert AssetRef(name="treasury").explicit_str() == "dataframe/treasury"

    def test_explicit_str_parses_back_to_the_same_reference(self):
        for text in ("treasury", "rates:treasury", "acme/rates:model/m", "claim/peak#value"):
            ref = parse_asset_ref(text)
            assert parse_asset_ref(ref.explicit_str(), require_kind=True) == ref


# --- depends_on --------------------------------------------------------------------


class TestDependsOn:
    def test_any_kind_may_depend_on_any_kind(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(
                charts={"curve": {"path": "./_output/curve.html", "depends_on": ["dataframe/treasury"], "docs": "d"}},
                models={"m": {"path": "./_models/m.json", "depends_on": ["dataframe/treasury", "chart/curve"]}},
            ),
        )
        manifest = load_manifest(folder)
        assert [r.explicit_str() for r in manifest["models"]["m"]["_depends_on"]] == ["dataframe/treasury", "chart/curve"]

    def test_a_bare_name_is_refused_with_the_fix(self, tmp_path):
        folder = _write(tmp_path / "p", _base(charts={"curve": {"path": "./_output/c.html", "depends_on": ["treasury"]}}))
        with pytest.raises(ValueError, match=r"\[charts\.curve\]: depends_on: .*dataframe/treasury"):
            load_manifest(folder)

    def test_an_undeclared_asset_is_refused(self, tmp_path):
        folder = _write(tmp_path / "p", _base(charts={"curve": {"path": "./_output/c.html", "depends_on": ["dataframe/nope"]}}))
        with pytest.raises(ValueError, match=r"depends_on names 'dataframe/nope', which is not declared"):
            load_manifest(folder)

    def test_an_asset_cannot_depend_on_itself(self, tmp_path):
        folder = _write(tmp_path / "p", _base(charts={"curve": {"path": "./_output/c.html", "depends_on": ["chart/curve"]}}))
        with pytest.raises(ValueError, match="cannot reference itself"):
            load_manifest(folder)

    def test_a_cycle_across_kinds_is_refused(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(
                charts={"curve": {"path": "./_output/c.html", "depends_on": ["model/m"]}},
                models={"m": {"path": "./_models/m.json", "depends_on": ["chart/curve"]}},
            ),
        )
        with pytest.raises(ValueError, match=r"circular depends_on: .*chart/curve.*model/m"):
            load_manifest(folder)

    def test_a_pipeline_not_declared_is_refused(self, tmp_path):
        folder = _write(tmp_path / "p", _base(charts={"curve": {"path": "./_output/c.html", "depends_on": ["other:dataframe/x"]}}))
        with pytest.raises(ValueError, match=r"pipeline 'other' is not declared in \[dependencies\]"):
            load_manifest(folder)

    def test_depends_on_must_be_a_list(self, tmp_path):
        folder = _write(tmp_path / "p", _base(charts={"curve": {"path": "./_output/c.html", "depends_on": "dataframe/treasury"}}))
        with pytest.raises(ValueError, match=r"depends_on is a list of strings\. Write depends_on = \[\"dataframe/treasury\"\]"):
            load_manifest(folder)


# --- legacy keys -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "entry", "said"),
    [
        ("charts", {"path": "./_output/c.html", "dataframe": "treasury"}, r"'dataframe' was replaced by 'depends_on'.*dataframe/treasury"),
        ("models", {"path": "./_models/m.json", "trained_on": ["treasury"]}, "'trained_on' was replaced by 'depends_on'"),
        ("notebooks", {"path": "./nb.ipynb", "publishable": False}, "'publishable' was replaced by universal 'publish'"),
        ("files", {"path": "./f.txt", "provenance_path": "./p.toml"}, "'provenance_path' was removed"),
        ("notebooks", {"path": "./nb.ipynb", "docs": "d"}, "'docs' is not allowed on \\[notebooks"),
    ],
)
def test_a_working_folder_with_a_legacy_key_is_refused_with_the_fix(tmp_path, table, entry, said):
    folder = _write(tmp_path / "p", _base(**{table: {"x": entry}}))
    with pytest.raises(ValueError, match=said):
        load_manifest(folder)


def test_a_stored_0_6_version_is_translated_not_refused(tmp_path):
    """A version laid out from a 0.6.0 snapshot keeps its old keys: they are read as the new ones."""
    folder = _write(
        tmp_path / "v",
        _base(
            charts={"curve": {"path": "./_output/c.html", "dataframe": "treasury", "docs": "d"}},
            models={"m": {"path": "./_models/m.json", "trained_on": ["treasury"]}},
            notebooks={"nb": {"path": "./nb.ipynb", "publishable": True}},
        ),
    )
    (folder / VERSION_FILE).write_text(json.dumps({"pipeline": "acme/rates", "commit": "0" * 40}), encoding="utf-8")
    manifest = load_manifest(folder)
    assert manifest["charts"]["curve"]["depends_on"] == ["dataframe/treasury"]
    assert manifest["models"]["m"]["depends_on"] == ["dataframe/treasury"]
    assert "publishable" not in manifest["notebooks"]["nb"]
    assert manifest["notebooks"]["nb"].get("publish", True) is not False


# --- [project] includes -----------------------------------------------------------------


class TestIncludes:
    def test_included_files_are_merged_with_their_source(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(project={"id": "acme/rates", "includes": ["manifests/*.toml"]}),
            manifests__charts={"charts": {"curve": {"path": "./_output/c.html", "depends_on": ["dataframe/treasury"]}}},
        )
        merged, sources = read_merged_manifest(folder)
        assert "curve" in merged["charts"]
        assert sources[("charts", "curve")] == (folder / "manifests" / "charts.toml").resolve()
        assert "_source_file" not in merged["charts"]["curve"]
        assert "curve" in load_manifest(folder)["charts"]

    def test_a_new_file_matching_the_glob_is_seen_without_touching_chartbook_toml(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(project={"id": "acme/rates", "includes": ["manifests/*.toml"]}),
            manifests__a={"charts": {"a": {"path": "./_output/a.html"}}},
        )
        assert set(read_merged_manifest(folder)[0]["charts"]) == {"a"}
        (folder / "manifests" / "b.toml").write_text(tomli_w.dumps({"charts": {"b": {"path": "./_output/b.html"}}}), encoding="utf-8")
        assert set(read_merged_manifest(folder)[0]["charts"]) == {"a", "b"}

    def test_a_duplicate_across_files_is_refused(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(project={"id": "acme/rates", "includes": ["more.toml"]}),
            more={"dataframes": {"treasury": {"path": "./_data/t2.parquet"}}},
        )
        with pytest.raises(ValueError, match=r"duplicate \[dataframes\.treasury\]"):
            read_merged_manifest(folder)

    def test_names_differing_only_in_case_are_refused(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(project={"id": "acme/rates", "includes": ["more.toml"]}),
            more={"dataframes": {"Treasury": {"path": "./_data/t2.parquet"}}},
        )
        with pytest.raises(ValueError, match="collides in letter case"):
            read_merged_manifest(folder)

    def test_an_included_file_cannot_include_more(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(project={"id": "acme/rates", "includes": ["more.toml"]}),
            more={"project": {"includes": ["x.toml"]}},
        )
        with pytest.raises(ValueError, match="recursive"):
            read_merged_manifest(folder)

    def test_a_glob_never_includes_chartbook_toml_and_naming_it_is_refused(self, tmp_path):
        folder = _write(tmp_path / "p", _base(project={"id": "acme/rates", "includes": ["*.toml"]}))
        assert "treasury" in read_merged_manifest(folder)[0]["dataframes"]
        _write(folder, _base(project={"id": "acme/rates", "includes": ["chartbook.toml"]}))
        with pytest.raises(ValueError, match="cannot include chartbook.toml itself"):
            read_merged_manifest(folder)

    def test_a_path_outside_the_folder_is_refused(self, tmp_path):
        folder = _write(tmp_path / "p", _base(project={"id": "acme/rates", "includes": ["../x.toml"]}))
        with pytest.raises(ValueError, match="not a plain relative path"):
            read_merged_manifest(folder)

    def test_the_old_project_claims_key_is_refused(self, tmp_path):
        folder = _write(tmp_path / "p", _base(project={"id": "acme/rates", "claims": ["claims/*.toml"]}))
        with pytest.raises(ValueError, match=r"\[project\] claims is \[project\] includes since ChartBook 0\.7\.0"):
            read_merged_manifest(folder)


    def test_a_loop_of_folder_links_is_not_walked_round(self, tmp_path):
        """glob.glob follows a link to a folder above it until the path is too long: minutes, for one link."""
        import os
        import threading

        folder = _write(
            tmp_path / "p",
            _base(project={"id": "acme/rates", "includes": ["manifests/**/*.toml"]}),
            manifests__a={"charts": {"a": {"path": "./_output/a.html"}}},
            manifests__sub__b={"charts": {"b": {"path": "./_output/b.html"}}},
        )
        try:
            os.symlink("..", folder / "manifests" / "sub" / "up")
            os.symlink(".", folder / "manifests" / "self")
        except (OSError, NotImplementedError):
            pytest.skip("this system makes no symbolic links here")
        found = {}
        reader = threading.Thread(target=lambda: found.update(read_merged_manifest(folder)[0]), daemon=True)
        reader.start()
        reader.join(timeout=20)
        assert not reader.is_alive(), "reading [project] includes went round the loop of links"
        assert set(found["charts"]) == {"a", "b"}
        # Each file once, by the path that leads into no loop
        from chartbook.utils import glob_files

        assert sorted(Path(m).relative_to(folder).as_posix() for m in glob_files(folder, "manifests/**/*.toml")) == [
            "manifests/a.toml", "manifests/sub/b.toml",
        ]


class TestGlobFiles:
    """chartbook.utils.glob_files finds what glob.glob(recursive=True) does, without walking into a linked folder."""

    @pytest.mark.parametrize(
        "pattern",
        ["notes/**/*.toml", "**/*.toml", "*.toml", "notes/*.toml", "notes/sub/*", "**", "notes/**",
         "n*/s?b/*.toml", "notes/.*.toml", "notes/a.toml", "notes/[ab].toml", "missing/**/*.toml", "*/*/*.toml",
         "notes/*.toml", "notes/linked/*"],
    )
    def test_it_finds_what_glob_does(self, tmp_path, pattern):
        import glob
        import os

        from chartbook.utils import glob_files

        for name in ["notes/a.toml", "notes/sub/b.toml", "notes/sub/deep/c.toml", "top.toml", ".hid/x.toml",
                     "notes/.h/y.toml", "notes/.dot.toml", "notes/sub/z.txt"]:
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text("", encoding="utf-8", newline="\n")
        outside = tmp_path.parent / f"{tmp_path.name}-outside" / "d"
        outside.mkdir(parents=True, exist_ok=True)
        (outside / "o.toml").write_text("", encoding="utf-8", newline="\n")
        try:
            # A link to a folder that leads into no loop is walked, as glob walks it; a broken link is no file
            os.symlink(outside, tmp_path / "notes" / "linked")
            os.symlink(tmp_path / "gone.toml", tmp_path / "notes" / "broken.toml")
        except (OSError, NotImplementedError):
            pass
        expected = sorted(
            os.path.relpath(m, tmp_path)
            for m in glob.glob(os.path.join(glob.escape(str(tmp_path)), pattern), recursive=True)
            if os.path.isfile(m)
        )
        assert sorted(os.path.relpath(m, tmp_path) for m in glob_files(tmp_path, pattern)) == expected


# --- publish = false ------------------------------------------------------------------------


class TestPublishFalse:
    def test_the_projection_strips_the_asset_its_series_reviews_and_links(self):
        from chartbook.index import _apply_published_only_projection

        records = [
            {"kind": "Pipeline", "id": "p", "assets": ["p:a", "p:chart/b"], "asset_names": {"p:a": "A", "p:chart/b": "B"}},
            {"kind": "Dataframe", "id": "p:a", "publish": False},
            {"kind": "Series", "id": "p:a#x", "dataframe": "p:a"},
            {"kind": "Review", "id": "r1", "asset": "p:a"},
            {"kind": "Chart", "id": "p:chart/b", "inputs": ["p:a"], "links_out": ["p:a#x"], "cited_by": ["p:a"]},
        ]
        kept, unpublished = _apply_published_only_projection(records)
        assert unpublished == {"p:a"}
        assert [r["id"] for r in kept] == ["p", "p:chart/b"]
        pipeline, chart = kept
        assert pipeline["assets"] == ["p:chart/b"] and pipeline["asset_names"] == {"p:chart/b": "B"}
        assert "links_out" not in chart and "cited_by" not in chart
        assert chart["inputs"] == ["p:a"]  # kept, for a muted "(unpublished)" pill

    def test_nothing_changes_when_everything_is_published(self):
        from chartbook.index import _apply_published_only_projection

        records = [{"kind": "Dataframe", "id": "p:a"}]
        assert _apply_published_only_projection(records) == (records, set())

    def test_versions_builds_ask_for_the_published_only_projection(self, monkeypatch):
        from chartbook import config

        monkeypatch.delenv(config.PUBLISHED_ONLY_ENV_VAR, raising=False)
        assert not config.published_only_build()
        monkeypatch.setenv(config.PUBLISHED_ONLY_ENV_VAR, "1")
        assert config.published_only_build()

    def test_publish_must_be_a_boolean(self, tmp_path):
        folder = _write(tmp_path / "p", _base(charts={"c": {"path": "./_output/c.html", "publish": "no"}}))
        with pytest.raises(ValueError, match="publish"):
            load_manifest(folder)


# --- verified_by --------------------------------------------------------------------------------


class TestVerifiedBy:
    def test_it_goes_on_any_kind(self, tmp_path):
        folder = _write(
            tmp_path / "p",
            _base(charts={"c": {"path": "./_output/c.html", "verified_by": [{"tool": "pytest", "target": "tests/test_c.py"}]}}),
        )
        assert load_manifest(folder)["charts"]["c"]["verified_by"]

    def test_a_file_outside_the_folder_is_refused_in_a_stored_build(self, tmp_path, monkeypatch):
        from chartbook import config

        monkeypatch.setenv(config.UNTRUSTED_ENV_VAR, "1")
        folder = _write(
            tmp_path / "p",
            _base(charts={"c": {"path": "./_output/c.html", "verified_by": [{"tool": "lean", "file": "../evil.lean", "theorem": "t"}]}}),
        )
        with pytest.raises(ValueError, match="verified_by"):
            load_manifest(folder)


class TestPublishStaging:
    def _built(self, tmp_path, docs: str = "d") -> Path:
        import polars as pl

        folder = _write(
            tmp_path / "p",
            _base(
                charts={
                    "shown": {"path": "./_output/shown.html", "depends_on": ["dataframe/treasury", "chart/hidden"], "docs": docs},
                    "hidden": {"path": "./_output/hidden.html", "depends_on": ["dataframe/treasury"], "publish": False},
                },
            ),
        )
        (folder / "_data").mkdir()
        pl.DataFrame({"x": [1]}).write_parquet(folder / "_data" / "treasury.parquet")
        (folder / "_output").mkdir()
        for name in ("shown", "hidden"):
            (folder / "_output" / f"{name}.html").write_text("<html></html>", encoding="utf-8")
        return folder

    def test_an_unpublished_asset_and_the_edges_to_it_are_left_out(self, tmp_path):
        import tomli

        from chartbook.publish import publish_pipeline

        folder = self._built(tmp_path)
        out = tmp_path / "out"
        publish_pipeline(out, folder)
        staged = tomli.loads((out / "chartbook.toml").read_text(encoding="utf-8"))
        assert set(staged["charts"]) == {"shown"}
        assert staged["charts"]["shown"]["depends_on"] == ["dataframe/treasury"]
        assert not (out / "_output" / "hidden.html").exists()
        assert (out / "_output" / "shown.html").exists()

    def test_a_link_to_an_unpublished_asset_stops_it_unless_allowed(self, tmp_path):
        from chartbook.publish import publish_pipeline

        folder = self._built(tmp_path, docs="See [the hidden one](cb:chart/hidden).")
        with pytest.raises(ValueError, match="hidden"):
            publish_pipeline(tmp_path / "out", folder)
        publish_pipeline(tmp_path / "out2", folder, allow_unpublished_links=True)

    def test_an_embed_of_an_unpublished_asset_stops_it_even_when_links_are_allowed(self, tmp_path):
        from chartbook.publish import publish_pipeline

        folder = self._built(tmp_path, docs="![The hidden one](cb:chart/hidden)")
        with pytest.raises(ValueError, match="hidden"):
            publish_pipeline(tmp_path / "out", folder, allow_unpublished_links=True)
