"""What ChartBook writes as JSON is read by any program, also where a model's training diverged and its score is no number."""

from __future__ import annotations

import json
import math

import pytest
from click.testing import CliRunner

from chartbook import index, jsonfile, models
from chartbook.cli import main
from chartbook.manifest import load_manifest
from tests.test_claims_lock import _commit, _git


def _strict(text: str):
    """*text* read as every reader but Python's reads JSON."""
    def refused(word):
        raise AssertionError(f"a bare {word}")

    return json.loads(text, parse_constant=refused)


def test_a_number_that_is_none_is_its_word():
    given = {"a": math.nan, "b": [math.inf, (-math.inf, 1.5)], "c": {math.nan: None}, "d": 2**70}
    assert _strict(jsonfile.dumps(given)) == {"a": "NaN", "b": ["Infinity", ["-Infinity", 1.5]], "c": {"NaN": None}, "d": 2**70}
    assert jsonfile.dumps({"é": 1.0}, sort_keys=True, ensure_ascii=False) == json.dumps({"é": 1.0}, sort_keys=True, ensure_ascii=False)
    given["d"] = given
    with pytest.raises(ValueError, match="[Cc]ircular"):
        jsonfile.dumps(given)


@pytest.fixture()
def diverged(tmp_path):
    folder = tmp_path / "m"
    folder.mkdir()
    (folder / "chartbook.toml").write_text(
        '[project]\nid = "acme/m"\nname = "M"\n[models.net]\nname = "Net"\npath = "./net.bin"\nmetrics_path = "./net.json"\nkeep = true\n', encoding="utf-8",
    )
    (folder / "net.bin").write_bytes(b"weights")
    (folder / "net.json").write_text('{"rmse": NaN, "loss": Infinity, "n": 3}\n', encoding="utf-8")
    (folder / "README.md").write_text("# M\n", encoding="utf-8")
    (folder / ".gitignore").write_text("net.*\n", encoding="utf-8")
    _git(folder, "init", "--quiet", "-b", "main")
    _commit(folder, "init")
    return folder


def test_an_index_with_a_score_that_is_no_number(diverged):
    built = index.build_index(load_manifest(diverged))
    file = index.write_index(index.published(built), diverged / "index.json")
    (model,) = (r for r in _strict(file.read_text(encoding="utf-8"))["records"] if r["kind"] == "Model")
    assert model["metrics"] == {"rmse": "NaN", "loss": "Infinity", "n": 3}
    before = file.stat().st_mtime_ns
    assert index.is_published(built, file)  # NaN is not NaN: the index of a site was new each time it was built
    index.write_index(index.published(index.build_index(load_manifest(diverged))), file, only_if_changed=True)
    assert file.stat().st_mtime_ns == before


def test_a_snapshot_keeps_the_score_and_gives_it_back_as_the_number_it_was(diverged, tmp_path, monkeypatch):
    store = tmp_path / "store"
    monkeypatch.setenv("CHARTBOOK_STORE", str(store))
    monkeypatch.chdir(diverged)
    taken = CliRunner().invoke(main, ["snapshot", "--as-is"])
    assert taken.exit_code == 0, taken.output
    written = [file for file in store.rglob("*.json") if file.is_file()]
    for file in written:
        _strict(file.read_text(encoding="utf-8"))
    assert any('"rmse": "NaN"' in file.read_text(encoding="utf-8") for file in written)
    (version,) = models.versions("net", project_dir=diverged)
    assert math.isnan(version.metrics["rmse"]) and version.metrics["loss"] == math.inf and version.metrics["n"] == 3
    (diverged / "net.json").unlink()
    (diverged / "net.bin").unlink()
    back = CliRunner().invoke(main, ["restore"])
    assert back.exit_code == 0 and (diverged / "net.json").exists(), back.output
    assert math.isnan(models.read_metrics(diverged / "net.json")["rmse"])


def test_a_catalog_keeps_a_whole_number_of_any_length_in_a_claim():
    """2**63 and more was a dash on the page of a claim or a table in a catalog."""
    from chartbook.hubs import kept_for_a_page

    big = 12345678901234567890
    kept = kept_for_a_page({"values": {"n": big, "e": {"value": -big, "unit": "count"}}, "table": {"rows": [{"id": big}]}, "size_bytes": big})
    assert kept == {"values": {"n": big, "e": {"value": -big, "unit": "count"}}, "table": {"rows": [{"id": big}]}, "size_bytes": None}
