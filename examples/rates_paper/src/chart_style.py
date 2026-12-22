"""Chart style for the ChartBook Outlook demo report.

Adapted from the FINM Outlook chart design language: horizontal gridlines
only, no top/right/left spines, Source Sans typography, fixed series order
(Navy -> Teal -> Orange), and 300 dpi 8 x 4.5 in PNG output.
"""

import glob
from pathlib import Path

import matplotlib as mpl
import matplotlib.font_manager as fm

NAVY = "#2E5EA8"
TEAL = "#0E93A8"
ORANGE = "#C05131"
SERIES = [NAVY, TEAL, ORANGE]

TAN = "#D9A583"
TAN_LIGHT = "#EBCDB6"

INK = "#414042"
INK_BODY = "#54585A"
INK_MUTED = "#8A8D8F"

GRID = "#D9D9D6"
BASELINE = "#B5B8B8"

_FONT_DIR_PATTERNS = [
    "/usr/local/texlive/*/texmf-dist/fonts/opentype/adobe/sourcesans*",
    "/usr/share/texlive/texmf-dist/fonts/opentype/adobe/sourcesans*",
    "/usr/share/texmf/fonts/opentype/adobe/sourcesans*",
    "C:/texlive/*/texmf-dist/fonts/opentype/adobe/sourcesans*",
]


def register_source_sans() -> str:
    """Register Source Sans with matplotlib if TeX Live provides it."""
    families = {}
    for pattern in _FONT_DIR_PATTERNS:
        for fontdir in glob.glob(pattern):
            for otf in Path(fontdir).glob("*.otf"):
                fm.fontManager.addfont(str(otf))
                if otf.stem.endswith("-Regular"):
                    families[otf.stem] = fm.FontProperties(fname=str(otf)).get_name()
    for stem in ("SourceSans3-Regular", "SourceSansPro-Regular"):
        if stem in families:
            return families[stem]
    return "DejaVu Sans"


def use_outlook_style() -> None:
    """Apply the Outlook matplotlib style globally."""
    family = register_source_sans()
    mpl.rcParams.update(
        {
            "figure.figsize": (8, 4.5),
            "figure.facecolor": "white",
            "figure.dpi": 100,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.facecolor": "white",
            "font.family": family,
            "font.size": 11,
            "text.color": INK_BODY,
            "axes.facecolor": "white",
            "axes.edgecolor": BASELINE,
            "axes.labelcolor": INK_BODY,
            "axes.titlesize": 11,
            "axes.labelsize": 11,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.spines.left": False,
            "axes.grid": True,
            "axes.grid.axis": "y",
            "grid.color": GRID,
            "grid.linewidth": 0.8,
            "axes.axisbelow": True,
            "axes.prop_cycle": mpl.cycler(color=SERIES),
            "xtick.color": INK_MUTED,
            "ytick.color": INK_MUTED,
            "xtick.labelsize": 10,
            "ytick.labelsize": 10,
            "xtick.direction": "out",
            "ytick.left": False,
            "lines.linewidth": 2.0,
            "lines.solid_capstyle": "round",
            "legend.frameon": False,
            "legend.fontsize": 10.5,
            "legend.handlelength": 1.4,
        }
    )


def percent_axis(ax, decimals: int = 1):
    """Format y-axis tick labels as percentages."""
    from matplotlib.ticker import FuncFormatter

    fmt = f"{{x:.{decimals}f}}%"
    ax.yaxis.set_major_formatter(FuncFormatter(lambda x, _: fmt.format(x=x)))
    return ax
