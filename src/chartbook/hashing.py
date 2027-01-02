"""Content hashes: the one way ChartBook names the bytes of an asset.

Hash computation is singular on purpose. Two implementations that hashed
differently would make no two indexes comparable, so everything that needs
the hash of an asset calls this module, and the rules below are part of the
index specification (``docs_src/design/index-schema.md``, "Hashes").

A hash is written ``"<algorithm>:<hex>"``, e.g. ``"sha256:7f3a9c..."``.

- **A file** is hashed as its bytes.
- **Several files**, the matches of a glob or the contents of a directory,
  are hashed as a listing with one line per file::

      <hex of the file's SHA-256>  <relative/path/with/forward/slashes>\\n

  sorted by path. This is the output of ``sha256sum``, so the result can be
  reproduced by hand::

      cd _data/rates && find . -type f | sed 's|^\\./||' \\
          | grep -viE '(^|/)(\\.DS_Store|Thumbs\\.db|desktop\\.ini|\\._[^/]*)$' \\
          | LC_ALL=C sort | xargs sha256sum | sha256sum

  The ``grep`` leaves out the few files that operating systems create by
  themselves (:func:`is_ignored`). Every other file counts, hidden or not.

A table has a second hash, of its rows and not of its file's bytes, for
when the same rows come in other bytes: :mod:`chartbook.rowhash`.

Hashing reads every byte, and data files are large, so a
:class:`HashCache` remembers each file's hash against its size and
modification time. A file whose size and time are unchanged is not read
again. That is the same bet git makes, and it loses in the same case: a
file rewritten with identical size and identical timestamp.
"""

from __future__ import annotations

import contextlib
import errno
import fnmatch
import functools
import glob
import hashlib
import json
import os
import re
import stat
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any, Callable, Iterable, Iterator, Mapping, Optional, Union

from chartbook import jsonfile, looking
from chartbook.replacing import replace_when_let
from chartbook.utils import is_glob_pattern

#: The algorithm every content hash uses, and the prefix it is written with.
ALGORITHM = "sha256"

#: Name of the cache file kept in a build directory.
CACHE_FILE = ".chartbook-hash-cache.json"

#: Bumped when the cache file's layout changes; an old file is then ignored.
CACHE_VERSION = 1

#: Files that operating systems create by themselves, by name in lower case.
#: A directory or a glob is hashed without them, so that opening a folder in
#: Finder or Explorer does not change what the folder is.
IGNORED_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})

#: ...and by how the name starts: the ``._name`` companions macOS writes
#: beside files on a disk that is not its own.
IGNORED_PREFIX = "._"

#: How ``chartbook restore`` names a file, or a folder, while it is writing it, beside where it goes
#: (:func:`chartbook.snapshot._arriving`): this, a mark of the machine, the process's number and
#: twelve hex digits drawn at random, so that each restore's is its own. Never part of an asset, and never
#: a change in a pipeline's folder (:func:`is_arriving`).
ARRIVING_PREFIX = ".cb-restoring-"
_ARRIVING_NAME = re.compile(r"\.cb-restoring-(?P<machine>[0-9a-f]{6})-(?P<process>[0-9a-z]{1,13})-[0-9a-f]{12}\Z")

_CHUNK_SIZE = 1024 * 1024
_GLOB_CHARACTERS = frozenset("*?[")


def _is_file(path: Union[str, Path]) -> bool:
    """Whether a path a manifest names is a file: one the system cannot even look up (a name too long) is not."""
    return os.path.isfile(path)  # False on OSError and ValueError, where Path.is_file raises some


def is_ignored(name: Union[str, Path]) -> bool:
    """Whether a file is one of the few that are never part of an asset.

    These are ``.DS_Store``, ``Thumbs.db``, ``desktop.ini`` and anything
    whose name starts with ``._``, compared without regard to case; and
    what ``chartbook restore`` is still writing (:func:`is_arriving`). The
    list is short and fixed on purpose. A hidden file is content unless it
    is on it: a Zarr dataset keeps its metadata in ``.zarray``.

    The rule applies to an asset made of several files, a directory or a
    glob. A ``path`` that names one file is that file, whatever it is called.

    :param name: A file's name, or a path whose last component is one.
    """
    lowered = os.path.basename(str(name)).lower()
    return lowered in IGNORED_NAMES or lowered.startswith(IGNORED_PREFIX) or is_arriving(name)


def arriving_parts(name: Union[str, Path]) -> Optional[tuple[str, int]]:
    """Of a name ``chartbook restore`` gives what it is still writing: the mark of the machine that wrote it and the number of its process; None for any other name.

    The whole name is asked, and its form is one nobody gives a file of
    their own (:data:`ARRIVING_PREFIX`, six hex digits, the process's
    number in base 36, twelve hex digits).
    """
    found = _ARRIVING_NAME.match(os.path.basename(str(name)))
    if found is None:
        return None
    return found.group("machine"), int(found.group("process"), 36)


def is_arriving(name: Union[str, Path]) -> bool:
    """Whether a file or a folder is one ``chartbook restore`` is still writing, or one that a restore which was killed left: by its name alone.

    Such a one is beside where the asset goes, sometimes inside another
    asset's folder, and is never content: no asset's files include it, or
    anything in it (:func:`directory_files`, :func:`find_files`), and it
    is no change in a pipeline's folder
    (:func:`chartbook.snapshot.uncommitted`), whatever ``.gitignore`` says.
    """
    return arriving_parts(name) is not None


def parts_below(path: Union[str, PurePath], folder: Union[str, PurePath]) -> Optional[tuple[str, ...]]:
    """The parts of *path* below *folder*, as ``path.relative_to(folder).parts`` gives them; None where it is not below it.

    Asked once a file, for every file of a snapshot: ``relative_to`` makes
    a path for each of a path's parents to find the folder among them, and
    this compares two strings where the folder is a plain prefix, which is
    where it is below it as written. Anything else (another case on
    Windows, a folder of ``.``) is left to ``relative_to``, which is exact.
    """
    path = path if isinstance(path, PurePath) else Path(path)
    folder = folder if isinstance(folder, PurePath) else type(path)(folder)  # written as a path writes it
    text, base = str(path), str(folder)
    if text == base:
        return ()
    windows = isinstance(path, PureWindowsPath)
    if windows and not (path.root and folder.root):
        # A drive and no root (``C:`` or ``C:foo``) is a place of its own on Windows: relative_to says
        try:
            return path.relative_to(folder).parts
        except ValueError:
            return None
    sep = "\\" if windows else "/"
    prefix = base if base.endswith(sep) else base + sep
    if len(text) > len(prefix) and text.startswith(prefix):
        parts = tuple(text[len(prefix):].split(sep))
        if "" not in parts:
            return parts
        # A part that is empty is another anchor (``//`` on POSIX is not ``/``): relative_to says
    elif base != "." and not windows:
        return None  # parts are compared as written, and the folder's are not the first of the path's
    if base != "." and windows and not text.lower().startswith(prefix.lower()) and text.lower() != base.lower():
        return None  # nor in another case, which is how Windows compares them
    try:
        return path.relative_to(folder).parts
    except ValueError:
        return None


def real_path(path: Union[str, Path], folders: dict) -> str:
    """``os.path.realpath(path)``, asking the disk about each folder once for many files in a few folders.

    A path whose last part is not a link is where its folder really is,
    under the same name: the folder's real path is kept in *folders* (a
    dictionary the caller hands to each call) and only the file is asked
    about. A link, ``.`` or ``..`` is followed by ``realpath`` itself, as is
    every path on Windows, whose real path also says each name's case.
    """
    text = os.fspath(path)
    if os.name == "nt":
        return os.path.realpath(text)
    head, tail = os.path.split(text)
    if not head or tail in ("", ".", "..") or os.path.islink(text):
        return os.path.realpath(text)
    real_head = folders.get(head)
    if real_head is None:
        real_head = folders[head] = os.path.realpath(head)
    return os.path.join(real_head, tail)


def under_arriving(path: Union[str, Path], root: Union[str, Path, None] = None) -> bool:
    """Whether a path is such a file or folder, or is inside such a folder: any of its parts, below *root* where one is given."""
    path = Path(path)
    parts = parts_below(path, root) if root is not None else None
    return any(is_arriving(part) for part in (path.parts if parts is None else parts))


def format_hash(hex_digest: str) -> str:
    """Write a hex digest the way every hash is written: ``sha256:<hex>``."""
    return f"{ALGORITHM}:{hex_digest}"


class LinkToNothing(FileNotFoundError):
    """A file to hash that is a link to a file that is not there. Its words name the link and where it leads."""

    def __init__(self, path: Union[str, Path], leads_to: str):
        super().__init__(errno.ENOENT, "a link to a file that is not there", os.fspath(path))
        self.leads_to = leads_to

    def __str__(self) -> str:
        return (
            f"{self.filename} is a link to a file that is not there ({self.leads_to}). "
            f"Remove the link, or make the file it names."
        )


#: What Windows says of a link that it cannot follow to any file, where it does not say that there is no such file:
#: that the name is wrong (123), as of a link written with ``/`` (by Git Bash, by WSL, or unpacked from an archive made
#: elsewhere), and that the name cannot be resolved (1921), as of links that lead to each other.
_WINDOWS_FOLLOWS_TO_NOTHING = (123, 1921)


def _says_nothing_is_there(error: OSError) -> bool:
    """Whether an error of reading a file says that no file is at its name, and not that one is there and may not be read, or is no file to read."""
    return (
        isinstance(error, (FileNotFoundError, NotADirectoryError))
        or error.errno == errno.ELOOP
        or getattr(error, "winerror", None) in _WINDOWS_FOLLOWS_TO_NOTHING
    )


def not_there(path: Union[str, Path], error: OSError) -> OSError:
    """The error of a file that could not be read because it is not there, which says so where *path* is a link to nothing.

    The system names the file the link leads to, or the link, and not that
    it is a link: neither says which output holds it, nor what to do. And
    Windows says of a link written with ``/`` that the name is wrong, which
    is no ``FileNotFoundError``: so the path is asked whether it is a link
    that leads to nothing, whatever the error is called.

    :param error: What reading the file raised. It is given back as it is
        where *path* is no link, or the link leads to something, or the
        error says something else than that nothing is there (a file that
        may not be read, a pipe).
    """
    try:
        leads_to = os.readlink(path)
    except (OSError, ValueError):
        return error  # no link: the file itself is not there
    if not _says_nothing_is_there(error) or (not isinstance(error, FileNotFoundError) and os.path.exists(path)):
        return error
    if os.name == "nt" and leads_to.startswith("\\\\?\\"):
        leads_to = leads_to[4:]
    return LinkToNothing(path, leads_to)


def _file_hex(path: Path) -> str:
    """SHA-256 of a file's bytes, as hex, read in chunks.

    :raises LinkToNothing: Where the file is a link to a file that is not there.
    """
    digest = hashlib.sha256()
    try:
        with open(path, "rb", opener=jsonfile.regular) as f:
            while chunk := f.read(_CHUNK_SIZE):
                digest.update(chunk)
    except OSError as error:
        raise not_there(path, error) from None
    return digest.hexdigest()


class HashCache:
    """Remembers file hashes against each file's size and modification time.

    A cache is an optimization and nothing else: delete the file and every
    answer is the same, only slower.

    :param path: Where the cache is kept, or None to remember hashes for
        this object's lifetime only.
    """

    def __init__(self, path: Optional[Union[str, Path]] = None):
        self.path = Path(path) if path is not None else None
        self._stored: dict[str, list] = {}
        self._used: dict[str, list] = {}
        if self.path is not None:
            self._stored = self._read(self.path)
        self._known: dict[str, list] = dict(self._stored)

    @staticmethod
    def _read(path: Path) -> dict[str, list]:
        try:
            with open(path, encoding="utf-8") as f:
                stored = jsonfile.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(stored, dict) or stored.get("version") != CACHE_VERSION:
            return {}
        files = stored.get("files")
        return files if isinstance(files, dict) else {}

    def file_hex(self, path: Union[str, Path]) -> str:
        """The hex SHA-256 of a file, read only if it changed since last seen.

        :raises OSError: If the file cannot be read.
        """
        path = Path(path)
        key = os.path.abspath(path)
        try:
            stat = path.stat()
        except OSError as error:
            raise not_there(path, error) from None
        stamp = [stat.st_mtime_ns, stat.st_size]
        entry = self._known.get(key)
        if isinstance(entry, list) and len(entry) == 3 and entry[:2] == stamp:
            hex_digest = entry[2]
        else:
            hex_digest = _file_hex(path)
        self._known[key] = self._used[key] = [*stamp, hex_digest]
        return hex_digest

    def save(self) -> None:
        """Write the cache back, keeping only the files asked about this time.

        Dropping the rest is what stops the file growing for ever as data
        files come and go.
        """
        if self.path is None:
            return
        if self._used == self._stored and self.path.is_file():
            return  # nothing to add or drop; leave the file as it is
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(temporary, "w", encoding="utf-8", newline="\n") as f:
                jsonfile.dump(
                    {"version": CACHE_VERSION, "files": self._used},
                    f,
                    indent=1,
                    sort_keys=True,
                )
                f.write("\n")
            replace_when_let(temporary, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise


@dataclass(frozen=True)
class FileEntry:
    """One file of an asset that is made of several.

    Attributes:
        path: The file's path relative to the asset's root, with forward
            slashes.
        size_bytes: Its size.
        content_hash: Its hash, as ``sha256:<hex>``.
    """

    path: str
    size_bytes: int
    content_hash: str


@dataclass(frozen=True)
class ContentHash:
    """The hash of an asset's content, and what was hashed to get it.

    Attributes:
        content_hash: ``sha256:<hex>``.
        size_bytes: Total size of the bytes hashed.
        files: The files, when the asset is a glob or a directory; empty for
            a single file.
    """

    content_hash: str
    size_bytes: int
    files: tuple[FileEntry, ...] = field(default_factory=tuple)


def hash_file(path: Union[str, Path], cache: Optional[HashCache] = None) -> ContentHash:
    """Hash one file: the SHA-256 of its bytes.

    :raises OSError: If the file cannot be read.
    """
    path = Path(path)
    cache = cache if cache is not None else HashCache()
    return ContentHash(format_hash(cache.file_hex(path)), path.stat().st_size)


def hash_files(
    files: Iterable[Union[str, Path]],
    root: Union[str, Path],
    cache: Optional[HashCache] = None,
) -> ContentHash:
    """Hash several files as one asset: the SHA-256 of their listing.

    :param files: The files. Order does not matter.
    :param root: The directory their paths are written relative to.
    :raises ValueError: If a file is not under *root*.
    """
    cache = cache if cache is not None else HashCache()
    root = os.path.abspath(root)
    entries = []
    for file in files:
        file = Path(os.path.abspath(file))
        relative = Path(os.path.relpath(file, root))
        if relative.parts and relative.parts[0] == os.pardir:
            raise ValueError(f"{file} is not under {root}")
        content_hash = format_hash(cache.file_hex(file))  # first: it says where the file is a link to nothing
        entries.append(FileEntry(path=relative.as_posix(), size_bytes=file.stat().st_size, content_hash=content_hash))
    return hash_listing(entries)


def hash_listing(entries: Iterable[FileEntry]) -> ContentHash:
    """The hash of an asset of several files, from each file's path, size and hash, reading none of them.

    The same as :func:`hash_files` gives for those files: the SHA-256 of
    their ``sha256sum`` listing.
    """
    # Code point order, which is byte order in UTF-8: what `LC_ALL=C sort` gives
    entries = sorted(entries, key=lambda entry: entry.path)
    listing = "".join(
        f"{entry.content_hash.split(':', 1)[1]}  {entry.path}\n" for entry in entries
    )
    return ContentHash(
        content_hash=format_hash(hashlib.sha256(listing.encode("utf-8")).hexdigest()),
        size_bytes=sum(entry.size_bytes for entry in entries),
        files=tuple(entries),
    )


def glob_root(pattern: Union[str, Path]) -> Path:
    """The fixed prefix of a glob pattern: its leading directories with no wildcard.

    ``_data/rates/**/*.parquet`` has the root ``_data/rates``, and
    ``_data/part-*.parquet`` has the root ``_data``. The files a glob
    matches are listed relative to this directory when they are hashed.
    """
    parts = Path(pattern).parts
    fixed = []
    for part in parts[:-1]:
        if _GLOB_CHARACTERS & set(part):
            break
        fixed.append(part)
    return Path(*fixed) if fixed else Path(".")


def directory_files(directory: Union[str, Path], unlisted: Optional[list] = None) -> list[Path]:
    """Every file under a directory that counts as part of it.

    That is all of them but the ones :func:`is_ignored` names, and a named
    pipe or a socket, which hold no bytes: reading a pipe waits for a writer
    for ever, and a socket cannot be opened, so neither was ever part of a
    hash. Folders are walked as :func:`os.walk` walks them: one that cannot
    be listed is passed over, and a link to a folder is not followed. A
    folder that ``chartbook restore`` is still writing, or left when it was
    killed, is not walked (:func:`is_arriving`).

    :param unlisted: A list that each folder passed over is added to.
    """
    found = []
    pending = [os.fspath(directory)]
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as listing:
                entries = list(listing)
        except OSError:
            if unlisted is not None:
                unlisted.append(folder)
            continue
        folders = []
        for entry in entries:
            try:
                is_folder = entry.is_dir()
            except OSError:
                is_folder = False
            if is_folder:
                if not entry.is_symlink() and not is_arriving(entry.name):
                    folders.append(entry.path)
            elif not is_ignored(entry.name) and not _holds_no_bytes(entry):
                found.append(Path(entry.path))
        pending.extend(reversed(folders))
    return found


def _holds_no_bytes(entry: os.DirEntry) -> bool:
    """Whether a folder's entry is a named pipe or a socket. A regular file is told by the listing, with no call to the system."""
    if entry.is_file(follow_symlinks=False):
        return False
    try:
        mode = entry.stat().st_mode
    except OSError:
        return False  # a link to nothing: hashing it says so, as before
    return stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)


def hash_directory(
    directory: Union[str, Path], cache: Optional[HashCache] = None
) -> ContentHash:
    """Hash every file under a directory, as one asset."""
    return hash_files(directory_files(directory), directory, cache)


@dataclass(frozen=True)
class PathFiles:
    """What a declared ``path`` names on disk.

    Attributes:
        root: The directory the files are listed relative to: the
            directory itself, a glob's fixed prefix, or a single file's
            parent.
        files: The files, in no particular order.
        single: True if the path names one file, which is hashed as its
            bytes. False for a directory or a glob, which is hashed as a
            listing even when it holds one file.
    """

    root: Path
    files: tuple[Path, ...]
    single: bool


#: How a file begins that git leaves in place of one kept in Git LFS and not fetched
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"
#: What is said of one, after its name
LFS_SAID = (
    "is a Git LFS pointer, and not the file itself, which ChartBook does not fetch. "
    "In a clone of your own, `git lfs pull` fetches it"
)


def declared_among(folder: Path, entry: dict, *fields: str) -> list[Path]:
    """The files that these fields of a claim's or a table's entry name, in a pipeline's folder."""
    return [Path(folder) / entry[name] for name in fields if isinstance(entry.get(name), str) and entry[name].strip()]


def lfs_pointer(files: Iterable[Path]) -> Optional[Path]:
    """The first of *files* that is a Git LFS pointer in place of the file it stands for; None if none is."""
    for file in files:
        try:
            # Git LFS writes no pointer longer than this
            if os.path.getsize(file) > 1024:
                continue
            with open(file, "rb") as f:
                if f.read(len(LFS_POINTER)) == LFS_POINTER:
                    return Path(file)
        except OSError:
            continue  # said by what reads it next
    return None


@contextlib.contextmanager
def refusing_a_pointer(path: Union[str, Path]) -> Iterator[None]:
    """A read of a file of data, which fails as that of one that is not there where the file is not fetched yet: what is in the pointer is no value and no mistake.

    The file is looked at again only where the read failed, as that of a pointer does: it is no TOML, no CSV with the
    columns that are asked of it, and no chart.

    :raises FileNotFoundError: *path* is a Git LFS pointer.
    """
    try:
        yield
    except (KeyError, TypeError, ValueError):
        if lfs_pointer([Path(path)]) is not None:
            raise FileNotFoundError(f"{path} {LFS_SAID}.") from None
        raise


def is_pattern(path: Union[str, Path]) -> bool:
    """Whether a path, made absolute, is a glob: it has glob characters and is not there as written.

    A pipeline in ``Research [2026]/`` gives every one of its paths a ``[``;
    a file or folder that is there under its own name is that file or folder.
    """
    text = str(path)
    return is_glob_pattern(text) and not os.path.exists(text)


def glob_named(declared: str, absolute: Union[str, Path]) -> Optional[str]:
    """The first part of a declared path that is a file or folder with a glob character in its name; None if none is.

    The files of such a path are found as they are named (:func:`is_pattern`),
    but whoever reads it later decides from the declared path whether it is
    a glob, and takes ``_data/[raw]`` for a pattern. So such a path is refused
    (:func:`glob_named_said`) rather than read two ways. The folders above
    the pipeline's own (``Research [2026]/``) are not part of it.

    :param declared: The path as the manifest writes it.
    :param absolute: That path joined to the pipeline's folder.
    :returns: The declared path up to that part, as declared.
    """
    # The declared parts, but for a leading climb, are the last parts of the absolute path
    tail = [part for part in Path(os.path.normpath(declared)).parts if part != os.pardir]
    parts = Path(absolute).parts
    above = len(parts) - len(tail)
    for i, part in enumerate(tail if above >= 0 else ()):
        if _GLOB_CHARACTERS & set(part) and os.path.lexists(os.path.join(*parts[: above + i + 1])):
            return Path(*tail[: i + 1]).as_posix()
    return None


def glob_named_said(declared: str, part: str) -> str:
    """What is said of a path :func:`glob_named` refuses, after "its path"."""
    return (
        f"{declared!r} names {part!r}, a file or folder whose name has a glob character "
        f"([, ? or *), which a reader would take for a pattern; rename it"
    )


def split_glob(pattern: Union[str, Path]) -> tuple[Path, str]:
    """A glob's root, and the pattern to match with that root taken as written.

    The root is the glob's leading folders that are there under their own
    names, ``[`` and all. That is :func:`glob_root` wherever those names have
    no glob characters in them.
    """
    parts = Path(pattern).parts
    fixed = 0
    while fixed < len(parts) - 1 and os.path.isdir(os.path.join(*parts[: fixed + 1])):
        fixed += 1
    if not fixed:
        return Path("."), str(pattern)
    root = Path(*parts[:fixed])
    return root, os.path.join(glob.escape(str(root)), *parts[fixed:])


def find_files(path: Union[str, Path]) -> Optional[PathFiles]:
    """Find the files a declared ``path`` names: a file, a glob or a directory.

    This is the one place that decides which files make up an asset, so
    that what is hashed and what is stored are the same files. A path that
    is there as written is a file or a directory, whatever characters are
    in it (:func:`is_pattern`).

    :param path: An absolute path, which may contain glob characters.
    :returns: The files, or None if nothing is there yet: the file does not
        exist, or the glob matches no file.
    :raises OSError: Where that cannot be told: the path is in a folder that
        may not be opened, or one of the folder's own may not be. It was "not
        built", and a snapshot was made without it.
    :raises chartbook.store.PathTooLongError: On Windows, where one of the
        files is there under a path longer than it takes: it was left out,
        with nothing said, of what was hashed and of what was stored.
    """
    text = str(path)
    limited = False
    if os.name == "nt":
        from chartbook.store import limits_paths

        limited = limits_paths()
    if is_pattern(text):
        if limited:
            _refuse_too_long(text)
        root, pattern = split_glob(text)
        matches = tuple(
            Path(match)
            for match in glob.glob(pattern, recursive=True)
            if os.path.isfile(match) and not is_ignored(match) and not under_arriving(match, root)
        )
        if not matches:
            looking.refuse_unless_listed(root)
            return None
        return PathFiles(root, matches, single=False)
    if os.path.isdir(text):
        unlisted: list = []
        files = directory_files(text, unlisted)
        for one, folder in [*((one, True) for one in unlisted), *((one, False) for one in files)] if limited else ():
            from chartbook.store import refuse_an_output_too_long

            refuse_an_output_too_long(one, folder)
        for folder in unlisted:
            looking.refuse_unless_listed(folder)
        return PathFiles(Path(text), tuple(files), single=False)
    if os.path.isfile(text):
        return PathFiles(Path(text).parent, (Path(text),), single=True)
    if limited:
        _refuse_too_long(text)
    looking.exists(text)
    return None


def _refuse_too_long(text: str) -> None:
    """Stop on Windows without long paths where a file of a declared path is there and its own path is too long: Python says that it is not there.

    Looked for in a walk of its own, which no link leads: through one to a
    folder it is in, a path may be of any length and the file is a short one.
    """
    from chartbook.store import WINDOWS_PATH_LIMIT, _any_length, _long_form, refuse_an_output_too_long

    if not is_pattern(text):
        if len(text) >= WINDOWS_PATH_LIMIT and os.path.exists(_any_length(text)):
            refuse_an_output_too_long(text)
        return
    root, pattern = split_glob(text)
    asked = os.path.normpath(pattern[len(glob.escape(str(root))):].lstrip(os.sep) if root != Path(".") else pattern).split(os.sep)
    hidden, deep = any(part.startswith(".") for part in asked), "**" in asked
    pending: list = [()]
    while pending:
        parts = pending.pop()
        try:
            with os.scandir(os.path.join(_long_form(root), *parts)) as listing:
                entries = list(listing)
        except OSError:
            continue
        for entry in entries:
            below = (*parts, entry.name)
            if is_arriving(entry.name) or (entry.name.startswith(".") and not hidden):
                continue
            if _is_a_folder_of_its_own(entry):
                if deep or len(below) < len(asked):
                    pending.append(below)
            elif len(os.path.join(str(root), *below)) >= WINDOWS_PATH_LIMIT and not is_ignored(entry.name) and _globbed(below, asked):
                refuse_an_output_too_long(os.path.join(str(root), *below))


def _is_a_folder_of_its_own(entry: os.DirEntry) -> bool:
    """Whether a folder's entry is a folder, and no link to one: a junction too is a link, which Python tells from 3.12 on."""
    try:
        return entry.is_dir(follow_symlinks=False) and not entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    except OSError:
        return False


def _globbed(parts: tuple, asked: list) -> bool:
    """Whether a glob finds a path below its root, each in its parts, as :func:`glob.glob` does: ``**`` is any number of folders, and only a part that begins with a dot finds a hidden name."""
    if not asked:
        return not parts
    if asked[0] == "**":
        return _globbed(parts, asked[1:]) or (bool(parts) and not parts[0].startswith(".") and _globbed(parts[1:], asked))
    return (
        bool(parts) and (not parts[0].startswith(".") or asked[0].startswith("."))
        and fnmatch.fnmatch(parts[0], asked[0]) and _globbed(parts[1:], asked[1:])
    )


def cut_short(path: Union[str, Path]) -> Optional[Path]:
    """What ``chartbook restore`` is still writing, or left when it was cut short, where a declared ``path``'s files go: the first found, or None.

    A folder's files, or a glob's, are put in place one after another, and
    a restore killed between two (a kill, the power, a closed terminal)
    leaves some of them with its temporaries beside them
    (:func:`is_arriving`). So a folder that holds one anywhere inside it,
    and a folder a glob's files could be in that holds one, is not the
    whole asset, whatever files are there. That may name another asset's
    temporary where two share a folder: the next restore removes it, or
    says whose it is. A single file is put in place in one step, so there
    is none for it.

    :param path: An absolute path, as :func:`find_files` takes it.
    """
    text = str(path)
    if is_pattern(text):
        _, pattern = split_glob(text)
        folders, last = os.path.split(pattern)
        if "**" in last:
            folders = os.path.join(folders, "**")
        for match in sorted(glob.glob(os.path.join(folders, glob.escape(ARRIVING_PREFIX) + "*"), recursive=True)):
            if is_arriving(match):
                return Path(match)
        return None
    if not os.path.isdir(text):
        return None
    pending = [text]
    while pending:
        here = pending.pop()
        try:
            with os.scandir(here) as listing:
                entries = sorted(listing, key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            if is_arriving(entry.name):
                return Path(entry.path)
            try:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
            except OSError:
                pass
    return None


def escapes(path: Union[str, Path], root: Union[str, Path]) -> Optional[Path]:
    """The first file a declared ``path`` reaches outside *root*, or None.

    A manifest's ``path`` is joined to the pipeline's directory, but it may
    be absolute, climb with ``..``, or be a symlink; and a file inside the
    directory may itself be a link to one outside. Every file the path
    names is followed to where it really is. This is what keeps a pipeline
    that is only read (a git dependency being pinned, a snapshot being
    made) from reaching anything but its own files.

    :param path: The declared path, made absolute, possibly a glob.
    :param root: The directory the files must be within.
    :returns: The real path of the first file outside *root*, or None if
        every file is inside it or there are no files.
    """
    def _plain(p: str) -> Path:
        if p.startswith("\\\\?\\UNC\\"):
            return Path("\\\\" + p[len("\\\\?\\UNC\\"):])
        if p.startswith("\\\\?\\"):
            return Path(p[len("\\\\?\\"):])
        return Path(p)

    inside = _plain(os.path.realpath(root))
    folders: dict = {}

    def outside(candidate) -> Optional[Path]:
        real = _plain(real_path(candidate, folders))
        if parts_below(real, inside) is not None:
            return None
        return real

    text = str(path)
    if not is_pattern(text):
        # The path itself, before anything is listed under it
        found = outside(text)
        if found is not None:
            return found
    files = find_files(text)
    if files is None:
        return None
    for file in files.files:
        found = outside(file)
        if found is not None:
            return found
    return None


def hash_path(
    path: Union[str, Path], cache: Optional[HashCache] = None
) -> Optional[ContentHash]:
    """Hash whatever a declared ``path`` names: a file, a glob or a directory.

    :param path: An absolute path, which may contain glob characters.
    :returns: The hash, or None if nothing is there yet: the file does not
        exist, or the glob matches no file.
    """
    found = find_files(path)
    if found is None:
        return None
    if found.single:
        return hash_file(found.files[0], cache)
    return hash_files(found.files, found.root, cache)


#: The bytes that git takes for no part of a text, where it decides whether a checkout may write a file's line endings its own way
_NOT_TYPED = bytes(one for one in (*range(32), 127) if one not in b"\b\t\n\f\x1b")


def as_text(chunks: Iterable[bytes]) -> Optional[tuple[str, str]]:
    """The hash of a text file with each line ended by LF, and with each ended by CRLF; None of a file that is no text.

    The words of a file are the same however a checkout ends its lines. What
    is a text is decided as git does, which writes a text with CRLF on
    Windows (``core.autocrlf``) and nothing else: no NUL, no CR alone, and
    next to none of the other bytes that nobody types. A byte-order mark and
    a file's encoding are left as they are.
    """
    plain, windows, typed, odd, held = hashlib.sha256(), hashlib.sha256(), 0, 0, b""
    for chunk in chunks:
        chunk = held + chunk
        held = b"\r" if chunk.endswith(b"\r") else b""  # the LF after it may be in the next one
        text = (chunk[:-1] if held else chunk).replace(b"\r\n", b"\n")
        if b"\r" in text or b"\0" in text:
            return None
        found = len(text) - len(text.translate(None, _NOT_TYPED))
        typed, odd = typed + len(text) - text.count(b"\n") - found, odd + found
        plain.update(text)
        windows.update(text.replace(b"\n", b"\r\n"))
    return None if held or typed >> 7 < odd else (format_hash(plain.hexdigest()), format_hash(windows.hexdigest()))


def _chunks(path: Path) -> Iterator[bytes]:
    with open(path, "rb", opener=jsonfile.regular) as f:
        while chunk := f.read(_CHUNK_SIZE):
            yield chunk


def path_as_text(path: Union[str, Path]) -> tuple[str, ...]:
    """The hashes of what a declared ``path`` names, its texts with LF and its texts with CRLF; empty where nothing is there, or no text.

    Of a folder or a glob each is of the listing (:func:`hash_files`), in
    which a file that is no text has the hash of its bytes.
    """
    found = find_files(path)
    if found is None:
        return ()
    if found.single:
        return as_text(_chunks(found.files[0])) or ()
    return listing_as_text({Path(os.path.relpath(file, os.path.abspath(found.root))).as_posix(): functools.partial(_chunks, Path(file)) for file in found.files})


def listing_as_text(files: Mapping[str, Callable[[], Iterable[bytes]]]) -> tuple[str, ...]:
    """:func:`path_as_text`, of several files, each by its path with what reads it."""
    listed = []
    for name, read in files.items():
        listed.append((name, as_text(read()) or (format_hash(_hex_of(read())),) * 2))
    if all(one == other for _, (one, other) in listed):
        return ()
    return tuple(hash_listing(FileEntry(name, 0, both[at]) for name, both in listed).content_hash for at in (0, 1))


def _hex_of(chunks: Iterable[bytes]) -> str:
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


def _normalize_text(text: str) -> str:
    """Normalize line endings to LF, and drop a leading byte-order mark, so hashes match across macOS, Linux, and Windows.

    A file an editor began with a byte-order mark is the same text read from
    the working tree (a snapshot, the index) as read from git (a pin, which
    decodes it with :func:`chartbook.tomlfile.text_of`).
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _json_canonical(value: object) -> object:
    """Convert TOML/Python scalar types (dates, datetimes, Paths) into canonical JSON values."""
    from datetime import date, datetime, time

    if isinstance(value, dict):
        return {str(k): _json_canonical(value[k]) for k in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_json_canonical(item) for item in value]
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, Path):
        return value.as_posix()
    return value


def _normalize_depends_on(
    entry: dict,
    *,
    kind: Optional[str] = None,
    inputs: Optional[Iterable[str]] = None,
) -> list[str]:
    """Normalize lineage references identically across claims, tables, and all other assets.

    Returns a sorted, deduplicated list of explicit ``[pipeline:]kind/name`` strings.
    """
    from chartbook.refs import parse_asset_ref

    def _fmt(raw: str, default_kind: Optional[str]) -> str:
        text = str(raw).strip()
        if not text:
            return ""
        try:
            return parse_asset_ref(text, kind=default_kind, require_kind=False).explicit_str()
        except ValueError:
            return text

    collected: set[str] = set()
    if inputs is not None:
        for item in inputs:
            norm = _fmt(str(item), None)
            if norm:
                collected.add(norm)
        return sorted(collected)

    if isinstance(entry.get("depends_on"), (list, tuple)):
        for item in entry["depends_on"]:
            norm = _fmt(str(item), None)
            if norm:
                collected.add(norm)
    # Legacy fallbacks for historical stored_version / untranslated dicts
    if isinstance(entry.get("derived_from"), (list, tuple)):
        for item in entry["derived_from"]:
            norm = _fmt(str(item), None)
            if norm:
                collected.add(norm)
    if isinstance(entry.get("inputs"), (list, tuple)):
        for item in entry["inputs"]:
            norm = _fmt(str(item), "dataframe")
            if norm:
                collected.add(norm)
    if isinstance(entry.get("trained_on"), (list, tuple)):
        for item in entry["trained_on"]:
            norm = _fmt(str(item), "dataframe")
            if norm:
                collected.add(norm)
    if isinstance(entry.get("dataframe"), str) and entry["dataframe"].strip():
        norm = _fmt(entry["dataframe"], "dataframe")
        if norm:
            collected.add(norm)
    return sorted(collected)


def claim_data_format(entry: dict) -> str:
    """Return the canonical payload format for a claim manifest entry: ``toml``, ``csv``, ``inline``, or ``prose``."""
    if entry.get("data_path"):
        if str(entry["data_path"]).lower().endswith(".csv"):
            return "csv"
        return "toml"
    if entry.get("table_path"):
        return "csv"
    if ("data" in entry and entry["data"] is not None) or (
        "values" in entry and entry["values"] is not None
    ):
        return "inline"
    return "prose"


def claim_definition_dict(
    entry: dict,
    base_dir: Optional[Union[str, Path]] = None,
    *,
    body_text: Optional[str] = None,
    docs_text: Optional[str] = None,
) -> dict:
    """Build the canonical ``definition.json`` payload for a claim specification.

    Excludes data payload bytes, ``publish``/``keep``/``lock``, and machine-local
    paths so routine data refreshes do not invalidate ``scope = "definition"`` reviews.
    The body and the write-up are as typed, numbers and all: the file is
    what a pin shows. Its ``spec_hash`` is of :func:`definition_reviewed`,
    which leaves the checked numbers' text out.
    """
    base = Path(base_dir) if base_dir is not None else None
    if body_text is not None:
        resolved_body = _normalize_text(body_text)
    elif isinstance(entry.get("body"), str):
        resolved_body = _normalize_text(entry["body"])
    elif isinstance(entry.get("body_path"), str) and base is not None:
        resolved_body = _normalize_text((base / entry["body_path"]).read_text(encoding="utf-8"))
    else:
        resolved_body = ""

    resolved_docs: Optional[str] = None
    if docs_text is not None:
        resolved_docs = _normalize_text(docs_text)
    elif isinstance(entry.get("docs"), str) and entry["docs"]:
        resolved_docs = _normalize_text(entry["docs"])
    elif isinstance(entry.get("docs_path"), str) and entry["docs_path"].strip() and base is not None:
        dp = base / entry["docs_path"]
        if _is_file(dp):
            resolved_docs = _normalize_text(dp.read_text(encoding="utf-8"))

    depends = _normalize_depends_on(entry, kind="claim")
    defn: dict = {
        "body": resolved_body,
        "data_format": claim_data_format(entry),
        "depends_on": depends,
    }
    if entry.get("key_col"):
        defn["key_col"] = str(entry["key_col"])
    if entry.get("units"):
        defn["units"] = _json_canonical(entry["units"])
    if entry.get("bounds"):
        defn["bounds"] = _json_canonical(entry["bounds"])
    if entry.get("verified_by"):
        defn["verified_by"] = _json_canonical(entry["verified_by"])
    if resolved_docs is not None:
        defn["docs"] = resolved_docs
    return defn


def _definition_bytes(definition: dict) -> bytes:
    """A definition as it is written and hashed: sorted keys, UTF-8, one line."""
    return (json.dumps(definition, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=True) + "\n").encode("utf-8")


def claim_definition_bytes(
    entry: dict,
    base_dir: Optional[Union[str, Path]] = None,
    *,
    body_text: Optional[str] = None,
    docs_text: Optional[str] = None,
) -> bytes:
    """Canonical UTF-8 bytes of a claim's ``definition.json``."""
    return _definition_bytes(claim_definition_dict(entry, base_dir, body_text=body_text, docs_text=docs_text))


#: The name a claim's own ``#key`` links are read under where a definition is hashed: they read alike under any
_ANY_CLAIM = "claim"


def definition_reviewed(definition: dict, *, claim: bool = False) -> dict:
    """*definition* as a ``scope = "definition"`` review covers it: its words and its method, not its checked numbers.

    The ``body`` and the ``docs`` without the text of each link that
    ``chartbook run --check`` holds to a stored value
    (:func:`chartbook.crosslinks.without_checked_text`): ``[4.26%](#ten_year)``
    and ``[4.37%](#ten_year)`` are the same definition, since the number is
    typed again at every refresh of the data and the check holds it to the
    data. A word outside the links, a link's key, a link added or taken
    away, and every other field are in it as written.

    :param claim: Whether it is a claim's, in whose text ``#key`` is a link to its own value.
    """
    from chartbook import crosslinks

    covered = dict(definition)
    for key in ("body", "docs"):
        text = covered.get(key)
        # A link to a value is cb:... or, in a claim's own text, #key: most texts have neither
        if isinstance(text, str) and (crosslinks.CB_SCHEME in text or (claim and "#" in text)):
            covered[key] = crosslinks.without_checked_text(text, owner_claim=_ANY_CLAIM if claim else None)
    return covered


def spec_hash_of_definition(definition: bytes, *, claim: bool = False) -> str:
    """The ``spec_hash`` of a ``definition.json``: the SHA-256 of it as a review covers it (:func:`definition_reviewed`).

    Of the file's own bytes where it cites no checked number.
    """
    written = jsonfile.loads(definition.decode("utf-8"))
    covered = definition_reviewed(written, claim=claim) if isinstance(written, dict) else written
    return format_hash(hashlib.sha256(definition if covered == written else _definition_bytes(covered)).hexdigest())


def text_hash(text: str) -> str:
    """The hash of a claim's text as it is typed, its numbers and all; line endings and a byte-order mark are no part of it."""
    return format_hash(hashlib.sha256(_normalize_text(text).encode("utf-8", "surrogatepass")).hexdigest())


def claim_hashes(definition: bytes, entry: Mapping[str, Any]) -> dict[str, str]:
    """What a review of a claim names, from its ``definition.json``: the ``method_hash``, how its numbers are made, and the ``text_hash``, what it says.

    Beside them the ``spec_hash``, of the two together with the checked
    numbers left out, which a review from before 0.9.2 names. The method is
    what :func:`method_in` leaves of the definition as a review covers it
    (:func:`definition_reviewed`): all but the ``body``. And of what its
    *entry* says beside that (:func:`beside_its_bundle`).
    """
    written = jsonfile.loads(definition.decode("utf-8"))
    covered = definition_reviewed(method_in(written), claim=True)
    body = str(written.get("body") or "")
    return {
        "spec_hash": spec_hash_of_definition(definition, claim=True),
        "method_hash": method_hash_of({**covered, **beside_its_bundle(entry, claim=True)}),
        **({"text_hash": text_hash(body)} if body.strip() else {}),
    }


def claim_bundle_files(
    entry: dict,
    base_dir: Optional[Union[str, Path]] = None,
    *,
    body_text: Optional[str] = None,
    docs_text: Optional[str] = None,
    payload_bytes: Optional[bytes] = None,
) -> list[tuple[str, bytes]]:
    """Return sorted ``(relative_name, bytes)`` pairs for a claim's canonical staged bundle.

    Reviews are NEVER included in a claim bundle so appending reviews never
    mutates ``content_hash``.
    """
    base = Path(base_dir) if base_dir is not None else None
    files: dict[str, bytes] = {
        "definition.json": claim_definition_bytes(
            entry, base, body_text=body_text, docs_text=docs_text
        ),
    }
    fmt = claim_data_format(entry)
    for key in ("data_path", "table_path"):
        if entry.get(key) is not None and not isinstance(entry[key], str):
            raise ValueError(f"a claim's {key} must be a path in quotes, not {entry[key]!r}.")
    if fmt == "toml":
        if payload_bytes is not None:
            files["data.toml"] = payload_bytes
        elif base is not None and entry.get("data_path"):
            p = base / entry["data_path"]
            if _is_file(p):
                files["data.toml"] = p.read_bytes()
    elif fmt == "csv":
        if payload_bytes is not None:
            files["table.csv"] = payload_bytes
        elif base is not None and (entry.get("table_path") or entry.get("data_path")):
            p = base / (entry.get("table_path") or entry["data_path"])
            if _is_file(p):
                files["table.csv"] = p.read_bytes()
    elif fmt == "inline":
        if payload_bytes is not None:
            files["data.json"] = payload_bytes
        else:
            raw_source = entry.get("data") if "data" in entry and entry["data"] is not None else entry.get("values")
            raw_vals = _json_canonical(raw_source or {})
            files["data.json"] = (
                json.dumps(raw_vals, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=True) + "\n"
            ).encode("utf-8")

    # A claim's files are text git keeps: with LF line endings, whatever a checkout wrote
    # (CRLF in a Windows clone with autocrlf), so a review of the claim, or a pin of it, holds
    # in every clone of the commit
    files = {name: data.replace(b"\r\n", b"\n") for name, data in files.items()}
    return sorted(files.items(), key=lambda pair: pair[0])


#: Where a ``[tables.*]`` entry's structured data is staged in its bundle, by format.
TABLE_BUNDLE_DATA_FILES = {"csv": "data.csv", "toml": "data.toml", "inline": "data.json"}


def table_data_format(entry: dict) -> str:
    """The structured format of a ``[tables.*]`` entry: ``csv``, ``toml``, ``inline``, or ``display`` (Tier 1).

    Tier 2 says it by its ``path``'s ending, Tier 3 by its ``data_path``'s, or
    inline ``data``. A Tier 1 table is a display file alone (``.tex``,
    ``.html``, ``.png``...) and has no structured data.
    """
    path = entry.get("path")
    if isinstance(path, str):
        ending = Path(path).suffix.lower()
        if ending in (".csv", ".toml"):
            return ending[1:]
    data_path = entry.get("data_path")
    if isinstance(data_path, str) and data_path.strip():
        return "csv" if Path(data_path).suffix.lower() == ".csv" else "toml"
    if "data" in entry and entry["data"] is not None:
        return "inline"
    return "display"


def table_is_structured(entry: dict) -> bool:
    """Whether a ``[tables.*]`` entry is Tier 2 or Tier 3: kept as a ``table_bundle``, not as a display file."""
    return table_data_format(entry) != "display"


def table_data_file(entry: dict) -> Optional[str]:
    """The declared (relative) file holding a structured table's data: Tier 2 ``path``, Tier 3 ``data_path``; else None."""
    fmt = table_data_format(entry)
    if fmt in ("csv", "toml"):
        path = entry.get("path")
        if isinstance(path, str) and Path(path).suffix.lower() == f".{fmt}":
            return path
        data_path = entry.get("data_path")
        return data_path if isinstance(data_path, str) and data_path.strip() else None
    return None


def table_definition_dict(entry: dict, base_dir: Optional[Union[str, Path]] = None, *, docs_text: Optional[str] = None) -> dict:
    """The canonical ``definition.json`` of a structured table (spec §3.2).

    What its data means, not the data, and only that, as a claim's
    definition is: normalized ``key_cols`` (a ``key_col`` is a list of one),
    ``data_format``, sorted explicit ``depends_on``, ``units``, ``bounds``,
    ``verified_by`` and its resolved write-up. Never ``publish``/``keep``/
    ``lock``, inline ``data``, any path (display, preview, data), or what
    only presents it (``name``, ``description``, ``tags``...): a redrawn
    display, a moved file or a retitled table leaves it, and a
    ``scope = "definition"`` review of it, unchanged. Being made of fields
    no manifest check rewrites, it is the same read from a checked
    manifest (the index) as from the raw TOML (a snapshot, a pin).
    """
    base = Path(base_dir) if base_dir is not None else None
    defn: dict = {"data_format": table_data_format(entry), "depends_on": _normalize_depends_on(entry, kind="table")}
    key_cols = entry.get("key_cols")
    if key_cols is None and isinstance(entry.get("key_col"), str):
        key_cols = [entry["key_col"]]
    if isinstance(key_cols, (list, tuple)) and key_cols:
        defn["key_cols"] = [str(column) for column in key_cols]
    for key in ("units", "bounds", "verified_by"):
        if entry.get(key):
            defn[key] = _canonical_spec_value(entry[key])
    resolved_docs: Optional[str] = None
    if docs_text is not None:
        resolved_docs = _normalize_text(docs_text)
    elif isinstance(entry.get("docs"), str) and entry["docs"]:
        resolved_docs = _normalize_text(entry["docs"])
    elif isinstance(entry.get("docs_path"), str) and entry["docs_path"].strip() and base is not None:
        docs_file = base / entry["docs_path"]
        if _is_file(docs_file):
            resolved_docs = _normalize_text(docs_file.read_text(encoding="utf-8"))
    if resolved_docs is not None:
        defn["docs"] = resolved_docs
    return defn


def table_bundle_files(
    entry: dict,
    base_dir: Optional[Union[str, Path]] = None,
    *,
    docs_text: Optional[str] = None,
    payload_bytes: Optional[bytes] = None,
) -> list[tuple[str, bytes]]:
    """Sorted ``(relative_name, bytes)`` of a structured table's bundle: ``definition.json`` and its ``data.*``.

    Only deterministic, git-tracked structured bytes: never the display file
    or the preview, whose renders may differ from build to build (spec §3.2).
    Line endings are LF, whatever a checkout wrote.
    """
    base = Path(base_dir) if base_dir is not None else None
    definition = table_definition_dict(entry, base, docs_text=docs_text)
    files: dict[str, bytes] = {"definition.json": _definition_bytes(definition)}
    fmt = definition["data_format"]
    name = TABLE_BUNDLE_DATA_FILES.get(fmt)
    if name is not None:
        if payload_bytes is not None:
            files[name] = payload_bytes
        elif fmt == "inline":
            files[name] = (
                json.dumps(_json_canonical(entry.get("data") or {}), sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=True) + "\n"
            ).encode("utf-8")
        elif base is not None:
            declared = table_data_file(entry)
            if declared is not None and _is_file(base / declared):
                files[name] = (base / declared).read_bytes()
    files = {name: data.replace(b"\r\n", b"\n") for name, data in files.items()}
    return sorted(files.items(), key=lambda pair: pair[0])


def reads_markdown() -> bool:
    """Whether the reader of Markdown is installed: the tool has it, and a project with the client alone has not.

    What a review covers of a text that cites a checked number is found
    by it (:func:`definition_reviewed`), and so is the tool's to say: a
    project's own script reads a claim's or a table's values, with the
    ``content_hash`` of what it read, and no ``spec_hash``.
    """
    global _READS_MARKDOWN
    if _READS_MARKDOWN is None:
        import importlib.util

        _READS_MARKDOWN = importlib.util.find_spec("markdown_it") is not None
    return _READS_MARKDOWN


_READS_MARKDOWN: Optional[bool] = None


def _bundle_hashes(
    bundle: list[tuple[str, bytes]], *, claim: bool = False, reviewed: bool = True,
) -> tuple[str, ContentHash, list["FileEntry"]]:
    """A bundle's ``spec_hash``, of its definition as a review covers it, and its ``content_hash``, of its files as they are.

    :param reviewed: False for the ``content_hash`` alone, with ``""`` as the ``spec_hash``.
    """
    entries: list[FileEntry] = []
    spec_hash = ""
    for rel_name, raw_bytes in bundle:
        if rel_name == "definition.json" and reviewed:
            spec_hash = spec_hash_of_definition(raw_bytes, claim=claim)
        entries.append(FileEntry(path=rel_name, size_bytes=len(raw_bytes), content_hash=format_hash(hashlib.sha256(raw_bytes).hexdigest())))
    return spec_hash, hash_listing(entries), entries


def hash_table(
    entry: dict,
    base_dir: Optional[Union[str, Path]] = None,
    *,
    docs_text: Optional[str] = None,
    payload_bytes: Optional[bytes] = None,
    reviewed: bool = True,
) -> tuple[str, ContentHash]:
    """``(spec_hash, content_hash)`` of a structured table, as :func:`stage_table_bundle` would stage it.

    :param reviewed: False where only the ``content_hash`` is asked for: the ``spec_hash`` is then ``""`` (:func:`reads_markdown`).
    """
    bundle = table_bundle_files(entry, base_dir, docs_text=docs_text, payload_bytes=payload_bytes)
    spec_hash, content, _ = _bundle_hashes(bundle, reviewed=reviewed)
    return spec_hash, content


def table_data_hash(entry: dict, base_dir: Union[str, Path]) -> Optional[str]:
    """The hash of a structured table's data alone, as its bundle holds it (``data.*``), whatever its definition says; None if it has none."""
    _, _, entries = _bundle_hashes(table_bundle_files(entry, base_dir))
    return next((file.content_hash for file in entries if file.path.startswith("data.")), None)


def stage_table_bundle(
    entry: dict,
    base_dir: Optional[Union[str, Path]],
    dest_dir: Union[str, Path],
    *,
    docs_text: Optional[str] = None,
    payload_bytes: Optional[bytes] = None,
) -> tuple[str, ContentHash]:
    """Write a structured table's bundle into *dest_dir*; return ``(spec_hash, content_hash)``.

    ``content_hash`` equals :func:`hash_directory` of *dest_dir*, the same in
    a snapshot, a full pin and a bare-git ``mode = "results"`` pin.
    """
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    bundle = table_bundle_files(entry, base_dir, docs_text=docs_text, payload_bytes=payload_bytes)
    for rel_name, raw_bytes in bundle:
        (dest / rel_name).write_bytes(raw_bytes)
    spec_hash, content, _ = _bundle_hashes(bundle)
    return spec_hash, content


def hash_claim(
    entry: dict,
    base_dir: Optional[Union[str, Path]] = None,
    *,
    body_text: Optional[str] = None,
    docs_text: Optional[str] = None,
    payload_bytes: Optional[bytes] = None,
    reviewed: bool = True,
) -> tuple[str, ContentHash]:
    """Compute ``(spec_hash, content_hash)`` for a claim.

    :param reviewed: False where only the ``content_hash`` is asked for: the ``spec_hash`` is then ``""`` (:func:`reads_markdown`).

    ``spec_hash`` is the SHA-256 of ``definition.json`` with the text of
    its checked numbers left out (:func:`spec_hash_of_definition`): the same
    before and after a refresh of the data.
    ``content_hash`` is the exact directory listing hash (:func:`hash_listing`)
    of the canonical staged bundle, matching ``hash_directory(staged_dir)``:
    of the data and of the definition as typed.
    """
    bundle = claim_bundle_files(
        entry,
        base_dir,
        body_text=body_text,
        docs_text=docs_text,
        payload_bytes=payload_bytes,
    )
    spec_hash, content, _ = _bundle_hashes(bundle, claim=True, reviewed=reviewed)
    return spec_hash, content


def stage_claim_bundle(
    entry: dict,
    base_dir: Optional[Union[str, Path]],
    dest_dir: Union[str, Path],
    *,
    body_text: Optional[str] = None,
    docs_text: Optional[str] = None,
    payload_bytes: Optional[bytes] = None,
) -> tuple[str, ContentHash]:
    """Write a claim's canonical staged bundle files into *dest_dir* and return ``(spec_hash, content_hash)``."""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    bundle = claim_bundle_files(
        entry,
        base_dir,
        body_text=body_text,
        docs_text=docs_text,
        payload_bytes=payload_bytes,
    )
    for rel_name, raw_bytes in bundle:
        (dest / rel_name).write_bytes(raw_bytes)
    spec_hash, content, _ = _bundle_hashes(bundle, claim=True)
    return spec_hash, content


#: Runtime, computed, operational, or machine-local keys excluded from canonical asset ``spec_hash``.
_SPEC_EXCLUDED_KEYS = frozenset({
    "kind",
    "version",
    "id",
    "ref",
    "pipeline",
    "location",
    "content_hash",
    "definition_hash",
    "spec_hash",
    "size_bytes",
    "row_count",
    "rows",
    "not_hashed",
    "columns",
    "glimpse",
    "date_range",
    "last_dates",
    "file_count",
    "extensions",
    "versions",
    "metrics",
    "pinned_inputs",
    "trained_with",
    "trained_from",
    "inputs_now",
    "stale_inputs",
    "links_out",
    "cited_by",
    "files",
    "linked_charts",
    "resolved_path",
    "modified_at",
    "docs",
    "docs_path",
    "inputs",
    "depends_on",
    "derived_from",
    "trained_on",
    "dataframe",
    "series",
    "publish",
    "publishable",
    "keep",
    "lock",
    "data",
    "values",
    "path",
    "data_path",
    "preview_path",
    "excel_path",
    "metrics_path",
    "body",
    "body_path",
    "table_path",
    "provenance_path",
    "code",
    "code_hash",
})


#: The fields of an asset's entry, by what a review of its method makes of them: the one list, for every kind. One that is
#: in none of the three is a field of the author's own. It may say how the asset is made, so it is part of the method
METHOD_FIELDS = frozenset({
    # What it is made from, and where its data comes from
    "depends_on", "trained_on", "derived_from", "dataframe", "source", "sources", "providers", "provider_links", "pull_method", "table", "query",
    "mnemonic", "format", "read_options", "order_by",
    # What its data is
    "date_col", "key_col", "key_cols", "series", "unit", "units", "bounds", "frequency", "observation_period", "release_lag", "release_timing",
    "seasonal_adjustment", "as_of", "start_date", "end_date", "tier",
    # How it is made and checked, in words, in tests and in code
    "docs", "docs_path", "code", "verified_by",
    # What a chart written as text draws, and how
    "x", "y", "y2", "y_scale", "shade", "pivot", "type", "sources_line",
})
#: These only describe it: what it is called and filed under, who answers for it, and who may use it
ONLY_DESCRIBES = frozenset({
    "name", "title", "description", "tags", "aliases", "collection", "lead", "order", "publications", "maintainer", "contributors",
    "provider_contact", "license", "license_expiration", "restrictions", "access_types", "contact_required", "pre_approved",
    "caption",
})
#: And these are its data and its text, where its files are, and what ChartBook does with them
NO_PART_OF_A_METHOD = frozenset({
    "data", "values", "body", "body_path", "path", "data_path", "table_path", "preview_path", "excel_path", "metrics_path",
    "publish", "keep", "lock", "lock_output",
    "shown_by",  # pictures at the end of a claim's text
})
#: Of a column (``[dataframes.x.series.y]``), whose description says what its numbers are
ONLY_DESCRIBES_A_COLUMN = frozenset({"name", "title", "tags"})


def method_in(definition: Mapping[str, Any]) -> dict:
    """How an asset is made, of its *definition*: the fields that a review of its method reads (:data:`METHOD_FIELDS`), and those of the author's own."""
    left_out = ONLY_DESCRIBES | NO_PART_OF_A_METHOD
    if "drawn_from" not in definition:
        left_out -= {"caption"}  # of anything but a chart written as text it was a field of the author's own, and reviews from before 0.9.3 cover it
    if definition.get("kind") != "claim":
        left_out -= {"shown_by"}  # so was this, of anything but a claim
    found = {key: value for key, value in definition.items() if key not in left_out}
    if isinstance(found.get("series"), dict):
        columns = {name: {key: value for key, value in one.items() if key not in ONLY_DESCRIBES_A_COLUMN} for name, one in found.pop("series").items() if isinstance(one, dict)}
        said = {name: one for name, one in columns.items() if one}
        found.update({"series": said} if said else {})
    return found


#: What the ``definition.json`` of a claim or of a structured table has (:func:`claim_definition_dict`, :func:`table_definition_dict`)
_IN_A_BUNDLE = frozenset({"body", "data_format", "depends_on", "key_col", "key_cols", "units", "bounds", "verified_by", "docs"})


def beside_its_bundle(entry: Mapping[str, Any], claim: bool = False) -> dict:
    """What the *entry* of a claim or a structured table says of how it is made and its ``definition.json`` has not: its ``sources``, a field of the author's own.

    That file is as it was made by every ChartBook, and its hash is in
    lockfiles and reviews. A review of a method covers these too, as it does
    of a chart.
    """
    return {
        key: _canonical_spec_value(value) for key, value in method_in(entry).items()
        if isinstance(key, str) and not key.startswith("_") and key not in _IN_A_BUNDLE | _SPEC_EXCLUDED_KEYS and not (claim and key == "shown_by") and value not in (None, "", [], {})
    }


def of_its_bundle(definition: Mapping[str, Any]) -> dict:
    """*definition* as a review from before 0.9.2 covers it: of a claim or a structured table, without :func:`beside_its_bundle`."""
    return {key: value for key, value in definition.items() if key in _IN_A_BUNDLE} if "data_format" in definition else dict(definition)


def method_of_a_table(spec_hash: str, entry: Mapping[str, Any]) -> str:
    """The hash of a structured table's method: its *spec_hash*, or another where its entry says more than its ``definition.json`` (:func:`beside_its_bundle`)."""
    more = beside_its_bundle(entry)
    return method_hash_of({"definition": spec_hash, **more}) if more else spec_hash


def method_hash_of(covered: Mapping[str, Any]) -> str:
    """The hash that a review of a method names, of a definition as a review covers it (:func:`definition_reviewed`)."""
    return format_hash(hashlib.sha256(_definition_bytes(method_in(covered))).hexdigest())


def _canonical_spec_value(value):
    """Canonical JSON-safe value for ``spec_hash`` with normalized line endings."""
    if isinstance(value, str):
        return _normalize_text(value)
    if isinstance(value, dict):
        return {
            str(k): _canonical_spec_value(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
            if not str(k).startswith("_") and v is not None
        }
    if isinstance(value, (list, tuple)):
        return [_canonical_spec_value(item) for item in value]
    return _json_canonical(value)


def write_up_file(kind: str, entry: dict) -> Optional[str]:
    """The file an asset's write-up is in, as its entry names it; None where the text is in the entry, or it has none. A note is its own write-up."""
    if kind == "note" and entry.get("path") and "docs" not in entry and not str(entry["path"]).lower().endswith(".ipynb"):
        return str(entry["path"])
    if isinstance(entry.get("docs"), str) and entry["docs"]:
        return None
    return entry["docs_path"] if isinstance(entry.get("docs_path"), str) and entry["docs_path"].strip() else None


def _as_it_is_read(kind: str, entry: dict, base: Optional[Path]) -> dict:
    """*entry* with what :func:`chartbook.manifest.load_manifest` fills in of it, so that an entry as it is typed, which a pin and a snapshot hash, and one as it is read, which an index hashes, are one definition.

    A series' ``column`` is its key, a notebook's ``name`` its first
    heading, and the ``collection`` of a note or a notebook has no blanks
    around it. Of any other kind a ``collection`` stays as it is typed, and
    a review from before 0.9.2 is of it so.
    """
    filled = dict(entry)
    if kind in ("note", "notebook") and isinstance(entry.get("collection"), str):
        filled["collection"] = entry["collection"].strip()
    if kind == "dataframe" and isinstance(entry.get("series"), dict):
        filled["series"] = {name: {"column": name, **one} if isinstance(one, dict) else one for name, one in entry["series"].items()}
    if kind == "notebook" and base is not None and "name" not in entry and isinstance(entry.get("path"), str) and _is_file(base / entry["path"]):
        from chartbook.utils import name_of_page

        title = name_of_page(base / entry["path"], base)
        if title:
            filled["name"] = title
    return filled


def _declared_of(reference: str, manifest: Optional[Mapping[str, Any]], base: Optional[Path]) -> Mapping[str, Any]:
    """What is declared of the dataframe that a chart written as text is drawn from; nothing of one that *manifest* does not have."""
    from chartbook.refs import parse_asset_ref
    from chartbook.sourcing import NotKnownError, printed_of

    if manifest is None:
        return {}
    if isinstance(manifest.get("base_dir"), (str, Path)):
        base = Path(manifest["base_dir"])  # where its pins are: a copy staged to be published has none
    try:
        if base is None and not parse_asset_ref(reference).is_local:
            raise NotKnownError("nobody said which folder its pins are in.")
        return printed_of(reference, manifest, base if base is not None else Path())
    except NotKnownError as error:
        raise OSError(f"what is declared of {reference} cannot be read here: {error}") from error
    except ValueError:
        return {}  # no reference: said as the manifest is loaded


def words_drawn(name: Optional[str], entry: Mapping[str, Any], manifest: Optional[Mapping[str, Any]], base: Optional[Path]) -> dict:
    """What a chart written as text prints whatever its points are (:func:`chartbook.textcharts.drawn_words`), with what its dataframe declares.

    :raises OSError: Where what another pipeline declares cannot be read here.
    """
    from chartbook import textcharts

    try:
        return textcharts.drawn_words(name, entry, _declared_of(entry["data"].strip(), manifest, base))
    except OSError:
        from chartbook.publish import words_staged

        said = words_staged(base, name) if base is not None else None
        if said is None:
            raise
        return said


def asset_spec_dict(
    kind: str,
    entry: dict,
    base_dir: Optional[Union[str, Path]] = None,
    *,
    body_text: Optional[str] = None,
    docs_text: Optional[str] = None,
    inputs: Optional[Iterable[str]] = None,
    name: Optional[str] = None,
    manifest: Optional[Mapping[str, Any]] = None,
) -> dict:
    """Build the canonical specification dict for any of ChartBook's 8 asset kinds.

    - For ``claim``: identical to :func:`claim_definition_dict`.
    - For ``dataframe``, ``chart``, ``table``, ``model``, ``notebook``, ``note``, ``file``:
      captures declared manifest metadata, declared ``series`` specs, sorted
      canonical ``depends_on``, and normalized ``docs`` text while excluding
      operational keys (``publish``, ``keep``, ``lock``), inline ``data``,
      runtime bytes, row counts, glimpses, dates, and file paths.

    :param manifest: The manifest that *entry* is in, whole. A chart written
        as text prints names and units that its dataframe declares
        (:func:`chartbook.textcharts.drawn_words`), and they are found by it.
        Without it, the dataframe is one that declares none.
    :raises OSError: Of such a chart whose dataframe is another pipeline's,
        and what that one declares cannot be read here. A hash without it would
        be another, and end reviews for no reason.
    """
    kind_lower = str(kind).lower()
    if kind_lower == "claim":
        return claim_definition_dict(entry, base_dir, body_text=body_text, docs_text=docs_text)

    base = Path(base_dir) if base_dir is not None else None
    entry = _as_it_is_read(kind_lower, entry, base)
    spec: dict = {"kind": kind_lower}

    for key, value in sorted(entry.items(), key=lambda kv: str(kv[0])):
        if not isinstance(key, str) or key.startswith("_") or key in _SPEC_EXCLUDED_KEYS or value is None:
            continue
        if key == "name" and entry.get("_name_is_its_heading"):
            continue  # said once, in the text: no entry of chartbook.toml has it
        if key == "tags" and isinstance(value, (list, tuple)):
            # In Title Case, as every version has hashed them: the capitals of a tag are no part of how
            # an asset is made, so a review of it holds when they change
            spec[key] = sorted(str(t).title() for t in value)
        else:
            spec[key] = _canonical_spec_value(value)

    resolved_depends = _normalize_depends_on(entry, kind=kind_lower, inputs=inputs)
    if resolved_depends:
        spec["depends_on"] = resolved_depends
    if kind_lower == "chart" and isinstance(entry.get("data"), str):
        from chartbook import textcharts

        if textcharts.is_text(entry, name):
            # Of the dataframes in `depends_on`, the one that a chart written as text is drawn from
            spec["drawn_from"] = _canonical_spec_value(entry["data"].strip())
            words = _canonical_spec_value(words_drawn(name, entry, manifest, base))
            spec.update({"drawn_words": words} if words else {})

    # Canonical series specifications on Dataframes (units, bounds, range, descriptions)
    if kind_lower == "dataframe" and isinstance(entry.get("series"), dict) and entry["series"]:
        series_spec: dict = {}
        for col_name, col_entry in sorted(entry["series"].items(), key=lambda kv: str(kv[0])):
            if not isinstance(col_entry, dict):
                continue
            col_clean = {
                str(k): _canonical_spec_value(v)
                for k, v in sorted(col_entry.items(), key=lambda kv: str(kv[0]))
                if not str(k).startswith("_") and v is not None
            }
            if col_clean:
                series_spec[str(col_name)] = col_clean
        if series_spec:
            spec["series"] = series_spec

    # Normalized docs text (from inline docs or docs_path file)
    resolved_docs: Optional[str] = None
    if docs_text is not None:
        resolved_docs = _normalize_text(docs_text)
    elif isinstance(entry.get("docs"), str) and entry["docs"]:
        resolved_docs = _normalize_text(entry["docs"])
    elif base is not None and (written_in := write_up_file(kind_lower, entry)) is not None:
        dp = base / written_in
        if _is_file(dp):
            try:
                resolved_docs = _normalize_text(dp.read_text(encoding="utf-8"))
            except OSError:
                resolved_docs = None
    if resolved_docs is not None:
        spec["docs"] = resolved_docs

    return spec


def hash_asset_spec(kind: str, entry: dict, base_dir: Optional[Union[str, Path]] = None, *, name: Optional[str] = None, manifest: Optional[Mapping[str, Any]] = None) -> str:
    """Compute canonical ``spec_hash`` (``sha256:<hex>``) for any asset kind.

    Distinct from v1's table/query ``definition_hash``. Routine data refreshes
    do not change ``spec_hash`` unless the asset's declaration, units/bounds,
    inputs, or write-up text change: a number its write-up cites by a
    checked link is no part of it (:func:`definition_reviewed`).
    """
    return definition_hashes(kind, entry, base_dir, name=name, manifest=manifest)[0]


def definition_now(kind: str, entry: dict, base_dir: Optional[Union[str, Path]] = None, *, name: Optional[str] = None, manifest: Optional[Mapping[str, Any]] = None) -> Optional[dict]:
    """The definition of an asset as a review of it covers it (:func:`definition_reviewed`), and of a claim or a table :func:`beside_its_bundle`; None if unreadable."""
    kind = str(kind).lower()
    try:
        if kind == "table" and table_is_structured(entry):
            return {**definition_reviewed(table_definition_dict(entry, base_dir)), **beside_its_bundle(entry)}
        return {**definition_reviewed(asset_spec_dict(kind, entry, base_dir, name=name, manifest=manifest), claim=kind == "claim"), **(beside_its_bundle(entry, claim=True) if kind == "claim" else {})}
    except (OSError, ValueError, TypeError):
        return None


def method_hash(kind: str, entry: dict, base_dir: Optional[Union[str, Path]] = None, *, docs_text: Optional[str] = None, name: Optional[str] = None, manifest: Optional[Mapping[str, Any]] = None) -> str:
    """The hash of how an asset is made, which a review of its method names: of its definition, what :func:`method_in` leaves."""
    kind = str(kind).lower()
    if kind == "table" and table_is_structured(entry):
        return method_of_a_table(definition_hashes(kind, entry, base_dir, docs_text=docs_text, name=name)[0], entry)
    covered = definition_reviewed(method_in(asset_spec_dict(kind, entry, base_dir, docs_text=docs_text, name=name, manifest=manifest)), claim=kind == "claim")
    return method_hash_of({**covered, **(beside_its_bundle(entry, claim=True) if kind == "claim" else {})})


def definition_hashes(kind: str, entry: dict, base_dir: Optional[Union[str, Path]] = None, *, docs_text: Optional[str] = None, name: Optional[str] = None, manifest: Optional[Mapping[str, Any]] = None) -> tuple[str, str]:
    """The hash of an asset's definition, its ``spec_hash``, and that of it as typed, which was its ``spec_hash`` before 0.9.0.

    The one function that hashes it, for an index, a snapshot and a pin:
    *entry* as it is typed or as it is read gives the same
    (:func:`_as_it_is_read`).

    The two differ where its text cites a checked number: the number is in
    the second (:func:`definition_reviewed`). A review recorded before
    0.9.0 names the second (:func:`chartbook.reviewed.is_of_definition`).
    """
    kind = str(kind).lower()
    if kind == "table" and table_is_structured(entry):
        definition = table_definition_dict(entry, base_dir, docs_text=docs_text)
    else:
        definition = asset_spec_dict(kind, entry, base_dir, docs_text=docs_text, name=name, manifest=manifest)
    covered = definition_reviewed(definition, claim=kind == "claim")
    typed = format_hash(hashlib.sha256(_definition_bytes(definition)).hexdigest())
    return typed if covered == definition else format_hash(hashlib.sha256(_definition_bytes(covered)).hexdigest()), typed
