"""What a command that is killed, or meets a full disk, leaves: nothing that stops the next command."""

import errno
import os
import subprocess
import time

import pytest
from click.testing import CliRunner

from chartbook import lock, scaffold, snapshot
from chartbook.cli import main

LEFT = "chartbook.lock.0123456789abcdef0123456789abcdef.tmp"


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    folder = tmp_path / "p"
    folder.mkdir()
    (folder / "chartbook.toml").write_text('[project]\nid = "acme/p"\nname = "P"\n', encoding="utf-8", newline="\n")
    for arguments in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "a"]):
        subprocess.run(["git", *arguments], cwd=folder, check=True)
    monkeypatch.chdir(folder)
    return folder


@pytest.mark.parametrize("name", [LEFT, LEFT.replace(".lock", ".toml"), LEFT.replace(".lock", ".links.toml")])
def test_what_a_killed_write_left_is_no_change_of_the_project(pipeline, name):
    (pipeline / name).write_text("{", encoding="utf-8")
    assert snapshot.uncommitted(pipeline) == []


@pytest.mark.parametrize("name", ["chartbook.lock.tmp", "chartbook.lock.old", "my-" + LEFT])
def test_a_file_of_the_projects_own_is_one(pipeline, name):
    (pipeline / name).write_text("{", encoding="utf-8")
    assert snapshot.uncommitted(pipeline) == [f"?? {name}"]


def test_the_next_write_clears_an_old_one_and_not_one_of_a_write_at_work(pipeline):
    old, new = pipeline / LEFT, pipeline / LEFT.replace("0123", "4567")
    for file in (old, new):
        file.write_text("{", encoding="utf-8")
    long_ago = time.time() - 2 * 3600
    os.utime(old, (long_ago, long_ago))
    lock._write_in_its_place(pipeline / "chartbook.toml", '[project]\nid = "acme/p"\nname = "Q"\n')
    assert not old.exists() and new.exists()


@pytest.mark.parametrize("stop", [KeyboardInterrupt(), OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))])
def test_an_init_stopped_while_it_writes_leaves_no_folder(tmp_path, monkeypatch, stop):
    from cookiecutter import generate

    real, written = generate.generate_file, []

    def stops(*args, **kwargs):
        if len(written) == 5:
            raise stop
        written.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(generate, "generate_file", stops)
    with pytest.raises(type(stop)):
        scaffold.render(tmp_path, no_input=True)
    assert len(written) == 5 and list(tmp_path.iterdir()) == []


def test_add_on_a_full_disk_says_what_is_left_to_do(pipeline, monkeypatch):
    real, writes = lock._write_in_its_place, []

    def full_after_the_first(path, text):
        writes.append(path)
        if len(writes) > 1:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
        real(path, text)

    monkeypatch.setattr(lock, "_write_in_its_place", full_after_the_first)
    result = CliRunner().invoke(main, ["add", "acme/other", "--commit", "0123456789ab"])  # no snapshot of it: refused, and taken out again
    assert len(writes) == 2, result.output
    assert not isinstance(result.exception, OSError), result.output
    assert "Delete it there yourself" in result.output
