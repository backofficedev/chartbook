"""The documentation's diagrams, drawn as SVG: one light and one dark file each.

Run from the repository root: ``python docs_src/_diagrams/make_diagrams.py``. The SVGs under
``docs_src/_static/diagrams/`` are what the pages show (``only-light`` / ``only-dark``); this
script is how they are changed. Nothing imports it.

Every diagram is drawn from the same few pieces (a card, a chip, an arrow, a group), so that they
read as one set: rounded cards with a soft shadow, a chip naming what kind of thing each is, and
arrows labelled with the command that makes the step. A diagram that a page shows has a second,
``-tall`` drawing for a phone, with its cards under each other: a page shows one of the two by the
classes ``cb-wide`` and ``cb-tall``.
"""
from pathlib import Path

OUT = Path("docs_src/_static/diagrams")
PALETTES = {
    "light": dict(
        bg="none", card="#ffffff", edge="#d5dce6", shadow="#0f172a", shadow_opacity="0.10",
        text="#0f172a", muted="#526077", accent="#1f6feb", accent_soft="#e8f0fe",
        arrow="#1f6feb", group="#94a3b8", warn="#b42318", warn_soft="#fee4e2",
        chips={"pipeline": ("#e8f0fe", "#1f4fb3"), "store": ("#ecfdf3", "#067647"),
               "reader": ("#f4ebff", "#6941c6"), "asset": ("#dff6f3", "#0f5f59"),
               "source": ("#f2f4f7", "#344054"), "doc": ("#e8f0fe", "#1f4fb3")},
    ),
    "dark": dict(
        bg="none", card="#161b22", edge="#30363d", shadow="#000000", shadow_opacity="0.45",
        text="#e6edf3", muted="#9aa7b4", accent="#58a6ff", accent_soft="#1c2a3d",
        arrow="#58a6ff", group="#6e7681", warn="#ff7b72", warn_soft="#2d1618",
        chips={"pipeline": ("#1c2a3d", "#79b8ff"), "store": ("#12261e", "#56d364"),
               "reader": ("#271f3d", "#bc8cff"), "asset": ("#10292a", "#5eead4"),
               "source": ("#21262d", "#c9d1d9"), "doc": ("#1c2a3d", "#79b8ff")},
    ),
}
FONT = "font-family='Inter, -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica, Arial, sans-serif'"
MONO = "font-family='JetBrains Mono, SFMono-Regular, Menlo, Consolas, monospace'"


def head(w, h, p):
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w} {h}' width='{w}' height='{h}' {FONT} font-size='14'>\n"
        "<defs>"
        f"<marker id='a' viewBox='0 0 10 10' refX='8.5' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'>"
        f"<path d='M 0 0 L 10 5 L 0 10 z' fill='{p['arrow']}'/></marker>"
        f"<marker id='w' viewBox='0 0 10 10' refX='8.5' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'>"
        f"<path d='M 0 0 L 10 5 L 0 10 z' fill='{p['warn']}'/></marker>"
        f"<filter id='s' x='-10%' y='-10%' width='120%' height='140%'>"
        f"<feDropShadow dx='0' dy='2' stdDeviation='3' flood-color='{p['shadow']}' flood-opacity='{p['shadow_opacity']}'/></filter>"
        "</defs>\n"
    )


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, p, fill="text", size=13, weight=None, mono=False, italic=False, anchor="middle"):
    attrs = f"x='{x}' y='{y}' text-anchor='{anchor}' fill='{p[fill]}' font-size='{size}'"
    if weight:
        attrs += f" font-weight='{weight}'"
    if italic:
        attrs += " font-style='italic'"
    if mono:
        attrs += f" {MONO}"
    return f"<text {attrs}>{esc(s)}</text>\n"


def chip(cx, y, label, kind, p):
    """A small rounded label, centred on *cx*, naming what kind of thing a card is."""
    fill, ink = p["chips"][kind]
    w = 7.2 * len(label) + 18
    return (f"<rect x='{cx - w / 2}' y='{y}' width='{w}' height='20' rx='10' fill='{fill}'/>\n"
            f"<text x='{cx}' y='{y + 14}' text-anchor='middle' fill='{ink}' font-size='11' font-weight='600' letter-spacing='0.04em'>{esc(label.upper())}</text>\n")


def card_height(mono=None, sub=()):
    """How tall a card is that holds a line of code and these lines of text."""
    return 54 + (21 if mono else 0) + 19 * len(sub) + 20


def card(x, y, w, h, p, title, kind, label=None, mono=None, sub=()):
    """A card: its kind's chip, a title, a line of code under it, and lines of plain text."""
    h = max(h, card_height(mono, sub))
    s = f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='12' fill='{p['card']}' stroke='{p['edge']}' filter='url(#s)'/>\n"
    s += chip(x + w / 2, y + 12, label or kind, kind, p)
    cy = y + 54
    s += text(x + w / 2, cy, title, p, size=15.5, weight=650, mono=title.count(":") > 0 or "/" in title)
    if mono:
        cy += 21
        s += text(x + w / 2, cy, mono, p, fill="accent", mono=True, size=12)
    for line in sub:
        cy += 19
        s += text(x + w / 2, cy, line, p, fill="muted", size=12.5)
    return s


def pill(cx, cy, label, p, warn=False):
    """A command on an arrow, in code, on a soft pill."""
    w = 7.4 * len(label) + 16
    fill, ink = (p["warn_soft"], p["warn"]) if warn else (p["accent_soft"], p["accent"])
    return (f"<rect x='{cx - w / 2}' y='{cy - 11}' width='{w}' height='22' rx='11' fill='{fill}'/>\n"
            f"<text x='{cx}' y='{cy + 4}' text-anchor='middle' fill='{ink}' font-size='12' {MONO}>{esc(label)}</text>\n")


def arrow(x1, y1, x2, y2, p, label=None, at=0.5, dy=0, warn=False, dashed=False, curve=None):
    """An arrow from (x1, y1) to (x2, y2), straight or bent through *curve*, with a command on it."""
    colour = p["warn"] if warn else p["arrow"]
    marker = "w" if warn else "a"
    dash = " stroke-dasharray='6 5'" if dashed else ""
    if curve:
        cx, cy = curve
        s = f"<path d='M {x1} {y1} Q {cx} {cy} {x2} {y2}' fill='none' stroke='{colour}' stroke-width='1.6'{dash} marker-end='url(#{marker})'/>\n"
        mx, my = 0.25 * x1 + 0.5 * cx + 0.25 * x2, 0.25 * y1 + 0.5 * cy + 0.25 * y2
    else:
        s = f"<line x1='{x1}' y1='{y1}' x2='{x2}' y2='{y2}' stroke='{colour}' stroke-width='1.6'{dash} marker-end='url(#{marker})'/>\n"
        mx, my = x1 + (x2 - x1) * at, y1 + (y2 - y1) * at
    if label:
        s += pill(mx, my + dy, label, p, warn=warn)
    return s


def group(x, y, w, h, p, label):
    """A dashed outline around the cards of one pipeline, named at its top left."""
    return (f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='16' fill='none' stroke='{p['group']}' stroke-width='1.2' stroke-dasharray='5 5'/>\n"
            + text(x + 14, y - 8, label, p, fill="muted", size=12, mono=True, anchor="start"))


def caption(w, y, parts, p):
    """One line under a diagram, with code in it: parts alternate plain text and code."""
    spans = "".join(
        f"<tspan {MONO} fill='{p['accent']}'>{esc(part)}</tspan>" if i % 2 else esc(part) for i, part in enumerate(parts)
    )
    return f"<text x='{w / 2}' y='{y}' text-anchor='middle' fill='{p['muted']}' font-size='13'>{spans}</text>\n"


#: The width of a drawing for a phone: it is shown at its own size, so that its text can be read
TALL = 340


def stack(p, cards, links=(), notes=(), gutter=0, left=0):
    """The cards of a diagram under each other, for a phone.

    *cards* are the arguments of `card` after the palette, *links* what stands on the arrow from each
    card to the next ("" for no arrow there), and *notes* the lines under them, each as `caption` takes it. *gutter* is room
    kept free at the right, and *left* at the left. Returns the drawing without its end, and the top and bottom of each card.
    """
    bw, gap = TALL - 24 - gutter - left, 46 if links else 16
    x, y, places, s = 12 + left, 8, [], ""
    for title, kind, options in cards:
        bh = card_height(options.get("mono"), options.get("sub", ()))
        s += card(x, y, bw, bh, p, title, kind, **options)
        places.append((y, y + bh))
        y += bh + gap
    for (_, bottom), (top, _), label in zip(places, places[1:], links):
        if label:
            s += arrow(x + bw / 2, bottom + 4, x + bw / 2, top - 5, p, label, at=0.45)
    bottom = places[-1][1]
    for i, parts in enumerate(notes):
        s += caption(TALL, bottom + 32 + 20 * i, parts, p)
    return head(TALL, bottom + (24 + 20 * len(notes) if notes else 12), p) + s, places


# --- The diagrams --------------------------------------------------------------------------


def ecosystem(p):
    """The home page's: pipelines in any language publish snapshots to a store, which three readers read."""
    w, h = 940, 420
    s = head(w, h, p)
    bw, bh = 210, 96
    ys = [20, 150, 280]
    for y, (name, language, line) in zip(ys, [
        ("us_treasury_curve", "Python", "pulls the Fed's curve"),
        ("inflation_panel", "R", "cleans a CPI panel"),
        ("event_study", "Stata", "runs the regressions"),
    ]):
        s += card(20, y, bw, bh, p, name, "pipeline", label=f"pipeline · {language}", sub=[line])
    sx, sw = 360, 220
    s += card(sx, 20, sw, 356, p, "the store", "store", mono="a folder, a drive or S3",
              sub=["", "every snapshot of every", "pipeline: what it made", "at a commit, by hash", "",
                   "us_treasury_curve @ 4f2a91c", "inflation_panel @ 9be07d1", "event_study @ 2c41e88"])
    for y in ys:
        s += arrow(20 + bw + 4, y + bh / 2, sx - 6, y + bh / 2, p, "snapshot", at=0.5)
    rx = 710
    for y, (title, label, line1, line2) in zip(ys, [
        ("catalog site", "reader · your team", "one searchable site over", "every pipeline and version"),
        ("your agents", "reader · agents", "ls --json, get-docs,", "llms.txt, lineage"),
        ("your pipeline", "reader · a dependent", "chartbook.lock pins the", "exact snapshot it reads"),
    ]):
        s += card(rx, y, bw, bh, p, title, "reader", label=label, sub=[line1, line2])
    for y, command in zip(ys, ["catalog build", "chartbook ls", "chartbook add"]):
        s += arrow(sx + sw + 6, y + bh / 2, rx - 4, y + bh / 2, p, command)
    s += caption(w, h - 14, ["Build in any language. Publish with ", "chartbook snapshot",
                             ". Read the same, pinned facts from the browser, the command line or code."], p)
    return s + "</svg>\n"


def provenance(p):
    """Follow a number to its source: a series, a dataframe at a hash, a chart beside it and a model in another pipeline."""
    w, h = 940, 330
    s = head(w, h, p)
    bw, bh = 200, 104
    s += card(20, 110, 170, bh, p, "Fed yield curve", "source", label="source", mono="feds200628.csv", sub=["the Board's fitted curve"])
    s += group(240, 28, 470, 246, p, "us_treasury_curve")
    s += card(262, 110, bw, bh, p, "fed_yield_curve", "asset", label="dataframe", mono="sha256:09e2…", sub=["16,304 rows, 31 columns"])
    s += card(492, 48, bw, bh - 8, p, "chart/yields", "asset", label="chart", sub=["made from fed_yield_curve"])
    s += group(740, 166, 186, 132, p, "us_rates_outlook")
    s += card(752, 180, 162, bh, p, "model/spread_ar1", "asset", label="model", sub=["trained on 09e2…", "pinned in chartbook.lock"])
    s += arrow(194, 162, 258, 162, p, "pull")
    s += arrow(466, 150, 488, 104, p)
    s += arrow(466, 178, 748, 230, p, "pin", at=0.62, curve=(600, 240))
    s += caption(w, h - 4, ["", "chartbook lineage", " walks every number back to its source, through every pin, and checks each hash on the way."], p)
    return s + "</svg>\n"


CHAIN = [
    ("repository", "doc", dict(label="step", mono="a folder in git", sub=["manifest, code,", "write-ups, data"])),
    ("index", "doc", dict(label="step", mono="index.json", sub=["the facts: IDs, hashes,", "inputs, pins"])),
    ("pages", "doc", dict(label="step", mono="Markdown", sub=["text for one site tool,", "written from the index"])),
    ("site", "reader", dict(label="result", mono="HTML", sub=["built by the site tool:", "Sphinx or MkDocs"])),
]
CHAIN_STEPS = ("resolve", "write", "build")


def chain_tall(p):
    notes = [["", "chartbook docs build", " does all three."], ["When anything disagrees with the"], ["repository, the repository is right."]]
    return stack(p, CHAIN, CHAIN_STEPS, notes)[0] + "</svg>\n"


def chain(p):
    """How the build works: repository, index, pages, site."""
    w, h = 920, 210
    s = head(w, h, p)
    xs, bw, bh, y = [20, 260, 500, 740], 160, 0, 20
    for x, (title, kind, options) in zip(xs, CHAIN):
        s += card(x, y, bw, bh, p, title, kind, **options)
    bh = card_height("x", ("x", "x"))
    for (x1, x2), label in zip(zip(xs[:-1], xs[1:]), CHAIN_STEPS):
        s += arrow(x1 + bw + 4, y + bh / 2, x2 - 6, y + bh / 2, p, label)
    s += caption(w, h - 20, ["One command, ", "chartbook docs build",
                             ", does all three. When anything disagrees with the repository, the repository is right."], p)
    return s + "</svg>\n"


DOCUMENTS = [
    ("manifest", "chartbook.toml", ["asks: which assets,", "where, and what it", "depends on"], "people", "in git"),
    ("lockfile", "chartbook.lock", ["inputs: pinned upstream", "outputs: own dataframe", "hashes (no store needed)"], "chartbook lock", "in git, no timestamp"),
    ("snapshot", "_chartbook/snapshot.json", ["records what was made:", "every asset built at", "one commit, by hash"], "chartbook snapshot", "in the store, not git"),
    ("index", "index.json", ["records what a site", "shows: every record,", "pins reported"], "chartbook docs build", "beside the site"),
]


def documents_tall(p):
    cards = [
        (title, "doc", dict(label="document", mono=mono, sub=[*sub, "", f"written by {by},", where]))
        for title, mono, sub, by, where in DOCUMENTS
    ]
    return stack(p, cards)[0] + "</svg>\n"


def documents(p):
    """The four documents: what each records, who writes it, where it lives."""
    w, h = 900, 310
    s = head(w, h, p)
    xs, bw, y = [20, 245, 470, 695], 185, 16
    bh = card_height("x", ("x", "x", "x"))
    for x, (title, mono, sub, by, where) in zip(xs, DOCUMENTS):
        s += card(x, y, bw, bh, p, title, "doc", label="document", mono=mono, sub=sub)
        cx = x + bw / 2
        s += text(cx, y + bh + 26, "written by", p, fill="muted", size=11.5)
        s += pill(cx, y + bh + 46, by, p)
        s += text(cx, y + bh + 84, where, p, fill="muted", size=12.5)
    s += caption(w, h - 12, ["A manifest asks, a lockfile records what was got, a snapshot records what was made, and an index records what a site shows."], p)
    return s + "</svg>\n"


def reading(p, theirs, copy, yours, never, note):
    """One project reads the snapshot of another, and never its folder: the three cards, and a line under them."""
    w, h = 900, 280
    s = head(w, h, p)
    bw, y = 226, 30
    xs = [12, 337, 662]
    bh = card_height("x", ("x", "x"))
    for x, (title, kind, options) in zip(xs, (theirs, copy, yours)):
        s += card(x, y, bw, bh, p, title, kind, **options)
    s += arrow(xs[0] + bw + 4, y + bh / 2, xs[1] - 6, y + bh / 2, p, "snapshot")
    s += arrow(xs[1] + bw + 4, y + bh / 2, xs[2] - 6, y + bh / 2, p, "pin")
    s += arrow(120, y + bh + 6, 780, y + bh + 6, p, never, warn=True, dashed=True, curve=(450, 262))
    s += caption(w, h - 12, note, p)
    return s + "</svg>\n"


def reading_tall(p, theirs, copy, yours, notes):
    s, places = stack(p, [theirs, copy, yours], ("snapshot", "pin"), notes, gutter=48)
    top, bottom = sum(places[0]) / 2, sum(places[2]) / 2
    edge, rail = TALL - 12 - 48, TALL - 26
    s += (f"<path d='M {edge + 4} {top} H {rail - 12} Q {rail} {top} {rail} {top + 12} V {bottom - 12} Q {rail} {bottom} {rail - 12} {bottom} H {edge + 5}'"
          f" fill='none' stroke='{p['warn']}' stroke-width='1.6' stroke-dasharray='6 5' marker-end='url(#w)'/>\n")
    return s + pill(rail - 4, (top + bottom) / 2, "never", p, warn=True) + "</svg>\n"


DEPENDING = [
    ("us_treasury_curve", "pipeline", dict(label="their folder", sub=["they build it;", "it may be mid-change"])),
    ("snapshot", "store", dict(label="in the store", mono="4f2a91c · sha256 each", sub=["what they built at that", "commit, declared ready"])),
    ("treasury_rate_forecasts", "pipeline", dict(label="your folder", sub=["chartbook.lock pins it;", "data.load() reads the copy"])),
]


def depending(p):
    """Depending on another pipeline: their folder, a snapshot in the store, your folder."""
    return reading(p, *DEPENDING, "never: one pipeline reads another's folder",
                   ["A newer snapshot moves nothing until you run ", "chartbook lock inputs --update", "; a ", "git diff", " of the lockfile shows the move."])


def depending_tall(p):
    return reading_tall(p, *DEPENDING, [["A newer snapshot moves nothing until you run"], ["", "chartbook lock inputs --update"]])


#: The same of the tutorial's first two projects, which are both the reader's own, with the commit its page shows
TUTORIAL_PIN = [
    ("us-treasury-curve", "store", dict(label="1 · its folder", sub=["work goes on here", "whenever you like"])),
    ("snapshot", "source", dict(label="in your store", mono="7b18df4", sub=["what you built at that", "commit; it never changes"])),
    ("treasury-rate-forecasts", "pipeline", dict(label="2 · its folder", sub=["each run reads the copy", "that it has pinned"])),
]


def tutorial_pin(p):
    """The tutorial's second project reads a snapshot of the first."""
    return reading(p, *TUTORIAL_PIN, "never: one project reads another's folder",
                   ["A newer snapshot changes nothing here until you ask for it with ", "chartbook lock inputs --update"])


def tutorial_pin_tall(p):
    return reading_tall(p, *TUTORIAL_PIN, [["A newer snapshot changes nothing here until"], ["you type ", "chartbook lock inputs --update"]])


TUTORIAL = [
    ("us-treasury-curve", "store", dict(label="1 · the data", sub=["downloads the US Treasury", "yield curve, day by day"])),
    ("treasury-rate-forecasts", "pipeline", dict(label="2 · the forecast", sub=["forecasts the 10-year yield,", "up to 20 days ahead"])),
    ("us-rates-outlook", "reader", dict(label="3 · the paper", sub=["each number in it is", "checked against 1 and 2"])),
]


def tutorial_tall(p):
    """The three under each other, with one line down their right side for the snapshots."""
    catalog = ("your catalog", "source", dict(label="on your computer", sub=["one site, with every chart,", "table and number of all three"]))
    s, places = stack(p, [*TUTORIAL, catalog], ("reads", "cites 1 and 2"), gutter=48)
    edge, rail = TALL - 12 - 48, TALL - 26
    ys = [sum(place) / 2 for place in places]
    for y in ys[1:3]:
        s += f"<line x1='{edge + 4}' y1='{y}' x2='{rail}' y2='{y}' stroke='{p['arrow']}' stroke-width='1.6'/>\n"
    s += (f"<path d='M {edge + 4} {ys[0]} H {rail - 12} Q {rail} {ys[0]} {rail} {ys[0] + 12} V {ys[3] - 12} Q {rail} {ys[3]} {rail - 12} {ys[3]} H {edge + 5}'"
          f" fill='none' stroke='{p['arrow']}' stroke-width='1.6' marker-end='url(#a)'/>\n")
    return s + pill(TALL - 46, (places[2][1] + places[3][0]) / 2, "snapshot", p) + "</svg>\n"


def tutorial(p):
    """The tutorial's three projects: which reads which, and the catalog that shows them all."""
    w, h = 900, 330
    s = head(w, h, p)
    bw, y = 226, 62
    xs = [12, 337, 662]
    bh = card_height(None, ("x", "x"))
    for x, (title, kind, options) in zip(xs, TUTORIAL):
        s += card(x, y, bw, bh, p, title, kind, **options)
        s += arrow(x + bw / 2, y + bh + 5, x + bw / 2, 232, p, "snapshot")
    s += arrow(xs[0] + bw + 4, y + bh / 2, xs[1] - 6, y + bh / 2, p, "reads")
    s += arrow(xs[1] + bw + 4, y + bh / 2, xs[2] - 6, y + bh / 2, p, "cites")
    s += arrow(xs[0] + bw / 2, y - 4, xs[2] + bw / 2, y - 6, p, "cites", curve=(450, -18))
    s += f"<rect x='12' y='238' width='876' height='78' rx='12' fill='{p['card']}' stroke='{p['edge']}' filter='url(#s)'/>\n"
    s += text(450, 270, "your catalog", p, size=15.5, weight=650)
    s += text(450, 293, "one site on your computer, with every chart, table and number of all three", p, fill="muted", size=12.5)
    return s + "</svg>\n"


#: Two people and their stores, as docs_src/guide/catalogs-and-data.md names them: Ben may read Ana's and writes to his own
SHARED = [
    ("Ana's store", "store", dict(label="lab · you may only read", mono="a shared folder", sub=["what Ana has built", "and snapshotted"])),
    ("your store", "pipeline", dict(label="default · yours", mono="~/.chartbook/store", sub=["every snapshot that", "you make goes here"])),
]
SHARED_READERS = ("your catalog", "reader", dict(label="you see both", sub=["one site over both stores;", "a project that is in both", "is shown once"]))


def sharing(p):
    """A co-author's store that one may only read, one's own beside it, and the catalog over both."""
    w, h = 900, 322
    s = head(w, h, p)
    bw, xs, ys = 214, [12, 343, 674], [16, 172]
    bh = card_height("x", ("x", "x"))
    top = (ys[0] + ys[1] + bh) / 2
    work = ("your project", "source", dict(label="you work here", sub=["your own, or your", "clone of Ana's"]))
    wh = card_height(None, ("x", "x"))
    for y, (title, kind, options) in zip(ys, SHARED):
        s += card(xs[1], y, bw, bh, p, title, kind, **options)
    title, kind, options = work
    s += card(xs[0], ys[1] + (bh - wh) / 2, bw, wh, p, title, kind, **options)
    title, kind, options = SHARED_READERS
    ch = card_height(None, ("x", "x", "x"))
    s += card(xs[2], top - ch / 2, bw, ch, p, title, kind, **options)
    s += arrow(xs[0] + bw + 4, ys[1] + bh / 2, xs[1] - 6, ys[1] + bh / 2, p, "snapshot")
    s += arrow(xs[0] + bw / 2, ys[1] + (bh - wh) / 2 - 5, xs[1] - 6, ys[0] + bh / 2, p, "never", warn=True, dashed=True, curve=(xs[0] + bw / 2, ys[0] + bh / 2))
    for y, to in zip(ys, (top - 18, top + 18)):
        s += arrow(xs[1] + bw + 4, y + bh / 2, xs[2] - 6, to, p, "read")
    return s + "</svg>\n"


def sharing_tall(p):
    """The same under each other: both stores run down to the catalog, and only one's own takes snapshots; the line at the left never is."""
    theirs, yours = SHARED
    project = ("your project", "source", dict(label="you work here", sub=["your own, or your clone of Ana's"]))
    s, places = stack(p, [project, yours, theirs, SHARED_READERS], ("snapshot", "", "read"), gutter=48, left=48)
    top, bottom = (sum(places[i]) / 2 for i in (1, 3))
    edge, rail = TALL - 12 - 48, TALL - 26
    s += (f"<path d='M {edge + 4} {top} H {rail - 12} Q {rail} {top} {rail} {top + 12} V {bottom - 12} Q {rail} {bottom} {rail - 12} {bottom} H {edge + 5}'"
          f" fill='none' stroke='{p['arrow']}' stroke-width='1.6' marker-end='url(#a)'/>\n")
    s += pill(rail - 4, (top + bottom) / 2, "read", p)
    start, end = (sum(places[i]) / 2 for i in (0, 2))
    edge, rail = 12 + 48, 26
    s += (f"<path d='M {edge - 4} {start} H {rail + 12} Q {rail} {start} {rail} {start + 12} V {end - 12} Q {rail} {end} {rail + 12} {end} H {edge - 5}'"
          f" fill='none' stroke='{p['warn']}' stroke-width='1.6' stroke-dasharray='6 5' marker-end='url(#w)'/>\n")
    return s + pill(rail + 4, (start + end) / 2, "never", p, warn=True) + "</svg>\n"


DIAGRAMS = {
    "ecosystem": ecosystem,
    "provenance": provenance,
    "chain": chain,
    "chain-tall": chain_tall,
    "documents": documents,
    "documents-tall": documents_tall,
    "depending": depending,
    "depending-tall": depending_tall,
    "sharing": sharing,
    "sharing-tall": sharing_tall,
    "tutorial": tutorial,
    "tutorial-tall": tutorial_tall,
    "tutorial-pin": tutorial_pin,
    "tutorial-pin-tall": tutorial_pin_tall,
}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, draw in DIAGRAMS.items():
        for mode, palette in PALETTES.items():
            (OUT / f"{name}-{mode}.svg").write_text(draw(palette), encoding="utf-8", newline="\n")
            print(OUT / f"{name}-{mode}.svg")
