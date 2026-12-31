"""What a mismatch says was expected is what the check takes.

A forecast band's low end came out at -0.0205 percent. The prose said -0.3%, and the check answered
"expected 0.0 pct". Written so, 0.0%, it was refused again: a zero for a negative value had to keep its
minus. It need not: 0.0% and -0.0% are both right for it, and the message expects the one a person writes.
The number a message expects is the number to write, for any value and any way of writing it.
"""

import re

import pytest

from chartbook import units

_NUMBER = re.compile(r"[-−]?\d[\d,]*(?:\.\d+)?|[-−]?\.\d+")


def _written_as_expected(label: str, message: str) -> str:
    """*label* with its number replaced by the one *message* says was expected."""
    said = re.search(r"the data says '(\S+?)[ %\\']", message)
    assert said, message
    return _NUMBER.sub(lambda _: said.group(1), label, count=1)


@pytest.mark.parametrize(
    ("value", "written", "unit", "latex"),
    [
        (-0.0205, "-0.3%", "pct", False),  # the forecast band's low end
        (-0.0205, "0.3%", "pct", False),
        (-0.0205, "-0.3\\%", "pct", True),
        (-0.004, "1.25", None, False),
        (-0.04, "0.3 pp", "pp", False),
        (-0.0004, "2%", "decimal", False),  # -0.04 percent, to no decimals
        (-0.3, "7 bps", "bps", False),
        (-0.3, "12", "count", False),
        (0.03, "-0.2%", "pct", False),
        (0.0205, "0.3%", "pct", False),
        (-0.06, "0.3%", "pct", False),  # rounds to -0.1, no zero in it
        (1.4168, "1.15%", "pct", False),
        (-28.1, "30.4%", "pct", False),
    ],
)
def test_the_number_a_mismatch_expects_is_taken_when_written(value, written, unit, latex):
    first = units.check_prose_match(value, written, stored_unit=unit, latex=latex)
    assert not first.ok and "the data says" in first.message, first
    corrected = _written_as_expected(written, first.message)
    second = units.check_prose_match(value, corrected, stored_unit=unit, latex=latex)
    assert second.ok, f"{first.message}\nthen, written as {corrected!r}: {second.message}"


def test_a_negative_value_that_rounds_to_zero_is_expected_without_its_minus_and_taken_with_it_too():
    result = units.check_prose_match(-0.0205, "-0.3%", stored_unit="pct")
    assert "the data says '0.0%' (exactly -0.0205 pct)" in result.message
    assert result.expected_display == "0.0 pct" and result.expected_written == "0.0%"
    assert units.check_prose_match(-0.0205, "0.0%", stored_unit="pct").ok and units.check_prose_match(-0.0205, "-0.0%", stored_unit="pct").ok


def test_a_zero_with_a_minus_is_not_taken_for_a_positive_value():
    result = units.check_prose_match(0.0205, "-0.0%", stored_unit="pct")
    assert not result.ok and result.fault == "sign" and "the data says '0.0%'" in result.message and result.expected_written == "0.0%"


def test_a_positive_value_that_rounds_to_zero_is_expected_without_one():
    result = units.check_prose_match(0.0205, "-0.3%", stored_unit="pct")
    assert "the data says '0.0%' (exactly 0.0205 pct)" in result.message
