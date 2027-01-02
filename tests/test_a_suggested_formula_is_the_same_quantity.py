"""A formula that a message says to write is the quantity that was typed, in the unit that was asked for."""

import math

import pytest

from chartbook import formulas, units

#: Two shares in percent, one in basis points and one as a fraction; money in millions, in billions and by the year; a price over earnings
SERIES = {"a": (4.0, "pct"), "b": (3.0, "pct"), "p": (50.0, "bps"), "s": (0.04, "decimal"), "m": (5_000.0, "USD:M"), "B": (20.0, "USD:B"), "g": (8.0, "USD:B/yr"), "pe": (18.0, "ratio")}
STORED = {name: unit for name, (_, unit) in SERIES.items()}
SHARES, MONEY = ("pct", "pp", "bps", "decimal"), ("USD", "USD:k", "USD:M", "USD:B", "USD:T")

#: What each formula is, in fractions and in dollars, by whoever wrote it: 100 times a share is that share in percent, and 2 times one is two of it
MEANT = {
    "a": 0.04, "s": 0.04, "-a": -0.04, "a - b": 0.01, "(a + b) / 2": 0.035, "0.6 * a + 0.4 * b": 0.036,
    "100 * a": 0.04, "100 * (a - b)": 0.01, "a / 100": 0.04, "100 * s": 0.04, "-(100 * s)": -0.04, "10000 * s": 0.04, "p / 100": 0.005,
    "2 * s": 0.08, "12 * s": 0.48, "252 * s": 10.08, "52 * p": 0.26, "252 * (a - b)": 2.52, "s / 12": 0.04 / 12, "p / 365": 0.005 / 365,
    "m / B": 0.25, "m / B / 100": None, "100 * m / B": 0.25, "10000 * m / B": 0.25, "2 * m / B": 0.5, "12 * m / B": 3.0, "1200 * m / B": 3.0, "52 * m / g": 32.5, "m / 1000 / B": 0.25, "100 * (m / 1000) / B": 0.25, "1200 * (m / 1000) / B": 3.0,
    "p / a": 0.125, "100 * p / a": None, "12 * p / a": 1.5, "s / a": 1.0,
    "m": 5e9, "2 * m": 1e10, "m / 1000": 5e9, "1000 * B": 2e10, "B / 1000": 2e10, "B * 4": 8e10, "m / 1000000": 5e9, "1000 * m / 4": None,
    "m + B": 2.5e10, "m / 1000 + B": 2.5e10, "m - 2 * B": -3.5e10, "2 * m + B": 3e10, "252 * s - a": 10.04, "12 * s + p / 10000": 0.485, "a + s": 0.08, "a + 100 * s": 0.08, "100 * s + p": 0.045, "p - 100 * s": -0.035, "100 * (s + p / 10000)": 0.045, "100 * a + s": 0.08, "12 * s + p": 0.485,
    "pe": 18.0, "2 * pe": 36.0,
}
#: Of these the numbers say no one thing, and a message that gives no formula is right
OPEN = ("700 * a", "0.01 * m / B", "10 * m / B", "33000 * B", "0.02 * s")


def _per(unit: str) -> float:
    return 1.0 if unit == "ratio" else float(units.parse_unit(unit).scale)


def _followed(formula: str, said):
    """The formula and its unit once each message is done as it says, and how many there were. No formula where a message gives none."""
    for steps in range(5):
        tree = formulas.parse(formula)
        try:
            follows = formulas.unit_of(tree, STORED, said)
        except formulas.ScaleError as error:
            formula, said = error.formula, error.unit or said
            continue
        except formulas.FormulaError:
            return None, said, steps
        if said is None and follows == formulas.UNKNOWN:
            said = formulas.likely_unit(tree, STORED)
            if said is None:
                return None, None, steps
            continue
        return formula, said or follows, steps
    raise AssertionError(f"{formula} [{said}]: there is no end to what it says to write")


def _all_units():
    for formula, meant in MEANT.items():
        kinds = MONEY if meant is not None and abs(meant) > 1e6 or formula == "1000 * m / 4" else ("ratio", *SHARES)
        for unit in (None, *kinds):
            yield formula, unit


@pytest.mark.parametrize("formula, unit", list(_all_units()))
def test_the_formula_that_is_offered_is_the_quantity_that_was_typed(formula, unit):
    """100 * investment / gdp, said to be in bps, was to be 10000 * (100 * investment / gdp): 172,229 bps for 17.2 percent."""
    written, its_unit, steps = _followed(formula, unit)
    meant = MEANT[formula]
    if steps == 0 or meant is None:
        return  # nothing was offered, or the number can be read in two ways
    if written is None:  # of 1200 * (m / 1000) / B it asks for the unit, which is no formula to paste
        assert unit is None and its_unit is None
        return
    value = formulas.value(formulas.parse(written), lambda name: SERIES[name][0])
    assert math.isclose(value * _per(its_unit), meant, rel_tol=1e-9), f"{written} [{its_unit}]"
    assert unit is None or its_unit == unit or {its_unit, unit} <= {"pct", "pp"}


@pytest.mark.parametrize("formula, unit, written", [
    ("100 * B / g", "bps", "100 * (100 * B / g)"), ("100 * (a - b)", "decimal", "100 * (a - b) / 10000"), ("m / 1000", "USD:k", "1000000 * (m / 1000)"), ("2 * m", "USD:B", "2 * (m / 1000)"), ("100 * s + p", "bps", "100 * (100 * s) + p"), ("252 * a", "decimal", "252 * (a / 100)"),
])
def test_what_is_offered(formula, unit, written):
    with pytest.raises(formulas.ScaleError) as error:
        formulas.unit_of(formulas.parse(formula), STORED, unit)
    assert error.value.formula.replace(" ", "") == written.replace(" ", "")


@pytest.mark.parametrize("formula", OPEN)
@pytest.mark.parametrize("unit", ["pct", "bps", "decimal", "USD:k"])
def test_no_formula_is_offered_where_its_numbers_say_no_one_thing(formula, unit):
    try:
        formulas.unit_of(formulas.parse(formula), STORED, unit)
    except formulas.ScaleError as error:
        raise AssertionError(error.formula) from None
    except formulas.FormulaError as error:
        assert "Check them" in str(error) or "two units" in str(error)


@pytest.mark.parametrize("formula, unit, written", [
    ("12 * s", "pct", "12 * (100 * s)"), ("2 * a - b - b", "bps", "100 * (2 * a - b - b)"), ("0.6 * a + 0.4 * b", "decimal", "(0.6 * a + 0.4 * b) / 100"), ("2 * m - m", "USD:B", "(2 * m - m) / 1000"), ("252 * s", "pct", "252 * (100 * s)"), ("252 * s", "bps", "252 * (10000 * s)"), ("252 * (a - b)", "bps", "252 * (100 * (a - b))"), ("p / 365", "decimal", "p / 10000 / 365"), ("52 * B", "USD:M", "52 * (1000 * B)"),
    ("12 * (m / 1000) / B", "pct", "100 * (12 * (m / 1000) / B)"), ("10000 * s", "pct", "10000 * s / 100"), ("m / 1000000", "USD:B", "1000 * (m / 1000000)"), ("100 * m / B", "bps", "100 * (100 * (m / 1000) / B)"), ("252 * s - a", None, "252 * s - a / 100"),
])
def test_a_number_that_turns_nothing_into_the_unit_of_the_chart_is_not_taken_for_one_that_does(formula, unit, written):
    """252 times a daily return, a fraction, was drawn as percent: 10 percent for 1,008. And a butterfly of yields in percent, 2 * dgs5 - dgs2 - dgs10, as basis points."""
    with pytest.raises(formulas.ScaleError) as error:
        formulas.unit_of(formulas.parse(formula), STORED, unit)
    assert error.value.formula == written
    assert formulas.unit_of(formulas.parse(written), STORED, unit or error.value.unit) is not None


@pytest.mark.parametrize("formula, unit", [("50 * (s + s)", "pct"), ("25 * (s + s + s + s)", "pct"), ("1200 * s", "pct"), ("400 * (a - b)", "bps"), ("100 * a / 252", "bps"), ("60 * s", "pct"), ("60 * s + 40 * s", "pct"), ("2 * a - b - b", "pp"), ("500 * (B + B)", "USD:M"), ("m / 2000", "USD:B")])
def test_and_one_that_does_it_with_a_weight_is(formula, unit):
    """Half of a hundred times two shares is their mean, in percent."""
    formulas.unit_of(formulas.parse(formula), STORED, unit)
