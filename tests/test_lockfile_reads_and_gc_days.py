"""A lockfile that is not one ChartBook wrote is refused with what to do, and ``store gc --keep-days`` takes a number of days."""

import json
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import config, lock
from chartbook.cli import main

COMMIT = "175e7840125cef1fa2b8dda71ea43583190bed1a"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path.resolve() / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path.resolve() / "cache"))
    return tmp_path.resolve() / "store"


def _document(**asset_fields) -> dict:
    asset = {
        "kind": "Dataframe",
        "version": "chartbook/v1",
        "id": "rates:treasury",
        "ref": {"pipeline": "rates", "kind": "dataframe", "name": "treasury"},
        "pipeline": "rates",
        "location": {"kind": "file", "path": "./_data/treasury.parquet"},
        "content_hash": "sha256:" + "0" * 64,
        "size_bytes": 825,
    }
    asset.update(asset_fields)
    return {
        "schema": lock.SCHEMA,
        "root": "acme/forecast",
        "records": [
            {
                "kind": "Pipeline",
                "version": "chartbook/v1",
                "id": "acme/forecast",
                "dependencies": [{
                    "id": "rates",
                    "via": "path",
                    "location": {"kind": "path", "path": "../rates", "commit": COMMIT},
                    "snapshot": "2026-12-05T06:34:24.354637Z",
                }],
            },
            asset,
        ],
    }


def _forecast(folder: Path, lockfile_text: str) -> Path:
    folder.mkdir(parents=True)
    (folder / "chartbook.toml").write_text(
        tomli_w.dumps({
            "project": {"id": "acme/forecast"},
            "dependencies": {"rates": {"path": "../rates"}},
            "dataframes": {"outlook": {"path": "./_data/outlook.parquet", "docs": "d"}},
        }),
        encoding="utf-8",
        newline="\n",
    )
    (folder / lock.LOCK_FILE).write_text(lockfile_text, encoding="utf-8", newline="\n")
    return folder


class TestAnAssetRecordThatIsNotOneChartBookWrote:
    @pytest.mark.parametrize("field_name", ["ref", "location"])
    def test_refused_by_the_reader_with_what_to_do(self, field_name):
        with pytest.raises(lock.LockError, match=f"its record of 'rates:treasury' has a {field_name} that is not an object"):
            lock._lock_from_document(_document(**{field_name: "x"}), "chartbook.lock")

    @pytest.mark.parametrize("field_name", ["ref", "location"])
    @pytest.mark.parametrize("arguments", [["pin", "--check"], ["pin"], ["path", "rates:dataframe/treasury"]])
    def test_no_command_ends_in_a_traceback(self, store, tmp_path, monkeypatch, field_name, arguments):
        """Was an AttributeError out of `pin`, `pin --check`, `path` (and `store gc`, through the lockfile's note)."""
        folder = _forecast(tmp_path.resolve() / "forecast", json.dumps(_document(**{field_name: "x"})))
        monkeypatch.chdir(folder)
        result = CliRunner().invoke(main, arguments)
        assert result.exit_code == 1, result.output
        assert result.exception is None or isinstance(result.exception, SystemExit), repr(result.exception)
        assert "restore it from git, or remove it and run `chartbook pin`" in result.output


class TestALockfileThatIsNotJson:
    def test_a_merge_conflict_says_how_to_take_one_side(self, tmp_path):
        text = json.dumps(_document(), indent=2)
        path = tmp_path / lock.LOCK_FILE
        path.write_text(f"<<<<<<< HEAD\n{text}\n=======\n{text}\n>>>>>>> other\n", encoding="utf-8", newline="\n")
        with pytest.raises(lock.LockError) as raised:
            lock.read_lock(path)
        said = str(raised.value)
        assert said.startswith(f"Cannot read {path}: ")
        assert "the marks a git merge leaves" in said and "`git checkout --theirs chartbook.lock`" in said

    def test_a_file_cut_short_says_to_restore_it(self, tmp_path):
        path = tmp_path / lock.LOCK_FILE
        path.write_text(json.dumps(_document())[:40], encoding="utf-8", newline="\n")
        with pytest.raises(lock.LockError, match=r"restore it from git, or remove it and run `chartbook pin`"):
            lock.read_lock(path)


class TestKeepDays:
    @pytest.mark.parametrize("days", ["nan", "NaN"])
    def test_nan_is_refused(self, store, days):
        """`--keep-days nan` passed the range check and kept nothing for its age, as `--keep-days 0` does."""
        result = CliRunner().invoke(main, ["store", "gc", "--keep-days", days, "--dry-run"])
        assert result.exit_code == 2, result.output
        assert "is not a number of days" in result.output

    def test_a_number_of_days_is_taken(self, store):
        result = CliRunner().invoke(main, ["store", "gc", "--keep-days", "1.5", "--dry-run"])
        assert result.exit_code == 0, result.output
