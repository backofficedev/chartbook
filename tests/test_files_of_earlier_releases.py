"""What an earlier release wrote, this version reads: every review holds, every pin is met, and the snapshot is shown.

The files are those that the release itself wrote, in ``fixtures/written_by_0.9.1.zip`` (see :mod:`tests.written_by_a_release`, which makes the zip
of the next release too: each one that is there is read). The rest of the suite writes its old reviews with :mod:`tests.old_reviews`, so that what it
writes is held to the real ones here.
"""

from __future__ import annotations

import json
import warnings
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from chartbook import config, tomlfile
from chartbook.cli import main
from chartbook.refs import KIND_TABLES
from tests import old_reviews
from tests.written_by_a_release import ASSETS

WRITTEN = sorted((Path(__file__).parent / "fixtures").glob("written_by_*.zip"))
#: What the reader of a project types
ASKS = {
    "rates": ("audit", "review ls", "lock outputs --check", "run --check", "lineage --check"),
    "report": ("audit", "audit claim/summary", "lock --check", "run --check", "lineage --check", "get-docs acme/rates", *(f"get-docs acme/rates:{asset}" for asset in ASSETS)),
}


@pytest.fixture(params=WRITTEN, ids=lambda file: file.stem.rpartition("_")[2])
def written(request, tmp_path, monkeypatch) -> Path:
    with zipfile.ZipFile(request.param) as file:
        file.extractall(tmp_path)
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    return tmp_path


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
    wrong = [one["id"] for one in assets if one["method_review"] != "current" or "current" not in (one["text_review"], one["numbers_review"])]
    assert not wrong, f"not reviewed: {wrong}"
    report = _typed(written / "report", "audit claim/summary")
    assert report.count("method reviewed by Maya") == 4, report  # each asset it is made from, by the reviews its own project gave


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


def test_the_reviews_that_the_suite_writes_as_old_ones_are_those_the_release_wrote(written):
    folder = written / "rates"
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
