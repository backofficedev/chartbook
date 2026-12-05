"""React writer bugs found by the fourth overnight pass (2026-12-05); those of the shell are tested in web/test.

- A dataframe's Preview showed ``1.234e-09`` as ``0`` (every float was rounded to six decimals), and a whole
  number past ``2**53`` as another number (a browser's JSON reader holds no more exactly).
"""

from chartbook.writers.react import _jsonable


def test_a_small_float_keeps_its_digits_and_a_large_one_its_six_decimals():
    assert _jsonable(1.234e-9) == 1.234e-9
    assert _jsonable(0.0) == 0.0
    assert _jsonable(3.14159265) == 3.141593
    assert _jsonable(float("nan")) is None


def test_a_whole_number_a_browser_cannot_hold_exactly_is_text():
    assert _jsonable(2**53 - 1) == 2**53 - 1
    assert _jsonable(9007199254740993) == "9007199254740993"
    assert _jsonable(2**64 - 1) == "18446744073709551615"
    assert _jsonable(-(2**60)) == str(-(2**60))
    assert _jsonable(True) is True
