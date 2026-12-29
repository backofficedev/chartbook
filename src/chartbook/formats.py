"""The formats a dataframe's file can be in, and the one reader of them.

A dataframe that is a file is stored as parquet, CSV (or TSV), JSON lines
(NDJSON, gzipped or not) or Arrow IPC (Feather). Its entry may say which::

    [dataframes.releases]
    path = "./_data/releases/*.jsonl.gz"
    format = "jsonl"                                # else the path's ending says
    read_options = { schema_overrides = { id = "String" } }

With no ``format``, the ending of the path says it (:data:`ENDINGS`), and a
path whose ending names none, a folder among them, is parquet. A glob is
read as its ending says, and a folder as the files in it of its format.
``read_options`` go to the reader of a CSV or JSON lines file, by polars'
names; :data:`READ_OPTIONS` lists the ones taken, each of which DuckDB is
given too, under its own name and so that it means the same, so that
``data.sql()`` reads a file as ``data.load()`` does.

This module is where a file becomes a table. ``data.load()`` in every
``format=`` it offers, ``data.sql()`` and ``data.ref()``, the dataframe's
page, the data glimpses and the data dictionary all read through it, so
each reads a file as the others do. Hashing, snapshots and pins do not come
into it: they keep bytes, whatever the bytes are.
"""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Union

from chartbook.errors import UnreadableTableError
from chartbook.utils import is_glob_pattern


class _LazyPolars:
    """Defer importing polars until a read/scan function actually needs it."""

    def __getattr__(self, name: str):
        import polars

        globals()["pl"] = polars
        return getattr(polars, name)


pl: Any = _LazyPolars()


def _read_errors() -> tuple:
    """What a read raises when the bytes are not what they are taken to be.

    A panic in polars is a BaseException, which no caller's `except Exception` takes.
    """
    return (pl.exceptions.PolarsError, OSError, pl.exceptions.PanicException)


def __getattr__(name: str):
    if name == "READ_ERRORS":
        value = _read_errors()
        globals()["READ_ERRORS"] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

#: The formats a dataframe's file is read in, as ``format`` names them.
FORMATS = ("parquet", "csv", "jsonl", "ipc")

#: What each is called in a sentence.
NAMES = {"parquet": "parquet", "csv": "CSV", "jsonl": "JSON lines", "ipc": "Arrow IPC"}

#: The endings of a file's name that say its format. A gzipped CSV or JSON
#: lines file is read as it is: polars and DuckDB both undo the gzip.
ENDINGS = {
    "parquet": (".parquet",),
    "csv": (".csv", ".tsv", ".csv.gz", ".tsv.gz"),
    "jsonl": (".jsonl", ".ndjson", ".jsonl.gz", ".ndjson.gz"),
    "ipc": (".arrow", ".feather", ".ipc"),
}

#: Endings of tables that no reader here takes, and what each is in words.
UNREAD_ENDINGS = {
    ".xlsx": "an Excel workbook", ".xls": "an Excel workbook", ".xlsm": "an Excel workbook", ".xlsb": "an Excel workbook",
    ".dta": "a Stata file", ".sas7bdat": "a SAS file", ".rds": "an R file", ".rdata": "an R file", ".rda": "an R file",
    ".pkl": "a pickle", ".pickle": "a pickle", ".json": "a JSON file",
}

#: A CSV file with one of these endings is split on tabs, unless its
#: ``read_options`` give a separator.
_TAB_ENDINGS = (".tsv", ".tsv.gz")

#: How many rows of a CSV file, or objects of a JSON lines one, its types
#: are inferred from, by polars and by DuckDB alike, unless
#: ``infer_schema_length`` says otherwise. It is DuckDB's own; polars' is 100,
#: and the two would read a column whose values change kind late otherwise.
SAMPLE_ROWS = 20480

#: The types ``schema_overrides`` may give a column, as polars names them,
#: and DuckDB's name for each.
TYPES = {
    "String": "VARCHAR",
    "Boolean": "BOOLEAN",
    "Int8": "TINYINT",
    "Int16": "SMALLINT",
    "Int32": "INTEGER",
    "Int64": "BIGINT",
    "UInt8": "UTINYINT",
    "UInt16": "USMALLINT",
    "UInt32": "UINTEGER",
    "UInt64": "UBIGINT",
    "Float32": "FLOAT",
    "Float64": "DOUBLE",
    "Date": "DATE",
    "Datetime": "TIMESTAMP",
    "Time": "TIME",
}

#: Every option a reader may be given: what it must be, and an example.
_OPTIONS = {
    "separator": ("one character", '";"'),
    "has_header": ("true or false", "false"),
    "quote_char": ("one character", "\"'\""),
    "skip_lines": ("a whole number, 0 or more", "2"),
    "null_values": ("a string, or a list of strings", '["NA", "-"]'),
    "decimal_comma": ("true or false", "true"),
    "schema_overrides": ("a table of columns and their types", '{ zip = "String" }'),
    "infer_schema_length": ("a whole number of rows, 1 or more", "100000"),
}

#: The ``read_options`` each format takes, by polars' names. DuckDB is given
#: each as well, under its own name and so that it means the same
#: (:func:`sql`), which is why this is a short list and not all of polars':
#: what ``data.load()`` is given, ``data.sql()`` is given too. A parquet or
#: Arrow IPC file keeps its own schema, and takes none.
READ_OPTIONS = {
    "parquet": (),
    "csv": tuple(_OPTIONS),
    "jsonl": ("schema_overrides", "infer_schema_length"),
    "ipc": (),
}

#: What pandas and DuckDB call some of them, for a message to give polars' name.
_OTHER_NAMES = {
    "delimiter": "separator",
    "delim": "separator",
    "sep": "separator",
    "header": "has_header",
    "quote": "quote_char",
    "quotechar": "quote_char",
    "skip": "skip_lines",
    "skiprows": "skip_lines",
    "nullstr": "null_values",
    "na_values": "null_values",
    "dtype": "schema_overrides",
    "dtypes": "schema_overrides",
    "types": "schema_overrides",
    "sample_size": "infer_schema_length",
}

#: Options of polars' that are left out because DuckDB reads them otherwise.
_NOT_ALIKE = {
    "comment_prefix": (
        "Polars skips a line that begins with it, and DuckDB cuts every line at it, so the "
        "two would read the file otherwise. skip_lines skips lines at the top."
    ),
    "skip_rows": (
        "Polars counts rows as it parses them, quotes and all, and DuckDB skips lines. "
        "skip_lines skips lines in both."
    ),
}


@dataclass(frozen=True)
class Reading:
    """How a dataframe's file is read.

    Attributes:
        format: One of :data:`FORMATS`.
        options: Its ``read_options``, checked, as the entry gives them.
        said_by: What gave the format: ``"format"`` (the entry's key),
            ``"ending"`` (the path's), or ``"default"`` (nothing did, so
            parquet).
    """

    format: str
    options: Mapping = field(default_factory=dict, compare=False)
    said_by: str = "default"


def ending_of(name: Union[str, Path]) -> Optional[str]:
    """The ending of a file's name that says its format, ``.csv.gz`` say; None if it has none."""
    lowered = str(name).lower()
    for endings in ENDINGS.values():
        for ending in endings:
            if lowered.endswith(ending):
                return ending
    return None


def format_of_name(name: Union[str, Path]) -> Optional[str]:
    """The format a file's name says by its ending, or None."""
    ending = ending_of(name)
    return next((fmt for fmt, endings in ENDINGS.items() if ending in endings), None)


def unread(path: Union[str, Path], format: Optional[str] = None) -> Optional[str]:
    """What to say of a dataframe's path whose ending is another program's; None for any other, or where *format* is given."""
    name = Path(str(path)).name
    what = UNREAD_ENDINGS.get(Path(name).suffix.lower())
    if what is None or format is not None:
        return None
    lines = ' (one record a line is read too, as .jsonl)' if what == "a JSON file" else ""
    return (
        f"{name} is {what}, which ChartBook does not read as a dataframe. Have the build write the table as "
        f"parquet or CSV{lines}, or declare the file under [files]."
    )


def is_another_programs(path: Union[str, Path], read: Reading, files: Iterable[Path]) -> bool:
    """Whether nothing says that what is at a dataframe's path is a table ChartBook reads, so that not to read it is no damage.

    A map (``.geojson``), a database (``.sqlite``), an archive (``.zip``):
    its ending is none of :data:`ENDINGS`, its entry has no ``format``, and
    it does not begin or end as parquet does. So for a folder that holds
    such files alone.

    :param files: The files that a read opens (:func:`files_of`), or all that are there where it opens none.
    """
    from chartbook.resolve import _is_parquet

    if unread(path, "said" if read.said_by == "format" else None) is not None:
        return True
    if read.said_by != "default":
        return False
    return not any(ending_of(file) or not Path(file).suffix or _is_parquet(Path(file)) for file in files)


def format_of(path: Union[str, Path], declared=None) -> str:
    """The format a path is read in: *declared*, else its ending's, else parquet. Nothing is checked."""
    if declared in FORMATS:
        return declared
    return format_of_name(Path(str(path)).name) or "parquet"


def reading(
    path: Union[str, Path],
    format: Optional[str] = None,
    read_options: Optional[Mapping] = None,
    where: Optional[str] = None,
) -> Reading:
    """How a dataframe's file is read, from its path and what its entry says.

    :param path: Its ``path``: a file, a glob or a folder.
    :param format: Its ``format``, if it has one.
    :param read_options: Its ``read_options``, if it has them.
    :param where: What a message names: the entry, ``[dataframes.x]``; the path by default.
    :raises ValueError: If the format is not one of :data:`FORMATS`, or an
        option is not one the format takes, or not of its type.
    """
    where = where or str(path)
    if format is not None:
        if format not in FORMATS:
            raise ValueError(
                f"{where}: format = {format!r} is not a format a dataframe is read in. A dataframe's "
                f'file is "parquet", "csv" (CSV or TSV), "jsonl" (JSON lines) or "ipc" (Arrow IPC, '
                f"Feather). A file that is not a table is declared under [files], not [dataframes]."
            )
        found, said_by = format, "format"
    else:
        named = format_of_name(Path(str(path)).name)
        found, said_by = (named, "ending") if named else ("parquet", "default")
    return Reading(found, _checked(Reading(found, said_by=said_by), path, read_options, where), said_by)


def _said(read: Reading, path) -> str:
    """What gave a path its format, as the end of a sentence."""
    if read.said_by == "format":
        return "the format its entry gives"
    if read.said_by == "ending":
        return f"the format its ending, {ending_of(Path(str(path)).name)}, says"
    return "the format of a path whose ending names none"


def _checked(read: Reading, path, options, where: str) -> dict:
    """A format's ``read_options``, each one it takes and of its type."""
    if options is None:
        return {}
    if not isinstance(options, Mapping):
        raise ValueError(
            f'{where}: read_options must be a table of the reader\'s options, e.g. read_options = {{ separator = ";" }}.'
        )
    taken = READ_OPTIONS[read.format]
    if options and not taken:
        raise ValueError(
            f"{where}: read_options are for a CSV or JSON lines file, and this one is read as "
            f"{NAMES[read.format]} ({_said(read, path)}), which keeps its own schema and takes none. "
            f'If it is CSV or JSON lines, say so: format = "csv" or "jsonl".'
        )
    for name, value in options.items():
        if name not in taken:
            known = _OTHER_NAMES.get(name)
            called = f" Polars calls it {known!r}." if known in taken else ""
            why = f" {_NOT_ALIKE[name]}" if name in _NOT_ALIKE and read.format == "csv" else ""
            raise ValueError(
                f"{where}: read_options has {name!r}, which is not one ChartBook passes to a reader.{called}{why} "
                f"It gives the same options to polars and to DuckDB, and for a {NAMES[read.format]} "
                f"file they are: {', '.join(taken)}."
            )
        if not _valid(name, value):
            must, example = _OPTIONS[name]
            raise ValueError(f"{where}: read_options.{name} must be {must}, e.g. {name} = {example}.")
        if name == "schema_overrides":
            for column, type_name in value.items():
                if _type(type_name) is None:
                    raise ValueError(
                        f"{where}: read_options.schema_overrides gives {column!r} the type "
                        f"{type_name!r}, which is not one ChartBook knows. The types are: "
                        f"{', '.join(TYPES)}."
                    )
    if read.format == "csv" and "quote_char" in options:
        separator = options.get("separator") or ("\t" if _tab_separated(str(path)) else ",")
        if options["quote_char"] == separator:
            raise ValueError(
                f"{where}: read_options.quote_char is {separator!r}, the separator too, so no field "
                f"could be told from the next: polars reads no rows and DuckDB refuses it. Give each its "
                f'own character, e.g. quote_char = \'"\'.'
            )
    return dict(options)


def _valid(name: str, value) -> bool:
    """Whether a value is of the type its option takes."""
    if name in ("separator", "quote_char"):
        return isinstance(value, str) and len(value) == 1
    if name in ("has_header", "decimal_comma"):
        return isinstance(value, bool)
    if name in ("skip_lines", "infer_schema_length"):
        least = 1 if name == "infer_schema_length" else 0
        return isinstance(value, int) and not isinstance(value, bool) and value >= least
    if name == "null_values":
        return isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value))
    if name == "schema_overrides":
        return isinstance(value, Mapping) and all(isinstance(v, str) for v in value.values())
    return False


def _type(name: str) -> Optional[str]:
    """A type's name as :data:`TYPES` has it, whatever its capitals; None for one it lacks."""
    return next((known for known in TYPES if known.lower() == str(name).lower()), None)


def check_entry(entry: Mapping, where: str) -> None:
    """Refuse a dataframe's ``format`` or ``read_options`` that cannot be read, before anything reads them.

    They go with a ``path``: a table or a query in a source is read by its
    engine. The format is the entry's, else its path's ending's, as
    :func:`reading` has it.

    :param entry: The ``[dataframes.<name>]`` table.
    :param where: The entry, for the message.
    :raises ValueError: Saying what is wrong and what to write.
    """
    given = [key for key in ("format", "read_options") if key in entry]
    if not given:
        return
    if "table" in entry or "query" in entry:
        kind = "table" if "table" in entry else "query"
        raise ValueError(
            f"{where} has {' and '.join(given)}, and is a {kind} in a source. They are for a "
            f"file; a source's engine reads its own tables."
        )
    reading(entry.get("path") or "", entry.get("format"), entry.get("read_options"), where)


def declared(entry) -> dict:
    """An entry's ``format`` and ``read_options``, as it gives them: what a record of its location keeps.

    A pipeline that reads another's pin has none of the owner's manifest to
    look in, and reads the bytes as their owner said to.
    """
    if not isinstance(entry, Mapping):
        return {}
    return {key: entry[key] for key in ("format", "read_options") if key in entry}


def kept(location) -> dict:
    """How a pin is read, from its record's location: what :func:`declared` kept, else what its path's ending says.

    The store holds a folder under a name of its own, with no ending, so a
    folder declared as ``prices.csv`` is read as CSV by the ending of the
    path its record keeps.
    """
    said = declared(location)
    if "format" not in said and isinstance(location, Mapping):
        named = format_of_name(Path(str(location.get("path") or "")).name)
        if named and named != "parquet":
            said["format"] = named
    return said


def reading_of(location, where: Optional[str] = None) -> Reading:
    """How a file location is read (:class:`chartbook.resolve.FileLocation`)."""
    return reading(location.path, getattr(location, "format", None), getattr(location, "read_options", None), where)


# --- What a read opens ----------------------------------------------------


def _visible(parts) -> bool:
    """Whether a file in a folder is one a read takes: not one named as an engine passes over, ``.`` or ``_``."""
    return not any(part.startswith((".", "_")) for part in parts)


#: What a folder holds beside its data that is plainly not a table: a file
#: with one of these endings, or named one of these (``README.txt``, ``schema.json``).
_DOCUMENTS = (".md", ".rst", ".html", ".htm", ".pdf", ".log", ".crc", ".yaml", ".yml", ".toml", ".xml")
_DOCUMENT_NAMES = ("readme", "license", "licence", "notice", "changelog", "manifest", "schema")


def _a_document(name: str) -> bool:
    """Whether a file of a folder is plainly not one of its tables, by its name."""
    last = name.rsplit("/", 1)[-1].lower()
    return last.endswith(_DOCUMENTS) or last.split(".", 1)[0] in _DOCUMENT_NAMES


def _chosen(read: Reading, names: list[str]) -> list[str]:
    """The files of a folder, by their path in it, that a read of its format takes.

    Those its format's endings name. When there are none and the entry
    names the format itself, those with the ending most of its other files
    have, none plainly not a table: a folder of ``.dat`` or ``.json`` files
    is read as CSV or JSON lines when its entry says so, and the
    ``README.txt`` or ``schema.json`` beside them is passed over.
    """
    visible = [name for name in names if _visible(name.split("/"))]
    chosen = [name for name in visible if name.lower().endswith(ENDINGS[read.format])]
    if chosen or read.said_by != "format":
        return chosen
    candidates = [name for name in visible if format_of_name(name) is None and not _a_document(name)]
    endings = [Path(name).suffix.lower() for name in candidates]
    most = max((endings.count(ending) for ending in endings), default=0)
    return [name for name, ending in zip(candidates, endings) if endings.count(ending) == most]


def _sources(path: Path, read: Reading, files=(), listed=(), inside=None) -> tuple:
    """What the reader opens, and the folder it is in when it is a folder's.

    A file or a glob is opened as it is. A folder pinned from another
    pipeline is read as the files its record lists, *listed* (for parquet,
    the ones :func:`chartbook.resolve._held` found to be tables, *files*); a
    folder here, as the files in it of its format. A folder of parquet that
    holds nothing else is handed to polars whole, as it always was. A path
    that is there is itself, whatever it holds (``run [1]``, ``a*.csv``): a
    file whose name a glob would read otherwise is a list of one, which no
    reader takes for a pattern; only a path that is not there is a glob.

    :param inside: For an asset read from the store, where each of its
        files is, by its path inside the asset
        (:class:`chartbook.resolve.FileLocation`): the files may sit in
        several snapshots' folders, and none need be under *path*.
    :returns: The path, or the files, as text; and the folder, or None.
    :raises UnreadableTableError: For a folder with no file of its format.
    """
    path = Path(path)
    is_folder = path.is_dir()
    alone = [str(path)] if is_glob_pattern(str(path)) and path.is_file() else str(path)
    if read.format == "parquet":
        if files:
            return [str(file) for file in files], path
        if listed:
            raise UnreadableTableError(path, read.format, _nothing(path, listed, read, pinned=True))
        if is_folder:
            from chartbook.utils import directory_tables

            found = directory_tables(path)
            if not found:
                raise UnreadableTableError(path, read.format, _nothing(path, _names(path), read))
            # Not when a key has a value polars takes for no key, `tag=a*` (_hive)
            if _whole(path, found) and not is_glob_pattern(str(path)) and not _valued_with(found, path, "*"):
                return str(path), path
            return [str(file) for file in found], path
        return alone, None
    if listed:
        from chartbook.store import on_disk, plain_parts

        plain = {relative: plain_parts(relative) for relative in listed}
        chosen = _chosen(read, sorted(relative for relative, parts in plain.items() if parts))
        if not chosen:
            raise UnreadableTableError(path, read.format, _nothing(path, listed, read, pinned=True))
        if inside:
            return [str(inside[relative]) for relative in chosen], path
        return [str(on_disk(path, plain[relative])) for relative in chosen], path
    if is_folder:
        names = _names(path)
        chosen = _chosen(read, names)
        if not chosen:
            raise UnreadableTableError(path, read.format, _nothing(path, names, read))
        return [str(path.joinpath(*name.split("/"))) for name in chosen], path
    return alone, None


def _whole(folder: Path, tables: list) -> bool:
    """Whether polars, handed a folder, opens just its tables: it holds nothing else, and they share an ending."""
    every = [Path(root, name) for root, _, names in os.walk(folder) for name in names]
    return len(every) == len(tables) and len({file.suffix for file in every}) == 1


def _names(folder: Path) -> list[str]:
    """The files of a folder a read may take, by their path in it with ``/``, in order."""
    from chartbook import hashing

    relative = (file.relative_to(folder) for file in hashing.directory_files(folder))
    return sorted(part.as_posix() for part in relative if _visible(part.parts))


def _nothing(path: Path, names, read: Reading, pinned: bool = False) -> str:
    """Why a folder has nothing to read in its format, and what to say if its files are of another."""
    others = sorted({format_of_name(name) for name in names} - {None, read.format})
    hint = ""
    if others:
        kinds = " and ".join(NAMES[fmt] for fmt in others)
        keys = " or ".join('format = "' + fmt + '"' for fmt in others)
        hint = f" It holds {kinds} files: if they are the table, its entry in [dataframes] says so with {keys}."
    if pinned and read.format == "parquet":
        from chartbook.resolve import FileLocation, nothing_to_read

        return (nothing_to_read(FileLocation(path, (), listed=tuple(names))) or "") + hint
    unless = ", and a folder is read as parquet unless its entry's format says otherwise" if read.said_by == "default" else ""
    return f"The folder {path.name!r} holds no {NAMES[read.format]} file{unless}.{hint}"


def _pattern(sources: str) -> str:
    """A glob as a reader that globs takes it: the folders it is in that are there under their own names (``Research [2026]/``) escaped."""
    from chartbook import hashing

    return hashing.split_glob(sources)[1]


def _files(sources) -> list[str]:
    """The files a glob matches, in order; a list or a file as they are."""
    if isinstance(sources, list):
        return sources
    if is_glob_pattern(sources):
        return sorted(match for match in glob.glob(_pattern(sources), recursive=True) if os.path.isfile(match))
    return [sources]


def _matches_any(pattern: str) -> bool:
    """Whether a glob matches a file: the first one found says so, with no walk of the rest."""
    return any(os.path.isfile(match) for match in glob.iglob(_pattern(pattern), recursive=True))


def _scan_files(scan, files: list[str], **options):
    """A polars scan of files, each itself: told not to take them for globs where it can be, and each escaped where it cannot."""
    import inspect

    if "glob" in inspect.signature(scan).parameters:
        return scan(files, glob=False, **options)
    return scan([_escaped(file) for file in files], **options)


def _escaped(file: str) -> str:
    """A file's path as a reader that globs every path it is given reads it as itself: ``a[1].parquet`` is not ``a1.parquet``."""
    return glob.escape(file) if is_glob_pattern(file) else file


def files_of(path: Union[str, Path], read: Reading, files=(), listed=(), inside=None) -> list[Path]:
    """The files a read of a path opens: the file, the glob's matches, or a folder's files of its format.

    Empty when there are none yet: nothing built, or a folder with no file
    of its format.
    """
    try:
        sources, folder = _sources(Path(path), read, files, listed, inside)
    except UnreadableTableError:
        return []
    if isinstance(sources, str) and folder is not None:
        from chartbook.utils import directory_tables

        return directory_tables(folder)
    return [Path(file) for file in _files(sources) if os.path.isfile(file)]


# --- Reading ----------------------------------------------------------------


#: The column a read of a folder's files names each row's file in, for a moment.
_FILE = "__chartbook_file__"
#: How a file's rows find its keys: by its path. On Windows, DuckDB before 2.0 gives the path of a file it was
#: named with an escape (:func:`_listed`) with ``\``, and its rows, matched to no keys, would be left out
_BY_FILE = f"on replace(chartbook_files.{_FILE}, '\\', '/') = chartbook_keys.{_FILE}" if os.name == "nt" else f"using ({_FILE})"


def _as_compared(path: str) -> str:
    """A file's path as :func:`_by_file` compares it with the one polars names a row's file by.

    On Windows polars writes it with ``/``, and the disk tells no letter
    case apart; elsewhere it is the path as given.
    """
    return path.replace("\\", "/").lower() if os.name == "nt" else path


def _file_compared() -> pl.Expr:
    """The file polars names a row's, as :func:`_as_compared` writes a path."""
    named = pl.col(_FILE)
    return named.str.replace_all("\\", "/", literal=True).str.to_lowercase() if os.name == "nt" else named


def _above(folder: Path) -> bool:
    """Whether a ``key=value`` part is in a folder's own path, above what is read of it."""
    return any("=" in part and not part.startswith("=") for part in Path(folder).parts)


def _by_location(inside) -> dict:
    """Each file's path inside its asset, by the file, from where the store says each is (:func:`_sources`); empty when the files are read under a folder."""
    return {str(location): relative for relative, location in (inside or {}).items()}


def _kept_apart(sources, inside) -> list:
    """The store's files as ``(where it is, its path inside the asset)``, when where they are does not say their keys; else empty.

    A store may keep each file once, by its bytes (a bucket does, and a
    store that ChartBook 0.5 laid out): a partition's file can then sit at
    another partition's path, of the same bytes (polars drops the key's
    column when it writes, so two partitions can be one file), and an S3
    store's copy here is named by its hash. A reader that takes a Hive key
    from where a file is would then take the wrong one, or none, and would
    read a file two partitions share once. Each pair is one file a read
    opens (*sources*), once for every path inside the asset it is.
    """
    if not inside or not isinstance(sources, list):
        return []
    from chartbook.resolve import NOT_TABLES

    opened = set(sources)
    pairs = [
        (str(location), relative)
        for relative, location in sorted(inside.items())
        if str(location) in opened
        and _visible(relative.split("/"))
        and not relative.lower().endswith(NOT_TABLES)
    ]
    whole = len({location for location, _ in pairs}) == len(pairs) and all(
        Path(location).parts[-len(Path(relative).parts):] == Path(relative).parts for location, relative in pairs
    )
    return [] if whole else pairs


def _coerced_key_values(kind, values: list, written: list[str], target) -> list:
    """A Hive key's values cast to the file's own column type *target*, preserving written text for strings and categories and avoiding Polars Utf8->Boolean/Time/Datetime(tz) pitfalls."""
    from urllib.parse import unquote

    if target == kind:
        return list(values)
    text = [None if value == "__HIVE_DEFAULT_PARTITION__" else unquote(value) for value in written]
    if target == pl.String:
        return text
    if isinstance(target, (pl.Categorical, pl.Enum)):
        return pl.Series(text, dtype=pl.String).cast(target, strict=False).to_list()
    if target == pl.Boolean:
        if kind != pl.String:
            return pl.Series(values, dtype=kind).cast(pl.Boolean, strict=False).to_list()
        # The same words a JSON lines cast takes (:data:`_BOOLEANS`), whatever their capitals.
        # "yes" and "t" are true. A word that is not one of them is null, and is not false.
        return [None if item is None else _BOOLEANS.get(item.strip().lower()) for item in text]
    if target == pl.Time:
        if kind != pl.String:
            return pl.Series(values, dtype=kind).cast(pl.Time, strict=False).to_list()
        return pl.Series(text, dtype=pl.String).str.to_time(strict=False).to_list()
    if target == pl.Date:
        if isinstance(kind, (pl.Date, pl.Datetime)):
            return pl.Series(values, dtype=kind).cast(pl.Date, strict=False).to_list()
        return pl.Series(text, dtype=pl.String).str.to_date(strict=False).to_list()
    if isinstance(target, pl.Datetime):
        if isinstance(kind, pl.Date):
            return pl.Series(values, dtype=kind).cast(target, strict=False).to_list()
        if isinstance(kind, pl.Datetime):
            s = pl.Series(values, dtype=kind)
            if kind.time_zone and not target.time_zone:
                s = s.dt.replace_time_zone(None)
            elif not kind.time_zone and target.time_zone:
                s = s.dt.replace_time_zone(target.time_zone)
            elif kind.time_zone and target.time_zone and kind.time_zone != target.time_zone:
                s = s.dt.convert_time_zone(target.time_zone)
            return s.cast(target, strict=False).to_list()
        return pl.Series(text, dtype=pl.String).str.to_datetime(
            time_unit=target.time_unit, time_zone=target.time_zone, strict=False,
        ).to_list()
    try:
        series = pl.Series(values, dtype=kind).cast(target, strict=False)
        if series.null_count() <= sum(item is None for item in values):
            return series.to_list()
    except pl.exceptions.PolarsError:
        pass
    return pl.Series(text, dtype=pl.String).cast(target, strict=False).to_list()


def _keys_of_pairs(pairs: list, own: Optional[Mapping] = None) -> dict:
    """The Hive keys of files kept apart (:func:`_kept_apart`), each pair's from its path inside the asset: ``{key: (type, [value of each pair])}``.

    A key that is a column of the files too (*own*, the first file's
    schema) is of the column's type, as in polars' Hive read: its value as
    written, cast to it.
    """
    relatives = [relative for _, relative in pairs]
    keys = _partitions(relatives, Path("."), {relative: relative for relative in relatives}, own=own)
    return {
        key: (kind, [values[relative] for relative in relatives])
        for key, (kind, values) in keys.items()
    }


def _joined_to_keys(scan, pairs: list):
    """Files kept apart (:func:`_kept_apart`) read each once with no keys, and joined to each pair's keys.

    A file two partitions share gives its rows to each, with each one's
    keys; a key's value is in place of a file's own column of its name, and
    after the file's columns otherwise, as in polars' Hive read.
    """
    import inspect

    files = list(dict.fromkeys(location for location, _ in pairs))
    first = _scan_files(scan, files[:1], hive_partitioning=False).collect_schema()
    keys = _keys_of_pairs(pairs, first)
    given = {}
    takes = inspect.signature(scan).parameters
    if keys and "schema" in takes:
        given["schema"] = {**first, **{key: kind for key, (kind, _) in keys.items() if key not in first}}
        if "missing_columns" in takes:
            given["missing_columns"] = "insert"
    frame = _scan_files(scan, files, hive_partitioning=False, include_file_paths=_FILE, **given)
    # Each pair by its file as polars names it: as given, or as escaped where it could not be told not to glob it
    rows = [(compared, i) for i, (location, _) in enumerate(pairs) for compared in {_as_compared(location), _as_compared(_escaped(location))}]
    held = {f"__chartbook_key_{n}": (key, kind, values) for n, (key, (kind, values)) in enumerate(keys.items())}
    table = pl.LazyFrame(
        {_FILE: [compared for compared, _ in rows], **{name: [values[i] for _, i in rows] for name, (_, _, values) in held.items()}},
        schema={_FILE: pl.String, **{name: kind for name, (_, kind, _) in held.items()}},
    )
    # Pair by pair, and each one's rows as its file has them: the order the files are read in where none is shared
    joined = frame.with_columns(_file_compared().alias(_FILE)).join(table, on=_FILE, how="inner", maintain_order="right_left")
    return joined.with_columns(_this_column(name).alias(key) for name, (key, _, _) in held.items()).drop([_FILE, *held])


def _below(file, folder: Path, by_file: Optional[dict] = None) -> Path:
    """The folders a file is under inside what is read: ``year=2024`` of ``year=2024/a.parquet``.

    By the file's path inside its asset when the store says it (*by_file*),
    since its files may sit in several folders; else under *folder*.
    """
    relative = by_file.get(str(file)) if by_file else None
    if relative is not None:
        return Path(relative).parent
    return Path(file).relative_to(folder).parent


def _keys_above(files, folder: Path, by_file: Optional[dict] = None) -> bool:
    """Whether a ``key=value`` part is in the path above what is read: the folder's own, or, for files the store keeps, above each file's path inside the asset."""
    if not by_file:
        return _above(folder)
    bases = set()
    for file in files:
        relative = by_file.get(str(file))
        if relative is None:
            return True  # not where the store said: read with no keys, which is safe
        bases.add(Path(file).parents[len(Path(relative).parts) - 1])
    return any(_above(base) for base in bases)


def _keys_of(parent: Path) -> list:
    """The Hive keys a path below a folder names, each with its value as written: ``[("year", "2024")]``.

    A key is a part with one ``=`` (``a=b=c`` is none), as polars takes one;
    and one with a ``*`` in its value too, which polars passes over
    (:func:`_partitions`).
    """
    return [tuple(part.split("=")) for part in Path(parent).parts if part.count("=") == 1 and not part.startswith("=")]


def _valued_with(files, folder: Path, characters: str, by_file: Optional[dict] = None) -> bool:
    """Whether a key below a folder has one of *characters* in a value: ``tag=a*``, ``tag=q?``."""
    # Of the files with one in their path at all, which most folders have none of
    odd = [file for file in files if any(character in str(file) for character in characters)]
    parents = {_below(file, folder, by_file) for file in odd}
    return any(character in value for parent in parents for _, value in _keys_of(parent) for character in characters)


def _agreed(files: list[str], folder: Path, by_file: Optional[dict] = None) -> tuple:
    """The Hive keys every file of a folder names, and where each file sits.

    The keys are those the first file's path names, in that order. Folders
    that name different keys (``a=1/b=x/`` beside ``a=2/``), or the same key
    twice, have none, as polars reads none of them.

    :returns: ``(keys, {file: its folders}, {folders: [(key, value as written)]})``;
        three empties when there is no key.
    """
    if not files:
        return [], {}, {}
    relative = {file: _below(file, folder, by_file) for file in files}
    named = {parent: _keys_of(parent) for parent in set(relative.values())}
    keys = [key for key, _ in named[relative[files[0]]]]
    if not keys or len(set(keys)) < len(keys) or any(sorted(key for key, _ in each) != sorted(keys) for each in named.values()):
        return [], {}, {}
    return keys, relative, named


def _key_names(files: list[str], folder: Path, by_file: Optional[dict] = None) -> list:
    """The Hive key names of a folder's files (:func:`_agreed`); none when the files do not share them."""
    return _agreed(files, folder, by_file)[0]


def _partitions(files: list[str], folder: Path, by_file: Optional[dict] = None, own: Optional[Mapping] = None) -> dict:
    """The Hive keys of a folder's files, from the folders below it and none above: ``year`` of ``year=2024/a.parquet``.

    The keys are those every folder below names, once each, in the order
    the first file's path names them. Folders that name different keys
    (``a=1/b=x/`` beside ``a=2/``) have none, as polars reads none of them.

    Each key's type and values are polars' own, asked and not imitated: a
    file of one row is written for each value of the key in a scratch
    folder, under ``key=value/``, and polars reads that folder as it reads
    one it is handed (``007`` is 7, ``k=`` null, a time with an offset in
    UTC, a number past Int64 an Int128). That is one file a value, and not
    one a folder: twenty years of months are 32 files, not 240.
    A key polars takes for no key, a value with a ``*``, is text, and its
    column is kept. So is a key of times of day (``k=10:00:00/``,
    ``k=10:00/``), under every polars: polars up to 2.1 took one for a
    type it then could not make, and polars 2.2 reads it as a time
    (:func:`_key_values`).

    :param by_file: Each file's path inside its asset, for files the store
        keeps in several folders (:func:`_by_location`).
    :param own: Optional schema mapping of the files' own columns; when a
        key is also in *own*, its type and values are coerced to ``own[key]``.
    :returns: ``{key: (polars type, {file: value})}``; empty when there is no key.
    :raises RuntimeError: If no scratch file can be written (:func:`_scratch`).
    """
    keys, relative, named = _agreed(files, folder, by_file)
    if not keys:
        return {}
    with _scratch() as scratch:
        read = {
            key: _key_values(key, sorted({dict(each)[key] for each in named.values()}), Path(scratch) / str(i))
            for i, key in enumerate(keys)
        }
    found = {}
    for key, (kind, values) in read.items():
        if own is not None and key in own and own[key] != kind:
            written = list(values.keys())
            coerced = _coerced_key_values(kind, [values[w] for w in written], written, own[key])
            values = dict(zip(written, coerced))
            kind = own[key]
        found[key] = (kind, {file: values[dict(named[parent])[key]] for file, parent in relative.items()})
    return found


def _key_values(key: str, values: list[str], scratch: Path) -> tuple:
    """A Hive key's type, and what each of its values as written is, as polars reads them (:func:`_partitions`).

    But for times of day, which are text whatever polars makes of them.
    Polars up to 2.1 failed on such a key, and ChartBook read it as text;
    polars 2.2 reads it as a time. A table's rows are hashed as they are
    read (:mod:`chartbook.rowhash`), and a time is no text there: left to
    polars, the same folder would have one rows hash on one machine and
    another on the next, by the polars each has, and a pin's rows made on
    one would be met by no build on the other. So the type such a key had
    when rows were first hashed is the one it keeps.
    """
    import errno
    from urllib.parse import unquote

    def as_text() -> tuple:
        # Text, as polars reads a key's value it is told is text: unescaped, and Hive's null
        return pl.String, {value: None if value == "__HIVE_DEFAULT_PARTITION__" else unquote(value) for value in values}

    bad_chars = set('<>:"|?*') if os.name == "nt" else {"*"}
    for value in values:
        part = f"{key}={value}"
        if any(ch in bad_chars for ch in part) or len(part.encode("utf-8")) > 255:
            return as_text()
    for i, value in enumerate(values):
        # A folder each, so that two values are not one folder on a disk that ignores case
        try:
            _written(pl.DataFrame({_FILE: [value]}), scratch / str(i) / f"{key}={value}" / "part.parquet")
        except RuntimeError as error:
            cause = error.__cause__
            if isinstance(cause, OSError) and (
                cause.errno in (errno.EINVAL, errno.ENAMETOOLONG)
                or getattr(cause, "winerror", None) in (123, 206)
            ):
                return as_text()
            raise
    try:
        read = pl.scan_parquet(scratch, hive_partitioning=True).collect()
    except _read_errors():
        read = None
    if read is not None and key in read.columns and read.height == len(values) and read.schema[key] != pl.Time:
        return read.schema[key], dict(zip(read[_FILE], read[key]))
    return as_text()


def _a_key_is_a_time(schema, files, folder: Path, by_file: Optional[dict] = None) -> bool:
    """Whether polars' own Hive read of a folder's files gives one of the folder's keys as a time of day: *schema* is that read's, and *files* gives the files where a key has to be told from a file's column.

    Such a key is text (:func:`_key_values`), and polars' own read cannot
    be told so for one key alone: the folder is then read with its keys
    put on by each row's file (:func:`_by_file`), as it was when polars
    failed on such a key.
    """
    if not any(kind == pl.Time for kind in schema.values()):
        return False  # nearly every folder: no file is listed for it
    return any(schema.get(key) == pl.Time for key in _key_names(files() if callable(files) else files, folder, by_file))


#: How a folder's keys are read, said when they cannot be (:func:`_scratch`).
_SCRATCH ="A folder's Hive keys are read from a few small files written to a temporary folder"


def _scratch():
    """A scratch folder in the system's temporary folder, removed after: never one in the current folder.

    Python falls back to the current folder, a project's, when it finds no
    other it can write to; nothing is written there.

    :raises RuntimeError: If there is no temporary folder to write to.
    """
    import tempfile

    try:
        where = tempfile.gettempdir()
        # The current folder is Python's last resort, after the ones it is told of and the system's
        candidates = getattr(tempfile, "_candidate_tempdir_list", None)
        told = [os.path.realpath(folder) for folder in (candidates()[:-1] if candidates is not None else ())]
        if os.path.realpath(where) == os.path.realpath(os.getcwd()) and os.path.realpath(where) not in told:
            raise FileNotFoundError(where)
        return tempfile.TemporaryDirectory(dir=where, prefix="chartbook-keys-")
    except FileNotFoundError as error:
        raise RuntimeError(
            f"{_SCRATCH}, and there is none Python can write to. ChartBook writes none in the current folder. "
            f"Set TMPDIR to a folder that can be written to."
        ) from error
    except OSError as error:
        raise _not_written(error) from error


def _written(frame: pl.DataFrame, path: Path) -> None:
    """A scratch file written, or an error that says the temporary folder is why not."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(path)
    except (OSError, pl.exceptions.PolarsError) as error:
        raise _not_written(error) from error


def _not_written(error: BaseException) -> RuntimeError:
    """What to say of a scratch file that could not be written: the temporary folder is full or cannot be written to."""
    reason = getattr(error, "strerror", None) or _reason(error)
    return RuntimeError(
        f"{_SCRATCH}, and they could not be written there: {reason}. Free some space in it, or set TMPDIR "
        f"to a folder that can be written to."
    )


def _hive(scan, files: list[str], folder: Path, by_file: Optional[dict] = None):
    """A scan of a folder's files with its Hive keys as columns: those below the folder, and none above it.

    With no ``key=value`` in the folder's own path, which is every folder of
    a store and most others, polars is handed the files with its Hive read,
    as it always was, and keeps its partition pruning: a filter on a key
    opens only the files it names. With one above it, polars would take
    that key for a column too, in place of a file's own column of its name,
    and fail on one above and below it; so the files are read with no keys,
    and the keys below (:func:`_partitions`) are put on by each row's file,
    after the file's columns and in place of one of a key's name, as
    polars' own read puts them. A filter on them then opens every file,
    which is the price of a ``key=value`` above a folder; and of a folder
    polars' own Hive read fails on, passes a key of over (``tag=a*``), or
    reads a key of as a time of day, which is text (:func:`_by_file`).
    """
    if not _keys_above(files, folder, by_file) and not _valued_with(files, folder, "*", by_file):
        frame = _scan_files(scan, files, hive_partitioning=True)
        try:
            if not _a_key_is_a_time(frame.collect_schema(), files, folder, by_file):
                return frame
        except _read_errors():
            pass
    return _by_file(scan, files, folder, by_file)


def _by_file(scan, files: list[str], folder: Path, by_file: Optional[dict] = None):
    """A folder's files read with no keys, and the keys below it put on by each row's file (:func:`_hive`).

    Also for a folder polars' Hive read fails on, as it does when a key is
    a file's column too with values a glob would read (``tag=[draft]`` and
    ``tag=a*``, as polars itself writes them with ``partition_by``), or a
    key's values are times of day, which polars up to 2.1 fails on and
    polars 2.2 reads as times, and which are text (:func:`_key_values`).
    """
    import inspect

    takes = inspect.signature(scan).parameters
    # Asked of every format: a key that is a file's column too is of the column's type, `007` of a text column that
    first = _scan_files(scan, files[:1], hive_partitioning=False).collect_schema() if files else None
    keys = _partitions(files, folder, by_file, own=first)
    if not keys:
        return _scan_files(scan, files, hive_partitioning=False)
    given = {}
    if first is not None and "schema" in takes:
        # A file's own column of a key's name is the key's, so one file may
        # have it and another not, as in polars' own Hive read: each is in
        # the schema, and is never read
        given["schema"] = {**first, **{key: kind for key, (kind, _) in keys.items() if key not in first}}
        if "missing_columns" in takes:
            # Which polars 1 looks for in every file, read or not: a column a file has not is nulls
            given["missing_columns"] = "insert"
    frame = _scan_files(scan, files, hive_partitioning=False, include_file_paths=_FILE, **given)
    put = []
    for key, (kind, values) in keys.items():
        # By the path as given, and as escaped where polars could not be told not to glob it
        paths = {_as_compared(path): value for path, value in [*values.items(), *((_escaped(file), value) for file, value in values.items())]}
        # The values of the key's own type: a dict of them is of the type of its first, and an Int128 is no Int64
        old, new = pl.Series(list(paths), dtype=pl.String), pl.Series(list(paths.values()), dtype=kind)
        put.append(_file_compared().replace_strict(old, new, default=None, return_dtype=kind).alias(key))
    # In place of a file's own column of a key's name, and after its columns otherwise
    return frame.with_columns(put).drop(_FILE)


def _csv_options(read: Reading, sources) -> dict:
    """The ``read_options`` of a CSV file as polars takes them, with a sample as DuckDB's and a TSV split on tabs."""
    options = dict(read.options)
    if "schema_overrides" in options:
        options["schema_overrides"] = _overrides(read)
    if "separator" not in options and _tab_separated(sources):
        options["separator"] = "\t"
    options.setdefault("infer_schema_length", SAMPLE_ROWS)
    if isinstance(sources, list):
        options["glob"] = False  # files, each itself
    return options


def _overrides(read: Reading) -> dict:
    """``schema_overrides`` as polars' own types."""
    return {column: getattr(pl, _type(name)) for column, name in (read.options.get("schema_overrides") or {}).items()}


def _named(sources, by_file: Optional[dict]):
    """The names the files are read by, for what a name tells (a TSV's tab): each file's path inside its asset when the store keeps it under another name (a bucket's cache keeps a file under its hash), else the files themselves."""
    if not by_file:
        return sources
    if isinstance(sources, list):
        return [by_file.get(str(source), source) for source in sources]
    return by_file.get(str(sources), sources)


def _tab_separated(sources) -> bool:
    """Whether every file a CSV read opens is named as a TSV is."""
    names = [sources] if isinstance(sources, str) else list(sources)
    return bool(names) and all(str(name).lower().endswith(_TAB_ENDINGS) for name in names)


def _scan(read: Reading, sources, folder: Optional[Path], by_file: Optional[dict] = None):
    """The polars scan of a format's files, unchecked; a JSON lines file's columns not given their types yet."""
    # A list is files, each itself, which polars is told not to take for a
    # glob (_scan_files): `tag=[draft]/` and `a[1].parquet` are no patterns
    if read.format == "parquet":
        if isinstance(sources, list) and folder is not None:
            return _hive(pl.scan_parquet, sources, folder, by_file)
        if isinstance(sources, list):
            # A file whose name a glob would read: itself, and a key=value above it is no column
            return _scan_files(pl.scan_parquet, sources, hive_partitioning=False)
        if isinstance(sources, str) and is_glob_pattern(sources) and not os.path.exists(sources):
            # Keys below the glob's own root, and none above it, as a folder's are
            matched = _files(sources)
            if matched:
                from chartbook import hashing

                return _hive(pl.scan_parquet, matched, hashing.split_glob(sources)[0])
        if folder is not None:
            # A folder handed whole: polars' keys start below it
            from chartbook.utils import directory_tables

            frame = pl.scan_parquet(sources, hive_partitioning=True)
            tables = lambda: [str(file) for file in directory_tables(folder)]  # noqa: E731 - listed only where they are asked for
            try:
                # A key of times of day is text, which polars' own read of the folder does not give (_hive)
                if not _a_key_is_a_time(frame.collect_schema(), tables, folder):
                    return frame
            except _read_errors():
                pass
            return _by_file(pl.scan_parquet, tables(), folder)
        # A file. Its path gives no Hive column: DuckDB's default would take a key=value above it.
        return pl.scan_parquet(sources, hive_partitioning=False)
    if read.format == "ipc":
        # A glob's or a folder's keys, below it, as DuckDB is given them
        # (arrow_dataset); a file's path gives none
        if isinstance(sources, str) and is_glob_pattern(sources):
            from chartbook import hashing

            return _hive(pl.scan_ipc, _files(sources), hashing.split_glob(sources)[0])
        if isinstance(sources, list) and folder is not None:
            return _hive(pl.scan_ipc, sources, folder, by_file)
        if isinstance(sources, list):
            return _scan_files(pl.scan_ipc, sources, hive_partitioning=False)
        return pl.scan_ipc(sources, hive_partitioning=False)
    if read.format == "csv":
        frame, (polars_names, names) = _csv(read, sources, _named(sources, by_file))
        return frame.rename(dict(zip(polars_names, names))) if polars_names != names else frame
    # Each file's types inferred from its own lines, and the files read as
    # one under all of their columns, as DuckDB's union_by_name reads them:
    # polars infers a glob's from its first file alone, and a field the
    # later files bring would be lost. Polars' JSON reader takes every path
    # for a glob, so a listed file's is escaped
    length = read.options.get("infer_schema_length", SAMPLE_ROWS)
    files = [_escaped(file) for file in _files(sources)] if isinstance(sources, list) or is_glob_pattern(sources) else [sources]
    if len(files) == 1:
        return _in_the_files_order(pl.scan_ndjson(files[0], infer_schema_length=length), files, length)
    schemas = [pl.scan_ndjson(file, infer_schema_length=length).collect_schema() for file in files]
    merged = pl.concat([pl.DataFrame(schema=schema) for schema in schemas], how="diagonal_relaxed").schema
    return _in_the_files_order(pl.scan_ndjson(files, schema=merged), files, length)


#: How many fields of a JSON object polars keeps in the order they are written in
_KEPT_IN_ORDER = 32


def _in_the_files_order(frame, files: list, length: int):
    """A scan of JSON lines files with its columns in the order the files first name them.

    With more than :data:`_KEPT_IN_ORDER` of them polars gives them in an order of its own, another in each process:
    the index then said at every run that the columns had changed.
    """
    import gzip

    from chartbook import jsonfile

    names = frame.collect_schema().names()
    if len(names) <= _KEPT_IN_ORDER:
        return frame
    left, order = set(names), []
    for file in files:
        file = file if os.path.exists(file) else glob.glob(file)[0]  # one written as a pattern of itself (_escaped)
        with open(file, "rb") as begun:
            zipped = begun.read(2) == b"\x1f\x8b"
        with (gzip.open if zipped else open)(file, "rb") as lines:
            for _, line in zip(range(length), lines):
                if not left:
                    break
                for name in jsonfile.loads(line) if line.strip() else ():
                    if name in left:
                        left.remove(name)
                        order.append(name)
    return frame.select([_this_column(name) for name in [*order, *sorted(left)]])


def _has_semicolons(sources, options: dict) -> bool:
    """Whether a CSV that reads as one column has several by its semicolons, in its rows as in its header.

    A column of comments may be named ``Comment; free text``, quoted or not,
    and its rows then have nothing after a semicolon.
    """
    try:
        rows = pl.scan_csv(sources, **{**options, "separator": ";", "infer_schema_length": 0}).head(20).collect()
    except Exception:  # noqa: BLE001 - it does not read that way: so its columns are not separated so
        return False
    return rows.width > 1 and rows.height > 0 and any(rows[name].null_count() < rows.height for name in rows.columns[1:])


def _csv(read: Reading, sources, named=None) -> tuple:
    """A CSV file's scan, and its columns' names: as polars gives them, and as both engines are to give them.

    A file with no header has its columns named ``column_1``, ``column_2``
    and so on, which polars names otherwise by version and DuckDB names
    otherwise again; an empty name in a header is named so too, which
    DuckDB will not take. ``schema_overrides`` name the columns so.

    :param named: The names the files are read by (:func:`_named`), when
        they are not the files' own; a TSV is told by its name.
    """
    options = _csv_options(read, sources if named is None else named)
    overrides = options.pop("schema_overrides", None) or {}
    if isinstance(sources, str) and is_glob_pattern(sources) and not os.path.exists(sources):
        sources = _pattern(sources)
    polars_names = pl.scan_csv(sources, **{**options, "infer_schema_length": 0}).collect_schema().names()
    if len(polars_names) == 1 and ";" in polars_names[0] and "separator" not in read.options and _has_semicolons(sources, options):
        # As a spreadsheet writes one where the comma is the decimal mark: it was one column, named "date;city;rate"
        raise ValueError(
            f"{named if named is not None else sources}: its columns are separated by semicolons, and a CSV's are read as separated by "
            f'commas. Say so in chartbook.toml, in its [dataframes] entry: read_options = {{ separator = ";" }}, with '
            f"decimal_comma = true beside it for numbers written 1,5. If it really is one column, say separator = \",\" there."
        )
    if options.get("has_header", True):
        used = {name for name in polars_names if name != ""}
        names = []
        for i, name in enumerate(polars_names, start=1):
            if name != "":
                names.append(name)
            else:
                k = i
                while f"column_{k}" in used:
                    k += 1
                chosen = f"column_{k}"
                used.add(chosen)
                names.append(chosen)
    else:
        names = [f"column_{i}" for i in range(1, len(polars_names) + 1)]
    named = dict(zip(names, polars_names))
    # True or false is read as text and then as one of the words DuckDB
    # takes for one (yes, t, 1...), whatever the capitals and the spaces
    # around them. A word that is not one of them is null, and is not false.
    truths = [named[column] for column, kind in overrides.items() if kind == pl.Boolean and column in named]
    if overrides:
        options["schema_overrides"] = {
            named.get(column, column): pl.String if kind == pl.Boolean else kind for column, kind in overrides.items()
        }
    frame = pl.scan_csv(sources, **options)
    if truths:
        frame = frame.with_columns(_as_boolean(_this_column(column)).alias(column) for column in truths)
    return frame, (polars_names, names)


#: What a read raises when the bytes are not what they are taken to be. A
#: panic in polars is a BaseException, which no caller's `except Exception` takes.
#: Built lazily via :func:`_read_errors` (and exposed on ``formats.READ_ERRORS``
#: via ``__getattr__``) so importing ``chartbook.formats`` for manifest validation
#: does not import polars.


def scan(
    path: Union[str, Path],
    format: Optional[str] = None,
    read_options: Optional[Mapping] = None,
    *,
    files=(),
    listed=(),
    inside=None,
    where: Optional[str] = None,
    public: bool = False,
):
    """A dataframe's file as a polars LazyFrame, read as its format is.

    Parquet with ``pl.scan_parquet``, CSV with ``pl.scan_csv``, JSON lines
    with ``pl.scan_ndjson`` and Arrow IPC with ``pl.scan_ipc``; a glob or a
    folder as one frame. Hive's ``key=value`` folders are columns for
    parquet and Arrow IPC, those below a folder and not above it; polars
    reads no such columns from CSV or JSON lines, and DuckDB is told not to
    either. The types of a CSV or JSON lines file are inferred from its
    first :data:`SAMPLE_ROWS` rows, as DuckDB infers them, or
    ``infer_schema_length``; each JSON lines file of a glob or a folder from
    its own, so that a field the later ones bring is kept. A CSV file's
    ``schema_overrides`` are the types it is parsed as, in DuckDB too; a
    JSON lines file's are cast to after it is read (:func:`_cast`), and
    DuckDB is handed what is read here (:func:`handed`). A CSV file with no
    header has its columns named ``column_1``, ``column_2``, …

    The schema is read here, so that a file that is not of its format is
    said now, by name: the footer of a parquet or Arrow IPC file, the first
    rows of a CSV or JSON lines one. A gzipped file is decompressed whole,
    in memory, each time it is read, here included.

    :param path: The file, glob or folder.
    :param format: The entry's ``format``, if it has one.
    :param read_options: The entry's ``read_options``, if it has them.
    :param files: For a folder pinned from another pipeline, the parquet
        files its record lists (:class:`chartbook.resolve.FileLocation`).
    :param listed: And every file it lists, by its path in the folder.
    :param inside: And where each is, by that path, when the store keeps
        them in several folders (:func:`_sources`).
    :param where: What a message names first: ``"Dataframe 'rates'"``.
    :param public: Whether a message is for a page, which names the file by
        its name alone: a machine's paths belong on no page.
    :raises FileNotFoundError: If the file is not there, or a glob matches no file.
    :raises UnreadableTableError: If it cannot be read as its format, a
        folder holds no file of it, or ``schema_overrides`` names a column
        the file does not have.
    :raises ValueError: If the format or an option is not one ChartBook reads.
    :raises RuntimeError: If a folder's Hive keys are to be read and no
        temporary folder can be written to (:func:`_partitions`).
    """
    read = reading(path, format, read_options, where)
    sources, folder = _sources(Path(path), read, files, listed, inside)
    shown = Path(str(path)).name if public else str(path)
    shown = f"{where}: {shown}" if where else shown
    if isinstance(sources, str) and is_glob_pattern(sources) and not _matches_any(sources):
        raise FileNotFoundError(f"{shown} matches no file yet.")
    if isinstance(sources, str) and not is_glob_pattern(sources) and not os.path.exists(sources):
        # Said as a glob's is, and not as the reader's "os error 2"
        raise FileNotFoundError(f"{shown}: no file is there yet. If it is this pipeline's own, its build makes it.")
    if read.format in ("csv", "jsonl"):
        _refuse_other_encodings(path, read, files_of(path, read, files, listed, inside), shown)
    try:
        kept_apart = _kept_apart(sources, inside) if read.format in ("parquet", "ipc") else []
        if kept_apart:
            frame = _joined_to_keys(pl.scan_parquet if read.format == "parquet" else pl.scan_ipc, kept_apart)
        else:
            frame = _scan(read, sources, folder, _by_location(inside))
        schema = frame.collect_schema()
    except FileNotFoundError:
        raise
    except _read_errors() as error:
        said = _unreadable(shown, path, read, sources, _reason(error, path if public else None))
        raise UnreadableTableError(path, read.format, said) from error
    overrides = read.options.get("schema_overrides") or {}
    missing = [column for column in overrides if column not in schema]
    if missing:
        # Polars passes over such a column, and DuckDB refuses it: refused here, so both do
        raise UnreadableTableError(
            path,
            read.format,
            f"{shown}: read_options.schema_overrides names {', '.join(map(repr, missing))}, which it has no "
            f"column of. Its columns are: {', '.join(schema.names()[:12])}{', ...' if len(schema) > 12 else ''}.",
        )
    if read.format == "jsonl" and overrides:
        frame = _cast(frame, schema, _overrides(read), shown, path)
    return frame


#: How much of each CSV or JSON lines file is read to tell its encoding.
_ENCODING_BYTES = 65536

#: The marks a file in a wide encoding begins with: UTF-32's first, as UTF-32 LE's begins as UTF-16 LE's does.
_WIDE_MARKS = (
    (b"\xff\xfe\x00\x00", "UTF-32"),
    (b"\x00\x00\xfe\xff", "UTF-32"),
    (b"\xff\xfe", "UTF-16"),
    (b"\xfe\xff", "UTF-16"),
)


def _encoding_said(file, skipped: int = 0) -> Optional[str]:
    """What a text file is written in, when it is not UTF-8 by its first bytes; None when it is, or cannot be told here.

    A gzipped file is told by its first bytes, as polars tells one, whatever
    its name; one compressed otherwise (zstd) is left to the reader. The
    lines ``skip_lines`` passes over are not read: a title above the header
    in another encoding is no part of the table.
    """
    import codecs
    import gzip
    import zlib

    try:
        with open(file, "rb") as handle:
            magic = handle.read(4)
        if magic.startswith(b"\x28\xb5\x2f\xfd"):
            return None
        opener = gzip.open if magic.startswith(b"\x1f\x8b") else open
        with opener(file, "rb") as handle:
            first = handle.read(4)
            if skipped and any(first.startswith(mark) for mark, _ in _WIDE_MARKS):
                return None  # its lines are no bytes ending in a newline: the reader says
            if skipped:
                # Past the lines skipped, however long: no part of the table
                handle.seek(0)
                for _ in range(skipped):
                    handle.readline()
                first = b""
            head = first + handle.read(_ENCODING_BYTES)
    except (OSError, EOFError, zlib.error):
        return None  # the reader says what is wrong with it
    for mark, name in _WIDE_MARKS:
        if head.startswith(mark):
            return name
    try:
        # Not final: the bytes may end inside a character the next ones finish
        codecs.getincrementaldecoder("utf-8")().decode(head, final=False)
    except UnicodeDecodeError:
        return "an encoding other than UTF-8 (Latin-1 or Windows-1252, say)"
    return None


def _refuse_other_encodings(path, read: Reading, files: list, shown: str) -> None:
    """Refuse a CSV or JSON lines file that is not UTF-8, by name, before polars reads it.

    Polars reads UTF-8 alone: a file in Latin-1 fails only when it is
    collected, naming no file, and one in UTF-16 is read as columns of
    garbage. DuckDB refuses both.

    :raises UnreadableTableError: Naming the file and what to do.
    """
    skipped = read.options.get("skip_lines", 0) if read.format == "csv" else 0
    for file in files:
        said = _encoding_said(file, skipped)
        if said:
            named = shown if len(files) == 1 else f"{shown} ({Path(file).name})"
            raise UnreadableTableError(
                path,
                read.format,
                f"{named} is written in {said}, and a {NAMES[read.format]} file is read as UTF-8 alone. "
                f"Save it again as UTF-8.",
            )


#: The words a cast of text to Boolean takes, whatever their capitals and the spaces around them.
_BOOLEANS = {
    "true": True, "false": False, "t": True, "f": False, "yes": True, "no": False,
    "y": True, "n": False, "1": True, "0": False,
}


def _this_column(name: str):
    """The column of this name.

    ``pl.col`` reads a name that starts with ``^`` and ends with ``$`` as a
    regular expression, so a column named ``^b$`` would be read as ``b``.
    Escaping it as ``^\\^b\\$$`` matches only the literal name in both
    Polars 1.33 and Polars 2.x (``cs.by_name`` still treats ``^...$`` as a
    regex on Polars 1.33).
    """
    if name == "*" or (len(name) >= 2 and name.startswith("^") and name.endswith("$")):
        return pl.col("^" + re.escape(name) + "$")
    return pl.col(name)


def _as_boolean(value):
    """Text as true or false: trimmed, one of :data:`_BOOLEANS`, and null where the word is not one of them.

    The same words in a CSV file, a JSON lines file and a Hive key. A word
    that is not one of them is null, and is not false.
    """
    return value.str.strip_chars().str.to_lowercase().replace_strict(_BOOLEANS, default=None, return_dtype=pl.Boolean)


def _cast(frame, schema, overrides: dict, shown: str, path):
    """A JSON lines file's columns given their types after the read.

    This is the one meaning they have: ``data.sql()`` is handed the frame
    read here (:func:`handed`), as DuckDB's own casts round, trim and parse
    otherwise than polars' do. Text is trimmed; a number in it is read
    whole or refused; a date is ``YYYY-MM-DD``, as both engines write one,
    and not a guess between day and month; a time with a date is ISO 8601,
    an offset made UTC; true or false is one of :data:`_BOOLEANS`, and a word
    that is not one of them is null. A struct or a list is no one type, and
    is refused.
    """
    given = []
    for column, kind in overrides.items():
        value, was = _this_column(column), schema[column]
        if was.is_nested():
            raise UnreadableTableError(
                path,
                "jsonl",
                f"{shown}: read_options.schema_overrides gives {column!r} a type, and it is a "
                f"{was}, which is read as it is. Select or unnest its fields in polars or SQL.",
            )
        if was == pl.String:
            value = value.str.strip_chars()
            if kind == pl.Date:
                value = value.str.to_date("%Y-%m-%d")
            elif kind == pl.Datetime:
                value = value.str.to_datetime(time_unit="us", time_zone="UTC").dt.replace_time_zone(None)
            elif kind == pl.Time:
                value = value.str.to_time()
            elif kind == pl.Boolean:
                value = _as_boolean(value)
            else:
                value = value.cast(kind)
        else:
            value = value.cast(kind)
        given.append(value.alias(column))
    return frame.with_columns(given)


def scan_location(location, where: Optional[str] = None):
    """A file location as a polars LazyFrame (:func:`scan`)."""
    return scan(
        location.path,
        getattr(location, "format", None),
        getattr(location, "read_options", None),
        files=location.files,
        listed=location.listed,
        inside=getattr(location, "inside", None),
        where=where,
    )


def need_pandas() -> None:
    """Say plainly that pandas is not installed, for a read asked for as pandas.

    ChartBook does not bring pandas with it: a read as pandas uses the
    pandas of the environment it runs in, at the version that project chose.
    One that is there and fails to import raises its own error.

    pyarrow is asked for too: polars hands a table over to pandas through
    it, and pandas does not bring it.

    :raises ModuleNotFoundError: If this environment has no pandas, or no pyarrow.
    """
    missing = _missing("pandas", "pyarrow")
    if missing == "pandas":
        raise ModuleNotFoundError(
            'format="pandas" needs pandas, which this Python environment does not have. ChartBook uses your '
            "project's own pandas and does not install one: add pandas to your project's requirements, or "
            'leave format out to get polars.',
            name="pandas",
        )
    if missing == "pyarrow":
        raise ModuleNotFoundError(
            'format="pandas" needs pyarrow beside pandas, and this Python environment does not have it. Add '
            "pyarrow to your project's requirements, or leave format out to get polars.",
            name="pyarrow",
        )


def _missing(*libraries: str) -> Optional[str]:
    """The first of some libraries that this environment does not have; None where it has them all.

    Each is imported, so one that is there and fails to import raises its own error, and is not called missing.
    """
    import importlib

    for name in libraries:
        try:
            importlib.import_module(name)
        except ModuleNotFoundError as error:
            if error.name != name:
                raise
            return name
    return None


#: The first polars that takes DuckDB's lazy frames, as the `sql` extra has it: DuckDB 1.5 asks its IO plugins for is_pure.
_POLARS_FOR_DUCKDB = "1.33"


def need_duckdb(what: str, frames: bool = True) -> None:
    """Say plainly that DuckDB is not installed, or what its frames come through, for what needs it.

    :param what: What needs it, to begin the message: ``data.sql()``.
    :param frames: Whether a frame is made of what DuckDB gives, which takes
        pyarrow and a polars of :data:`_POLARS_FOR_DUCKDB` or later; a raw
        connection takes neither.
    :raises ModuleNotFoundError: If this environment does not have DuckDB, or pyarrow.
    :raises ImportError: If its polars is an earlier one.
    """
    from chartbook._installs import install_said

    add = install_said("sql")
    missing = _missing("duckdb", *(("pyarrow",) if frames else ()))
    if missing is not None:
        raise ModuleNotFoundError(
            f"{what} needs {'DuckDB' if missing == 'duckdb' else 'pyarrow beside DuckDB'}, which this project doesn't "
            f"have. Add it: {add}",
            name=missing,
        )
    if frames:
        from packaging.version import Version

        if Version(pl.__version__) < Version(_POLARS_FOR_DUCKDB):
            raise ImportError(
                f"{what} needs polars {_POLARS_FOR_DUCKDB} or later beside DuckDB, and this project has "
                f"{pl.__version__}. Add it: {add}",
                name="polars",
            )


def _pandas_of(frame, where: Optional[str] = None):
    """A scan collected as pandas.

    A 128-bit integer, which a Hive key past 64 bits is, has no pandas type.
    It is text, so its digits survive: ``99999999999999999999`` is that, and
    not a number pandas cannot hold.
    """
    try:
        collected = frame.collect()
    except pl.exceptions.PanicException as error:
        # A BaseException: past every `except Exception`, as a crash
        raise UnreadableTableError(None, None, f"{where or 'The file'} could not be read: polars said {error}") from error
    wide = _wide(collected.schema)
    if wide:
        collected = collected.with_columns(_this_column(name).cast(pl.String) for name in wide)
    return collected.to_pandas()


def _wide(schema) -> list:
    """The columns of 128-bit whole numbers, which neither pandas nor pyarrow has."""
    kinds = tuple(kind for kind in (getattr(pl, "Int128", None), getattr(pl, "UInt128", None)) if kind is not None)
    return [name for name, kind in schema.items() if kind in kinds]


def to_pandas(location, where: Optional[str] = None):
    """A file location as a pandas DataFrame.

    A parquet folder is the rows :func:`scan` reads of it. Its Hive keys,
    from below it, are categories, which is how pandas reads a folder, and
    they are the values the scan gives them: a key the part file also stores
    (what ``partition_by`` writes) is that column, and a key that is only a
    folder name is a boolean, a date or a time when the scan reads it so.
    PyArrow's dictionary Hive types are not used. They will not merge with a
    key the part also stores, and they leave a key that is only a folder
    name as text. A glob, and the files a store keeps in several folders,
    are collected from :func:`scan`. A parquet file is read as pandas reads
    one, which keeps an index.
    """
    frame = scan_location(location, where)  # says now if it cannot be read
    read = reading_of(location, where)
    if read.format != "parquet":
        return _pandas_of(frame, where)
    inside = getattr(location, "inside", None)
    sources, folder = _sources(Path(location.path), read, location.files, location.listed, inside)
    if isinstance(sources, str) and is_glob_pattern(sources):
        return _pandas_of(frame, where)
    if folder is not None and isinstance(sources, list) and not _key_names(sources, folder, *([_by_location(inside)] if inside else [])):
        # Parts of a folder with no key, pinned or listed: as pandas reads the folder, with its index and its types
        whole = _parts_as_pandas(sources)
        if whole is not None:
            return whole
    if isinstance(sources, list) and inside:
        # Files the store keeps in several folders have no one base for pyarrow to read keys below:
        # the scan's rows, its Hive keys categories as they are of a folder in one place
        collected = _pandas_of(frame, where)
        for key in _key_names(sources, folder, _by_location(inside)):
            if key in collected.columns:
                collected[key] = collected[key].astype("category")
        return collected
    if folder is not None:
        if isinstance(sources, list):
            files = sources
        else:
            from chartbook.utils import directory_tables

            files = [str(file) for file in directory_tables(folder)]
        keys = _key_names(files, folder)
        # A folder with keys, or one read as its parts: the scan's rows. A
        # folder of files and nothing else, with no key, stays pandas' own
        # read, which keeps an index the scan would leave as a column.
        if keys or isinstance(sources, list):
            collected = _pandas_of(frame, where)
            for key in keys:
                if key in collected.columns:
                    collected[key] = collected[key].astype("category")
            return collected
    import pandas as pd

    try:
        return pd.read_parquet(location.path)
    except (ValueError, NotImplementedError):
        # What pyarrow does not take, as each of its releases has it: a 128-bit number, a list of a fixed length that is empty
        return _pandas_of(frame, where)


def _parts_as_pandas(files: list):
    """The parquet files of a folder as pandas reads them together, which keeps an index and pandas' own types; None where they do not all have the same columns, or pandas cannot.

    Pandas goes by the first file: a column that only a later one has it
    leaves out without a word, and a later one's types it makes the
    first's. The scan refuses such files, so they are left to it, before
    any is read.

    By way of polars a gap makes a column of whole numbers one of floats,
    which past 2**53 are other numbers. ``partitioning=None``: a folder
    above them named ``x=1`` is no key of theirs.
    """
    import pandas as pd

    try:
        from pyarrow.parquet import read_schema

        first, *others = ({field.name: field.type for field in read_schema(str(file))} for file in files)
        if any(other != first for other in others):
            return None
        return pd.read_parquet([str(file) for file in files], partitioning=None)
    except Exception:  # noqa: BLE001 - no pyarrow, parts of different types: the scan reads what it can
        return None


def _reason(error: BaseException, path=None) -> str:
    """The reader's own reason, in one line; with no absolute path in it when *path* is given."""
    text = (str(error).strip().splitlines() or [type(error).__name__])[0].strip()
    if path is not None:
        for absolute in (str(Path(str(path)).parent), str(Path(str(path)).parent.resolve())):
            text = text.replace(absolute + os.sep, "")
        # And the end of a path polars cuts short: "...chartbook/x.parquet"
        text = re.sub(r"\.\.\.\S*/([^/\s]+)", r"\1", text)
    return text[:300] or type(error).__name__


def _unreadable(shown: str, path, read: Reading, sources, reason: str) -> str:
    """What to say of a file that cannot be read as its format."""
    zone = re.search(r"unable to parse time zone: '?([^'\"\s]+)", reason)
    if zone:
        return (
            f"{shown} has a column of times at a fixed distance from UTC ({zone[1]}), which this polars cannot read. "
            f"Write it in UTC, or in a time zone with a name, such as America/New_York."
        )
    text = f"{shown} could not be read as {NAMES[read.format]}, {_said(read, path)}. The reader said: {reason}."
    other = unread(path, "said" if read.said_by == "format" else None)
    begins = _begins_as(sources) if isinstance(sources, str) and not is_glob_pattern(sources) else None
    if "schema" in reason and ("differ" in reason or "mismatch" in reason):
        # Files of one glob or folder with other columns: no format would read them as one
        return text + (
            " The files of a glob or a folder are read as one table, so each has the same columns, "
            "in the same order: read them apart, or make them alike."
        )
    if begins and begins != read.format:
        article = "an" if NAMES[begins][0] in "AEIOU" else "a"
        text += (
            f' It begins as {article} {NAMES[begins]} file does: if that is what it is, its entry '
            f'in [dataframes] says so with format = "{begins}".'
        )
    elif begins and _ends_as(sources, begins):
        from chartbook._installs import upgrade_said

        return text + (
            f" It does begin and end as {NAMES[begins]}, so either it is damaged, or a newer polars than this one "
            f"({pl.__version__}) wrote it, with a kind of column that this one does not have, such as a 128-bit integer. "
            f"For that, {upgrade_said('polars')}; or have the build write the column as another kind."
        )
    elif other:
        return f"{shown} was not read. {other}"
    else:
        text += (
            ' If it is a table stored another way, its entry in [dataframes] says which with '
            'format = "parquet", "csv", "jsonl" or "ipc".'
        )
    return text + " A file that is not a table is declared under [files], not [dataframes]."


def _begins_as(file: str) -> Optional[str]:
    """The format a file's first bytes say, for the two that mark their files: parquet and Arrow IPC."""
    try:
        with open(file, "rb") as f:
            head = f.read(6)
    except OSError:
        return None
    if head.startswith(b"PAR1"):
        return "parquet"
    if head.startswith(b"ARROW1"):
        return "ipc"
    return None


def _ends_as(file: str, format: str) -> bool:
    """Whether a file's last bytes are those its format ends with, as they are not in one cut short."""
    mark = {"parquet": b"PAR1", "ipc": b"ARROW1"}[format]
    try:
        with open(file, "rb") as f:
            f.seek(-len(mark), os.SEEK_END)
            return f.read() == mark
    except OSError:
        return False


# --- In SQL -----------------------------------------------------------------


def _identifier(name: str) -> str:
    """A column's name as one quoted identifier, dots and all."""
    return '"' + name.replace('"', '""') + '"'


def _duckdb_type(kind) -> str:
    """DuckDB's name of a polars type a Hive key can have."""
    if isinstance(kind, pl.Datetime) or kind == pl.Datetime:
        zone = getattr(kind, "time_zone", None)
        unit = getattr(kind, "time_unit", "us")
        return "TIMESTAMPTZ" if zone else {"ns": "TIMESTAMP_NS", "ms": "TIMESTAMP_MS"}.get(unit, "TIMESTAMP")
    if isinstance(kind, pl.Decimal) or kind == pl.Decimal:
        precision = getattr(kind, "precision", None) or 38
        scale = getattr(kind, "scale", 0) or 0
        return f"DECIMAL({precision}, {scale})"
    names = {
        "Int8": "TINYINT", "Int16": "SMALLINT", "Int32": "INTEGER", "Int64": "BIGINT", "Int128": "HUGEINT",
        "UInt8": "UTINYINT", "UInt16": "USMALLINT", "UInt32": "UINTEGER", "UInt64": "UBIGINT", "UInt128": "UHUGEINT",
        "Float32": "FLOAT", "Float64": "DOUBLE", "Boolean": "BOOLEAN", "Date": "DATE", "Time": "TIME",
    }
    return names.get(kind.base_type().__name__, "VARCHAR")


def _literal(value, kind) -> str:
    """A Hive key's value as a DuckDB literal of its type: its text, cast (``'inf'::DOUBLE``)."""
    from chartbook.backends import quote_literal

    name = _duckdb_type(kind)
    return f"NULL::{name}" if value is None else f"{quote_literal(str(value))}::{name}"


def _listed(tables: list[str]) -> str:
    """Files as DuckDB's list of them, each itself: a ``[``, ``*`` or ``?`` in a name escaped, as DuckDB takes every path for a glob."""
    from chartbook.backends import quote_literal

    return "[" + ", ".join(quote_literal(_escaped(Path(file).as_posix())) for file in tables) + "]"


def _folder_sql(tables: list[str], folder: Path, by_file: Optional[dict] = None) -> str:
    """A folder's files in SQL, with the Hive keys below it as polars reads them (:func:`_hive`).

    With no ``key=value`` in the folder's own path, DuckDB reads its keys
    itself, keeping its partition pruning, and is told the types polars
    gives them (``hive_types``), which it would infer otherwise (``007`` is
    text to it). Where polars cannot take those keys (a folder value that is
    not of the column's type, such as ``year=oops`` beside a part that stores
    ``year``), DuckDB would raise on the raw folder name, and the scan would
    put null. Nor does polars' own read give a key of times of day as the
    text it is (:func:`_key_values`). SQL is then given each file's value, as it is when a key sits
    above the folder: DuckDB would take that key for a column and give a key
    above and below the folder the value above, in every row. So too with a
    ``?`` or a ``\\`` in a key's value, which DuckDB refuses or cuts short
    (``tag=q?``, ``tag=a\\b`` read as ``a``).
    """
    from chartbook.backends import quote_literal

    # True once the raw folder names cannot be handed to DuckDB's own Hive read
    explicit = _keys_above(tables, folder, by_file) or _valued_with(tables, folder, "?\\", by_file)
    if not explicit:
        # The keys every file's path has below the folder, of polars' types
        named = [{key for key, _ in _keys_of(_below(file, folder, by_file))} for file in tables]
        hive = {}
        if named and set.intersection(*named):
            # Polars takes `tag=a*` for no key, and has no column of it
            if not _valued_with(tables, folder, "*", by_file):
                try:
                    hive = pl.scan_parquet(tables, hive_partitioning=True, glob=False).collect_schema()
                    # A key of times of day is text (_key_values): DuckDB told polars' type of it would read times
                    explicit = _a_key_is_a_time(hive, tables, folder, by_file)
                except _read_errors():
                    explicit = True
            if not explicit and not hive:
                # Polars cannot read these files with their keys (a key that
                # is a file's column too, say, or a time of day): its types
                # of the keys alone, text where it has none
                first = pl.scan_parquet(tables[0], hive_partitioning=False, glob=False).collect_schema()
                hive = {key: kind for key, (kind, _) in _partitions(tables, folder, by_file, own=first).items()}
        if not explicit:
            keys = {key: kind for key, kind in hive.items() if all(key in each for each in named)}
            if not keys:
                return f"read_parquet({_listed(tables)}, hive_partitioning = false)"
            types = ", ".join(f"{quote_literal(key)}: {quote_literal(_duckdb_type(kind))}" for key, kind in keys.items())
            return f"read_parquet({_listed(tables)}, hive_partitioning = true, hive_types = {{{types}}})"
    first = pl.scan_parquet(tables[0], hive_partitioning=False, glob=False).collect_schema()
    keys = _partitions(tables, folder, by_file, own=first)
    read_parquet = f"read_parquet({_listed(tables)}, hive_partitioning = false"
    if not keys:
        return read_parquet + ")"
    own = set(first.names())
    rows = ", ".join(
        "(" + ", ".join([quote_literal(Path(file).as_posix())] + [_literal(values[file], kind) for kind, values in keys.values()]) + ")"
        for file in tables
    )
    columns = ", ".join([_FILE] + [_identifier(key) for key in keys])
    # A key's value in place of a file's own column of its name, as polars
    # puts it, and after the file's columns otherwise
    selected = f"chartbook_files.* exclude ({_FILE})"
    replaced = [_identifier(key) for key in keys if key in own]
    if replaced:
        selected += " replace (" + ", ".join(f"chartbook_keys.{key} as {key}" for key in replaced) + ")"
    selected = ", ".join([selected] + [f"chartbook_keys.{_identifier(key)}" for key in keys if key not in own])
    return (
        f"(select {selected} from {read_parquet}, filename = '{_FILE}') as chartbook_files "
        f"join (values {rows}) as chartbook_keys({columns}) {_BY_FILE})"
    )


def _joined_sql(pairs: list) -> str:
    """Files kept apart (:func:`_kept_apart`) in SQL: each read once with no keys, joined to each pair's keys (:func:`_joined_to_keys`)."""
    from chartbook.backends import quote_literal

    files = list(dict.fromkeys(location for location, _ in pairs))
    schema = pl.scan_parquet(files[0], hive_partitioning=False, glob=False).collect_schema()
    keys = _keys_of_pairs(pairs, schema)
    read_parquet = f"read_parquet({_listed(files)}, hive_partitioning = false, filename = '{_FILE}')"
    own = set(schema.names())
    rows = ", ".join(
        "(" + ", ".join([quote_literal(Path(location).as_posix())] + [_literal(values[i], kind) for kind, values in keys.values()]) + ")"
        for i, (location, _) in enumerate(pairs)
    )
    columns = ", ".join([_FILE] + [_identifier(key) for key in keys])
    selected = f"chartbook_files.* exclude ({_FILE})"
    replaced = [_identifier(key) for key in keys if key in own]
    if replaced:
        selected += " replace (" + ", ".join(f"chartbook_keys.{key} as {key}" for key in replaced) + ")"
    selected = ", ".join([selected] + [f"chartbook_keys.{_identifier(key)}" for key in keys if key not in own])
    return (
        f"(select {selected} from {read_parquet} as chartbook_files "
        f"join (values {rows}) as chartbook_keys({columns}) {_BY_FILE})"
    )


def sql(location) -> str:
    """A file as DuckDB reads it in SQL: ``read_parquet('…')``, ``read_csv('…', …)`` or ``read_json('…', …)``.

    A folder of parquet is its parts, with the Hive keys below it as polars
    reads them. A CSV or JSON lines file is given its ``read_options`` under
    DuckDB's names, and what DuckDB would otherwise guess is said as polars
    reads it: the separator, the header, the columns' names where polars'
    are not DuckDB's, the quote and its escape, an empty field as null and a
    quoted empty one as empty, and the rows its types are inferred from
    (:data:`SAMPLE_ROWS`). It has no Hive columns, as polars reads none, and
    the files of a JSON lines glob or folder are joined by name. What is
    left to inference is DuckDB's: it finds dates in text, where polars
    leaves text.

    :raises ValueError: For a file DuckDB is handed rather than given a
        reader of (:func:`handed`): an Arrow IPC file, which DuckDB has no
        reader of its own for, or a JSON lines file with
        ``schema_overrides``; or a folder with no file of its format.
    """
    from chartbook.backends import quote_literal

    read = reading_of(location)
    path = Path(location.path)
    what = _handed_as(read, location, text=True)
    if what:
        raise ValueError(
            f"{path.name} is {what}, so there is no text to stand for it in SQL. data.sql() hands "
            f"DuckDB what data.load() reads."
        )
    inside = getattr(location, "inside", None)
    sources, folder = _sources(path, read, location.files, location.listed, inside)
    # With / on every system: DuckDB reads it so on Windows too, and SQL
    # with a path in it reads the same wherever it is pasted
    if read.format == "parquet":
        if folder is not None:
            # A folder, as its tables: handed the folder, DuckDB takes only
            # its files named .parquet (not Hive's 000000_0)
            from chartbook.utils import directory_tables

            tables = sources if isinstance(sources, list) else [str(file) for file in directory_tables(folder)]
            kept_apart = _kept_apart(tables, inside)
            if kept_apart:
                return _joined_sql(kept_apart)
            return _folder_sql(tables, folder, _by_location(inside))
        if isinstance(sources, list):
            # A file named as a glob would be. A key=value above it is no column.
            quoted = quote_literal(_escaped(path.as_posix()))
            if _above(path.parent):
                return f"read_parquet({quoted}, hive_partitioning = false)"
            return f"read_parquet({quoted})"
        if is_glob_pattern(sources):
            from chartbook import hashing

            prefix = hashing.split_glob(sources)[0]
            matched = _files(sources)
            # DuckDB takes a key=value above the glob for a column, and disagrees with polars on
            # Hive types and mismatched keys. The keys below the glob's root, only, as _scan reads them.
            if matched:
                return _folder_sql(matched, prefix)
            return f"read_parquet({quote_literal(Path(_pattern(sources)).as_posix())}, hive_partitioning = true)"
        quoted = quote_literal(path.as_posix())
        if _above(path.parent):
            return f"read_parquet({quoted}, hive_partitioning = false)"
        return f"read_parquet({quoted})"
    many = isinstance(sources, list) and folder is not None or isinstance(sources, str) and is_glob_pattern(sources)
    text = _listed(sources) if isinstance(sources, list) else quote_literal(Path(_pattern(sources) if is_glob_pattern(sources) else sources).as_posix())
    options = read.options
    sample = options.get("infer_schema_length", SAMPLE_ROWS)
    if read.format == "jsonl":
        given = ["format = 'newline_delimited'", f"sample_size = {sample}", "hive_partitioning = false"]
        # A line whose fields are many, or are not most lines' fields, is the columns it has, and not one column of a map
        given.append("map_inference_threshold = -1")
        if many:
            given.append("union_by_name = true")
        read_json = f"read_json({text}, {', '.join(given)})"
        try:
            schema = scan(path, getattr(location, "format", None), options, files=location.files, listed=location.listed, inside=inside).collect_schema()
        except UnreadableTableError:
            return read_json  # a field that is a list in one line and a number in another, say, which DuckDB gives as JSON
        whole = [_identifier(name) for name, kind in schema.items() if kind == pl.Int64]
        # DuckDB tells no names apart by their capitals: it renames one of them. And with a field named "", it gives each line as one column
        if not whole or "" in schema or len({name.lower() for name in schema}) < len(schema):
            return read_json
        # DuckDB 2.0 makes whole numbers of both signs 128 bits, which come back as decimals
        return f"(select * replace ({', '.join(f'{name}::BIGINT as {name}' for name in whole)}) from {read_json})"
    # As polars reads it, which says now what it cannot read: a glob whose
    # files have other columns, say, which DuckDB would read as the first's
    schema = scan(path, getattr(location, "format", None), read.options, files=location.files, listed=location.listed, inside=inside).collect_schema()
    named = _named(sources, _by_location(inside))
    _, (polars_names, names) = _csv(read, sources, named)
    quote = options.get("quote_char", '"')
    nulls = options.get("null_values", [])
    nulls = [""] + [n for n in ([nulls] if isinstance(nulls, str) else nulls) if n != ""]
    given = [
        f"delim = {quote_literal(options.get('separator', chr(9) if _tab_separated(named) else ','))}",
        f"header = {'true' if options.get('has_header', True) else 'false'}",
        f"quote = {quote_literal(quote)}",
        f"escape = {quote_literal(quote)}",
        "nullstr = [" + ", ".join(quote_literal(n) for n in nulls) + "]",
        "allow_quoted_nulls = false",
        f"sample_size = {sample}",
    ]
    if names != polars_names or not options.get("has_header", True) or any("_duplicated_" in name or '"' in name or name != name.strip() for name in names):
        # The names as polars gives them, which DuckDB gives otherwise
        given.append("names = [" + ", ".join(quote_literal(name) for name in names) + "]")
    written = list((options.get("schema_overrides") or {}).items())
    overrides = {column: TYPES[_type(name)] for column, name in written}
    # Boolean is read as text and cast with the same words polars uses. DuckDB's
    # own BOOLEAN refuses a space around a word and refuses a word it does not know.
    booleans = [column for column, name in written if _type(name) == "Boolean"]
    # A number is one to both: with an `inf` in it, DuckDB finds a column to be text
    # DuckDB tells no names apart by their capitals: it takes `a` for the column `A`, and refuses types for both
    folded = [name.lower() for name in schema]
    overrides.update((column, "DOUBLE") for column, kind in schema.items() if kind == pl.Float64 and column not in overrides and folded.count(column.lower()) == 1)
    if overrides:
        typed = {column: "VARCHAR" if column in booleans else kind for column, kind in overrides.items()}
        given.append("types = {" + ", ".join(f"{quote_literal(c)}: {quote_literal(t)}" for c, t in typed.items()) + "}")
    if "skip_lines" in options:
        given.append(f"skip = {options['skip_lines']}")
    if options.get("decimal_comma"):
        given.append("decimal_separator = ','")
    given.append("hive_partitioning = false")
    read_csv = f"read_csv({text}, {', '.join(given)})"
    if not booleans:
        return read_csv
    replaced = ", ".join(
        f"try_cast(trim(lower({_identifier(column)})) as boolean) as {_identifier(column)}" for column in booleans
    )
    return f"(select * replace ({replaced}) from {read_csv})"


def handed(location):
    """What DuckDB is handed of a file it is given no reader of, or None: what ``data.sql()`` registers in its place.

    An Arrow IPC file, which DuckDB has no reader of its own for, is a
    pyarrow dataset (:func:`arrow_dataset`). A JSON lines file with
    ``schema_overrides`` is the frame polars reads of it: DuckDB's casts
    round, trim and parse text otherwise than polars', and its reader finds
    dates in text that an override to String would then give back
    rewritten, so it is handed the values ``data.load()`` gives.
    """
    read = reading_of(location)
    if read.format == "ipc":
        return arrow_dataset(location)
    if _handed_as(read, location):
        return scan_location(location)
    return None


def _handed_as(read: Reading, location, text: bool = False) -> Optional[str]:
    """Why DuckDB is handed what polars reads of a file, rather than given a reader of it; None when it is given one.

    Where DuckDB has no reader of it, or its reader would read other values
    than polars': an Arrow IPC file; a JSON lines file with
    ``schema_overrides``; and, in ``data.sql()``, a JSON lines glob or
    folder, whose files DuckDB joins as JSON where one has text and another
    a number (a ``"x"`` with its quotes), a CSV file with ``null_values``
    besides the empty one, which polars takes quoted too and DuckDB does
    not, and a CSV file with a Datetime override, whose offsets polars makes
    UTC and DuckDB drops.

    :param text: For the text that stands for a file in SQL you run
        yourself (``data.ref()``): the last three keep their reader there,
        which reads those values as DuckDB does, rather than having none.
    """
    options = read.options
    if read.format == "ipc":
        return "an Arrow IPC file, which DuckDB reads with no function of its own"
    if read.format == "jsonl" and options.get("schema_overrides"):
        return "a JSON lines file with schema_overrides, which polars applies and DuckDB is handed"
    if text:
        return None
    if read.format == "jsonl":
        sources, folder = _sources(Path(location.path), read, location.files, location.listed, getattr(location, "inside", None))
        if folder is not None or isinstance(sources, list) or is_glob_pattern(sources):
            return "a JSON lines glob or folder, whose files polars joins and DuckDB is handed"
        return None
    if read.format != "csv":
        return None
    nulls = options.get("null_values") or []
    if any(value != "" for value in ([nulls] if isinstance(nulls, str) else nulls)):
        return "a CSV file with null_values, which polars reads quoted too and DuckDB is handed"
    if any(_type(name) == "Datetime" for name in (options.get("schema_overrides") or {}).values()):
        return "a CSV file with a Datetime override, which polars makes UTC and DuckDB is handed"
    return None


def has_text(location) -> bool:
    """Whether a file has text to stand for it in SQL (:func:`sql`), though ``data.sql()`` may hand DuckDB what polars reads."""
    return _handed_as(reading_of(location), location, text=True) is None


def handed_name(location) -> str:
    """The name what DuckDB is handed of a file goes by in SQL.

    One per file and its reading, the same each call, so that a source's
    engine keeps one view of it and not one a call.
    """
    import hashlib
    import json

    read = reading_of(location)
    inside = getattr(location, "inside", None)
    files = [str(file) for file in files_of(location.path, read, location.files, location.listed, inside)]
    inside_key = sorted((str(k), str(v)) for k, v in inside.items()) if inside else None
    said = json.dumps([read.format, read.options, sorted(files), inside_key], sort_keys=True, default=str, allow_nan=True)
    return f"chartbook_{read.format}_" + hashlib.sha256(said.encode("utf-8")).hexdigest()[:16]


def arrow_dataset(location):
    """An Arrow IPC file, glob or folder as a pyarrow dataset, for DuckDB to scan.

    DuckDB has no reader of Arrow IPC files of its own; it reads a dataset
    lazily, as it would a file, taking only the columns and rows a query
    asks for. A glob's or a folder's Hive keys below it are columns
    (:func:`_partitions`), of the types and in the places ``data.load()``
    gives them; a key's value is in place of a file's own column of its
    name, as it is in polars' Hive read. A file's path gives none.
    Text is plain ``string``, a dictionary's too: polars writes
    ``string_view``, and the filter DuckDB hands a dataset in a join has no
    kernel for it.

    :raises FileNotFoundError: If there is no file to read.
    """
    import pyarrow as pa
    import pyarrow.dataset as ds

    from chartbook import hashing

    read = reading_of(location)
    inside = getattr(location, "inside", None)
    by_file = _by_location(inside)
    found = [str(file) for file in files_of(location.path, read, location.files, location.listed, inside)]
    if not found:
        raise FileNotFoundError(f"{location.path}: no Arrow IPC file is there yet.")
    kept_apart = _kept_apart(found, inside)
    if kept_apart:
        return _arrow_kept_apart(location, kept_apart)
    path = Path(location.path)
    root = hashing.split_glob(path)[0] if is_glob_pattern(str(path)) and not path.exists() else path if path.is_dir() or by_file else None
    keys = list(_partitions(found, Path(root), by_file)) if root is not None else []
    if not keys:
        schema = ds.dataset(found, format="ipc").schema
        plain = pa.schema([column.with_type(_plain(column.type)) for column in schema], metadata=schema.metadata)
        return ds.dataset(found, format="ipc", schema=plain)
    # Each file's keys as the scan has them, and not as pyarrow would read them from its path: it takes a key above
    # the folder too, and stops at a word its type has no such word for (`said=yes` of a true or false)
    return _arrow_kept_apart(location, [(file, by_file[file] if by_file else Path(file).relative_to(root).as_posix()) for file in found])


def _arrow_kept_apart(location, pairs: list):
    """Arrow IPC files kept apart (:func:`_kept_apart`) as a dataset, each pair's keys given as its partition, not read from where it is."""
    import pyarrow as pa
    import pyarrow.dataset as ds
    import pyarrow.fs as fs

    keys = _keys_of_pairs(pairs, _scan_files(pl.scan_ipc, [pairs[0][0]], hive_partitioning=False).collect_schema())
    loaded = scan_location(location).collect_schema()
    arrow = {key: _arrow_key_type(loaded[key]) for key in keys}
    first = ds.dataset([Path(pairs[0][0]).as_posix()], format="ipc").schema
    fields = {column.name: column.with_type(_plain(column.type)) for column in first}
    fields.update((key, pa.field(key, kind)) for key, kind in arrow.items())
    plain = pa.schema([fields[name] for name in loaded.names()], metadata=first.metadata)
    partitions = []
    for i in range(len(pairs)):
        said = ds.scalar(True)
        for key, (_, values) in keys.items():
            value = values[i]
            field = ds.field(key)
            if value is None:
                said = said & field.is_null()
            else:
                scalar_val = str(value) if arrow[key] == pa.string() else value
                said = said & (field == pa.scalar(scalar_val, type=arrow[key]))
        partitions.append(said)
    return ds.FileSystemDataset.from_paths(
        # Each path with `/`, as pyarrow writes a file's (arrow_dataset)
        [Path(location).as_posix() for location, _ in pairs], schema=plain, format=ds.IpcFileFormat(),
        filesystem=fs.LocalFileSystem(), partitions=partitions,
    )


def _arrow_key_type(dtype):
    """Arrow type for a Hive partition key; wide 128-bit Polars ints and dictionary/categorical types fall back to string."""
    import pyarrow as pa

    wide_kinds = tuple(k for k in (getattr(pl, "Int128", None), getattr(pl, "UInt128", None)) if k is not None)
    if dtype in wide_kinds:
        return pa.string()
    kind = _plain(pl.Series([], dtype=dtype).to_arrow(compat_level=pl.CompatLevel.oldest()).type)
    if pa.types.is_dictionary(kind) or pa.types.is_decimal(kind):
        return pa.string()
    return kind


def _plain(kind):
    """An Arrow type with its views and large kinds as their plain ones, all the way down, a dictionary's values too."""
    import pyarrow as pa

    types = pa.types
    if types.is_string_view(kind) or types.is_large_string(kind):
        return pa.string()
    if types.is_binary_view(kind) or types.is_large_binary(kind):
        return pa.binary()
    if types.is_dictionary(kind):
        return pa.dictionary(kind.index_type, _plain(kind.value_type), kind.ordered)
    if types.is_struct(kind):
        return pa.struct([child.with_type(_plain(child.type)) for child in kind])
    if types.is_fixed_size_list(kind):
        return pa.list_(kind.value_field.with_type(_plain(kind.value_type)), kind.list_size)
    if types.is_list(kind) or types.is_large_list(kind) or _is_list_view(kind):
        return pa.list_(kind.value_field.with_type(_plain(kind.value_type)))
    if types.is_map(kind):
        return pa.map_(_plain(kind.key_type), _plain(kind.item_type))
    return kind


def _is_list_view(kind) -> bool:
    """Whether a type is a list view, in a pyarrow that has them."""
    import pyarrow as pa

    return any(getattr(pa.types, check, lambda _: False)(kind) for check in ("is_list_view", "is_large_list_view"))
