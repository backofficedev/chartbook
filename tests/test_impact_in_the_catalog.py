"""`chartbook audit --impact` says what rests on an asset in the other pipelines of the catalog too.

It answered from the project it was typed in alone. In the project of a dataset or a claim that another pipeline
is made from, it said "Nothing depends on it", while the catalog's site drew those lines: the owner who is about
to change it is who needs to know.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from chartbook import audit, cli as cli_module, hubs
from tests.fixtures import answer
from tests.three_pipelines import OUTLOOK, _write_toml, cli, snapshot, three_pipelines


@pytest.fixture
def chain(tmp_path):
    return three_pipelines(tmp_path.resolve())


def _impact(folder, ref, *more):
    ran = cli("audit", "--impact", ref, *more, folder=folder)
    assert ran.exit_code == 0, ran.output
    return ran


class TestTheOwnerOfWhatOthersRestOn:
    def test_a_claim_names_the_assets_of_the_pipeline_that_cites_it(self, chain):
        said = _impact(chain.curve, "claim/level").stdout.splitlines()
        assert said[0] == "Nothing in this project depends on claim/level: no asset, no citation."
        assert said[1] == "In the catalog, 3 assets of 1 other pipeline depend on it, by the newest snapshot of each:"
        assert said[2].startswith("  acme/outlook at ") and ", made 20" in said[2] and said[2].endswith(" UTC")
        assert all(line.startswith("    acme/") for line in said[3:6])
        assert [[word.strip() for word in line.split("   ") if word.strip()] for line in said[3:6]] == [
            ["acme/outlook:claim/band"], ["acme/outlook:note/outlook", "by a link"], ["acme/outlook:claim/headline", "2 steps away"],
        ]
        assert said[6] == "What a pipeline changed since its snapshot is not known here, nor what its paper cites." and len(said) == 7

    def test_data_is_followed_through_one_pipeline_into_the_next(self, chain):
        said = _impact(chain.curve, "dataframe/yields").stdout
        assert said.startswith("1 asset depends on dataframe/yields:\n  claim/level\nIn the catalog, 4 assets of 2 other pipelines depend on it"), "its own are named as the audit names them, without the pipeline"
        assert "\n  acme/forecasts at " in said and "\n    acme/forecasts:table/errors\n" in said
        assert "\n    acme/outlook:claim/band       2 steps away\n" in said and "acme/outlook:claim/headline   3 steps away" in said

    def test_json_says_the_pipeline_and_the_snapshot_each_is_known_from(self, chain):
        found = answer(_impact(chain.curve, "dataframe/yields", "--json"))
        assert found["catalog"] == str(Path(os.environ["HOME"]) / ".chartbook" / "catalog.toml") and found["pipeline_count"] == 2
        own, *others = found["assets"]
        assert own == {"id": "acme/curve:claim/level", "kind": "claim", "via": "depends_on", "depth": 1, "snapshot": None, "other_id": None}
        assert [one["id"] for one in others] == ["acme/forecasts:table/errors", "acme/outlook:claim/band", "acme/outlook:note/outlook", "acme/outlook:claim/headline"]
        for one in others:
            assert one["snapshot"]["pipeline"] == one["id"].partition(":")[0] and len(one["snapshot"]["commit"]) == 40 and one["snapshot"]["made_at"].endswith("Z")
        assert others[0]["kind"] == "table" and others[2]["via"] == "cb_link"

    def test_the_answer_is_as_old_as_the_newest_snapshot_and_says_so(self, chain):
        """What the downstream project changed is known once it has a snapshot of it, and not before."""
        claims = {**OUTLOOK["claims"], "band": {**OUTLOOK["claims"]["band"], "depends_on": ["acme/forecasts:table/errors"]}}
        _write_toml(chain.outlook / "chartbook.toml", {**OUTLOOK, "claims": claims})
        before = _impact(chain.curve, "claim/level").stdout
        assert "acme/outlook:claim/band" in before and "What a pipeline changed since its snapshot is not known here" in before
        snapshot(chain.outlook, "The band no longer rests on the level")
        after = _impact(chain.curve, "claim/level").stdout
        assert "acme/outlook:claim/band" not in after and "In the catalog, 1 asset of 1 other pipeline depends on it" in after
        assert "acme/outlook:note/outlook   by a link" in after

    def test_what_is_made_from_it_and_links_to_it_is_said_as_made_from_it(self, chain):
        (chain.outlook / "notes" / "band.md").write_text("The band rests on [the level](cb:acme/curve:claim/level).\n", encoding="utf-8", newline="\n")
        claims = {**OUTLOOK["claims"], "band": {**OUTLOOK["claims"]["band"], "docs_path": "notes/band.md"}}
        _write_toml(chain.outlook / "chartbook.toml", {**OUTLOOK, "claims": claims})
        snapshot(chain.outlook, "A write-up that links to the level")
        assert "\n    acme/outlook:claim/band\n" in _impact(chain.curve, "claim/level").stdout


class TestAPipelineWhoseIdHasChanged:
    """A repository renamed on its host has another ID from then on. In it, "nothing of the other pipelines depends on it" was said of what they read by the ID it had."""

    @staticmethod
    def _rename(chain, to: str) -> None:
        manifest = chain.curve / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace('"acme/curve"', f'"{to}"', 1), encoding="utf-8")

    def test_what_reads_it_by_the_id_it_had_depends_on_it(self, chain):
        self._rename(chain, "acme/yield_curve")
        for when in ("before", "after"):  # its first snapshot under the new ID
            ran = _impact(chain.curve, "claim/level")
            assert "    acme/outlook:claim/band\n" in ran.stdout, f"{when}: {ran.stdout}"
            assert "That includes what names acme/curve: the same repository and folder, by the ID it had before or after a rename" in ran.stdout
            others = answer(_impact(chain.curve, "claim/level", "--json"))["assets"]
            assert {one["other_id"] for one in others if one["depth"] == 1} == {"acme/curve"}
            if when == "before":
                snapshot(chain.curve, "Another name")

    def test_the_copy_of_a_project_that_goes_on_is_another_pipeline(self, chain):
        self._rename(chain, "ben/curve")
        snapshot(chain.curve, "A fork")
        manifest = chain.curve / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace('"ben/curve"', '"acme/curve"', 1), encoding="utf-8")
        snapshot(chain.curve, "The first goes on")
        self._rename(chain, "ben/curve")
        assert "That includes" not in _impact(chain.curve, "claim/level").stdout


class TestWhatIsNotKnownIsNotClaimed:
    def test_with_no_catalog_the_answer_is_of_the_project_and_says_so(self, chain):
        catalog = Path(os.environ["HOME"]) / ".chartbook" / "catalog.toml"
        catalog.unlink()
        said = _impact(chain.curve, "claim/level").stdout.splitlines()
        assert said == [
            "Nothing in this project depends on claim/level: no asset, no citation.",
            "Other pipelines were not looked at: there is no catalog on this computer yet.",
        ]
        assert not catalog.exists(), "a question made a catalog"
        ran = _impact(chain.curve, "claim/level", "--json")
        assert answer(ran)["catalog"] is None and "Other pipelines were not looked at" in ran.stdout

    def test_a_folder_where_the_catalog_is_kept_is_not_no_catalog_yet(self, chain):
        catalog = Path(os.environ["HOME"]) / ".chartbook" / "catalog.toml"
        catalog.unlink()
        catalog.mkdir()
        said = _impact(chain.curve, "claim/level").stdout.splitlines()
        assert said[1].startswith("Other pipelines were not looked at: the catalog cannot be read (") and "catalog.toml, your catalog, is a folder" in said[1], said

    def test_a_catalog_that_cannot_be_read_does_not_stop_the_projects_answer(self, chain):
        (Path(os.environ["HOME"]) / ".chartbook" / "catalog.toml").write_text("[stores\n", encoding="utf-8")
        said = _impact(chain.forecasts, "acme/curve:dataframe/yields").stdout.splitlines()
        assert said[0] == "2 assets depend on acme/curve:dataframe/yields:" and said[3].startswith("Other pipelines were not looked at: the catalog ")

    def test_a_pipeline_whose_index_cannot_be_read_is_named_in_the_answer(self, chain):
        """Said on standard output, beside the answer it limits: 'nothing depends on it' of the rest alone would say too much."""
        store = Path(os.environ["CHARTBOOK_STORE"])
        (index,) = store.glob("snapshots/acme+outlook/*/_chartbook/index.json")
        index.parent.chmod(0o755)
        index.rename(index.with_name("away.json"))
        ran = _impact(chain.curve, "claim/level")
        said = ran.stdout.splitlines()
        assert said[1] == "In the catalog, nothing of the other pipeline depends on it, by the newest snapshot."
        assert said[2].startswith("acme/outlook was not looked at: the index of its newest snapshot (")
        assert said[2].endswith(") cannot be read here now in store default."), "which store to look at, as `chartbook ls` says it"
        warned = _impact(chain.curve, "claim/level", "--json")
        assert answer(warned)["pipeline_count"] == 1 and "acme/outlook was not looked at" in warned.stdout

    def test_a_catalog_with_no_other_pipeline(self, tmp_path):
        from tests.three_pipelines import CURVE, _git, _text

        folder = tmp_path.resolve() / "curve"
        _write_toml(folder / "chartbook.toml", CURVE)
        _text(folder / "yields.csv", "day,ten_year\n2026-03-31,4.37\n")
        _git(folder, "init", "--quiet", "-b", "main")
        snapshot(folder, "First")
        assert _impact(folder, "claim/level").stdout.splitlines()[1:] == ["The catalog has no other pipeline."]

    def test_the_projects_own_pipeline_is_read_from_its_folder_and_listed_once(self, chain):
        said = _impact(chain.outlook, "acme/curve:claim/level").stdout
        assert said.startswith("3 assets and 1 citation in the paper depend on acme/curve:claim/level:\n  claim/band\n")
        assert "acme/outlook" not in said and said.count("claim/band\n") == 1
        assert "In the catalog, nothing of the 2 other pipelines depends on it, by the newest snapshot of each." in said

    def test_what_another_pipeline_does_not_publish_is_not_named(self, chain):
        claims = {**OUTLOOK["claims"], "headline": {**OUTLOOK["claims"]["headline"], "publish": False}}
        _write_toml(chain.outlook / "chartbook.toml", {**OUTLOOK, "claims": claims})
        snapshot(chain.outlook, "The headline is kept private")
        said = _impact(chain.curve, "claim/level").stdout
        assert "claim/headline" not in said and "acme/outlook:claim/band" in said


class TestOutsideAnyProject:
    """The owner of an upstream asks from another computer, where the catalog is all there is."""

    def test_a_full_id_is_answered_by_the_catalog_alone_and_says_no_project_was_looked_at(self, chain):
        said = _impact(chain.outside, "acme/curve:claim/level").stdout.splitlines()
        assert said[0] == "No project was looked at: there is no chartbook.toml in this folder."
        assert said[1] == "In the catalog, 3 assets of 1 pipeline depend on acme/curve:claim/level, by the newest snapshot of each:"
        # The same lines as the catalog's part of the answer in the project that makes it
        assert said[2:] == _impact(chain.curve, "claim/level").stdout.splitlines()[2:]

    def test_the_assets_own_pipeline_is_read_from_its_snapshot_too(self, chain):
        said = _impact(chain.outside, "curve:dataframe/yields").stdout  # by the name its ID ends in
        assert "depend on acme/curve:dataframe/yields, by the newest snapshot of each:" in said
        assert "\n  acme/curve at " in said and "\n    acme/curve:claim/level\n" in said and "\n    acme/forecasts:table/errors\n" in said

    def test_json_names_no_project_and_the_snapshot_of_each(self, chain):
        ran = _impact(chain.outside, "acme/curve:claim/level", "--json")
        found = answer(ran)
        assert found["pipeline"] is None and found["catalog"] and found["citations"] == [] and found["pipeline_count"] == 3
        assert all(one["snapshot"]["pipeline"] == "acme/outlook" for one in found["assets"]) and len(found["assets"]) == 3
        assert "No project was looked at: there is no chartbook.toml in this folder." in ran.stdout
        assert answer(_impact(chain.curve, "claim/level", "--json"))["pipeline"] == "acme/curve"

    def test_a_name_with_no_pipeline_is_refused_with_the_line_to_type(self, chain):
        ran = cli("audit", "--impact", "claim/level", folder=chain.outside)
        assert ran.exit_code == 1 and "No chartbook.toml in this folder." in ran.output
        assert ran.output.rstrip().endswith("the catalog answers from any folder:\n  chartbook audit --impact acme/curve:claim/level"), ran.output
        nowhere = cli("audit", "--impact", "claim/nowhere", folder=chain.outside)
        assert nowhere.output.rstrip().endswith("\n  chartbook audit --impact PIPELINE:claim/nowhere"), nowhere.output

    def test_what_no_snapshot_has_is_never_told_as_safe_to_change(self, chain):
        typo = cli("audit", "--impact", "acme/curve:claim/levle", folder=chain.outside)
        assert typo.exit_code == 1 and "is not an asset in the newest snapshot of acme/curve (" in typo.output and "did you mean 'acme/curve:claim/level'?" in typo.output
        nobody = cli("audit", "--impact", "nobody:claim/level", folder=chain.outside)
        assert nobody.exit_code == 1 and "the catalog has no pipeline 'nobody'." in nobody.output and "It has: acme/curve, acme/forecasts, acme/outlook." in nobody.output

    def test_with_no_catalog_there_is_nothing_to_answer_from(self, chain):
        (Path(os.environ["HOME"]) / ".chartbook" / "catalog.toml").unlink()
        ran = cli("audit", "--impact", "acme/curve:claim/level", folder=chain.outside)
        assert ran.exit_code == 1, ran.output
        assert "No chartbook.toml in this folder, and the catalog's pipelines cannot be looked at: there is no catalog on this computer yet." in ran.output


class TestTheCost:
    def test_a_plain_audit_reads_no_catalog(self, chain, monkeypatch):
        def read(*_):
            raise AssertionError("`chartbook audit` read the catalog")

        monkeypatch.setattr(cli_module, "_others_in_the_catalog", read)
        ran = cli("audit", folder=chain.outlook)
        assert ran.exit_code == 0 and ran.stdout.startswith("Audit of acme/outlook: OK"), ran.output
        with pytest.raises(AssertionError, match="read the catalog"):
            cli("audit", "--impact", "claim/band", folder=chain.outlook)


class TestTheSameLinesAsTheCatalogsSite:
    def test_an_input_named_by_its_key_in_dependencies_is_named_by_the_id(self):
        named = hubs.named_in_a_catalog([{"key": "up", "id": "acme/curve"}, {"id": "acme/forecasts"}, "nonsense", {"key": 3, "id": "x"}])
        assert named("up:claim/level") == "acme/curve:claim/level"
        assert named("acme/forecasts:table/errors") == "acme/forecasts:table/errors" and named("claim/own") == "claim/own"

    def test_a_snapshots_index_is_read_through_it(self, chain):
        other = audit.Elsewhere("acme/reader", "c" * 40, "2026-01-02T03:04:05Z", "default", [
            {"kind": "Pipeline", "id": "acme/reader", "dependencies": [{"key": "up", "id": "acme/curve"}]},
            {"kind": "Chart", "id": "acme/reader:chart/level", "pipeline": "acme/reader", "inputs": ["up:claim/level"]},
            {"kind": "Chart", "id": "acme/other:chart/level", "pipeline": "acme/other", "inputs": ["acme/curve:claim/level"]},  # not its own to say
        ])
        report = audit.impact_analysis(chain.curve, "claim/level", elsewhere=[other])
        assert report.impacted_assets == [{
            "id": "acme/reader:chart/level", "kind": "Chart", "via": "depends_on", "depth": 1,
            "snapshot": {"pipeline": "acme/reader", "commit": "c" * 40, "made_at": "2026-01-02T03:04:05Z", "store": "default"},
        }]
        assert report.pipelines_read == 1

    def test_the_site_and_the_audit_name_inputs_with_one_function(self):
        source = Path(hubs.__file__).read_text(encoding="utf-8") + Path(audit.__file__).read_text(encoding="utf-8")
        assert source.count("named_in_a_catalog(") == 3, "the catalog's records and `audit --impact` each call it once, and it is defined once"


class TestAPipelineKnownByAnotherName:
    """``chartbook add acme/curve --as c`` writes ``"c" = { id = "acme/curve" }``: the project's assets name what they rest on as ``c:KIND/NAME``."""

    @pytest.fixture
    def desk(self, chain, tmp_path):
        folder = tmp_path.resolve() / "desk"
        _write_toml(folder / "chartbook.toml", {
            "project": {"id": "acme/desk", "name": "Desk"},
            "dependencies": {"c": {"id": "acme/curve"}},
            "tables": {"sheet": {"name": "Desk sheet", "path": "tables/sheet.toml", "depends_on": ["c:dataframe/yields"]}},
            "notes": {"view": {"name": "Desk view", "path": "notes/view.md"}},
        })
        for name, text in {"tables/sheet.toml": "[h20]\nrmse = 1.0\n", "notes/view.md": "# View\n\nSee [the level](cb:c:claim/level).\n", "README.md": "# desk\n"}.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        from tests.test_claims_lock import _git

        _git(folder, "init", "--quiet", "-b", "main")
        pinned = cli("lock", "inputs", "--project-dir", folder)
        assert pinned.exit_code == 0, pinned.output
        snapshot(folder, "First")
        return folder

    def test_what_it_makes_from_the_data_is_named_to_the_datas_owner(self, chain, desk):
        """It said that nothing of that pipeline depends on the dataframe: its owner would have changed it."""
        said = _impact(chain.curve, "dataframe/yields").stdout
        assert "\n  acme/desk at " in said and "\n    acme/desk:table/sheet\n" in said, said
        found = answer(_impact(chain.curve, "dataframe/yields", "--json"))
        assert "acme/desk:table/sheet" in [one["id"] for one in found["assets"]]
        # And from any folder, by the full ID
        assert "acme/desk:table/sheet" in _impact(chain.outside, "acme/curve:dataframe/yields").stdout

    def test_a_link_by_that_name_is_a_link_to_the_asset(self, chain, desk):
        said = _impact(chain.curve, "claim/level").stdout
        assert "acme/desk:note/view" in said and "by a link" in said, said

    def test_the_catalogs_site_names_its_links_by_the_id_too(self, chain, desk, shell_in_other_processes):
        """The site finds a linked asset by its ID: a note's link written `c:claim/level` led to no record, so the note's cited numbers were not listed."""
        import json

        from tests.fixtures import use_site

        use_site(writer="react")
        built = cli("catalog", "build", folder=chain.outside)
        assert built.exit_code == 0, built.output
        said = (Path.home() / ".chartbook" / "docs" / "site.js").read_text(encoding="utf-8")
        pages = {record["id"]: record for record in json.loads(said[said.index("=") + 1:].rstrip().rstrip(";"))["records"]}
        assert pages["acme/desk:note/view"]["links_out"] == ["acme/curve:claim/level"]
        assert pages["acme/desk:table/sheet"]["inputs"] == ["acme/curve:yields"]
