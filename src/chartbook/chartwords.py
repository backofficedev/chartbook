"""What a chart's entry says of it in words: the note under it, the names of its lines, how each is computed, and the labels of its shaded bands.

A page shows them and both searches read them (:mod:`chartbook.search`,
``web/src/search.ts``). The entry may be a record from a store, which
others wrote: what is not of the type it should be is left out, and
nothing here raises. :mod:`chartbook.textcharts` is what reads an entry to
draw it, and says what is wrong in one.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

#: The fields a record of a chart has of its words, which ``chartbook search`` takes from a site and from a manifest
FIELDS = ("caption", "lines", "bands", "traces")


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def drawn_from(text: str) -> str:
    """What the text of a line is, in ``y.slope = "dgs10 - dgs2"``: the name of a ``column`` where it is one word, and else a ``formula``."""
    return "column" if re.fullmatch(r"\w+", text) else "formula"


def lines_of(entry: Mapping[str, Any]) -> list[dict]:
    """Each line of a chart written as text: its ``key``; the ``column`` or the ``formula`` it is drawn from; its ``label`` and ``unit`` where the entry gives them."""
    found = []
    for axis in ("y", "y2"):
        given = entry.get(axis)
        for key, said in given.items() if isinstance(given, Mapping) else ((one, one) for one in given) if isinstance(given, list) else ():
            if not _text(key):
                continue
            if isinstance(said, str):
                said = {"column" if isinstance(given, list) else drawn_from(said): said}
            if not isinstance(said, Mapping):
                continue
            one = {"formula": _text(said["formula"])} if _text(said.get("formula")) else {"column": _text(said.get("column")) or key}
            found.append({"key": key, **one, **{k: _text(said.get(k)) for k in ("label", "unit") if _text(said.get(k))}})
    return found


def lines_said(entry: Mapping[str, Any]) -> str:
    """The lines in one row of words: ``10-year less 2-year = dgs10 - dgs2; policy_rate = effr``, and of a line named as its column its name alone. :mod:`chartbook.writers.sphinx` shows it."""
    said = []
    for line in lines_of(entry):
        name, of = line.get("label") or line["key"], line.get("formula") or line["column"]
        said.append((name if name == of else f"{name} = {of}") + (f", in {line['unit']}" if line.get("formula") and line.get("unit") else ""))
    pivot = shown_of(entry).get("pivot")
    return "; ".join(said) + (f" ({pivot['values']}, one series for each {pivot['on']})" if said and pivot else "")


def bands_of(entry: Mapping[str, Any]) -> list[str]:
    """The labels of a chart's shaded bands, each once."""
    shade = entry.get("shade")
    return list(dict.fromkeys(_text(one.get("label")) for one in (shade if isinstance(shade, list) else ()) if isinstance(one, Mapping) and _text(one.get("label"))))


def shown_of(entry: Mapping[str, Any]) -> dict:
    """What a page shows of how a chart is drawn: ``lines``, ``bands``, ``pivot`` and ``y_scale``, those there are."""
    lines, bands, pivot = lines_of(entry), bands_of(entry), entry.get("pivot")
    on, values = (_text(pivot.get("on")), _text(pivot.get("values"))) if isinstance(pivot, Mapping) else ("", "")
    return {
        **({"lines": lines} if lines else {}), **({"bands": bands} if bands else {}),
        **({"pivot": {"on": on, "values": values}} if on and values else {}), **({"y_scale": "log"} if entry.get("y_scale") == "log" else {}),
    }


def words_of(record: Mapping[str, Any]) -> list[str]:
    """What of a chart a search reads, each once (``chartWords`` in web/src/search.ts): its note, its bands, the names its lines are drawn with, and what each is drawn from."""
    lines, bands, traces = (value if isinstance(value, list) else [] for value in (record.get("lines"), record.get("bands"), record.get("traces")))
    said = [record.get("caption"), *bands, *traces]
    for line in lines:
        if isinstance(line, Mapping):
            said += [line.get("label"), line.get("formula") or line.get("column")]
    return list(dict.fromkeys(_text(one) for one in said if _text(one)))
