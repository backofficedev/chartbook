"""Found by a fourth pass over catalog builds, each by trying it.

- A `[pipelines."ID"]` note naming a repository (or a first commit) that no snapshot of the ID is of hid the
  pipeline: its page said it had no snapshot, `ls` listed no assets, and nothing said why.
- A snapshot missing an object, searched for in several stores, was said as "The store a: …, b: … does not have".
"""

from types import SimpleNamespace

import pytest

from chartbook.hubs import selected_snapshots


def _taken(repository, first_commit, commit):
    return SimpleNamespace(
        pipeline="acme/rem", repository=repository, first_commit=first_commit, commit=commit,
        made_at="2026-12-05T120000Z", stamp="2026-12-05T120000Z",
    )


FOUND = [_taken("https://github.com/acme/rem", "a" * 40, "b" * 40)]


def test_a_note_naming_no_claiming_repository_is_said():
    with pytest.raises(ValueError) as raised:
        selected_snapshots(FOUND, "acme/rem", repository="https://github.com/acme/rem-old")
    said = str(raised.value)
    assert "'https://github.com/acme/rem-old' is of none of the projects that have this ID." in said
    assert "github.com/acme/rem" in said


def test_a_first_commit_naming_none_is_said():
    with pytest.raises(ValueError, match="is of none of the projects that have this ID"):
        selected_snapshots(FOUND, "acme/rem", first_commit="c" * 40)


def test_a_note_naming_the_repository_keeps_its_snapshots():
    assert selected_snapshots(FOUND, "acme/rem", repository="https://github.com/acme/rem") == FOUND


def test_a_note_is_not_said_to_be_wrong_while_a_store_is_away():
    """The review found: the repository the note names may have its snapshots in the store that is away."""
    assert selected_snapshots(FOUND, "acme/rem", repository="https://github.com/acme/rem-old", complete=False) == []


def test_the_first_line_says_the_whole_of_it():
    """`catalog open` shows the first line alone: it says what is wrong, and does not end in a colon."""
    with pytest.raises(ValueError) as raised:
        selected_snapshots(FOUND, "acme/rem", repository="https://github.com/acme/rem-old")
    assert str(raised.value).splitlines()[0].endswith("is of none of the projects that have this ID.")


def test_read_whole_knows_a_store_that_is_away():
    from chartbook.hubs import read_whole

    assert read_whole(SimpleNamespace(not_reached=lambda: []))
    assert not read_whole(SimpleNamespace(not_reached=lambda: ["a"]))
    assert not read_whole(SimpleNamespace(not_reached=lambda: []), unreadable=[("x", "y")])


def test_a_note_for_a_pipeline_with_no_snapshot_is_no_error():
    assert selected_snapshots([], "acme/rem", repository="https://github.com/acme/rem-old") == []


def test_ls_lists_assets_with_no_names_by_id_alone(tmp_path, monkeypatch):
    """`ls` said "Unknown" for each asset of a snapshot with no index; the reference says they are listed by ID."""
    from click.testing import CliRunner

    from chartbook.cli import main
    from tests.test_pre_release_0_6_0_audit_21 import _a_newest_snapshot_with_no_index

    _a_newest_snapshot_with_no_index(tmp_path, monkeypatch)
    result = CliRunner().invoke(main, ["ls"])
    assert result.exit_code == 0, result.output
    assert "Unknown" not in result.output
    assert "acme/upstream\n  dataframe/dataframe_0\n" in result.output
