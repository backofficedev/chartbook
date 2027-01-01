"""What a command prints is true, and each command it names can be typed from where the person stands.

The rules that hold for every command are in ``test_every_command_reads_well.py``. These are single sentences that were wrong in one state.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook.cli import main
from chartbook.errors import DependencyNotDeclaredError
from chartbook.missing import _quoted
from tests.every_command import Line


def _typed(computer, args: str, where: str = "study", code: int = 0) -> str:
    ended = computer.run(Line(args, where=where))
    assert not ended.crash and ended.code == code, ended.crash or ended.said
    return ended.said


def _next(said: str) -> list[str]:
    """The commands it says to type, each alone on its line."""
    return [line.strip() for line in said.splitlines() if re.match(r" {2,}(chartbook|git) ", line)]


class TestFromAnotherFolder:
    """A command that was typed with `--project-dir` names that folder in what it says to type next."""

    def _named(self, computer, args: str, folder: str = "study", code: int = 1) -> list[str]:
        there = _next(_typed(computer, f"{args} --project-dir {{here}}/{folder}", where="out", code=code))
        here = _next(_typed(computer, args, where=folder, code=code))
        assert here and not any("--project-dir" in one for one in here), "in the folder itself they are short"
        assert there == [f"{one} --project-dir {_quoted(computer.here / folder)}" for one in here]
        return here

    def test_outputs_that_changed_since_the_build(self, computer):
        (computer.study / "extra.py").write_text("", encoding="utf-8")
        assert self._named(computer, "lock outputs") == ["chartbook run", "chartbook lock outputs --as-is"]

    def test_an_asset_the_dependency_did_not_have(self, computer):
        # No snapshot of it has one: nothing to type would bring it, and an update least of all
        assert _next(_typed(computer, "path acme/up:dataframe/other", code=1)) == []

    def test_a_link_to_what_is_not_declared(self, computer):
        assert self._named(computer, "link acme/lone {here}/lone") == ["chartbook add acme/lone"]

    def test_a_review_of_what_is_not_pinned(self, computer):
        assert self._named(computer, "review add acme/lone:dataframe/few --verdict approved --set reviewer=Maya") == ["chartbook lock inputs"]

    def test_a_pipeline_that_is_not_declared(self, computer):
        manifest = computer.study / "chartbook.toml"
        for known, said in (({"acme/lone": None}, "chartbook add acme/lone"), ({}, "chartbook add acme/lone")):
            error = DependencyNotDeclaredError("acme/lone:dataframe/few", "acme/lone", manifest, declared=["acme/up"], known=known)
            assert _next(str(error)) == [f"{said} --project-dir {_quoted(computer.study)}"]


class TestItIsTrue:
    def test_a_review_of_a_pipeline_says_the_commit_it_is_at(self, computer):
        pinned = re.search(r"acme/up at (\w{7})", _typed(computer, "lineage"))[1]
        assert f"Added a review of all of acme/up, at commit {pinned}: " in _typed(computer, "review add acme/up --verdict approved --set reviewer=Maya")

    def test_a_lockfile_that_is_gone_is_to_be_committed_when_it_is_made_again(self, computer):
        (computer.study / "chartbook.lock").unlink()
        for args in ("lock inputs --check", "run --frozen"):
            said = _typed(computer, args, code=1)
            assert "To put it right, and then commit the lockfile:\n  chartbook lock inputs\n" in said

    def test_two_stores_that_are_away_are_two(self, computer):
        for store in (computer.default, computer.team):
            store.rename(store.with_name(f"{store.name}-away"))
        assert "the stores default, team cannot be reached, and may have acme/up at " in _typed(computer, "lock inputs", code=1)

    def test_nothing_is_said_of_what_was_not_read(self, computer):
        """With each store away, or every record damaged, a list is empty: not because there is nothing yet."""
        records = [*computer.default.rglob("snapshot.json"), *computer.team.rglob("snapshot.json")]
        for record in records:
            record.chmod(0o644)
            record.write_text("{not json", encoding="utf-8")
        self._nothing_yet_is_not_said(computer)
        assert _typed(computer, "store info").count("  No snapshots that this ChartBook can read.\n") == 2
        for store in (computer.default, computer.team):
            store.rename(store.with_name(f"{store.name}-away"))
        self._nothing_yet_is_not_said(computer)
        for args in ("store info", "ls stores"):
            assert sum(line.endswith("cannot be reached") for line in _typed(computer, args).splitlines()) == 2, args

    @staticmethod
    def _nothing_yet_is_not_said(computer) -> None:
        for args in ("ls", "ls pipelines", "ls versions"):
            said = _typed(computer, args)
            assert " in what could be read of your stores.\n" in said and "Warning: " in said and " yet." not in said, said
        # A kind's list has this folder's own, which no store holds: beside them the warning; and with none of its own, the same words as the rest
        said = _typed(computer, "ls dataframes")
        assert said.endswith("   this folder\n") and "Warning: " in said and " yet." not in said and " the catalog" not in said, said
        said = _typed(computer, "ls charts", where="up")
        assert "No charts in acme/up (this folder) or in what could be read of your stores.\n" in said and "Warning: " in said, said

    def test_a_manifest_that_cannot_be_read_is_named_as_every_command_names_it(self, computer):
        (computer.study / "chartbook.toml").write_text("[project\n", encoding="utf-8")
        glimpses, checked = (_typed(computer, args, code=1) for args in ("create-data-glimpses", "lock outputs"))
        assert glimpses.splitlines()[-1].startswith("Error: ") and "Error generating" not in glimpses
        assert glimpses.splitlines()[-1] == checked.splitlines()[-1]

    def test_the_first_catalog_is_not_another_one(self, computer):
        catalog = computer.here / "home" / "user" / ".chartbook" / "catalog.toml"
        mine = catalog.rename(computer.here / "out" / "catalog.toml")
        for before in (["No catalog is named yet.", f"Your catalog.toml, or its folder: {mine}"], [f"Your catalog: {mine}", f"Another catalog.toml, or its folder: {mine}"]):
            ended = computer.run(Line("config", typed=f"{mine}\n"))
            assert ended.said.splitlines()[:3] == [*before, f"Your catalog is {mine} now."], ended.said


class TestOneSnapshotOfTwoToExport:
    """`store export --snapshot COMMIT@MADE_AT`, where the time is had from what `ls versions` prints."""

    @pytest.mark.parametrize("time", ["as it is printed", "without the zone", "whole"])
    def test_by_the_time_as_it_is_printed(self, computer, time):
        made = json.loads(CliRunner().invoke(main, ["ls", "versions", "--json"]).stdout)["result"]["snapshots"]
        one = next(taken for taken in made if taken["pipeline"] == "acme/lone")
        at = {
            "as it is printed": f"{one['made_at'][:10]} {one['made_at'][11:16]} UTC",
            "without the zone": one["made_at"][:16],
            "whole": one["made_at"],
        }[time]
        if time == "as it is printed":
            assert at in _typed(computer, "ls versions")
        words = ["store", "export", "acme/lone", "--store", "default", "--to", str(computer.here / "sent"), "--snapshot"]
        other = CliRunner().invoke(main, [*words, f"{one['commit'][:7]}@2001-01-01 10:00 UTC"])
        assert other.exit_code == 1 and "has no snapshot of acme/lone at" in other.output
        sent = CliRunner().invoke(main, [*words, f"{one['commit'][:7]}@{at}"])
        assert sent.exit_code == 0 and "Exported 1 snapshot" in sent.output, sent.output


class TestHundredsOfThem:
    """A list that grows with the project says the first ten and how many more: what was asked for is then still on the screen."""

    @pytest.fixture
    def many(self, computer):
        """``acme/up`` with 200 more dataframes, all of one file, in a snapshot that ``acme/study`` pins."""
        manifest = computer.up / "chartbook.toml"
        with manifest.open("a", encoding="utf-8", newline="\n") as file:
            file.writelines(f'\n[dataframes.month_{number:03d}]\npath = "./_data/returns.parquet"\n' for number in range(200))
        computer.commit(computer.up)
        _typed(computer, "snapshot --as-is --store team", where="up")
        _typed(computer, "lock inputs --update")
        return computer

    def test_what_was_locked(self, many):
        said = _typed(many, "lock outputs --as-is", where="up").splitlines()
        assert re.fullmatch(r"Locked 20\d outputs in chartbook.lock:", said[0])
        assert said[11] == f"  and {int(said[0].split()[1]) - 10} more"
        assert len(said) == 16 and all(line.startswith("Tip: ") for line in said[12:]) and re.fullmatch(r"Tip: 19\d more dataframes have a date column and no date_col\.", said[-1])

    def test_the_names_a_dependency_has(self, many):
        listed = next(line for line in _typed(many, "path acme/up:dataframe/none", code=1).splitlines() if line.startswith("Its dataframes"))
        assert listed.count(",") == 9 and re.search(r" and 19\d more\.$", listed)

    def test_the_names_this_project_has(self, many):
        listed = _typed(many, "path dataframe/none", where="up", code=1).splitlines()[-1]
        assert listed.count(",") == 9 and re.fullmatch(r"Declared now: dataframes: .* and 19\d more", listed)

    def test_what_is_not_built(self, many):
        """The one that took days first, wherever its name comes: `chartbook restore` puts it back."""
        manifest = many.up / "chartbook.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("[dataframes.costly]", "[dataframes.very_costly]"), encoding="utf-8", newline="\n")
        for file in ("returns.parquet", "costly.csv"):
            (many.up / "_data" / file).unlink()
        said = _typed(many, "run --check", where="up").splitlines()
        listed = [line for line in said if " path: not built yet: " in line]
        assert len(listed) == 10 and "[dataframes.very_costly]" in listed[0] and listed[0].endswith("puts it back where the store has a version of it")
        assert said[said.index(listed[-1]) + 1] == "  and 192 more" and "; 202 outputs are not built yet)" in said[0]
        assert re.search(r"(Left out, not built yet: acme/up:\S+ \(\S+\)\n){10}  and 192 more\n", _typed(many, "create-data-glimpses", where="up"))

    def test_the_files_a_site_lacks(self, many):
        (many.up / "_data" / "returns.parquet").unlink()
        for where, there, gone in (("up", "", str(Path("_data/returns.parquet"))), ("out", " --project-dir {here}/up", None)):
            said = _typed(many, f"docs build -f{there}", where=where, code=1).splitlines()
            first = said.index(next(line for line in said if line.startswith("Error: ")))
            assert re.fullmatch(r"Error: 20\d files that the chartbook.toml of acme/up names are not there\.", said[first])
            assert re.fullmatch(r"  dataframes\.returns\.path +(\S.*)", said[first + 1])[1] == (gone or str(many.up / "_data" / "returns.parquet"))
            assert re.fullmatch(r"  and 19\d more", said[first + 11])
            folder = f" --project-dir {_quoted(many.up)}" if there else ""
            assert said[first + 12:] == [
                "Put them there, or correct the paths in chartbook.toml.", "To build the data, charts, notebooks and models, and then the site:",
                f"  chartbook run{folder}", f"  chartbook docs build{folder}",
            ]


class TestAPinNoStoreHas:
    """Said once for the pipeline the pins are of: what is wrong, then each way on, with its command alone on its line."""

    @pytest.fixture
    def away(self, computer):
        for store in (computer.default, computer.team):
            store.rename(store.with_name(f"{store.name}-away"))
        return computer

    LACKS = "acme/up: 3 of its 3 pins are not in a store that can be reached: costly, parts, returns"

    @pytest.mark.parametrize("args, who", [("lock --check", ""), ("run --frozen", "acme/study: ")])
    def test_each_command_is_on_its_own_line(self, away, args, who):
        said = _typed(away, args, code=1)
        assert f"\n{who}{self.LACKS}\n" in said and said.count("costly") == 1
        assert "`" not in said[said.index(self.LACKS):], "no command inside a sentence"
        # The stores that are away are the matter: what to build is not said with them
        assert _next(said)[:2] == ["chartbook lock inputs --check", "chartbook store remove default"] and "git " not in said

    def test_in_json_each_pin_has_what_to_do(self, away):
        ended = away.run(Line("lock inputs --check --json"))
        problems = json.loads(ended.said[ended.said.index("\n{") :])["result"]["inputs_check"]["problems"]
        assert len(problems) == 3 and all("\n  chartbook store remove default" in one["hint"] for one in problems)

    def test_an_audit_says_it_once_and_not_under_every_claim(self, away):
        said = _typed(away, "audit", code=1)
        # once, above the lines of the claims and tables, each of which says it in a few words
        assert said.count(self.LACKS) == 1 and said.count("   the pins do not hold") > 1
        assert said.index(self.LACKS) < said.index("   the pins do not hold")
        assert "\n  chartbook lock inputs --check\n" in said

    def test_a_lineage_names_the_command_that_says_what_to_do(self, away):
        assert _next(_typed(away, "lineage")) == ["chartbook lock inputs --check"]
        assert _next(_typed(away, "lineage --project-dir {here}/study", where="out")) == [f"chartbook lock inputs --check --project-dir {_quoted(away.study)}"]

    def test_a_store_that_is_away_can_be_taken_out(self, away):
        said = _typed(away, "store gc --dry-run", code=1)
        assert "`" not in said and any(one.startswith("chartbook store remove ") for one in _next(said)), said


class TestRecordsThatCannotBeRead:
    @pytest.fixture
    def damaged(self, computer):
        for record in [*computer.default.rglob("snapshot.json"), *computer.team.rglob("snapshot.json")]:
            record.chmod(0o644)
            record.write_text("{not json", encoding="utf-8")
        return computer

    @pytest.mark.parametrize("args", ["ls versions", "store ls", "catalog build"])
    def test_what_to_do_is_said_once(self, damaged, args):
        said = _typed(damaged, args)
        assert said.count("_chartbook") == 7 and said.count("sync") == 1, said

    def test_with_one_of_them_it_is_a_sentence(self, computer):
        record = next((computer.team / "snapshots").rglob("snapshot.json"))  # not one in the trash
        record.chmod(0o644)
        record.write_text("{not json", encoding="utf-8")
        assert _typed(computer, "ls versions").count("Warning: Cannot read the snapshot") == 1


class TestAnotherCatalog:
    """A command that leaves a pipeline out names the catalog, where it is not the one read unasked."""

    @pytest.fixture
    def other(self, computer):
        catalog = computer.here / "more" / "catalog.toml"
        catalog.parent.mkdir(exist_ok=True)
        catalog.write_text((computer.default.parent / "catalog.toml").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        return catalog

    def test_a_pipeline_named_by_its_last_part(self, computer, other):
        assert _next(_typed(computer, "catalog disable lone", code=1)) == ["chartbook catalog disable acme/lone"]
        assert _next(_typed(computer, "catalog disable lone --catalog {here}/more/catalog.toml", code=1)) == [f"chartbook catalog disable acme/lone --catalog {_quoted(other)}"]

    def test_one_id_in_two_projects(self, computer, other):
        from chartbook.hubs import to_leave_out

        assert to_leave_out("acme/lone", other).endswith(f" acme/lone --catalog {_quoted(other)}")

    def test_one_that_is_no_toml_is_named(self, computer):
        (computer.here / "more").mkdir(exist_ok=True)
        (computer.here / "more" / "catalog.toml").write_text("[stores\n", encoding="utf-8")
        said = _typed(computer, "config --catalog {here}/more/catalog.toml", where="out", code=1)
        assert "catalog.toml is not valid TOML: " in said


class TestWhereThereIsNone:
    def test_a_store_with_no_snapshot_says_so_under_its_name(self, computer):
        assert re.search(r"(?m)^course .*\n  No snapshots yet\.$", _typed(computer, "store ls"))

    def test_a_lineage_with_no_snapshot_upstream_counts_none(self, computer):
        said = _typed(computer, "lineage")
        assert "0 snapshots" not in said and re.search(r"No gaps: \d+ snapshots? upstream\.", said)


def test_a_pipeline_that_is_read_and_not_declared_is_added_to_this_project(computer):
    """The warning that nothing records the read, with the command that declares it."""
    assert "To declare it:\n  chartbook add acme/lone\n" in _typed(computer, "path acme/lone:dataframe/few")
    assert f"To declare it:\n  chartbook add acme/lone --project-dir {_quoted(computer.study)}\n" in _typed(computer, "path acme/lone:dataframe/few --project-dir {here}/study", where="out")
