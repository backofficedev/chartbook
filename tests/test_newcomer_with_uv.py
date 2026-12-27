"""What a newcomer who works with uv ran into."""

from types import SimpleNamespace

import pytest

from chartbook import indexdiff
from chartbook.cli import _bare_name_in_stores, _unpinnable_bare_name


def _stored(ids=(), unreachable=()):
    return SimpleNamespace(ids=list(ids), unreachable=list(unreachable), where="/store")


def test_a_declared_dependency_is_not_called_unpinnable_while_a_store_is_away():
    declared = {"bike_share": {}}
    assert _unpinnable_bare_name(declared, "bike_share", _stored(unreachable=["class"])) is None
    assert "cannot be pinned" in _unpinnable_bare_name(declared, "bike_share", _stored())


def test_a_name_that_cannot_be_told_offers_no_id_that_may_not_exist():
    with pytest.raises(ValueError, match="once every store can be read") as refused:
        _bare_name_in_stores("bike_share", _stored(unreachable=["class"]), None)
    assert "`chartbook add SCOPE/" not in str(refused.value)


def _words(before, after):
    def record(columns):
        return {"kind": "Dataframe", "id": "p:d", "columns": [{"name": c, "type": "Int64"} for c in columns]}

    changed = indexdiff.diff({"records": [record(before)]}, {"records": [record(after)]}).changed
    return indexdiff.column_words(changed[0])


def test_a_history_names_the_columns_that_came_and_went():
    assert _words(["date", "trips"], ["date", "rides"]) == ["new column rides", "column gone: trips"]
    assert _words(["date"], ["date", *"abcdefg"]) == ["new columns a, b, c, d, e and 2 more"]


def test_crsp_data_on_a_python_its_package_has_no_pandas_for_is_refused(tmp_path, capfd):
    from pathlib import Path

    from cookiecutter.exceptions import FailedHookException
    from cookiecutter.main import cookiecutter

    asked = {"project_slug": "mine", "environment_manager": "uv", "include_crsp_stock": True}
    with pytest.raises(FailedHookException):
        cookiecutter(str(Path(__file__).parent.parent / "template"), no_input=True, output_dir=str(tmp_path), extra_context={**asked, "python_version": "3.14"})
    assert "leave out the CRSP data" in capfd.readouterr().out
    cookiecutter(str(Path(__file__).parent.parent / "template"), no_input=True, output_dir=str(tmp_path), extra_context={**asked, "python_version": "3.13"})
    assert (tmp_path / "mine").is_dir()


@pytest.mark.parametrize("answer, manager, said", [
    ("3.9", "uv", "3.10 or later"), ("abc", "uv", "is not a Python version"), ("python3.11", "pip", "is not a Python version"),
    ("3.14", "conda", "Choose Python 3.13 or earlier"), ("3.14", "uv", None), ("3.10", "pixi", None),
])
def test_the_template_takes_a_python_that_its_packages_have(tmp_path, capfd, answer, manager, said):
    from pathlib import Path

    from cookiecutter.exceptions import FailedHookException
    from cookiecutter.main import cookiecutter

    def made():
        cookiecutter(str(Path(__file__).parent.parent / "template"), no_input=True, output_dir=str(tmp_path),
                     extra_context={"project_slug": "mine", "python_version": answer, "environment_manager": manager})

    if said is None:
        made()
        assert (tmp_path / "mine").is_dir()
        return
    with pytest.raises(FailedHookException):
        made()
    assert said in capfd.readouterr().out and not (tmp_path / "mine").exists()


def test_a_date_with_nine_decimals_is_a_number_on_every_python():
    from chartbook.writers.react import _number

    days = [_number(f"2024-01-0{n}T00:00:00.000000000") for n in (1, 2)]
    assert None not in days and 82000 < days[1] - days[0] < 91000
    assert _number("2024-01-01T00:00:00.5Z") == pytest.approx(days[0] + 0.5)


def test_an_expiration_date_is_read_alike_on_every_python():
    from chartbook.check import parse_expiration

    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        parse_expiration("20301231")
    assert str(parse_expiration("2030-12-31")) == str(parse_expiration("2030-12-31T10:00:00")) == "2030-12-31"


@pytest.mark.parametrize("version, line, said", [
    ((3, 10, 1), "uv tool upgrade chartbook-cli", "uv tool upgrade --python 3.13 chartbook-cli"),
    ((3, 12, 1), "uv tool upgrade chartbook-cli", "upgrade ChartBook's (`uv tool upgrade chartbook-cli`)"),
])
def test_a_newer_duckdb_file_says_what_to_type(monkeypatch, version, line, said):
    from chartbook import _installs, snapshot

    pytest.importorskip("duckdb")
    monkeypatch.setattr(_installs, "install_line", lambda **asked: line)
    monkeypatch.setattr(snapshot.sys, "version_info", version)
    assert said in snapshot._said_unread("p", [("p:d", "version number 69")])
