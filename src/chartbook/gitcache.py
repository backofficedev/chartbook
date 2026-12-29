"""Fetching a ``git`` dependency: clones kept under ``~/.chartbook/git/``.

A dependency may be a git repository instead of a directory::

    [dependencies]
    "ftsfr/ref_data" = { git = "https://gitlab.example.org/ftsfr/ref_data", rev = "v1.2" }

To pin it, ChartBook needs the repository's files at one commit on this
disk. This module gets them there and nothing more. From then on the
checkout is a directory like any ``path`` dependency's, and pinning treats
it as one.

::

    ~/.chartbook/git/
      repos/gitlab.example.org/ftsfr/ref_data.git       one bare clone per repository
      checkouts/gitlab.example.org/ftsfr/ref_data/
        4f2a91c0…/                                      one checkout per commit
      work/gitlab.example.org/ftsfr/ref_data/
        4f2a91c0…/                                      a copy to build in, if run

Three steps, each its own method, because only the first uses the network:

``fetch``
    Bring the bare clone up to date with the repository.
``resolve``
    Turn a ``rev`` (a branch, a tag, a commit, or nothing for the default
    branch) into the full hash of one commit. Looks only at the clone.
``checkout``
    Write that commit's files into its own directory, if they are not
    there. Looks only at the clone.

ChartBook runs the ``git`` on your ``PATH``, so whatever lets you clone the
repository by hand lets ChartBook: SSH keys, credential helpers, a proxy.
A URL is handed to git on each call and is never written into the clone's
configuration, so a token in a URL does not end up on disk here, and a URL
is shown without its credentials in every message.

**A clone has what the repository commits, and no more.** Built data is
usually git-ignored, so a pipeline fetched this way has its code and its
manifest and, typically, none of its data. What a ``git`` dependency
declares and does not commit is "not built", exactly as for a ``path``
dependency that has not been run. ``chartbook lock inputs`` does not run it.

``chartbook run`` does. It makes a **working copy** of the commit, which
is the same files and writable, and runs the dependency's ``build`` there
(:meth:`GitCache.work_copy`), once. What that build produces can then be
pinned. A file in the copy says the build has finished (:func:`is_built`).
A dependency that has a working copy is pinned from it, since it holds
everything the checkout does and whatever was built besides. The checkout
itself is never written to.

**A checkout's bytes are the commit's, on every machine.** What is pinned
of a ``git`` dependency is hashed from these files, and a lockfile made on
one machine is met from the repository on another. So the cache's git
changes no line ending as it writes a file, whatever this user's or this
system's git configuration says (:data:`SAME_BYTES`): Git for Windows sets
``core.autocrlf=true``, and a committed CSV then had other bytes there, and
another hash. What the repository's own ``.gitattributes`` asks for is the
repository's, the same for everyone, and is done.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Union

from chartbook.config import get_git_cache_path
from chartbook.identity import strip_url_credentials
from chartbook.replacing import rename_when_let

#: Where bare clones are, under the cache's root.
REPOS_DIR = "repos"

#: Where checkouts are: one directory per repository, one inside it per commit.
CHECKOUTS_DIR = "checkouts"

#: Where working copies are: laid out like the checkouts, and writable. A
#: working copy is where ``chartbook run`` runs a git dependency's build.
WORK_DIR = "work"

#: A file in a working copy that says a build has finished there. It is
#: inside the copy, so it goes when the copy goes.
BUILT_MARKER = ".chartbook-built"

#: The ref a clone keeps the repository's default branch under, so that a
#: dependency with no ``rev`` has something to mean.
DEFAULT_REF = "refs/chartbook/default"

#: The transports git may use for a dependency. Git's ``ext::`` transport
#: runs a command; a manifest must not be able to ask for it.
ALLOWED_PROTOCOLS = "file:git:http:https:ssh"

#: What keeps a checkout's bytes those of its commit, whatever this user's or this system's git
#: configuration says: no line ending is changed for the system (``core.autocrlf``), and a file the
#: repository's own ``.gitattributes`` marks as text gets ``\n``, not this system's line ending
#: (``core.eol``, which is ``\r\n`` on Windows by default). A git configuration given on the command line
#: comes before every file's and before ``GIT_CONFIG_*`` in the environment.
SAME_BYTES = ("-c", "core.autocrlf=false", "-c", "core.eol=lf")

#: A file under the cache's root that is never made, given as this user's file of git attributes
#: (``core.attributesFile``): theirs may say ``*.csv text eol=crlf`` of every repository, and is not read.
NO_ATTRIBUTES = "no-git-attributes"

#: Security hardening flags passed to every git invocation so untrusted
#: repositories cannot trigger hooks, templates, submodules, or fsmonitor.
#: (Note: ``core.symlinks`` is intentionally NOT forced to ``false`` for
#: regular checkouts because turning committed symlinks into plain text files
#: would hide symlink escapes from ``outside`` path checks; bare-git blob
#: reads reject ``120000`` symlinks explicitly in :meth:`GitCache.read_blobs`.)
HARDENED_GIT = (
    "-c", "core.hooksPath=",
    "-c", "init.templateDir=",
    "-c", "submodule.recurse=false",
    "-c", "core.fsmonitor=false",
)

#: git as the cache runs it. A clone of a local repository is kept under a
#: folder named after that repository's own path, so its files' paths can be
#: longer than the 260 characters Windows otherwise allows a path.
GIT = ("git", *(("-c", "core.longpaths=true") if os.name == "nt" else ()), *HARDENED_GIT, *SAME_BYTES)

_FULL_COMMIT = re.compile(r"^[0-9a-f]{40}\Z")
_HEX = re.compile(r"^[0-9a-f]{7,40}\Z")
# What a revision may be: a branch, a tag or a commit. It is handed to git
# as an argument, so it must never be able to read as an option.
_REV = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*\Z")
_READ_ONLY = stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH
# git@host:owner/name, or host:owner/name. Not C:\repo, which is a path.
_SCP_LIKE = re.compile(r"^(?:[^@/\s]+@)?([^:/\s]{2,}):(?![/\\])(.+)\Z")


#: What git takes from the environment about which repository it is in. A
#: git hook sets some of them; none may reach a command on another repository.
GIT_LOCATION_VARIABLES = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX",
})


def check_git_url(url: str) -> str:
    """Refuse a repository URL that git could read as something else.

    :returns: The URL, unchanged.
    :raises ValueError: If it is empty, starts with ``-`` (git would take it
        for an option), or asks for a transport that runs a command.
    """
    text = url.strip() if isinstance(url, str) else ""
    if not text or text.startswith("-") or "::" in text.split("/", 1)[0]:
        raise ValueError(
            f"{url!r} is not a repository ChartBook will fetch. Give a URL "
            f"(https://…, ssh://…, git@host:owner/name) or a path."
        )
    return url


def local_url(url: str, base_dir: Union[str, Path]) -> str:
    """Make a repository that is a path on this disk an absolute one.

    ``git = "../ref_data"`` in a manifest is relative to that manifest. A
    URL with a scheme, or in the ``host:path`` form, is returned as it is.
    """
    text = url.strip()
    if "://" in text or _SCP_LIKE.match(text):
        return url
    return os.path.abspath(os.path.join(base_dir, os.path.expanduser(text)))


def check_rev(rev: Optional[str]) -> Optional[str]:
    """Refuse a revision that is not a plain branch, tag or commit name.

    :returns: The revision, unchanged.
    :raises ValueError: If it could be read as an option or an expression.
    """
    if rev is not None and not (isinstance(rev, str) and _REV.match(rev)):
        raise ValueError(
            f"{rev!r} is not a revision ChartBook will ask git for. A rev is a "
            f"branch, a tag or a commit: letters, digits, '.', '_', '/' and "
            f"'-', not starting with '-'."
        )
    return rev


class GitError(Exception):
    """Raised when git cannot do what a ``git`` dependency needs."""


@dataclass(frozen=True)
class Checkout:
    """A repository's files at one commit, on this disk.

    Attributes:
        url: The repository's URL, without credentials.
        rev: The revision that was asked for, or None for the default
            branch.
        commit: The full hash of the commit it resolved to.
        path: The directory the files are in.
    """

    url: str
    rev: Optional[str]
    commit: str
    path: Path


def _paths_ignore_case() -> bool:
    """Whether one folder's path may be written in either case: on Windows."""
    return os.name == "nt"


def _staging_name() -> str:
    """The name of a folder a checkout or a clone is made in before it is renamed to its own.

    Shorter than the commit or the clone's name it becomes, so that no file
    in it is past Windows' limit when the same file in place would not be.
    """
    return f".{uuid.uuid4().hex[:8]}.tmp"


def _remove_staging(folder: Path) -> None:
    """Remove a folder made on the way, its read-only files too, as far as it can be.

    git's objects are read-only, and Windows does not remove a read-only
    file: each is made writable and tried again. What still cannot be
    removed is left; it is a temporary folder no one reads.
    """

    top = os.path.abspath(folder)

    def writable_then_again(function, path, _error):
        if function not in (os.unlink, os.remove, os.rmdir):
            return  # a folder that could not be listed: left
        try:
            if os.path.abspath(path) != top:
                os.chmod(os.path.dirname(path), stat.S_IRWXU)  # what holds it, on POSIX: in the staging folder
            if not os.path.islink(path):
                os.chmod(path, stat.S_IRWXU if os.path.isdir(path) else stat.S_IWRITE | stat.S_IREAD)
            function(path)
        except OSError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(folder, onexc=writable_then_again)
    else:
        shutil.rmtree(folder, onerror=writable_then_again)


def _not_a_device(name: str) -> str:
    """A name with ``_`` before it where Windows reads it as a device's (``con``, or ``aux.js``: with any extension); else as it is."""
    from chartbook.store import _RESERVED_ON_WINDOWS

    stem = name.lower().partition(".")[0]
    return f"_{name}" if stem in _RESERVED_ON_WINDOWS else name


def repository_slug(url: str) -> Path:
    """A relative path for a repository, made from its URL: ``host/owner/name``.

    The same repository reached two ways (``https://host/a/b.git``,
    ``git@host:a/b``) gets one path, and so one clone. A repository on this
    disk goes under ``local/``, by its folder's name and a short hash of its
    whole path: the path in full would make one in the cache longer than
    the 260 characters Windows lets git work in. Nothing of a URL's user
    name or password is in it, and no component can climb out of the
    cache. A port stays, as
    ``host_8443``, and a component with a character that is not kept gets
    a short hash of itself, so that two different repositories never share
    a clone. So does one that Windows would not take as a folder's name
    (``con``, ``aux.js``, one ending in ``.``), as :func:`chartbook.store.pipeline_folder`
    names a pipeline's folder.
    """
    text = strip_url_credentials(url.strip())
    scp_like = _SCP_LIKE.match(text)
    with_scheme = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://(?:[^@/]*@)?([^/:]*)(?::(\d+))?/(.*)\Z", text)
    if with_scheme and not text.lower().startswith("file:"):
        host, port, path = with_scheme.group(1), with_scheme.group(2), with_scheme.group(3)
        if port:
            host = f"{host}_{port}"
    elif scp_like and "://" not in text:
        host, path = scp_like.group(1), scp_like.group(2)
    else:
        host, path = "local", re.sub(r"^file://", "", text)
    path = re.sub(r"\.git/?$", "", path.rstrip("/"), flags=re.IGNORECASE)
    if host == "local":
        # One folder: its name, and a hash of the whole path written one
        # way: with /, so that C:\\repos\\x, C:/repos/x and file:///C:/repos/x
        # are one repository; on Windows, whose paths are one in any case,
        # in lower case, as a terminal may give c:\\ where another gives C:\\
        whole = re.sub(r"[/\\]+", "/", path)
        if re.match(r"^/[A-Za-z]:", whole):
            whole = whole[1:]
        if _paths_ignore_case() or re.match(r"^[A-Za-z]:", whole):
            whole = whole.lower() if _paths_ignore_case() else whole[0].lower() + whole[1:]
        name = next((part for part in reversed(whole.split("/")) if part and set(part) != {"."}), "repository")
        digest = hashlib.sha256(whole.encode("utf-8")).hexdigest()[:8]
        return Path("local", _not_a_device(re.sub(r"[^A-Za-z0-9._-]", "_", name)) + "~" + digest)
    components = [host, *re.split(r"[/\\]+", path)]
    safe = []
    for part in components:
        if not part or set(part) == {"."}:
            continue
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", part)
        if cleaned != part or _not_a_device(cleaned) != cleaned or cleaned.endswith("."):
            cleaned = _not_a_device(cleaned) + "~" + hashlib.sha256(part.encode("utf-8")).hexdigest()[:8]
        safe.append(cleaned)
    return Path(*safe) if safe else Path("local", "repository")



def _names_a_missing_head(said: str, url: str, repo) -> bool:
    """Whether git's error is of the remote's HEAD, and not only of a URL or a folder whose name holds "HEAD".

    git says "couldn't find remote ref HEAD" in every language with the word
    as it is; a repository named ``HEADLINES`` failing for another reason is
    not fetched twice.
    """
    import re

    for named in sorted({url, strip_url_credentials(url), str(repo)}, key=len, reverse=True):
        if named:
            said = said.replace(named, "")
    return re.search(r"\bHEAD\b", said) is not None

class GitCache:
    """The clones and checkouts that ``git`` dependencies are fetched into.

    :param root: The cache's directory. It need not exist yet.
    """

    def __init__(self, root: Union[str, Path]):
        self.root = Path(os.path.abspath(Path(root).expanduser()))

    def __repr__(self) -> str:
        return f"GitCache({str(self.root)!r})"

    def repo_path(self, url: str) -> Path:
        """Where the bare clone of a repository is, or would be."""
        slug = repository_slug(url)
        return self.root / REPOS_DIR / slug.parent / (slug.name + ".git")

    def checkout_path(self, url: str, commit: str) -> Path:
        """Where a repository's files at one commit are, or would be.

        :raises ValueError: If *commit* is not a full commit hash.
        """
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        return self.root / CHECKOUTS_DIR / repository_slug(url) / commit

    def find(self, url: str, commit: str) -> Optional[Path]:
        """A checkout that is already here, without running git; else None."""
        path = self.checkout_path(url, commit)
        return path if path.is_dir() else None

    def work_path(self, url: str, commit: str) -> Path:
        """Where the working copy of a repository at one commit is, or would be.

        :raises ValueError: If *commit* is not a full commit hash.
        """
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        return self.root / WORK_DIR / repository_slug(url) / commit

    def find_work(self, url: str, commit: str) -> Optional[Path]:
        """A working copy that is already here, without running git; else None."""
        path = self.work_path(url, commit)
        return path if path.is_dir() else None

    def files(self, url: str, commit: str) -> Optional[Path]:
        """The best copy of a commit's files that is on this disk; else None.

        The working copy if there is one, because it has what was built in
        it as well as what was committed; otherwise the checkout.
        """
        return self.find_work(url, commit) or self.find(url, commit)

    def work_copy(self, url: str, commit: str) -> Path:
        """Make a writable copy of a commit's files, if there is none yet.

        This is where a ``git`` dependency's build is run. It starts as the
        checkout's files and keeps whatever a build writes into it, so a
        second run finds the first one's work. One working copy is shared
        by every project of this user that depends on that commit.

        :returns: The working copy's directory.
        :raises GitError: If the clone does not have the commit.
        """
        final = self.work_path(url, commit)
        if final.is_dir():
            return final
        source = self.checkout(url, commit)
        final.parent.mkdir(parents=True, exist_ok=True)
        staging = final.with_name(_staging_name())  # shorter than the commit: Windows refuses a path of 260 or more
        try:
            shutil.copytree(source, staging, symlinks=True)
            for folder, _, names in os.walk(staging):
                for name in names:
                    file = os.path.join(folder, name)
                    if not os.path.islink(file):
                        os.chmod(file, os.stat(file).st_mode | stat.S_IWUSR)
            try:
                rename_when_let(staging, final)
            except OSError:
                if not final.is_dir():
                    raise
        finally:
            if staging.exists():
                _remove_staging(staging)
        return final

    def _git(self, *arguments: str, url: Optional[str] = None, env=None, timeout: Optional[float] = None) -> str:
        """Run git, and return what it printed. Never shows a URL's credentials.

        With a *timeout*, git that has not finished by then is stopped (a
        :class:`GitError`), and no credential helper may wait for a person.
        """

        def shown(text: str) -> str:
            if url:
                text = text.replace(url, strip_url_credentials(url))
                stripped = url.strip()
                if stripped != url:
                    text = text.replace(stripped, strip_url_credentials(stripped))
            return re.sub(
                r"[A-Za-z][A-Za-z0-9+.-]*://[^@/\s'\"]+@",
                lambda m: strip_url_credentials(m.group(0)),
                text,
            )

        environment = {
            # Not where a git hook's environment says the repository is: this
            # runs on the cache's own clones, and must never touch the user's
            **{k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARIABLES},
            # Fail, do not wait for someone to type a password
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": ALLOWED_PROTOCOLS,
            # Nor the system's file of git attributes: with this user's (below), what could change a
            # committed file's bytes as it is checked out, and is not the repository's own to say
            "GIT_ATTR_NOSYSTEM": "1",
            **(env or {}),
        }
        environment.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        unattended = ["-c", "credential.interactive=never"] if timeout is not None else []
        if timeout is not None:
            environment["GCM_INTERACTIVE"] = "never"
        try:
            result = subprocess.run(
                [*GIT, "-c", f"core.attributesFile={self.root / NO_ATTRIBUTES}", *unattended, *arguments],
                capture_output=True, text=True, env=environment, encoding="utf-8", errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise GitError(f"git {shown(arguments[0])} did not finish in {timeout:g} seconds") from None
        except FileNotFoundError:
            raise GitError(
                "git is not installed, or is not on the PATH. A git dependency "
                "is fetched with it."
            ) from None
        if result.returncode != 0:
            message = shown(result.stderr.strip() or result.stdout.strip())
            raise GitError(message or f"git {shown(arguments[0])} failed")
        return result.stdout

    def fetch(self, url: str, timeout: Optional[float] = None) -> Path:
        """Bring the clone of a repository up to date. This uses the network.

        The first time, the clone is made. Every branch and tag is fetched,
        and the repository's default branch is noted.

        :param url: The repository, as ``[dependencies]`` writes it.
        :param timeout: Seconds each git command may take; none by default.
        :returns: The bare clone's directory.
        :raises GitError: If the repository cannot be reached.
        :raises ValueError: If the URL is one git could misread.
        """
        check_git_url(url)
        repo = self.repo_path(url)
        if not (repo / "HEAD").is_file():
            repo.parent.mkdir(parents=True, exist_ok=True)
            staging = repo.with_name(_staging_name())
            try:
                self._git("init", "--quiet", "--bare", str(staging), timeout=timeout)
            except BaseException:
                _remove_staging(staging)
                raise
            if repo.exists() and not (repo / "HEAD").is_file():
                # Partial or corrupt bare directory left without HEAD: move aside and remove
                corrupt = repo.with_name(_staging_name())
                try:
                    os.replace(repo, corrupt)
                except OSError:
                    _remove_staging(repo)
                else:
                    _remove_staging(corrupt)
            try:
                rename_when_let(staging, repo)
            except OSError:
                _remove_staging(staging)
                if not (repo / "HEAD").is_file():
                    raise
        # The URL is given here and now, and is not kept in the clone
        refs = [f"--git-dir={repo}", "fetch", "--quiet", "--prune", "--force", url, "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"]
        try:
            self._git(*refs, f"+HEAD:{DEFAULT_REF}", url=url, timeout=timeout)
        except GitError as error:
            # A repository whose HEAD names a branch it does not have, as a bare one made with `git init
            # --bare` (whose HEAD is master) and pushed only main has: git refuses the whole fetch for
            # "couldn't find remote ref HEAD", and a dependency at a tag or a branch could never be fetched
            # (found by trying one). Its branches and tags are fetched without it, and it has no default
            # branch: a dependency with no `rev` says so
            if not _names_a_missing_head(str(error), url, repo):
                raise
            self._git(*refs, url=url, timeout=timeout)
            self._git(f"--git-dir={repo}", "update-ref", "-d", DEFAULT_REF, url=url, timeout=timeout)
        return repo

    def fetch_commit(self, url: str, commit: str) -> None:
        """Make sure the clone has one commit, fetching it by its hash if need be.

        :meth:`fetch` brings branches, tags and HEAD. A commit on none of
        them (a branch since deleted, a force-push, a pin of a hash) is
        asked for by itself, as :meth:`get` does when a revision is a hash.

        :param commit: A full commit hash.
        :raises GitError: If the repository cannot be reached, or has no such commit.
        :raises ValueError: If the URL or *commit* is one git could misread.
        """
        check_git_url(url)
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        self.fetch(url)
        try:
            self.resolve(url, commit)
        except GitError:
            self._git(
                f"--git-dir={self.repo_path(url)}", "fetch", "--quiet", url, commit, url=url
            )
            self.resolve(url, commit)

    def on_a_branch(self, url: str, commit: str) -> bool:
        """Whether a branch or a tag of the repository, as it was last fetched, has a commit: only then does a ``git clone`` bring it.

        One that a rebase replaced, or of a branch deleted after a squash
        merge, is on none. A host goes on giving it to who asks for it by
        its full hash (:meth:`fetch_commit`).

        :param commit: A full commit hash.
        """
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        return bool(self._git(
            f"--git-dir={self.repo_path(url)}", "for-each-ref", "--count=1", "--contains", commit, "refs/heads", "refs/tags", DEFAULT_REF, url=url
        ).strip())

    def resolve(self, url: str, rev: Optional[str] = None) -> str:
        """Turn a revision into the full hash of a commit, from the clone.

        :param rev: A branch, a tag or a commit; None for the default branch.
        :raises GitError: If the repository has not been fetched, or has no
            such revision.
        :raises ValueError: If *rev* is not a plain revision name.
        """
        check_rev(rev)
        repo = self.repo_path(url)
        shown = strip_url_credentials(url)
        if not (repo / "HEAD").is_file():
            raise GitError(f"{shown} has not been fetched.")
        wanted = rev if rev is not None else DEFAULT_REF
        try:
            found = self._git(
                f"--git-dir={repo}", "rev-parse", "--verify", "--quiet", f"{wanted}^{{commit}}"
            )
        except GitError:
            what = (
                f"no revision {rev!r}" if rev is not None
                else "no default branch (its HEAD names a branch it does not have): give the dependency a `rev`, a branch or a tag of it"
            )
            raise GitError(f"{shown} has {what}.") from None
        commit = found.strip()
        if not _FULL_COMMIT.match(commit):
            raise GitError(f"{shown}: {wanted!r} did not resolve to a commit.")
        return commit

    def checkout(self, url: str, commit: str) -> Path:
        """Write a commit's files into its own directory, if they are not there.

        The directory is made whole or not at all, and its files are
        read-only: a checkout is a copy of one commit, not a place to work.

        :returns: The checkout's directory.
        :raises GitError: If the clone does not have the commit.
        """
        final = self.checkout_path(url, commit)
        if final.is_dir():
            return final
        repo = self.repo_path(url)
        final.parent.mkdir(parents=True, exist_ok=True)
        staging = final.with_name(_staging_name())  # shorter than the commit: Windows refuses a path of 260 or more
        staging.mkdir()
        index = staging.with_name(staging.name + ".index")
        try:
            # An index of its own, so two checkouts at once do not collide
            self._git(
                f"--git-dir={repo}",
                f"--work-tree={staging}",
                "checkout",
                "--quiet",
                "--force",
                commit,
                "--",
                ".",
                env={"GIT_INDEX_FILE": str(index)},
            )
            for folder, _, names in os.walk(staging):
                for name in names:
                    file = os.path.join(folder, name)
                    if not os.path.islink(file):
                        # Read-only, but a script stays runnable
                        mode = os.stat(file).st_mode
                        os.chmod(file, _READ_ONLY | (mode & 0o111))
            try:
                rename_when_let(staging, final)
            except OSError:
                if not final.is_dir():
                    raise
        finally:
            if index.exists():
                index.unlink()
            if staging.exists():
                _remove_staging(staging)
        return final

    def paths_at(self, url: str, commit: str, named: str) -> list[str]:
        """Where the files of one name are at a commit, from the clone as it is: each path from the top, with ``/`` between its parts.

        Nothing is fetched and nothing is checked out: this is for reading
        a file or two of a commit (:meth:`text_at`), not for building it.

        :raises GitError: If the clone does not have the commit.
        :raises ValueError: If *commit* is not a full commit hash.
        """
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        listed = self._git(f"--git-dir={self.repo_path(url)}", "ls-tree", "-r", "-z", "--name-only", commit)
        return [path for path in listed.split("\0") if path == named or path.endswith(f"/{named}")]

    def text_at(self, url: str, commit: str, path: str) -> Optional[str]:
        """A file's text at a commit, from the clone as it is; None if the commit has no such file.

        :param path: The file's path from the top, as :meth:`paths_at` gives it.
        :raises ValueError: If *commit* is not a full commit hash.
        """
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        try:
            return self._git(f"--git-dir={self.repo_path(url)}", "show", f"{commit}:{path}")
        except GitError:
            return None

    def resolve_bare(self, url: str, rev: Optional[str] = None, fetch: bool = True) -> str:
        """Fetch a repository into its bare clone and resolve *rev* to a commit hash with ZERO working-tree checkout.

        Used by ``mode = "results"`` dependencies so no files are ever checked out to disk.
        """
        check_git_url(url)
        check_rev(rev)
        if fetch:
            self.fetch(url)
        try:
            return self.resolve(url, rev)
        except GitError:
            if not (fetch and rev and _HEX.match(rev)):
                raise
            self._git(
                f"--git-dir={self.repo_path(url)}", "fetch", "--quiet", url, rev, url=url
            )
            return self.resolve(url, rev)

    def tree_entries(self, url: str, commit: str) -> dict[str, tuple[str, str]]:
        """List every tree entry at *commit* in the bare clone: ``{posix_path: (mode, oid)}``.

        Uses ``git ls-tree -r -z`` directly against the bare object store (zero checkout).
        """
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        repo = self.repo_path(url)
        if not (repo / "HEAD").is_file():
            raise GitError(f"{strip_url_credentials(url)} has not been fetched.")
        return _ls_tree_entries(
            [*GIT, "-c", f"core.attributesFile={self.root / NO_ATTRIBUTES}", f"--git-dir={repo}"],
            commit,
            shown=strip_url_credentials(url),
        )

    def read_blobs(
        self,
        url: str,
        commit: str,
        paths: Iterable[str],
        *,
        entries: Optional[dict[str, tuple[str, str]]] = None,
    ) -> dict[str, bytes]:
        """Read exact raw bytes of *paths* at *commit* directly from the bare clone via ``git cat-file --batch``.

        Refuses symlinks (mode ``120000``) and submodules/gitlinks (mode ``160000``) at the git
        object layer—including any symlink component along a requested path—with zero working-tree
        checkout. Missing paths are simply omitted from the returned dict.
        """
        if not _FULL_COMMIT.match(commit):
            raise ValueError(f"{commit!r} is not a full commit hash.")
        repo = self.repo_path(url)
        shown = strip_url_credentials(url)
        if entries is None:
            entries = self.tree_entries(url, commit)
        return _read_tree_blobs(
            [*GIT, "-c", f"core.attributesFile={self.root / NO_ATTRIBUTES}", f"--git-dir={repo}"],
            commit,
            paths,
            entries,
            shown=shown,
        )

    def get(self, url: str, rev: Optional[str] = None, fetch: bool = True) -> Checkout:
        """Fetch a repository, resolve a revision and check it out.

        :param fetch: If False, the network is not used: the clone is taken
            as it is.
        :returns: The checkout.
        :raises GitError: If any step cannot be done.
        :raises ValueError: If the URL or the revision is one git could
            misread.
        """
        check_git_url(url)
        check_rev(rev)
        if fetch:
            self.fetch(url)
        try:
            commit = self.resolve(url, rev)
        except GitError:
            if not (fetch and rev and _HEX.match(rev)):
                raise
            # A commit that no branch or tag leads to has to be asked for
            self._git(
                f"--git-dir={self.repo_path(url)}", "fetch", "--quiet", url, rev, url=url
            )
            commit = self.resolve(url, rev)
        return Checkout(
            url=strip_url_credentials(url),
            rev=rev,
            commit=commit,
            path=self.checkout(url, commit),
        )


def _bare_git_env() -> dict[str, str]:
    """Environment for read-only bare git object commands (strips location hooks, disables optional locks)."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARIABLES}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ALLOW_PROTOCOL"] = ALLOWED_PROTOCOLS
    env["GIT_ATTR_NOSYSTEM"] = "1"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _ls_tree_entries(git_prefix: list[str], commit: str, *, shown: str) -> dict[str, tuple[str, str]]:
    """Parse ``git ls-tree -r -z <commit>`` into ``{path: (mode, oid)}``."""
    try:
        result = subprocess.run(
            [*git_prefix, "ls-tree", "-r", "-z", commit],
            capture_output=True,
            env=_bare_git_env(),
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise GitError(f"git ls-tree timed out reading {shown} at {commit[:7]}") from None
    except FileNotFoundError:
        raise GitError("git is not installed, or is not on the PATH.") from None
    if result.returncode != 0:
        err = (result.stderr or b"").decode("utf-8", errors="replace").strip()
        raise GitError(err or f"git ls-tree failed for {shown} at {commit[:7]}")
    entries: dict[str, tuple[str, str]] = {}
    for raw_record in result.stdout.split(b"\x00"):
        if not raw_record:
            continue
        header, sep, path_bytes = raw_record.partition(b"\t")
        if not sep:
            continue
        parts = header.decode("ascii", errors="replace").split()
        if len(parts) < 3:
            continue
        mode, _obj_type, oid = parts[0], parts[1], parts[2]
        path = path_bytes.decode("utf-8", errors="surrogateescape")
        entries[path] = (mode, oid)
    return entries


def _read_tree_blobs(
    git_prefix: list[str],
    commit: str,
    paths: Iterable[str],
    entries: dict[str, tuple[str, str]],
    *,
    shown: str,
) -> dict[str, bytes]:
    """Read raw bytes of *paths* via one ``git cat-file --batch`` invocation, rejecting symlinks and submodules."""
    requested: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_path in paths:
        path = str(raw_path).lstrip("/")
        if not path or path in seen:
            continue
        seen.add(path)
        # Check every prefix for a symlink or gitlink in the git tree
        segments = path.split("/")
        for depth in range(1, len(segments)):
            prefix = "/".join(segments[:depth])
            pref_entry = entries.get(prefix)
            if pref_entry is not None and pref_entry[0] in ("120000", "160000"):
                kind = "symlink" if pref_entry[0] == "120000" else "submodule"
                raise GitError(
                    f"Refusing to read {path!r} from {shown} at {commit[:7]}: "
                    f"{prefix!r} is a {kind} (mode {pref_entry[0]})."
                )
        found = entries.get(path)
        if found is None:
            continue
        mode, oid = found
        if mode == "120000":
            raise GitError(
                f"Refusing to read {path!r} from {shown} at {commit[:7]}: "
                f"it is a symlink (mode 120000); only regular committed files are allowed."
            )
        if mode == "160000":
            raise GitError(
                f"Refusing to read {path!r} from {shown} at {commit[:7]}: "
                f"it is a submodule (mode 160000); submodules are not followed."
            )
        if mode not in ("100644", "100755"):
            raise GitError(
                f"Refusing to read {path!r} from {shown} at {commit[:7]}: "
                f"unsupported git tree mode {mode!r}."
            )
        requested.append((path, oid))

    if not requested:
        return {}

    stdin_bytes = "".join(f"{oid}\n" for _, oid in requested).encode("ascii")
    try:
        result = subprocess.run(
            [*git_prefix, "cat-file", "--batch"],
            input=stdin_bytes,
            capture_output=True,
            env=_bare_git_env(),
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise GitError(f"git cat-file --batch timed out reading {shown} at {commit[:7]}") from None
    except FileNotFoundError:
        raise GitError("git is not installed, or is not on the PATH.") from None
    if result.returncode != 0:
        err = (result.stderr or b"").decode("utf-8", errors="replace").strip()
        raise GitError(err or f"git cat-file --batch failed for {shown} at {commit[:7]}")

    out = result.stdout
    pos = 0
    blobs: dict[str, bytes] = {}
    for path, expected_oid in requested:
        nl = out.find(b"\n", pos)
        if nl == -1:
            raise GitError(f"Unexpected end of git cat-file --batch stream for {path!r} in {shown}.")
        header = out[pos:nl].decode("ascii", errors="replace").split()
        pos = nl + 1
        if len(header) < 3 or header[1] != "blob" or not header[2].isdigit():
            raise GitError(
                f"Unexpected git cat-file header {' '.join(header)!r} for {path!r} ({expected_oid}) in {shown}."
            )
        size = int(header[2])
        if pos + size > len(out):
            raise GitError(f"Truncated blob for {path!r} in {shown} (expected {size} bytes).")
        blobs[path] = out[pos : pos + size]
        pos += size
        if pos < len(out) and out[pos : pos + 1] == b"\n":
            pos += 1
    return blobs


def tree_entries_in_repo(
    repo_top: Union[str, Path], commit: str, subdirectory: str = ""
) -> dict[str, tuple[str, str]]:
    """List tree entries at *commit* in a local git repo, scoped to *subdirectory* (paths relative to it)."""
    if not _FULL_COMMIT.match(commit):
        raise ValueError(f"{commit!r} is not a full commit hash.")
    top = Path(repo_top)
    all_entries = _ls_tree_entries([*GIT, "-C", str(top)], commit, shown=str(top))
    prefix = subdirectory.strip("/")
    if not prefix:
        return all_entries
    lead = prefix + "/"
    return {
        path[len(lead):]: meta
        for path, meta in all_entries.items()
        if path.startswith(lead)
    }


def read_blobs_in_repo(
    repo_top: Union[str, Path],
    commit: str,
    paths: Iterable[str],
    *,
    subdirectory: str = "",
    entries: Optional[dict[str, tuple[str, str]]] = None,
) -> dict[str, bytes]:
    """Read raw bytes of *paths* (relative to *subdirectory*) from *commit* in a local git repo via ``cat-file --batch``."""
    if not _FULL_COMMIT.match(commit):
        raise ValueError(f"{commit!r} is not a full commit hash.")
    top = Path(repo_top)
    prefix = subdirectory.strip("/")
    if entries is None:
        entries = tree_entries_in_repo(top, commit, prefix)
    return _read_tree_blobs([*GIT, "-C", str(top)], commit, paths, entries, shown=str(top))


def is_built(work_copy: Union[str, Path]) -> bool:
    """Whether a working copy's build has finished: ``chartbook run`` ran it."""
    return (Path(work_copy) / BUILT_MARKER).is_file()


def mark_built(work_copy: Union[str, Path]) -> None:
    """Note in a working copy that its build has finished.

    A git dependency is built once for a commit. This is what says it has
    been, so that the next run leaves it alone.
    """
    (Path(work_copy) / BUILT_MARKER).write_text(
        "chartbook run finished this pipeline's build here.\n", encoding="utf-8", newline="\n"
    )


def forget_built(work_copy: Union[str, Path]) -> None:
    """Take that note away, before a build is run there again."""
    try:
        (Path(work_copy) / BUILT_MARKER).unlink()
    except FileNotFoundError:
        pass


def default_git_cache() -> GitCache:
    """The cache this user's ChartBook fetches ``git`` dependencies into.

    ``CHARTBOOK_GIT_CACHE`` if it is set; otherwise ``[git] path`` in
    ``~/.chartbook/settings.toml``; otherwise ``~/.chartbook/git``.
    """
    return GitCache(get_git_cache_path())
