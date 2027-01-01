"""Tests for name resolution: ``chartbook.resolve``, ``assets.path()``,
``data.path()`` and ``chartbook path``.

The reference grammar itself is tested in ``test_refs.py``.
"""

import runpy
from pathlib import Path

import pytest
import tomli
import tomli_w
from click.testing import CliRunner

from chartbook import assets, data, resolve as resolve_module, tomlfile
from chartbook.cli import main
from chartbook.errors import (
    AssetNotDeclaredError,
    DependencyNotDeclaredError,
    ManifestNotFoundError,
)
from chartbook.identity import UnsupportedRegistryError, UnsupportedRevisionError
from chartbook.refs import AssetRef, KindMismatchError
from chartbook.resolve import (
    ASSET_TABLES,
    FileLocation,
    Location,
    UnsupportedReferenceError,
    find_manifest_dir,
    parse_declared_ref,
    resolve,
)
from tests.fixtures import create_pipeline_project, needs_symlinks


def _edit_toml(project_dir: Path, edit) -> None:
    """Load a project's chartbook.toml, apply ``edit(config)``, write it back."""
    toml_path = project_dir / ("catalog.toml" if (project_dir / "catalog.toml").is_file() else "chartbook.toml")
    with open(toml_path, "rb") as f:
        config = tomli.load(f)
    edit(config)
    with open(toml_path, "wb") as f:
        tomli_w.dump(config, f)


@pytest.fixture
def project(pipeline_project_with_notes):
    """A pipeline with a dataframe, a chart and a note, as a resolved path."""
    return pipeline_project_with_notes.resolve()


class TestFindManifestDir:
    def test_finds_manifest_in_start_dir(self, project):
        assert find_manifest_dir(project) == project

    def test_walks_up_from_a_nested_directory(self, project):
        nested = project / "src" / "deep" / "deeper"
        nested.mkdir(parents=True)
        assert find_manifest_dir(nested) == project

    def test_defaults_to_cwd(self, project, monkeypatch):
        monkeypatch.chdir(project / "src")
        assert find_manifest_dir() == project

    def test_earlier_start_wins(self, tmp_path):
        first = create_pipeline_project(tmp_path / "first").resolve()
        second = create_pipeline_project(tmp_path / "second").resolve()
        assert find_manifest_dir(first / "src", second) == first

    def test_falls_through_to_a_later_start(self, project, tmp_path):
        outside = tmp_path / "not_a_project"
        outside.mkdir()
        assert find_manifest_dir(outside, project) == project

    def test_one_that_is_a_folder_is_not_one_that_is_missing(self, tmp_path):
        """Taken for a place outside any pipeline, another pipeline's asset was read by its newest snapshot and not by the pin."""
        from chartbook.errors import ManifestNoFileError

        inside = create_pipeline_project(tmp_path / "above").resolve() / "below"
        (inside / "chartbook.toml").mkdir(parents=True)
        with pytest.raises(ManifestNoFileError) as excinfo:
            find_manifest_dir(inside)
        assert str(excinfo.value) == f"{inside / 'chartbook.toml'} is a folder, not a file."
        assert isinstance(excinfo.value, FileNotFoundError) and not isinstance(excinfo.value, ManifestNotFoundError)
        with pytest.raises(ManifestNoFileError):
            assets.path("acme/up:dataframe/returns", project_dir=inside)
        said = CliRunner().invoke(main, ["path", "acme/up:dataframe/returns", "--project-dir", str(inside)])
        assert said.exit_code == 1 and "chartbook.toml is a folder, not a file." in said.output, said.output

    @needs_symlinks
    def test_one_that_is_a_link_to_itself_is_not_one_that_is_missing(self, tmp_path):
        from chartbook.errors import ManifestNoFileError

        (tmp_path / "chartbook.toml").symlink_to(tmp_path / "chartbook.toml")
        with pytest.raises(ManifestNoFileError, match="is a link that leads to no file, not a file"):
            find_manifest_dir(tmp_path)

    def test_not_found_names_where_it_looked(self, tmp_path):
        outside = tmp_path / "not_a_project"
        outside.mkdir()
        with pytest.raises(ManifestNotFoundError) as excinfo:
            find_manifest_dir(outside)
        assert str(outside.resolve()) in str(excinfo.value)
        assert "No chartbook.toml found" in str(excinfo.value)
        assert isinstance(excinfo.value, FileNotFoundError)


class TestParseSupportedRef:
    """Which references are supported today; the rest is reserved, not invalid."""

    @pytest.mark.parametrize("ref", ["treasury_rates", "a.b-c_1", "  padded  "])
    def test_bare_names_are_dataframes(self, ref):
        assert parse_declared_ref(ref) == AssetRef(name=ref.strip())

    @pytest.mark.parametrize("kind", ["dataframe", "chart", "notebook", "note", "model"])
    def test_every_declarable_kind(self, kind):
        assert parse_declared_ref(f"{kind}/x") == AssetRef(kind=kind, name="x")
        assert parse_declared_ref("x", kind=kind) == AssetRef(kind=kind, name="x")

    def test_accepts_a_parsed_reference(self):
        asset = AssetRef(kind="chart", name="x")
        assert parse_declared_ref(asset) is asset

    def test_revision_is_reserved(self):
        with pytest.raises(UnsupportedRevisionError, match="not yet supported") as e:
            parse_declared_ref("chart/curve@a1b2c3d")
        assert "use 'chart/curve' instead" in str(e.value)

    def test_part_is_reserved_in_a_manifest(self):
        """There it would say which column something was made from. Not yet."""
        with pytest.raises(UnsupportedReferenceError, match="not yet supported") as e:
            parse_declared_ref("treasury_rates#dgs10")
        assert "'treasury_rates' to get the dataframe that holds it" in str(e.value)

    def test_a_column_is_an_address_for_documentation_and_does_not_load(self):
        """Decided: ChartBook is not a language for picking columns."""
        with pytest.raises(UnsupportedReferenceError) as e:
            parse_declared_ref("treasury_rates#dgs10", resolving=True)
        said = str(e.value)
        assert "names one column of a dataframe" in said
        assert "ChartBook does not select columns" in said
        assert "Use 'treasury_rates' to get the dataframe" in said
        assert "pick the column with polars or SQL" in said
        assert "not yet" not in said  # it is not coming

    def test_a_file_inside_a_model_is_joined_by_hand(self):
        with pytest.raises(UnsupportedReferenceError) as e:
            parse_declared_ref("model/encoder#weights/best.pt", resolving=True)
        assert "Use 'model/encoder' to get the model's path" in str(e.value)
        assert "join 'weights/best.pt' to it" in str(e.value)

    def test_a_point_of_a_chart_is_no_file(self):
        with pytest.raises(UnsupportedReferenceError, match=r"is one point of a chart\. Use chartbook\.charts\.get"):
            parse_declared_ref("chart/curve#axis", resolving=True)

    @pytest.mark.parametrize(
        "ref",
        [
            "fed_yield_curve:treasury_rates",
            "ftsfr/fed_yield_curve:treasury_rates",
            "ftsfr/fed_yield_curve:chart/curve",
        ],
    )
    def test_another_pipelines_asset_is_a_reference_like_any_other(self, ref):
        parsed = parse_declared_ref(ref)
        assert str(parsed) == ref and not parsed.is_local

    def test_registry_prefix_is_reserved(self):
        with pytest.raises(UnsupportedRegistryError, match="not yet supported") as e:
            parse_declared_ref("charthub.example/ftsfr/fed_yield_curve:treasury_rates")
        assert "'charthub.example'" in str(e.value)
        assert "'ftsfr/fed_yield_curve:treasury_rates'" in str(e.value)

    def test_models_are_local_references_like_any_other(self):
        expected = AssetRef(kind="model", name="rate_forecaster")
        assert parse_declared_ref("model/rate_forecaster") == expected
        assert parse_declared_ref("rate_forecaster", kind="model") == expected

    def test_a_part_of_a_model_is_reserved(self):
        with pytest.raises(UnsupportedReferenceError, match="not yet supported") as e:
            parse_declared_ref("model/rate_forecaster#weights/best.pt")
        assert "'model/rate_forecaster' to get the model that holds it" in str(e.value)

    def test_a_version_of_a_model_is_reserved(self):
        with pytest.raises(UnsupportedRevisionError, match="not yet supported"):
            parse_declared_ref("model/rate_forecaster@champion")

    def test_a_pipeline_is_not_an_asset(self):
        with pytest.raises(ValueError, match="does not name an asset") as e:
            parse_declared_ref("ftsfr/fed_yield_curve")
        assert not isinstance(e.value, UnsupportedReferenceError)

    def test_kind_mismatch(self):
        with pytest.raises(KindMismatchError):
            parse_declared_ref("chart/curve", kind="dataframe")

    @pytest.mark.parametrize("ref", ["two words", "semi;colon", "quo'te"])
    def test_invalid_names(self, ref):
        with pytest.raises(ValueError, match="Invalid asset name"):
            parse_declared_ref(ref)

    def test_reserved_syntax_errors_are_value_errors(self):
        assert issubclass(UnsupportedReferenceError, ValueError)


class TestParseDeclaredRef:
    """What a manifest may state is what resolves: one function says both."""

    @pytest.mark.parametrize(
        "ref", ["treasury_rates", "rates:treasury_rates", "ftsfr/rates:treasury_rates"]
    )
    def test_this_pipelines_assets_and_other_pipelines(self, ref):
        assert str(parse_declared_ref(ref)) == ref

    def test_kind_is_still_checked(self):
        with pytest.raises(KindMismatchError):
            parse_declared_ref("rates:chart/curve", kind="dataframe")

    def test_parts_versions_and_registries_are_still_reserved(self):
        with pytest.raises(UnsupportedReferenceError, match="not yet supported"):
            parse_declared_ref("rates:treasury_rates#dgs10")
        with pytest.raises(UnsupportedRevisionError, match="not yet supported"):
            parse_declared_ref("rates:treasury_rates@v2")
        with pytest.raises(UnsupportedRegistryError, match="not yet supported"):
            parse_declared_ref("charthub.example/ftsfr/rates:treasury_rates")


class TestResolveLocal:
    def test_dataframe(self, project):
        location = resolve("dataframe_0", start_dirs=[project])
        assert isinstance(location, FileLocation)
        assert location.kind == "file"
        assert location.path == (
            project / "_data" / "notes_pipeline" / "dataframe_0.parquet"
        )

    def test_chart_and_note(self, project):
        chart = resolve("chart/chart_0_0", start_dirs=[project])
        assert chart.path == project / "_output" / "charts" / "chart_0_0.html"
        note = resolve("note/note1", start_dirs=[project])
        assert note.path == project / "docs_src" / "note1.md"

    def test_kind_argument_is_the_same_as_the_prefix(self, project):
        by_prefix = resolve("chart/chart_0_0", start_dirs=[project])
        by_argument = resolve("chart_0_0", kind="chart", start_dirs=[project])
        by_both = resolve("chart/chart_0_0", kind="chart", start_dirs=[project])
        by_object = resolve(
            AssetRef(kind="chart", name="chart_0_0"), start_dirs=[project]
        )
        assert by_prefix == by_argument == by_both == by_object

    def test_kind_argument_must_agree_with_the_prefix(self, project):
        with pytest.raises(KindMismatchError, match="names a chart, but a note"):
            resolve("chart/chart_0_0", kind="note", start_dirs=[project])

    def test_notebook(self, project):
        def edit(config):
            config["notebooks"]["analysis"] = {"path": "_output/analysis.ipynb"}

        _edit_toml(project, edit)
        location = resolve("notebook/analysis", start_dirs=[project])
        assert location.path == project / "_output" / "analysis.ipynb"

    def test_resolves_from_a_subdirectory(self, project):
        location = resolve("dataframe_0", start_dirs=[project / "src"])
        assert location.path.is_relative_to(project)

    def test_file_need_not_exist(self, project):
        def edit(config):
            config["dataframes"]["not_built_yet"] = {
                "path": "./_data/not_built_yet.parquet",
                "docs": "Written by a later step.",
            }

        _edit_toml(project, edit)
        location = resolve("not_built_yet", start_dirs=[project])
        assert location.path == project / "_data" / "not_built_yet.parquet"
        assert not location.path.exists()

    def test_path_is_absolute_and_normalized(self, project):
        def edit(config):
            config["dataframes"]["dataframe_0"]["path"] = "./src/../_data/x.parquet"

        _edit_toml(project, edit)
        location = resolve("dataframe_0", start_dirs=[project])
        assert location.path == project / "_data" / "x.parquet"

    def test_absolute_declared_path_is_kept(self, project, tmp_path):
        elsewhere = tmp_path.resolve() / "shared" / "x.parquet"

        def edit(config):
            config["dataframes"]["dataframe_0"]["path"] = str(elsewhere)

        _edit_toml(project, edit)
        assert resolve("dataframe_0", start_dirs=[project]).path == elsewhere

    def test_glob_path_is_preserved(self, tmp_path):
        project = create_pipeline_project(tmp_path / "glob", use_glob_paths=True)
        location = resolve("dataframe_0", start_dirs=[project])
        assert location.path.is_absolute()
        assert location.path.as_posix().endswith("dataframe_0_hive/**/*.parquet")

    @needs_symlinks
    def test_declared_path_is_not_followed_through_a_symlink(self, project, tmp_path):
        """The declared path is the asset's location even if it is a link."""
        declared = project / "_data" / "notes_pipeline" / "dataframe_0.parquet"
        store_object = tmp_path / "store_object.parquet"
        declared.rename(store_object)
        declared.symlink_to(store_object)
        assert resolve("dataframe_0", start_dirs=[project]).path == declared

    def test_undeclared_name_says_which_table_to_add(self, project):
        with pytest.raises(AssetNotDeclaredError) as excinfo:
            resolve("merged_rates", start_dirs=[project])
        message = str(excinfo.value)
        assert (
            f"No dataframe named 'merged_rates' is declared in "
            f"{project / 'chartbook.toml'}"
        ) in message
        assert "[dataframes.merged_rates]" in message
        assert 'path = "./_data/merged_rates.parquet"' in message
        assert "dataframes: dataframe_0" in message
        assert "charts: chart_0_0" in message
        assert excinfo.value.name == "merged_rates"
        assert excinfo.value.kind == "dataframe"
        assert excinfo.value.declared["notes"] == ["note1"]
        assert list(excinfo.value.declared) == list(ASSET_TABLES)
        assert isinstance(excinfo.value, LookupError)

    def test_undeclared_chart_says_which_table_to_add(self, project):
        with pytest.raises(AssetNotDeclaredError) as excinfo:
            resolve("chart/yield_curve", start_dirs=[project])
        message = str(excinfo.value)
        assert "No chart named 'yield_curve' is declared" in message
        assert "[charts.yield_curve]" in message
        assert 'path = "./_output/yield_curve.html"' in message
        assert excinfo.value.kind == "chart"

    def test_undeclared_name_suggests_a_close_match(self, project):
        with pytest.raises(AssetNotDeclaredError, match="Did you mean 'dataframe_0'"):
            resolve("dataframe_O", start_dirs=[project])

    def test_empty_manifest_declares_nothing(self, tmp_path):
        (tmp_path / "chartbook.toml").write_text("", encoding="utf-8", newline="\n")
        with pytest.raises(AssetNotDeclaredError, match=r"Nothing is declared yet\."):
            resolve("anything", start_dirs=[tmp_path])

    def test_close_match_is_looked_for_among_assets_of_the_same_kind(self, project):
        with pytest.raises(AssetNotDeclaredError) as excinfo:
            resolve("chart/dataframe_O", start_dirs=[project])
        assert "Did you mean" not in str(excinfo.value)

    def test_same_name_in_two_tables_is_two_assets(self, project):
        """Each kind has its own names: the kind in the address says which."""

        def edit(config):
            config["charts"]["dataframe_0"] = dict(config["charts"]["chart_0_0"])

        _edit_toml(project, edit)
        dataframe = resolve("dataframe_0", start_dirs=[project])
        chart = resolve("chart/dataframe_0", start_dirs=[project])
        assert dataframe.path.name == "dataframe_0.parquet"
        assert chart.path.name == "chart_0_0.html"

    def test_name_of_another_kind_says_how_to_refer_to_it(self, project):
        with pytest.raises(AssetNotDeclaredError) as excinfo:
            resolve("chart_0_0", start_dirs=[project])
        message = str(excinfo.value)
        assert "No dataframe named 'chart_0_0' is declared" in message
        assert "It is declared as a chart: refer to it as 'chart/chart_0_0'" in message
        assert "To declare it" not in message

    def test_only_dataframes_resolve_through_a_catalog(self, catalog_project):
        with pytest.raises(UnsupportedReferenceError, match="Only dataframes"):
            resolve(
                "chart_0_0",
                kind="chart",
                pipeline="pipeline_a",
                catalog_path=catalog_project,
            )

    def test_entry_without_path(self, project):
        def edit(config):
            del config["dataframes"]["dataframe_0"]["path"]

        _edit_toml(project, edit)
        with pytest.raises(ValueError, match=r"\[dataframes.dataframe_0\].*has no 'path'"):
            resolve("dataframe_0", start_dirs=[project])

    def test_catalog_declares_no_assets(self, catalog_project):
        with pytest.raises(ValueError, match="is a catalog"):
            resolve("dataframe_0", start_dirs=[catalog_project])

    def test_no_enclosing_manifest(self, tmp_path):
        with pytest.raises(ManifestNotFoundError):
            resolve("dataframe_0", start_dirs=[tmp_path])

    def test_does_not_need_a_fully_valid_manifest(self, project):
        """Resolving reads the raw file, so unrelated mistakes do not break it.

        ``load_manifest`` rejects a chart that depends on an undeclared
        dataframe; a ``dodo.py`` asking for an unrelated path must still get it.
        """
        from chartbook.manifest import load_manifest

        def edit(config):
            config["charts"]["chart_0_0"]["depends_on"] = ["dataframe/not_declared"]

        _edit_toml(project, edit)
        with pytest.raises(ValueError):
            load_manifest(project)
        assert resolve("dataframe_0", start_dirs=[project]).path.name == (
            "dataframe_0.parquet"
        )

    def test_manifest_is_parsed_once_while_unchanged(self, project, monkeypatch):
        resolve_module._raw_manifest_cache.clear()
        calls = []
        real_read = tomlfile.read

        def counting_read(path):
            calls.append(path)
            return real_read(path)

        # Read through chartbook.tomlfile, which reads past a byte-order mark (audit 24)
        monkeypatch.setattr(tomlfile, "read", counting_read)
        for ref in ("dataframe_0", "chart/chart_0_0", "note/note1", "dataframe_0"):
            resolve(ref, start_dirs=[project])
        assert len(calls) == 1

    def test_edits_to_the_manifest_are_picked_up(self, project):
        before = resolve("dataframe_0", start_dirs=[project]).path

        def edit(config):
            config["dataframes"]["dataframe_0"]["path"] = "./_data/renamed_file.parquet"

        _edit_toml(project, edit)
        after = resolve("dataframe_0", start_dirs=[project]).path
        assert before != after
        assert after == project / "_data" / "renamed_file.parquet"


class TestResolveInCatalog:
    def test_catalog_reference_gives_a_file_location(self, catalog_project):
        from tests.fixtures import publish_catalog
        publish_catalog(catalog_project)
        location = resolve(
            "dataframe_0", pipeline="pipeline_a", catalog_path=catalog_project
        )
        assert isinstance(location, FileLocation)
        assert location.path.name == "dataframe_0.parquet"
        assert location.path.exists()

    def test_unknown_dataframe(self, catalog_project):
        from tests.fixtures import publish_catalog
        publish_catalog(catalog_project)
        with pytest.raises(KeyError, match="not found in pipeline"):
            resolve("nope", pipeline="pipeline_a", catalog_path=catalog_project)


class TestAssetsPath:
    def test_resolves_against_cwd(self, project, monkeypatch):
        monkeypatch.chdir(project / "src")
        result = assets.path("chart/chart_0_0")
        assert isinstance(result, Path)
        assert result == project / "_output" / "charts" / "chart_0_0.html"

    def test_every_kind(self, project):
        assert assets.path("dataframe/dataframe_0", project_dir=project) == (
            project / "_data" / "notes_pipeline" / "dataframe_0.parquet"
        )
        assert assets.path("note/note1", project_dir=project) == (
            project / "docs_src" / "note1.md"
        )
        assert assets.path("chart_0_0", kind="chart", project_dir=project) == (
            assets.path("chart/chart_0_0", project_dir=project)
        )

    def test_takes_a_parsed_reference(self, project):
        ref = assets.parse("chart/chart_0_0")
        assert ref == assets.AssetRef(kind="chart", name="chart_0_0")
        assert assets.path(ref, project_dir=project) == (
            project / "_output" / "charts" / "chart_0_0.html"
        )

    def test_a_bare_name_must_say_its_kind(self, project):
        """0.7.0: a cross-kind reference names its kind; a bare name is refused."""
        with pytest.raises(ValueError, match="must include an explicit asset kind"):
            assets.path("chart_0_0", project_dir=project)
        with pytest.raises(ValueError, match="must include an explicit asset kind"):
            assets.path("dataframe_0", project_dir=project)

    def test_a_bare_name_with_a_kind_is_that_kind(self, project):
        assert assets.path("dataframe_0", kind="dataframe", project_dir=project) == (
            project / "_data" / "notes_pipeline" / "dataframe_0.parquet"
        )
        with pytest.raises(AssetNotDeclaredError, match="declared as a chart"):
            assets.path("chart_0_0", kind="dataframe", project_dir=project)

    def test_kind_must_agree(self, project):
        with pytest.raises(assets.KindMismatchError):
            assets.path("chart/chart_0_0", kind="dataframe", project_dir=project)

    def test_calling_file_wins_over_cwd(self, tmp_path, monkeypatch):
        """A script finds its own pipeline even when run from another one."""
        mine = create_pipeline_project(tmp_path / "mine", pipeline_id="mine").resolve()
        other = create_pipeline_project(tmp_path / "other", pipeline_id="other").resolve()
        script = mine / "src" / "where.py"
        script.write_text(
            "from chartbook import assets\n"
            "RESULT = assets.path('chart/chart_0_0')\n", encoding="utf-8", newline="\n"
        )
        monkeypatch.chdir(other)
        result = runpy.run_path(str(script))["RESULT"]
        assert result == mine / "_output" / "charts" / "chart_0_0.html"

    def test_is_exported_from_the_package(self):
        import chartbook

        assert chartbook.assets is assets
        assert assets.KINDS == ("dataframe", "chart", "table", "notebook", "note", "model", "file", "claim")

    def test_raises_for_a_location_that_is_not_a_file(self, project, monkeypatch):
        class TableLocation(Location):
            kind = "table"

        monkeypatch.setattr(assets, "resolve", lambda *a, **k: TableLocation())
        with pytest.raises(TypeError, match="table-backed, so it has no file path"):
            assets.path("dataframe/dataframe_0", project_dir=project)


class TestDataPath:
    """``data.path`` is ``assets.path`` for dataframes, and only dataframes."""

    def test_resolves_against_cwd(self, project, monkeypatch):
        monkeypatch.chdir(project / "src")
        result = data.path("dataframe_0")
        assert isinstance(result, Path)
        assert result == project / "_data" / "notes_pipeline" / "dataframe_0.parquet"

    def test_project_dir_overrides_cwd(self, project, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert data.path("dataframe_0", project_dir=project) == (
            project / "_data" / "notes_pipeline" / "dataframe_0.parquet"
        )

    def test_agrees_with_assets_path(self, project):
        assert data.path("dataframe_0", project_dir=project) == assets.path(
            "dataframe_0", kind="dataframe", project_dir=project
        )
        assert data.path("dataframe/dataframe_0", project_dir=project) == assets.path(
            "dataframe/dataframe_0", project_dir=project
        )

    def test_calling_file_wins_over_cwd(self, tmp_path, monkeypatch):
        """A script finds its own pipeline even when run from another one."""
        mine = create_pipeline_project(tmp_path / "mine", pipeline_id="mine").resolve()
        other = create_pipeline_project(tmp_path / "other", pipeline_id="other").resolve()
        script = mine / "src" / "where.py"
        script.write_text(
            "from chartbook import data\nRESULT = data.path('dataframe_0')\n", encoding="utf-8", newline="\n"
        )
        monkeypatch.chdir(other)
        result = runpy.run_path(str(script))["RESULT"]
        assert result == mine / "_data" / "mine" / "dataframe_0.parquet"

    def test_undeclared_name_raises_immediately(self, project, monkeypatch):
        monkeypatch.chdir(project)
        with pytest.raises(AssetNotDeclaredError, match=r"\[dataframes.merged_rates\]"):
            data.path("merged_rates")

    def test_a_chart_is_not_a_dataframe(self, project):
        """A chart's name is not found, and the message says where it is."""
        with pytest.raises(AssetNotDeclaredError) as excinfo:
            data.path("chart_0_0", project_dir=project)
        assert "chartbook.assets.path('chart/chart_0_0')" in str(excinfo.value)

    def test_another_kind_is_refused(self, project):
        with pytest.raises(KindMismatchError) as excinfo:
            data.path("chart/chart_0_0", project_dir=project)
        message = str(excinfo.value)
        assert "data.path() answers for dataframes only" in message
        assert "chartbook.assets.path('chart/chart_0_0')" in message

    def test_an_undeclared_pipeline_says_what_to_add(self, project, monkeypatch):
        """Resolving another pipeline's asset is tested in test_pinned_refs.py."""
        monkeypatch.chdir(project)
        with pytest.raises(DependencyNotDeclaredError) as excinfo:
            data.path("other_pipeline:dataframe_0")
        assert "\n  chartbook add other_pipeline" in str(excinfo.value)

    def test_raises_for_a_location_that_is_not_a_file(self, project, monkeypatch):
        class TableLocation(Location):
            kind = "table"

        monkeypatch.setattr(assets, "resolve", lambda *a, **k: TableLocation())
        with pytest.raises(TypeError, match="table-backed, so it has no file path"):
            data.path("dataframe_0", project_dir=project)


class TestSharedResolver:
    """get_data_path() and load() each go through resolve(), as path() does."""

    @pytest.fixture
    def spy(self, catalog_project, monkeypatch):
        calls = []
        real_resolve = data.resolve

        def spying_resolve(ref, **kwargs):
            calls.append((ref, kwargs))
            return real_resolve(ref, **kwargs)

        monkeypatch.setattr(data, "resolve", spying_resolve)
        return calls

    def test_get_data_path_delegates(self, spy, catalog_project):
        from tests.fixtures import publish_catalog
        publish_catalog(catalog_project)
        result = data.get_data_path("pipeline_a", "dataframe_0", catalog_project)
        assert result.name == "dataframe_0.parquet"
        ((ref, kwargs),) = spy
        assert ref == "dataframe_0"
        assert kwargs["pipeline"] == "pipeline_a" and kwargs["catalog_path"] == catalog_project
        # From the calling file first, as path() does: a script in a pipeline reads by its rules wherever it is run from
        assert [str(d) for d in kwargs["start_dirs"]] == [str(Path(__file__).parent), str(Path.cwd())]

    def test_load_calls_the_resolver_not_the_path_functions(
        self, spy, catalog_project, monkeypatch
    ):
        from tests.fixtures import publish_catalog
        publish_catalog(catalog_project)
        def must_not_be_called(*args, **kwargs):
            raise AssertionError("load() must call the resolver directly")

        monkeypatch.setattr(data, "path", must_not_be_called)
        monkeypatch.setattr(data, "get_data_path", must_not_be_called)
        frame = data.load("pipeline_a", "dataframe_0", catalog_path=catalog_project)
        assert frame.collect().height > 0
        assert len(spy) == 1

    def test_load_refuses_a_location_it_cannot_scan(self, catalog_project, monkeypatch):
        """A table or a query is read now (tests/test_data_access.py); a kind
        nothing reads is still refused with a clear word."""

        class GraphLocation(Location):
            kind = "graph"

        monkeypatch.setattr(data, "resolve", lambda *a, **k: GraphLocation())
        with pytest.raises(NotImplementedError, match="graph-backed"):
            data.load("pipeline_a", "dataframe_0", catalog_path=catalog_project)

    def test_get_data_path_raises_for_a_location_that_is_not_a_file(
        self, catalog_project, monkeypatch
    ):
        class QueryLocation(Location):
            kind = "query"

        monkeypatch.setattr(data, "resolve", lambda *a, **k: QueryLocation())
        with pytest.raises(TypeError, match="query-backed"):
            data.get_data_path("pipeline_a", "dataframe_0", catalog_project)


class TestPathCommand:
    def _invoke(self, *args):
        return CliRunner().invoke(main, ["path", *map(str, args)])

    def test_prints_only_the_path(self, project, monkeypatch):
        monkeypatch.chdir(project)
        result = self._invoke("dataframe/dataframe_0")
        assert result.exit_code == 0, result.output
        expected = project / "_data" / "notes_pipeline" / "dataframe_0.parquet"
        assert result.stdout == f"{expected}\n"
        assert result.stderr == ""

    def test_matches_assets_path(self, project, monkeypatch):
        monkeypatch.chdir(project / "src")
        for ref in ("dataframe/dataframe_0", "chart/chart_0_0", "note/note1"):
            result = self._invoke(ref)
            assert result.exit_code == 0, result.output
            assert result.stdout.strip() == str(assets.path(ref, project_dir=project))
        assert self._invoke("dataframe_0", "--kind", "dataframe").stdout.strip() == str(
            data.path("dataframe_0", project_dir=project)
        )

    def test_kind_option(self, project, monkeypatch):
        monkeypatch.chdir(project)
        by_option = self._invoke("chart_0_0", "--kind", "chart")
        by_prefix = self._invoke("chart/chart_0_0")
        assert by_option.exit_code == 0, by_option.output
        assert by_option.stdout == by_prefix.stdout

    def test_kind_option_must_agree_with_the_reference(self, project, monkeypatch):
        monkeypatch.chdir(project)
        result = self._invoke("chart/chart_0_0", "--kind", "note")
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "names a chart, but a note was expected" in result.stderr

    def test_kind_option_rejects_an_unknown_kind(self, project, monkeypatch):
        monkeypatch.chdir(project)
        assert self._invoke("chart_0_0", "--kind", "charts").exit_code == 2

    def test_a_bare_name_without_kind_is_refused(self, project, monkeypatch):
        monkeypatch.chdir(project)
        result = self._invoke("dataframe_0")
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "must include an explicit asset kind" in result.stderr
        assert "dataframe/dataframe_0" in result.stderr

    def test_a_name_of_two_kinds_gives_each_line_to_type_alone(self, project, monkeypatch):
        """Both stood on one line with a semicolon between: pasted whole, a shell runs the two."""
        monkeypatch.chdir(project)
        with (project / "chartbook.toml").open("a", encoding="utf-8", newline="\n") as more:
            more.write('\n[claims.dataframe_0]\nname = "One"\nbody = "A claim of the same name."\n')
        result = self._invoke("dataframe_0")
        assert result.exit_code == 1
        assert result.stderr.splitlines()[-2:] == ["  chartbook path dataframe/dataframe_0", "  chartbook path claim/dataframe_0"], result.stderr

    def test_a_chart_asked_for_as_a_dataframe(self, project, monkeypatch):
        monkeypatch.chdir(project)
        result = self._invoke("chart_0_0", "--kind", "dataframe")
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "refer to it as 'chart/chart_0_0'" in result.stderr

    def test_an_undeclared_model_names_the_table_to_add(self, project, monkeypatch):
        monkeypatch.chdir(project)
        result = self._invoke("model/rate_forecaster")
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "No model named 'rate_forecaster' is declared" in result.stderr
        assert "[models.rate_forecaster]" in result.stderr

    def test_a_version_of_a_model_that_is_not_declared_is_a_clean_error(
        self, project, monkeypatch
    ):
        """Versions resolve now (tests/test_model_versions.py). The model comes first."""
        monkeypatch.chdir(project)
        result = self._invoke("model/rate_forecaster@champion")
        assert result.exit_code == 1
        assert "No model named 'rate_forecaster' is declared" in result.stderr

    def test_project_dir_option(self, project, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = self._invoke("chart/chart_0_0", "--project-dir", project / "src")
        assert result.exit_code == 0, result.output
        assert result.stdout.strip() == str(
            project / "_output" / "charts" / "chart_0_0.html"
        )

    def test_undeclared_name_fails_and_prints_nothing_to_stdout(
        self, project, monkeypatch
    ):
        monkeypatch.chdir(project)
        result = self._invoke("dataframe/merged_rates")
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "Error: No dataframe named 'merged_rates' is declared" in result.stderr
        assert "[dataframes.merged_rates]" in result.stderr

    def test_an_undeclared_pipeline_fails_and_says_what_to_add(
        self, project, monkeypatch
    ):
        monkeypatch.chdir(project)
        result = self._invoke("other_pipeline:dataframe/dataframe_0")
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "is not declared in [dependencies]" in result.stderr
        assert "to declare it and pin it:\n  chartbook add other_pipeline\n" in result.stderr

    def test_outside_any_project(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        result = self._invoke("dataframe/dataframe_0")
        assert result.exit_code == 1
        assert "No chartbook.toml found" in result.stderr

    def test_requires_a_reference(self):
        assert self._invoke().exit_code == 2


class TestScratch:
    def test_is_data_scratch_inside_the_pipeline_and_exists(self, project, monkeypatch):
        monkeypatch.chdir(project / "src")
        directory = data.scratch()
        assert directory == project / "_data" / "_scratch"
        assert directory.is_dir()
        (directory / "intermediate.parquet").write_text("throwaway", encoding="utf-8", newline="\n")

    def test_ignores_itself_in_git(self, project):
        directory = data.scratch(project_dir=project)
        assert (directory / ".gitignore").read_text(encoding="utf-8") == "*\n"

    def test_calling_again_changes_nothing(self, project):
        first = data.scratch(project_dir=project)
        (first / "kept.txt").write_text("still here", encoding="utf-8", newline="\n")
        (first / ".gitignore").write_text("*\n!kept.txt\n", encoding="utf-8", newline="\n")
        second = data.scratch(project_dir=project)
        assert second == first
        assert (second / "kept.txt").read_text(encoding="utf-8") == "still here"
        assert (second / ".gitignore").read_text(encoding="utf-8") == "*\n!kept.txt\n"

    def test_calling_file_wins_over_cwd(self, tmp_path, monkeypatch):
        mine = create_pipeline_project(tmp_path / "mine", pipeline_id="mine").resolve()
        other = create_pipeline_project(tmp_path / "other", pipeline_id="other").resolve()
        script = mine / "src" / "where.py"
        script.write_text("from chartbook import data\nRESULT = data.scratch()\n", encoding="utf-8", newline="\n")
        monkeypatch.chdir(other)
        assert runpy.run_path(str(script))["RESULT"] == mine / "_data" / "_scratch"

    def test_outside_any_project(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        with pytest.raises(ManifestNotFoundError):
            data.scratch()

    def test_scratch_files_are_not_assets_or_inputs(self, project):
        from chartbook.incremental import pipeline_fingerprint
        from chartbook.manifest import load_manifest

        manifest = load_manifest(project)
        before = pipeline_fingerprint(manifest["project"]["id"], manifest)
        (data.scratch(project_dir=project) / "intermediate.parquet").write_text("x", encoding="utf-8", newline="\n")

        with pytest.raises(AssetNotDeclaredError):
            data.path("intermediate", project_dir=project)
        manifest = load_manifest(project)
        assert pipeline_fingerprint(manifest["project"]["id"], manifest) == before


class TestAHeldObjectIsReadInsideItself:
    """A record's path is laid onto the store's object; one that would reach outside it is refused (resolve._held).

    A record may come from anyone who can write to a store, by hand or from
    a lockfile edited by hand; a snapshot's records are refused when the
    snapshot is read (tests/test_snapshot.py), and a lockfile's here.
    """

    @staticmethod
    def _object(tmp_path, files):
        from chartbook.store import FolderStore

        folder = tmp_path / "asset"
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        store = FolderStore(tmp_path / "store")
        return store, store.put(folder)

    @staticmethod
    def _record(stored, location, **more):
        return {
            "id": "acme/evil:x",
            "ref": {"scope": "acme", "pipeline": "evil", "kind": "dataframe", "name": "x"},
            "location": location,
            "content_hash": stored.content_hash,
            **more,
        }

    def test_a_glob_that_climbs_after_its_wildcard_is_refused(self, tmp_path):
        from chartbook.store import StoreError

        store, stored = self._object(tmp_path, {"sub/part-1.parquet": "x"})
        record = self._record(stored, {"kind": "file", "path": "_data/*/../../../outside/*.parquet"})
        with pytest.raises(StoreError, match=r"acme/evil:x.*not plain after its wildcard"):
            resolve_module._held(store, record)

    def test_a_plain_glob_is_laid_onto_the_object(self, tmp_path):
        store, stored = self._object(tmp_path, {"sub/part-1.parquet": "x"})
        location = resolve_module._held(store, self._record(stored, {"kind": "file", "path": "../_data/*/part-*.parquet"}))
        assert Path(location.path) == Path(stored.path) / "*" / "part-*.parquet"

    def test_a_directory_whose_listed_files_are_no_tables_is_the_folder_and_not_a_parquet_read(self, tmp_path):
        """Found by a reviewer, twice: a folder of CSVs is still what data.path() gives, so a
        reader of CSVs has it; and a parquet read of it is refused rather than handed the folder,
        which would take whatever it holds (a half-written _tmp/part.parquet the rule passed over)."""
        from chartbook.backends import ParquetBackend

        store, stored = self._object(tmp_path, {"part-1.csv": "a,b\n1,2\n", "schema.json": "{}"})
        files = [{"path": "part-1.csv", "size_bytes": 8}, {"path": "schema.json", "size_bytes": 2}]
        record = self._record(stored, {"kind": "file", "path": "_data/parts"}, files=files, size_bytes=10)
        location = resolve_module._held(store, record)
        assert Path(location.path) == Path(stored.path)
        assert location.files == ()
        assert location.listed == ("part-1.csv", "schema.json")
        said = resolve_module.nothing_to_read(location)
        assert "holds the 2 files its record lists (part-1.csv, schema.json), and none is a parquet table" in said
        assert "data.files() lists them" in said
        with pytest.raises(ValueError, match="none is a parquet table"):
            ParquetBackend.ref(location)
        with pytest.raises(ValueError, match="none is a parquet table"):
            ParquetBackend.scan(location)
        # A folder with a table among them reads it alone, and nothing is said
        store2, stored2 = self._object(tmp_path / "two", {"a.parquet": "x", "README.txt": "hello"})
        listed = [{"path": "README.txt", "size_bytes": 5}, {"path": "a.parquet", "size_bytes": 1}]
        read = resolve_module._held(store2, self._record(stored2, {"kind": "file", "path": "_data/p"}, files=listed, size_bytes=6))
        assert [f.name for f in read.files] == ["a.parquet"] and read.listed == ("README.txt", "a.parquet")
        assert resolve_module.nothing_to_read(read) is None

    def test_chartbook_path_says_a_record_the_store_did_not_write(self, tmp_path, monkeypatch):
        """Found by a reviewer: `chartbook path` caught every error of a read but the store's."""
        from chartbook import assets as assets_module
        from chartbook.store import StoreError

        def refused(*args, **kwargs):
            raise StoreError("'acme/evil:x': its record's path, '_data/*/../../x/*.parquet', is not plain after its wildcard.")

        monkeypatch.setattr(assets_module, "path", refused)
        result = CliRunner().invoke(main, ["path", "acme/evil:dataframe/x", "--project-dir", str(tmp_path)])
        assert result.exit_code == 1
        assert "Error: " in result.output and "not plain after its wildcard" in result.output
        assert "Traceback" not in result.output
