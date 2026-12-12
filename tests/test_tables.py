"""``[tables.*]``: three tiers, a structured bundle whose hash never sees the display file, and ``chartbook.tables``.

Spec: ``docs_src/design/tables-and-unified-grammar-0.7.0.md`` §3.
"""

import json
from pathlib import Path

import jsonschema
import pytest

from chartbook import claims, config, hashing, index, lock, snapshot, tables, tomlfile
from chartbook.errors import AssetNotPinnedError
from chartbook.manifest import load_manifest
from chartbook.store import FolderStore
from tests.fixtures import _git

MADE_AT = ("2026-12-01T09:15:00.000000Z", "2026-12-02T09:15:00.000000Z")


@pytest.fixture
def work(tmp_path):
    return tmp_path.resolve()


@pytest.fixture
def store(work, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(work / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(work / "cache"))
    return FolderStore(work / "store")


def _commit(folder: Path, message: str = "Work") -> None:
    if not (folder / ".git").exists():
        _git(folder, "init", "--quiet", "-b", "main")
    _git(folder, "add", "-A")
    _git(folder, "commit", "--quiet", "--allow-empty", "-m", message)


MANIFEST = """\
[project]
id = "acme/paper"

[tables.returns]
path = "./tables/returns.csv"
key_cols = ["size", "bm"]
units = { alpha = "pct" }

[tables.t2]
path = "./_output/t2.tex"
data_path = "./tables/t2.toml"
depends_on = ["table/returns"]

[tables.inline]
path = "./_output/inline.html"
[tables.inline.data]
beta = { value = 0.5, unit = "pct" }

[tables.display]
path = "./_output/display.tex"
"""


def _paper(folder: Path) -> Path:
    (folder / "tables").mkdir(parents=True)
    (folder / "_output").mkdir()
    (folder / "chartbook.toml").write_text(MANIFEST, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# paper\n", encoding="utf-8", newline="\n")
    (folder / ".gitignore").write_text("/_output/\n/chartbook.lock\n", encoding="utf-8", newline="\n")
    (folder / "tables" / "returns.csv").write_bytes(b"size,bm,alpha\r\nS1,B1,0.41\r\nS1,B2,0.2\r\n")
    (folder / "tables" / "t2.toml").write_text(
        '[ols]\nbeta = { value = 0.42, se = 0.08 }\n\n[ols."panel.a"]\nn = 100\n', encoding="utf-8", newline="\n"
    )
    _draw(folder, "one")
    _commit(folder)
    return folder


def _draw(folder: Path, text: str) -> None:
    for name in ("t2.tex", "display.tex"):
        (folder / "_output" / name).write_text(f"\\begin{{tabular}}{{l}}{text}\\end{{tabular}}\n", encoding="utf-8", newline="\n")
    (folder / "_output" / "inline.html").write_text(f"<table><tr><td>{text}</td></tr></table>\n", encoding="utf-8", newline="\n")


@pytest.fixture
def paper(work, store):
    return _paper(work / "paper")


class TestTheTiers:
    def test_each_is_said_by_what_the_entry_declares(self, paper):
        tables_map = load_manifest(paper)["tables"]
        assert {name: entry["_tier"] for name, entry in tables_map.items()} == {"returns": 2, "t2": 3, "inline": 3, "display": 1}

    def test_a_display_table_is_its_file_and_a_structured_one_its_bundle(self, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        assert taken.assets["table/display"]["location"] == {"kind": "file", "path": "./_output/display.tex"}
        returns = taken.assets["table/returns"]
        assert returns["location"]["kind"] == "table_bundle"
        assert returns["location"]["key_cols"] == ["size", "bm"]
        assert sorted(f["path"] for f in returns["files"]) == ["data.csv", "definition.json"]
        assert taken.assets["table/t2"]["location"]["display_path"] == "./_output/t2.tex"

    def test_a_bundle_is_staged_apart_from_the_tables_a_database_writes(self, paper, store):
        snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False)
        assert list(store.root.rglob("table_bundles/returns/data.csv"))
        assert not list(store.root.rglob("_chartbook/tables/returns*"))


class TestTheBundleHash:
    def test_a_redrawn_display_leaves_a_structured_tables_hash_alone(self, paper, store):
        first = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        _draw(paper, "two")
        second = snapshot.make(paper, store=FolderStore(store.root), made_at=MADE_AT[1], ask=False).snapshot
        for name in ("table/returns", "table/t2", "table/inline"):
            assert first.assets[name]["content_hash"] == second.assets[name]["content_hash"]
        assert first.assets["table/display"]["content_hash"] != second.assets["table/display"]["content_hash"]

    def test_it_is_the_staged_folders_hash_and_line_endings_are_lf(self, paper, tmp_path):
        entry = tomlfile.read(paper / "chartbook.toml")["tables"]["returns"]
        spec_hash, content = hashing.stage_table_bundle(entry, paper, tmp_path / "staged")
        assert hashing.hash_directory(tmp_path / "staged").content_hash == content.content_hash
        assert (tmp_path / "staged" / "data.csv").read_bytes() == b"size,bm,alpha\nS1,B1,0.41\nS1,B2,0.2\n"
        assert hashing.hash_table(entry, paper) == (spec_hash, content)

    def test_the_definition_leaves_out_paths_and_operational_keys(self, paper):
        entry = tomlfile.read(paper / "chartbook.toml")["tables"]["t2"]
        before = hashing.table_definition_dict(entry, paper)
        moved = {**entry, "path": "./_output/elsewhere.tex", "data_path": "./x/t2.toml", "publish": False, "keep": True, "lock": True}
        assert hashing.table_definition_dict(moved, paper) == before
        assert before["depends_on"] == ["table/returns"] and before["data_format"] == "toml"

    def test_key_col_and_a_key_cols_of_one_are_the_same_definition(self):
        one = hashing.table_definition_dict({"path": "./t.csv", "key_col": "k"})
        assert one == hashing.table_definition_dict({"path": "./t.csv", "key_cols": ["k"]})
        assert one["key_cols"] == ["k"] and "key_col" not in one

    def test_the_index_records_the_bundles_hash(self, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        records = {r["id"]: r for r in index.build_index(load_manifest(paper))["records"]}
        for name in ("returns", "t2", "inline"):
            assert records[f"acme/paper:table/{name}"]["content_hash"] == taken.assets[f"table/{name}"]["content_hash"]


class TestTheIndex:
    def test_each_table_record_fits_its_schema(self, paper):
        schema = json.loads(index.schema_path("Table").read_text(encoding="utf-8"))
        tables_records = [r for r in index.published(index.build_index(load_manifest(paper)))["records"] if r["kind"] == "Table"]
        assert len(tables_records) == 4
        for record in tables_records:
            jsonschema.validate(record, schema)

    def test_a_structured_tables_data_is_in_its_record(self, paper):
        records = {r["id"]: r for r in index.build_index(load_manifest(paper))["records"]}
        returns = records["acme/paper:table/returns"]
        assert returns["tier"] == 2 and returns["key_cols"] == ["size", "bm"]
        assert returns["table"]["rows"][0] == {"size": "S1", "bm": "B1", "alpha": 0.41}
        assert records["acme/paper:table/t2"]["values"] == {"ols": {"beta": {"value": 0.42, "se": 0.08}, "panel.a": {"n": 100}}}
        assert records["acme/paper:table/display"]["tier"] == 1 and "values" not in records["acme/paper:table/display"]


class TestTheFrontDoor:
    def test_a_composite_key_addresses_a_row_and_a_cell(self, paper):
        loaded = tables.load("returns", project_dir=paper)
        assert list(loaded) == ["S1/B1", "S1/B2"]
        assert loaded["S1/B1"]["alpha"].value == 0.41
        assert loaded["S1/B2/alpha"].unit == "pct"
        assert tables.get("table/returns#S1/B1/alpha", as_unit="bp", project_dir=paper) == pytest.approx(41.0)
        with pytest.raises(KeyError, match="<size>/<bm>/<column>"):
            loaded["S1/alpha"]

    def test_nested_groups_are_walked(self, paper):
        loaded = tables.load("t2", project_dir=paper)
        assert loaded["ols/beta"].se == 0.08
        assert loaded["ols/panel.a/n"].value == 100
        with pytest.raises(KeyError, match="is a group"):
            loaded["ols"] and loaded.get_part("ols")

    def test_path_and_data_path(self, paper):
        assert tables.path("t2", project_dir=paper) == paper / "_output" / "t2.tex"
        assert tables.data_path("t2", project_dir=paper) == paper / "tables" / "t2.toml"
        assert tables.path("returns", project_dir=paper) == tables.data_path("returns", project_dir=paper)
        with pytest.raises(TypeError, match="no data file"):
            tables.data_path("display", project_dir=paper)

    def test_a_display_only_table_has_nothing_to_load(self, paper):
        with pytest.raises(TypeError, match="display file alone"):
            tables.load("display", project_dir=paper)

    def test_write_round_trips_a_toml_table(self, paper):
        tables.write("t2", {"ols": {"beta": {"value": 0.5, "se": 0.1}}}, project_dir=paper)
        assert tables.load("t2", project_dir=paper)["ols/beta"].value == 0.5

    def test_write_takes_a_val_nested_in_a_dict(self, paper):
        # The guide's example: a built value inside a group
        tables.write("t2", {"ols": {"beta": tables.val(0.42, se=0.08, p_value=0.001), "n": 5}}, project_dir=paper)
        loaded = tables.load("t2", project_dir=paper)
        assert loaded["ols/beta"].value == 0.42 and loaded["ols/beta"].se == 0.08
        assert loaded["ols/n"].value == 5

    def test_claims_write_takes_a_val_nested_in_a_dict(self):
        items = claims._normalize_write_payload({"spec": {"beta": claims.val(0.5, unit="pct")}}, where="claim")
        assert items["spec"]["beta"].unit == "pct"

    def test_write_refuses_what_has_no_data_file(self, paper):
        with pytest.raises(ValueError, match="never edits chartbook.toml"):
            tables.write("inline", {"beta": 1}, project_dir=paper)

    def test_another_pipelines_table_is_read_from_its_pin(self, work, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        reader = work / "reader"
        reader.mkdir()
        (reader / "chartbook.toml").write_text(
            '[project]\nid = "acme/reader"\n\n[dependencies]\n"acme/paper" = { path = "../paper" }\n', encoding="utf-8", newline="\n"
        )
        (reader / "README.md").write_text("# reader\n", encoding="utf-8", newline="\n")
        _commit(reader)
        lock.pin(reader)
        loaded = tables.load("acme/paper:table/returns", project_dir=reader)
        assert loaded["S1/B1/alpha"].value == 0.41
        assert loaded.content_hash == taken.assets["table/returns"]["content_hash"]
        assert tables.load("paper:table/t2", project_dir=reader)["ols/beta"].value == 0.42
        # Its display file, from the snapshot the pin came from
        shown = tables.path("paper:table/t2", project_dir=reader)
        assert shown.read_text(encoding="utf-8").startswith("\\begin{tabular}{l}one")
        assert tables.data_path("paper:table/t2", project_dir=reader).name == "data.toml"


class TestTheLeafPredicate:
    """One strict predicate decides a value, a vector and a group, so a typo fails loudly (spec §3.3)."""

    @pytest.mark.parametrize(
        ("raw", "said"),
        [
            ({"x": {"value": 1, "units": "pct"}}, "unknown key"),
            ({"x": {"value": [1, 2]}}, "'value' must be a scalar"),
            ({"x": {"values": [1], "unts": "pct"}}, "unknown key"),
            ({"x": {}}, "an empty group"),
            ({"a": {"b": {"c": {"d": {"e": 1}}}}}, "at most 3 deep"),
        ],
    )
    def test_what_is_refused(self, raw, said):
        with pytest.raises(ValueError, match=said):
            claims.parse_toml_payload(raw)

    def test_a_regressor_named_value_is_a_group_when_wrapped(self):
        items = claims.parse_toml_payload({"spec": {"value": {"value": 0.45, "unit": "pct"}, "beta": 1}})
        assert isinstance(items["spec"], claims.ClaimGroup)
        assert items["spec"]["value"].unit == "pct"

    def test_a_vector_of_labels_is_a_vector_and_values_holding_tables_a_group(self):
        assert isinstance(claims.parse_toml_payload({"x": {"values": {"a": 1, "b": 2}}})["x"], claims.ClaimVector)
        assert isinstance(claims.parse_toml_payload({"x": {"values": {"a": {"value": 1}}}})["x"], claims.ClaimGroup)

    def test_groups_are_written_with_their_own_keys_first_and_each_segment_quoted(self):
        items = claims.parse_toml_payload({"spec1": {"panel.a": {"beta": 1}, "n": 3}, "top": 2})
        text = claims.serialize_toml_payload(items)
        assert text.index("n = 3") < text.index('[spec1."panel.a"]')
        assert claims.parse_toml_payload(tomlfile.loads(text)) == items


class TestTheCommandLine:
    def _run(self, *args):
        from click.testing import CliRunner

        from chartbook.cli import main

        return CliRunner().invoke(main, list(args), catch_exceptions=False)

    def test_ls_tables_says_each_tier(self, paper):
        said = self._run("ls", "tables", "--project-dir", str(paper), "--json")
        assert said.exit_code == 0, said.output
        rows = {row["id"]: row for row in json.loads(said.output)}
        assert rows["acme/paper:table/display"]["data_format"] == "display"
        assert rows["acme/paper:table/returns"]["key_cols"] == ["size", "bm"]
        assert rows["acme/paper:table/t2"]["content_hash"].startswith("sha256:")

    def test_show_get_and_write(self, paper):
        shown = self._run("tables", "show", "table/t2", "--project-dir", str(paper))
        assert shown.exit_code == 0, shown.output
        assert "[ols]" in shown.output and "beta = 0.42" in shown.output
        got = self._run("tables", "get", "table/returns#S1/B1/alpha", "--as", "bp", "--project-dir", str(paper))
        assert got.exit_code == 0, got.output
        assert float(got.output) == pytest.approx(41.0)
        wrote = self._run("tables", "write", "t2", "--set", 'extra={"value": 3}', "--project-dir", str(paper))
        assert wrote.exit_code == 0, wrote.output
        assert tables.load("t2", project_dir=paper)["extra"].value == 3
        assert tables.load("t2", project_dir=paper)["ols/beta"].value == 0.42

    def test_set_keeps_a_values_statistics(self, paper):
        (paper / "tables" / "t2.toml").write_text('beta = { value = 0.42, se = 0.08, unit = "pct" }\n', encoding="utf-8", newline="\n")
        wrote = self._run("tables", "write", "t2", "--set", "beta=0.5", "--project-dir", str(paper))
        assert wrote.exit_code == 0, wrote.output
        beta = tables.load("t2", project_dir=paper)["beta"]
        assert (beta.value, beta.se, beta.unit) == (0.5, 0.08, "pct")

    def test_set_refuses_data_it_cannot_read_and_leaves_the_file(self, paper):
        broken = 'beta = { value = 1, units = "pct" }\n'
        (paper / "tables" / "t2.toml").write_text(broken, encoding="utf-8", newline="\n")
        wrote = self._run("tables", "write", "t2", "--set", "extra=3", "--project-dir", str(paper))
        assert wrote.exit_code != 0 and "unknown key" in wrote.output
        assert (paper / "tables" / "t2.toml").read_text(encoding="utf-8") == broken

    def test_claims_write_set_refuses_data_it_cannot_read(self, paper):
        text = (paper / "chartbook.toml").read_text(encoding="utf-8")
        text += '\n[claims.peak]\nbody = "Peak."\ndata_path = "./claims/peak.toml"\n'
        (paper / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
        (paper / "claims").mkdir()
        broken = "peak = { value = 1, unts = 2 }\n"
        (paper / "claims" / "peak.toml").write_text(broken, encoding="utf-8", newline="\n")
        wrote = self._run("claims", "write", "peak", "--set", "peak=2", "--project-dir", str(paper))
        assert wrote.exit_code != 0 and "unknown key" in wrote.output
        assert (paper / "claims" / "peak.toml").read_text(encoding="utf-8") == broken
        # No file yet: --set writes one
        (paper / "claims" / "peak.toml").unlink()
        wrote = self._run("claims", "write", "peak", "--set", "peak=2", "--project-dir", str(paper))
        assert wrote.exit_code == 0, wrote.output
        assert claims.load("peak", project_dir=paper)["peak"].value == 2


class TestTheCheck:
    def _problems(self, paper, **kwargs):
        from chartbook import check

        return [p for p in check.check_claims(load_manifest(paper), paper, **kwargs) if p.table.startswith("tables.")]

    def test_a_healthy_paper_has_none(self, paper):
        assert self._problems(paper) == []

    def test_untracked_data_is_said_unless_drafting(self, paper):
        (paper / "tables" / "t2.toml").rename(paper / "tables" / "t2b.toml")
        text = (paper / "chartbook.toml").read_text(encoding="utf-8").replace("t2.toml", "t2b.toml")
        (paper / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
        problems = self._problems(paper)
        assert [(p.table, p.field) for p in problems] == [("tables.t2", "data_path")]
        assert "--allow-untracked" in problems[0].message
        assert self._problems(paper, allow_untracked=True) == []

    def test_a_typo_in_the_data_is_said(self, paper):
        (paper / "tables" / "t2.toml").write_text('beta = { value = 1, units = "pct" }\n', encoding="utf-8", newline="\n")
        problems = self._problems(paper, allow_untracked=True)
        assert [(p.table, p.field) for p in problems] == [("tables.t2", "data")]
        assert "unknown key" in problems[0].message


class TestTheCompanions:
    """A Tier 3 table's display file is kept beside its bundle (snapshot/v3), outside its hash, and never in a lockfile."""

    def test_the_display_is_a_companion(self, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        t2 = taken.assets["table/t2"]
        assert t2["display"]["path"] == "./_output/t2.tex"
        assert t2["display"]["content_hash"] == hashing.hash_path(paper / "_output" / "t2.tex").content_hash
        assert "stored" not in t2["display"]
        assert "display" not in taken.assets["table/returns"]  # its path is its data
        assert t2["display"]["content_hash"] in taken.hashes()

    def test_its_record_is_v3_and_fits_the_schema(self, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        document = json.loads(Path(taken.path).read_text(encoding="utf-8"))
        assert document["schema"] == "chartbook/snapshot/v3"
        jsonschema.validate(document, json.loads(snapshot.schema_path().read_text(encoding="utf-8")))
        t2 = next(r for r in document["records"] if r["id"].endswith("table/t2"))
        assert t2["display"]["stored"]["files"]
        again = snapshot.read(taken.path)
        assert again.assets["table/t2"]["display"] == taken.assets["table/t2"]["display"]
        assert again.to_document() == document

    def test_a_redrawn_display_makes_a_new_snapshot_with_the_same_table(self, paper, store):
        first = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False)
        _draw(paper, "two")
        second = snapshot.make(paper, store=FolderStore(store.root), made_at=MADE_AT[1], ask=False)
        assert second.made
        a, b = first.snapshot.assets["table/t2"], second.snapshot.assets["table/t2"]
        assert a["content_hash"] == b["content_hash"]
        assert a["display"]["content_hash"] != b["display"]["content_hash"]

    def test_the_same_display_makes_no_new_snapshot(self, paper, store):
        snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False)
        assert not snapshot.make(paper, store=FolderStore(store.root), made_at=MADE_AT[1], ask=False).made

    def test_a_version_laid_out_has_its_display(self, paper, store, tmp_path):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        laid = snapshot.materialize(taken, tmp_path / "laid", store=store, data=False)
        assert (tmp_path / "laid" / "_output" / "t2.tex").read_text(encoding="utf-8").startswith("\\begin{tabular}{l}one")
        assert (tmp_path / "laid" / "tables" / "t2.toml").is_file()
        assert "acme/paper:table/t2" in laid.assets

    def test_the_store_keeps_and_verifies_it(self, paper, store):
        from chartbook.store import read_kept_record

        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        kept = read_kept_record(Path(taken.path))
        assert kept.readable and kept.whole
        assert taken.assets["table/t2"]["display"]["content_hash"] in kept.named
        assert not store.holes_of(taken.path)

    def test_a_display_outside_the_folder_is_refused_on_read(self, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        document = json.loads(Path(taken.path).read_text(encoding="utf-8"))
        for record in document["records"]:
            if "display" in record:
                record["display"]["path"] = "../../elsewhere.tex"
        Path(taken.path).write_text(json.dumps(document), encoding="utf-8")
        snapshot.forget(taken.path)
        with pytest.raises(snapshot.SnapshotError, match="display file"):
            snapshot.read(taken.path)

    def test_a_lockfile_never_copies_it(self, work, paper, store):
        snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False)
        reader = work / "reader"
        reader.mkdir()
        (reader / "chartbook.toml").write_text(
            '[project]\nid = "acme/reader"\n\n[dependencies]\n"acme/paper" = { path = "../paper" }\n', encoding="utf-8", newline="\n"
        )
        (reader / "README.md").write_text("# reader\n", encoding="utf-8", newline="\n")
        _commit(reader)
        lock.pin(reader)
        assert '"display"' not in (reader / "chartbook.lock").read_text(encoding="utf-8")


def _reader(work: Path, dependency: str, of: str = "acme/paper", name: str = "reader") -> Path:
    reader = work / name
    reader.mkdir(exist_ok=True)
    (reader / "chartbook.toml").write_text(
        f'[project]\nid = "acme/{name}"\n\n[dependencies]\n"{of}" = {dependency}\n', encoding="utf-8", newline="\n"
    )
    (reader / "README.md").write_text("# reader\n", encoding="utf-8", newline="\n")
    _commit(reader)
    return reader


class TestTheLockfile:
    def test_a_full_pin_holds_the_structured_tables_and_is_v3(self, work, paper, store):
        snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False)
        reader = _reader(work, '{ path = "../paper" }')
        lock.pin(reader)
        document = json.loads((reader / "chartbook.lock").read_text(encoding="utf-8"))
        assert document["schema"] == "chartbook/lock/v3"
        jsonschema.validate(document, json.loads(lock.schema_path().read_text(encoding="utf-8")))
        held = {record["id"] for record in document["records"] if record.get("kind") == "Table"}
        assert held == {"acme/paper:table/returns", "acme/paper:table/t2", "acme/paper:table/inline"}

    def test_in_lockfile_and_in_results_mode(self):
        bundle = {"ref": {"kind": "table", "name": "t"}, "location": {"kind": "table_bundle"}}
        display = {"ref": {"kind": "table", "name": "t"}, "location": {"kind": "file", "path": "./t.tex"}}
        frame = {"ref": {"kind": "dataframe", "name": "d"}, "location": {"kind": "file", "path": "./d.parquet"}}
        assert lock.in_lockfile(bundle) and lock.in_results_mode(bundle)
        assert not lock.in_lockfile(display) and not lock.in_results_mode(display)
        assert lock.in_lockfile({**display, "lock": True}) and lock.in_results_mode({**display, "lock": True})
        assert lock.in_lockfile(frame) and not lock.in_results_mode(frame)

    def test_mode_claims_is_refused_with_its_new_name(self, work):
        folder = work / "old"
        folder.mkdir()
        (folder / "chartbook.toml").write_text(
            '[project]\nid = "acme/old"\n\n[dependencies]\n"acme/paper" = { git = "../paper", mode = "claims" }\n',
            encoding="utf-8", newline="\n",
        )
        with pytest.raises(ValueError, match='renamed to mode = "results"'):
            load_manifest(folder)

    def test_a_lockfile_of_0_6_says_claims_and_is_read_as_results(self, tmp_path):
        document = {
            "schema": "chartbook/lock/v2", "root": "acme/reader",
            "records": [{
                "kind": "Pipeline", "id": "acme/reader",
                "dependencies": [{"id": "acme/paper", "mode": "claims", "location": {"kind": "git", "url": "../paper", "commit": "a" * 40}}],
            }],
        }
        (tmp_path / "chartbook.lock").write_text(json.dumps(document), encoding="utf-8")
        locked = lock.read_lock(tmp_path)
        assert locked.dependencies[0]["mode"] == "results"
        assert locked.left_out == {}


class TestResultsMode:
    """A ``mode = "results"`` dependency pins claims and structured tables from git: no build, no snapshot."""

    def test_tables_are_pinned_from_git(self, work, paper, store):
        reader = _reader(work, '{ git = "../paper", mode = "results" }')
        report = lock.pin(reader, store)
        pinned = {event.asset for event in report.events if event.status == "pinned"}
        assert pinned == {"acme/paper:table/returns", "acme/paper:table/t2", "acme/paper:table/inline"}
        assert tables.load("acme/paper:table/returns", project_dir=reader)["S1/B1/alpha"].value == 0.41
        assert tables.get("acme/paper:table/t2#ols/beta", project_dir=reader).value == 0.42

    def test_the_bundle_is_the_one_a_snapshot_holds(self, work, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        reader = _reader(work, '{ git = "../paper", mode = "results" }')
        lock.pin(reader, store)
        locked = lock.read_lock(reader)
        for name in ("returns", "t2", "inline"):
            assert locked.assets[f"acme/paper:table/{name}"]["content_hash"] == taken.assets[f"table/{name}"]["content_hash"]

    def test_a_display_file_is_not_to_hand(self, work, paper, store):
        reader = _reader(work, '{ git = "../paper", mode = "results" }')
        lock.pin(reader, store)
        with pytest.raises(AssetNotPinnedError, match="no snapshot in the store holds its display file") as said:
            tables.path("acme/paper:table/t2", project_dir=reader)
        assert said.value.reason == "results_only_no_display"

    def test_a_display_only_table_is_not_pinned_and_says_why(self, work, paper, store):
        reader = _reader(work, '{ git = "../paper", mode = "results" }')
        lock.pin(reader, store)
        with pytest.raises(AssetNotPinnedError, match="display-only table") as said:
            tables.path("acme/paper:table/display", project_dir=reader)
        assert said.value.reason == "results_only"


SHOWN = """\
[project]
id = "acme/shown"
includes = ["inc/*.toml"]

[tables.t]
path = "./paper/t.tex"
data_path = "./tables/t.toml"
tags = ["rates", "short term"]
description = "Table 2"
"""


def _shown(folder: Path, text: str = "one") -> Path:
    """A paper whose Tier 3 display git tracks, a tagged table, and an included manifest of a chart alone."""
    for sub in ("paper", "tables", "inc"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    (folder / "chartbook.toml").write_text(SHOWN, encoding="utf-8", newline="\n")
    (folder / "README.md").write_text("# shown\n", encoding="utf-8", newline="\n")
    (folder / ".gitignore").write_text("/_output/\n/chartbook.lock\n", encoding="utf-8", newline="\n")
    (folder / "inc" / "charts.toml").write_text('[charts.c]\npath = "./_output/c.html"\n', encoding="utf-8", newline="\n")
    (folder / "tables" / "t.toml").write_text("beta = { value = 0.42, unit = \"pct\" }\n", encoding="utf-8", newline="\n")
    _redraw(folder, text)
    _commit(folder)
    return folder


def _redraw(folder: Path, text: str) -> None:
    (folder / "paper" / "t.tex").write_text(f"\\begin{{tabular}}{{l}}{text}\\end{{tabular}}\n", encoding="utf-8", newline="\n")


@pytest.fixture
def shown(work, store):
    return _shown(work / "shown")


def _events(report, status: str) -> set:
    return {event.asset for event in report.events if event.status == status}


class TestEveryPinHoldsTheSameTable:
    """A snapshot, a full git pin and a results pin hold a structured table as one bundle, with one hash (spec §3.2, §5)."""

    def test_a_full_git_pin_holds_the_bundle_a_snapshot_holds(self, work, paper, store):
        taken = snapshot.make(paper, store=store, made_at=MADE_AT[0], ask=False).snapshot
        reader = _reader(work, '{ git = "../paper" }')
        lock.pin(reader, store)
        locked = lock.read_lock(reader)
        for name in ("returns", "t2", "inline"):
            record = locked.assets[f"acme/paper:table/{name}"]
            assert record["location"]["kind"] == "table_bundle"
            assert record["content_hash"] == taken.assets[f"table/{name}"]["content_hash"]
            assert record["spec_hash"] == taken.assets[f"table/{name}"]["spec_hash"]
        assert tables.load("acme/paper:table/returns", project_dir=reader)["S1/B1/alpha"].value == 0.41
        assert tables.get("acme/paper:table/t2#ols/beta", project_dir=reader).value == 0.42

    def test_moving_a_full_pin_to_results_mode_moves_no_table(self, work, paper, store):
        reader = _reader(work, '{ git = "../paper" }')
        lock.pin(reader, store)
        full = lock.read_lock(reader).assets
        _reader(work, '{ git = "../paper", mode = "results" }')
        report = lock.update(reader, store=store)
        assert not _events(report, "moved")
        results = lock.read_lock(reader).assets
        for name in ("returns", "t2", "inline"):
            assert results[f"acme/paper:table/{name}"]["content_hash"] == full[f"acme/paper:table/{name}"]["content_hash"]

    def test_tags_give_the_index_the_hashes_a_snapshot_and_a_pin_give(self, work, shown, store):
        """The manifest check writes tags in Title Case; a snapshot and a pin read them raw. Reviews bind to the index's hashes."""
        record = next(r for r in index.build_index(load_manifest(shown))["records"] if r["id"].endswith("table/t"))
        taken = snapshot.make(shown, store=store, made_at=MADE_AT[0], ask=False).snapshot
        reader = _reader(work, '{ git = "../shown", mode = "results" }', of="acme/shown")
        lock.pin(reader, store)
        pinned = lock.read_lock(reader).assets["acme/shown:table/t"]
        full = _reader(work, '{ git = "../shown" }', of="acme/shown", name="full")
        lock.pin(full, store)
        fully = lock.read_lock(full).assets["acme/shown:table/t"]
        for held in (taken.assets["table/t"], pinned, fully):
            assert (held["spec_hash"], held["content_hash"]) == (record["spec_hash"], record["content_hash"])

    @pytest.mark.parametrize("dependency", ['{ path = "../shown" }', '{ git = "../shown" }', '{ git = "../shown", mode = "results" }'])
    def test_a_pinned_table_keeps_its_description_and_tags(self, work, shown, store, dependency):
        """Its name, description and tags ride in its record, beside the bundle: never in definition.json, whose hash they would move."""
        taken = snapshot.make(shown, store=store, made_at=MADE_AT[0], ask=False).snapshot
        assert (taken.assets["table/t"]["description"], taken.assets["table/t"]["tags"]) == ("Table 2", ["Rates", "Short Term"])
        reader = _reader(work, dependency, of="acme/shown")
        lock.pin(reader, store)
        document = json.loads((reader / "chartbook.lock").read_text(encoding="utf-8"))
        jsonschema.validate(document, json.loads(lock.schema_path().read_text(encoding="utf-8")))
        pinned = lock.read_lock(reader).assets["acme/shown:table/t"]
        assert (pinned["spec_hash"], pinned["content_hash"]) == (taken.assets["table/t"]["spec_hash"], taken.assets["table/t"]["content_hash"])
        meta = tables.load("acme/shown:table/t", project_dir=reader).meta
        assert (meta["name"], meta["description"], meta["tags"]) == ("t", "Table 2", ["Rates", "Short Term"])

    def test_a_retitled_table_keeps_its_hashes(self, shown):
        before = hashing.hash_table(load_manifest(shown)["tables"]["t"], shown)
        text = SHOWN.replace('description = "Table 2"', 'description = "Table Two"\nname = "Second"')
        (shown / "chartbook.toml").write_text(text, encoding="utf-8", newline="\n")
        after = hashing.hash_table(load_manifest(shown)["tables"]["t"], shown)
        assert (before[0], before[1].content_hash) == (after[0], after[1].content_hash)

    def test_what_only_presents_a_table_is_not_its_definition(self):
        entry = {"path": "./t.csv", "key_col": "k", "units": {"a": "pct"}}
        same = {**entry, "tags": ["Rates"], "description": "Table 2", "name": "Two"}
        assert hashing.table_definition_dict(entry) == hashing.table_definition_dict(same)
        assert hashing.table_definition_dict(entry) != hashing.table_definition_dict({**entry, "units": {"a": "bp"}})

    def test_tags_are_hashed_as_the_manifest_check_writes_them(self):
        raw = {"path": "./c.html", "tags": ["rates", "short term"]}
        assert hashing.hash_asset_spec("chart", raw) == hashing.hash_asset_spec("chart", {**raw, "tags": ["Rates", "Short Term"]})


class TestResultsModeReadsOnlyWhatItPins:
    """A results pin of a path dependency refuses uncommitted changes only to what it reads from git (spec §5)."""

    def _pin(self, work):
        return lock.pin(_reader(work, '{ path = "../shown", mode = "results" }', of="acme/shown"), FolderStore(work / "store"))

    def test_a_redrawn_display_does_not_stop_it(self, work, shown):
        _redraw(shown, "two")
        report = self._pin(work)
        assert not [event for event in report.events if event.status == "unreachable"]
        assert _events(report, "pinned") == {"acme/shown:table/t"}

    def test_an_included_manifest_of_charts_alone_does_not_stop_it(self, work, shown):
        (shown / "inc" / "charts.toml").write_text('[charts.c]\npath = "./_output/other.html"\n', encoding="utf-8", newline="\n")
        assert not [event for event in self._pin(work).events if event.status == "unreachable"]

    @pytest.mark.parametrize(
        "rel, text",
        [
            ("tables/t.toml", "beta = { value = 0.5 }\n"),
            ("inc/charts.toml", '[claims.c]\nbody = "x"\ndata = { a = 1 }\n'),
            ("chartbook.toml", SHOWN + "\n# edited\n"),
        ],
    )
    def test_what_it_reads_does(self, work, shown, rel, text):
        (shown / rel).write_text(text, encoding="utf-8", newline="\n")
        said = [event for event in self._pin(work).events if event.status == "unreachable"]
        assert said and rel in said[0].detail


class TestTheDisplayOfAPin:
    """A pin from git keeps a git-tracked display file in the snapshot it makes (made_by = "pin"), never in the lockfile (spec §3.2)."""

    @pytest.mark.parametrize("dependency", ['{ git = "../shown", mode = "results" }', '{ git = "../shown" }'])
    def test_tables_path_gives_the_tracked_display(self, work, shown, store, dependency):
        reader = _reader(work, dependency, of="acme/shown")
        lock.pin(reader, store)
        assert tables.path("acme/shown:table/t", project_dir=reader).read_text(encoding="utf-8").startswith("\\begin{tabular}{l}one")
        assert '"display"' not in (reader / "chartbook.lock").read_text(encoding="utf-8")
        held = [snapshot.read(path) for path in store.pinned_snapshot_files()]
        assert [taken.assets["table/t"]["display"]["path"] for taken in held] == ["./paper/t.tex"]

    def test_a_display_redrawn_at_a_new_commit_is_kept_though_the_bundle_is_not_new(self, work, shown, store):
        snapshot.make(shown, store=store, made_at=MADE_AT[0], ask=False)  # holds the bundle, and the first display
        _redraw(shown, "two")
        _commit(shown, "Redraw")
        reader = _reader(work, '{ git = "../shown", mode = "results" }', of="acme/shown")
        lock.pin(reader, store)
        assert tables.path("acme/shown:table/t", project_dir=reader).read_text(encoding="utf-8").startswith("\\begin{tabular}{l}two")
        plan = lock.plan_gc(store)
        assert [taken.commit for taken, _ in plan.pinned_kept] == [lock.read_lock(reader).dependencies[0]["location"]["commit"]]
        assert not plan.pinned_delete

    def test_a_pin_again_makes_no_new_snapshot(self, work, shown, store):
        reader = _reader(work, '{ git = "../shown", mode = "results" }', of="acme/shown")
        lock.pin(reader, store)
        lock.update(reader, store=FolderStore(store.root))
        assert len(FolderStore(store.root).pinned_snapshot_files()) == 1
