"""The section [Unreleased] of the changelog begins with what may stop a project, a script or CI.

An entry was added at the top of whichever list was open, so that nineteen
breaking changes stood among 480 others, and the largest, that ChartBook is
two packages, was the 28th.
"""

from __future__ import annotations

import re
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parents[1] / "docs_src" / "changelog.md"


def test_every_breaking_change_is_in_the_first_section():
    text = CHANGELOG.read_text(encoding="utf-8")
    unreleased = re.search(r"^## \[Unreleased\]\n(.*?)(?=^## \[)", text, flags=re.S | re.M)
    sections = re.split(r"^### ", unreleased.group(1), flags=re.M)[1:] if unreleased else []
    breaks = [section.partition("\n")[0] for section in sections if re.search(r"^- \*\*[^\n]*?\(breaking[^\n]*?\*\*", section, flags=re.M)]
    assert breaks in ([], [sections[0].partition("\n")[0]] if sections else []), f"move each breaking entry to the first section, and out of: {breaks[1:]}"
    assert not breaks or "(breaking)" in breaks[0], f"the first section, {breaks[0]!r}, does not say that it is of what breaks"
