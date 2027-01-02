"""A project that is copied, cloned, moved, asked twice or left with a program's own files in it is the same project: its reviews hold, and every command says what it said.

A review ended when Python left a ``__pycache__`` in a folder that the asset names as its code, and another when the folder was read through a link.
Here each such thing is done to a project whose every asset is reviewed, built, pinned and published, and all that it says is compared with what it
said before. What is no change at all is a list; one more is one more line.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import tomli_w
from click.testing import CliRunner

from chartbook import hashing, tomlfile
from chartbook.cli import main
from chartbook.refs import KIND_TABLES
from chartbook.reviews import scopes_of
from tests.every_command import without_times
from tests.fixtures import use_site
from tests.sites import commit, notebook, put

TABLES = {
    "dataframes": 'path = "_data/rates.csv"\ndate_col = "day"\n[dataframes.one.series.rate]\nname = "The rate"',
    "charts": 'path = "_output/curve.html"\ndepends_on = ["dataframe/one"]',
    "tables": 'path = "tables/fit.csv"\nkey_cols = ["model"]',
    "models": 'path = "_output/ar.json"\nmetrics_path = "_output/scores.json"',
    "notebooks": 'path = "_output/look.ipynb"',
    "claims": 'body = "The rate is [1.5 pct](#rate)."\ndata_path = "claims/one.toml"\ndepends_on = ["dataframe/one", "table/one"]',
    "notes": 'path = "notes/one.md"',
    "files": 'path = "_data/filing.txt"',
}
FILES = {
    "README.md": "# Rates\n\nAs of today.\n", ".gitignore": ".chartbook/\n__pycache__/\n.DS_Store\n.ipynb_checkpoints/\n",
    "src/fit.py": "def fit():\n    return 1.5\n", "src/more/settings.py": "WINDOW = 120\n", "build.py": "print('built')\n",
    "_data/rates.csv": "day,rate\n2026-01-01,1.25\n2026-01-02,1.5\n", "_data/filing.txt": "A filing.\nOf two lines.\n",
    "_output/curve.html": "<div>A curve</div>\n", "_output/ar.json": '{"beta": 0.5}\n', "_output/scores.json": '{"r2": 0.25}\n',
    "_output/look.ipynb": notebook("# A look"), "tables/fit.csv": "model,rmse\nar,23.5\n", "claims/one.toml": 'rate = { value = 1.5, unit = "pct" }\n',
    "notes/one.md": "# A note\n\nThe rate is [1.5 pct](cb:claim/one#rate).\n",
}
#: What asks how the project stands. Each is asked twice
ASKS = ("audit", "audit note/one", "audit --json", "review ls", "review ls --json", "run --check", "lineage --check", "lineage --json", "lock outputs --check")


def _ask(folder: Path) -> dict[str, str]:
    """All that the commands say of the project in *folder*, without where it is and when that was."""
    said = {}
    for args in ASKS:
        ended = CliRunner().invoke(main, [*args.split(), "--project-dir", str(folder)])
        assert ended.exception is None or isinstance(ended.exception, SystemExit), f"chartbook {args}: {ended.exception!r}"
        text = ended.output
        spelled = {str(folder), os.path.realpath(folder), folder.as_posix()}
        for where in sorted({*spelled, *(json.dumps(one)[1:-1] for one in spelled)}, key=len, reverse=True):
            text = text.replace(where, "HERE")
        # After the folder, whose own name may have digits that read as a time
        said[args] = f"exit {ended.exit_code}\n{without_times(text)}"
    return said


@pytest.fixture(scope="module")
def project(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("reviewed") / "rates"
    assert sorted(TABLES) == sorted(KIND_TABLES.values()), "a kind of asset with no asset here"
    for name, text in FILES.items():
        put(folder, name, text)
    put(folder, "chartbook.toml", '[project]\nid = "acme/rates"\nname = "Rates"\ncode = ["src", "build.py"]\n' + "".join(
        f'[{table}.one]\nname = "One"\n{said}\n' if table not in ("notes", "files") else f"[{table}.one]\n{said}\n" for table, said in TABLES.items()))
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=folder, check=True)
    commit(folder)
    for args in ["lock outputs", *(f"review add {kind}/one --scope {scope} --verdict approved --set reviewer=Maya" for kind in KIND_TABLES for scope in scopes_of(kind))]:
        ended = CliRunner().invoke(main, [*args.split(), "--project-dir", str(folder)])
        assert ended.exit_code == 0, f"chartbook {args}: {ended.output}"
    commit(folder)
    return folder


def _clone(folder: Path, to: Path, *settings: str) -> Path:
    """A clone, with the built files and the data that git may not have."""
    subprocess.run(["git", "-c", "core.autocrlf=false", *settings, "clone", "-q", str(folder), str(to)], check=True, capture_output=True)
    return to


def _as_on_windows(folder: Path, to: Path) -> Path:
    return _clone(folder, to, "-c", "core.autocrlf=true")


def _copied(folder: Path, to: Path) -> Path:
    return Path(shutil.copytree(folder, to.with_name("Küste & more files")))


def _moved_further_in(folder: Path, to: Path) -> Path:
    (to / "a" / "b").mkdir(parents=True)
    return Path(shutil.move(str(folder), str(to / "a" / "b" / "rates")))


def _through_a_link(folder: Path, to: Path) -> Path:
    to.symlink_to(folder, target_is_directory=True)
    return to


def _a_worktree(folder: Path, to: Path) -> Path:
    subprocess.run(["git", "-c", "core.autocrlf=false", "worktree", "add", "-q", "--detach", str(to)], cwd=folder, check=True, capture_output=True)
    return to


def _left_by_programs(folder: Path, to: Path) -> Path:
    """What Python, macOS and Jupyter leave in a folder of code."""
    for inside in ("src", "src/more", "notes", "claims", "tables", ""):
        for name in ("__pycache__/fit.cpython-313.pyc", "__pycache__/settings.py", ".DS_Store", ".ipynb_checkpoints/fit-checkpoint.py"):
            put(folder, f"{inside}/{name}".lstrip("/"), "left\n")
    return folder


def _open_in_an_editor(folder: Path, to: Path) -> Path:
    """What vim and Emacs have beside a file that is open, or that they saved: no .gitignore need name them."""
    for name in (".fit.py.swp", ".fit.py.swo", "fit.py~", ".#fit.py", "#fit.py#"):
        put(folder, f"src/{name}", "open\n")
    return folder


def _touched(folder: Path, to: Path) -> Path:
    for file in folder.rglob("*"):
        if file.is_file() and ".git" not in file.parts:
            os.utime(file, (1_900_000_000, 1_900_000_000))
            os.chmod(file, 0o755)
    return folder


def _no_change(folder: Path, to: Path) -> Path:
    return folder


NO_CHANGE = {
    "asked a second time": _no_change, "cloned": _clone, "cloned as on Windows": _as_on_windows, "copied": _copied, "moved": _moved_further_in,
    "read through a link": _through_a_link, "another worktree": _a_worktree, "files that programs leave": _left_by_programs, "open in an editor": _open_in_an_editor,
    "touched": _touched,
}


#: What needs a repository: the rest is done to a folder with none too, where ChartBook finds the code for itself
OF_GIT = ("cloned", "cloned as on Windows", "another worktree")


@pytest.mark.parametrize("what, git", [(what, git) for what in NO_CHANGE for git in ("in a repository", "in none") if git != "in none" or what not in OF_GIT])
def test_what_is_no_change_changes_nothing_that_is_said(project, tmp_path, what, git):
    folder = Path(shutil.copytree(project, tmp_path / "rates", symlinks=True, ignore=None if git == "in a repository" else shutil.ignore_patterns(".git")))
    # And what was not approved is not, wherever it is read
    _review(folder, "text", "note", "rejected", "Ben")
    _review(folder, "text", "file", "rejected", "Ben")
    if git == "in a repository":
        commit(folder)
    before = _ask(folder)
    assert "reviewed by Maya (ai, approved), Ben (ai, rejected)" in before["audit note/one"], before["audit note/one"]
    assert "out of date" not in before["audit"] and "reviewed by Maya" in before["audit"], before["audit"]
    if what == "read through a link" and sys.platform == "win32":
        pytest.skip("a symlink takes a right that few accounts have there")
    after = _ask(NO_CHANGE[what](folder, tmp_path / "there"))
    if what == "cloned as on Windows":
        before, after = _of_reviews(before), _of_reviews(after)
    assert after == before, "\n".join(f"chartbook {args}:\n- {line}" for args in before for line in _differ(before[args], after[args]))


def _of_reviews(said: dict) -> dict:
    """How the reviews stand. The data is of other bytes there, which the other lines say."""
    return {args: text for args, text in said.items() if args.startswith("review ls")}


def _review(folder: Path, scope: str, kind: str, verdict: str, who: str) -> None:
    ended = CliRunner().invoke(main, ["review", "add", f"{kind}/one", "--scope", scope, "--verdict", verdict, "--set", f"reviewer={who}", "--project-dir", str(folder)])
    assert ended.exit_code == 0, ended.output


#: Who recorded it in the checkout on Windows: this ChartBook names the text with LF, and those before 0.9.2 its bytes as they are there
RECORDED = {"now": ("text", None), "by 0.9.1": ("value", "its bytes")}


@pytest.mark.parametrize("by", RECORDED)
@pytest.mark.parametrize("verdict, stands", [("rejected", "not_approved"), ("approved", "reviewed")])
def test_a_verdict_given_on_windows_stands_on_every_system(project, tmp_path, by, verdict, stands):
    """Git writes a note with CRLF there. A rejection of it was lost on a Mac, and the approval from before it counted again."""
    there = _as_on_windows(project, tmp_path / "windows")
    for kind in ("note", "file"):
        name = f"{kind}s/one.md" if kind == "note" else "_data/filing.txt"
        assert b"\r\n" in (there / name).read_bytes()
        _review(there, "text", kind, verdict, "Ben")
        scope, as_it_is = RECORDED[by]
        if as_it_is:
            file = next(file for file in (there / "reviews").rglob("*.toml") if f"{kind}/one" in file.read_text(encoding="utf-8"))
            said = tomlfile.read(file)["review"]
            said[-1] = {"asset": said[-1]["asset"], "scope": scope, "target_hash": hashing.hash_path(there / name).content_hash, "reviewer": "Ben", "reviewer_type": "ai", "verdict": verdict, "reviewed_at": said[-1]["reviewed_at"]}
            put(there, file.relative_to(there).as_posix(), tomli_w.dumps({"review": said}))
    commit(there)
    for folder in (there, _clone(there, tmp_path / "mac")):
        badges = {one["id"]: one["review"]["state"] for one in _site(folder) if one.get("review")}
        assert {kind: badges[f"acme/rates:{kind}/one"] for kind in ("note", "file")} == dict.fromkeys(("note", "file"), stands), folder.name
        found = {one["id"]: one for one in json.loads(CliRunner().invoke(main, ["review", "ls", "--json", "--project-dir", str(folder)]).output)["result"]["assets"]}
        for kind in ("note", "file"):
            one = found[f"acme/rates:{kind}/one"]
            assert {r["fields"]["reviewer"]: r["fields"]["verdict"] for r in one["current_text"] + one["current_numbers"]} == {"Maya": "approved", "Ben": verdict}, folder.name


def _site(folder: Path) -> list:
    use_site(writer="react")
    ended = CliRunner().invoke(main, ["docs", "build", "--project-dir", str(folder)])
    assert ended.exit_code == 0, ended.output
    return json.loads((folder / "docs" / "site.js").read_text(encoding="utf-8").partition("=")[2].rstrip().rstrip(";"))["records"]


@pytest.mark.parametrize("held, is_text", [
    (b"one\ntwo\n", True), (b"one\r\ntwo\r\n", True), (b"one\r\ntwo\n", True), (b"", True), ("Zürich\n".encode(), True), ("Zürich\n".encode("latin-1"), True),
    (b"\xef\xbb\xbfone\r\n", True), (b"one\rtwo\n", False), (b"one\r", False), (b"%PDF\x00\r\n", False), ("one\r\n".encode("utf-16"), False),
    (b"x" * (2 ** 20 - 1) + b"\r\n", True),
])
def test_the_words_of_a_text_have_one_hash_however_its_lines_end(tmp_path, held, is_text):
    """And a file that is no text is its bytes."""
    (tmp_path / "it").write_bytes(held)
    found = hashing.path_as_text(tmp_path / "it")
    as_lf = held.replace(b"\r\n", b"\n")
    assert bool(found) == is_text
    if is_text:
        assert found == tuple(hashing.format_hash(hashlib.sha256(one).hexdigest()) for one in (as_lf, as_lf.replace(b"\n", b"\r\n")))


def _differ(one: str, other: str) -> list[str]:
    was, now = one.splitlines(), other.splitlines()
    return [f"before: {line}" for line in was if line not in now] + [f"after: {line}" for line in now if line not in was]
