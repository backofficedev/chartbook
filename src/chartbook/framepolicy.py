"""The policy an ``.html`` chart or table from a store is copied into a site with.

A site laid out from a store shows each ``.html`` exhibit in a sandboxed
frame (``sandbox="allow-scripts"``, never ``allow-same-origin``): its scripts
run apart from the page. What a frame's own content-security policy adds is
that it reaches nothing outside itself: no picture, font, script or request
from a web address, which would tell whoever wrote the store who opened the
page, and when.

The policy goes first in the file, before anything of its own, where a
comment or a ``<meta>`` the file holds cannot move it: :func:`with_policy`
looks only at the start of the file for the policy it put there (after a
byte-order mark), never for the words ``Content-Security-Policy`` anywhere,
which a file can write to be passed over. A second policy the file gives
itself is only more strict: a browser holds a page to every one it gives.

The policy lets a frame's own inline scripts run, which a chart needs, and lets
them make code from text (``'unsafe-eval'``), without which Plotly draws no
WebGL chart, which Plotly Express makes of any line or scatter of more than
1,000 points, and Vega draws nothing. A script that may write another script
into its page gains nothing by it: what the frame reaches is as it was. So the
prefix also holds a script of ChartBook's, first of all: where the file is
opened other than in a sandboxed frame, where its origin is the site's, it
writes ``<plaintext>`` and the rest of the file is text, never run.

What neither the policy nor the sandbox can stop is the frame navigating
itself: a script that sets ``location``, or a ``<meta http-equiv="refresh">``,
sends the frame to a web address of the store writer's choosing, and that
request tells them the page was opened. A content-security policy says what a
page may load, not where its frame may go, and a sandbox without
``allow-top-navigation`` keeps only the site's page where it is. Scripts must
run for a chart to draw, so the script way stays open: an accepted risk, in
``docs_src/design/versioned-catalog.md``. :func:`with_policy` takes out each
``<meta>`` that refreshes the page, so that a file with no script cannot do it.
"""

from __future__ import annotations

import re

from pathlib import Path

UNTRUSTED_IFRAME_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'; img-src data: blob:; "
    "font-src data:; media-src data: blob:; connect-src 'none'"
)
#: ChartBook's own mark, put before the policy, so a copy that has it is known by its first bytes
MARKER = "<!-- chartbook: frame policy -->"
#: Run before anything of the file's own: opened anywhere but in a sandboxed frame (a page of its own, a link's
#: new tab, a frame that shares the site's origin), the rest of the file is made text no browser runs
DEFUSE = (
    '<script>if(self===top||self.origin!=="null"){document.write('
    '"<p>This file is shown only on its page of the site.</p><plaintext hidden>")}</script>'
)
META = f'{MARKER}<meta http-equiv="Content-Security-Policy" content="{UNTRUSTED_IFRAME_POLICY}">{DEFUSE}'
_BOM = b"\xef\xbb\xbf"
_PREFIX = META.encode("utf-8")


_META_START_RE = re.compile(rb"<meta(?=[\s/>])", re.IGNORECASE)
_REFRESH_RE = re.compile(r"http-equiv\s*=\s*[\"']?\s*refresh", re.IGNORECASE)
def without_refresh(body: bytes) -> bytes:
    """*body* with each ``<meta http-equiv="refresh">`` taken out, its value read as a browser reads it (character references decoded).

    Each ``<meta`` is read to its ``>`` as a browser reads it, a quoted
    value whole; then the search goes on after it, so a file of many is
    read once.
    """
    import html

    out: list[bytes] = []
    at = 0
    while True:
        found = _META_START_RE.search(body, at)
        if found is None:
            break
        # As a browser reads a tag: a quote opens a value only just after `=`, and holds a `>` till it closes
        i, quote, last = found.end(), None, 0
        while i < len(body):
            c = body[i]
            if quote is not None:
                if c == quote:
                    quote = None
            elif c in b"\"'" and last == ord("="):
                quote = c
            elif c == ord(">"):
                i += 1
                break
            if c not in b" \t\n\r\x0c":
                last = c
            i += 1
        tag = body[found.start():i]
        out.append(body[at:found.start()])
        if not _REFRESH_RE.search(html.unescape(tag.decode("latin-1"))):
            out.append(tag)
        at = i
    out.append(body[at:])
    return b"".join(out)


def with_policy(data: bytes) -> bytes:
    """*data*, an HTML file, with :data:`META` first (after a byte-order mark), once however often it is given, and no ``<meta>`` refresh (:func:`without_refresh`)."""
    bom = _BOM if data.startswith(_BOM) else b""
    body = data[len(bom):]
    if body.startswith(_PREFIX):
        # Ours, or the file wrote it to look so: its refresh is taken out either way
        return bom + _PREFIX + without_refresh(body[len(_PREFIX):])
    return bom + _PREFIX + b"\n" + without_refresh(body)


def copy_with_policy(source: Path, target: Path) -> int:
    """Copy *source* to *target* with :func:`with_policy`; the size written."""
    data = with_policy(Path(source).read_bytes())
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return len(data)


def needs_policy(target: Path) -> bool:
    """Whether a file copied to *target* gets the policy: an ``.html`` or ``.htm`` file, in a site laid out from a store."""
    from chartbook.config import untrusted_source

    return Path(target).suffix.lower() in (".html", ".htm") and untrusted_source()
