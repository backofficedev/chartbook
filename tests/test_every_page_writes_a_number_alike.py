"""A number is written the same way on every page of every site: React's, and those of the Sphinx and MkDocs writers.

``web/test/numbers.json`` is one table of difficult numbers, read here and
by the shell's own test (``web/test/claimValues.test.ts``).
"""

import json
import re
from pathlib import Path

from chartbook.writers import sphinx, values

NUMBERS = json.loads((Path(__file__).parents[1] / "web" / "test" / "numbers.json").read_text(encoding="utf-8"))


def test_a_number_is_written_as_the_react_pages_write_it():
    wrong = [
        (value, expected, shown)
        for value, *expected in NUMBERS
        if (shown := [values.fmt_num(value), values.fmt_num(value, True), values.fmt_score(value)]) != expected
    ]
    assert wrong == []
    assert [values.fmt_num(-0.0), values.fmt_num(-0.0, True), values.fmt_score(-0.0)] == ["0", "0", "0"]


def _cells(lines) -> list:
    return re.findall(r"<td>(.*?)</td>", "\n".join(lines))


def test_a_cell_of_a_keyed_table_is_written_as_its_claim_is():
    record = {
        "kind": "Table",
        "table": {
            "key_col": "year",
            "columns": ["year", "sales", "share", "n"],
            "units": {"year": "years", "sales": "USD"},
            "rows": [
                {"year": "2012", "sales": 27000, "share": -0.00004, "n": 100000.0},
                {"year": "2013", "sales": 12345678901234567890, "share": 1e-7, "n": None},
            ],
        },
    }
    page = _cells(sphinx.SphinxWriter._data_lines(None, record))
    assert page == ["2012", "27,000", "-0.00004000", "100000", "2013", "12,345,678,901,234,567,890", "1.000e-7", "—"]
