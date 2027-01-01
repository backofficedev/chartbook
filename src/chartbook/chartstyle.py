"""How the charts that ChartBook draws look: their colours, letters and lines (:mod:`chartbook.textcharts`).

A style is a name of :data:`STYLES`, a row of colours (``"#1f3a5f,#b5542b"``),
or a few keys that say what differs from the first of those, in a table or in
a ``.toml`` file::

    [project]
    chart_style = { colors = ["#1f3a5f", "#b5542b"], font = "sans" }

Three places take one: ``[project] chart_style``, for that project's paper and
site, or that catalog's; ``chartbook charts draw --style``, for one drawing;
and ``[site] chart_style`` of the settings, for the colours of every site that
one builds and that says none itself.
"""

from __future__ import annotations

import colorsys
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Optional, Union

from chartbook import tomlfile

#: How many lines a chart has at most, and so the colours of a style
COLORS = 8
_HEX = re.compile(r"#(?:[0-9a-fA-F]{3}){1,2}")
#: What a style may say, and what each is
KEYS = {
    "colors": "the colours of the lines and bars, in order",
    "dark_colors": "the same on a site in the dark; worked out from `colors` where it is left out",
    "font": "the letters in a paper",
    "font_size": "their size in a paper, in points",
    "line_width": "the width of a line in a paper, in points",
}
#: The letters that a paper's charts may have
FONTS = ("serif", "sans")


class ChartStyleError(ValueError):
    """What is wrong with a style, and what to write."""


@dataclass(frozen=True)
class Style:
    """One look of the charts."""

    colors: tuple[str, ...]
    dark_colors: tuple[str, ...]
    font: str = "serif"
    font_size: float = 9
    line_width: float = 1.5

    def letters(self) -> dict:
        """What a figure carries of its style beside its colours, where that is not as it always is."""
        return {key: getattr(self, key) for key in ("font", "font_size", "line_width") if getattr(self, key) != getattr(STYLES["outlook"], key)}


#: The styles by name, the one that is used unless another is asked for first. Each is told apart by those who
#: do not see red or green, side by side, on white and in the dark (``tests/test_chart_style.py`` measures it);
#: the site's own colours are the first's (``web/src/index.css``, ``--s1`` to ``--s8``).
STYLES = {
    "outlook": Style(
        ("#2e5ea8", "#c05131", "#0e93a8", "#d19a1f", "#7a4fa0", "#4f9a4a", "#b23a6f", "#5b8fd6"),
        ("#5b8fe0", "#dd7350", "#25a3b8", "#c8922a", "#9d78d4", "#66b05a", "#c44c7c", "#6b9cec"),
    ),
    "bright": Style(
        ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"),
        ("#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"),
    ),
}
DEFAULT = STYLES["outlook"]


def read_style(said: object, base: Optional[Path] = None) -> Style:
    """The style that *said* means: a name, the path of a ``.toml`` file from *base*, or a table. Nothing said is the first of :data:`STYLES`.

    :raises ChartStyleError: Saying what is wrong, and what may be written.
    """
    if said is None or said == "":
        return DEFAULT
    if isinstance(said, Mapping):
        return _of_a_table(said)
    if not isinstance(said, str):
        raise ChartStyleError(f"a style is a name ({_names()}), a .toml file, or a table such as {{ colors = [\"#1f3a5f\", \"#b5542b\"] }}, and not {said!r}.")
    if said in STYLES:
        return STYLES[said]
    if said.lstrip().startswith("#"):  # colours with commas between them, as a command and a variable have them; those of the dark after a slash
        light, _, dark = said.partition("/")
        return _of_a_table({key: [one.strip() for one in of.split(",")] for key, of in (("colors", light), ("dark_colors", dark)) if of})
    if not said.lower().endswith(".toml"):
        raise ChartStyleError(f"there is no style {said!r}. Name one of {_names()}, colours such as \"#1f3a5f,#b5542b\", or a .toml file with: {', '.join(KEYS)}.")
    path = Path(said).expanduser()
    path = path if path.is_absolute() or base is None else base / path
    try:
        table = tomlfile.read(path)
    except FileNotFoundError:
        raise ChartStyleError(f"there is no file {path}.") from None
    except (OSError, ValueError) as error:
        raise ChartStyleError(f"{path} cannot be read: {error}") from None
    try:
        return _of_a_table(table)
    except ChartStyleError as error:
        raise ChartStyleError(f"{path}: {error}") from None


def _names() -> str:
    return " or ".join(f'"{name}"' for name in STYLES)


def _of_a_table(table: Mapping[str, Any]) -> Style:
    """A style of its keys, over the first of :data:`STYLES`."""
    unknown = [key for key in table if key not in KEYS]
    if unknown:
        raise ChartStyleError(f"a style has no key {unknown[0]!r}. Its keys are: {', '.join(KEYS)}.")
    style = DEFAULT
    if "colors" in table:
        colors = _colors("colors", table["colors"])
        style = replace(style, colors=_filled(colors, DEFAULT.colors), dark_colors=_filled(tuple(in_the_dark(one) for one in colors), DEFAULT.dark_colors))
    if "dark_colors" in table:
        given = _colors("dark_colors", table["dark_colors"])
        style = replace(style, dark_colors=(*given, *style.dark_colors[len(given):]))
    if "font" in table:
        if table["font"] not in FONTS:
            raise ChartStyleError(f'`font` is "serif" or "sans", and not {table["font"]!r}.')
        style = replace(style, font=table["font"])
    for key, low, high in (("font_size", 5, 20), ("line_width", 0.3, 6)):
        if key in table:
            size = table[key]
            if isinstance(size, bool) or not isinstance(size, (int, float)) or not low <= size <= high:
                raise ChartStyleError(f"`{key}` is a number of points from {low} to {high}, and not {size!r}.")
            style = replace(style, **{key: size})
    return style


def _colors(key: str, said: object) -> tuple[str, ...]:
    if not isinstance(said, list) or not said or len(said) > COLORS:
        raise ChartStyleError(f'`{key}` is a list of 1 to {COLORS} colours, such as ["#1f3a5f", "#b5542b"].')
    for one in said:
        if not isinstance(one, str) or not _HEX.fullmatch(one):
            raise ChartStyleError(f'`{key}` has {one!r}, which is no colour ChartBook reads. Write it as "#1f3a5f".')
    colors = tuple(("#" + "".join(2 * c for c in one[1:]) if len(one) == 4 else one).lower() for one in said)
    twice = next((one for number, one in enumerate(colors) if one in colors[:number]), None)
    if twice:
        raise ChartStyleError(f"`{key}` has {twice} twice: two lines of a chart would have one colour.")
    return colors


def _filled(colors: tuple[str, ...], others: tuple[str, ...]) -> tuple[str, ...]:
    """*colors*, and then of *others* those least like them, in their order: a chart of eight lines has eight colours whoever chose three."""
    missing = COLORS - len(colors)
    least_like = sorted(others, key=lambda other: -min(apart(other, one) for one in colors))[:missing]
    return (*colors, *(one for one in others if one in least_like))


# --- colours ---------------------------------------------------------------------------------


def _linear(color: str) -> list[float]:
    values = [int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in values]


def oklab(color: str) -> tuple[float, float, float]:
    """A colour's lightness, and how green to red and how blue to yellow it is, as eyes have them (OKLab)."""
    r, g, b = _linear(color)
    long, medium, short = (math.copysign(abs(v) ** (1 / 3), v) for v in (
        0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b, 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
        0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b,
    ))
    return (
        0.2104542553 * long + 0.7936177850 * medium - 0.0040720468 * short, 1.9779984951 * long - 2.4285922050 * medium + 0.4505937099 * short,
        0.0259040371 * long + 0.7827717662 * medium - 0.8086757660 * short,
    )


def apart(one: str, other: str) -> float:
    """How far apart two colours are to the eye: 0 for one and the same, 1 for black and white."""
    return math.dist(oklab(one), oklab(other))


def in_the_dark(color: str) -> str:
    """The same hue for a dark page: light enough to be seen on it, and not so light that it glares."""
    if 0.58 <= oklab(color)[0] <= 0.72:
        return color
    hue, light, full = colorsys.rgb_to_hls(*(int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)))
    full = min(full, 0.72)
    low, high = 0.0, 1.0
    for _ in range(20):  # the lightness of this hue that looks as light as the others
        light = (low + high) / 2
        found = "#" + "".join(f"{round(255 * v):02x}" for v in colorsys.hls_to_rgb(hue, light, full))
        low, high = (light, high) if oklab(found)[0] < 0.65 else (low, light)
    return found


def styled(figure: Mapping[str, Any], style: Style) -> dict:
    """A figure of :mod:`chartbook.textcharts` in *style*: its traces in its colours, in their order, and its letters and widths noted for the PDF."""
    traces = []
    for number, trace in enumerate(figure["data"]):
        color = style.colors[number % COLORS]
        traces.append({**trace, "marker": {**trace.get("marker", {}), "color": color}} if trace.get("type") == "bar" else {**trace, "line": {**trace.get("line", {}), "color": color, "width": round(2 * style.line_width / DEFAULT.line_width, 2)}})
    letters = style.letters()
    meta = {"chartbook": "text", **({"style": letters} if letters else {})}
    return {**figure, "data": traces, "layout": {**figure["layout"], "meta": meta}}


def letters_of(figure: Mapping[str, Any]) -> Style:
    """The letters and widths that a figure was styled with (:func:`styled`), whatever a page from a store has there."""
    said = ((figure.get("layout") or {}).get("meta") or {}).get("style")
    try:
        return _of_a_table({key: value for key, value in said.items() if key in ("font", "font_size", "line_width")}) if isinstance(said, Mapping) else DEFAULT
    except ChartStyleError:
        return DEFAULT


def of_project(manifest: Mapping[str, Any], base: Union[str, Path]) -> Style:
    """The style of a project's charts (``[project] chart_style``).

    :raises ChartStyleError: Naming the key, and what is wrong.
    """
    try:
        return read_style((manifest.get("project") or {}).get("chart_style"), Path(base))
    except ChartStyleError as error:
        raise ChartStyleError(f"[project] chart_style: {error}") from None


def of_site(manifest: Mapping[str, Any]) -> Style:
    """The style whose colours a site has: its own ``[project] chart_style``, a pipeline's or a catalog's, or that of the settings (``[site] chart_style``).

    A snapshot's site in a catalog has the catalog's, which the catalog's build gives it as it gives it the rest of its look.

    :raises ValueError: If what is written is no style.
    """
    from chartbook.config import get_site_chart_style, untrusted_source

    if (manifest.get("project") or {}).get("chart_style") and not untrusted_source():
        return of_project(manifest, manifest.get("base_dir") or ".")
    return read_style(get_site_chart_style())


def in_words(style: Style) -> str:
    """A style's colours as a variable has them, for a build that this one starts (:func:`read_style`); "" for the first of :data:`STYLES`."""
    if (style.colors, style.dark_colors) == (DEFAULT.colors, DEFAULT.dark_colors):
        return ""
    return f"{','.join(style.colors)}/{','.join(style.dark_colors)}"
