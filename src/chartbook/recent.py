"""What was worked on lately: each pipeline's recent commits, for a catalog's front page.

A catalog is built from the store, and the store knows when each snapshot
was made. Work committed and never snapshotted is not there, and with
agents committing in many repositories that is most of it. So the catalog
also reads git, where it can, in this order:

1. **A folder on this machine.** One the trust record names
   (``~/.chartbook/trust.toml``) whose repository is the snapshot's, by its
   first commit or its remote, read at the pipeline's place in it. Every
   branch and worktree, unpushed commits included. No network.
2. **The repository's remote**, when ``[catalog] recent = "remote"``: the
   address the newest snapshot recorded, fetched into the git cache
   (``~/.chartbook/git``). Uses the network.
3. **The snapshots** in the store: always there.

Set on each machine, never in ``chartbook.toml``::

    [catalog]
    recent = "local"      # "local" (the default), "remote" (local, then the remote), "snapshots"
    recent_days = 7       # the window the front page opens with
    recent_count = 10     # how many pipelines "last worked on" lists

What is read is each commit's date, short hash and first line: a site built
with ``"local"`` or ``"remote"`` shows those to whoever reads it, unpushed
work included. ``"snapshots"`` shows only what the store already does.
"""

from __future__ import annotations

import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

#: Where a pipeline's recent work may be read from, the settings' word for each
SOURCES = ("local", "remote", "snapshots")
DEFAULT_SOURCE = "local"
DEFAULT_DAYS = 7
DEFAULT_COUNT = 10
#: Commits further back than this are not sent: the page's longest window
LOOKBACK_DAYS = 90
#: At most this many commits of one pipeline
MOST_COMMITS = 200
#: Seconds a fetch of a remote may take before the snapshots are said instead
FETCH_TIMEOUT = 120
_SUBJECT_LONGEST = 200
_GIT_TIMEOUT = 30
_FIELD, _RECORD = "\x1f", "\x1e"
_COMMIT = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?\Z")


def settings() -> dict:
    """``[catalog] recent``, ``recent_days`` and ``recent_count`` from this machine's settings, checked.

    Each key is the user's (``~/.chartbook/settings.toml``), else the
    organization's (:func:`chartbook.config.get_system_settings_path`), else
    the default. A value of the organization's file that cannot be used is
    warned about and passed over, as every fault of that file is: it must
    not stop every catalog build on the machine.

    :returns: ``{"source", "days", "count"}``.
    :raises ValueError: If the user's file sets one to what it cannot be;
        the message names the file.
    """
    import warnings

    from chartbook.config import (
        get_global_settings_path,
        get_system_settings_path,
        read_global_settings,
        read_settings,
        read_system_settings,
    )

    read_settings()  # a fault of the user's file stops here, naming it; one of the organization's is said there
    user = read_global_settings().get("catalog")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # said once already, by read_settings
        system = read_system_settings().get("catalog")
    user = user if isinstance(user, dict) else {}
    system = system if isinstance(system, dict) else {}

    rules = (
        ("recent", DEFAULT_SOURCE, lambda v: isinstance(v, str) and v in SOURCES,
         f"must be one of {', '.join(repr(s) for s in SOURCES)}"),
        ("recent_days", DEFAULT_DAYS, lambda v: _whole(v, LOOKBACK_DAYS),
         f"must be a whole number from 1 to {LOOKBACK_DAYS}"),
        ("recent_count", DEFAULT_COUNT, lambda v: _whole(v, 100), "must be a whole number from 1 to 100"),
    )
    chosen = {}
    for key, default, fits, rule in rules:
        if key in user:
            if not fits(user[key]):
                raise ValueError(f"{get_global_settings_path()}: [catalog] {key} {rule}, not {user[key]!r}.")
            chosen[key] = user[key]
        elif key in system and not fits(system[key]):
            warnings.warn(
                f"{get_system_settings_path()}: [catalog] {key} {rule}, not {system[key]!r}. It is ignored.",
                stacklevel=2,
            )
            chosen[key] = default
        else:
            chosen[key] = system.get(key, default)
    return {"source": chosen["recent"], "days": chosen["recent_days"], "count": chosen["recent_count"]}


def _whole(value: object, most: int) -> bool:
    """Whether a setting is a whole number from 1 to *most* (``true`` is not one)."""
    return not isinstance(value, bool) and isinstance(value, int) and 1 <= value <= most


def _utc(text: object) -> Optional[str]:
    """A date as git or a snapshot writes it, in UTC as ``YYYY-MM-DDTHH:MM:SSZ``; None if it is not one."""
    if not isinstance(text, str):
        return None
    try:
        when = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _worktree_heads(where: list[str]) -> list[str]:
    """The commit each worktree of a repository is at, this one's included: a detached one is on no branch."""
    from chartbook.identity import _git_environment

    try:
        result = subprocess.run(
            ["git", *where, "worktree", "list", "--porcelain"], capture_output=True, text=True,
            timeout=_GIT_TIMEOUT, env=_git_environment(), encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    heads = []
    for line in result.stdout.splitlines():
        name, _, value = line.partition(" ")
        if name == "HEAD" and _COMMIT.match(value) and value not in heads:
            heads.append(value)
    return heads


def git_log(where: list[str], subdirectory: str = "") -> Optional[list[dict]]:
    """The commits on every branch and worktree that touch a part of a repository, newest first; None if git cannot say.

    Each commit is dated when it was written (its author date), not when it
    was last rebased or cherry-picked: a branch of August rebased today is
    August's work.

    :param where: What tells git the repository: ``["-C", folder]`` or ``["--git-dir=…"]``.
    :param subdirectory: The pipeline's folder within it, ``/`` between parts; empty for all of it.
    """
    from chartbook.identity import _git_environment

    command = [
        # Branches, tags, remote branches and each worktree's HEAD (an agent's detached worktree among them):
        # not --all, which reads a stash, git notes and what filter-branch, bisect or a rebase left in refs/
        "git", *where, "log", "--branches", "--tags", "--remotes", *_worktree_heads(where), f"-n{MOST_COMMITS}",
        f"--format=%H{_FIELD}%aI{_FIELD}%s{_RECORD}",
    ]
    if subdirectory:
        command += ["--", f":(top,literal){subdirectory}"]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=_GIT_TIMEOUT,
            env=_git_environment(), encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    commits = []
    for line in result.stdout.split(_RECORD):
        parts = line.strip("\r\n").split(_FIELD)
        at = _utc(parts[1]) if len(parts) == 3 else None
        if at is None or not _COMMIT.match(parts[0]):
            continue
        commits.append({"commit": parts[0], "at": at, "subject": parts[2].strip()[:_SUBJECT_LONGEST]})
    return commits


def _kept(commits: list[dict], now: datetime) -> list[dict]:
    """The commits worth sending, newest first: those of the lookback, else the newest whatever its age."""
    # A date to come is a clock that was wrong: such a commit is as new as now, not new for ever
    latest = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    commits = [{**c, "at": min(c["at"], latest)} for c in commits]
    commits = sorted({c["commit"]: c for c in commits}.values(), key=lambda c: c["at"], reverse=True)
    since = (now - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    kept = [c for c in commits if c["at"] >= since]
    return kept or commits[:1]


def local_folders() -> list[tuple]:
    """Each repository a folder of the trust record is in, once: ``(folder, its checkout)``."""
    from chartbook.config import read_trust
    from chartbook.identity import checkout_of

    try:
        entries = read_trust()
    except ValueError:
        return []
    found, seen = [], set()
    for entry in entries:
        if entry.get("kind") != "pipeline" or not entry.get("path"):
            continue
        folder = Path(entry["path"])
        if not folder.is_dir():
            continue
        checkout = checkout_of(folder)
        if checkout is None or checkout.common_dir in seen:
            continue
        seen.add(checkout.common_dir)
        found.append((folder, checkout))
    return found


def same_repository(checkout, taken) -> bool:
    """Whether a folder on this machine is in the repository a snapshot was made in.

    As :func:`chartbook.identity.same_pipeline_checked_out` says it: by the
    remote where both have one, so that two repositories made from one
    template (one first commit, two remotes) are two; by the first commit
    where either has none.
    """
    from chartbook.identity import repository_key

    key = repository_key(taken.repository) if taken.repository else ""
    if key and checkout.address:
        return checkout.address == key
    return bool(taken.first_commit) and checkout.first_commit == taken.first_commit


def _moved_on(newest: Iterable) -> set:
    """The pipelines whose newest snapshot has a newer one under another ID at the same place: the same folder of one repository, told as :func:`same_repository` tells them.

    Each snapshot's repository is worked out once, and only snapshots that
    share a place and a repository (or a first commit, where one names no
    repository) are compared: a catalog of thousands of pipelines stays quick.
    """
    from chartbook.identity import repository_key

    by_key: dict = {}
    by_first: dict = {}
    keyed = []
    for taken in newest:
        if taken is None:
            continue
        key = repository_key(taken.repository) if taken.repository else ""
        place = taken.subdirectory or ""
        keyed.append((taken, key, place))
        if key:
            by_key.setdefault((place, key), []).append((taken, key))
        if taken.first_commit:
            by_first.setdefault((place, taken.first_commit), []).append((taken, key))
    moved = set()
    for taken, key, place in keyed:
        alike = by_key.get((place, key), []) if key else []
        # by first commit only where one of the two names no repository, as same_repository has it
        alike = alike + [(o, k) for o, k in by_first.get((place, taken.first_commit), []) if not (key and k)]
        if any(other.pipeline != taken.pipeline and other.made_at > taken.made_at for other, _ in alike):
            moved.add(taken.pipeline)
    return moved


def _from_snapshots(own: Iterable) -> list[dict]:
    return [
        {"commit": t.commit, "at": _utc(t.made_at), "subject": ""}
        for t in own
        if isinstance(t.commit, str) and _COMMIT.match(t.commit) and _utc(t.made_at)
    ]


def _fetched(repository: str, git_cache) -> Optional[Path]:
    """The git cache's bare clone of a repository, brought up to date; None if it cannot be reached."""
    from chartbook.gitcache import GitError, default_git_cache

    try:
        return (git_cache or default_git_cache()).fetch(repository, timeout=FETCH_TIMEOUT)
    except (GitError, ValueError, OSError):
        return None


def recent_work(records: list[dict], store, source: str = DEFAULT_SOURCE, git_cache=None, now=None) -> dict:
    """Each pipeline's recent commits, by its ID: where they were read, and the commits, newest first.

    :param records: The index's records; its Pipeline records with ``snapshots`` are read.
    :param store: The store the snapshots are in.
    :param source: How far to look: one of :data:`SOURCES`.
    :param git_cache: Where ``"remote"`` fetches to; the user's git cache when None.
    :returns: ``{id: {"source": "local" | "remote" | "snapshots", "repository": a web address or "",
        "commits": [{"commit", "at", "subject"}, ...]}}``.
    """
    from chartbook import snapshot as snapshots
    from chartbook.identity import web_link

    now = now or datetime.now(timezone.utc)
    pipelines = [
        r for r in records if r.get("kind") == "Pipeline" and isinstance(r.get("snapshots"), list) and r["snapshots"]
    ]
    if not pipelines:
        return {}
    try:
        found, _ = snapshots.readable_snapshots(store)
    except Exception:  # noqa: BLE001 - what the store cannot say, the front page goes without
        found = []
    by_pipeline: dict = {}
    for taken in found:
        by_pipeline.setdefault(taken.pipeline, []).append(taken)
    folders = local_folders() if source in ("local", "remote") else []
    fetched: dict = {}
    result = {}
    owned = {}
    for record in pipelines:
        listed = {(s.get("commit"), s.get("made_at")) for s in record["snapshots"] if isinstance(s, dict)}
        own = [t for t in by_pipeline.get(record["id"], []) if (t.commit, t.made_at) in listed]
        owned[record["id"]] = (own, max(own, key=lambda t: t.made_at, default=None))
    moved_ids = _moved_on(newest for _, newest in owned.values()) if source in ("local", "remote") else set()
    for record in pipelines:
        own, newest = owned[record["id"]]
        repository = web_link(newest.repository) if newest is not None and newest.repository else ""
        subdirectory = (newest.subdirectory or "") if newest is not None else ""
        # A pipeline whose ID changed (it got a remote, or a [project] id) goes on under the new one, at the same
        # place of the same repository: that place's commits since are the new ID's, and the old one has its snapshots
        moved = newest is not None and newest.pipeline in moved_ids
        commits, read_from = None, "snapshots"
        if newest is not None and source in ("local", "remote") and not moved:
            for folder, checkout in folders:
                if same_repository(checkout, newest):
                    # none at the pipeline's place: it has moved in the repository since, and the snapshots say more
                    commits = git_log(["-C", str(folder)], subdirectory) or None
                    if commits:
                        read_from = "local"
                        break
        if commits is None and source == "remote" and repository and not moved:
            if repository not in fetched:
                fetched[repository] = _fetched(repository, git_cache)
            if fetched[repository] is not None:
                commits = git_log([f"--git-dir={fetched[repository]}"], subdirectory) or None
                if commits:
                    read_from = "remote"
        if commits is None:
            commits = _from_snapshots(own)
        result[record["id"]] = {"source": read_from, "repository": repository, "commits": _kept(commits, now)}
    return result
