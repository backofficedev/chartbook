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

The policy lets a frame's own inline scripts run, which a chart needs. So the
prefix also holds a script of ChartBook's, first of all: where the file is
opened other than in a sandboxed frame, where its origin is the site's, it
writes ``<plaintext>`` and the rest of the file is text, never run.
"""

from __future__ import annotations

from pathlib import Path

UNTRUSTED_IFRAME_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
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


def with_policy(data: bytes) -> bytes:
    """*data*, an HTML file, with :data:`META` first (after a byte-order mark): once, however often it is given."""
    bom = _BOM if data.startswith(_BOM) else b""
    body = data[len(bom):]
    if body.startswith(_PREFIX):
        return data
    return bom + _PREFIX + b"\n" + body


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
