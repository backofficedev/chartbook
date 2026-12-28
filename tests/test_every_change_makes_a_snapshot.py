"""``chartbook snapshot`` sees every change to what a pipeline makes, and nothing where there is none.

A new version of only a model's scores once made no snapshot. Here each file that git does not
keep and that an asset names, whatever kind of asset it is, is changed alone. ``snapshot`` then makes a snapshot that has the new bytes, and
typed again makes none. The files are found on the disk of ``tests/every_command.py``, so a new kind of asset there is in this too.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.every_command import Computer, Line


#: Put into a JSON file: a model's scores are kept in the snapshot's record, by their names
ANOTHER = b"another_of_them"


def _made(folder: Path) -> list[Path]:
    """The files of a project that git leaves out: what its build made."""
    listed = subprocess.run(
        ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "-z"], cwd=folder, check=True, capture_output=True,
    ).stdout.decode("utf-8")
    parts = [Path(name) for name in listed.split("\0") if name]
    return sorted(path for path in parts if path.parts[0] in ("_data", "_output") and "__pycache__" not in path.parts)


def _change(file: Path, pool: Path) -> bytes:
    """Give a file other bytes that its format allows; those."""
    if file.suffix == ".parquet":
        frames = [frame for frame in sorted(pool.glob("*/part-0.parquet")) if frame.read_bytes() != file.read_bytes()]
        shutil.copyfile(frames[0], file)
    elif file.suffix == ".json":
        said = json.loads(file.read_text(encoding="utf-8"))
        file.write_text(json.dumps({**said, ANOTHER.decode(): 0.25}), encoding="utf-8", newline="\n")
    elif file.suffix == ".csv":
        shutil.copyfile(next(frame for frame in sorted(pool.glob("*.csv")) if frame.read_bytes() != file.read_bytes()), file)
    else:
        file.write_bytes(file.read_bytes() + b"\n<!-- another -->\n")
    return file.read_bytes()


def _snapshots(computer: Computer) -> list:
    return sorted(path.parent.parent for kind in ("snapshots", "increments") for path in computer.team.glob(f"{kind}/*/*/_chartbook/snapshot.json"))


@pytest.mark.parametrize("where", ["study", "up"])
def test_each_file_changed_alone_is_in_the_next_snapshot(computer, where):
    snapshot, wrong, tried = Line("snapshot --as-is --store team", where=where), [], 0
    folder = computer.here / where
    for name in _made(folder):
        first = computer.run(snapshot)
        assert first.code == 0, first.said
        before = _snapshots(computer)
        content, tried = _change(folder / name, computer.root / "pool"), tried + 1
        ended = computer.run(snapshot)
        new = [one for one in _snapshots(computer) if one not in before]
        if "Output lock check failed" in ended.said and not new:
            computer.put_back()
            continue  # seen, and stopped for it
        if ended.code or len(new) != 1:
            wrong.append(f"{name} was changed, and `chartbook snapshot` made {len(new)} snapshots: {ended.said.strip()[-300:]}")
        elif not any(content in (held := file.read_bytes()) or ANOTHER in held for file in new[0].rglob("*") if file.is_file()):
            wrong.append(f"{name} was changed, and the new snapshot does not have what it is now")
        elif computer.run(snapshot).code or len(_snapshots(computer)) != len(before) + 1:
            wrong.append(f"{name}: the same snapshot was made a second time")
        computer.put_back()
    assert tried >= 3 and not wrong, "\n".join(wrong)
