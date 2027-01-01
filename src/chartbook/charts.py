"""The points of a chart, by their address: ``chart/yields#dgs10/2026-12-31``.

Example::

    from chartbook import charts

    charts.get("chart/yields#dgs10/2026-12-31").value      # one point
    charts.load("chart/yields")["dgs10"].values            # a line: its values by date

For a chart written as text in ``chartbook.toml`` (:mod:`chartbook.textcharts`),
of this pipeline or pinned from another. The points are those drawn: they are
read from the chart's own file, as a snapshot keeps it.
"""

from __future__ import annotations

import difflib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from chartbook.claims import ClaimData, ClaimValue, ClaimVector, validate_part
from chartbook.refs import AssetRef, parse_asset_ref
from chartbook.resolve import FileLocation, caller_start_dirs, resolve

__all__ = ["ChartData", "get", "load"]


@dataclass
class ChartData(ClaimData):
    """A chart's points: :attr:`items` has each line by its key, and ``get_part("dgs10/2026-12-31")`` is one point."""

    _noun = "Chart"

    def get_part(self, part: str) -> ClaimValue:
        segments = validate_part(part)
        line = self.items.get(segments[0])
        if line is None:
            near = difflib.get_close_matches(segments[0], self.items, n=1)
            raise KeyError(
                f"{self.ref} has no line {segments[0]!r}." + (f" Did you mean {near[0]!r}?" if near else "") + f" Its lines: {', '.join(self.items)}."
            )
        assert isinstance(line, ClaimVector)
        known = list(line.values)
        if len(segments) == 1:
            raise KeyError(f"{segments[0]!r} is a line of {self.ref}: a point also has its place along the axis, such as #{segments[0]}/{known[-1]}.")
        if len(segments) > 2:
            raise KeyError(f"#{part} has more than a line and a place along the axis. A point is written #{segments[0]}/{known[-1]}.")
        at = segments[1]
        if at not in line.values:
            at = _as_a_number(at)
        if at not in line.values:
            raise KeyError(f"{segments[0]!r} of {self.ref} has no point at {segments[1]}. {_near(segments[1], known)}")
        return line[at]

    def unit_kept_in(self, part: str) -> Optional[tuple[str, str]]:
        """That of a point is its series', in ``chartbook.toml``."""
        return "column", part.split("/", 1)[0]


def _as_a_number(asked: str) -> str:
    """A number of the axis as an address writes it, whichever way it was typed: ``1`` for ``1.0``."""
    from chartbook.textcharts import as_address

    try:
        return as_address(float(asked))
    except ValueError:
        return asked


def _near(asked: str, known: list) -> str:
    """The points beside one that is not there: the last before it, and the first after."""
    if "-" in asked[1:]:  # dates, which are in order as they are written
        before = max((one for one in known if one < asked), default=None)
        after = min((one for one in known if one > asked), default=None)
        beside = [one for one in (before, after) if one is not None]
        if beside:
            return f"The nearest {'is' if len(beside) == 1 else 'are'} {' and '.join(beside)}."
    return f"Its points go from {known[0]} to {known[-1]}."


def load_from_location(ref_text: str, location: FileLocation, now: Optional[dict] = None) -> ChartData:
    """The points of the chart whose file is at *location*.

    :param now: The figure as the chart's data make it now, whose points are given in place of those drawn.
    :raises FileNotFoundError: If it is not drawn yet.
    :raises TypeError: If a script drew it: its points have no address.
    """
    from chartbook.textcharts import figure_from_html, points

    path = Path(location.path)
    if not path.is_file():
        raise FileNotFoundError(f"{ref_text} is not drawn yet: no file is at {path}. `chartbook run` draws it, and so does `chartbook charts draw`.")
    figure = now if now is not None else figure_from_html(path.read_text(encoding="utf-8", errors="replace")) if path.suffix.lower() in (".html", ".htm") else None
    items = points(figure) if figure is not None else {}
    if not items:
        raise TypeError(
            f"{ref_text} is drawn by a script, and only the points of a chart written in chartbook.toml, with `data` and `y`, have an address."
        )
    return ChartData(
        ref=ref_text, name=ref_text.rsplit("/", 1)[-1], body="", data_format="chart", items=items,
        meta={"ref": ref_text, "path": str(path)}, content_hash=location.content_hash,
    )


def load(ref: Union[str, AssetRef], *, project_dir: Optional[Union[str, Path]] = None) -> ChartData:
    """The points of a chart, this pipeline's or one pinned from another."""
    asset = parse_asset_ref(ref, kind="chart")
    if asset.part is not None:
        raise ValueError(f"{str(asset)!r} is one point. Use charts.get({str(asset)!r}), or charts.load({str(asset).split('#', 1)[0]!r}) for all of them.")
    location = resolve(asset, kind="chart", start_dirs=caller_start_dirs(project_dir, sys._getframe(1)))
    if not isinstance(location, FileLocation):
        raise TypeError(f"{str(asset)!r} is not a chart.")
    return load_from_location(str(asset), location)


def get(ref: Union[str, AssetRef], *, as_unit: Optional[str] = None, project_dir: Optional[Union[str, Path]] = None) -> Union[ClaimValue, float]:
    """One point of a chart, by ``chart/x#line/date``; in another unit, a number, with *as_unit*."""
    asset = parse_asset_ref(ref, kind="chart")
    if asset.part is None:
        raise ValueError(f"charts.get({str(asset)!r}) needs a point, such as '{asset}#dgs10/2026-12-31'. A point is a line and a date.")
    whole = AssetRef(registry=asset.registry, scope=asset.scope, pipeline=asset.pipeline, kind="chart", name=asset.name, rev=asset.rev)
    location = resolve(whole, kind="chart", start_dirs=caller_start_dirs(project_dir, sys._getframe(1)))
    if not isinstance(location, FileLocation):
        raise TypeError(f"{str(whole)!r} is not a chart.")
    value = load_from_location(str(whole), location).get_part(asset.part)
    return value.as_unit(as_unit) if as_unit is not None else value
