"""Settings: where this machine keeps things, read in layers.

Three files, and the environment above them:

- the user's ``~/.chartbook/settings.toml``;
- the organization's system-wide file, ``/etc/chartbook/settings.toml``
  on Unix and macOS, ``%ProgramData%\\chartbook\\settings.toml`` on Windows,
  or the file ``CHARTBOOK_SYSTEM_SETTINGS`` names;
- the defaults under ``~/.chartbook``.

Each layer is consulted only where the one above it is silent, key by
key, so an organization sets the store once for every machine and a user
keeps their own choices for everything else::

    ~/.chartbook/
    ├── catalog.toml         # the global catalog (optional)
    ├── settings.toml        # the user's settings
    ├── sources.toml         # the machine's urls and credentials for [sources]
    ├── trust.toml           # the pipelines and repositories this user trusts a build of
    ├── machine-id           # what tells this machine's notes in a store from another's
    ├── store/               # the store, unless settings say otherwise
    ├── cache/               # what was read from a remote store
    └── git/                 # clones of git dependencies

``[store] url`` says where the store is: a folder (a bare path or
``file:///``), or another kind of store a plugin provides, by its scheme
(a store in an S3 bucket, ``s3://bucket/prefix``, is not opened by this
version: :class:`chartbook.store.StoreNotAvailableError`).
``CHARTBOOK_STORE`` overrides it. ``[git] path`` and
``CHARTBOOK_GIT_CACHE`` do the same for the git cache, ``[cache] path`` and
``CHARTBOOK_CACHE`` for the cache of a remote store; ``[catalog] path``
names the default catalog. Which store a machine uses is never a fact
about a pipeline, so none of this is in a ``chartbook.toml``. Nor is how a
site looks: ``[site] writer``, ``theme`` and ``accent_color``, the same for
every pipeline and catalog one user or one organization builds
(:func:`get_site_look`).
"""

import contextlib
import contextvars
import functools
import os
import re
import stat
import warnings
from pathlib import Path
from typing import NamedTuple, Optional, Union

import tomli
import tomli_w

from chartbook import jsonfile, tomlfile

from chartbook.replacing import replace_when_let, rewrite_when_let

#: The environment variable that says where the store is, when it is set.
STORE_ENV_VAR = "CHARTBOOK_STORE"
#: Names the organization's settings file, read where the user's is silent.
SYSTEM_SETTINGS_ENV_VAR = "CHARTBOOK_SYSTEM_SETTINGS"

#: The environment variable that says where git dependencies are fetched to.
GIT_CACHE_ENV_VAR = "CHARTBOOK_GIT_CACHE"
#: The environment variable that says where a remote store's objects are kept once read.
CACHE_ENV_VAR = "CHARTBOOK_CACHE"
#: Set by a catalog build for the build of a version laid out from the store, whose files
#: anyone who can write the store may have written: see :func:`untrusted_source`.
UNTRUSTED_ENV_VAR = "CHARTBOOK_UNTRUSTED_SOURCE"
#: Set by a catalog build, beside :data:`UNTRUSTED_ENV_VAR`, for the build of a version laid out from
#: the store, and only there: a version is history no one can edit, so its manifest's old lines of a
#: look are passed over (:func:`chartbook.manifest._site_keys_said`). A folder the user has not
#: trusted is untrusted too, but it is theirs to edit, and is not passed over.
STORED_VERSION_ENV_VAR = "CHARTBOOK_STORED_VERSION"
#: Set by a catalog version build (:mod:`chartbook.versions`) so ``publish = false`` assets,
#: their Series, Reviews, and cross-link references are hard-excluded from version sites.
PUBLISHED_ONLY_ENV_VAR = "CHARTBOOK_PUBLISHED_ONLY"

#: Set by a run for the build of a git dependency, and for no other: ChartBook's copy of it, and the folder of the
#: project that depends on it, whose ``.env`` has the keys (:func:`chartbook.env.get`). It says nothing outside that copy
ASKED_BY_ENV_VAR = "CHARTBOOK_BUILD_ASKED_BY"

_reading_a_version: "contextvars.ContextVar[bool]" = contextvars.ContextVar("chartbook_reading_a_stored_version", default=False)


@contextlib.contextmanager
def reading_a_stored_version():
    """While files laid out from a store are read in this process: they are read as the build of a version reads them.

    A build says so to the process it starts, with :data:`UNTRUSTED_ENV_VAR`
    and :data:`STORED_VERSION_ENV_VAR`. This holds for the code inside it
    alone: another thread reads the user's own files as before.
    """
    token = _reading_a_version.set(True)
    try:
        yield
    finally:
        _reading_a_version.reset(token)


def untrusted_source() -> bool:
    """Whether this build is of files that came from a store, not from a folder of the user's.

    Such a build uses no template from the project's folder, copies only
    pages and pictures of its site folder, and lets no page take in a file
    from outside the site (``docs_src/design/versioned-catalog.md``).
    """
    return _reading_a_version.get() or os.environ.get(UNTRUSTED_ENV_VAR, "").strip() == "1"


def stored_version_build() -> bool:
    """Whether this build is of a version laid out from the store by a catalog build (:data:`STORED_VERSION_ENV_VAR`)."""
    return _reading_a_version.get() or (untrusted_source() and os.environ.get(STORED_VERSION_ENV_VAR, "").strip() == "1")


def published_only_build() -> bool:
    """Whether this build excludes ``publish = false`` assets (catalog version sub-sites)."""
    return os.environ.get(PUBLISHED_ONLY_ENV_VAR, "").strip() == "1"


def get_global_config_dir() -> Path:
    """Return the global chartbook config directory.

    :returns: ``~/.chartbook`` (works on Windows, macOS, and Linux).
    :rtype: Path
    """
    return Path.home() / ".chartbook"


def get_global_catalog_path() -> Path:
    """Return the path to the default global catalog.

    :returns: ``~/.chartbook/catalog.toml``
    :rtype: Path
    """
    return get_global_config_dir() / "catalog.toml"


def get_global_artifacts_dir() -> Path:
    """Return the path to the global artifacts directory.

    :returns: ``~/.chartbook/artifacts/``
    :rtype: Path
    """
    return get_global_config_dir() / "artifacts"


def get_global_docs_dir() -> Path:
    """Return the path to the global rendered docs directory.

    :returns: ``~/.chartbook/docs/``
    :rtype: Path
    """
    return get_global_config_dir() / "docs"


def get_global_settings_path() -> Path:
    """Return the path to the global settings file.

    :returns: ``~/.chartbook/settings.toml``
    :rtype: Path
    """
    return get_global_config_dir() / "settings.toml"


def read_global_settings() -> dict:
    """Read the user's settings file, ``~/.chartbook/settings.toml``.

    :returns: The parsed settings dictionary, or ``{}`` if the file does not exist.
    :rtype: dict
    """
    return _read_toml(get_global_settings_path(), "the user's settings")


def get_system_settings_path() -> Path:
    """The organization's settings file, which every user on the machine shares.

    ``CHARTBOOK_SYSTEM_SETTINGS`` if it is set; otherwise
    ``/etc/chartbook/settings.toml`` on Unix and macOS, and
    ``%ProgramData%\\chartbook\\settings.toml`` on Windows.
    """
    named = os.environ.get(SYSTEM_SETTINGS_ENV_VAR, "").strip()
    if named:
        return Path(named).expanduser()
    if os.name == "nt":
        base = os.environ.get("ProgramData") or r"C:\ProgramData"
        return Path(base) / "chartbook" / "settings.toml"
    return Path("/etc/chartbook/settings.toml")


def read_system_settings() -> dict:
    """Read the organization's settings file, or ``{}`` if there is none.

    A file that is named and not there, or that cannot be read or parsed,
    is reported with a warning and treated as absent: a fault in the
    organization's file must not stop every command on the machine.
    """
    path = get_system_settings_path()
    named = bool(os.environ.get(SYSTEM_SETTINGS_ENV_VAR, "").strip())
    try:
        return _read_toml(path, "the organization's settings", required=named)
    except ValueError as error:
        warnings.warn(f"{error} It is ignored.", stacklevel=2)
        return {}


def read_settings() -> dict:
    """The settings in force: the user's over the organization's, key by key.

    Each layer is consulted only where the one above it is silent. Within
    a table such as ``[store]``, the user's keys are added to the
    organization's, so an organization can set the store for every machine
    and a user can still choose everything else. Each layer is put in
    order first (:func:`_normalized`): a deprecated spelling is read as the
    current one, and a relative folder is made absolute against the file
    it is in, so that a key the user set is never shadowed by the same
    setting spelled differently below it. The environment variables
    (``CHARTBOOK_STORE``, ``CHARTBOOK_GIT_CACHE``) sit above both and are
    read by the functions that need them.

    :raises ValueError: If the user's file cannot be read or parsed, or a
        table in it is malformed; the message names the file.
    """
    merged = {}
    origin = get_system_settings_path()
    # The organization's file is one file for every user on the machine: a fault in it is said, and must not
    # stop every command. Table by table, so that a fault in its [cache] does not drop its [store] too, and
    # move every machine's snapshots to the default store without a word
    for key, value in read_system_settings().items():
        try:
            merged.update(_normalized({key: value}, origin))
        except ValueError as error:
            warnings.warn(f"{error} That table is ignored; the rest of the file is read.", stacklevel=2)
    for key, value in _normalized(read_global_settings(), get_global_settings_path()).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value
    return merged


def _normalized(settings: dict, origin: Path) -> dict:
    """One layer's settings, put in order, with every fault named after its file.

    ``[store] path`` is read as ``[store] url`` with a warning. A ``url``
    or ``path`` that is a relative folder is made absolute against the
    folder the settings file is in, not against wherever the command
    happens to run. A table that is not a table, or a ``[store]`` with no
    usable ``url``, is a fault of that file.

    :raises ValueError: Naming *origin*.
    """
    result: dict = {}
    for key, value in settings.items():
        result[key] = dict(value) if isinstance(value, dict) else value
    for table in ("store", "git", "cache", "catalog", "resolve", "auditors"):
        if table in result and not isinstance(result[table], dict):
            raise ValueError(
                f"{origin}: [{table}] must be a table, e.g. [{table}] with "
                f"{ {'store': 'url', 'resolve': 'default_host', 'auditors': 'enabled'}.get(table, 'path') } = \"...\"."
            )
    store = result.get("store")
    if store is not None:
        url = store.get("url")
        if url is not None and not isinstance(url, str):
            raise ValueError(
                f"{origin}: [store] url must be a string, the store's folder or URL, e.g. "
                f"url = \"/a/bigger/disk/chartbook-store\"; it is {url!r}."
            )
        if not (isinstance(url, str) and url.strip()):
            path = store.get("path")
            if isinstance(path, str) and path.strip():
                warnings.warn(
                    f"{origin}: [store] path is now [store] url. It is read as a folder this once; "
                    f"rename the key.",
                    stacklevel=3,
                )
                url = path
            else:
                raise ValueError(
                    f"{origin}: [store] needs a 'url', e.g. url = \"/a/bigger/disk/chartbook-store\"."
                )
        store.pop("path", None)
        store["url"] = _absolute_if_folder(url.strip(), origin)
    git = result.get("git")
    if git is not None:
        path = git.get("path")
        if not (isinstance(path, str) and path.strip()):
            said = f" It is {path!r}, not a folder's name." if path is not None else ""
            raise ValueError(f"{origin}: [git] needs a 'path', e.g. path = \"/a/bigger/disk/chartbook-git\".{said}")
        git["path"] = str(_absolute_if_folder(path.strip(), origin))
    cache = result.get("cache")
    if cache is not None:
        path = cache.get("path")
        if not (isinstance(path, str) and path.strip()):
            said = f" It is {path!r}, not a folder's name." if path is not None else ""
            raise ValueError(f"{origin}: [cache] needs a 'path', e.g. path = \"/a/bigger/disk/chartbook-cache\".{said}")
        cache["path"] = str(_absolute_if_folder(path.strip(), origin))
    catalog = result.get("catalog")
    if catalog is not None and "path" in catalog:
        path = catalog["path"]
        if not isinstance(path, str):
            raise ValueError(
                f"{origin}: [catalog] path must be a string, e.g. path = \"~/catalogs/rates/catalog.toml\"."
            )
        if path.strip():
            # As the store, the git cache and the cache are: relative to the
            # settings file, not to wherever the command happens to be run
            catalog["path"] = str(_absolute_if_folder(path.strip(), origin))
        else:
            catalog["path"] = ""
    resolve = result.get("resolve")
    if resolve is not None and "default_host" in resolve:
        host = resolve["default_host"]
        if not isinstance(host, str) or host.strip().startswith("-"):
            raise ValueError(
                f"{origin}: [resolve] default_host must be a git host, e.g. default_host = \"github.com\", "
                f"an address its repositories are under, e.g. \"https://gitlab.example.org/group\", "
                f"or \"\" for none."
            )
        host = host.strip()
        if not re.match(r"^([A-Za-z]:)?[\\/]\Z", host):
            host = host.rstrip("/\\")  # but a root folder, / or C:\\, keeps its separator
        if _is_folder(host):
            host = str(_absolute_if_folder(os.path.expanduser(host), origin))  # a folder of repositories
        resolve["default_host"] = host
    auditors = result.get("auditors")
    if auditors is not None:
        unknown_a = sorted(set(auditors) - {"enabled", "options"})
        if unknown_a:
            raise ValueError(
                f"{origin}: [auditors] has unknown {'key' if len(unknown_a) == 1 else 'keys'} {', '.join(unknown_a)}. "
                f"Allowed: enabled, options."
            )
        enabled = auditors.get("enabled", [])
        if not isinstance(enabled, list) or not all(isinstance(x, str) and x.strip() for x in enabled):
            raise ValueError(
                f"{origin}: [auditors] enabled must be a list of non-empty auditor names, "
                f'e.g. enabled = ["my_auditor"].'
            )
        auditors["enabled"] = [x.strip() for x in enabled]
        opts = auditors.get("options", {})
        if not isinstance(opts, dict):
            raise ValueError(f"{origin}: [auditors.options] must be a table of per-auditor option tables.")
        clean_opts: dict[str, dict[str, str]] = {}
        for aname, aval in opts.items():
            if not isinstance(aval, dict):
                raise ValueError(f"{origin}: [auditors.options.{aname}] must be a table of key = value options.")
            clean_opts[str(aname)] = {str(k): str(v) for k, v in aval.items()}
        auditors["options"] = clean_opts
    return result


def configured_auditors() -> tuple[list[str], dict[str, dict[str, str]]]:
    """Return ``(enabled_names, options_by_name)`` configured under ``[auditors]`` in settings.toml."""
    settings = read_settings()
    aud = settings.get("auditors")
    if not isinstance(aud, dict):
        return [], {}
    enabled = [str(x) for x in (aud.get("enabled") or []) if isinstance(x, str) and x.strip()]
    opts_raw = aud.get("options") if isinstance(aud.get("options"), dict) else {}
    opts = {
        str(name): {str(k): str(v) for k, v in table.items()}
        for name, table in opts_raw.items()
        if isinstance(table, dict)
    }
    return enabled, opts


def _absolute_if_folder(url: str, origin: Path) -> str:
    """A folder URL made absolute against the settings file's own folder; another URL as it is."""
    if store_kind(url) != "folder":
        return url
    try:
        expanded = Path(_folder_text(url)).expanduser()
    except RuntimeError:  # ~someone, for a user this machine does not know
        raise ValueError(f"{origin}: {url!r} names a user this machine does not know.") from None
    if not expanded.is_absolute():
        expanded = origin.parent / expanded
    return str(Path(os.path.abspath(expanded)))


def _folder_text(url: str) -> str:
    """The path inside a folder URL: the text itself, or what follows ``file://``.

    :raises ValueError: For ``file://host/...``: a file store is a folder on
        this machine, and a host is not read as a relative path by mistake.
    """
    text = url.strip()
    if not text.lower().startswith("file://"):
        return text
    from urllib.parse import unquote

    # A URL's path is percent-encoded: file:///C:/My%20Drive/store, as a browser or Path.as_uri() writes it
    text = unquote(text[len("file://"):])
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", text):
        text = text[1:]  # file:///C:/x names the drive, not a root folder
    if os.name == "nt" and re.match(r"^/{3,}[^/]", text):
        text = "//" + text.lstrip("/")  # file://///server/share, as Explorer writes a network folder: //server/share
    # On Windows a drive may follow at once (file://C:/x). Anything else is
    # a host: user:password@host would otherwise be read as drive U:
    on_a_drive = os.name == "nt" and re.match(r"^[A-Za-z]:([\\/]|$)", text)
    if text and not text.startswith("/") and not on_a_drive:
        raise ValueError(
            f"The store {shown_store_url(url)!r} names a host; a file:// store is a folder on this machine, "
            f"written file:///path. For a folder on a shared drive, mount it and give its path."
        )
    if on_a_drive and len(text) == 2:
        return text + "\\"  # C: alone is the current folder on C; file:///C: names its root
    return text


def _read_toml(path: Path, what: str, required: bool = False) -> dict:
    """Read one settings file, or ``{}`` if it is not there.

    :param what: The file's role, for a message: "the user's settings".
    :param required: Whether its absence is a fault (the file was named
        explicitly).
    :raises ValueError: Naming the file, when it cannot be read or parsed,
        or is named and not there.
    """
    # Not there is one thing, and something else in the file's place another: a folder, or a link that leads to no
    # file, read as "no file" made a command answer as if nothing had ever been set, without a word
    try:
        there = jsonfile.is_file(path, what)
    except jsonfile.NoFileError:
        if required:
            raise ValueError(f"{path}, named as {what}, is not a file.") from None
        raise
    if not there:
        if required:
            raise ValueError(f"{path}, named as {what}, is not a file.")
        return {}
    try:
        return tomlfile.read(path)
    except tomli.TOMLDecodeError as error:
        raise ValueError(f"{path}, {what}, is not valid TOML: {error}.") from None
    except OSError as error:
        raise ValueError(f"{path}, {what}, cannot be read: {error.strerror or error}.") from None


def no_catalog_said(error: jsonfile.NoFileError) -> str:
    """What to say where something that is no file is in a catalog's place: the stores it lists are not known, so no command answers from the rest."""
    path = Path(error.path)
    if path.is_symlink():
        target = os.readlink(path)
        there = os.path.lexists(os.path.join(path.parent, target))
        return (
            f"{path} is a link to {target}, which {'is no file' if there else 'is not there'}, so the stores the catalog lists are not known. "
            f"If that is on a synced or network folder, mount it and try again; else delete the link."
        )
    return (
        f"{error} The stores it lists are not known. Put the catalog back there; or move what is there away, "
        f"and `chartbook catalog init` makes a new one."
    )


def catalog_not_there_said(path: Union[str, Path]) -> str:
    """What to say where the settings name a catalog that is not there: no answer is given from another store than the ones it lists."""
    path = Path(path)
    if not os.path.isdir(path.parent):
        why = f"Its folder, {path.parent}, is not there either: a drive may not be mounted, or a sync not started. "
    else:
        why = "If it is on a synced or network folder, mount it and try again. "
    named_by = get_global_settings_path()
    with contextlib.suppress(ValueError):
        if not (read_global_settings().get("catalog") or {}).get("path"):
            named_by = get_system_settings_path()
    return (
        f"{path}, the catalog your settings name ([catalog] path), is not there, so the stores it lists are not known. "
        f"{why}`chartbook config` names another catalog; to use this machine's own instead, take [catalog] path out of {named_by}."
    )


def get_default_catalog_path() -> Optional[Path]:
    """Get the default catalog path.

    Resolution order:

    1. ``catalog.path`` from ``~/.chartbook/settings.toml`` (explicit override).
    2. ``~/.chartbook/catalog.toml`` if it exists (global catalog).
    3. ``None`` if neither is available.

    :returns: The resolved catalog path, or ``None`` if not found. One the
        settings name is returned where it is not there too (a drive that
        is not mounted), for the commands that need it to say.
    :rtype: Optional[Path]
    :raises ValueError: If something that is no file is in the catalog's
        place: a folder, a link that leads to no file
        (:func:`chartbook.jsonfile.is_file`).
    """
    settings = read_settings()
    raw = (settings.get("catalog") or {}).get("path")
    if raw:
        path = Path(raw).expanduser()
        try:
            mode = os.stat(path).st_mode
        except (OSError, ValueError):
            mode = None
        if mode is not None and stat.S_ISDIR(mode):
            path = path / "catalog.toml"  # the catalog's folder names it too
        elif mode is None or not stat.S_ISREG(mode):
            # Not there is a drive that is not mounted, which the commands that need the catalog say; a link that
            # leads to no file, or a pipe, is something else in its place, and stops here
            try:
                jsonfile.is_file(path, "the catalog your settings name ([catalog] path)")
            except jsonfile.NoFileError as error:
                raise ValueError(no_catalog_said(error)) from None
        return path

    # Fall back to the global catalog if it exists. Something else in its place, a folder or a link that leads to no
    # file, is no "no catalog": every command then read the store of the settings alone, and said nothing of the rest
    global_catalog = get_global_catalog_path()
    try:
        if jsonfile.is_file(global_catalog, "your catalog"):
            return global_catalog
    except jsonfile.NoFileError as error:
        raise ValueError(no_catalog_said(error)) from None

    legacy = get_global_config_dir() / "chartbook.toml"
    try:
        is_legacy = legacy.is_file()
    except PermissionError:
        is_legacy = False
    if is_legacy:
        raise ValueError(f"{legacy} is an old catalog. Run `chartbook catalog migrate`.")
    return None


def get_store_url() -> str:
    """Where the store is, as the settings say it: a folder, or a URL.

    The store is a setting of the machine or the organization, never of a
    pipeline, so it is read in layers, each only where the one above it is
    silent:

    1. The ``CHARTBOOK_STORE`` environment variable, for one shell or one
       CI job.
    2. ``[store] url`` in the user's ``~/.chartbook/settings.toml``.
    3. ``[store] url`` in the organization's settings file
       (:func:`get_system_settings_path`).
    4. ``~/.chartbook/store``.

    A bare path is a folder. ``file://`` is a folder too. ``s3://`` is a
    bucket, which this version does not open
    (:class:`chartbook.store.StoreNotAvailableError`); another scheme names
    a kind of store a plugin provides. ``[store] path`` is still read, as a
    folder, with a warning. A
    relative folder in a settings file is relative to that file's folder.

    :raises ValueError: If the user's settings file is faulty; a fault in
        the organization's file is a warning, and that file is ignored.
    """
    return get_store_setting()[0]


def get_store_setting(ignore_env: bool = False) -> tuple[str, str]:
    """Where the store is (:func:`get_store_url`), and which layer said so.

    :returns: The URL, and where it came from: ``"environment"``
        (``CHARTBOOK_STORE``), ``"user"`` (``[store] url`` in the user's
        settings file), ``"system"`` (in the organization's), or
        ``"default"``.
    :raises ValueError: If the user's settings file is faulty.
    """
    from_environment = "" if ignore_env else os.environ.get(STORE_ENV_VAR, "").strip()
    if from_environment:
        return from_environment, "environment"
    configured = read_settings().get("store")
    if configured is not None:
        # The user's own file, if it sets the store; the organization's
        # otherwise. Read again only to say which: what it warns of was said
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            user = _normalized(read_global_settings(), get_global_settings_path()).get("store")
        return configured["url"], "user" if user is not None else "system"
    return str(get_global_config_dir() / "store"), "default"


#: ChartBook's own store as a catalog has it: each person's own, whoever reads the catalog
OWN_STORE_IN_A_CATALOG = "~/.chartbook/store"


def store_url_for_a_catalog(url: str) -> str:
    """A store URL as it is written to a catalog: the store in ``~/.chartbook`` from the home folder, since a catalog may be synced or shared and that is right for each person; any other as it is."""
    if store_kind(url) != "folder":
        return url
    folder = os.path.expanduser(_folder_text(url))
    own = os.path.expanduser(OWN_STORE_IN_A_CATALOG)
    same = os.path.isabs(folder) and os.path.normcase(os.path.abspath(folder)) == os.path.normcase(os.path.abspath(own))
    return OWN_STORE_IN_A_CATALOG if same else url


def shown_store_url(url: str) -> str:
    """A store URL as it may be printed: with no user name or password in it, nor in a URL among its options.

    ``s3://user:secret@b/p?endpoint=https://u:pw@minio.example.org`` is
    shown as ``s3://b/p?endpoint=…``. A password may hold any character
    (half of AWS's secret keys have a ``/``; others a ``?``, an ``&``, a
    ``#``), so all up to the last ``@`` of the URL goes, read as written
    (``%40`` is an ``@``), and no option's value is shown at all, since a
    password in one may hold what would end it. The options are what
    follows a ``?`` that a name and an ``=`` follow. A path with no
    ``//host`` part (two backslashes on Windows) is as it is: a folder's path
    may hold an ``@``, as a Google Drive folder names its account.
    """
    from urllib.parse import unquote

    def bare(text: str) -> str:
        text = unquote(text)
        match = re.match(_ADDRESS, text)
        if match:
            rest = text[match.end():]
            if not re.match(r"^\s*[A-Za-z]", match.group(0)) and not _USER_OF_A_HOST_PATH.match(rest):
                # A path to another host (no scheme): `\\nas\share\me@corp.com\store` and WebDAV's
                # `\\host@SSL\DavWWWRoot` are folders, not a user name. Only a password, after a `:`,
                # which no folder's name on Windows has, is taken out
                return text
            return match.group(0).strip() + rest.rpartition("@")[2]
        return text.rpartition("@")[2]

    main, *rest = re.split(r"\?(?=[A-Za-z_][A-Za-z0-9_]*=)", url, maxsplit=1)
    if re.match(_ADDRESS, main):
        main = bare(main)
    if not rest:
        return main
    options = re.split(r"&(?=[A-Za-z_][A-Za-z0-9_]*=)", rest[0])
    return f"{main}?" + "&".join(f"{key}=…" for key, _, _ in (o.partition("=") for o in options))


def without_credentials(text: str) -> str:
    """A message with no user name or password of any URL or ``//host`` path in it: ``scheme://user:pass@`` becomes ``scheme://``.

    For what an SDK or the system says, which may echo an address or a path
    it was given: an ``OSError`` names its file, and a store at
    ``//user:pass@host/share`` is one, as is the path Windows makes of it,
    which begins with two backslashes (four, in a message that quotes it). All up to the last ``@`` of a line that has an address
    goes, since a password may hold a space or a quote. A path with no scheme
    loses it only where a ``:`` comes before the ``@``: ``\\\\nas\\share\\me@corp.com``
    is a folder.
    """
    return re.sub(_ADDRESS_IN_TEXT, lambda m: m.group(1) or m.group(2), text)


#: Where a URL, or a path to another host, begins: ``scheme://``, ``//``, or Windows' two backslashes.
_ADDRESS = r"^\s*(?:(?:[A-Za-z][A-Za-z0-9+.-]*:)?//|\\\\)"

#: The same in a message, up to the first ``@`` with no space or quote before
#: it, so that a message quoting an address and then an ``'@'`` keeps its
#: words. Two backslashes (four, quoted) only where a path begins: those after
#: ``C:`` begin none
_ADDRESS_IN_TEXT = (
    r"([A-Za-z][A-Za-z0-9+.-]*://)[^\s'\"<>]*@"
    # A path to another host with no scheme: only a user name and password, which a `:` tells, before its `@`
    r"|((?<!/)//|(?<![^\s'\"(=])\\\\(?:\\\\)?)"
    r"(?:[^\s'\"<>]*(?::|%3[Aa])[^\s'\"<>]*@|[^\s'\"<>/\\]*@(?!(?:SSL(?:@\d+)?|\d+)(?=[\\/\s'\"]|$)))"
)

#: What follows ``//`` or ``\\\\`` in a path to another host that is a user name: one with a password (a
#: ``:``, which no folder's name on Windows has), or an ``@`` in the host's own part that is not WebDAV's
#: ``host@SSL`` or ``host@port``. ``\\\\nas\\share\\me@corp.com`` is a folder
_USER_OF_A_HOST_PATH = re.compile(
    r"^(?:[^@]*(?::|%3[Aa])[^@]*@|[^/\\@]*@(?!(?:SSL(?:@\d+)?|\d+)(?:[\\/]|$)))"
)


def store_kind(url: str) -> str:
    """The kind of store a URL names: ``folder`` for a path or ``file://``, else its scheme."""
    text = url.strip()
    scheme, sep, rest = text.partition("://")
    # A scheme as RFC 3986 has it; two letters at least, so that a Windows
    # drive letter is a path
    if sep and re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]+", scheme):
        return "folder" if scheme.lower() == "file" else scheme.lower()
    return "folder"


def folder_of_store_url(url: str) -> Path:
    """The absolute folder a folder-kind store URL names.

    :raises ValueError: If the URL names another kind of store.
    """
    kind = store_kind(url)
    if kind != "folder":
        raise ValueError(
            f"The store {shown_store_url(url)!r} is a {kind}:// store, and this needs a folder: only a folder "
            f"store is built in; another kind is a plugin, found by `chartbook.store.store_for_url()`."
        )
    try:
        return Path(os.path.abspath(Path(_folder_text(url)).expanduser()))
    except RuntimeError:
        raise ValueError(f"The store {shown_store_url(url)!r} names a user this machine does not know.") from None


def get_store_path() -> Path:
    """The directory of the store, when it is a folder: the local folder of pinned files.

    See :func:`get_store_url` for how it is found. The directory need not
    exist yet.

    :returns: The absolute path of the store.
    :rtype: Path
    :raises ValueError: If the settings name a kind of store that is not
        built, or ``[store]`` is malformed.
    """
    return folder_of_store_url(get_store_url())


#: The file under ``~/.chartbook`` that names this machine to the stores it uses.
MACHINE_FILE = "machine-id"
#: The environment variable that names this machine instead, for one that comes and goes.
MACHINE_ENV_VAR = "CHARTBOOK_MACHINE_ID"


def get_person() -> str:
    """Who this user is, as a store names them: its notes say who uses a snapshot, and its ``store.json`` who owns it.

    The one place that answers it. Today that is the email git has: the
    user's own (``git config --global user.email``), so that it is the
    same in every folder, and otherwise whatever git says here. A store
    keeps the answer as plain text, and nothing in it says that it came
    from git. Empty where git has none.
    """
    return _git_says_of_the_user("user.email")


def get_person_name(folder: Union[str, Path, None] = None) -> str:
    """The name git has for this user (``user.name``): who a review is by, where the command names nobody.

    The user's own first, as :func:`get_person`, and otherwise what git says in *folder*. Empty where git has none.
    """
    return _git_says_of_the_user("user.name", folder)


def _git_says_of_the_user(key: str, folder: Union[str, Path, None] = None) -> str:
    import subprocess

    from chartbook.identity import _git_environment

    # The user's own is asked for at the top of the disk: an `includeIf "gitdir:…"` there answers by the folder
    for scope, where in ((["--global", "--includes"], os.path.abspath(os.sep)), ([], folder)):
        try:
            result = subprocess.run(
                ["git", "config", *scope, key],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=_git_environment(),
                stdin=subprocess.DEVNULL, cwd=where,
            )
        except OSError:
            return ""
        said = " ".join(result.stdout.split())
        if result.returncode == 0 and said:
            return said
    return ""


def get_person_said() -> str:
    """Who this user is, for a note, which always names someone: :func:`get_person`, or the name they log in with and their computer's."""
    return get_person() or _login_and_computer()


def _login_and_computer() -> str:
    import getpass
    import socket

    try:
        login = getpass.getuser()
    except (ImportError, KeyError, OSError):
        login = "someone"
    return f"{login} on {socket.gethostname()}"


def is_this_user(name: str) -> bool:
    """Whether the person a store's note names is this user: by their email, or by their login here, which a note has that was written when git had no email."""
    return same_person(name, get_person()) or same_person(name, _login_and_computer())


def same_person(one: str, other: str) -> bool:
    """Whether two names a store holds are one person's: in any letter case, as an email is; an empty one is no one's."""
    return bool(one.strip()) and one.strip().casefold() == other.strip().casefold()


def get_machine_id(create: bool = True) -> str:
    """What tells this machine's notes in a store from another's.

    A store keeps a note of each lockfile whose pins it keeps, and a path
    names a file on one machine only: one person's two machines can each
    have a lockfile at the same path. So the name of a note's file is a hash
    of both, and neither is written in it.

    The name is made at random the first time a note is written, and kept
    in ``~/.chartbook/machine-id`` beside what the operating system calls
    the machine (:func:`_os_machine_identity`, as a hash). A home folder
    that comes to another machine (copied by a migration or restored from
    a backup, shared by several computers, kept by a sync service) does
    not bring its name with it: that machine makes one of its own, kept in
    the same file. So does a cloned virtual machine or an image that had
    pinned, when its operating system made its identity anew. One that did
    not (``/etc/machine-id`` cloned, Windows without sysprep), with a copied
    home, has the same name as the machine it was cloned from, and the two
    are not told apart: each lasting machine needs an identity of its own,
    or a ``CHARTBOOK_MACHINE_ID`` of its own. Nothing else (the host name,
    a hardware address) tells machines apart, as one machine's may change.
    Where nothing can be kept, or there is no home folder, a name made from
    what the operating system calls the machine is used.

    ``CHARTBOOK_MACHINE_ID`` names it instead: for machines that come and
    go with a fresh home folder each time (CI runners, containers), so
    that each one's notes replace the last one's rather than pile up. Two
    machines that last must never be given one name: each would read the
    other's lockfiles as its own.

    :param create: Whether to make the name if there is none yet. Without
        it, the name used where nothing can be kept is given, which only a
        machine that could not keep a name of its own wrote notes under.
    """
    import uuid

    named = os.environ.get(MACHINE_ENV_VAR, "").strip()
    if named:
        return named
    path, identity, unkept = _machine_file()
    if path is None:
        return unkept  # no home folder to keep a name in
    # Worked out once a process: the name of a note's file and the name in it are one
    if (str(path), identity) in _machine_names:
        return _machine_names[(str(path), identity)]
    found = _kept_machines(path).get(identity)
    if found is not None:
        _machine_names[(str(path), identity)] = found
        return found
    if not create:
        return unkept
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{MACHINE_FILE}.{uuid.uuid4().hex}.tmp")
        try:
            if not path.exists():
                temporary.write_text(jsonfile.dumps({"machines": {identity: uuid.uuid4().hex}}) + "\n", encoding="utf-8", newline="\n")
                try:
                    # The first of two made at once is the one: a link is not made over a file
                    os.link(temporary, path)
                except FileExistsError:
                    pass
                except OSError:
                    # A disk with no links: made only where there is none, so the first still wins
                    try:
                        with open(path, "x", encoding="utf-8", newline="\n") as f:
                            f.write(temporary.read_text(encoding="utf-8"))
                    except FileExistsError:
                        pass
            if identity not in _kept_machines(path):
                # A home this machine came to with another's name in it: one of its own beside it
                _keep_machine(path, identity, uuid.uuid4().hex)
        finally:
            if temporary.exists():
                temporary.unlink()
    except OSError:
        pass
    found = _kept_machines(path).get(identity)
    if found is None:
        return unkept
    _machine_names[(str(path), identity)] = found
    return found


#: The name this machine goes by, by its ``machine-id`` file and its identity, once worked out in this process.
_machine_names: dict = {}


def _machine_file() -> tuple:
    """The ``machine-id`` file (None with no home folder), this machine's identity in it, and the name used where none can be kept."""
    import hashlib
    import uuid

    identity = hashlib.sha256(_os_machine_identity().encode("utf-8")).hexdigest()[:32]
    unkept = uuid.uuid5(uuid.NAMESPACE_URL, f"chartbook-machine:{identity}").hex
    try:
        return get_global_config_dir() / MACHINE_FILE, identity, unkept
    except (RuntimeError, KeyError, OSError):
        return None, identity, unkept


def _kept_machines(path: Path) -> dict:
    """The names a ``machine-id`` file keeps, by machine identity; empty if it cannot be read."""
    try:
        machines = jsonfile.loads(path.read_text(encoding="utf-8")).get("machines")
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(machines, dict):
        return {}
    return {k: v for k, v in machines.items() if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{32}", v)}


def _keep_machine(path: Path, identity: str, name: str) -> None:
    """Keep a name for one machine identity in a ``machine-id`` file, whole or not at all."""
    import uuid

    temporary = path.with_name(f"{MACHINE_FILE}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(jsonfile.dumps({"machines": {**_kept_machines(path), identity: name}}, indent=1) + "\n", encoding="utf-8", newline="\n")
        replace_when_let(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


@functools.lru_cache(maxsize=None)
def _os_machine_identity() -> str:
    """What the operating system calls this machine, asked once a process.

    The hardware's UUID on macOS (``ioreg``), ``/etc/machine-id`` (or
    D-Bus's) on Linux, ``MachineGuid`` in the registry on Windows; the
    host's name where none of these gives one (``uninitialized``, as a
    Linux image may have it, is none). A virtual machine cloned without
    making its identity anew (``/etc/machine-id``, or Windows without
    sysprep) has the identity of the one it was cloned from, and is not
    told apart from it.
    """
    import socket
    import subprocess
    import sys

    try:
        if sys.platform == "darwin":
            # By its full path: cron's PATH does not have /usr/sbin
            found = subprocess.run(
                ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace"
            ).stdout
            match = re.search(r'"IOPlatformUUID"\s*=\s*"([0-9A-Fa-f-]+)"', found)
            if match and _an_identity(match.group(1)):
                return f"darwin:{match.group(1).lower()}"
        elif os.name == "nt":
            import winreg

            access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, access) as key:
                guid = str(winreg.QueryValueEx(key, "MachineGuid")[0])
            if _an_identity(guid):
                return f"windows:{guid.lower()}"
        else:
            for candidate in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
                try:
                    text = Path(candidate).read_text(encoding="utf-8").strip()
                except OSError:
                    continue
                # Not "uninitialized", as systemd leaves it before a first boot, nor anything else not one
                if re.fullmatch(r"[0-9a-f]{32}", text) and _an_identity(text):
                    return f"linux:{text}"
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return f"host:{socket.gethostname()}"


def _an_identity(text: str) -> bool:
    """Whether what the operating system gave is a machine's identity: hex digits (and dashes), not all zeros."""
    digits = text.replace("-", "")
    return len(digits) >= 32 and bool(re.fullmatch(r"[0-9A-Fa-f]+", digits)) and set(digits) != {"0"}


#: The file under ``~/.chartbook`` that records which pipelines this user trusts a build of.
TRUST_FILE = "trust.toml"
#: ``all`` trusts every folder at ``run``: for the test suite, or a container
#: that is nothing but your own code. No other value is read.
TRUST_ENV_VAR = "CHARTBOOK_TRUST"
#: The levels of trust, lowest first. ``render``: queries run for glimpses and
#: the index, and the files the manifest names are read wherever they are.
#: ``run``: the build script runs too.
TRUST_LEVELS = ("render", "run")

_TRUST_HEADER = """\
# Pipelines you have trusted (chartbook trust): their queries and build scripts run here, and the
# files their manifests name are read wherever they are. A [[pipeline]] entry covers its folder, the
# folders inside it and the same folders in the git worktrees of its repository; a [[repository]]
# entry covers any clone whose origin remote is it. The levels are "render" (queries run, files
# read) and "run" (the build script runs too). The id and repository of a [[pipeline]] entry are
# notes for you: an entry is matched by its path.

"""


def get_trust_path() -> Path:
    """The trust record, ``~/.chartbook/trust.toml``: this user's."""
    return get_global_config_dir() / TRUST_FILE


_trust_cache: dict[str, tuple[tuple, list]] = {}


def read_trust() -> list:
    """The entries of the trust record (``docs_src/design/trust.md``), each a dict.

    A ``[[pipeline]]`` entry has ``kind`` ``"pipeline"``, its ``path``
    resolved, ``level``, and ``id``, ``repository`` and ``since`` as
    written (None when absent). A ``[[repository]]`` entry has ``kind``
    ``"repository"``, its ``url`` as :func:`chartbook.identity.repository_key`
    reduces it, ``level`` and ``since``.

    The file is read as a settings file is: one that cannot be read stops
    the command, naming the file; an entry of another shape is passed over
    with a warning naming the file and the entry.

    :returns: The entries, in the file's order; ``[]`` with no file.
    :raises ValueError: If the file cannot be read or parsed; the message
        names the file.
    """
    from chartbook.identity import repository_key

    path = get_trust_path()
    key = str(path)
    stamp = None
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        cached = _trust_cache.get(key)
        if cached is not None and cached[0] == stamp:
            return [dict(e) for e in cached[1]]
    except FileNotFoundError:
        _trust_cache.pop(key, None)  # not there, or a link that leads nowhere: the reader below says which
    except OSError:
        pass
    raw = _read_toml(path, "the trust record")
    entries: list = []
    warned = False
    for kind, field_key in (("pipeline", "path"), ("repository", "url")):
        if kind not in raw:
            continue
        listed = raw[kind]
        if not isinstance(listed, list):
            warned = True
            warnings.warn(
                f"{path}: [[{kind}]] is not an array of tables, and is passed over. Each entry is written "
                f'as [[{kind}]] on a line of its own, then {field_key} = "…" and level = "run" or "render".',
                stacklevel=2,
            )
            continue
        for position, entry in enumerate(listed, 1):
            value = entry.get(field_key) if isinstance(entry, dict) else None
            level = entry.get("level") if isinstance(entry, dict) else None
            if not (isinstance(value, str) and value.strip()) or level not in TRUST_LEVELS:
                warned = True
                warnings.warn(
                    f"{path}: [[{kind}]] entry {position} ({_shown_entry(entry)}) is passed over: an entry has "
                    f'{field_key} = "…" and level = "run" or "render".',
                    stacklevel=2,
                )
                continue
            if kind == "pipeline":
                try:
                    if "\x00" in value:
                        raise ValueError("a NUL character")
                    expanded = Path(value.strip()).expanduser()
                except (RuntimeError, OSError, ValueError):
                    warned = True
                    warnings.warn(
                        f"{path}: [[pipeline]] entry {position} ({_shown_entry(entry)}) names a folder this "
                        f"machine cannot resolve, and is passed over.",
                        stacklevel=2,
                    )
                    continue
                if not expanded.is_absolute():
                    # Resolved against the working directory, it would name a
                    # different folder from each folder a command is run in
                    warned = True
                    warnings.warn(
                        f"{path}: [[pipeline]] entry {position} ({_shown_entry(entry)}) has a relative path, "
                        f"which would name another folder from each folder a command is run in, and is passed "
                        f"over: write the folder's full path.",
                        stacklevel=2,
                    )
                    continue
                resolved = _trusted_path(expanded)
                entries.append(
                    {
                        "kind": "pipeline",
                        "path": resolved,
                        "level": level,
                        "id": entry["id"] if isinstance(entry.get("id"), str) else None,
                        "repository": entry["repository"] if isinstance(entry.get("repository"), str) else None,
                        "since": _since_text(entry.get("since")),
                    }
                )
            else:
                url = repository_key(value)
                if not url:
                    warned = True
                    warnings.warn(
                        f"{path}: [[repository]] entry {position} ({_shown_entry(entry)}) names no repository "
                        f"(a url is https://host/owner/name or git@host:owner/name), and is passed over.",
                        stacklevel=2,
                    )
                    continue
                entries.append({"kind": "repository", "url": url, "level": level, "since": _since_text(entry.get("since"))})
    if stamp is not None and not warned:
        _trust_cache[key] = (stamp, [dict(e) for e in entries])
    return entries


def _shown_entry(entry: object) -> str:
    """An entry as a message may quote it: one line, cut short."""
    text = " ".join(repr(entry).split())
    return text if len(text) <= 80 else text[:77] + "..."


def _since_text(value: object) -> Optional[str]:
    """A ``since`` as it is written, ``2026-10-18T22:14:05Z``: a string as it is, a TOML date-time (one written unquoted) made one, in UTC when it has a zone and as written when it has none; None when absent."""
    from datetime import date, datetime, timezone

    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            # Written without a zone: said as written, with none claimed
            return value.isoformat(timespec="seconds")
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    return value if isinstance(value, str) else str(value)


#: The values of ``CHARTBOOK_TRUST`` already warned about, so that a build says it once.
_trust_values_warned: set = set()


def trust_of(folder) -> Optional[str]:
    """How far a build of *folder* is trusted: ``"run"``, ``"render"`` or None.

    The highest level among the entries of the trust record that cover the
    folder: a ``[[pipeline]]`` entry whose path is the folder or a parent
    of it, or the same place in the main checkout where the folder is in a
    git worktree of one (:func:`_in_the_main_checkout`), and a
    ``[[repository]]`` entry whose url is the repository the folder's ``origin`` remote names (:func:`chartbook.identity.repository_key`;
    a folder with no remote matches none). Before the record:

    - a build of files from a store (``CHARTBOOK_UNTRUSTED_SOURCE=1``,
      :func:`untrusted_source`) is never trusted, whatever the record says;
    - ``CHARTBOOK_TRUST=all`` trusts every folder at ``run``; the variable
      takes no other value, and another is warned about once and ignored,
      so what follows applies under it as under no value at all;
    - under ``CI`` (the environment variable, set to anything but a no:
      :func:`in_ci`), the
      checkout is trusted at ``run``: a folder in the git repository the
      working directory is in, or in the working directory itself when it
      is in none.

    What each level allows is in ``docs_src/design/trust.md``.

    :raises ValueError: If the trust record cannot be read.
    """
    if untrusted_source():
        return None
    mode = os.environ.get(TRUST_ENV_VAR, "").strip()
    if mode == "all":
        return "run"
    if mode and mode not in _trust_values_warned:
        _trust_values_warned.add(mode)
        warnings.warn(
            f"{TRUST_ENV_VAR}={mode!r} is not a value it takes: 'all' trusts every folder to run, and "
            f"nothing else is read. It is ignored.",
            stacklevel=2,
        )
    here = Path(folder).resolve()
    if in_ci() and _covers(_ci_checkout(), here):
        return "run"
    return recorded_trust(here)


def recorded_trust(folder) -> Optional[str]:
    """How far the trust record alone trusts *folder*: ``"run"``, ``"render"`` or None.

    What :func:`trust_of` gives once the environment has had its say: the
    highest level among the record's entries that cover the folder. For
    the commands that write the record (``catalog add``), which
    must not take ``CHARTBOOK_TRUST=all`` or ``CI`` for a record that
    outlives them.

    :raises ValueError: If the trust record cannot be read.
    """
    levels = [entry["level"] for entry, _ in trusted_by(folder)]
    return max(levels, key=TRUST_LEVELS.index) if levels else None


def trusted_by(folder) -> list[tuple[dict, Optional[Path]]]:
    """Each entry of the trust record that covers *folder*, with the folder of the main checkout it covers, where *folder* is trusted as that one in a git worktree; None beside one that covers it as it is.

    :raises ValueError: If the trust record cannot be read.
    """
    from chartbook.identity import get_git_remote_url, repository_key

    here = Path(folder).resolve()
    entries = read_trust()
    found: list = []
    remote: Optional[str] = None  # asked of git once, and only if a repository is trusted
    through = []
    main = _in_the_main_checkout(here) if any(entry["kind"] == "pipeline" for entry in entries) else None
    for entry in entries:
        if entry["kind"] == "pipeline":
            if _covers(Path(entry["path"]), here):
                found.append((entry, None))
            elif main is not None and _covers(Path(entry["path"]), main.folder):
                through.append((entry, main.folder))
        else:
            if remote is None:
                remote = repository_key(get_git_remote_url(here))
            if remote and entry["url"] == remote:
                found.append((entry, None))
    # Looked at last, and only where the record trusts the repository that is to confirm it: until then the claim is a
    # stranger's, and nothing that it names is opened
    if through and main is not None and _lists_as_its_worktree(main):
        # Where the claim leads by its links: a link inside a trusted folder carries no trust to what it points to
        leads_to = main.main.resolve() / main.folder.relative_to(main.main)
        found += [(entry, place) for entry, place in through if _covers(Path(entry["path"]), leads_to)]
    return found


class _Claim(NamedTuple):
    """What the ``.git`` file of a folder says it is: a git worktree of a repository on this computer. Whoever made the folder wrote it."""

    #: The folder's own place in the main checkout
    folder: Path
    #: The main checkout's folder
    main: Path
    #: The top of the worktree, which holds the ``.git`` file
    top: Path
    #: The repository's own folder for the worktree, ``<main>/.git/worktrees/<name>``
    listed_in: Path


def _in_the_main_checkout(here: Path) -> Optional[_Claim]:
    """The place in the main checkout of a folder that says it is in a git worktree; None where it says no such thing.

    ``git worktree add`` leaves a ``.git`` file at the worktree's top, ``gitdir:
    <main>/.git/worktrees/<name>``. It is a claim and no more: what it
    names is told by its text alone here, with nothing there opened, and
    no git is run. The first ``.git`` above the folder is the one that counts: a clone
    or a submodule inside a worktree has its own, and is no worktree.

    :param here: The folder, resolved.
    """
    for top in (here, *here.parents):
        marker = top / ".git"
        try:
            found = os.lstat(marker)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except (OSError, ValueError):
            return None
        if not stat.S_ISREG(found.st_mode):
            return None  # a repository of its own; or a link, which git never makes
        named = _one_path_in(marker, "gitdir: ")
        if named is None:
            return None
        listed_in = Path(os.path.normpath(os.path.join(top, named)))
        if listed_in.parent.name != "worktrees" or listed_in.parent.parent.name != ".git":
            return None  # a submodule's, or a worktree of a repository with no folder of its own
        main = listed_in.parent.parent.parent
        return _Claim(main / here.relative_to(top), main, top, listed_in)
    return None


def _lists_as_its_worktree(claim: _Claim) -> bool:
    """Whether the repository that a folder says it is a worktree of has it on its own list, at the place where it is.

    ``<main>/.git/worktrees/<name>/gitdir`` names the worktree's ``.git`` file.
    git writes it as the worktree is made, moved (``git worktree move``)
    or repaired, and takes it away with it. A stranger's folder that names a
    repository of yours is not on that list, and neither is a copy of a worktree.
    """
    place = _listed_place(claim.main, claim.listed_in)
    if place is None:
        return False
    if str(place) == str(claim.top):
        return True
    try:
        return _same_but_case(place, claim.top) and _same_folder(place.stat(), claim.top.stat())
    except OSError:
        return False


def _listed_place(main: Path, listed_in: Path) -> Optional[Path]:
    """The top of the worktree that a folder of ``<main>/.git/worktrees`` is for: the folders above it resolved, itself as written, so that a link since put there carries no trust to where it leads."""
    if (main / ".git").is_symlink() or listed_in.is_symlink():
        return None
    named = _one_path_in(listed_in / "gitdir", "")
    if named is None:
        return None
    marker = Path(os.path.normpath(os.path.join(listed_in, named)))
    return Path(_trusted_path(marker.parent)) if marker.name == ".git" else None


def _one_path_in(file: Path, begins: str) -> Optional[str]:
    """The path that a small file of git's holds after the word it begins with; None where it is no such file."""
    try:
        with open(file, "rb") as f:
            text = os.fsdecode(f.read(16_384))
    except (OSError, ValueError):
        return None
    named = text[len(begins):].rstrip("\r\n")
    if not text.startswith(begins) or not named or "\0" in named or "\n" in named:
        return None
    return named


def worktrees_trusted_with(folder) -> list[Path]:
    """The places in git worktrees that an entry of the trust record for *folder* covers with it, as the folder's repository lists them now.

    Of the repository that the folder is in. An entry for a folder that holds
    several repositories covers the worktrees of each, and those are not looked for.
    """
    here = Path(_trusted_path(Path(folder).expanduser().absolute()))
    for main in (here, *here.parents):
        if not os.path.lexists(main / ".git"):
            continue
        listed = main / ".git" / "worktrees"
        try:
            names = sorted(os.listdir(listed))
        except OSError:
            return []
        found = []
        for name in names:
            top = _listed_place(main, listed / name)
            there = top / here.relative_to(main) if top is not None else None
            if there is None or _covers(here, there) or not there.is_dir():
                continue
            if any(through is not None for _, through in trusted_by(there)):
                found.append(there)
        return found
    return []


def _trusted_path(written: Path) -> str:
    """A trust entry's folder: the folders above it resolved (``/tmp`` is ``/private/tmp``, ``~`` a link),
    the folder itself as written. A trusted folder that has since become a symlink (a pull can
    make one) does not carry the trust to wherever it now points, such as ``/``."""
    plain = Path(os.path.normpath(str(written)))
    return str(plain.parent.resolve() / plain.name) if plain.name else str(plain.resolve())


def _covers(root: Path, folder: Path) -> bool:
    """Whether a trusted folder covers *folder*: it is that folder, or a folder inside it.

    By the path, or, where both are on disk, by the folder itself: on a disk
    that does not tell case apart (macOS's, Windows'), ``~/repos/Rates``
    typed to `chartbook trust` is the folder ``~/repos/rates``, which a
    build resolves under the case it has on disk.
    """
    if folder == root or root in folder.parents:
        return True
    try:
        trusted = root.stat()
    except OSError:  # a folder trusted and since moved or removed: its path alone says
        return False
    for candidate in (folder, *folder.parents):
        # only a name the same but for case is asked of the disk: the disk never
        # matches two different names (a share that numbers every folder 0 would)
        if not _same_but_case(candidate, root):
            continue
        try:
            if _same_folder(candidate.stat(), trusted):
                return True
        except OSError:
            continue
    return False


def _same_but_case(one, other) -> bool:
    """Whether two paths are written the same but for letter case or Unicode form (the only differences a disk is asked about)."""
    import unicodedata

    def plain(path) -> str:
        # macOS keeps a name as typed (é one character) or decomposed (e and an accent), and matches either
        return unicodedata.normalize("NFC", os.path.normcase(str(path))).casefold()

    return plain(one) == plain(other)


def _same_folder(one: os.stat_result, other: os.stat_result) -> bool:
    """Whether two stats are of one folder: by device and inode, never by an inode of 0 (a disk that numbers none)."""
    return bool(one.st_ino) and bool(other.st_ino) and os.path.samestat(one, other)


def _ci_checkout() -> Path:
    """What CI trusts: the top of the git repository the working directory is in, or the working directory itself."""
    from chartbook.identity import _ask_git

    cwd = Path.cwd()
    top = _ask_git(str(cwd), "rev-parse", "--show-toplevel")
    return Path(top).resolve() if top else cwd.resolve()


def _one_edit_at_a_time(edit):
    """Hold the trust record while *edit* reads and writes it: two at once would each keep only their own entry."""
    @functools.wraps(edit)
    def held(*args, **kwargs):
        from chartbook.lock import _one_at_a_time

        with _one_at_a_time(get_trust_path()):
            return edit(*args, **kwargs)
    return held


@_one_edit_at_a_time
def record_trust(path, level: str, id: Optional[str] = None, repository: Optional[str] = None) -> Path:
    """Record in the trust file that a build of *path*, and of the folders inside it, is trusted at *level*.

    An entry for the same folder is replaced. The file is written whole or
    not at all, as ``machine-id`` is. *id* and *repository* are notes for
    the reader of the file; nothing goes by them.

    :returns: The file written.
    :raises ValueError: If *level* is not a level, or the file cannot be read.
    :raises OSError: If the file cannot be written.
    """
    if level not in TRUST_LEVELS:
        raise ValueError(f"{level!r} is not a level of trust; the levels are {' and '.join(TRUST_LEVELS)}.")
    resolved = str(Path(path).resolve())
    raw = _raw_for_write(get_trust_path())
    kept = [entry for entry in _raw_entries(raw, "pipeline") if not _records_folder(entry, resolved)]
    entry: dict = {"path": resolved, "level": level}
    if id:
        entry["id"] = id
    if repository:
        entry["repository"] = repository
    before = [one for one in _raw_entries(raw, "pipeline") if _records_folder(one, resolved)]
    if len(before) == 1 and before[0].get("since") and {key: value for key, value in before[0].items() if key != "since"} == entry:
        return get_trust_path()  # recorded already, since then
    entry["since"] = _now_text()
    raw["pipeline"] = [*kept, entry]
    return _write_trust(raw)


@_one_edit_at_a_time
def record_repository_trust(url: str, level: str) -> Path:
    """Record that a build of any clone whose ``origin`` remote is *url* is trusted at *level*.

    The url is kept as :func:`chartbook.identity.repository_key` reduces it,
    so that every way of writing one repository is one entry. An entry for
    the same repository is replaced.

    :returns: The file written.
    :raises ValueError: If *url* names no repository, *level* is not a
        level, or the file cannot be read.
    :raises OSError: If the file cannot be written.
    """
    from chartbook.identity import repository_key

    if level not in TRUST_LEVELS:
        raise ValueError(f"{level!r} is not a level of trust; the levels are {' and '.join(TRUST_LEVELS)}.")
    key = repository_key(url)
    if not key:
        raise ValueError(
            f"{url!r} names no repository: a repository is https://host/owner/name or git@host:owner/name."
        )
    raw = _raw_for_write(get_trust_path())
    kept = [entry for entry in _raw_entries(raw, "repository") if not _records_repository(entry, key)]
    raw["repository"] = [*kept, {"url": key, "level": level, "since": _now_text()}]
    return _write_trust(raw)


@_one_edit_at_a_time
def forget_trust(path=None, url: Optional[str] = None) -> int:
    """Take a folder's entries, or a repository's, out of the trust record.

    :param path: The folder, as recorded: its own entries go, not those of
        a parent folder that covers it.
    :param url: The repository, in any spelling.
    :returns: How many entries were removed.
    :raises ValueError: If the file cannot be read.
    :raises OSError: If it cannot be written.
    """
    from chartbook.identity import repository_key

    # Read as the other writes of the record read it: with no file there is nothing to take out, and a file that
    # cannot be read (a folder in its place, a link to itself) stops the command, which said "nothing to take out"
    raw = _raw_for_write(get_trust_path())
    removed = 0
    if path is not None:
        # The folder resolved, and as named: an entry whose folder has since become a link
        # (which then trusts nothing) is still forgotten by the path it lists
        resolved = str(Path(path).resolve())
        named = {resolved}
        as_named = _trusted_path(Path(path).expanduser().absolute())
        if os.path.realpath(as_named) == resolved:  # never a `..` that, by its text, names another folder
            named.add(as_named)
        before = _raw_entries(raw, "pipeline")
        raw["pipeline"] = [entry for entry in before if not any(_records_folder(entry, one) for one in named)]
        removed += len(before) - len(raw["pipeline"])
    if url is not None:
        key = repository_key(url)
        before = _raw_entries(raw, "repository")
        raw["repository"] = [entry for entry in before if not (key and _records_repository(entry, key))]
        removed += len(before) - len(raw["repository"])
    if removed:
        _write_trust(raw)
    return removed


def says_yes(variable: str) -> bool:
    """Whether a variable of the environment that is yes or no says yes: it is set, and not to ``0``, ``false``, ``no``, ``off`` or nothing."""
    return os.environ.get(variable, "").strip().lower() not in ("", "0", "false", "no", "off")


def in_ci() -> bool:
    """Whether this runs in CI, as CI services say: ``CI`` set to a value that is not one of saying no.

    ``CI=false`` (``CI=false npm run build``) says this is not CI, and grants nothing: in CI the checkout is
    trusted to run.
    """
    return says_yes("CI")


def _raw_for_write(path: Path) -> dict:
    """The trust record as read, for a write that keeps everything it does not change.

    :raises ValueError: If the file cannot be read, or its ``pipeline`` or
        ``repository`` key is not an array of tables: a write would drop
        it, and nothing in the file is dropped without being asked.
    """
    raw = _read_toml(path, "the trust record")
    for kind in ("pipeline", "repository"):
        if kind in raw and not isinstance(raw[kind], list):
            raise ValueError(
                f"{path}: [{kind}] is {'a table' if isinstance(raw[kind], dict) else type(raw[kind]).__name__.replace('str', 'a string').replace('int', 'a number')}, not an array of tables, and writing the file would drop it. "
                f'Each entry is written as [[{kind}]] on a line of its own, then {"path" if kind == "pipeline" else "url"} = "…" '
                f'and level = "run" or "render"; fix it or remove it, and run this again.'
            )
    return raw


def _raw_entries(raw: dict, kind: str) -> list:
    """The ``[[kind]]`` entries of the file as read, whatever their shape, so that a write keeps them."""
    listed = raw.get(kind)
    return list(listed) if isinstance(listed, list) else []


def _records_folder(entry: object, resolved: str) -> bool:
    """Whether a raw ``[[pipeline]]`` entry is of the folder *resolved* names (by its path, or as the same folder on disk); a relative path is of none."""
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        return False
    try:
        written = Path(entry["path"].strip()).expanduser()
        if not written.is_absolute():
            return False
        if _trusted_path(written) == resolved:
            return True
        # The same folder in another case, on a disk that does not tell case apart
        return (
            _same_but_case(written, resolved)
            and written.is_dir()
            and _same_folder(written.stat(), Path(resolved).stat())
        )
    except (RuntimeError, OSError, ValueError):  # ValueError: a NUL in a hand-edited path, which is of no folder
        return False


def _records_repository(entry: object, key: str) -> bool:
    """Whether a raw ``[[repository]]`` entry is of the repository *key* names."""
    from chartbook.identity import repository_key

    return isinstance(entry, dict) and isinstance(entry.get("url"), str) and repository_key(entry["url"]) == key


def _now_text() -> str:
    """The time now, as a ``since`` is written: ``2026-10-18T22:14:05Z``."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_trust(raw: dict) -> Path:
    """Write the trust record whole or not at all: a temporary file, then put in its place."""
    import uuid

    path = Path(os.path.realpath(get_trust_path()))  # where a link points, so that the link stays
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{TRUST_FILE}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "wb") as f:
            f.write(_TRUST_HEADER.encode("utf-8"))
            tomli_w.dump({key: value for key, value in raw.items() if value not in ([], None)}, f)
        rewrite_when_let(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
    from chartbook.identity import forget_which_are_trusted

    forget_which_are_trusted()
    return path


def get_default_host() -> str:
    """The git host a pipeline named by its ID alone is cloned from: ``[resolve] default_host``.

    From the user's settings, then the organization's; empty when neither
    sets it, and then a pipeline with no snapshot in the store cannot be
    read at all. The host is never part of a pipeline's identity: a
    repository that moves changes this one line.

    :raises ValueError: If the user's settings file is faulty.
    """
    return ((read_settings().get("resolve") or {}).get("default_host") or "").strip()


#: The environment variables that set the site's look for one shell or one CI job, above every settings file.
SITE_ENV_VARS = {
    "writer": "CHARTBOOK_SITE_WRITER",
    "theme": "CHARTBOOK_SITE_THEME",
    "accent_color": "CHARTBOOK_SITE_ACCENT_COLOR",
    "catalog_url": "CHARTBOOK_SITE_CATALOG_URL",
    "show_reviews": "CHARTBOOK_SITE_SHOW_REVIEWS",
    "chart_style": "CHARTBOOK_SITE_CHART_STYLE",
}

#: The site tools ``[site] writer`` may name; each is a module of :mod:`chartbook.writers`.
WRITERS = ("sphinx", "mkdocs", "react")

#: The writer a site is built with when no layer names one.
DEFAULT_WRITER = "react"

#: Each writer's looks, its default first. A Sphinx look other than "classic" is a folder of
#: ``docs_src_pipeline/themes`` laid over the classic one; a React look is a block of colours in
#: the shell (``web/src/index.css``); MkDocs has one.
WRITER_THEMES = {
    "sphinx": ("classic", "report"),
    "react": ("mono", "navy", "slate", "warm"),
    "mkdocs": ("material",),
}

#: What ``[site] accent_color`` may be: a CSS hex colour, ``#rgb`` or ``#rrggbb``.
ACCENT_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}){1,2}")


def _site_table(settings: dict, origin: Path) -> dict:
    """One settings file's ``[site]``: each key it sets, as a string, and the file it is in.

    A key set to ``""`` is set, to the default (the writer's first theme, no accent colour), as
    an environment variable set empty is: a user's ``accent_color = ""`` is the look's own, not
    the organization's accent showing through.

    :raises ValueError: Naming *origin*, if ``[site]`` is not a table, names a key ChartBook does
        not read, or gives a value that is not a string.
    """
    site = settings.get("site")
    if site is None:
        return {}
    if not isinstance(site, dict):
        raise ValueError(f'{origin}: [site] must be a table, e.g. [site] with writer = "react".')
    found = {}
    for key, value in site.items():
        if key not in SITE_ENV_VARS:
            raise ValueError(
                f"{origin}: [site] has no key {key!r}; its keys are: {', '.join(SITE_ENV_VARS)}."
            )
        if key == "show_reviews":
            if not isinstance(value, bool):
                raise ValueError(f"{origin}: [site] {key} must be true or false, with no quotes, e.g. {key} = false.")
            value = "true" if value else "false"
        if not isinstance(value, str):
            file = ", or the path of a .toml file" if key == "chart_style" else ""
            raise ValueError(f'{origin}: [site] {key} must be a string, e.g. {key} = "{_SITE_EXAMPLES[key]}"{file}.')
        if key == "chart_style" and value.strip().lower().endswith(".toml"):  # a path, from the folder of the file that names it
            try:
                value = str(origin.parent / Path(value.strip()).expanduser())
            except RuntimeError:
                raise ValueError(f"{origin}: [site] chart_style: there is no file {value.strip()}: this computer has no such user.") from None
        found[key] = (value.strip(), f'{origin}: [site] {key} = "{value.strip()}"')
    return found


_SITE_EXAMPLES = {
    "writer": "react",
    "theme": "navy",
    "accent_color": "#1f6feb",
    "catalog_url": "https://catalog.example.com",
    "chart_style": "bright",
}


#: What an environment variable may say for a setting that is on or off
_TRUE_OR_FALSE = {"true": True, "1": True, "yes": True, "on": True, "false": False, "0": False, "no": False, "off": False}


def _site_value_fault(key: str, value: str) -> str:
    """What is wrong with one ``[site]`` value on its own, or "" if nothing is: a writer or a theme ChartBook does not have, or an accent that is not a colour."""
    if key == "writer" and value not in WRITERS:
        return f"names a site tool ChartBook does not write for; the writers are: {', '.join(WRITERS)}."
    if key == "theme" and not any(value in looks for looks in WRITER_THEMES.values()):
        return "is not a look ChartBook has."
    if key == "accent_color" and not ACCENT_COLOR.fullmatch(value):
        return 'is not a colour ChartBook reads. Write a CSS hex colour, #rgb or #rrggbb, e.g. "#1f6feb".'
    if key == "show_reviews" and value.lower() not in _TRUE_OR_FALSE:
        return "is not true or false."
    if key == "chart_style":
        from chartbook.chartstyle import ChartStyleError, read_style

        try:
            read_style(value)
        except ChartStyleError as error:
            return f"cannot be used: {error}"
    if key == "catalog_url":
        from urllib.parse import urlsplit

        parsed = urlsplit(value)
        if any(ch.isspace() for ch in value) or parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return 'is not a web address ChartBook reads. Write an http:// or https:// URL, e.g. "https://catalog.example.com".'
    return ""


def get_site_look(where: Optional[dict] = None) -> dict:
    """How every site this user builds looks: ``{"writer", "theme", "accent_color"}``.

    The look is a setting of the user or the organization, never of a project, so that all of
    one's pipelines and catalogs look alike. It is read in layers, key by key, each only where
    the one above it is silent:

    1. ``CHARTBOOK_SITE_WRITER``, ``CHARTBOOK_SITE_THEME``, ``CHARTBOOK_SITE_ACCENT_COLOR``: one that
       is set decides, even when empty, which says the default (a file's key set to ``""`` too);
    2. ``[site]`` in the user's ``~/.chartbook/settings.toml``;
    3. ``[site]`` in the organization's settings file (:func:`get_system_settings_path`);
    4. the writer ``"react"``, the writer's first theme (:data:`WRITER_THEMES`), no accent colour.

    A value of the organization's file that ChartBook cannot use is warned about and passed
    over, as every fault of that file is (:func:`read_system_settings`).

    :raises ValueError: If the environment or the user's file names a writer ChartBook does not
        have, a theme the writer does not have, or an accent colour that is not one; the message
        names the layer.

    :param where: If given, filled with what said each key: the variable's name, the settings file,
        or ``"the default"`` (``"the writer's first"`` for a theme that gave way to the writer).
    """
    user = _site_table(read_global_settings(), get_global_settings_path())
    try:
        system = _site_table(read_system_settings(), get_system_settings_path())
    except ValueError as error:
        warnings.warn(f"{error} It is ignored.", stacklevel=2)
        system = {}
    # A fault in the organization's file must not stop every build on the machine
    # (read_system_settings): a value it gives that ChartBook cannot use is warned about and passed over
    for key, (value, said) in list(system.items()):
        fault = _site_value_fault(key, value) if value else ""
        if fault:
            warnings.warn(f"{said} {fault} It is ignored.", stacklevel=2)
            del system[key]
    chosen = {}
    layer = {}  # which layer said each key: 0 the environment, 1 the user, 2 the organization, 3 none
    for key, variable in SITE_ENV_VARS.items():
        layer[key] = 3
        if variable in os.environ:
            # Set, it decides, even empty: "" is the default (no accent colour, the writer's first theme)
            layer[key] = 0
            from_environment = os.environ[variable].strip()
            if from_environment:
                chosen[key] = (from_environment, f"{variable}={from_environment}")
        else:
            # A file's key set to "" is set too, to the default, as a variable set empty is
            for number, table in ((1, user), (2, system)):
                if key in table:
                    layer[key] = number
                    if table[key][0]:
                        chosen[key] = table[key]
                    break

    writer, writer_from = chosen.get("writer", (DEFAULT_WRITER, f'the default writer, "{DEFAULT_WRITER}"'))
    if writer not in WRITERS:
        raise ValueError(
            f"{writer_from} names a site tool ChartBook does not write for; the writers are: {', '.join(WRITERS)}."
        )
    themes = WRITER_THEMES[writer]
    theme, theme_from = chosen.get("theme", (themes[0], ""))
    labels = {0: None, 1: str(get_global_settings_path()), 2: str(get_system_settings_path()), 3: "the default"}
    said_by = {key: labels[layer[key]] or SITE_ENV_VARS[key] for key in SITE_ENV_VARS}
    if theme not in themes and layer["theme"] > layer["writer"] and any(theme in looks for looks in WRITER_THEMES.values()):
        # A theme said below the writer is of the look the writer below chose: the organization's
        # "react" and "navy", say, under CHARTBOOK_SITE_WRITER=sphinx for one build. It gives way
        theme, said_by["theme"] = themes[0], f"the writer's first ({theme_from} is a look of another writer)"
    elif theme not in themes and layer["theme"] == 2:
        # The organization's theme does not go with the writer in force (its own, or the default):
        # warned about and passed over, as any fault of its file is
        warnings.warn(
            f"{theme_from} is not a look of the {writer} site ({writer_from}); its themes are: "
            f"{', '.join(themes)}. It is ignored.",
            stacklevel=2,
        )
        theme, said_by["theme"] = themes[0], "the writer's first"
    if theme not in themes:
        owner = next((w for w, looks in WRITER_THEMES.items() if theme in looks), None)
        said = (
            f"is a look of the {owner} site, and the writer is {writer!r} ({writer_from})"
            if owner
            else "is not a look ChartBook has"
        )
        hint = ""
        if owner == "sphinx":
            from chartbook._installs import install_line

            hint = f' Set writer = "sphinx" (and install with `{install_line("sphinx")}` if needed) to use it.'
        elif owner:
            hint = f' Set writer = "{owner}" to use it.'
        raise ValueError(f"{theme_from} {said}. The {writer} site's themes are: {', '.join(themes)}.{hint}")
    accent, accent_from = chosen.get("accent_color", ("", ""))
    if accent and not ACCENT_COLOR.fullmatch(accent):
        raise ValueError(
            f'{accent_from} is not a colour ChartBook reads. Write a CSS hex colour, #rgb or #rrggbb, e.g. "#1f6feb".'
        )
    if where is not None:
        where.update(said_by)
    return {"writer": writer, "theme": theme, "accent_color": accent}


def _one_site_setting(key: str) -> tuple[str, str]:
    """One ``[site]`` value that is no part of the look, and what said it, or ``("", "")``: the environment, the user's file, the organization's.

    The first that sets it decides, even empty, which says the default.

    :raises ValueError: If the environment or the user's file gives a value ChartBook cannot use. One of
        the organization's file is warned about and passed over (:func:`read_system_settings`).
    """
    variable = SITE_ENV_VARS[key]
    if variable in os.environ:
        value, said, theirs = os.environ[variable].strip(), f"{variable}={os.environ[variable].strip()}", False
    else:
        user = _site_table(read_global_settings(), get_global_settings_path())
        if key in user:
            (value, said), theirs = user[key], False
        else:
            try:
                system = _site_table(read_system_settings(), get_system_settings_path())
            except ValueError as error:
                warnings.warn(f"{error} It is ignored.", stacklevel=3)
                system = {}
            if key not in system:
                return "", ""
            (value, said), theirs = system[key], True
    if not value:
        return "", ""
    fault = _site_value_fault(key, value)
    if fault and theirs:
        warnings.warn(f"{said} {fault} It is ignored.", stacklevel=3)
        return "", ""
    if fault:
        raise ValueError(f"{said} {fault}")
    return value, said


def get_site_catalog_url() -> str:
    """Optional catalog URL from ``CHARTBOOK_SITE_CATALOG_URL`` or ``[site] catalog_url``, or ``""``."""
    return _one_site_setting("catalog_url")[0].rstrip("/")


def get_site_chart_style() -> str:
    """The style whose colours the charts of every site have that says none itself, from ``[site] chart_style`` (:mod:`chartbook.chartstyle`), or ``""``."""
    return _one_site_setting("chart_style")[0]


def get_site_show_reviews() -> bool:
    """Whether the sites this user builds show the reviews recorded of each asset: ``[site] show_reviews``, true where nothing says.

    A pipeline or a catalog can say no for itself, with ``[project] show_reviews = false``
    (:func:`chartbook.reviews.shown_on_sites`).
    """
    value = _one_site_setting("show_reviews")[0]
    return _TRUE_OR_FALSE[value.lower()] if value else True


def describe_site_look() -> str:
    """One line for a build to say which look it uses and where that was set, or "" if the settings are faulty (the build says so)."""
    where: dict = {}
    try:
        look = get_site_look(where)
    except ValueError:
        return ""
    # What nobody set is what everybody has, and is not said
    parts = [f"{what} {look[key]} ({where[key]})" for what, key in (("writer", "writer"), ("theme", "theme")) if where[key] != "the default"]
    if look["accent_color"]:
        parts.append(f"accent colour {look['accent_color']} ({where['accent_color']})")
    try:
        if not get_site_show_reviews():
            parts.append(f"no reviews ({where['show_reviews']})")
    except ValueError:
        return ""
    return "Site look: " + ", ".join(parts) if parts else ""


def site_look_of(manifest: dict) -> dict:
    """The look (:func:`get_site_look`) a build of *manifest* uses: read once, then kept with it.

    One build reads the settings once, so that every page, the fingerprint of an incremental
    build and the shell agree, whatever changes in the settings while it runs. Every build asks
    this first, so a manifest that still sets its own look stops it here
    (:func:`chartbook.manifest._site_keys_said`), before anything is written.

    :raises ValueError: If the manifest sets ``[project] writer``, ``theme`` or ``accent_color``,
        or the settings are faulty (:func:`get_site_look`).
    """
    said = manifest.get("_site_keys_said")
    if said:
        raise ValueError(said)
    look = manifest.get("_site_look")
    if look is None:
        look = manifest["_site_look"] = get_site_look()
    return look


def site_look_environment(look: Optional[dict] = None) -> dict:
    """The environment variables that give a ``chartbook`` this one starts the same look (:func:`get_site_look`)."""
    look = look if look is not None else get_site_look()
    return {SITE_ENV_VARS[key]: look[key] for key in ("writer", "theme", "accent_color")}


def _is_folder(host: str) -> bool:
    """Whether a default host is a folder of repositories: an absolute or explicitly relative path, on any system."""
    return bool(re.match(r"^(/|\\\\|\.[\\/]|\.\.[\\/]|\.$|\.\.$|~|[A-Za-z]:[\\/])", host))


def clone_url_for(pipeline_id: str, host: Optional[str] = None) -> Optional[str]:
    """Where a pipeline named by its ID alone is cloned from, by the default host; None if it cannot be said.

    ``acme/rates`` on ``github.com`` is ``https://github.com/acme/rates``.
    A host given as an address (``https://…``, ``ssh://…``,
    ``git@host:``, ``file://…``) or as a folder of repositories has the ID
    put after it. A bare ID (no scope) has no owner to find it under.
    """
    host = get_default_host() if host is None else host
    if not host or "/" not in pipeline_id:
        return None
    if _is_folder(host):
        return os.path.join(host, *pipeline_id.split("/"))
    if "://" in host or re.match(r"^[^/]+@[^/:]+:", host):
        separator = "" if host.endswith((":", "/")) else "/"
        return f"{host}{separator}{pipeline_id}"
    # A host name, perhaps with a path under it: gitlab.example.org/group
    return f"https://{host}/{pipeline_id}"


def get_git_cache_path() -> Path:
    """Get the directory that ``git`` dependencies are fetched into.

    Resolution order:

    1. The ``CHARTBOOK_GIT_CACHE`` environment variable.
    2. ``git.path`` from the user's settings, then the organization's
       (:func:`read_settings`).
    3. ``~/.chartbook/git``.

    The directory need not exist yet.

    :returns: The absolute path of the cache.
    :rtype: Path
    :raises ValueError: If ``git.path`` in the settings file is not a path.
    """
    from_environment = os.environ.get(GIT_CACHE_ENV_VAR, "").strip()
    if from_environment:
        return Path(os.path.abspath(Path(from_environment).expanduser()))

    configured = read_settings().get("git")
    if configured is not None:
        return Path(configured["path"])

    return get_global_config_dir() / "git"


def get_cache_path() -> Path:
    """Get the directory a remote store's objects and records are kept in once read.

    A store in a bucket is read through a copy on this machine, laid out
    as a folder store under a folder for that bucket and prefix
    (:mod:`chartbook.stores.s3`). Resolution order:

    1. The ``CHARTBOOK_CACHE`` environment variable.
    2. ``cache.path`` from the user's settings, then the organization's
       (:func:`read_settings`).
    3. ``~/.chartbook/cache``.

    The directory need not exist yet, and everything in it can be removed:
    it is read again from the store.

    :returns: The absolute path of the cache.
    :rtype: Path
    :raises ValueError: If ``cache.path`` in the settings file is not a path.
    """
    from_environment = os.environ.get(CACHE_ENV_VAR, "").strip()
    if from_environment:
        return Path(os.path.abspath(Path(from_environment).expanduser()))

    configured = read_settings().get("cache")
    if configured is not None:
        return Path(configured["path"])

    return get_global_config_dir() / "cache"


def write_global_settings(settings: dict) -> None:
    """Write settings to the global settings file.

    Creates the ``~/.chartbook/`` directory if it does not exist.

    :param settings: The settings dictionary to write.
    :type settings: dict
    """
    import tomlkit

    from chartbook import tomlfile

    config_dir = get_global_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    import shutil

    from chartbook.replacing import replace_when_let

    # Through a link (a dotfiles repository's copy), to the file itself
    path = Path(os.path.realpath(get_global_settings_path()))
    there = jsonfile.is_file(path, "the user's settings")  # a folder in its place stops here, and is named
    import uuid

    # Edited in place, so the comments and the order a person wrote are kept
    document = tomlfile.parse_for_edit(path) if there else tomlkit.document()
    _keep_in_step(document, settings)
    text = tomlkit.dumps(document)
    if there and path.read_bytes() == text.encode("utf-8"):
        return
    staged = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        staged.write_text(text, encoding="utf-8", newline="\n")
        if there:
            shutil.copymode(path, staged)  # a file kept private stays so
        replace_when_let(staged, path)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def _keep_in_step(document, settings: dict) -> None:
    """Make the tomlkit *document* hold what *settings* holds, changing only what differs."""
    for key in [key for key in document if key not in settings]:
        del document[key]
    for key, value in settings.items():
        if isinstance(value, dict) and isinstance(document.get(key), dict):
            _keep_in_step(document[key], value)
        elif key not in document or document[key] != value:
            document[key] = value


def set_default_catalog_path(catalog_path: Path) -> None:
    """Set the default catalog path in global settings.

    Validates that *catalog_path* points to an existing ``catalog.toml``.
    If a directory is given, ``catalog.toml`` is appended automatically.

    :param catalog_path: Path to the catalog's ``catalog.toml`` or its parent directory.
    :type catalog_path: Path
    :raises FileNotFoundError: If the resolved path does not exist.
    :raises ValueError: If the file is not a catalog's ``catalog.toml``.
    """
    catalog_path = Path(catalog_path).resolve()

    # If a directory is given, append catalog.toml
    if catalog_path.is_dir():
        catalog_path = catalog_path / "catalog.toml"

    if not catalog_path.is_file():
        raise FileNotFoundError(f"File not found: {catalog_path}")

    # Validate that it is a catalog-type manifest
    from chartbook.manifest import V1FormatError, _parse_toml_file, detect_v1_format, require_chartbook, resolve_project_type

    manifest = _parse_toml_file(catalog_path)

    if detect_v1_format(manifest):
        raise V1FormatError(catalog_path)

    if catalog_path.name == "catalog.toml":
        project = manifest.get("project")
        if project is not None and not isinstance(project, dict):
            raise ValueError(
                f"{catalog_path}: [project] must be a table, got {type(project).__name__}."
            )
        require_chartbook(manifest, source=str(catalog_path))
        explicit_type = project.get("type") if isinstance(project, dict) else None
        if explicit_type not in (None, "catalog"):
            raise ValueError(
                f"Expected a catalog-type manifest in {catalog_path}, but found type={explicit_type!r}. "
                f"The config command requires a catalog project, not a pipeline."
            )
        config_type = "catalog"
    else:
        config_type = resolve_project_type(manifest, source=str(catalog_path))
        if config_type == "catalog":
            raise ValueError(
                f"{catalog_path} is an old catalog. Run 'chartbook catalog migrate'."
            )
    if config_type != "catalog":
        raise ValueError(
            f"Expected a catalog-type catalog.toml, but found type={config_type!r}. "
            f"The config command requires a catalog project, not a pipeline."
        )

    from chartbook.lock import _one_at_a_time

    with _one_at_a_time(get_global_settings_path()):  # two at once would each keep only its own
        settings = read_global_settings()
        if not isinstance(settings.get("catalog"), dict):
            settings["catalog"] = {}
        settings["catalog"]["path"] = str(catalog_path)
        write_global_settings(settings)


def create_global_catalog(title: str = "My Catalog", author: str = "") -> Path:
    """Create a minimal global catalog at ``~/.chartbook/catalog.toml``, over the store this machine uses.

    Also creates the ``~/.chartbook/artifacts/`` directory.

    :param title: Site title for the catalog.
    :type title: str
    :param author: Author name for the catalog.
    :type author: str
    :returns: Path to the created ``catalog.toml``.
    :rtype: Path
    :raises FileExistsError: If ``~/.chartbook/catalog.toml`` already exists.
    :raises ValueError: If something that is no file is in its place.
    """
    config_dir = get_global_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    get_global_artifacts_dir().mkdir(exist_ok=True)

    catalog_path = get_global_catalog_path()
    if jsonfile.is_file(catalog_path, "your catalog"):  # a folder in its place is said as that, and is no catalog that exists
        raise FileExistsError(f"Global catalog already exists: {catalog_path}")

    url = get_store_url()
    if store_kind(url) == "folder" and not url.strip().startswith(("~", "file:")) and not Path(url.strip()).is_absolute():
        # A relative CHARTBOOK_STORE is the folder it names from where the command ran: the catalog, read from
        # its own folder, records that folder and not the words
        url = str(folder_of_store_url(url))
    if store_kind(url) == "s3":
        # Refused before a catalog is written that every later command would refuse
        from chartbook.store import store_for_url

        store_for_url(url)
    from chartbook.multi_store import may_write
    from chartbook.store import store_for_url

    in_use = {"url": store_url_for_a_catalog(url)}
    if store_kind(url) == "folder" and not may_write(store_for_url(url)):
        in_use["read_only"] = True  # the settings name one that somebody shared: a snapshot is not sent there, to fail after its build
    catalog = {
        "project": {
            "type": "catalog",
            "name": title,
            "maintainer": author,
        },
        "stores": {"default": in_use},
    }

    # "x": two processes making it at once make one; the second gets
    # FileExistsError and reads the first's. Written in one call, whole
    written = tomli_w.dumps(catalog).encode("utf-8")
    try:
        with open(catalog_path, "xb") as f:
            f.write(written)
    except FileExistsError:
        raise FileExistsError(f"Global catalog already exists: {catalog_path}") from None

    return catalog_path


def make_default_catalog() -> tuple[Path, bool]:
    """The catalog this machine uses, made over its store if there is none yet.

    By default a store and a catalog are one unit: the first command that
    needs the catalog makes ``~/.chartbook/catalog.toml``, listing the
    store :func:`get_store_url` names and nothing else, so that
    ``chartbook catalog build`` shows every snapshot made here. Nothing is
    made when the settings name a catalog, or one is there already.

    :returns: The catalog's path, and whether this call made it.
    :raises ValueError: If the settings are faulty, or ``~/.chartbook``
        holds a catalog of ChartBook 0.3 (``chartbook catalog migrate``).
    """
    found = get_default_catalog_path()
    if found is not None:
        return found, False
    try:
        return create_global_catalog(), True
    except FileExistsError:  # another process made it first
        return get_global_catalog_path(), False


def said_catalog_made(path: Path) -> str:
    """The one line that says a catalog was made for you, and over which store."""
    from chartbook._say import near

    return f"Made a catalog, {near(path)}, of your store at {near(shown_store_url(get_store_url()))}."
