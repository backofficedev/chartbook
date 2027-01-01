"""What an earlier release wrote, this version reads: every review holds, every pin is met, and the snapshot is shown.

The files are those that the release itself wrote, in ``fixtures/written_by_0.9.1.zip`` and those of the releases since (see :mod:`tests.written_by_a_release`, which makes the zip
of the next release too: each one that is there is read). The rest of the suite writes its old reviews with :mod:`tests.old_reviews`, so that what it
writes is held to the real ones here.

And none of these files leads to a dead end: what a command of this version
says to type is typed, and it works.
"""

from __future__ import annotations

import json
import re
import warnings
import zipfile
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import audit, config, index, lock, reviews, snapshot, tomlfile
from chartbook.cli import main
from chartbook.manifest import load_manifest
from chartbook.refs import KIND_TABLES, KINDS
from chartbook.store import default_store
from tests import old_reviews
from tests.fixtures import use_site
from tests.written_by_a_release import ASSETS, MADE

WRITTEN = sorted((Path(__file__).parent / "fixtures").glob("written_by_*.zip"))
#: Those of a release whose reviews were of a `value` and a `definition`: what is said of these words is read in their files alone
IN_OLD_WORDS = [file for file in WRITTEN if file.stem == "written_by_0.9.1"]
assert IN_OLD_WORDS, "without the files of 0.9.1, the tests of the old words would be left out and nothing would say so"
#: What the reader of a project types
ASKS = {
    "rates": ("audit", "review ls", "lock outputs --check", "run --check", "lineage --check"),
    "report": ("audit", "audit claim/summary", "lock --check", "run --check", "lineage --check", "get-docs acme/rates", *(f"get-docs acme/rates:{asset}" for asset in ASSETS)),
}


def _unpacked(zipped: Path, tmp_path: Path, monkeypatch) -> Path:
    with zipfile.ZipFile(zipped) as file:
        file.extractall(tmp_path)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    return tmp_path


@pytest.fixture(params=WRITTEN, ids=lambda file: file.stem.rpartition("_")[2])
def written(request, tmp_path, monkeypatch) -> Path:
    return _unpacked(request.param, tmp_path, monkeypatch)


@pytest.fixture(params=IN_OLD_WORDS, ids=lambda file: file.stem.rpartition("_")[2])
def in_old_words(request, tmp_path, monkeypatch) -> Path:
    return _unpacked(request.param, tmp_path, monkeypatch)


def _typed(folder: Path, args: str) -> str:
    ended = CliRunner().invoke(main, [*args.split(), *(["--project-dir", str(folder)] if not args.startswith("get-docs") else [])])
    assert ended.exit_code == 0, f"chartbook {args}, in {folder.name}:\n{ended.output}\n{ended.exception!r}"
    return ended.output


def _files(folder: Path) -> dict:
    return {file.relative_to(folder).as_posix(): file.read_bytes() for file in folder.rglob("*") if file.is_file() and not {".git", ".chartbook"} & set(file.parts)}


def test_every_review_holds_and_every_pin_is_met(written, monkeypatch):
    assert sorted(KIND_TABLES) == sorted(asset.partition("/")[0] for asset in ASSETS), "a kind of asset with none in the files: make them again with a release that has it"
    before = _files(written)
    wrong = []
    for project, asks in ASKS.items():
        monkeypatch.chdir(written / project)
        for args in asks:
            said = _typed(written / project, args)
            wrong += [f"chartbook {args}, in {project}: {line.strip()}" for line in said.splitlines() if "out of date" in line or line.lstrip().startswith(("!", "✗"))]
    assert not wrong, "\n".join(wrong)
    assert _files(written) == before, "a command that reads wrote"
    assets = json.loads(_typed(written / "rates", "review ls --json"))["result"]["assets"]
    assert len(assets) == len(ASSETS)
    kinds = {one["id"]: one["id"].partition(":")[2].partition("/")[0] for one in assets}
    wrong = [one["id"] for one in assets if any(one[f"{scope}_review"] != "current" for scope in reviews.scopes_of(kinds[one["id"]]))]
    assert not wrong, f"not reviewed: {wrong}"
    report = _typed(written / "report", "audit claim/summary")
    assert report.count("method reviewed by Maya") == 4, report  # each asset it is made from, by the reviews its own project gave


def test_a_review_in_the_old_words_holds_for_the_numbers_too(in_old_words):
    assets = json.loads(_typed(in_old_words / "rates", "review ls --json"))["result"]["assets"]
    wrong = [one["id"] for one in assets if one["method_review"] != "current" or "current" not in (one["text_review"], one["numbers_review"])]
    assert len(assets) == len(ASSETS) and not wrong, f"not reviewed: {wrong}"


def test_to_pin_it_again_changes_what_this_version_adds_alone(written, monkeypatch):
    """A lockfile of theirs holds as it is; and made again, it names the same snapshot and the same data."""
    monkeypatch.chdir(written / "report")
    lockfile = written / "report" / "chartbook.lock"
    was = lockfile.read_bytes()
    assert "unchanged" in _typed(written / "report", "lock inputs")
    assert lockfile.read_bytes() == was
    lockfile.unlink()
    _typed(written / "report", "lock inputs")
    then, now = json.loads(was)["inputs"], json.loads(lockfile.read_bytes())["inputs"]
    held = {key: {one["id"]: one.get("content_hash") or one.get("pinned_hash") for one in then[key]} for key in ("dependencies", "records")}
    assert held == {key: {one["id"]: one.get("content_hash") or one.get("pinned_hash") for one in now[key]} for key in ("dependencies", "records")}


def test_the_reviews_that_the_suite_writes_as_old_ones_are_those_the_release_wrote(in_old_words):
    folder = in_old_words / "rates"
    wrong = []
    for file in sorted((folder / "reviews").glob("*.toml")):
        for theirs in tomlfile.read(file)["review"]:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                ours = old_reviews.add(folder, theirs["asset"], theirs["scope"], file="other/again.toml", reviewer="Maya", reviewed_at=theirs["reviewed_at"])
            # Theirs lists less of a definition: no text of a note, and nothing of data that names a series. What is listed only says why a review ended
            held = ours.get("reviewed_definition", {})
            ours["reviewed_definition"] = {key: held[key] for key in theirs.get("reviewed_definition", {}) if key in held}
            if {key: one for key, one in ours.items() if one} != dict(theirs):
                wrong.append(f"{theirs['asset']}, {theirs['scope']}:\n  {dict(theirs)}\n  {dict(ours)}")
    assert not wrong, "\n".join(wrong)


# A review, here, of what their lockfile pins -------------------------------------------------------------------------------------


def _reviewed_by_itself(written: Path, monkeypatch) -> Path:
    """`report`, which counts no review but its own."""
    folder = written / "report"
    manifest = folder / "chartbook.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace('[policy.dependencies]\nreviews = "adopt"\n', ""), encoding="utf-8", newline="\n")
    monkeypatch.chdir(folder)
    return folder


def _id(asset: str) -> str:
    """An asset as a record names it: a dataframe by its name alone."""
    return asset.removeprefix("dataframe/")


def _pinned(folder: Path) -> list[str]:
    """Those of ASSETS that the lockfile of `report` has: a chart or a notebook is reviewed in its own project."""
    records = lock.read_lock(folder).assets
    return [asset for asset in ASSETS if f"acme/rates:{_id(asset)}" in records]


def _review_everything_pinned(folder: Path) -> int:
    added = 0
    assert {"dataframe/rates", "table/fit", "model/ar", "claim/level"} <= set(_pinned(folder))
    for asset in _pinned(folder):
        for scope in reviews.scopes_of(asset.partition("/")[0]):
            said = _typed(folder, f"review add acme/rates:{asset} --scope {scope} --verdict approved --set reviewer=sam --set reviewer_type=ai")
            assert f"Added a review of the {scope} of acme/rates:{_id(asset)}" in said, said
            added += 1
    return added


def _states(folder: Path) -> dict:
    found = json.loads(_typed(folder, "review ls --json"))["result"]["assets"]
    return {(one["id"], scope): one[f"{scope}_review"] for one in found for scope in ("method", "text") if one["id"].startswith("acme/rates:")}


def test_each_asset_that_their_lockfile_pins_can_be_reviewed(written, monkeypatch):
    """Their snapshot does not say the hashes of a method and of a text, and holds what they are made from."""
    folder = _reviewed_by_itself(written, monkeypatch)
    was = (folder / "chartbook.lock").read_bytes()
    added = _review_everything_pinned(folder)
    held = _states(folder)
    assert len([one for one in held.values() if one == "current"]) == added == len(_pinned(folder)) + 1, held
    for args in ("lock inputs", "lock --check", "run --check", "audit"):
        _typed(folder, args)
    assert (folder / "chartbook.lock").read_bytes() == was, "a lockfile that nobody asked to update was written"
    _typed(folder, "lock inputs --update")
    assert _states(folder) == held, "the same snapshot, pinned by this version, has other hashes"
    monkeypatch.setenv(config.STORE_ENV_VAR, str(written / "away"))  # and then the lockfile says them, where the store is not at hand
    assert _states(folder) == held


def test_a_review_is_not_called_out_of_date_where_their_snapshot_is_away(written, monkeypatch):
    folder = _reviewed_by_itself(written, monkeypatch)
    _review_everything_pinned(folder)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(written / "away"))
    said = _typed(folder, "review ls")
    assert "its method changed" not in said and "its text changed" not in said, said


@pytest.mark.parametrize("asset", ASSETS)
def test_their_snapshot_and_one_of_this_version_give_the_same_hashes_at_one_commit(written, monkeypatch, asset):
    theirs = default_store()
    code = snapshot.code_of(written / "rates")
    taken = snapshot.find(theirs, code.commit, code.subdirectory)[0]
    made = snapshot.hashes_to_review(taken, theirs, [_id(asset)]).get(_id(asset), {})
    monkeypatch.setenv(config.STORE_ENV_VAR, str(written / "new"))
    ours = snapshot.make(written / "rates", default_store(), ask=False).snapshot.assets[_id(asset)]
    hashes = {key: ours[key] for key in ("spec_hash", "method_hash", "text_hash") if key in ours}
    assert hashes or asset.startswith(("note/", "file/")), "a kind whose review is held to nothing"
    assert {**{key: taken.assets[_id(asset)][key] for key in hashes if key in taken.assets[_id(asset)]}, **made} == hashes


def _reader(written: Path, monkeypatch) -> Path:
    """`reader`, whose lockfile pins a commit of `rates`, with the address that `rates` has here."""
    folder = written / "reader"
    for name in ("chartbook.toml", "chartbook.lock"):
        (folder / name).write_bytes((folder / name).read_bytes().replace(MADE.encode(), (written / "rates").as_uri().encode()))
    monkeypatch.chdir(folder)
    return folder


def test_their_pin_of_a_commit_is_met(written, monkeypatch):
    folder = _reader(written, monkeypatch)
    was = (folder / "chartbook.lock").read_bytes()
    for args in ("audit", "audit claim/fit", "lock --check", "run --check", "lineage --check", "lock inputs"):
        said = _typed(folder, args)
        assert "out of date" not in said, said
    assert "reviewed by Ann" in _typed(folder, "audit claim/fit")
    assert (folder / "chartbook.lock").read_bytes() == was, "a lockfile that nobody asked to update was written"


def test_the_line_to_type_for_their_pin_of_a_commit_works(in_old_words, monkeypatch):
    """No snapshot has what it does not say: the command says to pin it again, and that is enough."""
    folder = _reader(in_old_words, monkeypatch)
    args = "review add acme/rates:claim/level --scope text --verdict approved --set reviewer=sam --set reviewer_type=ai"
    ended = CliRunner().invoke(main, args.split())
    assert ended.exit_code == 1 and "Pin it again" in ended.output, ended.output
    _typed(folder, next(line.strip().removeprefix("chartbook ") for line in ended.output.splitlines() if line.startswith("  chartbook ")))
    added = [(asset, scope) for asset in ASSETS for scope in reviews.scopes_of(asset.partition("/")[0])]
    for asset, scope in added:
        _typed(folder, f"review add acme/rates:{asset} --scope {scope} --verdict approved --set reviewer=sam --set reviewer_type=ai")
    held = _states(folder)
    assert [one for one in held.values() if one not in ("current", None)] == [] and len(held) >= len(added), held


def test_where_their_snapshot_does_not_hold_enough_a_new_one_is_made_once(in_old_words, monkeypatch):
    monkeypatch.setattr(snapshot, "hashes_to_review", lambda *_: {})
    folder = in_old_words / "rates"
    assert "another project can review" in " ".join(_typed(folder, "snapshot").split())
    assert "No new snapshot" in _typed(folder, "snapshot")
    _typed(in_old_words / "report", "lock inputs --update")
    records = lock.read_lock(in_old_words / "report").assets
    for asset, keys in {"rates": ("method_hash",), "model/ar": ("method_hash",), "claim/level": ("method_hash", "text_hash")}.items():
        assert set(keys) <= set(records[f"acme/rates:{asset}"]), asset


def test_a_review_of_a_model_whose_pin_had_no_scores_does_not_say_that_they_changed(in_old_words, monkeypatch):
    """A pin of a commit had the hash of the model alone. This version's has its scores too, which that reviewer never saw."""
    folder = _reader(in_old_words, monkeypatch)
    assert "numbers reviewed by Ann" in _typed(folder, "audit claim/fit")
    _typed(folder, "lock inputs --update")
    said = " ".join(_typed(folder, "audit claim/fit").split())
    assert "its pin had no scores when it was reviewed" in said and "changed since" not in said and "is new" not in said, said
    assert "numbers reviewed by Ann" not in said, said


# The rules for reviews that were written for them ---------------------------------------------------------------------------------

#: The words of a rule before 0.9.2, each with the kinds whose text it asks a review of now: of every other kind it is the method
OLD_WORDS = {"value": ("claim", "note", "file"), None: ("claim", "note", "file"), "definition": ("note", "file")}


def _with_a_rule(manifest: Path, kinds, word) -> None:
    rule = f"\n[[policy.reviews]]\nkinds = {json.dumps(list(kinds))}\n" + (f'scope = "{word}"\n' if word else "")
    manifest.write_bytes(manifest.read_bytes() + rule.encode("utf-8"))


@pytest.mark.parametrize("word", OLD_WORDS, ids=str)
@pytest.mark.parametrize("kind", KINDS)
def test_an_old_rule_is_read_and_says_the_line_to_write(in_old_words, monkeypatch, kind, word):
    folder = in_old_words / "rates"
    _with_a_rule(folder / "chartbook.toml", [kind], word)
    asks = "text" if kind in OLD_WORDS[word] else "method"
    with pytest.warns(UserWarning) as said:
        assert [(rule["kinds"], rule["scope"]) for rule in load_manifest(folder)["policy"]["reviews"]] == [([kind], asks)]
    (line,) = (str(one.message) for one in said if "policy.reviews" in str(one.message))
    assert f'read as `scope = "{asks}"`. Write that, and `requires_chartbook = ">=0.9.2' in line and "an earlier ChartBook refuses" in line
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert "FAILED" not in _typed(folder, "audit")  # everything is reviewed there, in every way that 0.9.1 had


@pytest.mark.parametrize("word", OLD_WORDS, ids=str)
def test_an_old_rule_over_every_kind_is_two_and_the_line_it_says_is_one_that_can_be_written(written, word):
    folder = written / "rates"
    before = (folder / "chartbook.toml").read_text(encoding="utf-8")
    _with_a_rule(folder / "chartbook.toml", KINDS, word)
    _with_a_rule(folder / "chartbook.toml", ["claim"], "text")
    with pytest.warns(UserWarning) as said:
        rules = load_manifest(folder)["policy"]["reviews"]
    (line,) = (str(one.message) for one in said if "policy.reviews" in str(one.message))
    assert {kind: rule["scope"] for rule in rules[:2] for kind in rule["kinds"]} == {kind: "text" if kind in OLD_WORDS[word] else "method" for kind in KINDS}
    assert rules[2]["label"] == "policy.reviews[1] (text)", "a rule is called by its place in the file"
    typed = re.findall(r'`(kinds = [^`]*)` with `(scope = "[a-z]+")`', line)
    assert len(typed) == 2, line
    (folder / "chartbook.toml").write_text(before + "".join(f"\n[[policy.reviews]]\n{kinds}\n{scope}\n" for kinds, scope in typed), encoding="utf-8", newline="\n")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        written_so = load_manifest(folder)["policy"]["reviews"]
    assert [(rule["kinds"], rule["scope"]) for rule in written_so] == [(rule["kinds"], rule["scope"]) for rule in rules[:2]]


@pytest.mark.parametrize("word", ["value", None], ids=str)
def test_an_old_rule_that_an_old_review_no_longer_meets_is_not_met(in_old_words, word):
    """A review of a table's numbers, or of a dataframe as it is, says nothing of how it is made."""
    folder = in_old_words / "rates"
    for file in (folder / "reviews").glob("*.toml"):
        kept = [one for one in tomlfile.read(file)["review"] if one["scope"] == "value"]
        file.write_text(tomli_w.dumps({"review": kept}), encoding="utf-8", newline="\n")
    _with_a_rule(folder / "chartbook.toml", KINDS, word)
    for args in ("audit", "run --check"):
        ended = CliRunner().invoke(main, [*args.split(), "--project-dir", str(folder)])
        assert ended.exit_code == 1, ended.output
        line = next(one for one in ended.output.splitlines() if "policy.reviews[0] (method)" in one)
        assert all(asset in line for asset in ("dataframe/rates", "chart/curve", "table/fit")) and "claim/level" not in line, ended.output
    assert "table/fit" in CliRunner().invoke(main, ["review", "ls", "--project-dir", str(folder)]).output
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        noted = {record["id"].removeprefix("acme/rates:"): record.get(audit.RULES_NOT_MET) for record in index.build_index(load_manifest(folder))["records"]}
    assert noted["table/fit"] and noted["chart/curve"] and not noted["claim/level"], "nor do a site and a catalog give a green badge"


def test_an_old_rule_is_said_once_as_a_review_is_recorded(written, monkeypatch):
    folder = _reviewed_by_itself(written, monkeypatch)
    _with_a_rule(folder / "chartbook.toml", KINDS, "value")
    with warnings.catch_warnings():
        warnings.simplefilter("default")
        ended = CliRunner().invoke(main, "review add claim/summary --scope text --verdict approved --set reviewer=sam --set reviewer_type=ai".split())
    assert ended.exit_code == 0 and " ".join(ended.output.split()).count("read as `scope") <= 2, ended.output  # one line, for its two halves
    assert ended.output.count("policy.reviews") == 1, ended.output


@pytest.mark.parametrize("word", OLD_WORDS, ids=str)
def test_an_old_rule_of_a_catalog_stops_no_command_of_its_members(written, monkeypatch, word):
    catalog = written / "catalog.toml"
    catalog.write_text('[project]\ntype = "catalog"\nname = "Ours"\n', encoding="utf-8", newline="\n")
    _with_a_rule(catalog, KINDS, word)
    config.set_default_catalog_path(catalog)
    use_site("react")
    monkeypatch.chdir(written / "rates")
    for args in ("ls", "search rates", "audit", "run --check", "review ls", "catalog build"):
        with warnings.catch_warnings():
            warnings.simplefilter("default")  # as at a terminal: the command prints it
            ended = CliRunner().invoke(main, args.split())
        assert ended.exit_code == 0, f"chartbook {args}:\n{ended.output}\n{ended.exception!r}"
        said = " ".join(ended.output.split())
        if args != "review ls":  # which asks the project's own policy
            assert said.count("once everyone who uses it has ChartBook 0.9.2: an earlier one refuses") == 1, f"chartbook {args}:\n{ended.output}"
        assert "requires_chartbook" not in said, said


@pytest.mark.parametrize("kind", [kind for kind in KINDS if "text" not in reviews.scopes_of(kind)])
def test_a_new_word_that_a_kind_does_not_take_is_still_refused(written, kind):
    _with_a_rule(written / "rates" / "chartbook.toml", [kind], "text")
    with pytest.raises(ValueError, match=f'a {kind} takes a method review: write `scope = "method"`'):
        load_manifest(written / "rates")


# What is typed for a co-author who still has it ------------------------------------------------------------------------------------


def test_the_first_review_writes_the_line_that_tells_a_co_author_to_upgrade(written, monkeypatch):
    """Without it, ChartBook 0.9.1 says that `scope` is wrong, and nothing of a later version."""
    folder = _reviewed_by_itself(written, monkeypatch)
    assert "requires_chartbook" not in (folder / "chartbook.toml").read_text(encoding="utf-8")
    said = _typed(folder, "review add claim/summary --scope text --verdict approved --set reviewer=sam --set reviewer_type=ai")
    needs = tomlfile.read(folder / "chartbook.toml")["project"]["requires_chartbook"]
    assert needs.startswith(">=0.9.2") and said.count("requires_chartbook") == 1 and needs in said, said
    assert "requires_chartbook" not in _typed(folder, "review add claim/summary --scope method --verdict approved --set reviewer=sam --set reviewer_type=ai")


def test_a_review_that_does_not_say_who_it_was_by_is_not_said_to_be_no_persons(in_old_words):
    folder = in_old_words / "rates"
    with open(folder / "chartbook.toml", "a", encoding="utf-8", newline="\n") as manifest:
        manifest.write('\n[[policy.reviews]]\nkinds = ["claim"]\nscope = "text"\nmatch = { reviewer_type = "human" }\n')
    said = " ".join(CliRunner().invoke(main, ["review", "ls", "--project-dir", str(folder)]).output.split())
    assert "not by a person" not in said and "does not say it was by a person: one typed at a terminal says it" in said, said


def test_a_check_makes_the_index_and_reads_the_numbers_of_the_texts_once(written, monkeypatch):
    """Where there are reviews and a rule asks for one, each was done twice and more: a third slower than 0.9.1 on 500 assets."""
    from chartbook import check, index

    folder = written / "rates"
    _with_a_rule(folder / "chartbook.toml", ["claim"], "text")
    asked = []
    for module, name in ((index, "build_index"), (check, "check_claims")):
        monkeypatch.setattr(module, name, lambda *args, _name=name, _real=getattr(module, name), **kwargs: (asked.append(_name), _real(*args, **kwargs))[1])
    _typed(folder, "run --check")
    assert sorted(asked) == ["build_index", "check_claims"]
