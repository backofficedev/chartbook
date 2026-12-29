"""`chartbook ls KIND` is one command for every kind: the catalog's, and in a project its own first.

`ls claims` and `ls tables` listed the project they were typed in and failed outside one, where `ls charts` and
`ls dataframes` listed every pipeline's and never the project's own: "which claims are there to cite?" had no list.
"""

from __future__ import annotations

import pytest

from chartbook.cli import main
from chartbook.refs import KIND_TABLES, KINDS
from tests.fixtures import answer
from tests.three_pipelines import CURVE, OUTLOOK, _write_toml, cli, three_pipelines


@pytest.fixture
def chain(tmp_path):
    return three_pipelines(tmp_path.resolve())


def test_there_is_one_for_every_kind_and_all_take_the_same_options():
    listings = main.commands["ls"].commands
    for kind in KINDS:
        assert f"{kind}s" in listings, f"`chartbook ls {kind}s` is missing: bare `chartbook ls` prints that kind"
    options = {name: sorted(option.name for option in listings[name].params) for name in (f"{kind}s" for kind in KINDS)}
    assert len({tuple(names) for names in options.values()}) == 1, options
    assert {f"{kind}s" for kind in KINDS} == set(KIND_TABLES.values())  # the name of each is its table's in chartbook.toml


class TestOutsideAProject:
    def test_claims_and_tables_are_those_of_every_pipeline(self, chain):
        claims = cli("ls", "claims", folder=chain.outside)
        assert claims.exit_code == 0, claims.output
        assert [line.split()[0] for line in claims.stdout.splitlines()] == ["acme/curve:claim/level", "acme/outlook:claim/band", "acme/outlook:claim/headline"]
        assert "this folder" not in claims.stdout
        tables = cli("ls", "tables", folder=chain.outside)
        assert tables.exit_code == 0 and tables.stdout.split()[0] == "acme/forecasts:table/errors", tables.output

    @pytest.mark.parametrize("kind", KINDS)
    def test_every_kind_lists_what_bare_ls_has_of_it(self, chain, kind):
        everything = [line.split()[0] for line in cli("ls", folder=chain.outside).stdout.splitlines() if line.startswith(f"  {kind}/")]
        listed = cli("ls", f"{kind}s", folder=chain.outside)
        assert listed.exit_code == 0, listed.output
        if not everything:
            assert listed.stdout == f"No {kind}s in the catalog.\n"
        else:
            assert sorted(line.split()[0].partition(":")[2] for line in listed.stdout.splitlines()) == sorted(everything)

    def test_a_catalogs_own_folder_is_no_project(self, chain):
        import os
        from pathlib import Path

        listed = cli("ls", "claims", folder=Path(os.environ["HOME"]) / ".chartbook")
        assert listed.exit_code == 0 and "this folder" not in listed.stdout and listed.stdout.startswith("acme/curve:claim/level "), listed.output

    def test_json_says_the_snapshot_each_is_read_from_and_no_project(self, chain):
        found = answer(cli("ls", "claims", "--json", folder=chain.outside))
        assert found["pipeline"] is None and found["catalog"]
        assert [one["id"] for one in found["claims"]] == ["acme/curve:claim/level", "acme/outlook:claim/band", "acme/outlook:claim/headline"]
        assert all(one["commit"] and one["made_at"] and one["folder"] is None for one in found["claims"])


class TestInAProject:
    def test_its_own_come_first_marked_and_stand_for_its_snapshot(self, chain):
        listed = cli("ls", "claims", folder=chain.outlook).stdout.splitlines()
        assert [line.split()[0] for line in listed] == ["acme/outlook:claim/band", "acme/outlook:claim/headline", "acme/curve:claim/level"]
        assert listed[0].endswith("   this folder") and listed[1].endswith("   this folder") and "this folder" not in listed[2]

    def test_one_that_no_snapshot_has_yet_is_listed_and_one_taken_out_is_not(self, chain):
        claims = {name: entry for name, entry in OUTLOOK["claims"].items() if name != "headline"}
        claims["fresh"] = {"name": "Fresh", "body": "It is [1](#one).", "data_path": "claims/fresh.toml"}
        _write_toml(chain.outlook / "chartbook.toml", {**OUTLOOK, "claims": claims})
        listed = cli("ls", "claims", folder=chain.outlook).stdout
        assert "acme/outlook:claim/fresh   Fresh       this folder\n" in listed
        assert "claim/headline" not in listed, "the snapshot's claim is listed beside the folder's own"
        # Elsewhere the snapshot is all there is to go by
        assert "claim/headline" in cli("ls", "claims", folder=chain.outside).stdout

    @pytest.mark.parametrize("kind", ["dataframe", "claim"])
    def test_every_kind_does_the_same(self, chain, kind):
        listed = cli("ls", f"{kind}s", folder=chain.curve).stdout.splitlines()
        assert listed[0].startswith(f"acme/curve:{kind}/") and listed[0].endswith("   this folder"), listed

    def test_a_table_with_no_value_to_cite_says_so(self, chain):
        _write_toml(chain.curve / "chartbook.toml", {**CURVE, "tables": {"shown": {"name": "Shown", "path": "shown.tex"}}})
        first = cli("ls", "tables", folder=chain.curve).stdout.splitlines()[0]
        assert first.split("   ")[0] == "acme/curve:table/shown" and first.endswith("   this folder, no data"), first

    def test_a_project_with_none_says_so_for_both_places(self, chain):
        assert cli("ls", "files", folder=chain.curve).stdout == "No files in acme/curve (this folder) or in the catalog.\n"

    def test_a_chartbook_toml_that_is_a_folder_is_said(self, chain):
        """The catalog's alone, with no word, said that the folder's own were as its snapshot has them."""
        (chain.curve / "chartbook.toml").unlink()
        (chain.curve / "chartbook.toml").mkdir()
        listed = cli("ls", "claims", folder=chain.curve)
        assert listed.exit_code == 1 and "chartbook.toml is a folder, not a file." in listed.output, listed.output

    def test_json_says_which_are_the_folders(self, chain):
        found = answer(cli("ls", "claims", "--json", folder=chain.outlook))
        assert found["pipeline"] == "acme/outlook"
        own, other = found["claims"][0], found["claims"][-1]
        assert own["id"] == "acme/outlook:claim/band" and own["folder"] == str(chain.outlook) and own["commit"] is None
        assert own["content_hash"].startswith("sha256:")
        assert other["id"] == "acme/curve:claim/level" and other["folder"] is None and other["commit"]

    def test_project_dir_names_the_project_and_has_to_be_one(self, chain):
        named = cli("ls", "tables", "--project-dir", chain.forecasts, folder=chain.outside)
        assert named.stdout.splitlines()[0].endswith("   this folder"), named.output
        refused = cli("ls", "tables", "--project-dir", chain.outside, folder=chain.outside)
        assert refused.exit_code == 1 and "No chartbook.toml in " in refused.output
