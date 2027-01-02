"""``chartbook export tex``: a pipeline's values and exhibits as LaTeX macros a paper ``\\input``s.

The file written defines these commands:

- ``\\cbval{claim/fit}{r2}``: a value, as its raw number or as LaTeX-escaped
  text. Purely expandable, so it works inside ``siunitx``'s ``\\num{...}``,
  ``tabularx``, ``\\caption``, ``\\footnote`` and ``beamer``. Each argument
  is read with ``\\detokenize``, so a ``:`` that ``babel`` makes active, or
  a ``_`` that ``\\usepackage{underscore}`` does, names the same value under
  pdfLaTeX, XeLaTeX and LuaLaTeX. A name the file does not hold stops the
  build with ``\\PackageError``.
- ``\\cbcheck{value}{ref}``, inside ``\\cbtable`` alone and only where the
  paper has not defined it: the value as written, so a ``.tex`` table that
  ``\\cbtable`` includes compiles, and a paper may still define its own
  ``\\cbcheck`` after it inputs the export.
- ``\\cbtable[opts]{name}`` and ``\\cbchart[opts]{name}``: an exhibit, by a
  path relative to the paper: ``\\input`` for a ``.tex`` file,
  ``\\includegraphics[opts]`` (from ``graphicx``) for a ``.pdf``, ``.png``,
  ``.eps`` or ``.jpg``, its ``preview_path`` where its own file is not one of
  those, and a ``\\PackageError`` saying so where neither is. A table of
  data alone (a ``.csv`` or ``.toml`` ``path``) has no ``\\cbtable``: its
  values are what is exported, and it is said only when the paper cites it.
- ``\\cbfigure[opts]{name}``: a chart as a whole figure: its ``name`` as the
  caption, ``\\label{fig:name}``, the picture, and under it ``\\cbnotes{name}``:
  its ``caption`` as a note, and the line of its sources
  (:mod:`chartbook.sourcing`). In a figure of the paper's own,
  ``\\cbchart`` and ``\\cbnotes`` are those two parts. Each takes
  ``claim/<name>`` too: the chart that a claim is shown by, with the limits
  that the claim gives it (:mod:`chartbook.shown`).

Values: every claim and structured table of the pipeline, under
``claim/<name>`` and ``table/<name>``, and every one of another pipeline that
the paper cites (``\\cbval`` or ``\\cbcheck``) under the name it is cited by,
read from the lockfile's pins as ``chartbook.claims.load`` reads them. Of a
chart, which has thousands of points, only those the paper cites.

The charts written as text in ``chartbook.toml`` are drawn first
(:mod:`chartbook.textcharts`): a paper is often compiled inside the build,
before ``chartbook run`` would draw them.

The file needs e-TeX (``\\ifcsname``), as every engine in use has. It
changes ``@``'s catcode while it is read and puts it back as it found it.
"""

from __future__ import annotations

import contextlib
import os
import re
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator, Optional, Union

from chartbook import _say, looking, shown, units
from chartbook.errors import DependencyNotDeclaredError
from chartbook.replacing import replace_when_let

#: The files LaTeX includes: ``\\input`` the first, ``\\includegraphics`` the rest
TEX_SUFFIXES = (".tex",)
GRAPHIC_SUFFIXES = (".pdf", ".png", ".eps", ".jpg", ".jpeg")
#: What a path written into a macro cannot hold
_UNSAFE_PATH = re.compile(r"[%#{}\\~^&$\s]")
_CBVAL_RE = re.compile(r"\\cbval(?:link)?\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_CBTABLE_RE = re.compile(r"\\cbtable\s*(?:\[[^\[\]{}]*\])?\s*\{([^{}]*)\}")
_WITH_NOTES_RE = re.compile(r"\\cb(?:figure|notes)\s*(?:\[[^\[\]{}]*\])?\s*\{([^{}]*)\}")
_CHART_RE = re.compile(r"\\cb(?:chart|figure|notes)\s*(?:\[[^\[\]{}]*\])?\s*\{([^{}]*)\}")
#: A table whose own file is one of these is data alone: ``\\cbtable`` has nothing to include for it
DATA_SUFFIXES = (".csv", ".toml")


@dataclass
class ExportReport:
    """What ``chartbook export tex`` wrote, and what it could not."""

    output: Path
    relative_to: Path
    values: int = 0
    exhibits: int = 0
    warnings: list[str] = field(default_factory=list)
    #: The file held these bytes already, and was left as it was
    unchanged: bool = False


#: Characters that LaTeX's first font encoding (OT1) has at another place, or that pdfLaTeX does not know: what gives each in every engine
_OTHER_IN_LATEX = {
    "<": r"\textless{}", ">": r"\textgreater{}", "|": r"\textbar{}",
    **{one: rf"\ensuremath{{{name}}}" for one, name in {
        "≤": r"\leq", "≥": r"\geq", "≠": r"\neq", "≈": r"\approx", "−": "-", "→": r"\rightarrow", "∞": r"\infty", "∆": r"\Delta", "Δ": r"\Delta",
        "Σ": r"\Sigma", "Ω": r"\Omega", "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\varepsilon", "θ": r"\theta",
        "λ": r"\lambda", "μ": r"\mu", "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma", "τ": r"\tau", "φ": r"\varphi", "χ": r"\chi", "ω": r"\omega",
    }.items()},
}


def _latex_text(text: str) -> str:
    """*text* as LaTeX writes it: each character LaTeX gives a meaning escaped, ``#`` as ``\\#`` inside a macro body, and straight quotes as a pair."""
    out = []
    # every line or page break and other control character is a space: one would end TeX's line inside a \def
    for ch in "".join(" " if ord(c) < 32 or c in "\x7f\x85\u2028\u2029" else c for c in text.replace("\r\n", " ")):
        if ch == "\\":
            out.append(r"\textbackslash{}")
        elif ch in "&%$#_{}":
            out.append("\\" + ch)
        elif ch == "~":
            out.append(r"\textasciitilde{}")
        elif ch == "^":
            out.append(r"\textasciicircum{}")
        elif ch in _OTHER_IN_LATEX:
            out.append(_OTHER_IN_LATEX[ch])
        elif ch == '"':
            out.append("``" if not out or out[-1][-1:] in (" ", "(", "[") else "''")
        else:
            out.append(ch)
    return "".join(out)


def render_value(value: Any) -> Optional[str]:
    """A stored value as ``\\cbval`` gives it: a number as Python writes it, without the noise of binary arithmetic
    (``310.4`` for a stored ``310.40000000000003``: a paper prints what stands here), a date in ISO, text escaped; None for a list or nothing."""
    if value is None or isinstance(value, (list, tuple, dict)):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, float):
        return repr(units._without_noise(value))
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return _latex_text(str(value))


def iter_parts(data) -> Iterator[tuple[str, Any]]:
    """Every ``#part`` a claim or a table holds a value at, with the value: what ``\\cbval`` can name."""
    from chartbook.claims import ClaimGroup, ClaimValue, ClaimVector

    table = getattr(data, "table", None)
    if table is not None:
        key_cols = set(table.key_cols or [table.key_col])
        for row_key in table:
            for col in table.columns:
                if col in key_cols:
                    continue
                yield f"{row_key}/{col}", table.get_cell(row_key, col).value
        return

    def walk(prefix: str, item) -> Iterator[tuple[str, Any]]:
        if isinstance(item, ClaimGroup):
            for key in item:
                yield from walk(f"{prefix}/{key}", item[key])
        elif isinstance(item, ClaimVector):
            keys = list(item.values) if item.is_labeled else [str(i) for i in range(len(item))]
            for key in keys:
                yield f"{prefix}/{key}", item[key].value
        elif isinstance(item, ClaimValue):
            yield prefix, item.value
            for sub in ("se", "p_value", "n", "note"):
                if getattr(item, sub) is not None:
                    yield f"{prefix}/{sub}", getattr(item, sub)
            if item.ci is not None:
                yield f"{prefix}/ci/0", item.ci[0]
                yield f"{prefix}/ci/1", item.ci[1]

    for key, item in getattr(data, "items", {}).items():
        yield from walk(key, item)


def _paper_text(tex_files: list[Path]) -> Iterator[str]:
    """Each file's text as TeX reads it: a ``%`` comment (and not ``\\%``) taken out."""
    from chartbook.texir import _strip_comments

    for path in tex_files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        yield _strip_comments(text.replace("\r\n", "\n").replace("\r", "\n"))


def _is_an_export(path: Path) -> bool:
    """Whether *path* is a file ``chartbook export tex`` wrote, under this name or another."""
    try:
        with open(path, "rb") as file:
            return file.read(64).startswith(b"% Written by `chartbook export tex`")
    except OSError:
        return False


def _cited(texts: list[str], hits: list) -> list[str]:
    """The assets the paper's ``\\cbval`` and ``\\cbcheck`` name, as written, in the order first written.

    :param texts: The paper's files (:func:`_paper_text`).
    :param hits: Their ``\\cbcheck`` citations, with those of every file they read in.
    """
    from chartbook import claims as claims_mod
    from chartbook.texir import unescape_ref

    written: dict[str, None] = {}
    for text in texts:
        for m in _CBVAL_RE.finditer(text):
            if not claims_mod._TEX_PARAMETER.search(m.group(1)):  # in a macro's definition: it names nothing yet
                written.setdefault(unescape_ref(m.group(1)), None)
    for hit in hits:
        if hit.raw_ref:
            written.setdefault(hit.raw_ref.split("#", 1)[0].strip(), None)
    return list(written)


def _cited_points(texts: list[str], hits: list) -> dict[str, set]:
    """Each chart whose points the paper cites, as written, with the points: ``{"chart/yields": {"dgs10/2026-12-31"}}``."""
    from chartbook.texir import unescape_ref

    found: dict[str, set] = {}
    written = [(unescape_ref(m.group(1)), m.group(2)) for text in texts for m in _CBVAL_RE.finditer(text)]
    for hit in hits:
        if hit.raw_ref and "#" in hit.raw_ref:
            written.append(tuple(hit.raw_ref.split("#", 1)))  # type: ignore[arg-type]
    for asset, part in written:
        if "chart/" in asset:
            found.setdefault(asset.strip(), set()).add(part.strip())
    return found


def _cited_tables(texts: list[str]) -> set[str]:
    """The names the paper's ``\\cbtable`` gives."""
    return {m.group(1).strip() for text in texts for m in _CBTABLE_RE.finditer(text)}


def _undeclared_said(undeclared: dict) -> list[str]:
    """What is said of the pipelines that a paper cites and chartbook.toml does not declare: one message for those that can be declared now, and one for each other.

    :param undeclared: Each with its :class:`~chartbook.errors.DependencyNotDeclaredError` and what is cited of it.
    """
    known = {pipeline: (error.to_add, cited) for pipeline, (error, cited) in undeclared.items() if error.to_add}
    said = [
        f"{cited[0]}: cited in the paper and not exported: {error}" for pipeline, (error, cited) in undeclared.items() if pipeline not in known
    ]
    if known:
        one = len(known) == 1
        said.append("\n".join([
            f"the paper cites {'a pipeline' if one else f'{len(known)} pipelines'} that chartbook.toml does not declare, "
            f"so what it cites of {'it' if one else 'them'} is not exported:",
            *(f"  {pipeline}: {_say.a_few((ref.split(':', 1)[-1] for ref in cited), 3)}" for pipeline, (_, cited) in known.items()),
            f"To declare {'it' if one else 'them'}:", *(f"  {to_add}" for to_add, _ in known.values()),
        ]))
    return said


def _load(ref_text: str, base: Path):
    from chartbook import claims as claims_mod
    from chartbook import tables as tables_mod
    from chartbook.refs import parse_asset_ref

    ref = parse_asset_ref(ref_text, require_kind=True)
    if ref.kind == "table":
        return tables_mod.load(ref_text, project_dir=base)
    if ref.kind == "claim":
        return claims_mod.load(ref_text, project_dir=base)
    if ref.kind == "chart":
        from chartbook import charts as charts_mod

        return charts_mod.load(ref_text, project_dir=base)
    raise ValueError(f"{ref_text!r} names a {ref.kind}; \\cbval reads claims, tables and charts")


def _draw_its_charts(base: Path, manifest: Mapping[str, Any], warnings: list[str]) -> set[str]:
    """Draw the charts that are written as text, each by itself, and give those that are left out of the export, each of which is said.

    One that cannot be drawn of its data is left out: its files are of
    other data, and a paper would print them without a word. Where the
    data are not on this computer and the chart is, it is taken as it is.
    """
    from chartbook import chartstyle, textcharts

    left_out = set()
    names = textcharts.names_in(manifest)
    if names:
        chartstyle.of_project(manifest, base)  # a style that cannot be read is no reason to leave every chart out of the paper, and stops here
    for name in names:
        try:
            textcharts.draw(base, [name], manifest=manifest)
        except (ValueError, OSError, ModuleNotFoundError) as error:
            there = isinstance(error, textcharts.DataNotThereError) and all((base / one).is_file() for one in textcharts.paths_of(name))
            warnings.append(f"{error}{chr(10) if chr(10) in str(error) else ' '}The chart is exported as it was drawn before." if there else str(error))
            if not there:
                left_out.add(name)
    return left_out


def _title_of(name: str, manifest: Mapping[str, Any]) -> str:
    said = manifest["charts"][name].get("name")
    return said if isinstance(said, str) and said.strip() else name


def _figure_begins(name: str, title: str) -> str:
    return r"\expandafter\def" + _csname("cb@figure@", name) + r"#1{\begin{figure}\centering\caption{" + _latex_text(title) + r"}\label{fig:" + name + "}"


def words_of(name: str, macro: str, manifest: Mapping[str, Any], base: Path) -> tuple[str, str]:
    """How the line of a chart's ``cbfigure`` or ``cbnotes`` begins and ends in an export of today: all its words, and not where its picture is.

    Of a chart as a claim shows it, and then of its ``cbchart`` too, what its picture was drawn of is in the line, as a
    comment (:func:`chartbook.shown.noted_in_a_paper`): only the export draws that picture, and a run does not.
    """
    if shown.named_in_a_paper(name):
        title, note, sources = shown.words_in_a_paper(name, manifest, base)
        under, ending = _under(note, sources), "% " + shown.noted_in_a_paper(name, manifest, base)
        if macro == "cbchart":
            return r"\expandafter\def" + _csname("cb@chart@", name) + "#1{", "}" + ending
    else:
        title, under, ending = _title_of(name, manifest), _notes_of(name, manifest, base)[0], ""
    if macro == "cbnotes":
        whole = r"\expandafter\def" + _csname("cb@notes@", name) + "{" + under + "}"
        return whole, whole
    return _figure_begins(name, title), under + "\\end{figure}}" + ending


def _notes_of(name: str, manifest: Mapping[str, Any], base: Path) -> tuple[str, Optional[str]]:
    """What ``\\cbnotes`` puts under a chart, its caption as a note and then its sources, each on a line; and its line of sources, None where nothing says them."""
    from chartbook.sourcing import sources_line

    caption = manifest["charts"][name].get("caption")
    sources = sources_line("chart", name, manifest, base)
    return _under(caption, sources), sources


def _under(caption: object, sources: Optional[str]) -> str:
    lines = [*([f"Note: {caption.strip()}"] if isinstance(caption, str) and caption.strip() else []), *([sources] if sources else [])]
    return r"{\par\smallskip\footnotesize\raggedright " + r"\par ".join(map(_latex_text, lines)) + r"\par}" if lines else ""


def _shown_by_claims(names: Iterable[str], manifest: Mapping[str, Any], base: Path, rel_dir: Path, warnings: list[str]) -> Iterator[str]:
    """The lines of the export for each chart that the paper prints as a claim shows it (``\\cbfigure{claim/slope}``), which is drawn here."""
    for name in names:
        try:
            title, note, sources = shown.words_in_a_paper(name, manifest, base)
            path, absolute = _written_path(shown.draw_for_a_paper(name, manifest, base), rel_dir)
            noted = "% " + shown.noted_in_a_paper(name, manifest, base) + "\n"
        except (ValueError, OSError, ModuleNotFoundError) as error:
            warnings.append(f"{name}: {error}")
            continue  # LaTeX stops at it, as at any name that is not in the export
        if absolute:
            warnings.append(f"{name}: no relative path leads to {path}, so it is written absolute")
        if sources is None:
            warnings.append(f"{name}: nothing says the sources of its chart: give its dataframe `sources`, or the chart a `sources_line`")
        body = r"\if\relax\detokenize{#1}\relax\includegraphics[width=\linewidth]{" + path + r"}\else\includegraphics[#1]{" + path + r"}\fi"
        under = _under(note, sources)
        yield r"\expandafter\def" + _csname("cb@chart@", name) + "#1{" + body + "}" + noted
        yield r"\expandafter\def" + _csname("cb@notes@", name) + "{" + under + "}\n"
        yield _figure_begins(name, title) + body + under + "\\end{figure}}" + noted


def _written_path(target: Path, relative_to: Path) -> tuple[str, bool]:
    """*target* as the export writes it, with forward slashes: relative to *relative_to*; and whether it had to be absolute.

    On Windows no relative path leads from one drive to another (a paper on
    ``D:``, the pipeline on ``C:``): the absolute path is written then.
    """
    try:
        return Path(os.path.relpath(target, relative_to)).as_posix(), False
    except ValueError:
        return target.as_posix(), True


def _exhibit(
    entry: dict, base: Path, relative_to: Path, notes: Optional[list] = None
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """``(how, path, why not)``: how LaTeX includes an exhibit (``input`` or ``graphic``) and by what path, or why it cannot.

    A path that could not be made relative to *relative_to* is written
    absolute, and said in *notes*.
    """
    for key in ("path", "preview_path"):
        rel = entry.get(key)
        if not isinstance(rel, str) or not rel.strip():
            continue
        suffix = Path(rel).suffix.lower()
        how = "input" if suffix in TEX_SUFFIXES else ("graphic" if suffix in GRAPHIC_SUFFIXES else None)
        if how is None:
            continue
        written, absolute = _written_path((base / rel).resolve(), relative_to)
        if _UNSAFE_PATH.search(written):
            return None, None, f"its path {written!r} holds a character LaTeX reads as a command"
        if absolute and notes is not None:
            notes.append(
                f"its file is written as {written}, an absolute path: it is on another drive than {relative_to}, "
                "so no relative path leads to it, and the paper compiles only on this machine"
            )
        return how, written, None
    shown = entry.get("path") if isinstance(entry.get("path"), str) else "(none)"
    return None, None, f"LaTeX cannot include {shown}. Give it a preview_path that is a .pdf, .png, .eps or .jpg file."


class CatalogAddressError(ValueError):
    """What was given as the catalog's address is none that a link can open.

    ``folder`` is the folder on this computer that it names, "" where it
    names none; ``whole`` is the address with the ``https://`` that was left
    out, "" where nothing else is missing.
    """

    def __init__(self, said: str, *, folder: str = "", whole: str = ""):
        super().__init__(said)
        self.folder, self.whole = folder, whole


def _to_the_site(address: str) -> str:
    """The address of the catalog's site, from that of one of its own pages: links are added to its end, so without ``index.html`` (and what is asked of it) and what a ``#`` begins."""
    parsed = urllib.parse.urlsplit(address)
    path = re.sub(r"/index\.html?/*$", "", parsed.path, flags=re.IGNORECASE)
    query = parsed.query if path == parsed.path else ""
    return parsed._replace(path=path.rstrip("/"), query=query, fragment="").geturl()


def _validate_catalog_url(catalog_url: str) -> str:
    """*catalog_url* without a slash at its end (:func:`_to_the_site`). :raises CatalogAddressError: Where it is no address on the web."""
    cleaned = catalog_url.strip()
    if not cleaned:
        raise CatalogAddressError("The catalog's address is empty. Give it whole, such as https://example.org/catalog.")
    shown = units._in_quotes(cleaned)
    parsed: Optional[urllib.parse.SplitResult]
    try:
        parsed = urllib.parse.urlsplit(cleaned)
    except ValueError:  # http://[::1
        parsed = None
    whole = re.match(r"https?:", cleaned, re.IGNORECASE)
    host = re.match(r"(?:[^\s/?#@]+@)?(localhost|\[[0-9A-Fa-f:.]+\]|\d+(?:\.\d+){3}|[\w-]+(?:\.[\w-]+)*\.(?!html?\b)[A-Za-z]{2,})(:\d+)?(?=[/?#]|\Z)", cleaned, re.IGNORECASE)
    if whole or (host and not os.path.exists(cleaned)):
        if any((ord(c) < 32 or ord(c) == 127) and not c.isspace() for c in cleaned):
            raise CatalogAddressError(f"A catalog's address has no control characters in it, and {shown} does.")
    if whole:
        if any(c.isspace() for c in cleaned):
            raise CatalogAddressError(f"A catalog's address has no space in it, and {shown} does.")
        if parsed is None or not parsed.netloc:
            raise CatalogAddressError(f"A catalog's address is whole, such as https://example.org/catalog, and {shown} is not.")
        return _to_the_site(cleaned)
    said = f"A catalog's address begins with http:// or https://, and {shown} does not"
    scheme = re.match(r"([A-Za-z][A-Za-z0-9+.-]+):(?!\d)", cleaned)  # C:\docs is a folder, and localhost:8000 a host with its port
    if scheme and scheme[1].lower() != "file":
        raise CatalogAddressError(f"{said}.")
    if host and not re.search(r"\s", cleaned) and not os.path.exists(cleaned):
        # A computer by its number, with a port, is one that somebody serves the site from: that has no certificate
        here = host[1].lower() in ("localhost", "[::1]") or host[1].startswith("127.") or (host[2] and re.match(r"\[|[\d.]+$", host[1]))
        raise CatalogAddressError(f"{said}.", whole=_to_the_site(f"{'http' if here else 'https'}://{cleaned}"))
    raise CatalogAddressError(
        f"{said}: a PDF cannot open a folder on this computer.", folder=urllib.request.url2pathname(parsed.path) if scheme and parsed else os.path.expanduser(cleaned)
    )


def catalog_asset_url(
    catalog_url: str,
    canonical_ref: str,
    *,
    default_kind: Optional[str] = None,
    deps: Optional[Mapping[str, Any]] = None,
) -> str:
    """Return the React catalog URL for *canonical_ref* under *catalog_url*."""
    from chartbook.refs import parse_asset_ref
    from chartbook.writers.sphinx import _REACT_SEGMENT, _slug

    base = _validate_catalog_url(catalog_url)
    ref = parse_asset_ref(canonical_ref, require_kind=default_kind is None)
    if not ref.pipeline_id:
        raise ValueError(f"Canonical reference {canonical_ref!r} must include a pipeline ID.")
    target_pipe = ref.pipeline_id
    if deps and isinstance(deps.get(target_pipe), Mapping):
        dep_entry = deps[target_pipe]
        pinned_from = dep_entry.get("pinned_from")
        loc_pipe = (dep_entry.get("location") or {}).get("pipeline") if isinstance(dep_entry.get("location"), Mapping) else None
        if isinstance(pinned_from, str) and pinned_from:
            target_pipe = pinned_from
        elif isinstance(loc_pipe, str) and loc_pipe:
            target_pipe = loc_pipe
    kind_key = (ref.kind or default_kind or "").lower()
    seg = _REACT_SEGMENT.get(kind_key)
    if not seg:
        raise ValueError(f"Unsupported asset kind {kind_key!r} in {canonical_ref!r}.")
    url = f"{base}/#/p/{_slug(target_pipe)}/{seg}/{urllib.parse.quote(ref.name, safe='')}"
    if ref.part:
        url += f"?part={urllib.parse.quote(ref.part, safe='/')}"
    return url


def _tex_url(url: str) -> str:
    """Escape ``#`` and ``%`` in *url* for safe storage inside a LaTeX ``\\def`` and use in ``\\href``."""
    return url.replace("\\", r"\textbackslash{}").replace("%", r"\%").replace("#", r"\#")


def _qualify_for_url(raw_ref: str, pipeline_id: str, deps: dict[str, Any], known_ids: set[str]) -> Optional[str]:
    from chartbook.crosslinks import qualify_ref
    from chartbook.refs import parse_asset_ref

    try:
        ref = parse_asset_ref(raw_ref, require_kind=True)
    except ValueError:
        return None
    qref, err = qualify_ref(ref, pipeline_id, deps, known_ids)
    if err or qref is None or not qref.pipeline_id:
        return None
    return str(qref)


def _csname(prefix: str, *names: str) -> str:
    return r"\csname " + prefix + "@".join(r"\detokenize{" + n + "}" for n in names) + r"\endcsname"


HEADER = r"""% Written by `chartbook export tex`: values and exhibits of {pipeline}. Do not edit; export again.
% \cbval{{claim/<name>}}{{<part>}} gives a value; \cbtable[<opts>]{{<name>}} and \cbchart[<opts>]{{<name>}}
% an exhibit (\includegraphics needs \usepackage{{graphicx}}). Paths are relative to {relative_to}.
% \cbfigure[<opts>]{{<name>}} is a chart as a whole figure, with its caption, \label{{fig:<name>}}, note and sources;
% \cbnotes{{<name>}} is the note and the sources alone, for a figure of your own.
\edef\cbexportrestoreat{{\catcode64=\the\catcode64\relax}}
\catcode64=11\relax
"""

MACROS = r"""\newif\ifcbLinks
{links_flag}
\newif\ifcbUnderline
{underline_flag}
% A line under a link, a word at a time, so that a long one still breaks; in a formula, under the whole.
% In text it takes no room (\smash): the paper has the same lines and pages with it and without.
% Your own look: \renewcommand\cbLinkStyle[1]{{...}} after this file.
\protected\def\cb@underword#1{{\leavevmode\begingroup\sbox0{{#1}}%
  \rlap{{\smash{{\vrule width\wd0 height-.2ex depth\dimexpr.2ex+.4pt\relax}}}}\box0\endgroup}}
\def\cb@underwords#1 #2\cb@end{{%
  \if\relax\detokenize{{#1}}\relax\else\cb@underword{{#1}}\fi
  \if\relax\detokenize{{#2}}\relax\else\space\cb@underwords#2\cb@end\fi}}
\def\cb@ifmath#1$#2\cb@end{{\if\relax\detokenize{{#2}}\relax\expandafter\@secondoftwo\else\expandafter\@firstoftwo\fi}}
\def\cb@ifparen#1\(#2\cb@end{{\if\relax\detokenize{{#2}}\relax\expandafter\@secondoftwo\else\expandafter\@firstoftwo\fi}}
\protected\def\cb@underline#1{{\ifmmode\underline{{#1}}\else
  \cb@ifmath#1$\cb@end{{\cb@underword{{#1}}}}{{\cb@ifparen#1\(\cb@end{{\cb@underword{{#1}}}}{{\cb@underwords#1 \cb@end}}}}\fi}}
\newcommand\cbLinkStyle[1]{{\ifcbUnderline\cb@underline{{#1}}\else#1\fi}}
\AtBeginDocument{{\ifdefined\pdfstringdefDisableCommands
  \pdfstringdefDisableCommands{{\let\cbLinkStyle\@firstofone}}\fi}}
\newcommand\cb@href[2]{{%
  \ifcbLinks\ifdefined\href\href{{#1}}{{\cbLinkStyle{{#2}}}}\else#2\fi\else#2\fi}}
% Links asked for, and no package to make them: the paper says so as it is compiled, and prints the numbers
\AtBeginDocument{{\ifcbLinks\ifdefined\href\else\PackageWarningNoLine{{chartbook}}{{%
  No number is linked: add \string\usepackage{{hyperref}} to the preamble}}\fi\fi}}
\newcommand\cbval[2]{{%
  \ifcsname cb@val@\detokenize{{#1}}@\detokenize{{#2}}\endcsname
    \expandafter\@firstoftwo\else\expandafter\@secondoftwo\fi
  {{\csname cb@val@\detokenize{{#1}}@\detokenize{{#2}}\endcsname}}%
  {{\PackageError{{chartbook}}{{No value \detokenize{{#2}} of \detokenize{{#1}} in the export}}{{Export again with chartbook export tex, or check the name.}}}}}}
\newcommand\cbvallink[2]{{%
  \ifcsname cb@url@\detokenize{{#1}}@\detokenize{{#2}}\endcsname
    \expandafter\cb@href\expandafter{{\csname cb@url@\detokenize{{#1}}@\detokenize{{#2}}\endcsname}}{{\cbval{{#1}}{{#2}}}}%
  \else\cbval{{#1}}{{#2}}\fi}}
% An address is of a value, whatever the citation asks of it: ?tol=0.01, ?as=bps
\def\cb@noquery#1?#2\cb@end{{#1}}
\newcommand\cbchecklink[2]{{%
  \ifcsname cb@url@\expandafter\cb@noquery\detokenize{{#2}}?\cb@end\endcsname
    \expandafter\cb@href\expandafter{{\csname cb@url@\expandafter\cb@noquery\detokenize{{#2}}?\cb@end\endcsname}}{{#1}}%
  \else#1\fi}}
\AtBeginDocument{{\providecommand\cbcheck[2]{{\cbchecklink{{#1}}{{#2}}}}}}
\newcommand\cbtable[2][]{{%
  \ifcsname cb@table@\detokenize{{#2}}\endcsname
    \expandafter\@firstoftwo\else\expandafter\@secondoftwo\fi
  {{\begingroup{table_cbcheck}\csname cb@table@\detokenize{{#2}}\endcsname{{#1}}\endgroup}}%
  {{\PackageError{{chartbook}}{{No table \detokenize{{#2}} in the export}}{{Export again with chartbook export tex, or check the name.}}}}}}
% A picture needs the package that prints one. Without it LaTeX names a command that nobody typed
\def\cb@pictures{{\ifdefined\includegraphics\else\PackageError{{chartbook}}{{A chart needs \string\usepackage{{graphicx}} in the preamble}}{{Add it above \string\begin{{document}}.}}\fi}}
\newcommand\cbchart[2][]{{\cb@pictures
  \ifcsname cb@chart@\detokenize{{#2}}\endcsname
    \expandafter\@firstoftwo\else\expandafter\@secondoftwo\fi
  {{\csname cb@chart@\detokenize{{#2}}\endcsname{{#1}}}}%
  {{\PackageError{{chartbook}}{{No chart \detokenize{{#2}} in the export.\MessageBreak
  A claim's chart is in it where a paper of tex\string_files prints it}}{{Export again with chartbook export tex, or check the name.}}}}}}
\newcommand\cbfigure[2][width=\linewidth]{{\cb@pictures
  \ifcsname cb@figure@\detokenize{{#2}}\endcsname
    \expandafter\@firstoftwo\else\expandafter\@secondoftwo\fi
  {{\csname cb@figure@\detokenize{{#2}}\endcsname{{#1}}}}%
  {{\PackageError{{chartbook}}{{No chart \detokenize{{#2}} in the export.\MessageBreak
  A claim's chart is in it where a paper of tex\string_files prints it}}{{Export again with chartbook export tex, or check the name.}}}}}}
\newcommand\cbnotes[1]{{%
  \ifcsname cb@notes@\detokenize{{#1}}\endcsname
    \expandafter\@firstoftwo\else\expandafter\@secondoftwo\fi
  {{\csname cb@notes@\detokenize{{#1}}\endcsname}}%
  {{\PackageError{{chartbook}}{{No chart \detokenize{{#1}} in the export.\MessageBreak
  A claim's chart is in it where a paper of tex\string_files prints it}}{{Export again with chartbook export tex, or check the name.}}}}}}
"""


@looking.fetches()
def export_tex(
    project_dir: Union[str, Path],
    output: Union[str, Path],
    *,
    relative_to: Optional[Union[str, Path]] = None,
    catalog_url: Optional[str] = None,
    underline_links: bool = False,
) -> ExportReport:
    """Write the ``.tex`` file of macros (module docstring) for the pipeline in *project_dir* to *output*.

    *relative_to* is the folder the paper is compiled from, which exhibit paths
    are written against: by default the folder of the first ``[project]
    tex_files`` file, else the output's folder.

    *underline_links* draws a line under each number that is linked to the
    catalog at *catalog_url*: a PDF shows a link in no other way than the
    colour that the paper gives it. :raises ValueError: Without a *catalog_url*.
    """
    if underline_links and catalog_url is None:
        raise ValueError("--underline-links needs --catalog-url: without it the paper has no link to underline.")
    from chartbook import claims as claims_mod
    from chartbook import textcharts
    from chartbook.manifest import load_manifest
    from chartbook.sourcing import sources_behind

    base = Path(project_dir).resolve()
    norm_catalog = _validate_catalog_url(catalog_url) if catalog_url is not None else None
    manifest = load_manifest(base)
    pipeline_id = (manifest.get("project") or {}).get("id") or base.name
    out = Path(output)
    if not out.is_absolute():
        out = (Path.cwd() / out).resolve()
    tex_files = claims_mod.tex_scan_paths(manifest, base)
    # The export itself is no part of the paper: its own comments name \cbval{claim/<name>}
    scanned = [path for path in tex_files if path.resolve() != out.resolve()]
    # And every file the paper reads in: a section's citations need their values too
    read: list[Path] = []
    claims_mod.scan_tex_cbchecks(scanned, root_dir=base, read=read)
    scanned = [path for path in read if path.resolve() != out.resolve() and not _is_an_export(path)]
    patterns = (manifest.get("project") or {}).get("tex_files") or []
    paper_dir = tex_files[0].parent if patterns and tex_files else None
    warnings: list[str] = []
    if relative_to is not None:
        rel_dir = Path(relative_to).resolve()
    elif paper_dir is not None:
        rel_dir = paper_dir
        if out.parent != paper_dir:
            warnings.append(
                f"exhibit paths are written relative to {paper_dir}, the folder of the first tex_files file, "
                f"not to {out.parent}, where the export is: give --relative-to if the paper is compiled elsewhere"
            )
    else:
        rel_dir = out.parent
    report = ExportReport(output=out, relative_to=rel_dir, warnings=warnings)

    undrawn = _draw_its_charts(base, manifest, warnings)
    values: dict[tuple[str, str], str] = {}
    texts, hits = list(_paper_text(scanned)), claims_mod.scan_tex_cbchecks(scanned, follow_inputs=False)
    cited_points = _cited_points(texts, hits)

    def add(asset: str, data) -> None:
        if asset in cited_points:  # a chart, whose points are many: those the paper cites, each as it is written there
            for part in sorted(cited_points[asset]):
                with contextlib.suppress(KeyError, ValueError):  # no such point: the check says so, and LaTeX stops there
                    values.setdefault((asset, part), str(render_value(data.get_part(part).value)))
            return
        for part, value in iter_parts(data):
            text = render_value(value)
            if text is not None:
                values.setdefault((asset, part), text)

    for name, entry in (manifest.get("claims") or {}).items():
        try:
            add(f"claim/{name}", claims_mod.load(f"claim/{name}", project_dir=base))
        except Exception as err:  # noqa: BLE001 - one unreadable claim is said, and the rest written
            warnings.append(f"claim/{name}: not exported: {err}")
    for name, entry in (manifest.get("tables") or {}).items():
        if entry.get("_tier") == 1:
            continue
        try:
            from chartbook import tables as tables_mod

            add(f"table/{name}", tables_mod.load(f"table/{name}", project_dir=base))
        except Exception as err:  # noqa: BLE001
            warnings.append(f"table/{name}: not exported: {err}")
    undeclared: dict = {}  # each pipeline once, however much of it the paper cites
    for written in _cited(texts, hits):
        if any(asset == written for asset, _part in values) or written in {f"chart/{name}" for name in undrawn}:
            continue
        try:
            add(written, _load(written, base))
        except DependencyNotDeclaredError as err:
            undeclared.setdefault(err.pipeline, (err, []))[1].append(written)
        except Exception as err:  # noqa: BLE001 - the paper then stops at it, with \PackageError
            warnings.append(f"{written}: cited in the paper and not exported: {err}")
    warnings += _undeclared_said(undeclared)

    lines = [HEADER.format(pipeline=pipeline_id, relative_to=rel_dir)]
    url_defs: dict[str, str] = {}
    deps: dict[str, Any] = {}
    known_ids: set[str] = {pipeline_id}
    if norm_catalog is not None:
        from chartbook.reviews import with_pinned_ids

        deps = with_pinned_ids(manifest.get("dependencies") or {}, base)
        known_ids.update(deps)
    for (asset, part), text in values.items():
        lines.append(r"\expandafter\def" + _csname("cb@val@", asset, part) + "{" + text + "}\n")
        if norm_catalog is not None:
            q = _qualify_for_url(f"{asset}#{part}", pipeline_id, deps, known_ids)
            if q:
                url = _tex_url(catalog_asset_url(norm_catalog, q))
                url_defs[f"{asset}@{part}"] = url
                url_defs[f"{asset}#{part}"] = url
                escaped_ref = f"{asset}\\#{part}".replace("_", r"\_")
                url_defs[f"{asset}\\#{part}"] = url
                url_defs[escaped_ref] = url
    if norm_catalog is not None:
        for hit in claims_mod.scan_tex_cbchecks(scanned, follow_inputs=False):
            if hit.raw_ref and hit.raw_ref not in url_defs:
                q = _qualify_for_url(hit.raw_ref, pipeline_id, deps, known_ids)
                if q:
                    url = _tex_url(catalog_asset_url(norm_catalog, q))
                    url_defs[hit.raw_ref] = url
                    if "#" in hit.raw_ref:
                        a, p = hit.raw_ref.split("#", 1)
                        url_defs[f"{a}\\#{p}"] = url
                        url_defs[f"{a}\\#{p}".replace("_", r"\_")] = url
        for key, url in url_defs.items():
            lines.append(r"\expandafter\def" + _csname("cb@url@", key) + "{" + url + "}\n")
    report.values = len(values)

    cited_tables = _cited_tables(texts)
    noted = {m.group(1).strip() for text in texts for m in _WITH_NOTES_RE.finditer(text)}
    for section, prefix in (("tables", "cb@table@"), ("charts", "cb@chart@")):
        for name, entry in (manifest.get(section) or {}).items():
            notes: list[str] = []
            how, path, why = _exhibit(entry, base, rel_dir, notes)
            noun = section[:-1]
            if section == "charts" and name in undrawn:
                how, why = None, "it is not drawn: chartbook charts draw says why"
            warnings.extend(f"{noun}/{name}: {note}" for note in notes)
            own = entry.get("path") if isinstance(entry.get("path"), str) else ""
            if how is None and section == "tables" and Path(own).suffix.lower() in DATA_SUFFIXES:
                # A table of data alone: its values are exported, and \cbtable has nothing to include
                if name in cited_tables:
                    warnings.append(
                        f"table/{name}: the paper's \\cbtable cites it, and it is data alone ({own}): "
                        "give it a .tex path, or a preview_path LaTeX includes"
                    )
                continue
            if how == "input":
                body = r"\input{" + path + "}"
            elif how == "graphic":
                body = r"\includegraphics[#1]{" + path + "}"
                if section == "charts" and textcharts.is_text(entry, name):
                    # Drawn wider than the text of most papers: as wide as the text, unless a size is given
                    body = r"\if\relax\detokenize{#1}\relax\includegraphics[width=\linewidth]{" + path + r"}\else" + body + r"\fi"
            else:
                if name not in undrawn or section != "charts":
                    warnings.append(f"{noun}/{name}: {why}")
                body = r"\PackageError{chartbook}{" + _latex_text(f"{noun}/{name}: {why}") + "}{}"
            lines.append(r"\expandafter\def" + _csname(prefix, name) + "#1{" + body + "}\n")
            if section == "charts":
                under, sources = _notes_of(name, manifest, base)
                if name in noted and textcharts.is_text(entry, name) and not entry.get("sources_line"):
                    _, silent, not_read = sources_behind("chart", name, manifest, base)
                    if silent:
                        warnings.append(f"chart/{name}: {' and '.join(silent)} does not say its sources, and the paper prints: {sources}")
                    if not_read:
                        warnings.append(f"chart/{name}: the sources of {' and '.join(not_read)} are not known here, and the paper prints: {sources}\n{next(iter(not_read.values()))}")
                if sources is None and name in noted:
                    warnings.append(f"chart/{name}: nothing says its sources: give its dataframe `sources`, or the chart a `sources_line`")
                lines.append(r"\expandafter\def" + _csname("cb@notes@", name) + "{" + under + "}\n")
                lines.append(_figure_begins(name, _title_of(name, manifest)) + body + under + "\\end{figure}}\n")
            report.exhibits += how is not None
    of_claims = sorted({name for text in texts for m in _CHART_RE.finditer(text) if shown.named_in_a_paper(name := m.group(1).strip())})
    written = list(_shown_by_claims(of_claims, manifest, base, rel_dir, warnings))
    lines += written
    report.exhibits += len(written) // 3

    lines.append(
        MACROS.format(
            links_flag=r"\cbLinkstrue" if norm_catalog is not None else r"\cbLinksfalse",
            underline_flag=r"\cbUnderlinetrue" if underline_links else r"\cbUnderlinefalse",
            table_cbcheck=(
                r"\providecommand\cbcheck[2]{\cbchecklink{##1}{##2}}"
                if norm_catalog is not None
                else r"\providecommand\cbcheck[2]{##1}"
            ),
        )
    )
    lines.append("\\cbexportrestoreat\n")
    # An export that would write what the file holds already leaves it as it is: no new time for make or latexmk.
    # In a build it is written all the same, so that the file is the build's (built.finished)
    try:
        if out.is_file() and out.read_bytes() == "".join(lines).encode("utf-8"):
            from chartbook import built

            if not built.to_be_written(out):
                report.unchanged = True
                return report
    except OSError:
        pass
    made = [folder for folder in (out.parent, *out.parent.parents) if not os.path.lexists(folder)]
    # A temporary file of its own beside the export, so two exports at once never write into one, then put in
    # place whole, tried again for a moment where Windows refuses it (a viewer holding the old one open)
    # (opened "x", with the folder's usual permissions, which a mkstemp file would not have)
    tmp_name = out.with_name(f".{out.name}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp_name, "x", encoding="utf-8", newline="\n") as f:
            f.write("".join(lines))
        replace_when_let(tmp_name, out)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        with contextlib.suppress(OSError):  # the folders made for it, the innermost first, unless something is in one by now
            for folder in made:
                if folder.is_dir():
                    folder.rmdir()
        raise
    return report
