"""A review counts only while what its reader saw is what is shown: the printed table, the units, the title, and the numbers themselves.

Four things could change under a review that went on saying ✓: the file a
table is printed from, where its data is in another; the unit of a
dependency's data; the title of a claim or a table; and every number of an
asset of which only the definition was reviewed, which a site called
"Reviewed".
"""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

import polars as pl
import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import audit, config, indexdiff, reviewed, reviews, shown, snapshot, tomlfile
from chartbook.cli import main
from chartbook.index import build_index
from chartbook.manifest import load_manifest
from chartbook.store import default_store
from tests.fixtures import use_site

UP, DOWN = "acme/rates", "acme/paper"
TEX = "\\begin{tabular}{lr}\nmodel & rmse \\\\\nar1 & 4.26 \\\\\n\\end{tabular}\n"
PRINTED_CHANGED = "its printed table changed since, and its data did not"
PREVIEW_CHANGED = "its preview changed since, and its data did not"


def _manifest() -> dict:
    return {
        "project": {"id": UP, "name": "Rates", "description": "Rates.", "readme": "README.md", "lock_outputs": False},
        "dataframes": {"yields": {
            "name": "Yields", "path": "./_data/yields.parquet", "date_col": "date", "docs": "The yields.",
            "series": {"ten_year": {"name": "The 10-year", "unit": "pct"}},
        }},
        "tables": {"fit": {
            "name": "How well it fits", "description": "By model.", "path": "./tables/fit.tex", "preview_path": "./tables/fit.txt",
            "data_path": "./tables/fit.csv", "key_col": "model", "units": {"rmse": "bps"},
        }},
        "claims": {"peak": {"name": "Yields rose", "description": "At the end of the year.", "body": "It ended at [4.26%](#ten_year).", "data_path": "./claims/peak.toml"}},
    }


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _declare(folder: Path, manifest: dict) -> None:
    _write(folder / "chartbook.toml", tomli_w.dumps(manifest))


def _commit(folder: Path, new: bool = False) -> None:
    for words in ([["init", "-q"]] if new else []) + [["add", "-A"], ["commit", "-qm", "Work", "--allow-empty"]]:
        subprocess.run(["git", "-c", "user.name=Ann", "-c", "user.email=ann@example.com", *words], cwd=folder, check=True, capture_output=True)


def _run(folder: Path, *typed: str, code: int = 0) -> str:
    ran = CliRunner().invoke(main, [*typed, "--project-dir", str(folder)], catch_exceptions=False)
    assert ran.exit_code == code, ran.output
    return ran.output


def _review(folder: Path, asset: str, scope: str = "value") -> str:
    return _run(folder, "review", "add", asset, "--scope", scope, "--verdict", "approved", "--set", "reviewer=ann")


def _of(folder: Path, asset: str) -> list:
    """The records of the reviews of *asset* in the index of *folder*, a project or a catalog."""
    return [r for r in build_index(load_manifest(folder))["records"] if r["kind"] == "Review" and r["asset"] == asset]


def _one(folder: Path, asset: str) -> tuple:
    (found,) = _of(folder, asset)
    return found["current"], found.get("why")


def _as_recorded_before(folder: Path) -> None:
    """The review files as ChartBook 0.9.1 wrote them."""
    for file in (folder / "reviews").glob("*.toml"):
        held = []
        for review in tomlfile.read(file)["review"]:
            cited = {name: typed for name, typed in review.get(reviewed.SHOWN, {}).items() if shown.is_a_number(name)}
            left_out = (reviewed.SHOWN, reviewed.TITLE, *((reviewed.DEFINITION,) if review["scope"] == "value" else ()))
            held.append({**{k: v for k, v in review.items() if k not in left_out}, **({reviewed.TEXT: cited} if cited and "claim/" in review["asset"] else {})})
        _write(file, tomli_w.dumps({"review": held}))


@pytest.fixture
def up(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    folder = tmp_path / "up"
    _declare(folder, _manifest())
    for name, text in {
        "README.md": "# Rates\n", "tables/fit.tex": TEX, "tables/fit.txt": "ar1 4.26\n", "tables/fit.csv": "model,rmse\nar1,4.26\n",
        "claims/peak.toml": '[ten_year]\nvalue = 4.26\nunit = "pct"\n',
    }.items():
        _write(folder / name, text)
    (folder / "_data").mkdir()
    pl.DataFrame({"date": ["2025-12-31"], "ten_year": [4.26]}).with_columns(pl.col("date").str.to_date()).write_parquet(folder / "_data" / "yields.parquet")
    _commit(folder, new=True)
    return folder


def _changed(folder: Path, change) -> None:
    manifest = _manifest()
    change(manifest)
    _declare(folder, manifest)
    _commit(folder)


# The printed file of a table ---------------------------------------------------------------------------


def test_a_printed_table_with_another_number_puts_its_review_out_of_date(up):
    """The .tex said 9.99 where the data says 4.26, and the audit said that the numbers are reviewed."""
    assert "It covers what its page shows too: its printed table and its preview.\n" in _review(up, "table/fit")
    (entry,) = tomlfile.read(up / "reviews" / "fit.toml")["review"]
    assert entry[reviewed.SHOWN][shown.PRINTED].startswith("sha256:")
    assert _one(up, f"{UP}:table/fit") == (True, None)

    _write(up / "tables/fit.tex", TEX.replace("4.26", "9.99"))
    assert _one(up, f"{UP}:table/fit") == (False, PRINTED_CHANGED)
    for typed in (["audit"], ["review", "ls"]):
        assert f"the review of its numbers is out of date: {PRINTED_CHANGED}" in _run(up, *typed)
    (held,) = json.loads(_run(up, "audit", "table/fit", "--json"))["result"]["assets"][0]["own_reviews"]["stale_value"]
    assert (held["why"], held["shown"], held["hashed_before"]) == (PRINTED_CHANGED, entry[reviewed.SHOWN], None)
    # Reviewed as it is now, it holds; and printed as it was, the first review holds again
    _write(up / "tables/fit.tex", TEX)
    assert _one(up, f"{UP}:table/fit") == (True, None)


def test_a_printed_table_drawn_again_is_the_same(up):
    """Its bytes are what count, with the line endings of any system."""
    _review(up, "table/fit")
    (up / "tables/fit.tex").unlink()
    _write(up / "tables/fit.tex", TEX)
    assert _one(up, f"{UP}:table/fit") == (True, None)
    (up / "tables/fit.tex").write_bytes(TEX.replace("\n", "\r\n").encode())
    assert _one(up, f"{UP}:table/fit") == (True, None)
    (up / "tables/fit.txt").write_bytes(b"ar1 4.26\r\n")
    assert _one(up, f"{UP}:table/fit") == (True, None)


def test_a_preview_with_another_number_puts_the_review_out_of_date(up):
    """A page shows the preview in place of the .tex, and said "Reviewed" above a number that nobody had seen."""
    assert "It covers what its page shows too: its printed table and its preview.\n" in _review(up, "table/fit")
    (entry,) = tomlfile.read(up / "reviews" / "fit.toml")["review"]
    _write(up / "tables/fit.txt", "ar1 7.77\n")
    assert _one(up, f"{UP}:table/fit") == (False, PREVIEW_CHANGED)
    assert f"the review of its numbers is out of date: {PREVIEW_CHANGED}" in _run(up, "audit")
    (held,) = json.loads(_run(up, "audit", "table/fit", "--json"))["result"]["assets"][0]["own_reviews"]["stale_value"]
    assert held["shown"] == entry[reviewed.SHOWN]
    _write(up / "tables/fit.tex", TEX.replace("4.26", "9.99"))
    assert _one(up, f"{UP}:table/fit") == (False, "its printed table and its preview changed since, and its data did not")


@pytest.mark.parametrize("table", [
    {"path": "./tables/fit.csv", "key_col": "model"}, {"path": "./tables/fit.tex"},
], ids=["its own data", "only shown"])
def test_a_preview_is_reviewed_whatever_the_table_is_made_of(up, table):
    plain = {"name": "Fit", **table}
    _changed(up, lambda manifest: manifest["tables"].update(fit=plain))
    _review(up, "table/fit")
    # One that it has only since is one that nobody reviewed
    _changed(up, lambda manifest: manifest["tables"].update(fit={**plain, "preview_path": "./tables/fit.txt"}))
    current, why = _one(up, f"{UP}:table/fit")
    assert not current and why == "it has a preview since, which nobody reviewed"
    _review(up, "table/fit")
    assert _of(up, f"{UP}:table/fit")[-1]["current"]
    _write(up / "tables/fit.txt", "ar1 7.77\n")
    assert [r["why"] for r in _of(up, f"{UP}:table/fit")][-1] == PREVIEW_CHANGED


def test_a_review_of_a_printed_table_recorded_before_0_9_2_is_recorded_again(up):
    """Nothing says which printed table its reviewer saw. The line that the audit gives records it, and is enough."""
    _review(up, "table/fit")
    _review(up, "table/fit", "definition")
    _review(up, "claim/peak")
    _as_recorded_before(up)
    (now,) = [r for r in _of(up, f"{UP}:table/fit") if not r["current"]]
    assert (now["scope"], now["hashed_before"]) == ("value", "0.9.2") and now["why"].startswith(reviews.NO_SHOWN_RECORDED)
    assert _one(up, f"{UP}:claim/peak") == (True, None)  # a claim is printed in no file of its own
    said = _run(up, "audit")
    assert "1 review was recorded before 0.9.2, which keeps with a review what a page shows beside the numbers" in said, said
    (line,) = [line.strip() for line in said.splitlines() if line.startswith("  chartbook review add ")]
    typed = shlex.split(line)[1:]
    assert CliRunner().invoke(main, typed, catch_exceptions=False).exit_code == 0
    assert "out of date" not in _run(up, "audit")


def test_a_review_waits_for_a_printed_table_that_is_not_built(up):
    """Neither held nor out of date; and none can be given of a table nobody can see."""
    _review(up, "table/fit")
    (up / "tables/fit.tex").unlink()
    (now,) = _of(up, f"{UP}:table/fit")
    assert (now["status"], now["why"]) == ("unbuilt", "it cannot be checked until tables/fit.tex is built")
    assert "tables/fit.tex" in _run(up, "review", "add", "table/fit", "--verdict", "approved", "--set", "reviewer=wei", code=1)


@pytest.mark.parametrize(("gone", "named"), [
    (["fit.tex"], "tables/fit.tex is"), (["fit.txt"], "tables/fit.txt is"), (["fit.tex", "fit.txt"], "tables/fit.tex and tables/fit.txt are"),
])
def test_a_fresh_clone_says_who_reviewed_a_table_that_is_not_built_there(up, tmp_path, gone, named):
    """Git keeps the data and not what is drawn of it: the audit said "not reviewed", and the policy "found 0"."""
    _changed(up, lambda manifest: manifest.update(policy={"reviews": [{"kinds": ["table"], "scope": "value"}]}))
    _review(up, "table/fit")
    for name in gone:
        (up / "tables" / name).unlink()
    why = f"cannot be checked until {named} built"
    for typed in (["audit"], ["review", "ls"]):
        (line,) = [one for one in _run(up, *typed, code=typed == ["audit"]).splitlines() if "table/fit  " in one]
        assert f"the review by ann (approved) {why}" in line, line
    for typed in (["audit"], ["run", "--check"]):
        assert f"found 0. The review by ann (approved) {why}." in _run(up, *typed, code=1)
    (held,) = json.loads(_run(up, "review", "ls", "--json"))["result"]["assets"][[a["id"] for a in json.loads(_run(up, "review", "ls", "--json"))["result"]["assets"]].index(f"{UP}:table/fit")]["unbuilt"]
    assert held["why"] == f"it {why}"


@pytest.mark.parametrize(("change", "why"), [
    (lambda up: _changed(up, lambda m: m["tables"]["fit"].update(name="How badly it fits")), "its title changed since: it said “well” and says “badly”"),
    (lambda up: _write(up / "tables/fit.tex", "other"), PRINTED_CHANGED),
    (lambda up: _write(up / "tables/fit.csv", "model,rmse\nar1,9.99\n"), "its numbers changed since: ar1/rmse was 4.26 bps and is 9.99 bps"),
    (lambda up: _changed(up, lambda m: m["tables"]["fit"].update(units={"rmse": "pct"})), "changed since"),
], ids=["title", "printed", "numbers", "units"])
def test_a_rule_of_the_policy_says_why_a_review_does_not_count(up, change, why):
    """`run --check` said "found 0", as where nobody had reviewed it."""
    ruled = {"reviews": [{"kinds": ["table"], "scope": "value"}]}

    _changed(up, lambda manifest: manifest.update(policy=ruled))
    _review(up, "table/fit")
    change(up)
    said = tomlfile.read(up / "chartbook.toml")
    _declare(up, {**said, "policy": ruled})
    (line,) = [one for one in _run(up, "run", "--check", code=1).splitlines() if "requires" in one]
    assert "found 0. The review by ann (approved) is out of date: " in line and why in line, line
    # An approval that its reviewer has taken back since is not the one to look at again
    _run(up, "review", "add", "table/fit", "--verdict", "rejected", "--set", "reviewer=ann")
    (line,) = [one for one in _run(up, "run", "--check", code=1).splitlines() if "requires" in one]
    assert "found 0" in line and "out of date" not in line, line


def test_a_table_that_is_its_own_data_or_only_shown_names_no_printed_file(up):
    def change(manifest):
        manifest["tables"] = {
            "data": {"name": "Data", "path": "./tables/fit.csv", "key_col": "model"},
            "shown": {"name": "Shown", "path": "./tables/fit.tex"},
        }

    _changed(up, change)
    assert "printed" not in _review(up, "table/data")
    _review(up, "table/shown")
    _as_recorded_before(up)
    assert [_one(up, f"{UP}:table/{name}") for name in ("data", "shown")] == [(True, None)] * 2
    _write(up / "tables/fit.tex", TEX.replace("4.26", "9.99"))  # the hash of its data is this file's
    assert _one(up, f"{UP}:table/shown")[0] is False


@pytest.mark.parametrize("recorded", ["now", "before 0.9.2"])
def test_a_catalog_says_the_same_of_a_printed_table(up, tmp_path, recorded):
    _review(up, "table/fit")
    if recorded != "now":
        _as_recorded_before(up)
    _write(tmp_path / "catalog" / "catalog.toml", '[project]\nname = "C"\n[stores]\nmine = ' + json.dumps(str(tmp_path / "store")) + "\n")
    _commit(up)
    _run(up, "snapshot", "--as-is", "--no-gc-reminder")
    current, why = _one(tmp_path / "catalog", f"{UP}:table/fit")
    assert current is (recorded == "now") and (current or why.startswith(reviews.NO_SHOWN_RECORDED))
    _write(up / "tables/fit.tex", TEX.replace("4.26", "9.99"))
    _commit(up)
    _run(up, "snapshot", "--as-is", "--no-gc-reminder")
    current, why = _one(tmp_path / "catalog", f"{UP}:table/fit")
    assert current is False and (why == PRINTED_CHANGED or recorded != "now")
    page = CliRunner().invoke(main, ["get-docs", f"{UP}:table/fit", "--catalog", str(tmp_path / "catalog" / "catalog.toml")], catch_exceptions=False).output
    assert "out of date" in page and (PRINTED_CHANGED in page or recorded != "now"), page


def _older_and_newer(up: Path, asset: str, scope: str = "value", who: str = "ann") -> None:
    """A review recorded before 0.9.2, and one recorded since of the same thing."""
    _review(up, asset, scope)
    _as_recorded_before(up)
    _run(up, "review", "add", asset, "--scope", scope, "--verdict", "approved", "--set", f"reviewer={who}", "--set", "reviewed_at=2099-01-01T00:00:00Z")


def test_the_later_review_says_what_changed_and_not_the_one_from_before_0_9_2(up, tmp_path):
    """The audit gave the line that records the old one again, which would have approved another printed table unseen."""
    _older_and_newer(up, "table/fit")
    assert "out of date" not in _run(up, "audit")
    _write(up / "tables/fit.tex", TEX.replace("4.26", "9.99"))
    assert [(r["current"], r["why"]) for r in _of(up, f"{UP}:table/fit")] == [(False, PRINTED_CHANGED)] * 2
    said = _run(up, "audit")
    assert PRINTED_CHANGED in said and "chartbook review add" not in said, said


@pytest.mark.parametrize("scope", ["value", "definition"])
def test_an_older_review_with_no_title_does_not_count_in_place_of_a_later_one_with_it(up, tmp_path, scope):
    """Recorded again to be of the title too, the review was out of date when that changed, and the older one beside it went on counting."""
    _older_and_newer(up, "claim/peak", scope)
    _write(tmp_path / "catalog" / "catalog.toml", '[project]\nname = "C"\n[stores]\nmine = ' + json.dumps(str(tmp_path / "store")) + "\n")
    _changed(up, lambda manifest: manifest["claims"]["peak"].update(name="Yields fell"))
    _run(up, "snapshot", "--as-is", "--no-gc-reminder")
    for folder in (up, tmp_path / "catalog"):
        assert [(r["current"], r["why"]) for r in _of(folder, f"{UP}:claim/peak")] == [(False, "its title changed since: it said “rose” and says “fell”")] * 2
    page = CliRunner().invoke(main, ["get-docs", f"{UP}:claim/peak", "--catalog", str(tmp_path / "catalog" / "catalog.toml")], catch_exceptions=False).output
    assert page.count("its title changed since") == 2, page


def test_another_persons_older_review_is_theirs(up):
    """Ann's says nothing of the title and counts, as it did; what Bob saw is his to say."""
    _older_and_newer(up, "claim/peak", who="bob")
    _changed(up, lambda manifest: manifest["claims"]["peak"].update(name="Yields fell"))
    assert [r["current"] for r in _of(up, f"{UP}:claim/peak")] == [True, False]


def test_numbers_that_are_back_are_those_an_older_review_is_of(up):
    """The later review is of other numbers: it says nothing against the older one once the old numbers are back."""
    _review(up, "claim/peak")
    _as_recorded_before(up)
    was = (up / "claims/peak.toml").read_text(encoding="utf-8")
    _write(up / "claims/peak.toml", was.replace("4.26", "4.31"))
    _review(up, "claim/peak")
    assert [r["current"] for r in _of(up, f"{UP}:claim/peak")] == [False, True]
    _write(up / "claims/peak.toml", was)
    assert [r["current"] for r in _of(up, f"{UP}:claim/peak")] == [True, False]


# A dependency's ----------------------------------------------------------------------------------------


def _depends(tmp_path: Path, up: Path, how: str, adopts: bool) -> Path:
    """A project that pins *up*, by its ID, by its folder or by its repository."""
    folder = tmp_path / "down"
    said = {"by its ID": {}, "by a path": {"path": "../up"}, "by git": {"git": str(up)}}[how]
    _declare(folder, {
        "project": {"id": DOWN, "name": "Paper", "description": "A paper.", "readme": "README.md", "lock_outputs": False},
        "dependencies": {UP: said},
        "claims": {"end": {"name": "It ended high", "body": "It ended at [4.26%](#x).", "data": {"x": {"value": 4.26, "unit": "pct"}},
                           "depends_on": [f"{UP}:dataframe/yields", f"{UP}:table/fit", f"{UP}:claim/peak"]}},
        **({"policy": {"dependencies": {"reviews": "adopt"}}} if adopts else {}),
    })
    _write(folder / "README.md", "# Paper\n")
    _commit(folder, new=True)
    return folder


def _pinned_again(folder: Path, up: Path) -> None:
    _commit(up)
    _run(up, "snapshot", "--as-is", "--no-gc-reminder")
    _run(folder, "lock", "inputs", *(["--update"] if (folder / "chartbook.lock").exists() else []))


def _upstream(folder: Path, asset: str, code: int = 0) -> dict:
    (claim,) = json.loads(_run(folder, "audit", "--json", code=code))["result"]["assets"]
    (found,) = [one for one in claim["cone"] if one["id"] == asset]
    return {key: [review["why"] for review in found[key]] for key in ("current_value", "stale_value", "unbuilt")}


CRLF = TEX.replace("\n", "\r\n").encode()


@pytest.mark.parametrize("how", ["by its ID", "by a path", "by git"])
@pytest.mark.parametrize("adopts", [True, False], ids=["its owner's", "one's own"])
def test_the_line_endings_of_a_dependencys_printed_table_say_nothing(up, tmp_path, how, adopts):
    """A script on Windows writes CRLF. A pin names the file by its bytes and a review by its text, and the two were compared."""
    down = _depends(tmp_path, up, how, adopts)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=up, check=True)
    (up / "tables/fit.tex").write_bytes(CRLF)
    if adopts:
        _review(up, "table/fit")
    _pinned_again(down, up)
    if not adopts:
        _review(down, f"{UP}:table/fit")
        (entry,) = tomlfile.read(next((down / "reviews").glob("*.toml")))["review"]
        (theirs,) = [r for r in build_index(load_manifest(up))["records"] if r["id"] == f"{UP}:table/fit"]
        assert entry[reviewed.SHOWN] == theirs["shown"]
    holds = {"current_value": [None], "stale_value": [], "unbuilt": []}
    assert _upstream(down, f"{UP}:table/fit") == holds
    _write(tmp_path / "catalog" / "catalog.toml", '[project]\nname = "C"\n[stores]\nmine = ' + json.dumps(str(tmp_path / "store")) + "\n")
    _commit(down)
    _run(down, "snapshot", "--as-is", "--no-gc-reminder")

    def everywhere() -> set:
        return {(r["current"], r.get("why")) for folder in (down, tmp_path / "catalog") for r in _of(folder, f"{UP}:table/fit")}

    assert everywhere() == {(True, None)}
    _write(up / "tables/fit.tex", TEX)
    _pinned_again(down, up)
    assert _upstream(down, f"{UP}:table/fit") == holds and everywhere() == {(True, None)}
    (up / "tables/fit.tex").write_bytes(CRLF.replace(b"4.26", b"9.99"))
    _pinned_again(down, up)
    assert _upstream(down, f"{UP}:table/fit")["stale_value"] == [PRINTED_CHANGED]


def test_a_pinned_table_nobody_can_read_is_not_said_to_have_changed(up, tmp_path, monkeypatch):
    """With the bytes alone, and those of another line ending, nobody can say whether the text is the one reviewed."""
    down = _depends(tmp_path, up, "by its ID", False)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=up, check=True)
    (up / "tables/fit.tex").write_bytes(CRLF)
    _pinned_again(down, up)
    _review(down, f"{UP}:table/fit")
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another"))
    found = _upstream(down, f"{UP}:table/fit", code=1)
    assert not found["current_value"] and not found["stale_value"]
    assert found["unbuilt"] == ["it cannot be checked: its printed table in the version that chartbook.lock pins is not on this computer (`chartbook lock inputs` brings it)"], found
    said = _run(down, "review", "add", f"{UP}:table/fit", "--verdict", "approved", "--set", "reviewer=wei", code=1)
    assert "chartbook lock inputs" in said, said


@pytest.mark.parametrize("adopts", [True, False], ids=["its owner's", "one's own"])
@pytest.mark.parametrize("how", ["by its ID", "by git"])
def test_a_dependencys_preview_is_reviewed_too(up, tmp_path, how, adopts):
    down = _depends(tmp_path, up, how, adopts)
    if adopts:
        _review(up, "table/fit")
    _pinned_again(down, up)
    if not adopts:
        _review(down, f"{UP}:table/fit")
    assert _upstream(down, f"{UP}:table/fit")["current_value"] == [None]
    _write(up / "tables/fit.txt", "ar1 7.77\n")
    _pinned_again(down, up)
    assert _upstream(down, f"{UP}:table/fit")["stale_value"] == [PREVIEW_CHANGED]


def test_a_pin_that_does_not_name_what_is_shown_is_asked_of_the_version_it_is(up, tmp_path, monkeypatch):
    """As a lockfile of 0.8.0 or before: the snapshot has the files; and where that is not here, nobody can say."""
    down = _depends(tmp_path, up, "by its ID", True)
    _review(up, "table/fit")
    _pinned_again(down, up)
    held = json.loads((down / "chartbook.lock").read_text(encoding="utf-8"))
    for dependency in held["inputs"]["dependencies"] if "inputs" in held else held["dependencies"]:
        for record in dependency.get("records") or dependency.get("assets") or ():
            record.pop("display", None), record.pop("preview", None)
    _write(down / "chartbook.lock", json.dumps(held, indent=2) + "\n")
    assert _upstream(down, f"{UP}:table/fit")["current_value"] == [None]


def test_what_git_does_not_keep_of_a_dependencys_table_cannot_be_checked(up, tmp_path):
    """Its owner reviewed a printed table that the pinned commit does not have: it may be another by now."""
    down = _depends(tmp_path, up, "by git", True)
    _write(up / ".gitignore", "/tables/fit.tex\n/tables/fit.txt\n")
    subprocess.run(["git", "rm", "-q", "--cached", "tables/fit.tex", "tables/fit.txt"], cwd=up, check=True)
    _review(up, "table/fit")
    _commit(up)
    _run(down, "lock", "inputs")
    found = _upstream(down, f"{UP}:table/fit")
    assert found["unbuilt"] == ["it cannot be checked: the version that chartbook.lock pins has no copy of its printed table and its preview"], found
    # One's own is of what there is to see here, the data
    _declare(down, {k: v for k, v in tomlfile.read(down / "chartbook.toml").items() if k != "policy"})
    _review(down, f"{UP}:table/fit")
    assert _upstream(down, f"{UP}:table/fit")["current_value"] == [None]


def _in_basis_points(manifest: dict) -> None:
    manifest["dataframes"]["yields"]["series"]["ten_year"]["unit"] = "bps"


@pytest.mark.parametrize("how", ["by its ID", "by a path", "by git"])
@pytest.mark.parametrize("adopts", [True, False], ids=["its owner's", "one's own"])
def test_another_unit_of_a_dependencys_data_puts_its_review_out_of_date(up, tmp_path, how, adopts):
    """The same data, declared in basis points where it was in percent: its hash is the same, and the lockfile says no more of a dataframe."""
    down = _depends(tmp_path, up, how, adopts)
    if adopts:
        _review(up, "dataframe/yields")
    _pinned_again(down, up)
    if not adopts:
        _review(down, f"{UP}:dataframe/yields")
        (entry,) = tomlfile.read(next((down / "reviews").glob("*.toml")))["review"]
        assert entry["spec_hash"].startswith("sha256:")
    assert _upstream(down, f"{UP}:dataframe/yields") == {"current_value": [None], "stale_value": [], "unbuilt": []}
    _changed(up, _in_basis_points)
    _pinned_again(down, up)
    found = _upstream(down, f"{UP}:dataframe/yields")
    assert not found["current_value"] and found["stale_value"] == ["its definition changed since: the unit of column ten_year was pct and is bps"], found


@pytest.mark.parametrize("scope", ["value", "definition"])
def test_another_unit_is_named_in_ones_own_project_and_of_a_dependency(up, tmp_path, scope):
    down = _depends(tmp_path, up, "by its ID", False)
    _pinned_again(down, up)
    _review(up, "dataframe/yields", scope)
    _review(down, f"{UP}:dataframe/yields", scope)
    for folder in (up, down):
        _commit(folder)
        _run(folder, "snapshot", "--as-is", "--no-gc-reminder")
    _write(tmp_path / "catalog" / "catalog.toml", '[project]\nname = "C"\n[stores]\nmine = ' + json.dumps(str(tmp_path / "store")) + "\n")
    assert [(r["current"], r.get("why")) for r in _of(tmp_path / "catalog", f"{UP}:yields")] == [(True, None)] * 2
    _changed(up, _in_basis_points)
    _run(up, "snapshot", "--as-is", "--no-gc-reminder")
    why = "its definition changed since: the unit of column ten_year was pct and is bps"
    # A catalog shows the newest snapshot, which the paper does not pin yet
    assert [(r["current"], r.get("why")) for r in _of(tmp_path / "catalog", f"{UP}:yields")] == [(False, why)] * 2
    _pinned_again(down, up)
    assert _one(up, f"{UP}:yields") == _one(down, f"{UP}:yields") == (False, why)


def test_a_dependencys_manifest_is_laid_out_once(up, tmp_path, monkeypatch):
    """Once for each review, 120 reviews of a repository's data took 3.7 seconds."""
    names = [f"d{i}" for i in range(6)]

    def more(manifest):
        manifest["dataframes"].update({name: manifest["dataframes"]["yields"] for name in names})
        manifest["claims"].update({name: {"name": name, "body": f"{name} holds."} for name in names})

    _changed(up, more)
    assets = [f"{UP}:{kind}/{name}" for kind in ("dataframe", "claim") for name in names]
    laid_out = []
    really = snapshot._definitions_declared
    monkeypatch.setattr(snapshot, "_definitions_declared", lambda *given, **named: laid_out.append(1) or really(*given, **named))
    for how in ("by its ID", "by a path", "by git"):
        folder = tmp_path / how.replace(" ", "-")
        folder.mkdir()
        down = _depends(folder, up, how, False)
        said = tomlfile.read(down / "chartbook.toml")
        said["claims"]["end"]["depends_on"] = assets
        if how == "by a path":
            said["dependencies"][UP] = {"path": "../../up"}
        _declare(down, said)
        _pinned_again(down, up)
        for asset in assets:
            reviews.add_review(down, asset, extra_fields={"reviewer": "ann", "verdict": "approved"})
        laid_out.clear()
        assert all(r["current"] for r in build_index(load_manifest(down))["records"] if r["kind"] == "Review")
        assert len(laid_out) <= 1, how


def test_ones_own_review_of_a_dependencys_data_recorded_before_0_9_2_is_recorded_again(up, tmp_path):
    down = _depends(tmp_path, up, "by its ID", False)
    _pinned_again(down, up)
    _review(down, f"{UP}:dataframe/yields")
    _review(down, f"{UP}:claim/peak")
    (file,) = [f for f in (down / "reviews").glob("*.toml") if "yields" in f.read_text(encoding="utf-8")]
    held = tomlfile.read(file)["review"]
    _write(file, tomli_w.dumps({"review": [{k: v for k, v in r.items() if k != "spec_hash"} if "yields" in r["asset"] else r for r in held]}))
    (why,) = _upstream(down, f"{UP}:dataframe/yields")["stale_value"]
    assert why.startswith(reviews.NO_DEFINITION_RECORDED) and "chartbook review add acme/rates:dataframe/yields" in why
    assert "1 review was recorded before 0.9.2, which keeps with a review what a page shows" in _run(down, "audit")
    assert _upstream(down, f"{UP}:claim/peak")["current_value"] == [None]
    _review(down, f"{UP}:dataframe/yields")
    assert _upstream(down, f"{UP}:dataframe/yields")["current_value"] == [None]


def test_a_repository_that_is_away_is_asked_for_once(up, tmp_path, monkeypatch):
    """Each file of a table asked for it again, over the network where an audit adopts its reviews."""
    for name in ("fit.tex", "fit.txt"):  # with line ends that no review names, so that each has to be read
        (up / "tables" / name).write_bytes(CRLF)
    down = _depends(tmp_path, up, "by git", False)
    _pinned_again(down, up)
    for asset in ("table/fit", "dataframe/yields", "claim/peak"):
        _review(down, f"{UP}:{asset}")
    asked = []

    def away(*given, **named):
        asked.append(1)
        raise OSError("no such host")

    monkeypatch.setattr(reviews, "_tree_reader", away)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another"))
    build_index(load_manifest(down))
    assert len(asked) == 1


def test_a_unit_nobody_can_look_up_is_not_said_to_be_the_one_reviewed(up, tmp_path, monkeypatch):
    """On a machine that has neither the snapshot nor the repository, the lockfile alone does not say it."""
    down = _depends(tmp_path, up, "by its ID", False)
    _pinned_again(down, up)
    _review(down, f"{UP}:dataframe/yields")
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "another"))
    found = _upstream(down, f"{UP}:dataframe/yields", code=1)  # the audit fails for the pins that are not here
    assert not found["current_value"] and not found["stale_value"], found
    why = "cannot be checked: its definition and units in the version that chartbook.lock pins are not on this computer (`chartbook lock inputs` brings it)"
    assert found["unbuilt"] == [f"it {why}"], found
    tree = _run(down, "audit", "claim/end", code=1)
    (line,) = [one for one in tree.splitlines() if "dataframe/yields at " in one]
    assert f"the review by ann (approved) {why}" in line, tree
    assert "not reviewed here: acme/rates:dataframe/yields" not in tree and "with a review that cannot be checked: acme/rates:dataframe/yields" in tree, tree
    said = _run(down, "review", "add", f"{UP}:dataframe/yields", "--verdict", "approved", "--set", "reviewer=wei", code=1)
    assert "chartbook lock inputs" in said, said


@pytest.mark.parametrize("made_by", [None, "0.9.1"], ids=["this ChartBook", "0.9.1"])
def test_the_site_of_a_stored_version_says_of_a_dependency_what_its_snapshot_said(up, tmp_path, made_by):
    """Its lockfile does not say which definition the data had. Its own index does, but for one of a ChartBook that never looked."""
    down = _depends(tmp_path, up, "by its ID", False)
    _pinned_again(down, up)
    _review(down, f"{UP}:dataframe/yields")
    assert _one(down, f"{UP}:yields") == (True, None)
    _commit(down)
    _run(down, "snapshot", "--as-is", "--no-gc-reminder")
    store = default_store()
    (taken,) = [one for one in snapshot.readable_snapshots(store)[0] if one.pipeline == DOWN]
    laid_out = snapshot.materialize(taken, tmp_path / "laid-out", store, data=False).folder
    if made_by:
        held = laid_out / "_chartbook" / "index.json"
        said = json.loads(held.read_text(encoding="utf-8"))
        held.chmod(0o644)
        _write(held, json.dumps({**said, "generator": {**said["generator"], "version": made_by}}))
    with config.reading_a_stored_version():  # as a catalog builds it
        (now,) = _of(laid_out, f"{UP}:yields")
    assert (now["current"], now["status"]) == ((False, "unbuilt") if made_by else (True, "fresh"))


@pytest.mark.parametrize("adopts", [True, False], ids=["its owner's", "one's own"])
def test_a_dependencys_printed_table_puts_its_review_out_of_date(up, tmp_path, adopts):
    down = _depends(tmp_path, up, "by its ID", adopts)
    if adopts:
        _review(up, "table/fit")
    _pinned_again(down, up)
    if not adopts:
        _review(down, f"{UP}:table/fit")
    assert _upstream(down, f"{UP}:table/fit")["current_value"] == [None]
    _write(up / "tables/fit.tex", TEX.replace("4.26", "9.99"))
    _pinned_again(down, up)
    assert _upstream(down, f"{UP}:table/fit")["stale_value"] == [PRINTED_CHANGED]


@pytest.mark.parametrize(("path", "words"), [("tables/fit.tex", "rendered differently"), ("tables/fit.txt", "preview changed")])
def test_a_diff_of_two_builds_says_that_a_table_is_shown_otherwise(up, path, words):
    """Its data and its entry are as they were: nothing of it was `declared differently`."""
    before = build_index(load_manifest(up))
    _write(up / path, "9.99")
    (change,) = indexdiff.diff(before, build_index(load_manifest(up))).changed
    assert (change.id, change.words) == (f"{UP}:table/fit", [words])


# A title -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("scope", ["value", "definition"])
@pytest.mark.parametrize(("asset", "key", "now", "why"), [
    ("claim/peak", "name", "Yields fell", "its title changed since: it said “rose” and says “fell”"),
    ("claim/peak", "description", "At the end of the month.", "its description changed since: it said “year” and says “month”"),
    ("table/fit", "name", "How badly it fits", "its title changed since: it said “well” and says “badly”"),
    ("table/fit", "description", "By country.", "its description changed since: it said “model” and says “country”"),
])
def test_another_title_puts_the_review_out_of_date_and_names_the_words(up, asset, key, now, why, scope):
    """"Yields rose" became "Yields fell" above the same sentence and the same numbers."""
    _review(up, asset, scope)
    assert _one(up, f"{UP}:{asset}") == (True, None)
    kind, _, name = asset.partition("/")
    _changed(up, lambda manifest: manifest[f"{kind}s"][name].update({key: now}))
    current, said = _one(up, f"{UP}:{asset}")
    assert not current and "".join(said.split(".")) == "".join(why.split(".")), said
    _changed(up, lambda manifest: None)
    assert _one(up, f"{UP}:{asset}") == (True, None)


@pytest.mark.parametrize(("key", "more", "why"), [("description", 450, "its description changed since"), ("name", 60, "its title changed since: it said “ROSE.” and says “FELL.”")])
@pytest.mark.parametrize("asset", ["claim/peak", "table/fit"])
def test_the_last_word_of_a_long_text_is_reviewed_too(up, tmp_path, asset, key, more, why):
    """A catalog cuts a description at 2,000 characters and a title at 200, and so did the review."""
    kind, _, name = asset.partition("/")
    long = "word " * more
    _changed(up, lambda manifest: manifest[f"{kind}s"][name].update({key: long + "It ROSE."}))
    _review(up, asset)
    _write(tmp_path / "catalog" / "catalog.toml", '[project]\nname = "C"\n[stores]\nmine = ' + json.dumps(str(tmp_path / "store")) + "\n")
    for last, holds in (("It ROSE.", True), ("It FELL.", False)):
        _changed(up, lambda manifest, last=last: manifest[f"{kind}s"][name].update({key: long + last}))
        _run(up, "snapshot", "--as-is", "--no-gc-reminder")
        for folder in (up, tmp_path / "catalog"):
            assert _one(folder, f"{UP}:{asset}") == (holds, None if holds else why), folder


def test_a_title_changes_no_hash(up):
    def hashes():
        return {r["id"]: (r.get("spec_hash"), r.get("content_hash")) for r in build_index(load_manifest(up))["records"] if r["kind"] in ("Claim", "Table")}

    before = hashes()
    _changed(up, lambda manifest: (manifest["claims"]["peak"].update(name="Yields fell"), manifest["tables"]["fit"].update(description="Other")))
    assert hashes() == before


def test_a_review_with_no_record_of_the_title_goes_on_counting(up):
    """Its words were never what it named: it is not put out of date for having said nothing."""
    for asset in ("claim/peak", "table/fit"):
        _review(up, asset, "definition")
    _review(up, "claim/peak")
    _as_recorded_before(up)
    _changed(up, lambda manifest: (manifest["claims"]["peak"].update(name="Yields fell"), manifest["tables"]["fit"].update(name="Other")))
    assert all(r["current"] for asset in ("claim/peak", "table/fit") for r in _of(up, f"{UP}:{asset}"))


@pytest.mark.parametrize("scope", ["value", "definition"])
@pytest.mark.parametrize("how", ["by its ID", "by git"])
def test_another_title_of_a_dependencys_claim_puts_ones_own_review_out_of_date(up, tmp_path, how, scope):
    down = _depends(tmp_path, up, how, False)
    _pinned_again(down, up)
    _review(down, f"{UP}:claim/peak", scope)

    def why() -> list:
        (claim,) = json.loads(_run(down, "audit", "--json"))["result"]["assets"]
        (found,) = [one for one in claim["cone"] if one["id"] == f"{UP}:claim/peak"]
        return [review["why"] for review in found[f"stale_{scope}"]]

    assert why() == []
    _changed(up, lambda manifest: manifest["claims"]["peak"].update(name="Yields fell"))
    _pinned_again(down, up)
    assert why() == ["its title changed since: it said “rose” and says “fell”"]


# A review of how a number is made ----------------------------------------------------------------------


def _states(folder: Path, site: Path) -> dict:
    use_site(writer="react")
    _run(folder, "docs", "build", "-f", str(site))
    pages = json.loads((site / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]
    return {page["id"].partition(":")[2]: page["review"]["state"] for page in pages if "review" in page}


def test_a_review_of_the_definition_alone_is_not_a_review_of_the_number(up, tmp_path):
    """A site said "Reviewed", in green, of a number that nobody had looked at, and went on after every number changed."""
    _review(up, "claim/peak", "definition")
    _review(up, "table/fit", "definition")
    _review(up, "table/fit")
    states = _states(up, tmp_path / "one")
    assert (states["claim/peak"], states["table/fit"]) == ("method_reviewed", "reviewed")
    _write(up / "claims/peak.toml", '[ten_year]\nvalue = 9.99\nunit = "pct"\n')
    assert _states(up, tmp_path / "two")["claim/peak"] == "method_reviewed"
    # The command says which of the two it is, as it did
    assert "definition reviewed by ann (approved)" in _run(up, "review", "ls") and "numbers reviewed" not in next(
        line for line in _run(up, "review", "ls").splitlines() if "claim/peak" in line
    )
    _review(up, "claim/peak")
    assert _states(up, tmp_path / "three")["claim/peak"] == "reviewed"


def test_a_claim_with_no_number_is_reviewed_with_its_words(up, tmp_path):
    """"Method reviewed" says that nobody reviewed the numbers, of a claim that has none. One that cites another's has one."""
    def change(manifest):
        manifest["claims"].update({
            "words": {"name": "Yields are positive", "body": "They were, all year."},
            "cites": {"name": "It was high", "body": "It ended at [4.26%](cb:claim/peak#ten_year)."},
            "shows": {"name": "The fit", "body": "See the table.", "data": {"rmse": 4.26}},
        })

    _changed(up, change)
    for name in ("words", "cites", "shows"):
        _review(up, f"claim/{name}", "definition")
    states = _states(up, tmp_path / "site")
    assert [states[f"claim/{name}"] for name in ("words", "cites", "shows")] == ["reviewed", "method_reviewed", "method_reviewed"]
    _write(tmp_path / "catalog" / "catalog.toml", '[project]\nname = "C"\n[stores]\nmine = ' + json.dumps(str(tmp_path / "store")) + "\n")
    _commit(up)
    _run(up, "snapshot", "--as-is", "--no-gc-reminder")
    records = build_index(load_manifest(tmp_path / "catalog"))["records"]
    by_id = {r["id"]: r for r in records}
    assert [audit.reviews_on_a_page(by_id[f"{UP}:claim/{name}"], _of(tmp_path / "catalog", f"{UP}:claim/{name}"))["state"] for name in ("words", "cites", "shows")] == [
        "reviewed", "method_reviewed", "method_reviewed",
    ]


@pytest.mark.parametrize(("value", "definition", "state"), [
    ("current", "current", "reviewed"), ("current", None, "reviewed"), (None, "current", "method_reviewed"),
    ("stale", "current", "out_of_date"), ("stale", None, "out_of_date"), (None, "stale", "out_of_date"), (None, None, "none"),
])
def test_one_rule_says_how_an_asset_stands(value, definition, state):
    found = [
        {"kind": "Review", "asset": "a:claim/x", "scope": scope, "current": held == "current", "status": "fresh" if held == "current" else "stale",
         "fields": {"reviewer": "ann", "verdict": "approved"}}
        for scope, held in (("value", value), ("definition", definition)) if held
    ]
    assert audit.reviews_on_a_page({"id": "a:claim/x", "kind": "Claim", "values": {"n": 1}}, found)["state"] == state
    assert state in audit.STANDINGS
