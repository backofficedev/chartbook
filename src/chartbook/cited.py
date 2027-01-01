"""Where a project names an asset of another pipeline: each file and line.

``chartbook lock inputs --update`` asks it before it moves a pin to a
snapshot that no longer has something: a claim that a note cites, a
dataframe that a script loads. The links and the citations are read as the
checks read them (:mod:`chartbook.crosslinks`, :mod:`chartbook.claims`); a
script is read as text, for a reference between quotes or braces
(``data.load("acme/rates:yields")``, ``data.sql("... {acme/rates:yields}")``).
"""

from __future__ import annotations

import re
import warnings
from pathlib import Path
from typing import Collection, Iterable, Iterator, Mapping, Optional

#: The files that are read as code
_CODE = frozenset({".py", ".ipynb", ".r", ".rmd", ".qmd", ".jl", ".sql", ".do", ".sh"})
#: A larger file is data and no script
_MOST_BYTES = 5_000_000
#: ``PIPELINE:ASSET`` between quotes or braces, or after ``cb:`` in a text of chartbook.toml
_QUOTED = re.compile(r"""(?<=["'{])([^\s"'{}@#?\\:]+:[^\s"'{}@#?\\:]+)(?=["'}@#?\\])""")
_LINKED = re.compile(r"""(?<=cb:)([^\s"'()<>@#?\\:]+:[^\s"'()<>@#?\\:]+)""")
#: A line that is a comment in one of these languages: what it names is not read
_COMMENT = re.compile(r"\s*(?:#|--|//)")


def lines_that_use(project_dir: Path, project: str, wanted: Collection[str], dependencies: Mapping, keys: Optional[Mapping[str, str]] = None) -> dict[str, list[str]]:
    """The lines of a project that name an asset, ``notes/summary.md:3``, by the asset's ID; one that no line names is not in it.

    :param project: The project's own ID.
    :param wanted: The IDs asked about, each as the lockfile names it.
    :param dependencies: The project's ``[dependencies]``.
    :param keys: The key there of a dependency, by its pipeline's own ID, which code may name as well.
    """
    from chartbook.check import shown_file
    from chartbook.reviews import canonical_asset_id

    project_dir = Path(project_dir).resolve()
    names = {asset_id.rsplit("/", 1)[-1].rsplit(":", 1)[-1] for asset_id in wanted}
    found: dict[str, list[str]] = {}
    for file, line, reference in _references(project_dir, names):
        try:
            asset_id = canonical_asset_id(reference, project, dependencies)
        except ValueError:
            continue  # not a reference, or one that a check says is wrong
        owner, _, asset = asset_id.rpartition(":")
        if asset_id not in wanted and owner in (keys or {}):
            asset_id = f"{keys[owner]}:{asset}"
        if asset_id in wanted:
            place = shown_file(file, project_dir) + (f":{line}" if line else "")
            if place not in found.setdefault(asset_id, []):
                found[asset_id].append(place)
    return found


def _references(project_dir: Path, names: Collection[str]) -> Iterator[tuple[Path, Optional[int], str]]:
    """Every reference to another pipeline in the project's texts, its papers, its manifest and its code: the file, the line and what is written."""
    from chartbook import claims, crosslinks
    from chartbook.manifest import load_manifest

    manifest: Mapping = {}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            manifest = load_manifest(project_dir)
    except Exception:  # noqa: BLE001 - what is wrong in a manifest is said by what builds it; its code is read all the same
        pass
    tomls = {Path(file) for file in (manifest.get("_source_map") or {}).values()} | {project_dir / "chartbook.toml"}
    for page in crosslinks.prose_of(manifest, project_dir) if manifest else ():
        if page.file in tomls:
            continue  # its line in the file is wanted, which is read below
        for link in (*crosslinks.extract_links(page.text), *crosslinks.extract_embeds(page.text)):
            if link.ref is not None and not link.ref.is_local:
                # A line of a notebook is one of a cell, and of no use to an editor
                yield page.file, None if page.file.suffix.lower() == ".ipynb" else link.line, link.ref_text.split("#", 1)[0].split("?", 1)[0]
    if manifest:
        yield from _in_the_papers(claims, manifest, project_dir)
    for file in sorted(tomls):
        yield from _in_the_text(file, names, (_QUOTED, _LINKED))
    for file in _code_files(project_dir):
        yield from _in_the_text(file, names, (_QUOTED,))


def _in_the_papers(claims, manifest: Mapping, project_dir: Path) -> Iterator[tuple[Path, int, str]]:
    try:
        papers = claims.tex_scan_paths(manifest, project_dir)
    except ValueError:
        return
    if papers:
        for hit in claims.scan_tex_cbchecks(papers, root_dir=project_dir, follow_inputs=True):
            if hit.raw_ref:
                yield hit.file, hit.line, hit.raw_ref.split("#", 1)[0]
        for file, line, _, reference in claims.tex_macros(papers, project_dir):
            yield file, line, reference


def _in_the_text(file: Path, names: Collection[str], patterns: Iterable[re.Pattern]) -> Iterator[tuple[Path, Optional[int], str]]:
    try:
        if file.stat().st_size > _MOST_BYTES:
            return
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    if not any(name in text for name in names):
        return
    for number, line in enumerate(text.split("\n"), start=1):
        if not _COMMENT.match(line):
            for pattern in patterns:
                for found in pattern.finditer(line):
                    yield file, None if file.suffix.lower() == ".ipynb" else number, found.group(1)


def _code_files(project_dir: Path) -> list[Path]:
    """The project's scripts and notebooks: those git has or would have, or, outside a repository, those in its folder."""
    from chartbook.built import _listed_by_git

    listed = _listed_by_git(project_dir, "--cached", "--others", "--exclude-standard")
    if listed is None:
        files = [path for pattern in ("*", "*/*", "*/*/*") for path in project_dir.glob(pattern)]
    else:
        files = [project_dir / name for name in listed]
    return sorted({path for path in files if path.suffix.lower() in _CODE and path.is_file()})
