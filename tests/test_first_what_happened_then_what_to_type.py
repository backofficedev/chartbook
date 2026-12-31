"""What two people who share a folder of snapshots ran into: a message says what happened first, then what to type, and what it prints works when it is pasted.

Rosa's ``rainfall`` has a table and two claims, and is in a store that Kim's ``paper`` reads; its note and its LaTeX cite one of the claims.
"""

import json
import os
import re
import stat
import sys

import pytest
from click.testing import CliRunner

from chartbook import assets, config, lock, snapshot
from chartbook.cli import main
from chartbook.errors import AssetNotPinnedError
from chartbook.store import FolderStore
from tests.test_lock_by_kind import _git


def _write(folder, **files):
    for name, text in files.items():
        file = folder / name.replace("__", "/").replace("_dot_", ".")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8", newline="\n")


def _claims(*names):
    return "".join(f'\n[claims.{name}]\nname = "{name}"\nbody = "It was [657](#rain_mm) mm."\ndata = {{ rain_mm = {{ value = 657, unit = "mm" }} }}\n' for name in names)


def _committed(folder, said="Work"):
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "-m", said)
    return _git(folder, "rev-parse", "HEAD").strip()


def _typed(*words):
    return CliRunner().invoke(main, list(words))


@pytest.fixture
def two(tmp_path, monkeypatch):
    """Rosa's rainfall with a snapshot, a soil that does not change, and Kim's paper, pinned to both and committed."""
    work = tmp_path.resolve()
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    rain, soil, paper = (work / name for name in ("rainfall", "soil", "paper"))
    for folder, claims in ((rain, _claims("north_year", "south_year")), (soil, _claims("depth"))):
        _write(folder, chartbook_dot_toml=f'[project]\nid = "{folder.name}"\n\n[dataframes.rain]\npath = "rain.csv"\n{claims}', rain_dot_csv="a,b\n1,2\n")
    _write(
        paper,
        chartbook_dot_toml=(
            '[project]\nid = "kim/paper"\ntex_files = ["paper.tex"]\n\n[scripts]\nbuild = \'\'\'"' + sys.executable + '" -m chartbook.cli export tex values.tex\'\'\'\n\n'
            '[notes.summary]\nname = "Summary"\npath = "notes/summary.md"\n\n[dependencies]\nrainfall = {}\nsoil = {}\n'
        ),
        notes__summary_dot_md="# Rain\n\nIt had [657](cb:rainfall:claim/north_year#rain_mm) mm.\nAnd [657](cb:soil:claim/depth#rain_mm) mm.\n",
        paper_dot_tex="\\input{values.tex}\nIt had \\cbcheck{657}{rainfall:claim/north_year\\#rain_mm} mm.\nAnd \\cbcheck{657}{soil:claim/depth\\#rain_mm} mm.\n",
        _dot_gitignore="values.tex\n",
    )
    for folder in (rain, soil, paper):
        _git(folder, "init", "--quiet", "-b", "main")
        _committed(folder)
    for folder in (rain, soil):
        snapshot.make(folder, store=FolderStore(work / "store"))
    lock.pin(paper)
    _committed(paper, "Pinned")
    monkeypatch.chdir(paper)
    return rain, soil, paper


def _again(folder, text, new):
    """A newer snapshot of a pipeline, with its manifest changed."""
    file = folder / "chartbook.toml"
    file.write_text(file.read_text(encoding="utf-8").replace(text, new), encoding="utf-8", newline="\n")
    commit = _committed(folder, "Newer")
    snapshot.make(folder, store=FolderStore(folder.parent / "store"))
    return commit


def _pins(paper):
    return {entry["id"]: entry["location"]["commit"] for entry in lock.read_lock(paper).dependencies}


# --- A folder that is half synced ---------------------------------------------


def _half_synced(folder):
    for file in (folder.parent / "store").rglob("*"):
        if file.is_file() and file.read_bytes() == b"a,b\n1,2\n":
            os.chmod(file, stat.S_IWRITE | stat.S_IREAD)  # the store's files are read-only, and Windows removes none that is
            file.unlink()


def test_what_a_sync_has_not_brought_yet_is_not_lost_and_every_command_says_it_alike(two):
    rain, soil, paper = two
    commit = _pins(paper)["rainfall"][:7]
    _write(paper, chartbook_dot_toml=(paper / "chartbook.toml").read_text(encoding="utf-8").replace("soil = {}\n", ""))
    _half_synced(rain)
    wait = (
        "  The snapshot is there. If the store is shared, its sync may not be done: wait for it, and try again.\n"
        f"  If it never comes, its owner makes the snapshot again, in its folder at {commit}:\n    chartbook snapshot\n"
    )
    for words in (["run"], ["lock", "inputs"], ["lock", "inputs", "--check"]):
        result = _typed(*words)
        assert result.exit_code == 1 and wait in result.output and "lost" not in result.output, (words, result.output)
        assert result.output.count("its sync may not be done") == 1, result.output


# --- An update to a snapshot that lacks what is cited -------------------------


def test_an_update_leaves_the_pin_whose_newest_snapshot_lacks_what_is_cited_and_moves_the_others(two):
    rain, soil, paper = two
    before = _pins(paper)
    newest = _again(rain, "north_year", "northern_year")
    moved = _again(soil, "657", "658")
    result = _typed("lock", "inputs", "--update")
    assert result.exit_code == 1 and "Error: 1 pin was not moved." in result.output, result.output
    assert (
        f"rainfall: not moved: its newest snapshot, at {newest[:7]}, no longer has what this project uses; " in result.output
        and "  claim/north_year: notes/summary.md:3, paper.tex:2\n  Take it out of these lines, or use something else there. Then:\n"
        "    chartbook lock inputs --update rainfall\n" in result.output
    ), result.output
    assert _pins(paper) == {"rainfall": before["rainfall"], "soil": moved}

    # The lines changed, it moves
    for name in ("notes/summary.md", "paper.tex"):
        file = paper / name
        file.write_text(file.read_text(encoding="utf-8").replace("north_year", "south_year"), encoding="utf-8", newline="\n")
    result = _typed("lock", "inputs", "--update", "rainfall")
    assert result.exit_code == 0 and _pins(paper)["rainfall"] == newest, result.output


def test_a_program_is_told_which_pin_was_left(two):
    rain, _, _ = two
    _again(rain, "north_year", "northern_year")
    result = _typed("lock", "inputs", "--update", "--json")
    answer = json.loads(result.stdout)
    assert result.exit_code == 1 and '"status": "still_used"' in result.stdout and answer["ok"] is False, result.output


def _moved_all_the_same(paper):
    """The pin moved with the citation taken out, and the citation put back: as after an update by an older ChartBook."""
    for name in ("notes/summary.md", "paper.tex"):
        file = paper / name
        file.write_text("".join(line for line in file.read_text(encoding="utf-8").splitlines(True) if "north_year" not in line), encoding="utf-8", newline="\n")
    assert _typed("lock", "inputs", "--update", "rainfall").exit_code == 0
    _git(paper, "checkout", "notes", "paper.tex")


def _refused(paper):
    with pytest.raises(AssetNotPinnedError) as refused:
        assets.path("rainfall:claim/north_year", project_dir=paper)
    return str(refused.value)


def test_a_pin_that_moved_already_is_told_gits_way_back_and_not_to_update(two):
    rain, _, paper = two
    before = _pins(paper)["rainfall"]
    _again(rain, "north_year", "northern_year")
    _moved_all_the_same(paper)
    said = _refused(paper)
    assert "Did you mean 'northern_year'?" in said and "--update" not in said
    assert "Its newest snapshot does not have it. The one your last commit pinned does. To go back to that:\n  git " in said, said
    assert said.endswith("checkout chartbook.lock")
    _git(paper, "checkout", "chartbook.lock")
    assert _pins(paper)["rainfall"] == before and assets.path("soil:dataframe/rain", project_dir=paper)


def test_the_way_back_where_the_moved_pin_was_committed_is_a_line_that_names_the_commit(two):
    rain, _, paper = two
    before = _pins(paper)["rainfall"]
    _again(rain, "north_year", "northern_year")
    _moved_all_the_same(paper)
    _committed(paper, "Moved")
    said = _typed("run", "--check").output
    line = f'  rainfall = {{ commit = "{before[:7]}" }}'
    assert re.search(rf'(?m)^  "?rainfall"? = {{ commit = "{before[:7]}" }}$', said), said
    file = paper / "chartbook.toml"
    file.write_text(file.read_text(encoding="utf-8").replace("rainfall = {}", line.strip()), encoding="utf-8", newline="\n")
    result = _typed("lock", "inputs", "--update", "rainfall")
    assert result.exit_code == 0 and _pins(paper)["rainfall"] == before, result.output


def test_an_update_is_advised_where_the_newest_snapshot_has_it(two):
    rain, _, paper = two
    _again(rain, "[claims.south_year]", "[claims.wet_year]")
    with pytest.raises(AssetNotPinnedError) as refused:
        assets.path("rainfall:claim/wet_year", project_dir=paper)
    assert "Its newest snapshot has it. To move the pin there:\n  chartbook lock inputs --update rainfall" in str(refused.value)


def test_an_add_of_what_is_declared_at_a_commit_gives_the_line_to_write(two):
    _, _, paper = two
    result = _typed("add", "rainfall", "--commit", "abc1234")
    assert result.exit_code == 1 and re.search(r'so:\n  "?rainfall"? = { commit = "abc1234" }\nThen:\n  chartbook lock inputs --update rainfall\n', result.output), result.output


# --- A name mistyped ----------------------------------------------------------


@pytest.mark.parametrize("options", [[], ["--as", "wet"], ["--commit", "abc1234"]])
def test_a_mistyped_pipeline_is_answered_with_the_command(two, options):
    result = _typed("add", "rainfal", *options)
    command = " ".join(["chartbook add rainfall", *options])
    assert result.exit_code == 1 and result.output == f"Error: No pipeline is named rainfal.\nDid you mean rainfall?\n  {command}\n"


def test_the_stores_are_listed_only_where_nothing_is_alike(two):
    result = _typed("add", "zebra")
    assert result.exit_code == 1 and "No pipeline is named zebra." in result.output and "Your stores have: rainfall, soil\n" in result.output
    assert "Did you mean" not in result.output and result.output.endswith("add that one first:\n  chartbook store add NAME FOLDER\n")


@pytest.mark.parametrize("written, meant, said", [
    ("rainfall:claim/north_year", "rainfall:claim/north_yaer", "Did you mean 'north_year'?"),
    ("rainfall:claim/north_year", "rainfall:claim/zzz", "Its claims: north_year, south_year."),
    ("rainfall:claim/north_year", "rainfal:claim/north_year", "Did you mean 'rainfall'?"),
    ("rainfall:claim/north_year", "zzz:claim/north_year", "Declared there: rainfall, soil."),
    ("rainfall:claim/north_year", "rainfall:clam/north_year", "Did you mean 'claim'?"),
    ("rainfall:claim/north_year#rain_mm", "rainfall:dataframe/rian", "Did you mean 'rain'?"),
])
def test_a_mistyped_name_in_a_note_gets_the_nearest_one_or_the_list(two, written, meant, said):
    _, _, paper = two
    file = paper / "notes" / "summary.md"
    file.write_text(file.read_text(encoding="utf-8").replace(written, meant), encoding="utf-8", newline="\n")
    result = _typed("run", "--check")
    line = next(line for line in result.output.splitlines() if line.startswith("notes/summary.md:3:"))
    assert result.exit_code == 1 and said in line and "--update" not in result.output, result.output


def test_a_mistyped_dependency_in_the_paper_is_no_advice_to_add_it(two):
    _, _, paper = two
    file = paper / "paper.tex"
    file.write_text(file.read_text(encoding="utf-8").replace("{rainfall:", "{rainfal:"), encoding="utf-8", newline="\n")
    result = _typed("run", "--check")
    assert result.exit_code == 1 and "Did you mean 'rainfall'?" in result.output and "chartbook add" not in result.output, result.output


# --- A paper that cites projects it does not declare --------------------------


@pytest.fixture
def undeclared(two):
    _, _, paper = two
    file = paper / "chartbook.toml"
    file.write_text(file.read_text(encoding="utf-8").replace("rainfall = {}\nsoil = {}\n", ""), encoding="utf-8", newline="\n")
    (paper / "chartbook.lock").unlink()
    return paper


def test_a_paper_that_cites_two_undeclared_projects_is_told_once(undeclared, capfd):
    result = _typed("run")
    said = capfd.readouterr()
    everything = (result.output + said.out + said.err).replace("\r\n", "\n")  # the build is a program of its own, which ends its lines as Windows does
    assert result.exit_code == 1 and "refuses this read" not in everything
    assert everything.count("the paper cites 2 pipelines that chartbook.toml does not declare") == 1, everything
    assert "To declare them:\n  chartbook add rainfall\n  chartbook add soil\n" in everything
    assert "is not declared in chartbook.toml: its newest snapshot" not in everything


def test_one_question_declares_both(undeclared, monkeypatch):
    monkeypatch.setattr("chartbook.cli._can_ask", lambda: True)
    result = CliRunner().invoke(main, ["run"], input="y\n")
    assert result.output.count("[Y/n]") == 1 and "Add them to [dependencies] and build again? [Y/n]" in result.output, result.output
    assert result.exit_code == 0 and set(_pins(undeclared)) == {"rainfall", "soil"}, result.output


# --- A store that is away, and one that may only be read ----------------------


@pytest.fixture
def shared(two, tmp_path, monkeypatch):
    """Rosa's store in Kim's catalog as ``lab``, read-only, beside one of Kim's own."""
    rain, _, paper = two
    work = tmp_path.resolve()
    monkeypatch.delenv(config.STORE_ENV_VAR)
    for folder in ("own", "home"):
        (work / folder).mkdir()
    monkeypatch.setattr(config, "get_global_config_dir", lambda: work / "home")
    own, lab = (work / "own").as_posix(), (work / "store").as_posix()
    _write(work / "home", catalog_dot_toml=(
        f'[project]\nname = "Catalog"\n\n[stores.default]\nurl = "{own}"\n\n[stores.lab]\nurl = "{lab}"\nread_only = true\n'
    ))
    return rain, paper, work / "store"


def test_the_owner_is_sent_the_line_to_type_once_for_each_snapshot(shared):
    rain, paper, _ = shared
    pins = _pins(paper)
    asked = "Ask the owner to keep rainfall at {0}. In a clone of it:\n  git tag paper-{0} {0}\n"
    first = _typed("lock", "inputs").output
    assert asked.format(pins["rainfall"][:7]) in first, first
    assert "Ask the owner" not in _typed("lock", "inputs").output + _typed("run").output
    newest = _again(rain, "[claims.south_year]", "[claims.wet_year]")
    moved = _typed("lock", "inputs", "--update").output
    assert asked.format(newest[:7]) in moved and pins["rainfall"][:7] not in moved.partition("Note:")[2] and "keep soil" not in moved, moved
    _git(rain, "tag", f"paper-{newest[:7]}", newest[:7])  # what it prints is a command git takes


def test_a_store_that_is_away_is_the_first_thing_said_and_the_only_one(shared):
    _, paper, store = shared
    store.rename(store.with_name("elsewhere"))
    for words in (["run"], ["lock", "inputs"]):
        result = _typed(*words)
        said = [line for line in result.output.splitlines() if not line.startswith("Warning:")]
        assert result.exit_code == 1 and said[0].startswith("Error: kim/paper cannot be ") and "the store lab cannot be reached, and may have " in said[0], result.output
        assert said[1:] == [
            "Once it can be reached (a drive to mount, a sync to start):", f"  chartbook {' '.join(words)}",
            "If lab is gone for good, take it out of your catalog, and then type that:", "  chartbook store remove lab",
        ], result.output
    for words in (["lock", "inputs", "--check"], ["lock", "inputs", "--update"], ["store", "verify"], ["ls", "stores"], ["add", "rainfal"]):
        said = _typed(*words).output
        assert "cannot be reached" in said and not re.search("unreachable|could not be reached|not there now|git checkout", said), (words, said)
