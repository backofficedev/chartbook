"""Two commands at once end as they do one after the other, whichever goes first (nine past bugs: an edit, a claim, a note or a site's files lost).

One is held at one of its writes, in this process, while the other runs in a process of its own until it has ended or waits for a lock. So the
moment is chosen, and is the same each time. What is left must be what the one after the other leaves, in either order, or what one of them
leaves where the other was refused in words.
"""

from __future__ import annotations

import json
import re

import pytest

from chartbook import tomlfile
from tests.every_command import COMMANDS, OF_THE_MOMENT, WRITES, Beside, Computer, Line, sampled

#: Each two at once, and how many moments of the first are tried
PAIRS = [
    ("claims write claim/slope --set slope=0.43", "claims write claim/slope --set other=1", 3),
    ("tables write fit --set beta=0.5", "tables write fit --set se=0.1", 3),
    ("review add claim/slope --scope text --verdict approved --set reviewer=Ann", "review add claim/slope --scope text --verdict approved --set reviewer=Ben", 3),
    ("link acme/up ../up", "add acme/lone", 2),
    ("add acme/lone", "lock inputs --update", 3),
    ("lock inputs --update", "add acme/lone", 3),
    ("lock outputs --update", "lock outputs", 2),
    ("catalog disable acme/lone", "catalog disable acme/up", 3),
    ("catalog enable acme/off", "store add more {here}/more", 3),
    ("store remove team", "store move acme/lone --to team", 2),
    ("store move acme/lone --to team", "store move acme/lone --to team", 3),
    ("store gc --yes --keep-days 0", "store gc --undo --yes", 3),
    ("store gc --yes --keep-days 0", "store gc --yes --keep-days 0", 3),
    ("store gc --undo --yes", "store gc --undo --yes", 3),
    ("snapshot --store team", "store gc --yes --keep-days 0", 3),
    ("snapshot --store team", "snapshot --store team", 3),
    ("store import {here}/bundle --store team", "store import {here}/bundle --store team", 3),
    ("trust --forget", "trust {here}/lone", 3),
    ("run", "lock inputs --update", 2),
    ("run", "run", 2),
    ("docs build -f", "docs build -f", 2),
    ("publish", "publish", 2),
    ("export tex out.tex", "export tex out.tex", 2),
    ("create-data-glimpses", "create-data-glimpses", 2),
    ("catalog build", "catalog build", 1),
    ("restore", "restore", 3),
]
#: Commands that are in no pair, each with why
ALONE = {
    "charts draw": "writes each file whole, and the same one each time",
    "config": "writes one setting, of which the last is right",
    "init": "makes a folder that must not be there",
    "install agents": "writes files that are the same each time",
    "install claude-skill": "writes files that are the same each time",
    "store export": "writes to a folder that must be a new one",
    "store forget": "removes notes one by one",
    "store own": "writes one note",
    "upgrade": "is run once",
}

def test_every_command_that_writes_is_in_a_pair_or_says_why_not():
    named = [name for name in COMMANDS for first, second, _ in PAIRS for line in (first, second) if f"{line} ".startswith(f"{name} ")]
    writes = {name for name, lines in COMMANDS.items() if any(line in WRITES for line in lines)}
    assert not writes - set(named) - set(ALONE), "Give each of these a pair in PAIRS, or a reason in ALONE"
    assert not set(ALONE) - set(COMMANDS) and not set(ALONE) & set(named)


def _left(computer: Computer) -> dict:
    """What a command leaves, in a form that two runs share: each file that is not as it was, with what it says but for what is of the moment."""
    found = {}
    for plain, names in computer.changed_files().items():
        snapshot = re.match(r"([^*]*)/(?:snapshots|increments)/([^/]+)/\*_\*/", plain)
        if snapshot:
            # Whether it is kept whole or as an increment goes by the sizes of all, which are not the same on every system.
            # computer.snapshots() reads each one whole
            found[f"a snapshot of {snapshot[2]} in {snapshot[1]}"] = {"a snapshot"}
            continue
        found[plain] = set()  # two snapshots of the same are one here: neither takes anything from the other
        for name in names:
            file = computer.here / name
            if not file.exists():
                found[plain].add("gone")
            elif file.suffix in (".toml", ".json", ".lock"):
                text = file.read_text(encoding="utf-8")
                held = tomlfile.loads(text) if file.suffix == ".toml" else json.loads(text)
                found[plain].add(OF_THE_MOMENT.sub("*", json.dumps(held, sort_keys=True, default=str)))
            else:
                found[plain].add(file.read_bytes() if file.suffix in (".csv", ".parquet") else "a file")
    return found


@pytest.mark.parametrize(("one", "other", "moments"), PAIRS, ids=lambda value: str(value).replace("{here}/", ""))
def test_two_at_once_end_as_one_after_the_other(computer, one, other, moments):
    where = "lone" if one in ("restore", "lock outputs --update") else "study"
    one, other = Line(one, where=where), Line(other, where=where)
    ways, writes = {}, 0
    for name, lines in {"one, other": (one, other), "other, one": (other, one), "one": (one,), "other": (other,)}.items():
        for number, line in enumerate(lines):
            ended = computer.run(line)
            assert not ended.crash, ended.crash
            if number == 0:
                assert ended.code == 0, ended.said
                writes = writes or len(ended.wrote)
        ways[name] = _left(computer)
        computer.put_back()
    wrong = []
    for number in sampled(writes, moments + 1)[1:] or [1]:  # before the first, nothing of it is there yet
        beside = []

        def start(seen, event, path):
            if seen == number:
                beside.append(Beside(computer, other))
                beside[0].ended_or_waits()

        first = computer.run(one, act=start)
        assert beside, f"chartbook {one.args} made fewer writes than the last time"
        second = beside[0].ended(other)
        where = f"at write {number} ({first.wrote[number - 1]})"
        wrong += [f"{where}: {ended.crash}" for ended in (first, second) if ended.crash]
        allowed = ["one, other", "other, one"] + (["other"] if first.code else []) + (["one"] if second.code else [])
        left = _left(computer)
        if left not in [ways[way] for way in allowed]:
            close = min((ways[way] for way in allowed), key=lambda way: len([name for name in way.keys() | left.keys() if way.get(name) != left.get(name)]))
            differ = [f"{name}: {left.get(name)!r:.300}, and not {close.get(name)!r:.300}" for name in sorted(close.keys() | left.keys()) if close.get(name) != left.get(name)]
            wrong.append(f"{where}, exit {first.code} and {second.code}: {differ[:4]}: {first.said[-300:]!r} {second.said[-300:]!r}")
        try:
            computer.snapshots()
        except AssertionError as error:
            wrong.append(f"{where}: {error}")
        computer.put_back()
    assert not wrong, "\n".join([f"chartbook {one.args}, held while chartbook {other.args} ran:", *wrong])
