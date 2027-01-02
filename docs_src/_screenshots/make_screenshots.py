"""The documentation's screenshots, taken of a site ChartBook builds: one light and one dark file each.

Run from the repository root: ``python docs_src/_screenshots/make_screenshots.py``. It builds the
Quickstart's project (``docs_src/_examples/quickstart/``, the files the Quickstart page shows) in a
temporary folder, runs and snapshots it as the page says, builds the catalog, and photographs pages
of that catalog with a headless Chrome or Edge.
The two small projects of the guides, ``oil-prices`` and ``oil-note`` beside it, are done the same way.
The PNGs under ``docs_src/_static/screenshots/`` are what the pages show (``only-light`` /
``only-dark``); this script is how they are changed. Nothing imports it.

With ``--catalog DOCS``, it photographs the tutorial's catalog too: the site ``chartbook catalog
build`` wrote after the tutorial's four pipelines (github.com/backofficedev/us-macro-indicators,
us-treasury-curve, treasury-rate-forecasts, and us-rates-outlook) were cloned, built and snapshotted
as the tutorial says; ``DOCS`` is that site's folder, ``~/.chartbook/docs`` for the default catalog.
For ``tutorial-versions``, us-treasury-curve has two older snapshots there, of earlier commits (with
an ``END_DATE`` some months before, the first one's data is shorter).

With ``--template DOCS``, it photographs the site of a project made from the template: the ``docs/``
folder of the one that ``docs_src/guide/starting-a-project.md`` makes, which downloads its data, as it is after the first build.

With ``--shared DOCS``, it photographs a catalog over two stores: Ben's of ``docs_src/guide/catalogs-and-data.md``,
after his snapshot of Ana's project. Its project is ``oil-prices``, with the remote ``https://github.com/ana/oil-prices``.

With ``--outlook DOCS``, it photographs the site of the project that ``docs_src/guide/audit-a-result.md`` follows, as it is after
its first reviews: ``chartbook docs build`` in it.

It needs the ChartBook of this checkout (``uv run python ...``) and Chrome or Edge installed;
``CHROME`` names the browser's executable where it is somewhere else. Nothing under ``~/.chartbook``
is read or written: the home folder, the store, the cache and trust are pointed at the temporary folder.
The browser is given a profile there too, and no keychain: it reads and writes nothing of your own
browser, asks for nothing, and shows no window.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

EXAMPLES = Path("docs_src/_examples")
OUT = Path("docs_src/_static/screenshots")

#: How long a page has to draw its charts, in seconds.
WAIT = 8

#: Each screenshot: its name, the page (React hash route), the window's size, how many pixels of
#: the top to cut, and, where it is not one, how many pixels of the picture make one of the page.
SHOTS = [
    ("quickstart-site", "#/", (1440, 900), 0),
    # The chart, its write-up and what it was made from, down to the hash it was made from
    ("quickstart-chart", "#/p/my_pipeline/chart/random_walks", (1280, 960), 0),
    ("quickstart-dataframe", "#/p/my_pipeline/data/walks", (1280, 900), 0),
]

#: The guides' own small projects, each by its folder under EXAMPLES, as SHOTS.
GUIDE_SHOTS = {
    "oil-prices": [
        ("convert-chart", "#/p/oil_prices/chart/oil", (1280, 860), 0),
        ("convert-home", "#/", (1280, 760), 0),
    ],
    "oil-note": [("note-claim", "#/p/oil_note/claim/price_rise?part=rise", (1280, 900), 0)],
}

#: The site of the project that the template guide makes, as SHOTS.
TEMPLATE_SHOTS = [
    ("template-chart", "#/p/bank_lending/chart/treasury_yields", (1280, 900), 0),
]

#: The catalog of somebody who reads a co-author's store and writes to one of their own, as SHOTS. Only the list of the
#: snapshots, in a narrow window and at twice the pixels, so that it can be read on a phone too.
SHARED_SHOTS = [
    ("shared-snapshots", "#/p/ana--oil_prices?tab=snapshots", (500, 230), 280, 2),
]

#: The tutorial catalog's pages, as SHOTS.
CATALOG_SHOTS = [
    ("tutorial-catalog-home", "#/", (1440, 860), 0),
    ("tutorial-pipeline", "#/p/backofficedev--treasury_rate_forecasts", (1440, 900), 0),
    ("tutorial-model", "#/p/backofficedev--treasury_rate_forecasts/model/rate_forecast", (1440, 860), 0),
    ("tutorial-versions", "#/p/backofficedev--us_treasury_curve?tab=snapshots", (1440, 900), 0),
    ("tutorial-lineage", "#/lineage", (1440, 860), 0),
    ("guide-notebook", "#/p/backofficedev--us_treasury_curve/notebook/02_term_premium_analysis", (1440, 900), 0),
    ("guide-note", "#/p/backofficedev--us_rates_outlook/note/yield_outlook", (1440, 1040), 0),
    ("guide-chart", "#/p/backofficedev--us_treasury_curve/chart/term_premium_10y_1y", (1440, 900), 0),
    # A chart of a few lines of chartbook.toml, with a log axis and the recessions shaded
    ("guide-text-chart", "#/p/backofficedev--us_macro_indicators/chart/gdp_chart", (1440, 900), 0),
    ("guide-dataframe", "#/p/backofficedev--us_macro_indicators/data/fred", (1440, 900), 0),
    ("guide-table", "#/p/backofficedev--us_rates_outlook/table/rmse_by_horizon", (1440, 900), 0),
    ("guide-claim", "#/p/backofficedev--us_rates_outlook/claim/forecast_band", (1440, 900), 0),
]

OUTLOOK_SHOTS = [("guide-reviewed-claim", "#/p/acme--outlook/claim/payrolls", (1440, 930), 0)]

#: Optional callout annotations: name -> list of (target_xy, box_xy, label).
ANNOTATIONS: dict[str, list[tuple[tuple[int, int], tuple[int, int], str]]] = {
    "guide-dataframe": [
        ((612, 494), (795, 520), "Copy-paste data.load() & versions"),
    ],
    "guide-note": [
        ((868, 884), (905, 868), "Live table embedded via cb:"),
    ],
    "guide-claim": [
        ((450, 360), (710, 368), "Verified against TOML values"),
        ((625, 682), (845, 664), "Exact stored precision"),
    ],
}


def _callout_font(size: int = 15) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/SFNS.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                pass
    return ImageFont.load_default()


def annotate(image: Image.Image, name: str, mode: str) -> None:
    items = ANNOTATIONS.get(name)
    if not items:
        return
    draw = ImageDraw.Draw(image)
    font = _callout_font(15)
    accent = (37, 99, 235) if mode == "light" else (96, 165, 250)
    fill = (239, 246, 255) if mode == "light" else (30, 41, 59)
    text_color = (30, 58, 138) if mode == "light" else (219, 234, 254)
    for (tx, ty), (bx, by), label in items:
        bbox = draw.textbbox((0, 0), label, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        pad_x, pad_y = 12, 8
        rx0, ry0 = bx, by
        rx1, ry1 = bx + tw + pad_x * 2, by + th + pad_y * 2
        draw.rounded_rectangle((rx0, ry0, rx1, ry1), radius=8, fill=fill, outline=accent, width=2)
        draw.text((rx0 + pad_x, ry0 + pad_y - bbox[1]), label, fill=text_color, font=font)
        # Connect left edge center of pill to target_xy with an arrowhead
        sx, sy = rx0, (ry0 + ry1) // 2
        draw.line((sx, sy, tx, ty), fill=accent, width=3)
        dx, dy = tx - sx, ty - sy
        length = max((dx * dx + dy * dy) ** 0.5, 1.0)
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        head = 10
        wing = 5
        p1 = (tx - ux * head + px * wing, ty - uy * head + py * wing)
        p2 = (tx - ux * head - px * wing, ty - uy * head - py * wing)
        draw.polygon([(tx, ty), p1, p2], fill=accent)

BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
]


def browser() -> str:
    for candidate in [os.environ.get("CHROME"), *BROWSERS]:
        if candidate and (Path(candidate).is_file() or shutil.which(candidate)):
            return candidate
    sys.exit("No Chrome or Edge found: set CHROME to the browser's executable.")


def build(root: Path, example: str = "quickstart", folder: str = "my-pipeline") -> Path:
    """An example's project, built and snapshotted as its page says, in *root*: its catalog's site."""
    project = root / folder
    shutil.copytree(EXAMPLES / example, project, ignore=shutil.ignore_patterns("__pycache__", "_data", "_output", "docs"))
    home = root / "home"
    home.mkdir()
    settings = root / "settings.toml"
    settings.write_text("", encoding="utf-8", newline="\n")
    env = {
        **os.environ,
        # A home of its own: the default catalog and its site are made there
        "HOME": str(home),
        "USERPROFILE": str(home),
        "CHARTBOOK_STORE": str(home / ".chartbook" / "store"),
        "CHARTBOOK_CACHE": str(home / ".chartbook" / "cache"),
        "CHARTBOOK_GIT_CACHE": str(home / ".chartbook" / "git"),
        "CHARTBOOK_SYSTEM_SETTINGS": str(settings),
    }
    env.pop("CHARTBOOK_TRUST", None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    chartbook = str(Path(sys.executable).with_name("chartbook.exe" if os.name == "nt" else "chartbook"))
    me = ["-c", "user.name=ChartBook", "-c", "user.email=docs@example.com"]
    for command in (
        ["git", "init", "--quiet", "--initial-branch", "main"],
        # What the page answers y to
        [chartbook, "trust", "."],
        [chartbook, "run"],
        ["git", "add", "-A"],
        ["git", *me, "commit", "--quiet", "-m", "First pipeline"],
        [chartbook, "snapshot"],
        [chartbook, "catalog", "build"],
    ):
        subprocess.run(command, cwd=project, env=env, check=True)
    return home / ".chartbook" / "docs"


def served(site: Path) -> ThreadingHTTPServer:
    """*site* on a port of this machine, its page finished loading only after WAIT seconds.

    Chrome takes its picture when the page has loaded, and a chart in a frame of its own is drawn after
    that. (``--virtual-time-budget`` does not wait for a frame, nor always for a thumbnail.)
    """

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(site), **kwargs)

        def do_GET(self):
            if self.path == "/__wait":
                time.sleep(WAIT)
                self.send_response(204)
                self.end_headers()
            elif self.path == "/":
                page = (site / "index.html").read_bytes().replace(b"</body>", b'<img hidden src="/__wait"></body>')
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
            else:
                super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def photograph(chrome: str, site: Path, scratch: Path, shots) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    server = served(site)
    for name, page, (width, height), cut, *scale in shots:
        pixels = scale[0] if scale else 1
        for mode in ("light", "dark"):
            raw = scratch / f"{name}-{mode}.png"
            command = [
                chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                # Plotly draws a long series with WebGL, which a browser with no GPU has only when asked
                "--enable-unsafe-swiftshader",
                # A profile of its own in the temporary folder, and no keychain: the person's browser is left alone
                f"--user-data-dir={scratch / 'browser'}", "--use-mock-keychain", "--password-store=basic",
                "--no-first-run", "--no-default-browser-check",
                # It looks at a site on this machine, and asks nothing of anywhere else
                "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-default-apps",
                f"--window-size={width},{height + cut}", f"--force-device-scale-factor={pixels}", f"--screenshot={raw}",
                *(["--force-dark-mode"] if mode == "dark" else []),
                f"http://127.0.0.1:{server.server_port}/{page}",
            ]
            subprocess.run(command, check=True, capture_output=True)
            with Image.open(raw) as image:
                cropped = image.crop((0, cut * pixels, width * pixels, (height + cut) * pixels))
                annotate(cropped, name, mode)
                cropped.save(OUT / f"{name}-{mode}.png", optimize=True)
            print(OUT / f"{name}-{mode}.png")
    server.shutdown()


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--catalog", type=Path, help="The tutorial catalog's built site, to photograph too")
    parser.add_argument("--template", type=Path, help="The docs/ folder of a project made from the template, to photograph too")
    parser.add_argument("--shared", type=Path, help="The site of a catalog over two stores, to photograph too")
    parser.add_argument("--outlook", type=Path, help="The site of the project that the guide to audits follows, to photograph too")
    parser.add_argument("--only", nargs="*", help="Only photograph shots whose name matches")
    arguments = parser.parse_args()
    chrome = browser()
    only = set(arguments.only) if arguments.only else None
    # A short folder: a site's deepest page is far below it, and Windows may keep paths to 260
    with tempfile.TemporaryDirectory(prefix="cbshots-") as scratch:
        root = Path(scratch)
        quick_shots = [s for s in SHOTS if not only or s[0] in only]
        if quick_shots:
            photograph(chrome, build(root), root, quick_shots)
        for example, shots in GUIDE_SHOTS.items():
            guide_shots = [s for s in shots if not only or s[0] in only]
            if guide_shots:
                (root / f"{example}-root").mkdir()
                photograph(chrome, build(root / f"{example}-root", example, example), root, guide_shots)
        if arguments.template and (shots := [s for s in TEMPLATE_SHOTS if not only or s[0] in only]):
            photograph(chrome, arguments.template.resolve(), root, shots)
        if arguments.outlook and (shots := [s for s in OUTLOOK_SHOTS if not only or s[0] in only]):
            photograph(chrome, arguments.outlook.resolve(), root, shots)
        if arguments.shared and (shots := [s for s in SHARED_SHOTS if not only or s[0] in only]):
            photograph(chrome, arguments.shared.resolve(), root, shots)
        if arguments.catalog:
            cat_shots = [s for s in CATALOG_SHOTS if not only or s[0] in only]
            if cat_shots:
                photograph(chrome, arguments.catalog.resolve(), root, cat_shots)


if __name__ == "__main__":
    main()
