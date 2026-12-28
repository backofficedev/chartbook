"""The life of a project over months in git: dependencies that get another name, branches switched between, and what is not to be lost on the way."""

import json
from pathlib import Path

import pytest
import tomli_w

from chartbook import config, lock
from tests.test_two_coauthors import _chartbook, _commit, _csv, _project


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(config.STORE_ENV_VAR, str(tmp_path / "store"))
    monkeypatch.setenv(config.CACHE_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv(config.GIT_CACHE_ENV_VAR, str(tmp_path / "git"))
    monkeypatch.setenv("CHARTBOOK_TRUST", "all")
    return tmp_path.resolve()


class TestADependencyByAnotherName:
    """The key is this project's name for another one: naming it anew moves no pin."""

    @pytest.fixture
    def down(self, work) -> Path:
        """A project pinned at the first of two snapshots of ``acme/up``."""
        up = _project(work / "up", {
            "project": {"id": "acme/up", "lock_outputs": False}, "dataframes": {"d": {"path": "./_o/d.csv", "date_col": "date"}},
            "models": {"m": {"path": "./_o/m.bin", "aliases": {}}}, "scripts": {"build": "echo built > built.log"},
        }, "/_o/\n*.log\n")
        (up / "_o" / "d.csv").write_text(_csv(3), encoding="utf-8")
        (up / "_o" / "m.bin").write_bytes(b"one")
        _commit(up)
        assert _chartbook(up, "snapshot", "--as-is").exit_code == 0
        down = _project(work / "down", {"project": {"id": "acme/down"}, "dependencies": {"acme/up": {}}})
        assert _chartbook(down, "lock", "inputs").exit_code == 0
        _commit(down)
        (up / "_o" / "d.csv").write_text(_csv(3, "z"), encoding="utf-8")
        (up / "more.txt").write_text("more", encoding="utf-8")
        _commit(up)
        assert _chartbook(up, "snapshot", "--as-is").exit_code == 0
        return down

    def _name(self, down: Path, **dependencies) -> None:
        (down / "chartbook.toml").write_text(
            tomli_w.dumps({"project": {"id": "acme/down"}, "dependencies": dependencies}), encoding="utf-8", newline="\n"
        )

    @staticmethod
    def _pins(down: Path) -> dict:
        locked = lock.read_lock(down)
        assert locked is not None
        assert all(not lock.mixed_said(entry, locked.assets_of(entry["id"]).values()) for entry in locked.dependencies)
        return {entry["id"]: (entry["location"].get("commit"), {r["ref"]["name"]: r["content_hash"] for r in locked.assets_of(entry["id"]).values()})
                for entry in locked.dependencies}

    @pytest.mark.parametrize("entry", [{"id": "acme/up"}, {"path": "../up"}], ids=["by its ID", "by its folder"])
    def test_its_pins_go_with_it(self, down, entry):
        had = self._pins(down)["acme/up"]
        self._name(down, rates=entry)
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 0, told.output
        assert "It was acme/up in chartbook.lock: the pins are the ones it had." in told.output
        assert self._pins(down) == {"rates": had}
        assert "chartbook.lock is unchanged." in _chartbook(down, "lock", "inputs").output
        assert _chartbook(down, "lock", "inputs", "--update").exit_code == 0
        assert self._pins(down)["rates"] != had

    def test_the_answer_for_a_program_says_so(self, down):
        self._name(down, rates={"id": "acme/up"})
        events = json.loads(_chartbook(down, "lock", "inputs", "--json").stdout)["result"]["events"]
        assert {"status": "renamed", "dependency": "rates", "detail": "acme/up"}.items() <= events[0].items()

    def test_a_first_read_after_it_reads_the_pin(self, down, monkeypatch):
        from chartbook import data

        self._name(down, rates={"id": "acme/up"})
        monkeypatch.chdir(down)
        assert data.load("rates:d").collect().columns == ["date", "y"]

    def test_a_slip_in_the_name_lets_no_pin_go(self, down):
        had = self._pins(down)["acme/up"]
        self._name(down, **{"acme/upp": {}})
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 1 and "acme/up: no longer a dependency; its pins stay until acme/upp can be pinned" in told.output
        self._name(down, **{"acme/up": {}})
        assert _chartbook(down, "lock", "inputs").exit_code == 0
        assert self._pins(down) == {"acme/up": had}

    def test_one_taken_out_is_let_go(self, down):
        self._name(down)
        told = _chartbook(down, "lock", "inputs")
        assert told.exit_code == 0 and "its pins are let go" in told.output and lock.read_lock(down) is None

    def test_a_repository_whose_pin_is_a_snapshots_is_not_built(self, down):
        """Its pins are in the store and stay: a build of it, which may cost much, would be read by nothing."""
        (down / "chartbook.toml").write_text(tomli_w.dumps({
            "project": {"id": "acme/down"}, "dependencies": {"acme/up": {"git": "../up"}}, "scripts": {"build": "echo ok"},
        }), encoding="utf-8", newline="\n")
        told = _chartbook(down, "run")
        assert told.exit_code == 0 and "acme/up: build" not in told.output, told.output
        assert "it stays pinned where it was" in told.output
